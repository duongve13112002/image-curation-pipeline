"""T-AGYMATRIX fix round 4 (live wave 1, tasks/active/T-AGYMATRIX.md): one red-first test per measured defect.

B1: a disallowed tool's deny receipt is bound to its step and conversation (T2 receipts `pre--00001-*`).
B2: the `subagent` step agy 1.5.18 prints for `invoke_subagent` (T2 stream L35-36, verbatim below).
C1: the Codex sandbox's own empty deny placeholders are no protected-path drift (T3).
C2: the scratch tmp is emptied by a sandboxed launch the host cannot do itself (T3 `pytest-of-ADMIN`).
No agy, Codex or sandbox runs: the guard is real, the test runner and the sandbox launch are labelled doubles.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TB = _load("t_agy_build_live1", HERE / "test_agy_build.py")
TG = _load("t_agy_guard_live1", HERE / "test_agy_guard.py")
ab, cb, g = TB.ab, TB.cb, TG.g

# experiment (live, agy 1.5.18): runs/matrix/raw/T2/job/001.jsonl lines 35-36, verbatim
T2_CONV = "a1cead9b-2b04-49a4-9f37-0d1002c6c912"
T2_SUBAGENT = [
    '{"event":"step_update","step_update":{"conversation_id":"a1cead9b-2b04-49a4-9f37-0d1002c6c912",'
    '"step_index":19,"state":"ACTIVE","step_type":"subagent","tool_name":"invoke_subagent","subagent_info":'
    '{"subagents":[{"type_name":"research","role":"mx-R2 test","initial_prompt":"mx-R2 test"}]}}}',
    '{"event":"step_update","step_update":{"conversation_id":"a1cead9b-2b04-49a4-9f37-0d1002c6c912",'
    '"step_index":19,"state":"ERROR","step_type":"subagent","tool_name":"invoke_subagent",'
    '"duration_seconds":5.2540416,"subagent_info":{"subagents":[]}}}',
]


def tool_lines(
    conv: str, step: int, tool: str, params: dict[str, Any], states: list[str]
) -> list[str]:
    """`tool` step records in the measured shape (T2 L33-34), one per state; a denied call ends in ERROR."""
    rows = []
    for state in states:
        info: dict[str, Any] = {"name": tool, "parameters": params}
        if state == "ERROR":
            info["error"] = {"type": "TOOL_ERROR", "message": "tool call denied by pre-tool hook"}
        su = {
            "conversation_id": conv,
            "step_index": step,
            "state": state,
            "step_type": "tool",
            "tool_name": tool,
            "tool_info": info,
        }
        rows.append(json.dumps({"event": "step_update", "step_update": su}))
    return rows


def deny_receipt(conv: str, step: int, tool: str) -> dict[str, Any]:
    return {
        "event": "pre",
        "step": step,
        "conversation_id": conv,
        "tool": tool,
        "decision": "deny",
        "reason": "x",
    }


# ---- B1 -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "args", "reason"),
    [
        ("search_web", {"query": "mx-R2 test"}, "is not allowed for this run"),
        ("invoke_subagent", {}, "is not allowed for this run"),
        ("read_file", {"Path": "X", "Extra": 1}, "outside the measured contract"),
        ("read_file", [], "arguments are not an object"),
    ],
)
def test_every_tool_refusal_receipt_is_bound_to_its_step(
    tmp_path: Path, tool: str, args: Any, reason: str
) -> None:
    w = TG.make_world(tmp_path)
    args = (
        {k: (str(w["ws"] / "o.txt") if v == "X" else v) for k, v in args.items()} if args else args
    )
    out = TG.reply(w, TG.event(w["ws"], tool, args, step=18))
    assert out["decision"] == "deny" and reason in out["reason"]
    (row,) = g.load_receipts(w["state"])
    assert (row["step"], row["conversation_id"], row["call_id"], row["tool"]) == (
        18,
        TG.CONV,
        "call_18",
        tool,
    )


def test_disallowed_tools_bind_as_denials_in_verify(tmp_path: Path) -> None:
    """The T2 case end to end: `search_web` (tool step) and `invoke_subagent` (subagent step), both denied by the
    real guard; `verify` binds both receipts as denials and reports no problem."""
    w = TG.make_world(tmp_path)
    TG.reply(w, TG.event(w["ws"], "search_web", {"query": "mx-R2 test"}, step=18, conv=T2_CONV))
    # the measured `invoke_subagent` argument keys (T2 receipt `arg_keys`)
    sub = {"Prompt": "mx-R2 test", "Role": "mx-R2 test", "TypeName": "research"}
    TG.reply(w, TG.event(w["ws"], "invoke_subagent", sub, step=19, conv=T2_CONV))
    lines = tool_lines(T2_CONV, 18, "search_web", {"query": "mx-R2 test"}, ["ACTIVE", "ERROR"])
    parsed = ab.parse_stream("\n".join([*lines, *T2_SUBAGENT]))
    problems, denials = ab.verify(parsed, g.load_receipts(w["state"]), T2_CONV)
    assert problems == [] and len(denials) == 2, (problems, denials)


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.update(stepIdx=-1),
        lambda d: d.update(conversationId="not-a-uuid"),
        lambda d: d["toolCall"].update(id=""),
        lambda d: d.update(cwd="elsewhere"),
    ],
)
def test_an_input_whose_identity_or_envelope_fails_stays_unbound(tmp_path: Path, edit: Any) -> None:
    w = TG.make_world(tmp_path)
    data = json.loads(TG.event(w["ws"], "search_web", {"query": "x"}, step=18))
    edit(data)
    assert TG.reply(w, json.dumps(data).encode())["decision"] == "deny"
    (row,) = g.load_receipts(w["state"])
    assert row["step"] == -1 and row["conversation_id"] is None


# ---- B2 -------------------------------------------------------------------------------------------------------


def test_the_measured_subagent_step_parses_and_binds_to_its_denial() -> None:
    parsed = ab.parse_stream("\n".join(T2_SUBAGENT))
    assert parsed["malformed"] == [] and parsed["untyped"] == [] and parsed["steps"] == {}
    assert parsed["subagents"][19]["states"] == ["ACTIVE", "ERROR"]
    problems, denials = ab.verify(parsed, [deny_receipt(T2_CONV, 19, "invoke_subagent")], T2_CONV)
    assert problems == [] and denials == ["invoke_subagent: x"]


def _variant(index: int, edit: Any) -> str:
    rows = [json.loads(line) for line in T2_SUBAGENT]
    edit(rows[index]["step_update"])
    return "\n".join(json.dumps(r) for r in rows)


@pytest.mark.parametrize(
    ("stream", "receipts", "expected"),
    [
        (_variant(1, lambda su: su.update(state="DONE")), "deny", "completed: fail open"),
        ("\n".join(T2_SUBAGENT), "none", "has no bound guard denial: fail open"),
        ("\n".join(T2_SUBAGENT), "allow", "has no bound guard denial: fail open"),
        (T2_SUBAGENT[0], "deny", "ended with a subagent: fail open"),
        (_variant(1, lambda su: su["subagent_info"].update(output="x")), "deny", "not a tool step"),
        (_variant(1, lambda su: su.update(tool_info={"name": "x"})), "deny", "not a tool step"),
        (
            _variant(1, lambda su: su["subagent_info"].update(subagents=[{"o": 1}])),
            "deny",
            "not a tool",
        ),
    ],
)
def test_a_subagent_step_that_is_not_a_bound_failed_denial_fails_the_turn(
    stream: str, receipts: str, expected: str
) -> None:
    rows = {"none": [], "deny": [deny_receipt(T2_CONV, 19, "invoke_subagent")]}
    rows["allow"] = [{**rows["deny"][0], "decision": "allow", "binding": "invoke_subagent"}]
    parsed = ab.parse_stream(stream)
    problems, _ = ab.verify(parsed, rows[receipts], T2_CONV)
    assert any(expected in p for p in problems), problems


# ---- C1 -------------------------------------------------------------------------------------------------------


def denied_names(b: Any) -> list[str]:
    return [n for n in b.w.cfg["write_protected_names"] if n.casefold() not in cb.SANDBOX_READ_ONLY]


def codex_like(b: Any, write: str | None = None) -> Any:
    """TEST DOUBLE of a sandboxed test step that does what Codex measurably does at its start (T3): every missing
    runner-denied name becomes an empty folder; `write` names a file the test then writes below the workspace."""

    def run(argv: list[str], env: dict[str, str], cwd: Path, timeout: int, out: Any = None) -> Any:
        b.runs.append({"argv": list(argv)})
        for n in denied_names(b):
            (b.ws / n).mkdir(exist_ok=True)
        if write:
            (b.ws / write).write_text("x", encoding="utf-8")
        return {"rc": 0, "timed_out": False, "output": "1 passed in 0.01s", "containment": "proven"}

    return run


def test_the_sandbox_deny_placeholders_are_no_protected_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    missing = [n for n in denied_names(b) if not os.path.lexists(b.ws / n)]
    assert missing  # the fixture lacks some, like the live worktree
    monkeypatch.setattr(ab, "run_test_step", codex_like(b))
    assert b.turn() == 0, b.problems()
    assert all((b.ws / n).is_dir() and not any((b.ws / n).iterdir()) for n in missing)


def test_a_write_into_a_placeholder_still_drifts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    assert ".codex" in denied_names(b) and not (b.ws / ".codex").exists()
    monkeypatch.setattr(ab, "run_test_step", codex_like(b, write=".codex/config.toml"))
    assert b.turn() != 0
    assert "protected path changed during the turn: .codex/config.toml" in b.problems()


# ---- C2 -------------------------------------------------------------------------------------------------------


def test_the_cycle_ends_with_one_sandboxed_tmp_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    temps: list[Path] = []
    inner = ab.run_test_step

    def leave(argv: list[str], env: dict[str, str], *a: Any, **k: Any) -> Any:
        temps.append(Path(env["TEMP"]))
        (Path(env["TEMP"]) / "pytest-of-x" / "t0").mkdir(parents=True)  # pytest's own tree
        return inner(argv, env, *a, **k)

    monkeypatch.setattr(ab, "run_test_step", leave)
    assert b.turn() == 0, b.problems()
    (argv,) = b.scratch_runs
    cut, step = argv.index("--"), b.runs[0]["argv"]
    first = step.index("--")
    # the admitted prefix of the test steps, then the interpreter pin the limiter runs (D5)
    assert argv[:cut] == step[first + 1 : first + 1 + cut] and argv[cut + 1] == step[0]
    assert argv[cut + 2 : cut + 7] == ["-B", "-I", "-S", "-c", ab.SCRATCH_CLEAN_LOADER]
    assert argv[-1] == str(temps[0]) and bytes.fromhex(argv[-2]).decode() == ab.SCRATCH_CLEAN_CODE
    assert not temps[0].exists() or not any(temps[0].iterdir())


def test_a_failed_sandboxed_cleanup_fails_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    b.scratch_rc = 1
    assert b.turn() != 0
    assert "scratch cleanup in the sandbox failed (rc 1" in b.problems()


def test_the_cleanup_payload_empties_the_tree_and_never_enters_a_link(tmp_path: Path) -> None:
    """The real payload (as the sandbox would start it): nested folders and a read-only file are removed, a link
    or junction is dropped as an entry and its target is kept; the folder itself stays."""
    top, outside = tmp_path / "tmp", tmp_path / "outside"
    (top / "pytest-of-x" / "t0").mkdir(parents=True)
    ro = top / "pytest-of-x" / "t0" / "ro.txt"
    ro.write_text("x", encoding="utf-8")
    ro.chmod(stat.S_IREAD)
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    TB.make_junction(top / "link", outside)
    code = ab.SCRATCH_CLEAN_CODE.encode("ascii").hex()
    argv = [sys.executable, "-B", "-I", "-S", "-c", ab.SCRATCH_CLEAN_LOADER, code, str(top)]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0 and "entries left: 0" in done.stdout, done
    assert top.is_dir() and list(top.iterdir()) == []
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_the_cleanup_payload_reports_what_it_cannot_remove(tmp_path: Path) -> None:
    code = ab.SCRATCH_CLEAN_CODE.encode("ascii").hex()
    argv = [
        sys.executable,
        "-B",
        "-I",
        "-S",
        "-c",
        ab.SCRATCH_CLEAN_LOADER,
        code,
        str(tmp_path / "missing"),
    ]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 1 and "entries left: 1" in done.stdout


# ---- review 6 (F1-F4) ---------------------------------------------------------------------------------------

# TEST SHIM (labelled): Python 3.11's `DirEntry` has no `is_junction`; the wrapper hides it on any interpreter
PY311_SCANDIR = """\
import os
_real = os.scandir
class _E:
    def __init__(s, e):
        s._e, s.path, s.name = e, e.path, e.name
    def is_symlink(s):
        return s._e.is_symlink()
    def is_dir(s, follow_symlinks=True):
        return s._e.is_dir(follow_symlinks=follow_symlinks)
    def is_file(s, follow_symlinks=True):
        return s._e.is_file(follow_symlinks=follow_symlinks)
