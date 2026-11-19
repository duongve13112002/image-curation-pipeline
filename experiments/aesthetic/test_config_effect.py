"""Behavioral effect tests for judge-client profile fields, observed against a loopback double.

Each case runs the real client twice, once with a baseline and once with the field overridden, and requires
the observation (request body, headers, attempts, waits, concurrency, ledger, result) to change. A hash change
alone is not evidence. The server is a labelled test double, never a live backend.
"""

import base64
import io
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.vlm.errors import CredentialError
from curation.vlm.secret import Secret
from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.qjudger_client import QJudgerClient

_HERE = Path(__file__).parent
_EXAMPLE = json.loads((_HERE / "profile.example.json").read_text(encoding="utf-8"))["qjudger"]


def _observe(tmp_path: Path, scenario: str, answer: int, overrides: dict[str, Any]) -> dict[str, Any]:
    seen: list[dict[str, Any]] = []
    live = peak = 0
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            nonlocal live, peak
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                live += 1
                peak = max(peak, live)
            try:
                if scenario == "slow":
                    time.sleep(0.4)
                url = body["messages"][1]["content"][1]["image_url"]["url"]
                mime, payload = url.removeprefix("data:").split(";base64,")
                raw = base64.b64decode(payload)
                shape = Image.open(io.BytesIO(raw)).size
                body["messages"][1]["content"][1]["image_url"]["url"] = [mime, shape, len(raw)]
                seen.append({"path": self.path, "auth": self.headers["Authorization"], "body": body})
                if scenario == "down":
                    status, text = 503, "{}"
                else:
                    status = 200
                    text = json.dumps(
                        {
                            "choices": [
                                {"message": {"content": json.dumps({"Composition": {"score": answer}})}}
                            ]
                        }
                    )
                self.send_response(status)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                try:
                    self.wfile.write(text.encode())
                except OSError:
                    pass
            finally:
                with lock:
                    live -= 1

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    profile = dict(_EXAMPLE)
    profile.update(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1",
        model="m0",
        concurrency=1,
        retries=1,
        backoff_seconds=0.5,
        call_budget=50,
        timeout_seconds=5,
        image_mode="keep_ratio_max_side",
        image_max_side=600,
        prompt_data=_HERE / "qjudger_prompts.json",
        ledger=tmp_path / "ledger-default.json",
    )
    profile.update(overrides)
    if "endpoint_path" in profile:  # test-only knob: keep the loopback address, change only the URL path
        profile["endpoint"] = f"http://127.0.0.1:{server.server_port}" + profile.pop("endpoint_path")
    sleeps: list[float] = []
    client = QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"), sleep=sleeps.append)
    image = Image.frombytes("RGB", (1200, 800), random.Random(1).randbytes(1200 * 800 * 3))
    images = {str(i): (image, "theme") for i in range(3 if scenario == "slow" else 1)}
    outcome: Any
    try:
        outcome = [(r.score, r.attempts) for r in client.score(images).values()]
    except Exception as error:  # observed, not hidden: the type and message are part of the observation
        outcome = f"{type(error).__name__}: {error}"
    finally:
        client.close()
        stop_server(server, thread, 30)
    return {
        "outcome": outcome,
        "requests": len(seen),
        "first": seen[0] if seen else None,
        "sleeps": sleeps,
        "peak": peak,
        "ledgers": sorted(path.name for path in tmp_path.glob("*.json")),
    }


def _alt_prompts(tmp_path: Path) -> dict[str, Any]:
    import hashlib

    data = json.loads((_HERE / "qjudger_prompts.json").read_text(encoding="utf-8"))
    data["SYSTEM_PROMPT"] += " (alternate)"
    path = tmp_path / "alt-prompts.json"
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return {"prompt_data": path, "prompt_sha256": hashlib.sha256(raw).hexdigest()}


# (field, scenario, answer code, baseline settings, override value; None means a computed override)
_CASES: list[tuple[str, str, int, dict[str, Any], Any]] = [
    ("model", "ok", 2, {}, "m1"),
    ("max_tokens", "ok", 2, {}, 7),
    ("temperature", "ok", 2, {}, 0.5),
    ("top_k", "ok", 2, {}, 5),
    ("top_p", "ok", 2, {}, 0.5),
    ("repetition_penalty", "ok", 2, {}, 1.2),
    ("seed", "ok", 2, {}, 7),
    ("image_mode", "ok", 2, {}, "upstream_square_1024"),
    ("image_max_side", "ok", 2, {}, 300),
    ("image_format", "ok", 2, {}, "jpeg"),
    ("jpeg_quality", "ok", 2, {"image_format": "jpeg", "jpeg_quality": 90}, 10),
    ("prompt_source", "ok", 2, {"prompt_source": "fixed", "fixed_prompt": "fixed text"}, "dataset_label"),
    ("fixed_prompt", "ok", 2, {"prompt_source": "fixed", "fixed_prompt": "fixed text"}, "other text"),
    ("prompt_data", "ok", 2, {}, None),
    ("prompt_sha256", "ok", 2, {}, None),
    ("score_fail", "ok", 0, {}, 11),
    ("score_pass", "ok", 1, {}, 33),
    ("score_excel", "ok", 2, {}, 77),
    ("endpoint", "ok", 2, {}, "PATH"),
    ("retries", "down", 2, {"retries": 1}, 3),
    ("backoff_seconds", "down", 2, {}, 2.0),
    ("call_budget", "down", 2, {"retries": 3, "call_budget": 50}, 2),
    ("ledger", "down", 2, {}, "ledger-other.json"),
    ("concurrency", "slow", 2, {}, 3),
    ("timeout_seconds", "slow", 2, {}, 0.1),
]


