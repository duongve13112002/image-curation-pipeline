"""Cloud judge route (T-QJCLOUD): every test talks to a labelled loopback HTTP double and asserts on the bytes the
double receives; no key, network or paid call is involved. Failure modes F1-F14 are the pre-mortem rows of
`tasks/active/T-QJCLOUD.md`."""

from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.vlm.secret import Secret
from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.locking import owned_lock
from experiments.aesthetic.qjudger import QJudgerSettings, judge_prompt_parts, load_prompt_data
from experiments.aesthetic.qjudger_client import QJudgerClient, read_ledger_calls, read_ledger_calls_locked

HERE = Path(__file__).parent
SENTINEL = "sk-test-SENTINEL-0123456789"
GOOD_TEXT = '{"Composition": {"score": 2}}'  # reduces to 100 under the example score mapping


@dataclass
class Seen:
    path: str
    headers: list[tuple[str, str]]
    body: bytes
    ledger_calls: int | None

    def header(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]


@dataclass
class Double:
    """Labelled test double of a judge backend: records the raw request, then answers from `respond`."""

    respond: Callable[[int, Seen], tuple[int, Any]]
    ledger: Path | None = None
    hold: threading.Barrier | None = None
    seen: list[Seen] = field(default_factory=list)
    port: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


def _ledger_now(path: Path) -> int:
    # Under the ledger lock, like any reader beside a live writer: an open read handle makes the writer's
    # `os.replace` fail on Windows (T-CIFIX5). The wait is test-only and far above one admission.
    return read_ledger_calls_locked(path, wait_seconds=20)


def test_double_reads_the_ledger_only_while_no_admission_is_in_progress(tmp_path: Path) -> None:
    """T-CIFIX5: the double's read must wait for the ledger lock, or it races the client's replace on Windows."""
    ledger = tmp_path / "calls.json"
    ledger.write_text('{"calls": 1}', encoding="utf-8")
    answers: list[int] = []
    with owned_lock(tmp_path / "calls.json.lock"):  # an admission is in progress
        reader = threading.Thread(target=lambda: answers.append(_ledger_now(ledger)))
        reader.start()
        reader.join(0.5)
        assert reader.is_alive() and answers == []  # the read waits
        ledger.write_text('{"calls": 2}', encoding="utf-8")
    reader.join(30)
    assert answers == [2]


@contextmanager
def serving(double: Double) -> Iterator[Double]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            with double.lock:
                index = len(double.seen)
                calls = _ledger_now(double.ledger) if double.ledger is not None else None
                item = Seen(self.path, list(self.headers.items()), raw, calls)
                double.seen.append(item)
            if double.hold is not None:
                try:
                    double.hold.wait(20)
                except threading.BrokenBarrierError:
                    pass
            status, payload = double.respond(index, item)
            if payload is None:  # connection dropped before any answer
                self.connection.close()
                self.close_connection = True
                return
            encoded = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    double.port = server.server_port
    try:
        yield double
    finally:
        stop_server(server, thread, 30)


def openai_profile(tmp_path: Path, port: int, **changes: Any) -> dict[str, Any]:
    profile: dict[str, Any] = json.loads((HERE / "profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        endpoint=f"http://127.0.0.1:{port}/v1",
        model="double",
        concurrency=1,
        call_budget=10,
        prompt_data=HERE / "qjudger_prompts.json",
        ledger=tmp_path / "calls.json",
    )
    profile.update(changes)
    return profile


def test_openai_route_request_is_byte_identical_to_the_pre_cloud_route(tmp_path: Path) -> None:
    """F9 golden: the expected bytes are built here from literals, not by the production code."""
    double = Double(lambda i, s: (200, {"choices": [{"message": {"content": GOOD_TEXT}}]}))
    with serving(double):
        profile = openai_profile(tmp_path, double.port)
        client = QJudgerClient(profile, tmp_path, secret=Secret(SENTINEL))
        try:
            image = Image.new("RGB", (3, 2))
            result = client.score({"a": (image, "theme")})["a"]
        finally:
            client.close()
    assert (result.score, result.attempts) == (100, 1)
    prompts = load_prompt_data(profile["prompt_data"], profile["prompt_sha256"])
    system, before, after = judge_prompt_parts(
        prompts, QJudgerSettings("dataset_label", "x", 0, 60, 100).prompt("theme")
    )
    import io

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    expected = {
        "model": "double",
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
        "max_tokens": profile["max_tokens"],
        "temperature": profile["temperature"],
        "top_k": profile["top_k"],
        "top_p": profile["top_p"],
        "repetition_penalty": profile["repetition_penalty"],
        "seed": profile["seed"],
        "chat_template_kwargs": {"enable_thinking": False},
    }
    (seen,) = double.seen
    assert seen.body == json.dumps(expected, ensure_ascii=False, allow_nan=False).encode()
    assert seen.path == "/v1/chat/completions"
    assert seen.header("authorization") == [f"Bearer {SENTINEL}"]
    assert seen.header("x-api-key") == [] and seen.header("anthropic-version") == []


# ---------------------------------------------------------------------------------------------- helpers (cloud)

VERSION = "2099-01-01"  # test-only header value
IMG = Image.new("RGB", (3, 2))


def ok_body(text: str | None = GOOD_TEXT, stop: str | None = "end_turn") -> dict[str, Any]:
    doc: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }
    if stop is not None:
        doc["stop_reason"] = stop
    return doc