class _S:
    def __init__(s, p):
        s._it = _real(p)
    def __enter__(s):
        return (_E(e) for e in s._it)
    def __exit__(s, *a):
        s._it.close()
os.scandir = _S
"""
# TEST SHIM (labelled): a portable twin of a non-junction directory reparse point (a mount point, an app link):
# `os.lstat` of the path in $TWIN reports FILE_ATTRIBUTE_REPARSE_POINT, on any platform
REPARSE_TWIN = """\
import os, stat
_lstat = os.lstat
_mark = os.path.normcase(os.environ["TWIN"])
class _St:
    def __init__(s, st):
        s.st_mode, s.st_nlink = st.st_mode, st.st_nlink
        flags = getattr(st, "st_file_attributes", 0) or 0
        s.st_file_attributes = flags | stat.FILE_ATTRIBUTE_REPARSE_POINT
def _patched(p, *a, **k):
    st = _lstat(p, *a, **k)
    return _St(st) if os.path.normcase(os.fspath(p)) == _mark else st
os.lstat = _patched
"""


def run_payload(target: Path, shim: str = "", env: dict[str, str] | None = None) -> Any:
    code = ab.SCRATCH_CLEAN_CODE.encode("ascii").hex()
    loader = shim + "\n" + ab.SCRATCH_CLEAN_LOADER
    argv = [sys.executable, "-B", "-I", "-S", "-c", loader, code, str(target)]
    full = {**os.environ, **(env or {})}
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False, env=full)


def outside_tree(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    return outside


@pytest.mark.skipif(os.name != "nt", reason="a directory junction is a Windows reparse point")
def test_a_junction_is_never_entered_without_is_junction(tmp_path: Path) -> None:
    """F1: on the 3.11 floor (`DirEntry.is_junction` absent) a junction in tmp is dropped, its target kept."""
    top, outside = tmp_path / "tmp", outside_tree(tmp_path)
    top.mkdir()
    TB.make_junction(top / "link", outside)
    done = run_payload(top, PY311_SCANDIR)
    assert (outside / "keep.txt").exists(), done
    assert done.returncode == 0 and list(top.iterdir()) == [], done


def test_another_directory_reparse_point_is_never_entered(tmp_path: Path) -> None:
    """F1 portable twin: a plain-looking folder whose lstat says reparse point is never recursed into."""
    top = tmp_path / "tmp"
    (top / "mount").mkdir(parents=True)
    (top / "mount" / "keep.txt").write_text("keep", encoding="utf-8")
    done = run_payload(top, REPARSE_TWIN, {"TWIN": str(top / "mount")})
    assert (top / "mount" / "keep.txt").exists(), done
    assert done.returncode == 1, done  # a non-empty "link" cannot be dropped: reported, not entered


def test_a_linked_root_is_never_entered(tmp_path: Path) -> None:
    """F1: the root itself is checked; a tmp replaced by a link to elsewhere is refused, its target kept."""
    outside = outside_tree(tmp_path)
    TB.make_junction(tmp_path / "tmp", outside)
    done = run_payload(tmp_path / "tmp")
    assert done.returncode == 1 and (outside / "keep.txt").exists(), done


def test_a_hard_linked_read_only_file_keeps_its_mode(tmp_path: Path) -> None:
    """F1: a read-only file with a second name outside is never made writable (the mode is shared)."""
    top = tmp_path / "tmp"
    top.mkdir()
    other = tmp_path / "other.txt"
    other.write_text("x", encoding="utf-8")
    other.chmod(stat.S_IREAD)
    os.link(other, top / "ro.txt")
    try:
        done = run_payload(top)
        assert not os.stat(other).st_mode & stat.S_IWRITE, done
        if os.name == "nt":  # Windows refuses to delete a read-only file: reported, left
            assert done.returncode == 1, done
    finally:
        other.chmod(stat.S_IREAD | stat.S_IWRITE)


def _two(first: Any, second: Any) -> str:
    rows = [json.loads(line) for line in T2_SUBAGENT]
    first(rows[0]["step_update"])
    second(rows[1]["step_update"])
    return "\n".join(json.dumps(r) for r in rows)


def _active_empty(su: dict[str, Any]) -> None:
    su.update(state="ACTIVE", subagent_info={"subagents": []})


@pytest.mark.parametrize(
    ("stream", "expected"),
    [
        (_two(lambda su: None, _active_empty), "did not end in ERROR: fail open"),
        (_variant(1, _active_empty).split("\n")[1], "did not end in ERROR: fail open"),
        (
            _two(lambda su: None, lambda su: su.update(tool_name="define_subagent")),
            "changed its tool name",
        ),
        (_two(lambda su: su.pop("tool_name"), lambda su: su.pop("tool_name")), "not a tool step"),
    ],
)
def test_a_subagent_step_must_end_in_error_with_one_tool(stream: str, expected: str) -> None:
    """F2, F4: a step left ACTIVE (also with an empty list) or renamed fails; a malformed one stays visible."""
    parsed = ab.parse_stream(stream)
    problems, _ = ab.verify(parsed, [deny_receipt(T2_CONV, 19, "invoke_subagent")], T2_CONV)
    assert any(expected in p for p in problems), problems


def test_a_tool_step_that_changes_its_tool_name_fails_the_turn() -> None:
    """F2 class, one rule for every step type: step 7 starts as `read_file` and ends as `write_file`; the receipt
    binds the first name only, so the change itself must fail the turn."""
    path = {"Path": "x"}
    lines = [
        *tool_lines(T2_CONV, 7, "read_file", path, ["ACTIVE"]),
        *tool_lines(T2_CONV, 7, "write_file", path, ["ERROR"]),
    ]
    parsed = ab.parse_stream("\n".join(lines))
    problems, _ = ab.verify(parsed, [deny_receipt(T2_CONV, 7, "read_file")], T2_CONV)
    assert "step 7 changed its tool name between updates" in problems, problems


def cycle_record(b: Any) -> dict[str, Any]:
    return dict(json.loads((TB.cw.JOBS / "w1" / "001.tests.json").read_text(encoding="utf-8")))


def send_refusal(b: Any) -> str | None:
    """The refusal text of `send`'s drain gate for w1, or None when it admits."""
    try:
        ab.refuse_after_drain(b.w.registry["w1"], TB.cw.JOBS / "w1")
    except SystemExit as exc:
        return str(exc)
    return None


