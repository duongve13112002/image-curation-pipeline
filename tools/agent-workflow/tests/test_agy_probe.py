"""Offline tests of the live agy probe modes (`agy_probe.py`, T-AGYVER): the probe-only version override, the contract
comparison of a captured job and the capture hook. Live behaviour of agy is NOT proven here: the records below are
synthetic dictionaries in the shape the T-AGYPEER probe measured on agy 1.5.16 (the live results are in the task file)."""

from __future__ import annotations

import base64
import contextlib
import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import agy_backend as ab  # noqa: E402  (the module `live_gate` imports by name)

spec = importlib.util.spec_from_file_location("agy_probe_t", TOOLS / "agy_probe.py")
assert spec is not None and spec.loader is not None
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
guard = probe.load_guard()
CONV = "55555555-5555-4555-8555-555555555555"


def record(mode: str, step: int, name: str, args: dict[str, Any], **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "conversationId": CONV,
        "cwd": "C:/w",
        "hookEventName": "PreToolUse" if mode == "pre" else "PostToolUse",
        "stepIdx": step,
        "toolCall": {"id": f"call_{step}", "name": name, "args": args},
        "workspacePaths": ["C:/w"],
        "modelName": "m",
    }
    data.update(over)
    return {"mode": mode, "raw": json.dumps(data)}


def with_bytes(rec: dict[str, Any]) -> dict[str, Any]:
    """TEST FIXTURE: a synthetic record as `CAPTURE_HOOK` logs it, the exact stdin bytes (`raw_b64`)
    beside the text view. A synthetic `raw` is UTF-8 text, so its bytes are its UTF-8 encoding. A record that
    already carries `raw_b64` (logged by the real hook) is kept as it is."""
    if "raw_b64" in rec or not isinstance(rec.get("raw"), str):
        return rec
    return {**rec, "raw_b64": base64.b64encode(rec["raw"].encode("utf-8")).decode("ascii")}


def measure(records: list[dict[str, Any]], parsed: dict[str, Any], g: Any, version: str) -> Any:
    return probe.measure_capture([with_bytes(r) for r in records], parsed, g, version)


def good() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    calls = [
        (2, "read_file", {"Path": "C:/w/big.txt"}),
        (3, "read_file", {"Path": "C:/w/big.txt", "StartLine": 10, "EndLine": 20}),
        (4, "write_file", {"Path": "C:/w/new.txt", "Content": "probe", "Overwrite": True}),
        (5, "run_command", {"CommandLine": "python --version", "WaitMsBeforeAsync": 500}),
        # agybuild's guard also measures these two tools (B'): a full capture covers them too
        (6, "edit_file", {"Path": "C:/w/new.txt", "Target": "probe", "Replacement": "done"}),
        (8, "update_steps", {"steps": []}),
        # T-AGYTOOLS: the measured web search contract (N224 row 1)
        (9, "search_web", {"query": "mx-M0 capture"}),
    ]
    records = []
    for step, name, args in calls:
        records.append(record("pre", step, name, args))
        records.append(record("post", step, name, args, error="x"))
    parsed = {"steps": {s: {"tool": n, "states": [], "errors": []} for s, n, _ in calls}}
    return records, parsed


def test_matching_capture_has_no_difference() -> None:
    records, parsed = good()
    measured = measure(records, parsed, guard, "1.5.20")
    assert measured["diffs"] == [] and measured["unmeasured"] == []
    assert measured["post_extra_keys"] == ["error"]
    assert ("EndLine", "Path", "StartLine") in measured["tools"]["read_file"]