def cloud_profile(tmp_path: Path, port: int, **changes: Any) -> dict[str, Any]:
    profile: dict[str, Any] = json.loads(
        (HERE / "profile.cloud-pilot.example.json").read_text(encoding="utf-8")
    )["qjudger"]
    profile.update(
        endpoint=f"http://127.0.0.1:{port}",
        model="double-model",
        concurrency=1,
        call_budget=10,
        retries=0,
        extra_headers={"anthropic-version": VERSION},
        prompt_data=HERE / "qjudger_prompts.json",
        ledger=tmp_path / "calls.json",
    )
    profile.update(changes)
    return profile


def cloud_client(
    tmp_path: Path, profile: dict[str, Any], sleep: Callable[[float], None] = lambda _: None
) -> QJudgerClient:
    return QJudgerClient(profile, tmp_path, secret=Secret(SENTINEL), sleep=sleep)


def answering(*bodies: Any) -> Callable[[int, Seen], tuple[int, Any]]:
    """Answer request i with bodies[i] (a dict is a 200 JSON answer, bytes a raw 200 body); then with `ok_body()`."""
    return lambda i, _s: (200, bodies[i] if i < len(bodies) else ok_body())


# ---------------------------------------------------------------------------------------- layout, key, headers


@pytest.mark.parametrize(
    ("changes", "extra_keys"),
    [
        ({}, set()),
        (
            {"sampling_fields": ["temperature", "top_p"], "temperature": 0.25, "top_p": 0.5},
            {"temperature", "top_p"},
        ),
    ],
)
def test_request_layout_and_key_placement_on_the_wire(
    tmp_path: Path, changes: dict[str, Any], extra_keys: set[str]
) -> None:
    """Invariant 5, F8 and F11(c): every assertion is made on the bytes the double receives."""
    double = Double(answering())
    with serving(double):
        profile = cloud_profile(tmp_path, double.port, **changes)
        client = cloud_client(tmp_path, profile)
        try:
            result = client.score({"a": (IMG, "theme")})["a"]
        finally:
            client.close()
    assert (result.score, result.stop_reason, result.usage) == (
        100,
        "end_turn",
        {"input_tokens": 11, "output_tokens": 7},
    )
    (seen,) = double.seen
    body = json.loads(seen.body)
    system, before, after = judge_prompt_parts(
        load_prompt_data(profile["prompt_data"], profile["prompt_sha256"]),
        QJudgerSettings("dataset_label", "x", 0, 60, 100).prompt("theme"),
    )
    assert set(body) == {"model", "max_tokens", "system", "messages", "thinking"} | extra_keys
    assert body["system"] == system and body["model"] == "double-model" and body["max_tokens"] == 4096
    assert body["thinking"] == {"type": "disabled"}
    for key in extra_keys:
        assert body[key] == changes[key]
    (message,) = body["messages"]
    texts_and_image = message["content"]
    assert message["role"] == "user" and [part["type"] for part in texts_and_image] == [
        "text",
        "image",
        "text",
    ]
    assert (texts_and_image[0]["text"], texts_and_image[2]["text"]) == (before, after)
    source = texts_and_image[1]["source"]
    assert (source["type"], source["media_type"]) == ("base64", "image/png")
    assert base64.b64decode(source["data"]).startswith(b"\x89PNG")
    assert seen.path == "/v1/messages"
    assert seen.header("x-api-key") == [SENTINEL] and seen.header("authorization") == []
    assert seen.header("anthropic-version") == [VERSION] and seen.header("content-type") == [
        "application/json"
    ]
    assert SENTINEL.encode() not in seen.body