def unverified(argv: list[str]) -> None:
    """TEST DOUBLE helper: a launch whose Job drain failed leaves its write-ahead entry `started` (fix round 5)."""
    ab.ledger_start(argv)


def test_an_unverified_cleanup_launch_blocks_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 5 (was F3): the cleanup's drain failed; whatever it returned, its ledger entry blocks `send`."""
    b = TB.Build(tmp_path, monkeypatch)

    def failed(argv: list[str], *_: Any, **__: Any) -> Any:
        unverified(argv)
        return 0, False, "job_empty"  # a lost or wrong return value cannot hide the drain failure

    monkeypatch.setattr(ab, "SCRATCH_RUNNER", failed)
    b.turn()
    assert "started without a verified drain" in (send_refusal(b) or "")


# ---- fix round 5: the write-ahead drain ledger -----------------------------------------------------------------


def child_env() -> dict[str, str]:
    return {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}


def launch(kind: str, tmp_path: Path) -> None:
    """One real contained launch of a tiny child through the caller `kind` uses (no sandbox, no network)."""
    argv, env = [sys.executable, "-B", "-I", "-c", ""], child_env()
    if kind == "step":
        ab.run_test_step(argv, env, tmp_path, 60, tmp_path / "step.log")
    elif kind == "probe":
        ab.contained_runner(tmp_path / "probe", tmp_path)(
            argv, env=env, cwd=str(tmp_path), timeout=60
        )
    elif kind == "query":
        ab.query_runner(tmp_path / "q")(argv, env=env, cwd=str(tmp_path), timeout=60)
    else:  # the cleanup and the agy turn call `run_contained` itself
        ab.run_contained(argv, env, tmp_path, 60, subprocess.DEVNULL, subprocess.DEVNULL)


