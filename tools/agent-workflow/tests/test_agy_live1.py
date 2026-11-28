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
    TG.reply(w, TG.event(w["ws"], "invoke_subagent", {"Name": "research"}, step=19, conv=T2_CONV))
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
