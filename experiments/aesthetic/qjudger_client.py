"""Experiment-local Q-Judger transport; no backend is started by this module."""

from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from curation.vlm.secret import Secret, read_key_file
from curation.vlm.transport import AuthScheme, Transport

from .locking import owned_lock
from .qjudger import (
    QJudgerSettings,
    judge_prompt_parts,
    load_prompt_data,
    parse_checklist,
    prepare_judge_image,
    reduce_checklist,
)
from .qjudger_anthropic import (
    AUTH,
    TRANSIENT_STATUSES,
    build_request,
    parse_response,
    score_answer,
    validate_route,
)


@dataclass(frozen=True)
class JudgeResult:
    score: float | None
    parse_failed: bool
    warnings: tuple[str, ...]
    attempts: int
    # Evidence of the call (decision 345): the assistant message content as returned (None when the local body had no
    # string content; the cloud route keeps the whole paid 200 body text instead), the parsed checklist as JSON text,
    # and the size of the image actually sent.
    raw_text: str | None = None
    checklist_json: str | None = None
    image_size: tuple[int, int] | None = None
    # Cloud route only (T-QJCLOUD): the provider's stop reason and billing counts of the answer; None on the local route.
    stop_reason: str | None = None
    usage: dict[str, int] | None = None


def count_results(results: Mapping[str, JudgeResult]) -> dict[str, int]:
    """Count malformed answers and all answers with no scored checklist item."""
    return {
        "parse_failures": sum(result.parse_failed for result in results.values()),
        "unscored_images": sum(result.score is None for result in results.values()),
    }


def read_ledger_calls(ledger: Path) -> int:
    """Calls charged so far (0 without a ledger file); the file is replaced atomically, so a read is whole."""
    data = json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else {"calls": 0}
    if set(data) != {"calls"} or type(data["calls"]) is not int or data["calls"] < 0:
        raise ValueError("invalid Q-Judger call ledger")
    return int(data["calls"])


def read_ledger_calls_locked(ledger: Path, *, wait_seconds: float) -> int:
    """`read_ledger_calls` under the ledger's own lock, for any reader that is not the admitting writer.

    A reader holding the file open makes a concurrent `os.replace` of it fail on Windows (no delete sharing),
    so an unlocked read can stop another run's paid call; the lock makes the read and the replace take turns.

    Without the ledger's directory there is nothing to read and no admission can be running (`_admit` refuses
    that path), so the answer is 0 and the reader creates nothing; a lock held past `wait_seconds` still raises."""
    if not ledger.parent.is_dir():
        return 0
    with owned_lock(ledger.with_name(ledger.name + ".lock"), wait_seconds=wait_seconds):
        return read_ledger_calls(ledger)