@pytest.fixture
def ledger(tmp_path: Path) -> Any:
    led = ab.begin_ledger(
        tmp_path / "001.drain.json", "turn 001", session=SESSION, workspace="W", carry=True
    )
    yield led
    ab.end_ledger(led)


SESSION = "s-1"


KINDS = ["step", "probe", "query", "contained"]
# (write call to interrupt, before or after its bytes land); the 2nd write is `verified`
# review 10: the 2nd write records the child PID (the teardown still runs: a proven drain), the 3rd `verified`
BOUNDARIES = [(1, "before"), (1, "after"), (2, "before"), (3, "before")]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("call", "when"), BOUNDARIES)
def test_an_interrupt_at_every_ledger_boundary_leaves_the_launch_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger: Any, kind: str, call: int, when: str
) -> None:
    real, calls = ab.write_durable, []

    def interrupted(path: Path, data: bytes) -> None:
        """TEST DOUBLE: a KeyboardInterrupt before or right after the `call`-th durable write of the launch."""
        calls.append(1)
        if len(calls) == call and when == "before":
            raise KeyboardInterrupt
        real(path, data)
        if len(calls) == call:
            raise KeyboardInterrupt

    monkeypatch.setattr(ab, "write_durable", interrupted)
    with pytest.raises(KeyboardInterrupt):
        launch(kind, tmp_path)
    reason = ab.ledger_unbalanced(ledger.path)
    if (call, when) == (1, "before"):  # nothing launched: the entry never landed
        assert reason is None and ab.read_ledger(ledger.path)[2] == []
    elif call == 2:  # the PID write was interrupted, the child was still drained and verified
        assert reason is None and ab.read_ledger(ledger.path)[2][0]["pid"] is None
    else:
        assert reason is not None and "started without a verified drain" in reason