def test_build_request_output_never_holds_the_key(tmp_path: Path) -> None:
    from experiments.aesthetic.qjudger_anthropic import build_request

    request = build_request(cloud_profile(tmp_path, 1), "s", "b", "a", b"img")
    assert not any("key" in name.lower() for name in request.headers)
    assert SENTINEL not in repr(request) and "x-api-key" not in repr(request).lower()


BAD_FRAGMENTS: list[Any] = [
    None, {}, {"thinking": "off"}, {"thinking": {"type": "disabled"}, "model": "x"}, {"messages": []}, {"system": "x"},
    {"max_tokens": 1}, {"thinking": {"type": "disabled"}, "temperature": 0}, {"thinking": {"type": "disabled"}, "top_k": 1},
]  # fmt: skip
BAD_HEADERS: list[Any] = [
    {}, {"x-api-key ": "a", "anthropic-version": VERSION}, {"X-Api-Key": "a", "anthropic-version": VERSION},
    {"Authorization": "a", "anthropic-version": VERSION}, {"Content-Type": "x", "anthropic-version": VERSION},
    {"bad name": "x", "anthropic-version": VERSION}, {"anthropic-version": VERSION, "Anthropic-Version": VERSION},
    {"anthropic-version": "v\r\nx-api-key: z"}, {"anthropic-version": ""}, {"anthropic-version": "deploy_required"},
    {"anthropic-version": 5}, {"anthropic-version\n": VERSION},
    {"anthropic-version": VERSION, "x-note": "café €"},  # Q-4: not latin-1, so not sendable
    {"anthropic-version": VERSION, "x-note": "日本"}, {"anthropic-version": VERSION, "x-note": "Ā"},
]  # fmt: skip


@pytest.mark.parametrize(
    "changes",
    [{"thinking_off_wire": f} for f in BAD_FRAGMENTS]
    + [{"extra_headers": h} for h in BAD_HEADERS]
    + [
        {"endpoint": "http://127.0.0.1:1/v1"},  # F14: a path would double up with /v1/messages
        {"endpoint": "http://127.0.0.1:1?x=1"},
        {"provider": "gemini"},  # F10
        {"sampling_fields": ["repetition_penalty"], "repetition_penalty": 1.1},
        {"sampling_fields": ["temperature"]},  # listed but null
        {"temperature": 0.5},  # set but not listed
        {"sampling_fields": ["bogus"]},
        {"image_format": "gif"},
    ],
)
def test_cloud_profile_refusals_happen_before_any_ledger_change_or_request(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    double = Double(answering())
    with serving(double):
        with pytest.raises(ValueError):
            cloud_client(tmp_path, cloud_profile(tmp_path, double.port, **changes))
    assert double.seen == [] and not (tmp_path / "calls.json").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {
            "sampling_fields": ["temperature", "top_k", "top_p", "repetition_penalty"],
            "seed": None,
        },  # F9: not all five
        {"thinking_off_wire": {"thinking": {"type": "disabled"}}},
        {"extra_headers": {"anthropic-version": VERSION}},
        {
            "sampling_fields": [],
            "temperature": None,
            "top_k": None,
            "top_p": None,
            "repetition_penalty": None,
            "seed": None,
        },
    ],
)
def test_openai_route_refuses_cloud_fields_and_unlisted_sampling_keys(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        QJudgerClient(openai_profile(tmp_path, 1, **changes), tmp_path, secret=Secret(SENTINEL))
    assert not (tmp_path / "calls.json").exists()


def test_a_latin1_header_value_up_to_the_last_code_point_is_still_accepted_q4() -> None:
    from experiments.aesthetic.qjudger_anthropic import _checked_headers

    assert _checked_headers({"anthropic-version": VERSION, "x-note": "café ÿ"}) == {
        "anthropic-version",
        "x-note",
    }


def test_header_name_case_is_accepted_and_sent_once(tmp_path: Path) -> None:
    double = Double(answering())
    with serving(double):
        client = cloud_client(
            tmp_path, cloud_profile(tmp_path, double.port, extra_headers={"Anthropic-Version": VERSION})
        )
        try:
            client.score({"a": (IMG, "theme")})
        finally:
            client.close()
    assert double.seen[0].header("anthropic-version") == [VERSION]


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        ({"model": "other-model"}, lambda b, h: b["model"] == "other-model"),
        ({"max_tokens": 77}, lambda b, h: b["max_tokens"] == 77),
        (
            {"image_format": "jpeg"},
            lambda b, h: b["messages"][0]["content"][1]["source"]["media_type"] == "image/jpeg",
        ),
        ({"extra_headers": {"anthropic-version": "2099-02-02"}}, lambda b, h: h == ["2099-02-02"]),
        (
            {"thinking_off_wire": {"thinking": {"type": "between_tools"}}},
            lambda b, h: b["thinking"] == {"type": "between_tools"},
        ),
        ({"sampling_fields": ["top_k"], "top_k": 3}, lambda b, h: b["top_k"] == 3),
        (
            {"prompt_source": "fixed", "fixed_prompt": "fixed text"},
            lambda b, h: "fixed text" in json.dumps(b),
        ),
        ({"image_mode": "keep_ratio_max_side", "image_max_side": 2}, lambda b, h: True),
    ],
)
def test_cloud_profile_override_is_observed_on_the_wire(
    tmp_path: Path, changes: dict[str, Any], check: Callable[..., bool]
) -> None:
    double = Double(answering())
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, **changes))
        try:
            client.score({"a": (IMG, "theme")})
        finally:
            client.close()
    assert check(json.loads(double.seen[0].body), double.seen[0].header("anthropic-version"))


