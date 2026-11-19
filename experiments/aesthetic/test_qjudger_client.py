"""Labelled loopback HTTP double; never contacts a live model."""

import base64
import io
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.vlm.errors import TransportError
from curation.vlm.secret import Secret
from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.locking import owned_lock
from experiments.aesthetic.qjudger_client import (
    QJudgerClient,
    count_results,
    read_ledger_calls,
    read_ledger_calls_locked,
)


def test_http_double_body_retry_budget_and_parse_failure(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            payload: Any
            if len(calls) == 1:
                status, payload = 400, {"error": {"param": "top_k"}}
            elif len(calls) == 2:
                status, payload = 503, {}
            elif len(calls) == 3:
                status, payload = (
                    200,
                    {"choices": [{"message": {"content": '{"Composition": {"score": 2}}'}}]},
                )
            else:
                status, payload = 200, {"choices": [{"message": {"content": "invalid"}}]}
            encoded = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1",
        model="double",
        concurrency=1,
        call_budget=4,
        prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
        ledger=tmp_path / "calls.json",
    )
    dummy = tmp_path / "dummy.key"
    dummy.write_text("owned-test-key", encoding="utf-8")
    client = QJudgerClient(
        profile, tmp_path, secret=Secret(dummy.read_text(encoding="utf-8")), sleep=lambda _: None
    )
    try:
        image = Image.new("RGB", (3, 2))
        first = client.score({"a": (image, "theme")})["a"]
        assert (first.score, first.parse_failed, first.attempts) == (100, False, 3)
        assert first.warnings == ("PARAM_UNSUPPORTED: top_k",)
        assert "top_k" not in calls[1]
        assert calls[0]["chat_template_kwargs"] == {"enable_thinking": False}
        messages = calls[0]["messages"]
        assert messages[0]["role"] == "system"
        parts = messages[1]["content"]
        assert [part["type"] for part in parts] == ["text", "image_url", "text"]
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        profile["image_format"] = "jpeg"
        second = client.score({"b": (image, "theme")})
        assert calls[3]["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert second["b"].parse_failed
        assert count_results(second) == {"parse_failures": 1, "unscored_images": 1}
        with pytest.raises(ValueError, match="budget"):
            client.score({"c": (image, "theme")})
        replacement = QJudgerClient(profile, tmp_path, secret=Secret(dummy.read_text(encoding="utf-8")))
        try:
            with pytest.raises(ValueError, match="budget"):
                replacement.score({"d": (image, "theme")})
        finally:
            replacement.close()
    finally:
        client.close()
        stop_server(server, thread, 30)


def test_raw_text_and_sent_size_are_kept_and_keep_ratio_sends_1024x512(tmp_path: Path) -> None:
    """Loopback double: raw assistant text is returned verbatim; the decoded request image is the sent size."""
    sent: list[bytes] = []
    answers = iter(
        [
            '  note {"Composition": {"score": 2}} tail é\n',  # not pure JSON: the raw text stays verbatim
            "no checklist here",
            None,  # a body without string content
        ]
    )

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            url = body["messages"][1]["content"][1]["image_url"]["url"]
            sent.append(base64.b64decode(url.split(",", 1)[1]))
            encoded = json.dumps({"choices": [{"message": {"content": next(answers)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1",
        model="double",
        concurrency=1,
        call_budget=5,
        prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
        ledger=tmp_path / "calls.json",
        image_mode="keep_ratio_max_side",
        image_max_side=1024,
        image_format="png",
    )
    client = QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"), sleep=lambda _: None)
    try:
        image = Image.new("RGB", (2000, 1000))
        first = client.score({"a": (image, "theme")})["a"]
        assert first.raw_text == '  note {"Composition": {"score": 2}} tail é\n'
        assert first.checklist_json == '{"Composition": {"score": 2}}'
        assert (first.score, first.parse_failed, first.image_size) == (100, False, (1024, 512))
        with Image.open(io.BytesIO(sent[0])) as decoded:
            assert decoded.size == (1024, 512)
        second = client.score({"b": (image, "theme")})["b"]
        assert (second.raw_text, second.checklist_json, second.parse_failed) == (
            "no checklist here",
            None,
            True,
        )
        third = client.score({"c": (image, "theme")})["c"]
        assert (third.raw_text, third.parse_failed, third.image_size) == (None, True, (1024, 512))
    finally:
        client.close()
        stop_server(server, thread, 30)


def test_timeout_stops_the_batch_and_keeps_finished_results(tmp_path: Path) -> None:
    calls = 0

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            nonlocal calls
            self.rfile.read(int(self.headers["Content-Length"]))
            calls += 1
            if calls > 1:
                time.sleep(1.5)  # outlast the 0.3 s request deadline
            encoded = json.dumps({"choices": [{"message": {"content": '{"Composition": {"score": 2}}'}}]})
            self.send_response(200)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            try:
                self.wfile.write(encoded.encode())
            except OSError:
                pass

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1",
        model="double",
        concurrency=1,
        timeout_seconds=0.3,
        retries=0,
        call_budget=10,
        prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
        ledger=tmp_path / "calls.json",
    )
    client = QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"), sleep=lambda _: None)
    delivered: list[str] = []
    try:
        image = Image.new("RGB", (3, 2))
        images = {key: (image, "theme") for key in ("a", "b", "c")}
        with pytest.raises(TransportError):
            client.score(images, on_result=lambda key, _result: delivered.append(key))
        # "a" finished and was delivered; "b" timed out; "c" never started, so no budget was spent on it.
        assert delivered == ["a"]
        assert json.loads((tmp_path / "calls.json").read_text(encoding="utf-8")) == {"calls": 2}
    finally:
        client.close()
        stop_server(server, thread, 30)


def _admission_client(tmp_path: Path, timeout_seconds: float) -> QJudgerClient:
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        timeout_seconds=timeout_seconds,
        call_budget=10,
        prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
        ledger=tmp_path / "calls.json",
    )
    return QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"))


@pytest.mark.parametrize(("timeout_seconds", "admitted"), [(20.0, True), (0.2, False)])
def test_admission_waits_for_another_process_sharing_the_ledger_up_to_the_request_timeout(
    tmp_path: Path, timeout_seconds: float, admitted: bool
) -> None:
    """A second run (the other stage, or a second process) holds the ledger lock briefly: wait, then refuse."""
    client = _admission_client(tmp_path, timeout_seconds)
    held, release = threading.Event(), threading.Event()

    def other_run() -> None:  # a separate descriptor, as another process would hold
        with owned_lock(tmp_path / "calls.json.lock"):
            held.set()
            release.wait(30)

    holder = threading.Thread(target=other_run)
    holder.start()
    try:
        assert held.wait(30)
        threading.Timer(0.5, release.set).start()
        if admitted:
            client._admit()
            assert json.loads((tmp_path / "calls.json").read_text(encoding="utf-8")) == {"calls": 1}
        else:
            with pytest.raises(FileExistsError, match="held by a running process"):
                client._admit()
            assert not (tmp_path / "calls.json").exists()  # a refused admission charges nothing
    finally:
        release.set()
        holder.join(60)
        client.close()
        assert not holder.is_alive(), "the lock holder thread did not finish"


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows refuses to replace a file that is open for reading"
)
def test_an_open_read_handle_makes_the_admission_replace_fail_on_windows(tmp_path: Path) -> None:
    """T-CIFIX5 mechanism (CI run 44479574318): why every ledger reader must hold the ledger lock."""
    client = _admission_client(tmp_path, 1.0)
    (tmp_path / "calls.json").write_text('{"calls": 1}', encoding="utf-8")
    try:
        with (tmp_path / "calls.json").open("rb"), pytest.raises(PermissionError):
            client._admit()
        client._admit()  # the handle is closed: the same admission now succeeds
        assert read_ledger_calls(tmp_path / "calls.json") == 2
    finally:
        client.close()


def test_locked_ledger_read_waits_for_a_writer_inside_its_critical_section(tmp_path: Path) -> None:
    ledger = tmp_path / "calls.json"
    ledger.write_text('{"calls": 1}', encoding="utf-8")
    held, release = threading.Event(), threading.Event()

    def writer() -> None:  # an admitting run: holds the lock, replaces the ledger, then lets go
        with owned_lock(tmp_path / "calls.json.lock"):
            held.set()
            release.wait(30)
            ledger.write_text('{"calls": 2}', encoding="utf-8")

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        assert held.wait(30)
        threading.Timer(0.3, release.set).start()
        assert read_ledger_calls_locked(ledger, wait_seconds=20) == 2  # after the writer, never the stale 1
        assert release.is_set()
    finally:
        release.set()
        thread.join(60)
        assert not thread.is_alive(), "the lock holder thread did not finish"


def test_locked_ledger_read_refuses_after_the_wait_and_reads_zero_without_a_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "calls.json"
    assert read_ledger_calls_locked(ledger, wait_seconds=1.0) == 0 and not ledger.exists()
    ledger.write_text('{"calls": 5}', encoding="utf-8")
    with owned_lock(tmp_path / "calls.json.lock"):
        with pytest.raises(FileExistsError, match="held by a running process"):
            read_ledger_calls_locked(ledger, wait_seconds=0.2)
    assert read_ledger_calls_locked(ledger, wait_seconds=0.2) == 5


def test_locked_ledger_read_of_a_missing_directory_is_zero_and_creates_nothing(tmp_path: Path) -> None:
    """F-1: a resumed run with nothing pending reads 0 before and after; a reader never creates a directory."""
    ledger = tmp_path / "absent" / "calls.json"
    assert read_ledger_calls_locked(ledger, wait_seconds=0.2) == 0
    assert not (tmp_path / "absent").exists() and list(tmp_path.iterdir()) == []
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert (
        read_ledger_calls_locked(blocker / "calls.json", wait_seconds=0.2) == 0
    )  # parent is not a directory
    assert blocker.read_text(encoding="utf-8") == "x" and sorted(p.name for p in tmp_path.iterdir()) == [
        "file"
    ]
    present = (
        tmp_path / "state"
    )  # the directory exists, the ledger file does not yet: the first admission may run
    present.mkdir()
    with owned_lock(present / "calls.json.lock"):
        with pytest.raises(
            FileExistsError, match="held by a running process"
        ):  # a timeout raises, never reads 0
            read_ledger_calls_locked(present / "calls.json", wait_seconds=0.2)


def test_admission_still_refuses_a_missing_ledger_directory_before_any_request(tmp_path: Path) -> None:
    """F-1: the reader's 0 does not weaken the writer: no call is admitted without the ledger directory."""
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    profile.update(
        endpoint="http://127.0.0.1:1/v1",
        model="double",
        concurrency=1,
        call_budget=4,
        prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
        ledger=tmp_path / "absent" / "calls.json",
    )
    client = QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"), sleep=lambda _: None)
    try:
        with pytest.raises(ValueError, match="regular project state path"):
            client.score({"a": (Image.new("RGB", (3, 2)), "theme")})
    finally:
        client.close()
    assert not (tmp_path / "absent").exists()


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("provider", None, "provider"),
        ("provider", "unknown", "provider"),
        (
            "provider",
            "anthropic",
            "repetition_penalty",
        ),  # the cloud route needs its own fields (test_qjudger_anthropic)
        ("provider", "gemini", "provider"),
        ("thinking", True, "thinking"),
        ("call_budget", None, "budget"),
        ("key_file", None, "key file"),
    ],
)
def test_judge_refuses_unsupported_or_missing_settings(
    tmp_path: Path, key: str, value: Any, message: str
) -> None:
    profile = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
        "qjudger"
    ]
    if value is None:
        del profile[key]
    else:
        profile[key] = value
    with pytest.raises(ValueError, match=message):
        QJudgerClient(profile, tmp_path, secret=Secret("owned-test-key"))
