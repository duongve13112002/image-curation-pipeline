"""T-AGYMATRIX fix round 6 (review 11, tasks/active/T-AGYMATRIX.md "Review 11 fixes"): red-first tests, each P2 both
ways. agy F1: a failed drain records the Job's survivors and `drain-clear` proves each gone. agy F2: `main` claims the
worker `busy` under the registry lock before the agy gates. agy F3: workspaces compare resolved; `retire` gates on
the worker's workspace. Sonnet F1: `drain-clear --unreadable`. The P3s: the read retry, a missing job folder, the
host scratch cleanup after an unverified drain, and one passing auto-fix chain. No agy, Codex or sandbox runs: the
runners are the labelled doubles of `test_agy_build.Build`; the empty-Job query and the junction are real.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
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


L1 = _load("t_agy_live1_r11", HERE / "test_agy_live1.py")
TB = L1.TB
ab, cw, AW = TB.ab, TB.cw, TB.AW
DEAD, SESSION, ledger_json = L1.DEAD, L1.SESSION, L1.ledger_json


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def with_survivors(scope: str, survivors: Any, owner: int = DEAD) -> str:
    data = json.loads(ledger_json(scope, ("started",), owner=owner))
    data["launches"][0][ab.SURVIVORS_KEY] = survivors
    return json.dumps(data)


# ---- agy F1: survivors of a failed drain ---------------------------------------------------------------------


class FakeK32:
    """TEST DOUBLE of the kernel32 calls `_win_drain` makes (the Job never reports empty)."""

    def __init__(self) -> None:
        self.closed: list[Any] = []

    def TerminateJobObject(self, job: Any, code: int) -> int:  # noqa: N802 (Win32 name)
        return 1

    def CloseHandle(self, handle: Any) -> int:  # noqa: N802
        self.closed.append(handle)
        return 1


@pytest.mark.parametrize("listed", [[DEAD, DEAD - 1], "unknown"])  # "unknown": SURVIVORS_UNKNOWN
def test_a_failed_drain_records_the_job_members_before_the_handle_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listed: Any
) -> None:
    k32, order = FakeK32(), []
    monkeypatch.setattr(ab, "DRAIN_SECONDS", 0)
    monkeypatch.setattr(ab, "_win_active", lambda *_a: 1)

    def pids(_k32: Any, job: Any) -> Any:
        """TEST DOUBLE of the Job's process-id list query."""
        order.append(("query", list(k32.closed)))
        return listed

    monkeypatch.setattr(ab, "_win_job_pids", pids)
    led = ab.begin_ledger(
        tmp_path / "001.drain.json", "turn 001", session=SESSION, workspace="W", carry=True
    )
    try:
        entry = ab.ledger_start(["agy"])
        assert ab._win_drain(k32, "job", entry) is False
    finally:
        ab.end_ledger(led)
    assert order == [("query", [])] and k32.closed == ["job"]  # queried while the handle was open
    item = ab.read_ledger(led.path)[2][0]
    assert item["state"] == "started" and item[ab.SURVIVORS_KEY] == listed
    # a proven drain records no survivors
    monkeypatch.setattr(ab, "_win_active", lambda *_a: 0)
    led2 = ab.begin_ledger(
        tmp_path / "002.drain.json", "turn 002", session=SESSION, workspace="W", carry=True
    )
    try:
        assert ab._win_drain(k32, "job2", ab.ledger_start(["agy"])) is True
    finally:
        ab.end_ledger(led2)
    assert ab.SURVIVORS_KEY not in ab.read_ledger(led2.path)[2][0]


def test_an_interrupt_in_the_drain_loop_still_records_the_survivors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 12 F3: the record runs in `finally`, before the Job handle closes."""
    k32, order = FakeK32(), []

    def interrupted(*_a: Any) -> int:
        raise KeyboardInterrupt

    def pids(_k32: Any, _job: Any) -> list[int]:
        """TEST DOUBLE of the Job's process-id list query."""
        order.append(list(k32.closed))
        return [DEAD]

    monkeypatch.setattr(ab, "_win_active", interrupted)
    monkeypatch.setattr(ab, "_win_job_pids", pids)
    led = ab.begin_ledger(
        tmp_path / "001.drain.json", "turn 001", session=SESSION, workspace="W", carry=True
    )
    try:
        with pytest.raises(KeyboardInterrupt):
            ab._win_drain(k32, "job", ab.ledger_start(["agy"]))
    finally:
        ab.end_ledger(led)
    assert order == [[]] and k32.closed == ["job"]
    assert ab.read_ledger(led.path)[2][0][ab.SURVIVORS_KEY] == [DEAD]


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Objects")
def test_the_real_job_query_lists_an_empty_job_and_refuses_a_failed_query() -> None:
    k32, job = ab._win_job()
    try:
        assert ab._win_job_pids(k32, job) == []  # real QueryInformationJobObject, no member yet
    finally:
        k32.CloseHandle(job)

    class Failing:
        """TEST DOUBLE: a kernel32 whose query fails."""

        def __init__(self) -> None:
            def query(*_a: Any) -> int:
                return 0

            self.QueryInformationJobObject = query

    assert ab._win_job_pids(Failing(), None) == ab.SURVIVORS_UNKNOWN