# --------------------------------------------------------------------------------- answers (F1, F2) and statuses


@pytest.mark.parametrize(
    "bad",
    [
        {"content": "x"},
        {},
        [],
        b"not json",
        b"\xff\xfe",
        {"content": [{"type": "text"}]},
        {"content": [], "stop_reason": "end_turn"},
    ],
)
def test_malformed_paid_answer_is_a_counted_unscored_result_and_the_run_continues(
    tmp_path: Path, bad: Any
) -> None:
    """F1: MalformedResponse is not a ValueError; the answer was paid for, so it must be a result."""
    double = Double(answering(bad), ledger=tmp_path / "calls.json")
    delivered: dict[str, Any] = {}
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port))
        try:
            results = client.score(
                {"a": (IMG, "theme"), "b": (IMG, "theme")}, on_result=delivered.__setitem__
            )
        finally:
            client.close()
    assert (results["a"].score, results["a"].parse_failed, results["b"].score) == (None, True, 100)
    assert set(delivered) == {"a", "b"} and read_ledger_calls(tmp_path / "calls.json") == 2


@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "stop_sequence", "tool_use", "", None])
def test_only_end_turn_may_score_even_when_the_checklist_text_parses(
    tmp_path: Path, stop: str | None
) -> None:
    """F2: `parse_checklist` is lenient, so the stop reason decides."""
    double = Double(answering(ok_body(GOOD_TEXT, stop)))
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port))
        try:
            result = client.score({"a": (IMG, "theme")})["a"]
        finally:
            client.close()
    assert (result.score, result.parse_failed, result.checklist_json) == (None, True, None)
    assert (result.raw_text, result.stop_reason, result.usage) == (
        GOOD_TEXT,
        stop,
        {"input_tokens": 11, "output_tokens": 7},
    )


@pytest.mark.parametrize(
    ("bad", "raw"),
    [
        (b"not json", "not json"),
        (b"\xff\xfe", "��"),
        ({"content": "x"}, '{"content": "x"}'),
        ({}, "{}"),
        ([], "[]"),
    ],
)
def test_a_paid_body_without_assistant_text_is_kept_in_the_result_q3(
    tmp_path: Path, bad: Any, raw: str
) -> None:
    """Q-3: a parse-failed 200 keeps its whole body text (bounded by the transport limit), never discards it."""
    double = Double(answering(bad), ledger=tmp_path / "calls.json")
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port))
        try:
            result = client.score({"a": (IMG, "theme")})["a"]
        finally:
            client.close()
    assert (result.score, result.parse_failed, result.checklist_json, result.raw_text) == (
        None,
        True,
        None,
        raw,
    )