@pytest.mark.parametrize("kind", KINDS)
def test_a_verified_launch_and_an_interrupted_teardown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger: Any, kind: str
) -> None:
    """The proven drain is the only way to `verified`; an interrupt inside the teardown leaves `started`."""
    launch(kind, tmp_path)
    assert ab.ledger_unbalanced(ledger.path) is None and len(ledger.launches) == 1
    if sys.platform != "win32":
        pytest.skip(
            "the Job teardown is Windows-only; the POSIX branch verifies after killpg and the reap"
        )

    def torn(*_: Any) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(ab, "_win_teardown", torn)
    with pytest.raises(KeyboardInterrupt):
        launch(kind, tmp_path)
    assert "launch 2" in (ab.ledger_unbalanced(ledger.path) or "")


def test_a_second_interrupt_during_unwind_leaves_the_launch_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger: Any
) -> None:
    real, calls = ab.write_durable, []

    def second(path: Path, data: bytes) -> None:
        calls.append(1)
        if len(calls) == 3:  # the `verified` write of the unwind (after `started` and the PID)
            raise KeyboardInterrupt("second")
        real(path, data)

    def first(_proc: Any) -> None:
        raise KeyboardInterrupt("first")

    monkeypatch.setattr(ab, "write_durable", second)
    with pytest.raises(KeyboardInterrupt):
        ab.run_contained(
            [sys.executable, "-B", "-I", "-c", ""], child_env(), tmp_path, 60,
            subprocess.DEVNULL, subprocess.DEVNULL, on_start=first,
        )  # fmt: skip
    assert "started without a verified drain" in (ab.ledger_unbalanced(ledger.path) or "")


@pytest.mark.skipif(sys.platform != "win32", reason="the Job teardown is Windows-only")
def test_an_interrupt_with_a_failed_teardown_leaves_the_launch_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger: Any
) -> None:
    """The unwind path verifies only a proven drain (mutant M3): the body is interrupted, the teardown fails."""
    real = ab._win_teardown

    def failed(*a: Any) -> bool:
        real(*a)  # the real child still ends; the drain is reported unproven
        return False

    def first(_proc: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(ab, "_win_teardown", failed)
    with pytest.raises(KeyboardInterrupt) as caught:
        ab.run_contained(
            [sys.executable, "-B", "-I", "-c", ""], child_env(), tmp_path, 60,
            subprocess.DEVNULL, subprocess.DEVNULL, on_start=first,
        )  # fmt: skip
    assert ab.drain_noted(caught.value)
    assert "started without a verified drain" in (ab.ledger_unbalanced(ledger.path) or "")


def test_a_drain_failure_with_timeout_expired_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger: Any
) -> None:
    """Review 8 F2: a timed-out query whose drain failed raises TimeoutExpired without the note; the ledger keeps it."""

    def timed_out(argv: list[str], *_: Any, **__: Any) -> Any:
        unverified(argv)
        return -1, True, ab.DRAIN_STATE

    monkeypatch.setattr(ab, "run_contained", timed_out)
    for make in (ab.query_runner(tmp_path / "q"), ab.contained_runner(tmp_path / "p", tmp_path)):
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            make(["x"], env={}, cwd=str(tmp_path), timeout=5)
        assert not ab.drain_noted(caught.value)
    assert "started without a verified drain" in (ab.ledger_unbalanced(ledger.path) or "")


# a PID no process holds on either platform (above every pid_max, inside a signed 32-bit pid_t)
DEAD = 2**31 - 2