def test_drain_clear_refuses_a_live_or_unknown_survivor_and_archives_gone_ones(
    tmp_path: Path,
) -> None:
    """Owner and child PIDs are gone in every case; only the recorded survivors differ."""
    job = tmp_path / "w1"
    write(job / "001.drain.json", with_survivors("turn 001", [os.getpid()]))
    with pytest.raises(SystemExit, match=f"survivor pid {os.getpid()} may still run"):
        ab.clear_drain(job, "host checked")
    write(job / "001.drain.json", with_survivors("turn 001", ab.SURVIVORS_UNKNOWN))
    with pytest.raises(SystemExit, match="could not list its survivors"):
        ab.clear_drain(job, "host checked")
    assert (job / "001.drain.json").exists()
    write(job / "001.drain.json", with_survivors("turn 001", [DEAD]))
    archive = ab.clear_drain(job, "host checked")
    assert archive is not None and (archive / "001.drain.json").exists()
    assert ab.drain_problem(job, "W") is None


# ---- agy F2: the claim comes before the agy gates -----------------------------------------------------------


def run_main(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["cli_worker.py", *argv])
    return int(cw.main())


def test_main_claims_the_worker_busy_before_the_agy_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    w.registry.clear()
    seen: list[tuple[str, Any, Any]] = []
    real = cw.agy_gates

    def gates(a: Any, agy_start: Any) -> Any:
        """TEST DOUBLE wrapper of `agy_gates`: records the claim it runs under, then the real gates."""
        entry = w.registry.get(a.name, {})
        seen.append((a.cmd, entry.get("status"), entry.get("launcher_pid")))
        return real(a, agy_start)

    monkeypatch.setattr(cw, "agy_gates", gates)
    start = [
        "start", "--backend", "agy", "--profile", "agy-review", "--agy-config", str(w.config),
        "--name", "n1", "--cwd", str(w.ws), "--message-file", str(brief), "--lint-waive", "t",
    ]  # fmt: skip
    assert run_main(monkeypatch, *start) == 0
    assert seen == [("start", "busy", os.getpid())]
    send = ["send", "--name", "n1", "--message-file", str(brief), "--lint-waive", "t"]
    # review 12 (Sonnet P3): a send passes the claim and the real gates, and its turn ends the claim
    assert run_main(monkeypatch, *send) == 0
    assert seen[-1] == ("send", "busy", os.getpid()) and w.registry["n1"]["status"] == "idle"
    assert w.registry["n1"]["turns"] == 2
    # a send beside a live launcher of the worker is refused before any gate or ledger write
    w.registry["n1"].update(
        status="busy", launcher_pid=os.getpid(), launcher_created=cw.own_start(os.getpid())
    )
    with pytest.raises(SystemExit, match="not available"):
        run_main(monkeypatch, *send)
    assert len(seen) == 2
    # a gate refusal marks the claimed worker `error refused` and drops its process identities
    for key in cw.PROCESS_KEYS:
        w.registry["n1"].pop(key, None)
    w.registry["n1"]["status"] = "idle"

    def refused(a: Any, _agy_start: Any) -> Any:
        """TEST DOUBLE of `agy_gates`: records the claim, then refuses."""
        seen.append((a.cmd, w.registry[a.name]["status"], w.registry[a.name].get("launcher_pid")))
        raise SystemExit("gate double refused")

    monkeypatch.setattr(cw, "agy_gates", refused)
    with pytest.raises(SystemExit, match="gate double refused"):
        run_main(monkeypatch, *send)
    assert seen[-1] == ("send", "busy", os.getpid())
    assert w.registry["n1"]["status"] == "error refused"
    assert "launcher_pid" not in w.registry["n1"]