@pytest.mark.parametrize(
    "content",
    [[{"type": "text", "text": ""}], [], [{"type": "tool_use", "id": "t", "name": "n", "input": {}}]],
    ids=["empty-text", "no-blocks", "non-text-block"],
)
def test_a_paid_answer_with_empty_assistant_text_is_counted_kept_and_never_scored(
    tmp_path: Path, content: list[dict[str, Any]]
) -> None:
    """F-2 (T-P3BATCH6, closed by T-RESID): the adapter reads such a body as text `""`, so it is a parse failure, not a score.

    The attempt is counted before the send, the result reaches `on_result` (the journal), the stop reason and billing
    counts are kept, and `raw_text` is the whole body (an empty text is no assistant text, so a non-text block such as
    `tool_use` is kept, like every other body without text)."""
    ledger = tmp_path / "calls.json"
    double = Double(answering({**ok_body(), "content": content}), ledger=ledger)
    delivered: dict[str, Any] = {}
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port))
        try:
            results = client.score({"a": (IMG, "theme")}, on_result=delivered.__setitem__)
        finally:
            client.close()
    result = results["a"]
    assert (result.score, result.parse_failed, result.checklist_json, result.attempts) == (
        None,
        True,
        None,
        1,
    )
    assert result.raw_text is not None and json.loads(result.raw_text)["content"] == content
    assert (result.stop_reason, result.usage) == ("end_turn", {"input_tokens": 11, "output_tokens": 7})
    assert delivered == {"a": result} and len(double.seen) == 1
    assert read_ledger_calls(ledger) == 1 and double.seen[0].ledger_calls == 1  # counted before it was sent


@pytest.mark.parametrize("status", [204, 302, 400, 401, 402, 403, 404, 413])
def test_non_transient_status_stops_the_run_without_a_score_a_retry_or_a_key_leak(
    tmp_path: Path, status: int
) -> None:
    double = Double(
        lambda i, s: (status, {"error": {"message": f"echo {SENTINEL}"}}), ledger=tmp_path / "calls.json"
    )
    delivered: dict[str, Any] = {}
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, retries=3))
        try:
            with pytest.raises(ValueError, match=f"HTTP {status}") as error:
                client.score({"a": (IMG, "theme")}, on_result=delivered.__setitem__)
        finally:
            client.close()
    assert SENTINEL not in str(error.value) and delivered == {} and len(double.seen) == 1
    assert read_ledger_calls(tmp_path / "calls.json") == 1


@pytest.mark.parametrize("retries", [0, 2])
def test_a_transient_status_that_never_clears_stops_after_exactly_retries_plus_one_attempts_q1(
    tmp_path: Path, retries: int
) -> None:
    """Q-1: `retries` bounds the paid retries; one more would be one extra charged call per unit."""
    double = Double(lambda i, s: (529, {}), ledger=tmp_path / "calls.json")
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, retries=retries), lambda s: None)
        try:
            with pytest.raises(ValueError, match="HTTP 529"):
                client.score({"a": (IMG, "theme")})
        finally:
            client.close()
    assert len(double.seen) == retries + 1 and read_ledger_calls(tmp_path / "calls.json") == retries + 1


def test_transport_failure_after_a_counted_send_is_never_a_score(tmp_path: Path) -> None:
    from curation.vlm.errors import TransportError

    double = Double(lambda i, s: (200, None), ledger=tmp_path / "calls.json")  # the connection is dropped
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port))
        try:
            with pytest.raises(TransportError):
                client.score({"a": (IMG, "theme")})
        finally:
            client.close()
    assert read_ledger_calls(tmp_path / "calls.json") == 1


def test_transient_statuses_retry_with_the_profile_backoff_and_every_attempt_is_counted(
    tmp_path: Path,
) -> None:
    sleeps: list[float] = []
    double = Double(lambda i, s: (529, {}) if i < 2 else (200, ok_body()), ledger=tmp_path / "calls.json")
    with serving(double):
        client = cloud_client(
            tmp_path, cloud_profile(tmp_path, double.port, retries=2, backoff_seconds=3.0), sleeps.append
        )
        try:
            result = client.score({"a": (IMG, "theme")})["a"]
        finally:
            client.close()
    assert (result.attempts, result.score, sleeps) == (3, 100, [3.0, 6.0])
    assert read_ledger_calls(tmp_path / "calls.json") == 3
    assert [s.ledger_calls for s in double.seen] == [1, 2, 3]  # counted before each send