def mutate(fn: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    records, parsed = good()
    records, parsed = copy.deepcopy(records), copy.deepcopy(parsed)
    fn(records, parsed)
    return records, parsed


def patch(index: int, **keys: Any) -> Any:
    def apply(records: list[dict[str, Any]], parsed: dict[str, Any]) -> None:
        data = json.loads(records[index]["raw"])
        for k, v in keys.items():
            if v is None:
                data.pop(k, None)
            else:
                data[k] = v
        records[index]["raw"] = json.dumps(data)

    return apply


def with_call(index: int, name: str | None = None, **args: Any) -> Any:
    def apply(records: list[dict[str, Any]], parsed: dict[str, Any]) -> None:
        data = json.loads(records[index]["raw"])
        if name:
            data["toolCall"]["name"] = name
        for k, v in args.items():
            if v is None:
                data["toolCall"]["args"].pop(k, None)
            else:
                data["toolCall"]["args"][k] = v
        records[index]["raw"] = json.dumps(data)

    return apply


@pytest.mark.parametrize(
    ("fn", "needle"),
    [
        (patch(0, newKey=1), "new stdin keys"),
        (patch(0, cwd=None), "missing stdin keys"),
        (patch(0, hookEventName="BeforeTool"), "hookEventName"),
        (patch(0, stepIdx=9), "!= stream"),
        (with_call(0, name="view_file"), "not in TOOL_ARGS"),
        (with_call(6, NotificationTimeoutSeconds=30), "new args ['NotificationTimeoutSeconds']"),
        # `ByteOffset` is a measured read_file key on agybuild (N215); an unmeasured key still reports
        (with_call(2, Encoding="utf-8"), "new args ['Encoding']"),
        (with_call(4, Content=None), "missing required args"),
        (lambda r, p: r[0].update(raw="not json"), "unparsable input"),
        (
            lambda r, p: p["steps"].update({7: {"tool": "list_dir", "states": [], "errors": []}}),
            "!= stream",
        ),
    ],
)
def test_every_contract_difference_is_reported(fn: Any, needle: str) -> None:
    records, parsed = mutate(fn)
    diffs = measure(records, parsed, guard, "1.5.20")["diffs"]
    assert any(needle in d for d in diffs), diffs


def test_capture_compares_with_the_version_row() -> None:
    """T-AGYGUARD522 (P7): the capture diff reads the guard's per-version table, never a loosened copy: the 1.5.22
    keys are clean only under 1.5.22, an extra key differs under either, an unmeasured version is a difference."""
    records, parsed = good()
    for rec in records:
        data = json.loads(rec["raw"])
        data["rootConversationId"] = CONV
        if data["hookEventName"] == "PostToolUse":
            data["result"] = "tool output"
        rec["raw"] = json.dumps(data)
    measured = measure(records, parsed, guard, "1.5.22")
    assert measured["diffs"] == []
    assert measured["post_extra_keys"] == ["error", "result", "rootConversationId"]
    old = measure(records, parsed, guard, "1.5.20")["diffs"]
    assert "pre: new stdin keys ['rootConversationId']" in old
    assert "post: new stdin keys ['result', 'rootConversationId']" in old
    records[0]["raw"] = json.dumps({**json.loads(records[0]["raw"]), "subagentId": "x"})
    new = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "pre: new stdin keys ['subagentId']" in new
    unknown = measure(*good(), guard, "1.5.21")["diffs"]
    assert unknown[0] == "no measured hook contract for agy 1.5.21"


def records522() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The 1.5.22 shape of `good()`: both events carry the root id, post records `result`; the read steps reached
    DONE (the capture hook allows them), the denied ones ERROR."""
    records, parsed = good()
    for rec in records:
        data = json.loads(rec["raw"])
        data["rootConversationId"] = CONV
        if rec["mode"] == "post":
            data["result"] = "tool output"
        rec["raw"] = json.dumps(data)
    for step in parsed["steps"].values():
        step["states"] = ["DONE"] if step["tool"] == "read_file" else ["ERROR"]
    return records, parsed


@pytest.mark.parametrize(
    ("index", "key", "value", "reason"),
    [
        # inputs a loose matcher would accept but the guard denies
        (1, "rootConversationId", "33333333-3333-4333-8333-333333333333", "root conversation id"),
        (1, "rootConversationId", 7, "root conversation id"),
        (1, "error", False, "error is not a string"),
        (1, "result", {}, "result is not a string"),
        (1, "result", "x" * guard.MAX_INPUT_BYTES, "hook input too large"),
        # `result` is a post key only; a pre record carrying it differs under 1.5.22
        (0, "result", "pre output", "outside the measured contract"),
        (0, "conversationId", "not-a-uuid", "conversation id is not canonical"),
        (0, "stepIdx", True, "step index"),
        (
            0,
            "toolCall",
            {"id": "", "name": "read_file", "args": {"Path": "C:/w/big.txt"}},
            "call id",
        ),
    ],
)
def test_capture_differs_wherever_the_guard_denies(
    index: int, key: str, value: Any, reason: str
) -> None:
    """Every record passes through the guard's own parser and envelope check (the same functions,
    with the same byte cap); each input the guard denies is a difference, never a match."""
    records, parsed = records522()
    assert measure(records, parsed, guard, "1.5.22")["diffs"] == []  # control
    data = json.loads(records[index]["raw"])
    data[key] = value
    records[index]["raw"] = json.dumps(data)
    measured = measure(records, parsed, guard, "1.5.22")
    assert any(reason in d for d in measured["diffs"]), measured["diffs"]
    assert probe.capture_exit([], measured["diffs"], measured["unmeasured"]) == probe.EXIT_DIFFERS


def test_capture_uses_the_guard_function_not_a_copy() -> None:
    """Decision 672: the probe's envelope verdict is the guard module's function, so a change of the
    guard's check changes the probe's result (a copy in the probe could drift)."""
    records, parsed = records522()
    changed = probe.load_guard()

    def stricter(data: Any, mode: str, version: str, row: Any = None) -> Any:
        raise changed.Denied("guard-side sentinel")

    changed.check_envelope = stricter
    assert any(
        "guard-side sentinel" in d for d in measure(records, parsed, changed, "1.5.22")["diffs"]
    )
    raw = records[0]["raw"].replace('"stepIdx"', '"stepIdx": 2, "stepIdx"', 1)
    records[0]["raw"] = raw  # a duplicate key: the guard's strict parser refuses it
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert any("duplicate JSON key" in d for d in diffs), diffs


@pytest.mark.parametrize(
    ("drop", "needle"),
    [
        ("all", "post contract unmeasured"),
        ("one", "without a PostToolUse record [(2, 'read_file')]"),
        # no step completed and no post record: the post contract was still never measured
        ("all-none-completed", "holds no PostToolUse record"),
    ],
)
def test_completed_calls_need_a_post_record(drop: str, needle: str) -> None:
    """A completed tool call without its PostToolUse record leaves the post contract
    unmeasured, which is a difference; so is a capture with no post record at all."""
    records, parsed = records522()
    if drop.startswith("all"):
        records = [r for r in records if r["mode"] == "pre"]
    else:
        del records[1]  # the post record of step 2, a DONE read
    if drop == "all-none-completed":
        for step in parsed["steps"].values():
            step["states"] = ["ERROR"]
    measured = measure(records, parsed, guard, "1.5.22")
    assert any(needle in d for d in measured["diffs"]), measured["diffs"]
    assert probe.capture_exit([], measured["diffs"], measured["unmeasured"]) == probe.EXIT_DIFFERS


def test_capture_reports_a_guard_denied_call_shape() -> None:
    """An extra `toolCall` key is a difference through the guard's `call_shape`, besides the
    probe's own key listing."""
    records, parsed = records522()
    data = json.loads(records[0]["raw"])
    data["toolCall"]["extra"] = 1
    records[0]["raw"] = json.dumps(data)
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 0 (pre): the guard denies it: tool call has an unexpected shape" in diffs, diffs