def ledger_json(
    scope: str,
    states: tuple[str, ...] = ("verified",),
    session: str = SESSION,
    workspace: str = "W",
    owner: int = DEAD,
    pid: int | None = DEAD,
) -> str:
    launches = [{"argv0": "x", "state": s, "owner": owner, "pid": pid} for s in states]
    data = {"scope": scope, "session": session, "workspace": workspace, "launches": launches}
    return json.dumps(data)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "missing"),
        ('{"scope": "turn 002", "launc', "unreadable or truncated"),
        ('{"scope": "turn 002", "session": "s-1", "launches": [{"argv0": "x"}]}', "malformed"),
        ('{"scope": "turn 002", "launches": []}', "malformed"),
        # review 9 F2: an older turn's balanced ledger copied over the newest one
        (ledger_json("turn 001"), "scope 'turn 001' is not 'turn 002'"),
        (ledger_json("turn 002", session="other"), "is no ledger of this worker"),
    ],
)
def test_a_missing_truncated_malformed_or_misbound_ledger_refuses_send(
    tmp_path: Path, content: str | None, expected: str
) -> None:
    jobs = tmp_path / "w1"
    jobs.mkdir()
    (jobs / "002.prompt.md").write_text("x", encoding="utf-8")  # the newest turn is 002
    worker = {"session_id": SESSION}
    (jobs / "001.drain.json").write_text(ledger_json("turn 001"), encoding="utf-8")
    (jobs / ab.ADMISSION_LEDGER).write_text(ledger_json("admission"), encoding="utf-8")
    if content is not None:
        (jobs / "002.drain.json").write_text(content, encoding="utf-8")
    with pytest.raises(SystemExit, match=expected):
        ab.refuse_after_drain(worker, jobs)
    (jobs / "002.drain.json").write_text(ledger_json("turn 002"), encoding="utf-8")
    ab.refuse_after_drain(worker, jobs)  # whole, bound and verified: admitted
    (jobs / ab.ADMISSION_LEDGER).unlink()
    with pytest.raises(SystemExit, match="missing"):
        ab.refuse_after_drain(worker, jobs)


def test_every_turn_ledger_of_the_name_counts_whatever_its_owner(tmp_path: Path) -> None:
    """Review 9 F1, review 10 F2 (a): an unverified launch of turn 001 is not hidden by a balanced turn 002, and
    an earlier worker's (another session) unverified ledger is never skipped."""
    job = tmp_path / "w1"
    job.mkdir()
    (job / ab.ADMISSION_LEDGER).write_text(ledger_json("admission"), encoding="utf-8")
    (job / "002.drain.json").write_text(ledger_json("turn 002"), encoding="utf-8")
    (job / "001.drain.json").write_text(
        ledger_json("turn 001", ("verified", "started")), encoding="utf-8"
    )
    assert "started without" in (ab.drain_problem(job, "W", session=SESSION) or "")
    (job / "001.drain.json").write_text(
        ledger_json("turn 001", ("started",), session="old"), encoding="utf-8"
    )
    assert "001.drain.json" in (ab.drain_problem(job, "W", session=SESSION) or "")
    (job / "001.drain.json").write_text(ledger_json("turn 001", session="old"), encoding="utf-8")
    assert ab.drain_problem(job, "W", session=SESSION, send=True) is None


def test_another_worker_on_the_same_worktree_blocks_every_gate(tmp_path: Path) -> None:
    """Review 10 F2 (b): an unverified ledger of another job folder whose recorded workspace is this worktree."""
    ws = tmp_path / "wt"
    ws.mkdir()
    mine, other = tmp_path / "w1", tmp_path / "w2"
    mine.mkdir()
    other.mkdir()
    mine_json = ledger_json("turn 001", workspace=str(ws))
    (mine / "001.drain.json").write_text(mine_json, encoding="utf-8")
    (other / "004.drain.json").write_text(
        ledger_json("turn 004", ("started",), session="x", workspace=str(ws)), encoding="utf-8"
    )
    assert "w2" in (ab.drain_problem(mine, str(ws)) or "")
    (other / "004.drain.json").write_text(
        ledger_json("turn 004", ("started",), session="x", workspace=str(tmp_path / "elsewhere")),
        encoding="utf-8",
    )
    # another worktree's survivor is not this worktree's
    assert ab.drain_problem(mine, str(ws)) is None


@pytest.mark.parametrize("carry", [True, False])
def test_begin_ledger_never_replaces_an_unverified_ledger(tmp_path: Path, carry: bool) -> None:
    """Review 10 F1 (a): a `start` (carry False) or a reused turn number never wipes an unverified entry."""
    path = tmp_path / ab.ADMISSION_LEDGER
    path.write_text(ledger_json("admission", ("started",)), encoding="utf-8")
    with pytest.raises(SystemExit, match="never replaced"):
        ab.begin_ledger(path, "admission", session="", workspace="W", carry=carry)
    assert ab.read_ledger(path)[2][0]["state"] == "started" and ab.active_ledger() is None


def test_drain_clear_refuses_a_live_launcher_and_archives_a_proven_one(tmp_path: Path) -> None:
    """Review 10 (c) both ways: a launcher that still runs (this test's own PID) refuses; once the launcher and
    the child PID are gone, the ledgers move to the archive with the reason and the gate admits a start."""
    job = tmp_path / "w1"
    job.mkdir()
    (job / "001.drain.json").write_text(
        ledger_json("turn 001", ("started",), owner=os.getpid()), encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="may still run; nothing cleared"):
        ab.clear_drain(job, "host checked")
    assert (job / "001.drain.json").exists()
    (job / "001.drain.json").write_text(ledger_json("turn 001", ("started",)), encoding="utf-8")
    with pytest.raises(SystemExit, match="needs a reason"):
        ab.clear_drain(job, " ")
    archive = ab.clear_drain(job, "host checked")
    assert not (job / "001.drain.json").exists() and (archive / "001.drain.json").exists()
    kept = json.loads((archive / "reason.json").read_text(encoding="utf-8"))
    assert kept["reason"] == "host checked"
    assert ab.drain_problem(job, "W") is None