@pytest.mark.parametrize(("field", "scenario", "answer", "base", "value"), _CASES, ids=[c[0] for c in _CASES])
def test_judge_field_override_changes_observed_behavior(
    tmp_path: Path, field: str, scenario: str, answer: int, base: dict[str, Any], value: Any
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    base = {**base, "ledger": tmp_path / "a" / "ledger.json"}
    changed = dict(base)
    if field in {"prompt_data", "prompt_sha256"}:
        changed.update(_alt_prompts(tmp_path))
    elif field == "ledger":
        changed["ledger"] = tmp_path / "b" / "ledger-other.json"
    elif field == "endpoint":
        changed["endpoint_path"] = "/alt/v1"
    else:
        changed[field] = value
    before = _observe(tmp_path / "a", scenario, answer, base)
    after = _observe(tmp_path / "b", scenario, answer, changed)
    assert before != after, field
    if field in {"prompt_data", "prompt_sha256"}:
        assert before["first"]["body"]["messages"][0] != after["first"]["body"]["messages"][0]


@pytest.mark.parametrize("scenario", ["ok", "down", "slow"])
def test_observation_is_stable_without_an_override(tmp_path: Path, scenario: str) -> None:
    """Control: identical settings give identical observations, so the effect cases above cannot pass by noise."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = _observe(tmp_path / "a", scenario, 2, {"ledger": tmp_path / "a" / "ledger.json"})
    second = _observe(tmp_path / "b", scenario, 2, {"ledger": tmp_path / "b" / "ledger.json"})
    assert first == second


def test_key_file_selects_the_credential_and_must_live_under_secrets(tmp_path: Path) -> None:
    keys = tmp_path / ".secrets"  # an owned dummy tree inside the temporary project, never the real one
    keys.mkdir()
    (keys / "one.key").write_text("dummy-one", encoding="utf-8")
    (keys / "two.key").write_text("dummy-two", encoding="utf-8")
    (tmp_path / "outside.key").write_text("dummy", encoding="utf-8")
    secrets = []
    for name in ("one.key", "two.key"):
        client = QJudgerClient(
            dict(_EXAMPLE) | {"key_file": f".secrets/{name}", "prompt_data": _HERE / "qjudger_prompts.json"},
            tmp_path,
        )
        secrets.append(client.secret)
        client.close()
    assert secrets[0] != secrets[1]
    with pytest.raises(CredentialError):
        QJudgerClient(
            dict(_EXAMPLE) | {"key_file": "outside.key", "prompt_data": _HERE / "qjudger_prompts.json"},
            tmp_path,
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("prompt_sha256", "0" * 64, "SHA-256"),
        ("prompt_source", "invented", "prompt source"),
        ("prompt_source", "fixed", "fixed prompt is required"),
        ("score_pass", float("nan"), "finite"),
        ("score_excel", "high", "finite"),
        ("call_budget", 0, "budget"),
        ("provider", "gemini", "provider"),
    ],
)
def test_judge_field_value_refusals(tmp_path: Path, field: str, value: Any, message: str) -> None:
    profile = dict(_EXAMPLE) | {
        "prompt_data": _HERE / "qjudger_prompts.json",
        "fixed_prompt": " ",
        field: value,
    }
    with pytest.raises(ValueError, match=message):
        QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key")).close()


@pytest.mark.parametrize(("field", "value"), [("image_mode", "invented"), ("image_max_side", 0)])
def test_image_preparation_refusals_happen_before_any_request(tmp_path: Path, field: str, value: Any) -> None:
    profile = dict(_EXAMPLE) | {
        "prompt_data": _HERE / "qjudger_prompts.json",
        "ledger": tmp_path / "ledger.json",
        "endpoint": "http://127.0.0.1:9/v1",
        field: value,
    }
    client = QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"))
    try:
        with pytest.raises(ValueError, match="image preparation"):
            client.score({"a": (Image.new("RGB", (4, 4)), "theme")})
        assert not (tmp_path / "ledger.json").exists()
    finally:
        client.close()