def test_timeout_is_a_transport_failure(tmp_path: Path) -> None:
    from curation.vlm.errors import TransportError

    def slow(index: int, _seen: Seen) -> tuple[int, Any]:
        time.sleep(1.5)
        return 200, ok_body()

    double = Double(slow)
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, timeout_seconds=0.3))
        try:
            with pytest.raises(TransportError):
                client.score({"a": (IMG, "theme")})
        finally:
            client.close()


# ------------------------------------------------------------------------------- budget, concurrency (F5, F11, F13)


def test_one_ledger_is_cumulative_over_smoke_and_pilot_and_stops_at_exactly_the_budget(
    tmp_path: Path,
) -> None:
    double = Double(answering(), ledger=tmp_path / "calls.json")
    with serving(double):
        for count in (4, 76):  # a fresh client per phase, as a separate process would be
            client = cloud_client(
                tmp_path, cloud_profile(tmp_path, double.port, concurrency=2, call_budget=80)
            )
            try:
                client.score({f"{count}:{n}": (IMG, "theme") for n in range(count)})
            finally:
                client.close()
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, concurrency=2, call_budget=80))
        try:
            with pytest.raises(ValueError, match="budget"):
                client.score({"x": (IMG, "theme")})
        finally:
            client.close()
    assert len(double.seen) == 80 and read_ledger_calls(tmp_path / "calls.json") == 80


def test_committed_cloud_examples_share_one_ledger_and_one_budget_inside_decision_319() -> None:
    smoke, pilot = (
        json.loads((HERE / f"profile.cloud-{name}.example.json").read_text(encoding="utf-8"))
        for name in ("smoke", "pilot")
    )
    assert smoke["qjudger"]["ledger"] == pilot["qjudger"]["ledger"]
    assert (
        smoke["qjudger"]["call_budget"] == pilot["qjudger"]["call_budget"] == 80 <= 500
    )  # decisions 319, 347
    assert (smoke["qjudger"]["pilot_items"], smoke["qjudger"]["pilot_repeats"]) == (2, 2)
    assert (pilot["qjudger"]["pilot_items"], pilot["qjudger"]["pilot_repeats"]) == (20, 3)
    assert (
        smoke["qjudger"]["key_file"] == pilot["qjudger"]["key_file"] == ".secrets/claude.api-key"
    )  # decision 233
    for name in ("smoke", "pilot"):
        data = {"smoke": smoke, "pilot": pilot}[name]
        data["qjudger"].update(pilot_items=0, pilot_repeats=0)
        data["paths"].update(score_table="", evidence_report="")
    assert smoke == pilot  # nothing else differs


def test_requests_in_flight_are_all_counted_before_they_are_sent_and_the_budget_holds(tmp_path: Path) -> None:
    """F11(a, b): three requests are held in flight on a barrier; the ledger is read at each receipt."""
    double = Double(answering(), ledger=tmp_path / "calls.json", hold=threading.Barrier(3, timeout=15))
    delivered: dict[str, Any] = {}
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, concurrency=3, call_budget=3))
        try:
            with pytest.raises(ValueError, match="budget"):
                client.score({str(n): (IMG, "theme") for n in range(6)}, on_result=delivered.__setitem__)
        finally:
            client.close()
    assert len(double.seen) == 3 and len(delivered) == 3 and read_ledger_calls(tmp_path / "calls.json") == 3
    assert (
        all((s.ledger_calls or 0) >= 1 for s in double.seen)
        and max(s.ledger_calls or 0 for s in double.seen) == 3
    )


def test_failure_with_requests_in_flight_saves_answers_and_sends_nothing_new(tmp_path: Path) -> None:
    def respond(index: int, _seen: Seen) -> tuple[int, Any]:
        if index == 0:
            return 401, {}
        time.sleep(0.5)  # answered after the 401 has stopped the run
        return 200, ok_body()

    double = Double(respond, ledger=tmp_path / "calls.json", hold=threading.Barrier(3, timeout=15))
    delivered: dict[str, Any] = {}
    with serving(double):
        client = cloud_client(tmp_path, cloud_profile(tmp_path, double.port, concurrency=3))
        try:
            with pytest.raises(ValueError, match="HTTP 401"):
                client.score({str(n): (IMG, "theme") for n in range(6)}, on_result=delivered.__setitem__)
        finally:
            client.close()
    assert len(double.seen) == 3 and len(delivered) == 2 and read_ledger_calls(tmp_path / "calls.json") == 3