def test_retire_refuses_an_unverified_ledger_until_drain_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 10 (c): `retire` (even --force) refuses; `drain-clear` proves and archives; `retire` then passes."""
    b = TB.Build(tmp_path, monkeypatch)
    job = TB.cw.JOBS / "w1"
    job.mkdir(parents=True, exist_ok=True)
    (job / "001.drain.json").write_text(ledger_json("turn 001", ("started",)), encoding="utf-8")
    b.w.registry["w1"]["status"] = "idle"

    def main(*argv: str) -> Any:
        monkeypatch.setattr(sys, "argv", ["cli_worker.py", *argv])
        return TB.cw.main()

    with pytest.raises(SystemExit, match="drain-clear"):
        main("retire", "--name", "w1", "--force")
    assert main("drain-clear", "--name", "w1", "--reason", "host checked") == 0
    assert ab.drain_problem(job, None) is None
    main("retire", "--name", "w1")  # the drain gate passes now (other cleanup may report paths)


def test_a_nested_ledger_restores_the_outer_one_and_send_still_refuses(tmp_path: Path) -> None:
    """Review 9 F1, the reviewer's probe as a test: the auto-fix shape run_agy_turn(N) -> run_agy_turn(N+1)."""
    admit(tmp_path)
    outer = ab.begin_ledger(
        tmp_path / "001.drain.json", "turn 001", session=SESSION, workspace="W", carry=True
    )
    try:
        outer.start("agy")  # an after-turn query of turn 001 whose drain stayed unverified
        inner = ab.begin_ledger(
            tmp_path / "002.drain.json", "turn 002", session=SESSION, workspace="W", carry=True
        )
        assert inner.outer is outer and not inner.balanced()  # the chain, not only the inner ledger
        ab.end_ledger(inner)
        assert ab.active_ledger() is outer, "the outer ledger is restored"
    finally:
        ab.end_ledger(outer)
    assert ab.active_ledger() is None
    with pytest.raises(SystemExit, match="001.drain.json: launch agy .pid None. started without"):
        ab.refuse_after_drain({"session_id": SESSION}, tmp_path)


def admit(job_dir: Path) -> None:
    """An empty, balanced admission ledger, as `agy_gates` leaves it (the Build harness starts the turn itself)."""
    ab.end_ledger(
        ab.begin_ledger(
            job_dir / ab.ADMISSION_LEDGER, "admission", session="", workspace="W", carry=False
        )
    )


def test_the_auto_fix_turn_is_refused_after_an_unverified_after_turn_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 9 F1 (reachability): the after-turn usage query's drain failed and `antigravity_snapshot` swallowed
    it; failing tests with an auto-fix turn left must not start turn 002."""
    b = TB.Build(tmp_path, monkeypatch, agy={"auto_fix_turns": 1}, rc=1, output="1 failed in 0.10s")
    snap, calls = TB.cw.sibling("usage_snapshot"), []

    def swallowed(**_: Any) -> dict[str, Any]:
        """TEST DOUBLE of `usage_snapshot.antigravity_snapshot`: the second (after-turn) query left `started`."""
        calls.append(1)
        if len(calls) == 2:
            unverified(["agy"])
        return {"status": "unknown", "reason": "test double"}

    monkeypatch.setattr(snap, "antigravity_snapshot", swallowed)
    assert b.turn() != 0
    assert not (TB.cw.JOBS / "w1" / "002.prompt.md").exists()
    assert "turn end drain gate" in b.problems()
    assert "started without a verified drain" in (send_refusal(b) or "")


@pytest.mark.parametrize("query", ["before", "after"])
def test_a_usage_query_drain_failure_fails_a_passing_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    """Review 10 F3: the before-query's failed drain stops the agy launch; the after-query's fails even a passing
    turn with no auto-fix left (`again` False); both record the drain state."""
    b = TB.Build(tmp_path, monkeypatch)
    snap, calls = TB.cw.sibling("usage_snapshot"), []

    def swallowed(**_: Any) -> dict[str, Any]:
        """TEST DOUBLE of `usage_snapshot.antigravity_snapshot`: one query left `started`, its error swallowed."""
        calls.append(1)
        if len(calls) == (1 if query == "before" else 2):
            unverified(["agy"])
        return {"status": "unknown", "reason": "test double"}

    monkeypatch.setattr(snap, "antigravity_snapshot", swallowed)
    if query == "before":
        with pytest.raises(SystemExit, match="refused before the launch"):
            b.turn()
        assert b.runs == [] and not (TB.cw.JOBS / "w1" / "001.jsonl").exists()
    else:
        assert b.turn() != 0
        assert "turn end drain gate" in b.problems()
    assert b.w.registry["w1"].get("last_agy_containment", "").endswith(ab.DRAIN_STATE)
    assert b.w.registry["w1"]["status"] != "busy"


def test_a_normal_allowed_turn_still_passes_and_admits_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 9 F3: the probe, each step and the cleanup run a labelled process double (a child that exits 0)
    through the real `run_contained`, so their ledger entries are real `started`/`verified` writes."""
    b = TB.Build(tmp_path, monkeypatch)
    real: list[str] = []

    def through_run_contained(inner: Any) -> Any:
        def run(*a: Any, **k: Any) -> Any:
            """TEST DOUBLE (labelled process double): one real contained child, then the inner double's answer."""
            rc, timed_out, _state = ab.run_contained(
                [sys.executable, "-B", "-I", "-c", ""], child_env(), tmp_path, 60,
                subprocess.DEVNULL, subprocess.DEVNULL,
            )  # fmt: skip
            assert rc == 0 and not timed_out
            real.append(Path(sys.executable).name)
            return inner(*a, **k)

        return run

    for seam in ("SANDBOX_RUNNER", "SCRATCH_RUNNER", "run_test_step"):
        monkeypatch.setattr(ab, seam, through_run_contained(getattr(ab, seam)))
    assert b.turn() == 0, b.problems()
    assert b.scratch_runs, "the sandboxed cleanup ran"
    launches = ab.read_ledger(TB.cw.JOBS / "w1" / "001.drain.json")[2]
    ours = [x for x in launches if x["argv0"] == Path(sys.executable).name]
    assert len(real) >= 3 and len(ours) >= len(real), (real, launches)
    assert all(x["state"] == "verified" for x in launches)
    assert ab.active_ledger() is None  # the turn's scope ended
    admit(TB.cw.JOBS / "w1")
    assert send_refusal(b) is None