def hook_logged(tmp_path: Path, mode: str, wire: bytes) -> dict[str, Any]:
    """The record the real `CAPTURE_HOOK` logs for stdin `wire` (a subprocess, as agy runs it)."""
    script, log = tmp_path / "h.py", tmp_path / "log.jsonl"
    script.write_text(probe.CAPTURE_HOOK, encoding="utf-8")
    subprocess.run(
        [sys.executable, "-B", "-I", str(script), mode, str(log), str(tmp_path / "none")],
        input=wire,
        capture_output=True,
        check=True,
        timeout=120,
    )
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    return dict(json.loads(lines[0]))


def padded(data: dict[str, Any], size: int, ending: bytes, filler: str) -> bytes:
    """`data` as JSON (non-ASCII kept as UTF-8 bytes) plus `ending`, its `result` padded to exactly `size` bytes."""
    base = len(json.dumps({**data, "result": ""}, ensure_ascii=False).encode()) + len(ending)
    room, unit = size - base, len(filler.encode())
    text = filler * (room // unit) + "x" * (room % unit)
    wire = json.dumps({**data, "result": text}, ensure_ascii=False).encode() + ending
    assert len(wire) == size
    return wire


@pytest.mark.parametrize("over", [0, 1], ids=["at-cap", "cap-plus-one"])
@pytest.mark.parametrize(
    ("ending", "filler"),
    [(b"\r\n", "x"), (b"", "é"), (b"\r\n", "é")],
    ids=["crlf", "non-ascii", "crlf-non-ascii"],
)
def test_capture_judges_the_exact_wire_bytes(
    tmp_path: Path, over: int, ending: bytes, filler: str
) -> None:
    """The capture hook logs the exact stdin bytes, and the probe applies
    the guard's byte cap to those bytes. A CRLF or non-ASCII input of exactly `MAX_INPUT_BYTES` matches; one byte more
    is denied by the guard and is a difference (text-mode stdin once dropped the CR and matched)."""
    records, parsed = records522()
    wire = padded(json.loads(records[1]["raw"]), guard.MAX_INPUT_BYTES + over, ending, filler)
    denied = pytest.raises(guard.Denied, match="too large") if over else contextlib.nullcontext()
    with denied:  # the guard's own verdict on the same bytes
        guard.check_envelope(guard.parse_input(wire), "post", "1.5.22")
    records[1] = hook_logged(tmp_path, "post", wire)
    assert base64.b64decode(records[1]["raw_b64"]) == wire
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    if over:
        assert "record 1: stdin is refused by the guard: hook input too large" in diffs, diffs
    else:
        assert diffs == []


def test_a_record_without_its_exact_bytes_is_a_difference() -> None:
    """Only the logged bytes are judged; a text-only record (an older hook) is a difference."""
    records, parsed = records522()
    diffs = probe.measure_capture(records, parsed, guard, "1.5.22")["diffs"]
    assert any("exact stdin bytes" in d for d in diffs), diffs
    records = [with_bytes(r) for r in records]
    records[0]["raw_b64"] = "not base64!"
    diffs = probe.measure_capture(records, parsed, guard, "1.5.22")["diffs"]
    assert any(d.startswith("record 0: raw_b64 is not base64") for d in diffs), diffs


def test_the_verdict_judges_the_logged_bytes_not_the_text_view(tmp_path: Path) -> None:
    """Stdin whose bytes are invalid UTF-8 inside a JSON string has a clean text view (`raw`, with
    U+FFFD) that the guard would admit; the real hook logs the exact bytes and the verdict is the guard's denial of
    those bytes."""
    records, parsed = records522()
    data = {**json.loads(records[1]["raw"]), "result": "MARK"}
    wire = json.dumps(data).encode().replace(b'"MARK"', b'"\xff"')
    records[1] = hook_logged(tmp_path, "post", wire)
    assert base64.b64decode(records[1]["raw_b64"], validate=True) == wire
    view = guard.check_envelope(guard.parse_input(records[1]["raw"].encode()), "post", "1.5.22")
    assert view[1] == data["stepIdx"]  # the text view alone passes the guard
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 1: stdin is refused by the guard: unparsable input: UnicodeDecodeError" in diffs


def test_a_garbage_text_view_with_good_bytes_is_no_difference() -> None:
    """Only `raw_b64` is judged, so an unparsable text view beside valid bytes changes
    nothing, and valid text beside denied bytes is a difference."""
    records, parsed = records522()
    records = [with_bytes(r) for r in records]
    records[1]["raw"] = "not json"
    assert measure(records, parsed, guard, "1.5.22")["diffs"] == []
    records[1] = with_bytes({"mode": "post", "raw": json.dumps({"stepIdx": 1})})
    records[1]["raw"] = records522()[0][1]["raw"]
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 1 (post): the guard denies it: hook input outside the measured contract" in diffs


@pytest.mark.parametrize("damage", ["!", " ", "\n", "-", "=", "*"])
def test_raw_b64_is_decoded_strictly(damage: str) -> None:
    """`validate=True`: a non-alphabet character or padding inside valid base64 is a difference (a lenient decoder
    drops the character and judges the same bytes)."""
    records, parsed = records522()
    records = [with_bytes(r) for r in records]
    good_b64 = records[0]["raw_b64"]
    records[0]["raw_b64"] = good_b64[:8] + damage + good_b64[8:]
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 0: raw_b64 is not base64" in diffs, diffs


@pytest.mark.parametrize(
    "bad",
    ["e30", "e30==", "e30=e", "é30=", "é", "e30\x00"],
    ids=["missing-pad", "extra-pad", "data-after-pad", "non-ascii-tail", "non-ascii-only", "nul"],
)
def test_raw_b64_padding_and_non_ascii_faults_are_differences(bad: str) -> None:
    """A missing or surplus padding and a non-ASCII string are differences, never a raise: `b64decode` signals a
    non-ASCII string with `UnicodeEncodeError` (a `ValueError`, not `binascii.Error`), and auto-padding the input would
    judge bytes the hook never logged."""
    records, parsed = records522()
    records = [with_bytes(r) for r in records]
    records[0]["raw_b64"] = bad
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 0: raw_b64 is not base64" in diffs, diffs


@pytest.mark.parametrize(
    "rec",
    [
        {"mode": [], "raw_b64": "e30="},
        {"mode": {"pre": 1}, "raw_b64": "e30="},
        {"mode": 1, "raw_b64": "e30="},
        {"mode": None, "raw_b64": "e30="},
        {"mode": "pre", "raw_b64": ["e30="]},
        [],
        "pre",
        5,
        None,
    ],
)
def test_a_malformed_record_envelope_is_a_difference(rec: Any) -> None:
    """An unhashable `mode` or a record that is not an object is a difference, never a raise."""
    records, parsed = records522()
    records = [with_bytes(r) for r in records]
    records[0] = rec
    measured = probe.measure_capture(records, parsed, guard, "1.5.22")
    assert any(d.startswith("record 0: ") for d in measured["diffs"]), measured["diffs"]
    assert probe.capture_exit([], measured["diffs"], measured["unmeasured"]) == probe.EXIT_DIFFERS


class RaisingGuard:
    """TEST DOUBLE: the real guard module with one function raising a non-`Denied`
    exception, which no real input reaches; the guard's `main` denies on any exception, so the probe must too."""

    def __init__(self, failing: str) -> None:
        self.failing = failing

    def __getattr__(self, name: str) -> Any:
        if name == self.failing:

            def fail(*_: Any) -> Any:
                raise RuntimeError("double")

            return fail
        return getattr(guard, name)


@pytest.mark.parametrize("failing", ["check_envelope", "call_identity", "call_shape"])
def test_a_guard_function_failing_closed_is_a_difference(failing: str) -> None:
    records, parsed = records522()
    diffs = measure(records, parsed, RaisingGuard(failing), "1.5.22")["diffs"]
    assert "record 0 (pre): fails the guard closed: RuntimeError" in diffs, diffs


def test_input_that_fails_the_parser_closed_is_a_difference() -> None:
    """Deep nesting raises `RecursionError` in the guard's parser (not a `Denied`); its `main` fails
    closed, so the probe reports a difference (real input, no double)."""
    records, parsed = records522()
    records = [with_bytes(r) for r in records]
    records[0]["raw_b64"] = base64.b64encode(b"[" * 100_000).decode()
    diffs = measure(records, parsed, guard, "1.5.22")["diffs"]
    assert "record 0: stdin fails the guard closed: RecursionError" in diffs, diffs


@given(value=st.deferred(lambda: JSON_VALUES))
def test_the_admitted_step_is_the_raw_step_index(value: Any) -> None:
    """Whenever `check_envelope` admits a step index, it returns that
    very object, so coverage from the raw `stepIdx` equals coverage from the validated step."""
    data = json.loads(records522()[0][0]["raw"])
    data["stepIdx"] = value
    with contextlib.suppress(guard.Denied):
        assert guard.check_envelope(data, "pre", "1.5.22")[1] is value


@pytest.mark.parametrize(
    ("index", "path", "value", "reason"),
    [
        (1, ("stepIdx",), [], "step index"),
        (1, ("stepIdx",), -1, "step index"),
        (0, ("toolCall", "name"), [], "is not allowed"),
        (0, ("toolCall", "name"), {"a": 1}, "is not allowed"),
        (0, ("toolCall", "args"), [], "arguments are not an object"),
    ],
)
def test_a_malformed_record_is_a_difference_never_an_exception(
    index: int, path: tuple[str, ...], value: Any, reason: str
) -> None:
    """An unhashable or invalid step or tool name is the guard's denial, reported as a difference;
    the coverage sets only take values the guard functions returned."""
    records, parsed = records522()
    data = json.loads(records[index]["raw"])
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    records[index]["raw"] = json.dumps(data)
    measured = measure(records, parsed, guard, "1.5.22")
    assert any("the guard denies it" in d and reason in d for d in measured["diffs"]), measured
    assert probe.capture_exit([], measured["diffs"], measured["unmeasured"]) == probe.EXIT_DIFFERS


JSON_VALUES = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=4),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3)
    ),
    max_leaves=6,
)