class QJudgerClient:
    """Use a validated experiment profile and count every network attempt against its budget."""

    def __init__(
        self,
        profile: Mapping[str, Any],
        project_root: Path,
        *,
        secret: Secret | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        validate_route(profile)  # before any key read, ledger change or request (F9, F10)
        if profile.get("thinking") is not False:
            raise ValueError("judge thinking must be disabled")
        if type(profile.get("call_budget")) is not int or profile["call_budget"] < 1:
            raise ValueError("judge call budget is required")
        if not isinstance(profile.get("key_file"), str) or not profile["key_file"]:
            raise ValueError("judge key file is required")
        self.profile = profile
        self.settings = QJudgerSettings(
            *(
                profile[k]
                for k in ("prompt_source", "fixed_prompt", "score_fail", "score_pass", "score_excel")
            )
        )
        self.prompts = load_prompt_data(profile["prompt_data"], profile["prompt_sha256"])
        self.secret = (
            secret
            if secret is not None
            else read_key_file(project_root, profile["key_file"], profile_path="qjudger.key_file")
        )
        self.transport = Transport(max_connections=profile["concurrency"])
        self.sleep = sleep
        self.lock = threading.Lock()

    def close(self) -> None:
        self.transport.close()

    def _admit(self) -> None:
        with self.lock:
            ledger = Path(self.profile["ledger"])
            if not ledger.parent.is_dir() or ledger.is_symlink() or ledger.parent.is_symlink():
                raise ValueError("Q-Judger ledger requires a regular project state path")
            lock = ledger.with_name(ledger.name + ".lock")
            # Another run may share this ledger: wait up to the request timeout for its short critical section.
            with owned_lock(lock, wait_seconds=self.profile["timeout_seconds"]):
                calls = read_ledger_calls(ledger)
                if calls >= self.profile["call_budget"]:
                    raise ValueError("Q-Judger call budget exhausted")
                temporary = ledger.with_name(ledger.name + ".new")
                if temporary.is_symlink():
                    raise ValueError("Q-Judger ledger temporary path is a link")
                temporary.unlink(missing_ok=True)  # only a dead owner leaves one; this lock is ours
                with temporary.open("x", encoding="utf-8") as stream:
                    json.dump({"calls": calls + 1}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, ledger)

    def score(
        self,
        images: Mapping[str, tuple[Image.Image, str]],
        *,
        on_result: Callable[[str, JudgeResult], None] | None = None,
    ) -> dict[str, JudgeResult]:
        """Judge every image; `on_result` runs in the worker as each finishes (for journaling).

        After the first failure no new image is started, so a dead backend cannot keep spending the
        call budget; finished results were already delivered to `on_result` and the failure is re-raised.
        """
        if not images or any(not identity for identity in images):
            raise ValueError("nonempty image identities are required")
        stop = threading.Event()

        def run(key: str, item: tuple[Image.Image, str]) -> JudgeResult | None:
            if stop.is_set():
                return None
            try:
                result = self._one(*item, stop=stop)
                if result is None:  # abandoned in a retry wait after another unit stopped the run
                    return None
                if on_result is not None:
                    on_result(key, result)
            except BaseException:
                stop.set()
                raise
            return result

        with ThreadPoolExecutor(max_workers=self.profile["concurrency"]) as pool:
            futures = {key: pool.submit(run, key, item) for key, item in images.items()}
        for future in futures.values():
            if (error := future.exception()) is not None:
                raise error
        results = {key: future.result() for key, future in futures.items()}
        return {key: result for key, result in results.items() if result is not None}

    def _encoded(self, prepared: Image.Image) -> bytes:
        buffer = io.BytesIO()
        if self.profile["image_format"] == "jpeg":
            prepared.save(buffer, format="JPEG", quality=self.profile["jpeg_quality"])
        else:
            prepared.save(buffer, format="PNG")
        return buffer.getvalue()

    def _one(self, image: Image.Image, label: str, stop: threading.Event | None = None) -> JudgeResult | None:
        provider = self.profile["provider"]
        if provider == "openai_chat":
            return self._one_openai(image, label)
        if provider == "anthropic":
            return self._one_cloud(image, label, stop or threading.Event())
        raise ValueError("qjudger.provider is unsupported")

    def _one_cloud(self, image: Image.Image, label: str, stop: threading.Event) -> JudgeResult | None:
        """One paid unit: every attempt is admitted (counted) before it is sent, a paid answer of any shape becomes a
        result, and any other outcome stops the run (never a score)."""
        p = self.profile
        system, before, after = judge_prompt_parts(self.prompts, self.settings.prompt(label))
        prepared = prepare_judge_image(image, mode=p["image_mode"], max_side=p["image_max_side"])
        request = build_request(p, system, before, after, self._encoded(prepared))
        attempts = transient = 0
        while True:
            if stop.is_set():  # another unit ended the run: no further attempt may be charged (F13)
                return None
            self._admit()
            attempts += 1
            response = self.transport.post(
                request.url,
                request.headers,
                request.body,
                timeout_s=p["timeout_seconds"],
                secret=self.secret,
                auth=AUTH,
            )
            if response.status in TRANSIENT_STATUSES and transient < p["retries"]:
                transient += 1
                self.sleep(p["backoff_seconds"] * transient)
                continue
            if response.status != 200:
                raise ValueError(f"Q-Judger backend returned HTTP {response.status}")
            answer = parse_response(response.body)
            score, failed, checklist = score_answer(answer, self.settings)
            return JudgeResult(
                score,
                failed,
                (),
                attempts,
                answer.text if answer.body_text is None else answer.body_text,
                checklist,
                (prepared.width, prepared.height),
                answer.stop_reason,
                answer.usage,
            )

    def _one_openai(self, image: Image.Image, label: str) -> JudgeResult:
        p = self.profile
        system, before, after = judge_prompt_parts(self.prompts, self.settings.prompt(label))
        prepared = prepare_judge_image(image, mode=p["image_mode"], max_side=p["image_max_side"])
        url = f"data:image/{p['image_format']};base64," + base64.b64encode(self._encoded(prepared)).decode(
            "ascii"
        )
        body: dict[str, Any] = {
            "model": p["model"],
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": before},
                        {"type": "image_url", "image_url": {"url": url}},
                        {"type": "text", "text": after},
                    ],
                },
            ],
            "max_tokens": p["max_tokens"],
            "temperature": p["temperature"],
            "top_k": p["top_k"],
            "top_p": p["top_p"],
            "repetition_penalty": p["repetition_penalty"],
            "seed": p["seed"],
            "chat_template_kwargs": {"enable_thinking": p["thinking"]},
        }
        warnings: list[str] = []
        optional = {"temperature", "top_k", "top_p", "repetition_penalty", "seed"}
        attempts = transient = 0
        while True:
            self._admit()
            attempts += 1
            response = self.transport.post(
                p["endpoint"].rstrip("/") + "/chat/completions",
                {"content-type": "application/json"},
                json.dumps(body, ensure_ascii=False, allow_nan=False).encode(),
                timeout_s=p["timeout_seconds"],
                secret=self.secret,
                auth=AuthScheme("authorization", "Bearer "),
            )
            if response.status == 400:
                try:
                    error = json.loads(response.body).get("error", {})
                    field = error.get("param") if isinstance(error, dict) else None
                except (ValueError, AttributeError):
                    field = None
                if field in optional and field in body:
                    del body[field]
                    warnings.append(f"PARAM_UNSUPPORTED: {field}")
                    continue
            if response.status == 429 or 500 <= response.status <= 599:
                if transient < p["retries"]:
                    transient += 1
                    self.sleep(p["backoff_seconds"] * transient)
                    continue
            if response.status != 200:
                raise ValueError(f"Q-Judger backend returned HTTP {response.status}")
            text: str | None = None
            try:
                document = json.loads(response.body)
                content = document["choices"][0]["message"]["content"]
                text = content if isinstance(content, str) else None
                parsed = parse_checklist(text) if text is not None else None
            except (ValueError, KeyError, IndexError, TypeError):
                parsed = None
            return JudgeResult(
                None if parsed is None else reduce_checklist(parsed, self.settings),
                parsed is None,
                tuple(warnings),
                attempts,
                text,
                None if parsed is None else json.dumps(parsed, ensure_ascii=False, sort_keys=True),
                (prepared.width, prepared.height),
            )