def test_a_unit_waiting_to_retry_sends_nothing_after_another_unit_stopped_the_run(tmp_path: Path) -> None:
    """F13: unit B gets 529 while unit A gets 401; B must not re-admit or re-send."""

    def respond(index: int, _seen: Seen) -> tuple[int, Any]:
        return (401, {}) if index == 0 else (529, {}) if index == 1 else (200, ok_body())

    double = Double(respond, ledger=tmp_path / "calls.json", hold=threading.Barrier(2, timeout=15))
    with serving(double):
        profile = cloud_profile(tmp_path, double.port, concurrency=2, retries=2)
        client = cloud_client(
            tmp_path, profile, lambda _: time.sleep(0.5)
        )  # the retry wait outlasts A's stop
        try:
            with pytest.raises(ValueError, match="HTTP 401"):
                client.score({"a": (IMG, "theme"), "b": (IMG, "theme")})
        finally:
            client.close()
    assert len(double.seen) == 2 and read_ledger_calls(tmp_path / "calls.json") == 2


# ----------------------------------------------------------------- journal, resume, report (F6, F7, F12, invariants)

from experiments.aesthetic.judge_pilot import judge_pilot  # noqa: E402
from experiments.aesthetic.profile import load_profile  # noqa: E402
from experiments.aesthetic.test_judge_pilot import Double as ClientDouble  # noqa: E402
from experiments.aesthetic.test_judge_pilot import _paths, _run, _setup  # noqa: E402


def test_cloud_pilot_journals_every_paid_answer_resumes_without_reasking_and_reports_this_runs_charge(
    tmp_path: Path,
) -> None:
    mode = {"first": True}

    def respond(index: int, _seen: Seen) -> tuple[int, Any]:
        if not mode["first"]:
            return 200, ok_body()
        return (200, b"{}") if index == 0 else (200, ok_body()) if index == 1 else (401, {"echo": SENTINEL})

    double = Double(respond)
    with serving(double):
        profile, data = _setup(tmp_path, items=2, repeats=2)
        data["qjudger"].update(
            json.loads((HERE / "profile.cloud-pilot.example.json").read_text(encoding="utf-8"))["qjudger"],
            endpoint=f"http://127.0.0.1:{double.port}",
            model="double-model",
            pilot_items=2,
            pilot_repeats=2,
            concurrency=1,
            call_budget=20,
            retries=0,
            extra_headers={"anthropic-version": VERSION},
            ledger="data/aesthetic/state/qjudger-calls.json",
        )
        profile.write_text(json.dumps(data), encoding="utf-8")
        (tmp_path / "experiments/aesthetic").mkdir(parents=True)
        (tmp_path / "experiments/aesthetic/qjudger_prompts.json").write_bytes(
            (HERE / "qjudger_prompts.json").read_bytes()
        )
        (tmp_path / ".secrets").mkdir()
        (tmp_path / ".secrets/claude.api-key").write_text(
            SENTINEL, encoding="utf-8"
        )  # owned dummy, never a real key
        ledger = tmp_path / "data/aesthetic/state/qjudger-calls.json"
        ledger.write_text('{"calls": 7}', encoding="utf-8")
        table, journal, output = _paths(tmp_path, data)
        with pytest.raises(ValueError, match="HTTP 401") as error:
            judge_pilot(load_profile(profile, tmp_path), profile, tmp_path)
        assert SENTINEL not in str(error.value) and not table.exists() and not output.exists()
        assert (
            len(list(journal.glob("u*.json"))) == 2 and read_ledger_calls(ledger) == 10
        )  # 3 sent, the 4th never
        unit = json.loads((journal / "u00000000-0000.json").read_text(encoding="utf-8"))
        assert (unit["score"], unit["parse_failed"], unit["raw_text"], unit["stop_reason"]) == (
            None,
            True,
            "{}",  # Q-3: the paid body with no assistant text is kept
            None,
        )
        mode["first"] = False
        double.seen.clear()
        report = judge_pilot(load_profile(profile, tmp_path), profile, tmp_path)
    assert len(double.seen) == 2  # only the two unfinished units are asked again
    assert (report["resumed_units"], report["ledger_calls_before"], report["ledger_calls_after"]) == (
        2,
        10,
        12,
    )
    assert (
        report["ledger_calls_delta"] == len(double.seen) == 2
    )  # F7: this run's charge, not the cumulative total
    assert (report["parse_rate"], report["stop_reasons"], report["usage_units"]) == (0.75, {"end_turn": 3}, 3)
    assert (
        report["usage_totals"] == {"input_tokens": 33, "output_tokens": 21}
        and report["provider"] == "anthropic"
    )
    for path in tmp_path.rglob("*"):
        if path.is_file() and ".secrets" not in path.parts:
            assert SENTINEL.encode() not in path.read_bytes(), (
                path
            )  # the key is in no journal, table or report