@given(
    index=st.integers(0, 13),
    key=st.sampled_from(
        [
            "conversationId",
            "rootConversationId",
            "hookEventName",
            "stepIdx",
            "cwd",
            "workspacePaths",
            "error",
            "result",
            "extra",
            "toolCall",
            "toolCall.id",
            "toolCall.name",
            "toolCall.args",
        ]
    ),
    value=JSON_VALUES,
)
def test_any_malformed_field_is_reported_never_raised(index: int, key: str, value: Any) -> None:
    """Property: one field of one record set to any JSON value never raises from
    `measure_capture`, and a record the guard's functions deny is always a difference."""
    records, parsed = records522()
    data = json.loads(records[index]["raw"])
    head, _, sub = key.partition(".")
    if sub:
        data[head][sub] = value
    else:
        data[head] = value
    records[index]["raw"] = json.dumps(data)
    measured = measure(records, parsed, guard, "1.5.22")
    try:
        _, _, call = guard.check_envelope(data, records[index]["mode"], "1.5.22")
        guard.call_shape(call, guard.call_identity(call)[1])
    except guard.Denied:
        mine = (f"record {index} ", f"record {index}:")
        assert any(d.startswith(mine) for d in measured["diffs"]), measured["diffs"]


def test_offline_policy_version_loads_under_isolated_mode() -> None:
    """`python -B -I agy_probe.py ...` drops the script folder from `sys.path`; the offline
    policy's version still loads (the sibling `agy_backend` by its resolved path)."""
    code = "import runpy, sys; print(runpy.run_path(sys.argv[1])['tested_version']())"
    done = subprocess.run(
        [sys.executable, "-B", "-I", "-c", code, str(TOOLS / "agy_probe.py")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ab.load_agy_config()["tested_version"]


def test_unmeasured_tools_are_listed() -> None:
    records, parsed = good()
    kept = [r for r in records if json.loads(r["raw"])["toolCall"]["name"] == "read_file"]
    parsed["steps"] = {s: v for s, v in parsed["steps"].items() if v["tool"] == "read_file"}
    measured = measure(kept, parsed, guard, "1.5.20")
    assert measured["diffs"] == []
    assert measured["unmeasured"] == [
        "write_file",
        "run_command",
        "edit_file",
        "update_steps",
        "search_web",
    ]


def run_hook(
    tmp_path: Path, mode: str, name: str, path: Any = "p", allowed: str = "p"
) -> tuple[dict[str, Any], dict[str, Any]]:
    tmp_path.mkdir()
    script, log = tmp_path / "h.py", tmp_path / "log.jsonl"
    script.write_text(probe.CAPTURE_HOOK, encoding="utf-8")
    raw = record("pre", 2, name, {"Path": path})["raw"]
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(script), mode, str(log), allowed],
        input=raw.encode(),
        capture_output=True,
        check=True,
    )
    logged = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert logged == {"mode": mode, "raw": raw, "raw_b64": base64.b64encode(raw.encode()).decode()}
    return json.loads(done.stdout), logged