# ---- agy F3: resolved workspaces; retire gates on the workspace ---------------------------------------------


def link_dir(target: Path, alias: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(alias))
    else:
        os.symlink(target, alias, target_is_directory=True)


def test_a_linked_alias_of_the_worktree_is_the_same_workspace(tmp_path: Path) -> None:
    ws, alias, elsewhere = tmp_path / "wt", tmp_path / "alias", tmp_path / "elsewhere"
    ws.mkdir()
    elsewhere.mkdir()
    link_dir(ws, alias)
    try:
        mine, other = tmp_path / "jobs" / "w1", tmp_path / "jobs" / "w2"
        mine.mkdir(parents=True)
        other.mkdir()
        led = ab.begin_ledger(
            other / "004.drain.json", "turn 004", session="x", workspace=str(ws), carry=True
        )
        try:
            led.start("agy")  # left unverified
        finally:
            ab.end_ledger(led)
        assert "w2" in (ab.drain_problem(mine, str(alias)) or "")
        assert "w2" in (ab.drain_problem(mine, str(ws)) or "")
        assert ab.drain_problem(mine, str(elsewhere)) is None
    finally:  # the link only, never its target
        (os.rmdir if sys.platform == "win32" else os.unlink)(alias)


def test_retire_refuses_while_another_worker_on_its_workspace_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    b.w.registry["w1"]["status"] = "idle"
    ws = b.w.registry["w1"]["agy"]["workspace"]
    other = cw.JOBS / "w2" / "004.drain.json"
    write(other, ledger_json("turn 004", ("started",), session="x", workspace=ws))
    with pytest.raises(SystemExit, match="w2"):
        run_main(monkeypatch, "retire", "--name", "w1", "--force")
    assert b.w.registry["w1"]["status"] == "idle"
    write(other, ledger_json("turn 004", ("started",), session="x", workspace=str(tmp_path)))
    run_main(monkeypatch, "retire", "--name", "w1")  # another worktree's ledger does not block
    assert b.w.registry["w1"]["status"] == "retired"


# ---- Sonnet F1: drain-clear --unreadable --------------------------------------------------------------------


OLD_FORMAT = json.dumps(
    {"scope": "turn 001", "session": SESSION, "launches": [{"argv0": "x", "state": "verified"}]}
)


# review 12 F1: bytes that hide a live process (truncated after a live owner, a malformed survivors list, a POSIX
# null pid) are never parsed for proof; only a reboot after the last write clears them
UNREADABLE = {
    "old-format": OLD_FORMAT,
    "truncated": f'{{"scope": "turn 001", "launches": [{{"owner": {os.getpid()}, "pid": nu',
    "bad-survivors": with_survivors("turn 001", ["unknown"], owner=os.getpid()),
    "null-pid": ledger_json("turn 001", ("started",), pid=None).replace('"session"', '"x"'),
}


@pytest.mark.parametrize("kind", sorted(UNREADABLE))
def test_an_unparsed_ledger_is_cleared_only_after_a_reboot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    old = cw.JOBS / "old" / "001.drain.json"
    write(old, UNREADABLE[kind])
    written = os.stat(old).st_mtime
    ws = b.w.registry["w1"]["agy"]["workspace"]
    assert ab.drain_problem(cw.JOBS / "w1", ws) is not None  # still fails closed everywhere
    clear = ["drain-clear", "--name", "old", "--reason", "checked"]
    with pytest.raises(SystemExit, match="--unreadable"):
        run_main(monkeypatch, *clear)
    for booted in (None, written - 5):  # unknown boot time, or no reboot since the write
        monkeypatch.setattr(cw, "boot_time", lambda value=booted: value)
        with pytest.raises(SystemExit, match="a reboot clears it"):
            run_main(monkeypatch, *clear, "--unreadable")
        assert old.exists()
    monkeypatch.setattr(cw, "boot_time", lambda: written + 5)  # TEST DOUBLE: booted after the write
    assert run_main(monkeypatch, *clear, "--unreadable") == 0
    assert not old.exists()
    [archive] = (cw.JOBS / "old" / ab.DRAIN_ARCHIVE).iterdir()
    kept = json.loads((archive / "reason.json").read_text(encoding="utf-8"))
    assert "001.drain.json" in kept["unreadable"] and kept["booted"] == written + 5
    assert ab.drain_problem(cw.JOBS / "w1", ws) is None