def test_repeat_pair_spearman_is_reported_for_decision_320(tmp_path: Path) -> None:
    profile, _data = _setup(tmp_path, items=3, repeats=2)

    report = _run(
        tmp_path, profile, ClientDouble()
    )  # the double scores each item by its index in every repeat
    assert report["repeat_rank_correlation"] == pytest.approx(1)


def _journal_after_a_stop(tmp_path: Path) -> tuple[Path, Path]:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, ClientDouble(fail_after=2))
    return profile, _paths(tmp_path, data)[1]


@pytest.mark.parametrize(
    "tamper",
    [
        lambda u: u.pop("attempts"),  # a required key is still required (F12)
        lambda u: u.update(foreign=1),
        lambda u: u.update(usage={"input_tokens": -1, "output_tokens": 1}),
        lambda u: u.update(usage={"input_tokens": 1, "output_tokens": 1, "extra": 1}),
        lambda u: u.update(usage={"input_tokens": True, "output_tokens": 1}),
        lambda u: u.update(stop_reason=5),
        lambda u: u.pop("stop_reason"),  # one optional key without the other
    ],
)
def test_journal_validator_stays_strict_for_the_new_keys(
    tmp_path: Path, tamper: Callable[[dict[str, Any]], Any]
) -> None:
    profile, journal = _journal_after_a_stop(tmp_path)
    unit_path = journal / "u00000000-0000.json"
    unit = json.loads(unit_path.read_text(encoding="utf-8"))
    tamper(unit)
    unit_path.write_text(json.dumps(unit), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        _run(tmp_path, profile, ClientDouble())


def test_journal_of_an_earlier_run_without_the_new_keys_still_loads(tmp_path: Path) -> None:
    profile, journal = _journal_after_a_stop(tmp_path)
    for unit_path in journal.glob("u*.json"):
        unit = json.loads(unit_path.read_text(encoding="utf-8"))
        del unit["usage"], unit["stop_reason"]
        unit_path.write_text(json.dumps(unit), encoding="utf-8")
    assert _run(tmp_path, profile, ClientDouble())["resumed_units"] == 2


def test_editing_the_profile_after_a_stop_is_refused_instead_of_silently_respending(tmp_path: Path) -> None:
    """F6: the journal is bound to the profile bytes; the run guide forbids edits between smoke and pilot."""
    profile, journal = _journal_after_a_stop(tmp_path)
    data = json.loads(profile.read_text(encoding="utf-8"))
    data["qjudger"]["timeout_seconds"] = 999
    profile.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="different inputs"):
        _run(tmp_path, profile, ClientDouble())
    assert len(list(journal.glob("u*.json"))) == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("provider", "gemini"), ("concurrency", 0), ("call_budget", 0), ("retries", -1), ("timeout_seconds", 0),
        ("backoff_seconds", 0), ("max_tokens", 0), ("model", "deploy_required"), ("endpoint", "http://example.org"),
        ("endpoint", "https://api.example.org/v1"), ("key_file", "elsewhere.key"), ("ledger", "data/other/calls.json"),
        ("extra_headers", {}), ("thinking_off_wire", None), ("sampling_fields", None), ("image_format", "webp"),
    ],
)  # fmt: skip
def test_profile_load_refuses_bad_cloud_values(tmp_path: Path, key: str, value: Any) -> None:
    from experiments.aesthetic.test_profile import _ready_profile

    data = _ready_profile()
    data["qjudger"].update(
        json.loads((HERE / "profile.cloud-pilot.example.json").read_text(encoding="utf-8"))["qjudger"],
        endpoint="https://api.example.org",
        model="m",
        extra_headers={"anthropic-version": VERSION},
    )
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(path, tmp_path)["qjudger"]["provider"] == "anthropic"  # the control loads
    if value is None:
        del data["qjudger"][key]
    else:
        data["qjudger"][key] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path, tmp_path)