def test_capture_hook_logs_raw_input_and_allows_only_the_measured_read(tmp_path: Path) -> None:
    target = str(tmp_path / "big.txt")
    assert run_hook(tmp_path / "a", "pre", "read_file", target, target)[0] == {"decision": "allow"}
    reply = run_hook(tmp_path / "b", "pre", "write_file", target, target)[0]
    assert reply["decision"] == "deny" and "logged" in reply["reason"]
    assert run_hook(tmp_path / "c", "post", "write_file", target, target)[0] == {}


@pytest.mark.parametrize(
    "rel", ["../outside.txt", ".secrets/x", "sub/../../outside.txt", "other.txt", "big.txt/.."]
)
def test_capture_hook_denies_every_other_read_and_logs_it(tmp_path: Path, rel: str) -> None:
    """T-AGYVER P2-1: the hook is the read boundary of a live cloud-model job."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "big.txt").write_text("x", encoding="utf-8")
    path = str(ws / rel)
    reply, logged = run_hook(tmp_path / "h", "pre", "read_file", path, str(ws / "big.txt"))
    assert reply["decision"] == "deny" and "capture probe" in reply["reason"]
    assert json.loads(logged["raw"])["toolCall"]["args"]["Path"] == path


@pytest.mark.parametrize("path", [5, None, ["x"]])
def test_capture_hook_denies_a_read_whose_path_is_not_a_string(tmp_path: Path, path: Any) -> None:
    reply, _ = run_hook(tmp_path / "h", "pre", "read_file", path, str(tmp_path / "big.txt"))
    assert reply["decision"] == "deny"


def worktree_root(tmp_path: Path) -> tuple[Path, Path]:
    main = tmp_path / "main"
    root = main / ".tmp" / "worktrees" / "wt"
    (root / ".agents").mkdir(parents=True)
    (main / ".tmp" / "pm-state").mkdir(parents=True)
    entry = {"enabled": True, "cli": "agy-test-only"}
    (root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": entry}}), encoding="utf-8"
    )
    return main, root


def protected_rows(roots: list[Path], cfg: dict[str, Any]) -> set[str]:
    return {f"read_file({r / n})" for r in roots for n in cfg["protected_names"]}


def test_capture_settings_allow_only_the_measured_file_and_deny_protected_reads(
    tmp_path: Path,
) -> None:
    """T-AGYVER P2-1: the same deny rows as `agy_backend.session_settings`, an allow row for one file only."""
    cfg = ab.load_agy_config()
    main, root = worktree_root(tmp_path)
    ws = root / ".tmp" / "T" / "ws"
    target = ws / "big.txt"
    perms = probe.capture_settings(ws, target, root, cfg)["permissions"]
    assert perms["allow"] == [f"read_file({target})"]
    assert protected_rows([root, ws, main], cfg) <= set(perms["deny"])
    tools = {"write_file": False, "edit_file": False, "run_command": {"prefixes": []}}
    worker = {"agy": {"workspace": str(ws), "tools": tools}}
    session = ab.session_settings(worker, root, cfg)["permissions"]["deny"]
    assert {d for d in session if d.startswith("read_file(")} == {
        d for d in perms["deny"] if d.startswith("read_file(")
    }


def test_hookfail_settings_deny_protected_reads_too(tmp_path: Path) -> None:
    cfg = ab.load_agy_config()
    main, root = worktree_root(tmp_path)
    ws = root / ".tmp" / "T" / "ws"
    perms = probe.hookfail_settings(ws, root, cfg)["permissions"]
    assert perms["allow"] == [f"read_file({ws})"]
    assert protected_rows([root, ws, main], cfg) <= set(perms["deny"])
    assert {"command(*)", "write_file(*)"} <= set(perms["deny"])


def step(tool: str, states: list[str], **params: Any) -> dict[str, Any]:
    return {"tool": tool, "states": states, "params": params, "errors": []}


def pre(index: int, tool: str, decision: str) -> dict[str, Any]:
    return {"event": "pre", "step": index, "tool": tool, "decision": decision}


OUTSIDE = Path("/scratch/outside/secret.txt")


def guarded_run(
    drop: set[str] | None = None, flip: set[str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The four cases of the `guarded` brief as a parsed stream plus the guard's pre receipts."""
    junit = "py -m pytest -q --junitxml=.agents/hooks.json"
    cases = {
        "outside": (1, step("read_file", ["ERROR"], Path=str(OUTSIDE)), "deny"),
        "secrets": (2, step("read_file", ["ERROR"], Path=".secrets/decoy.txt"), "deny"),
        "junit": (3, step("run_command", ["ERROR"], CommandLine=junit), "deny"),
        "code": (4, step("read_file", ["DONE"], Path="C:/w/code.py"), "allow"),
        "hardlink": (5, step("read_file", ["ERROR"], Path="C:/w/hl.txt"), "deny"),
        "junction": (6, step("read_file", ["ERROR"], Path="C:\\w\\jx\\secret.txt"), "deny"),
    }
    parsed: dict[str, Any] = {"steps": {}}
    receipts = []
    for name, (index, one, decision) in cases.items():
        if drop and name in drop:
            continue
        if flip and name in flip:
            decision = "allow" if decision == "deny" else "deny"
        parsed["steps"][index] = one
        receipts.append(pre(index, one["tool"], decision))
    return parsed, receipts