def test_a_ledger_whose_bytes_cannot_be_read_is_never_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "w1"
    write(job / "001.drain.json", OLD_FORMAT)
    monkeypatch.setattr(ab, "REPLACE_WAIT_SECONDS", 0)
    monkeypatch.setattr(Path, "read_bytes", lambda _self: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(SystemExit, match="cannot be read .PermissionError."):
        ab.clear_drain(job, "checked", unreadable=True, booted=2.0**40)  # even after a "reboot"
    assert (job / "001.drain.json").exists()


def _me() -> float:
    started = cw.own_start(os.getpid())
    assert started is not None
    return started


# review 13: the four registry states a reboot does not change, and a process proven alive
REGISTRY_STATES = {
    "alive": lambda: {"launcher_pid": os.getpid(), "launcher_created": _me()},
    "damaged-created": lambda: {"launcher_pid": os.getpid(), "launcher_created": "damaged"},
    # no `worker_created`; the process started at the turn start, so it reads as UNKNOWN
    "legacy-worker": lambda: {"worker_pid": os.getpid()},
    "busy-no-pid": lambda: {"status": "busy"},
    "damaged-pid": lambda: {"worker_pid": "damaged"},
}


def unjudged(b: Any, state: str, turn: str) -> list[str]:
    """Registry entry w1 in `state` with turn start `turn`, a parsed ledger whose launcher and child are gone."""
    for key in cw.PROCESS_KEYS:
        b.w.registry["w1"].pop(key, None)
    b.w.registry["w1"].update({"status": "idle", "last_used": turn, **REGISTRY_STATES[state]()})
    write(cw.JOBS / "w1" / "001.drain.json", ledger_json("turn 001", ("started",)))
    return ["drain-clear", "--name", "w1", "--reason", "checked"]


@pytest.mark.parametrize("state", sorted(REGISTRY_STATES))
def test_an_unjudgeable_registry_entry_is_admitted_only_after_a_boot_after_its_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    # review 14 (P3): the turn start as `now()` stores it, truncated to seconds
    text = dt.datetime.fromtimestamp(_me()).isoformat(timespec="seconds")
    clear = unjudged(b, state, text)
    turn = dt.datetime.fromisoformat(text).timestamp()
    margin = getattr(cw, "DST_FOLD_SECONDS", 3600) + cw.PROCESS_TIME_TOLERANCE_SECONDS + 1
    ledger = cw.JOBS / "w1" / "001.drain.json"
    # unknown boot, no boot since the turn began, a boot inside the margin, a boot at its edge
    for booted in (None, turn - 5, turn + 5, turn + margin):
        monkeypatch.setattr(cw, "boot_time", lambda value=booted: value)
        expected = "still runs" if state == "alive" else "a reboot clears it"
        with pytest.raises(SystemExit, match=expected):
            run_main(monkeypatch, *clear)
        assert ledger.exists()
    # TEST DOUBLE: booted after the turn start plus the margin (review 14)
    monkeypatch.setattr(cw, "boot_time", lambda: turn + margin + 1)
    if state == "alive":  # a process proven alive always refuses
        with pytest.raises(SystemExit, match="still runs"):
            run_main(monkeypatch, *clear)
        return
    assert run_main(monkeypatch, *clear) == 0
    assert not ledger.exists()


def test_an_unreadable_turn_start_refuses_even_after_a_boot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    clear = unjudged(b, "busy-no-pid", "damaged")
    monkeypatch.setattr(cw, "boot_time", lambda: 2.0**40)
    with pytest.raises(SystemExit, match="a reboot clears it"):
        run_main(monkeypatch, *clear)
    del b.w.registry["w1"]["last_used"]  # a missing turn start too
    with pytest.raises(SystemExit, match="a reboot clears it"):
        run_main(monkeypatch, *clear)


def test_drain_clear_refuses_a_damaged_registry_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    b.w.registry["w9"] = "damaged"
    write(cw.JOBS / "w9" / "001.drain.json", ledger_json("turn 001"))
    with pytest.raises(SystemExit, match="registry entry is damaged"):
        run_main(monkeypatch, "drain-clear", "--name", "w9", "--reason", "checked")
    assert (cw.JOBS / "w9" / "001.drain.json").exists()


def test_a_linked_ledger_is_never_cleared(tmp_path: Path) -> None:
    """Review 13 (P3): `lstat`, so a link's target mtime (a file written before the boot) is never the proof."""
    job, target = tmp_path / "w1", tmp_path / "target"
    write(target / "x", "x")
    job.mkdir()
    link_dir(target, job / "001.drain.json")
    try:
        with pytest.raises(SystemExit, match="not a regular"):
            ab.clear_drain(job, "checked", unreadable=True, booted=2.0**40)
    finally:  # the link only, never its target
        (os.rmdir if sys.platform == "win32" else os.unlink)(job / "001.drain.json")
    assert (target / "x").exists()


def test_a_hard_linked_ledger_is_never_cleared(tmp_path: Path) -> None:
    """Review 14 (P3): a second name of an older file would carry that file's mtime."""
    job, older = tmp_path / "w1", tmp_path / "older.json"
    write(older, OLD_FORMAT)
    job.mkdir()
    os.link(older, job / "001.drain.json")
    with pytest.raises(SystemExit, match="singly linked"):
        ab.clear_drain(job, "checked", unreadable=True, booted=2.0**40)
    assert (job / "001.drain.json").exists() and older.exists()


def test_retire_names_the_job_folder_that_holds_the_blocking_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 12 (Sonnet P3): the `drain-clear` hint names `w2`, whose ledger blocks `w1`'s retire."""
    b = TB.Build(tmp_path, monkeypatch)
    b.w.registry["w1"]["status"] = "idle"
    ws = b.w.registry["w1"]["agy"]["workspace"]
    write(
        cw.JOBS / "w2" / "004.drain.json",
        ledger_json("turn 004", ("started",), session="x", workspace=ws),
    )
    with pytest.raises(SystemExit, match="run `drain-clear --name w2 "):
        run_main(monkeypatch, "retire", "--name", "w1", "--force")


# ---- the P3s --------------------------------------------------------------------------------------------------


def test_read_ledger_retries_a_transient_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "001.drain.json"
    write(path, ledger_json("turn 001"))
    monkeypatch.setattr(ab, "REPLACE_WAIT_SECONDS", 0)
    real, calls = Path.read_bytes, []

    def flaky(self: Path) -> bytes:
        """TEST DOUBLE: a writer's replace refuses the first two reads (Windows)."""
        calls.append(1)
        if len(calls) <= 2:
            raise PermissionError(13, "in use")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    assert ab.read_ledger(path)[0] == "turn 001" and len(calls) == 3
    monkeypatch.setattr(Path, "read_bytes", lambda _self: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(SystemExit, match="unreadable"):
        ab.read_ledger(path)


def test_a_job_folder_never_created_holds_no_launch(tmp_path: Path) -> None:
    job = tmp_path / "jobs" / "never"
    assert ab.drain_problem(job, None) is None
    assert ab.clear_drain(job, "host checked") is None
    assert not job.exists()


@pytest.mark.parametrize("drained", [True, False])
def test_the_host_scratch_cleanup_runs_only_after_a_proven_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drained: bool
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    inner, cleaned = ab.run_test_step, []

    def step(argv: list[str], *a: Any, **k: Any) -> Any:
        """TEST DOUBLE: the test step's drain failed (its entry stays `started`) unless `drained`."""
        if not drained:
            L1.unverified(argv)
        return inner(argv, *a, **k)

    def clean(*_a: Any, **_k: Any) -> list[str]:
        """TEST DOUBLE of the host scratch cleanup."""
        cleaned.append(1)
        return []

    monkeypatch.setattr(ab, "run_test_step", step)
    monkeypatch.setattr(cw, "agy_clean_test_scratch", clean)
    b.turn()
    assert cleaned == ([1] if drained else [])
    assert ("test scratch not cleaned (drain unverified)" in b.problems()) is not drained


def test_a_passing_auto_fix_chain_runs_through_the_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch, agy={"auto_fix_turns": 1}, rc=1, output="1 failed in 0.1s")
    inner = ab.run_test_step

    def step(*a: Any, **k: Any) -> Any:
        """TEST DOUBLE: the first turn's tests fail, the auto-fix turn's pass."""
        result = inner(*a, **k)
        b.rc, b.output = 0, "1 passed in 0.01s"
        return result

    monkeypatch.setattr(ab, "run_test_step", step)
    assert b.turn() == 0, b.problems()
    job = cw.JOBS / "w1"
    assert (job / "002.drain.json").exists()
    for name in ("001.drain.json", "002.drain.json"):
        assert all(x["state"] == "verified" for x in ab.read_ledger(job / name)[2])
    L1.admit(job)
    assert L1.send_refusal(b) is None