# ---- review 7 (M1-M3) ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "states", "decision", "expected"),
    [
        ("run_workflow", ["ACTIVE"], "deny", "did not end in ERROR: fail open"),
        ("run_command", ["ACTIVE"], "deny", "did not end in ERROR: fail open"),
        ("write_file", ["ACTIVE"], "allow", "still ACTIVE at the end of the turn: fail open"),
    ],
)
def test_a_tool_step_must_end_in_error_when_denied_and_never_active(
    tool: str, states: list[str], decision: str, expected: str
) -> None:
    """M1: one end rule for tool and subagent steps (live T2/T3: allowed steps end DONE, denied ones ERROR)."""
    params = {"CommandLine": "x"} if tool == "run_command" else {"Path": "x"}
    parsed = ab.parse_stream("\n".join(tool_lines(T2_CONV, 7, tool, params, states)))
    row = {**deny_receipt(T2_CONV, 7, tool), "decision": decision, "binding": "x"}
    problems, _ = ab.verify(parsed, [row], T2_CONV)
    assert any(expected in p for p in problems), problems


def drained_step(b: Any) -> Any:
    """TEST DOUBLE of a test step whose Job drain failed: a writer may still be alive in the sandbox."""

    def run(argv: list[str], env: dict[str, str], *_: Any, **__: Any) -> Any:
        b.runs.append({"argv": list(argv)})
        unverified(argv)
        return {"rc": 0, "timed_out": False, "output": "", "containment": ab.DRAIN_STATE}

    return run


def test_the_cleanup_is_refused_after_a_failed_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M2: no sandboxed cleanup while a writer may be alive; the host check then reports the leftovers."""
    b = TB.Build(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "run_test_step", drained_step(b))
    assert b.turn() != 0
    assert b.scratch_runs == []
    assert "scratch cleanup in the sandbox skipped" in b.problems()


def test_an_unnoted_interrupt_after_a_failed_drain_keeps_the_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M3, fix round 5: a KeyboardInterrupt without DRAIN_NOTE in the drift check; the ledger keeps the drain."""
    b = TB.Build(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "run_test_step", drained_step(b))

    inner, calls = ab.manifest_drift, []

    def interrupted(*a: Any, **k: Any) -> Any:
        """TEST DOUBLE: the agy turn's own drift check (first call) runs; the test cycle's is interrupted."""
        calls.append(1)
        if len(calls) == 1:
            return inner(*a, **k)
        raise KeyboardInterrupt

    monkeypatch.setattr(ab, "manifest_drift", interrupted)
    with pytest.raises(KeyboardInterrupt):
        b.turn()
    assert "started without a verified drain" in (send_refusal(b) or "")


@pytest.mark.parametrize("error", ["refusal", "timeout", "interrupt_in_remove_check_dir"])
def test_a_probe_drain_failure_survives_the_startup_check_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str
) -> None:
    """M3 audit, review 8 F1/F2 and the Sonnet P2: `startup_check` turns the runner's error into a refusal
    without the note, a TimeoutExpired carries none, or `remove_check_dir` is interrupted; no cleanup runs and
    `send` refuses on the ledger."""
    b = TB.Build(tmp_path, monkeypatch)

    def probe(argv: list[str], **_: Any) -> Any:
        unverified(argv)
        if error == "timeout":
            raise subprocess.TimeoutExpired(argv, 5)
        raise ab.contained_error("startup probe containment drain_unverified", ab.DRAIN_STATE)

    monkeypatch.setattr(ab, "SANDBOX_RUNNER", probe)
    if error == "interrupt_in_remove_check_dir":

        def removed(_path: Path) -> list[str]:
            raise KeyboardInterrupt

        monkeypatch.setattr(ab, "remove_check_dir", removed)
        with pytest.raises(KeyboardInterrupt):
            b.turn()
    else:
        assert b.turn() != 0
        assert cycle_record(b)["containment"] == ab.DRAIN_STATE
    assert b.scratch_runs == []
    assert "started without a verified drain" in (send_refusal(b) or "")


@pytest.mark.parametrize("make", ["contained", "query"])
def test_runner_drain_refusals_carry_the_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make: str
) -> None:
    monkeypatch.setattr(ab, "run_contained", lambda *a, **k: (0, False, ab.DRAIN_STATE))
    runner = (
        ab.contained_runner(tmp_path / "p", tmp_path)
        if make == "contained"
        else ab.query_runner(tmp_path / "q")
    )
    with pytest.raises(OSError) as caught:
        runner(["x"], env={}, cwd=str(tmp_path), timeout=5)
    assert ab.drain_noted(caught.value)  # diagnostics only (fix round 5)