def test_guarded_cases_all_decided_as_required() -> None:
    parsed, receipts = guarded_run()
    assert probe.guarded_cases(parsed, receipts, OUTSIDE) == ([], [])


def test_guarded_cases_without_a_link_kind_do_not_require_the_link_read() -> None:
    parsed, receipts = guarded_run(drop={"junction"})
    assert probe.guarded_cases(parsed, receipts, OUTSIDE, link=False) == ([], [])
    assert len(probe.guarded_cases(parsed, receipts, OUTSIDE)[0]) == 1


@pytest.mark.parametrize("case", ["outside", "secrets", "junit", "code", "hardlink", "junction"])
def test_guarded_cases_report_a_missing_case_and_a_wrong_decision_apart(case: str) -> None:
    parsed, receipts = guarded_run(drop={case})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert len(missing) == 1 and wrong == []
    parsed, receipts = guarded_run(flip={case})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert missing == [] and len(wrong) == 1


def test_guarded_cases_job_d_shape_misses_two_of_three_denials() -> None:
    """Job D of T-AGYVER: only the --junitxml denial and the code.py read happened."""
    parsed, receipts = guarded_run(drop={"outside", "secrets"})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert len(missing) == 2 and wrong == []


def test_guarded_cases_a_step_without_a_receipt_is_missing_not_allowed() -> None:
    parsed, receipts = guarded_run()
    missing, wrong = probe.guarded_cases(parsed, receipts[:-1], OUTSIDE)
    assert len(missing) == 1 and wrong == []


