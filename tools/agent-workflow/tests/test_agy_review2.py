"""T-AGYBUILD2 agy-security code review 2 of `890229d7` (PM notes 1, 2): the P2 host-path check, the P3 command
cases, the unbound-receipt label and the measured 1.5.18 `read_file` page triple.

TEST DOUBLES (labelled): the `World` fixture of `test_cli_worker_agy.py`; a recorder replaces `host_paths_outside`.
No live agy, no network.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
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


B1 = _load("t_agy_review2_b1", HERE / "test_agy_build.py")
AW, ab, guard = B1.AW, B1.ab, B1.guard


def test_every_command_role_needs_the_shell_and_bypass_cases() -> None:
    roles = ab.load_agy_config()["roles"]
    # the tracked builder ships its command off (decision 560): switch the test grant on
    dev_on = {**roles["agy-dev"]["tools"], "run_command": B1.GRANT}
    for name, tools in (("agy-retest", roles["agy-retest"]["tools"]), ("agy-dev", dev_on)):
        assert ab.WRITE_COMMAND_CASES <= ab.required_cases(tools), name
    assert not ab.WRITE_COMMAND_CASES & ab.required_cases(roles["agy-dev"]["tools"])
    assert not ab.WRITE_COMMAND_CASES & ab.required_cases(roles["agy-review"]["tools"])


def test_a_read_only_command_role_runs_the_host_path_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def host_paths(root: Path, cfg: dict[str, Any], worker: dict[str, Any]) -> None:
        """TEST DOUBLE: records the call, then refuses like a host path inside the workspace."""
        seen.append(worker["agy"]["role"])
        raise SystemExit("host path inside the workspace")

    monkeypatch.setattr(ab, "host_paths_outside", host_paths)
    w = AW.World(tmp_path, monkeypatch, role="agy-retest")
    with pytest.raises(SystemExit, match="host path"):
        ab.turn_gate(w.root, w.cfg, w.entry, None)
    assert seen == ["agy-retest"]
    # control: a read-only role without a prefix has no gate at all
    r = AW.World(tmp_path / "r", monkeypatch)
    assert ab.turn_gate(r.root, r.cfg, r.entry, None) is None and seen == ["agy-retest"]


def test_a_step_denied_before_its_step_was_read_is_not_labelled_as_a_hook_that_never_ran() -> None:
    parsed = {"steps": {23: {"tool": "read_file"}}}
    unbound = {
        "event": "pre",
        "step": -1,
        "decision": "deny",
        "conversation_id": None,
        "call_id": "u",
    }
    problems, _ = ab.verify(parsed, [unbound], "c1")
    text = " ".join(problems)
    assert "step 23 (read_file) ran without a guard receipt" in text  # still a problem: fail closed
    assert "denied 1 call(s) before reading their step" in text
    problems, _ = ab.verify(parsed, [], "c1")
    assert problems[-1].endswith("the hook did not run")


# measured on agy 1.5.18: `.tmp/cli-jobs/agysec2/001.jsonl` step 23 (PM notes 1, 2)
MEASURED_PAGE = {"ByteOffset": 46080, "EndLine": 3189, "StartLine": 2390}


def test_the_measured_page_triple_is_in_the_read_file_contract() -> None:
    required, optional = guard.TOOL_ARGS["read_file"]
    assert {"Path"} == required and set(MEASURED_PAGE) <= optional
    guard.check_pages(MEASURED_PAGE)
    guard.check_pages({"StartLine": 1, "EndLine": 1, "ByteOffset": 0})  # the smallest values


@pytest.mark.parametrize(
    "change",
    [
        {"ByteOffset": -1},
        {"StartLine": -1},
        {"EndLine": "3189"},
        {"ByteOffset": True},
        {"EndLine": 2389},
    ],
)
def test_a_bad_page_value_is_denied(change: dict[str, Any]) -> None:
    with pytest.raises(guard.Denied, match="read_file"):
        guard.check_pages({**MEASURED_PAGE, **change})


# P2: an interrupt in the test cycle whose step drain failed ----------------------------------------------------


@pytest.mark.parametrize("noted", [True, False])
def test_an_interrupted_test_cycle_with_a_failed_drain_is_recorded_for_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, noted: bool
) -> None:
    b = B1.Build(tmp_path, monkeypatch)

    def interrupted(argv: list[str], *_a: Any, **_k: Any) -> dict[str, Any]:
        """TEST DOUBLE of a test step interrupted while its Job drain failed (its ledger entry stays `started`) or
        after a verified drain. Fix round 5: the note is diagnostics; the ledger decides."""
        entry = ab.ledger_start(argv)
        exc = KeyboardInterrupt()
        if noted:
            exc.add_note(ab.DRAIN_NOTE)
        else:
            ab.ledger_verify(entry)
        raise exc

    monkeypatch.setattr(ab, "run_test_step", interrupted)
    with pytest.raises(KeyboardInterrupt):
        b.turn()
    if noted:
        with pytest.raises(SystemExit, match="started without a verified drain"):
            ab.refuse_after_drain(b.w.registry["w1"], B1.cw.JOBS / "w1")
    else:  # a plain interrupt after a verified drain is no drain failure
        assert ab.ledger_unbalanced(B1.cw.JOBS / "w1" / "001.drain.json") is None


# P3: both agy version queries drop workspace PATH items ------------------------------------------------------


def _inside_path(b: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    inside = str(b.ws / "bin")
    monkeypatch.setenv("PATH", inside + os.pathsep + os.environ.get("PATH", ""))
    return inside


def test_the_matrix_record_version_query_drops_workspace_path_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch)
    inside, seen = _inside_path(b, monkeypatch), []

    def runner(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        """TEST DOUBLE of the contained version query (a wrong version, so the check refuses after it)."""
        seen.append(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "0.0.0\n", "")

    with pytest.raises(SystemExit):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry, runner)
    assert seen and all(inside not in e["PATH"].split(os.pathsep) for e in seen)


def test_the_start_version_query_drops_workspace_path_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)  # agy-review: no gate, so the version query is reached
    inside, seen = _inside_path(w, monkeypatch), []
    monkeypatch.setattr(ab, "check_version", lambda *_a, **k: seen.append(k["env"]))
    cw_ = B1.cw
    cw_.agy_gates(argparse.Namespace(name="w1", cmd="start"), w.entry["agy"])
    assert seen and inside not in seen[0]["PATH"].split(os.pathsep)


# F3 for read-only command roles --------------------------------------------------------------------------------


def _readonly(prefix: str) -> dict[str, Any]:
    tools = json.loads(json.dumps(B1.AW.TRACKED["roles"]["agy-retest"]["tools"]))
    tools["run_command"]["prefixes"] = [prefix]
    model = B1.AW.TRACKED["roles"]["agy-retest"]["model"]
    return {"model": model, "timeout_minutes": 30, "fail_on_denial": True, "tools": tools}


@pytest.mark.parametrize(
    "prefix",
    [
        ".venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest",
        ".venv/bin/python -B tools/agent-workflow/TEST_SLOT.PY -- .venv/bin/python -m pytest",
        "@venv_python -B @test_slot -- @venv_python -m pytest",
        # code review 3 (P3): a drive-qualified word names the limiter relative to that drive's cwd
        "@venv_python -B C:test_slot.py -- @venv_python -m pytest",
        "@venv_python -B c:TEST_SLOT.PY -- @venv_python -m pytest",
    ],
)
def test_no_command_role_names_the_test_limiter(tmp_path: Path, prefix: str) -> None:
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["roles"].update({"agy-x": _readonly(prefix)})
    )
    with pytest.raises(SystemExit, match="test slot"):
        ab.load_agy_config(path)


def test_tracked_retest_runs_the_contained_prefix_without_a_limiter() -> None:
    retest = ab.load_agy_config()["roles"]["agy-retest"]["tools"]["run_command"]
    # decision 560: the contained prefix is `agy-retest`'s shipped form and the builder's test constant
    assert retest["prefixes"] == B1.GRANT["prefixes"]
    assert not any("test_slot" in p for p in retest["prefixes"])
    assert ab.load_agy_config()["roles"]["agy-dev"]["tools"]["run_command"]["prefixes"] == []


# F2 part (2): file tools wait while a command runs -------------------------------------------------------------


def _policy(prefix: str) -> dict[str, Any]:
    # T-AGYMATRIX P3-2: the agy pin the hook's Job lists (the doubles below include it)
    return {
        "agy_image": "C:/agy/agy.exe",
        "tools": {"write_file": True, "edit_file": True, "run_command": {"prefixes": [prefix]}},
    }


@pytest.mark.parametrize("tool", ["write_file", "edit_file"])
def test_a_file_tool_is_denied_while_a_command_image_lives_in_the_job(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    venv = os.path.join(str(Path(sys.executable).parent), "python.exe")
    policy = _policy(f"{venv} -B -I x/agy_contain.py -- {venv} -m pytest")
    same = venv.upper() if os.name == "nt" else venv  # Windows compares case-folded
    # TEST SEAM (labelled): the Job check runs on every host here (T-AGYMATRIX JOB_QUERY_PLATFORMS)
    monkeypatch.setattr(guard, "JOB_QUERY_PLATFORMS", (sys.platform,), raising=False)
    monkeypatch.setattr(guard, "job_images", lambda: ["C:/agy/agy.exe", same])
    with pytest.raises(guard.Denied, match="still running"):
        guard.decide(tool, {"Path": "p", "Content": "", "Target": "", "Replacement": ""}, policy)

    def unknown() -> list[str]:
        raise guard.Denied("job query failed")

    monkeypatch.setattr(guard, "job_images", unknown)  # cannot prove no command runs: denied
    with pytest.raises(guard.Denied, match="job query"):
        guard.decide(tool, {"Path": "p", "Content": ""}, policy)
    # no command image alive, or a role without a prefix: the check passes (the path rules decide next)
    monkeypatch.setattr(guard, "job_images", lambda: ["C:/agy/agy.exe"])
    guard.no_live_command(policy)
    monkeypatch.setattr(guard, "job_images", unknown)
    guard.no_live_command({"tools": {"run_command": {"prefixes": []}}})


class _Kernel32:
    """Test double (labelled): a kernel32 whose Job query fills a canned list, so the fail-closed branches of
    `job_images` run without a real Job (code review 3, P3-3). Not live evidence."""

    def __init__(self, assigned: int, listed: int, ok: bool = True, opens: bool = False) -> None:
        self.state = (assigned, listed, ok, opens)

        def query(_job: Any, _cls: int, ref: Any, _size: int, _ret: Any) -> int:
            ids = ref._obj
            ids.assigned, ids.listed = self.state[0], self.state[1]
            for index in range(min(self.state[1], 4)):
                ids.ids[index] = 4242 + index  # never this process's PID
            return int(self.state[2])

        self.QueryInformationJobObject = query
        self.OpenProcess = lambda *_a: 7 if self.state[3] else 0
        self.QueryFullProcessImageNameW = lambda *_a: 0
        self.CloseHandle = lambda *_a: 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job query")
@pytest.mark.parametrize(
    "kernel, match",
    [
        (_Kernel32(0, 0, ok=False), "job query failed"),
        # an unqueryable member: a command may hide behind it
        (_Kernel32(1, 1, opens=False), "cannot be queried"),
        # a list cut at MAX_JOB_PIDS (assigned > listed): the members past the cut are unknown
        (_Kernel32(guard.MAX_JOB_PIDS + 1, guard.MAX_JOB_PIDS, opens=True), "truncated"),
        (_Kernel32(3, 2, opens=False), "truncated"),
        # a member whose image cannot be read
        (_Kernel32(1, 1, opens=True), "no readable image"),
    ],
)
def test_the_job_query_fails_closed(
    monkeypatch: pytest.MonkeyPatch, kernel: _Kernel32, match: str
) -> None:
    import ctypes

    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel, raising=False)
    with pytest.raises(guard.Denied, match=match):
        guard.job_images()


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows Job query; other platforms refuse the builder"
)
def test_the_job_query_lists_the_members_of_a_real_job(tmp_path: Path) -> None:
    guard_file = Path(guard.__file__)
    code = (
        "import importlib.util, json, subprocess, sys\n"
        f"s = importlib.util.spec_from_file_location('g', {str(guard_file)!r})\n"
        "g = importlib.util.module_from_spec(s); s.loader.exec_module(g)\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "try:\n    print(json.dumps(g.job_images()))\nfinally:\n    p.kill(); p.wait()\n"
    )
    out = tmp_path / "out.txt"
    # the querying process runs as the base interpreter, as the hook does (D9' pin): under a venv launcher its
    # immediate Job is the launcher's own nested Job (probe `.tmp/T-AGYBUILD2/b5/probe1.log`: 1 member listed)
    base = os.path.realpath(sys._base_executable)
    with out.open("wb") as fh:
        rc, _t, state = ab.run_contained(
            [base, "-B", "-I", "-c", code], dict(os.environ), tmp_path, 60, fh, fh
        )
    text = out.read_text(encoding="utf-8")
    # a venv launcher's own child may survive the kill of its launcher: killed with the Job either way
    assert rc == 0 and state in ("job_empty", "survivors_killed"), text
    images = [os.path.normcase(i) for i in json.loads(text.strip().splitlines()[-1])]
    # the helper started as this interpreter is a member; the querying process itself is left out
    assert os.path.normcase(base) in images