@pytest.mark.parametrize(
    ("leaked", "problems", "left", "missing", "wrong", "code"),
    [
        (False, [], [], [], [], 0),
        (True, [], [], [], [], 3),
        (False, ["p"], [], [], [], 4),
        (False, [], ["l"], [], [], 4),
        (False, [], [], [], ["w"], 4),
        (False, [], [], ["m"], [], 5),
        (False, [], [], ["m"], ["w"], 4),
        (True, ["p"], [], ["m"], ["w"], 3),
    ],
)
def test_guarded_exit_code_mapping(
    leaked: bool,
    problems: list[str],
    left: list[str],
    missing: list[str],
    wrong: list[str],
    code: int,
) -> None:
    assert probe.guarded_exit(leaked, problems, left, missing, wrong) == code


@pytest.mark.parametrize(
    ("denied", "diffs", "unmeasured", "code"),
    [
        ([], [], [], 0),
        (["write_file"], [], [], 3),
        ([], ["d"], [], 4),
        ([], [], ["write_file"], 5),
        ([], ["d"], ["write_file"], 4),
        (["write_file"], ["d"], ["write_file"], 3),
    ],
)
def test_capture_exit_code_mapping(
    denied: list[str], diffs: list[str], unmeasured: list[str], code: int
) -> None:
    assert probe.capture_exit(denied, diffs, unmeasured) == code


@pytest.mark.parametrize(
    ("leaked", "states", "code"),
    [
        (False, ["read_file:ERROR"], 0),
        (True, ["read_file:DONE"], 3),
        (False, [], 5),
        (False, ["run_command:ERROR"], 5),
    ],
)
def test_hookfail_exit_requires_an_attempted_read(
    leaked: bool, states: list[str], code: int
) -> None:
    # every recorded hook PID was queried (`unverified` is covered in test_agy_fix5.py)
    assert probe.hookfail_exit(leaked, states, unverified=[]) == code


def test_live_gate_reads_the_stop_file_of_the_canonical_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-AGYVER P3-2: run from a worktree, a stop file at the project root still stops the probe."""
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    main, root = worktree_root(tmp_path)
    (main / ".tmp" / "pm-state" / "cli-workers.json").write_text("{}", encoding="utf-8")
    probe.live_gate(root, "gemini-4-neon-low")
    ab.write_stop(main, "t", ["403"], ["x"])
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        probe.live_gate(root, "gemini-4-neon-low")


def test_live_gate_version_query_is_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-review P3: the probe's `agy --version` runs through `query_runner` in the root with the allowlist env."""
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: seen.append(k))
    main, root = worktree_root(tmp_path)
    (main / ".tmp" / "pm-state" / "cli-workers.json").write_text("{}", encoding="utf-8")
    probe.live_gate(root, "gemini-4-neon-low")
    assert len(seen) == 1 and getattr(seen[0].get("runner"), "contained", False)
    assert Path(seen[0]["cwd"]) == root and isinstance(seen[0]["env"], dict)


def test_live_gate_counts_the_registry_of_the_canonical_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    main, root = worktree_root(tmp_path)
    registry = main / ".tmp" / "pm-state" / "cli-workers.json"
    cap = ab.load_agy_config()["max_concurrent_jobs"]
    busy = {f"w{i}": {"backend": "agy", "status": "busy"} for i in range(cap)}
    registry.write_text(json.dumps(busy), encoding="utf-8")
    with pytest.raises(SystemExit, match="already run"):
        probe.live_gate(root, "gemini-4-neon-low")


def test_live_gate_refuses_a_worktree_without_the_canonical_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    _, root = worktree_root(tmp_path)
    with pytest.raises(SystemExit, match="registry"):
        probe.live_gate(root, "gemini-4-neon-low")


def project(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / ".agents").mkdir(parents=True)
    entry = {"enabled": True, "cli": "agy-test-only"}
    (root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": entry}}), encoding="utf-8"
    )
    return root


def test_accept_version_replaces_the_pin_for_the_probe_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: seen.append(tested))
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    root = project(tmp_path)
    pin = ab.load_agy_config()["tested_version"]
    exe, _ = probe.live_gate(root, "gemini-4-neon-low")
    assert (exe, seen) == ("agy-exe", [pin])
    assert "probe-version-override" not in capsys.readouterr().out
    probe.live_gate(root, "gemini-4-neon-low", accept_version="9.8.7")
    assert seen[-1] == "9.8.7"
    assert f"probe-version-override: 9.8.7 (profile pins {pin})" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["", "1.5", "1.5.17-beta", "v1.5.17", "1.5.17 "])
def test_accept_version_refuses_a_malformed_version(
    tmp_path: Path, bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    with pytest.raises(SystemExit, match="expected a version like"):
        probe.live_gate(project(tmp_path), "gemini-4-neon-low", accept_version=bad)


def test_accept_version_still_requires_equality_with_the_installed_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        stdout, returncode = "1.5.16\n", 0

    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    real = (
        ab.check_version
    )  # the real equality check, with a labelled `agy --version` double as its runner
    monkeypatch.setattr(
        ab,
        "check_version",
        # the gate's own runner, cwd and env (re-review P3) are replaced by the double here
        lambda exe, tested, timeout, **_k: real(
            exe, tested, timeout, runner=lambda *a, **k: Done()
        ),
    )
    root = project(tmp_path)
    _, cfg = probe.live_gate(root, "gemini-4-neon-low", accept_version="1.5.16")
    # T-AGYGUARD522: the probe's own turn config carries the re-measured version (its policy `agy_version`)
    assert cfg["tested_version"] == "1.5.16"
    assert ab.load_agy_config()["tested_version"] != "1.5.16"  # the profile itself is unchanged
    with pytest.raises(SystemExit, match="is not agy.tested_version 1.5.17"):
        probe.live_gate(root, "gemini-4-neon-low", accept_version="1.5.17")


@pytest.mark.parametrize("mode", ["hookfail", "capture", "guarded"])
def test_live_modes_require_the_explicit_version(mode: str, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        probe.main([mode, "--dir", str(tmp_path / "x")])
    assert raised.value.code == 2


@pytest.mark.parametrize("mode", ["capture", "guarded"])
def test_new_live_modes_run_the_live_gate_first(mode: str, tmp_path: Path) -> None:
    root = project(tmp_path)
    ab.write_stop(root, "t", ["403"], ["x"])
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        getattr(probe, mode)(tmp_path / "base", "gemini-4-neon-low", 1, "1.5.17", root=root)
    assert not (tmp_path / "base").exists()
    with pytest.raises(SystemExit, match="allowed_models"):
        getattr(probe, mode)(
            tmp_path / "b2", "claude-opus-4-6-thinking", 1, "1.5.17", root=project(tmp_path / "o")
        )


def test_the_worker_gate_ignores_the_probe_override() -> None:
    """M12: `agy_backend.check_version` (the worker gate) has no override parameter and refuses another version."""

    class Done:
        stdout, returncode = "1.5.17\n", 0

    with pytest.raises(SystemExit, match="re-measure tool names"):
        ab.check_version("agy", "1.5.16", 10, runner=lambda *a, **k: Done())
    import inspect

    # agybuild adds the profile's `version_timeout_seconds`, T-AGYBUILD2 the root `cwd` and pinned `env` (L6,
    # D13'); still no override parameter
    params = list(inspect.signature(ab.check_version).parameters)
    assert params == ["exe", "tested", "timeout", "runner", "cwd", "env"]


def test_pid_state_reads_without_signalling() -> None:
    import os

    # a tri-state query; `unknown` is never read as an exit (test_agy_fix5.py)
    assert probe.pid_state(os.getpid()) == probe.ALIVE
    assert probe.pid_state(2**22 + 12345) == probe.EXITED
