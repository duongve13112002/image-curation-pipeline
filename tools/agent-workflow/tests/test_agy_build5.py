"""T-AGYBUILD2, decision 559: the `agy-dev` command grant enabled. F2 option (1): every builder command runs through
the root's `agy_contain.py`, whose own Job ends the command's tree when it returns; F3: the host holds one machine
test slot around the turn, so the sandboxed command writes no lock. Red-first on `890229d7`.

TEST DOUBLES (labelled): `fake_agy.py`, the `World`/`Build` fixtures and their `SlotDouble` (test_slot lock API);
a recorder replaces `run_contained` in the wrapper's fail-closed tests. The wrapper tests start real Python
processes; a survivor is stopped by its recorded PID only. No live agy, no network.
"""

from __future__ import annotations

import importlib.util
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_build5_b1", HERE / "test_agy_build.py")
AW, ab, cw = B1.AW, B1.ab, B1.cw
ts = _load("t_agy_build5_ts", TOOLS / "test_slot.py")
CONTAIN = TOOLS / "agy_contain.py"
WINDOWS = sys.platform == "win32"
STATE = "job_empty" if WINDOWS else "unverified"
# the inner command: starts a child detached from its console and process group, records its PID, exits `rc`
INNER = """
import os, subprocess, sys
flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
if sys.argv[1] != "-":
    # the base interpreter: a detached venv launcher starts the real python with a visible console of its own
    child = subprocess.Popen(
        [getattr(sys, "_base_executable", sys.executable), "-B", "-c", "import time\\nwhile True: time.sleep(0.05)"],
        creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    open(sys.argv[1], "w", encoding="ascii").write(str(child.pid))
sys.exit(int(sys.argv[2]))
"""


def _stop(pid: int) -> None:
    """Stop a survivor by its recorded PID only (footer rule 7)."""
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def _inner(tmp_path: Path) -> Path:
    script = tmp_path / "inner.py"
    script.write_text(INNER, encoding="utf-8")
    return script


# F2 option (1): the command wrapper ----------------------------------------------------------------------------


def test_the_wrapper_ends_a_detached_child_when_the_command_returns(tmp_path: Path) -> None:
    inner, pids = _inner(tmp_path), []
    try:
        # control: without the wrapper the detached child outlives the command (the F2 race window)
        bare = subprocess.run(
            [sys.executable, "-B", str(inner), str(tmp_path / "bare.pid"), "0"], timeout=60
        )
        assert bare.returncode == 0
        pids.append(int((tmp_path / "bare.pid").read_text(encoding="ascii")))
        assert ts._alive(pids[0]), "the control child should outlive its command"
        wrapped = subprocess.run(
            [sys.executable, "-B", "-I", str(CONTAIN), "--", sys.executable, "-B", str(inner)]
            + [str(tmp_path / "w.pid"), "3"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        pids.append(int((tmp_path / "w.pid").read_text(encoding="ascii")))
        assert wrapped.returncode == 3, wrapped.stderr  # the command's own code
        # gone when the wrapper returned, not at turn end; the wrapper reports what it ended
        assert not ts._alive(pids[1])
        expected = "survivors_killed" if WINDOWS else "unverified"
        assert f"agy_contain: containment={expected}" in wrapped.stderr
    finally:
        for pid in pids:
            _stop(pid)


def test_the_wrapper_passes_the_command_code_and_output_through(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(CONTAIN), "--", sys.executable, "-B", "-c"]
        + ["import sys; print('inner-out'); sys.exit(5)"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tmp_path,
    )
    assert done.returncode == 5
    assert "inner-out" in done.stdout
    assert done.stderr.strip().splitlines()[-1] == f"agy_contain: containment={STATE}"
    # the wrapper writes no file of its own
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def _wrapper(monkeypatch: pytest.MonkeyPatch, result: Any) -> tuple[Any, list[tuple[Any, ...]]]:
    mod = _load("t_agy_build5_contain", CONTAIN)
    calls: list[tuple[Any, ...]] = []

    def run_contained(*a: Any) -> Any:
        """TEST DOUBLE of `agy_backend.run_contained`."""
        calls.append(a)
        if isinstance(result, BaseException):
            raise result
        return result

    fake = SimpleNamespace(run_contained=run_contained, DRAIN_STATE=ab.DRAIN_STATE)
    monkeypatch.setattr(mod, "backend", lambda: fake)
    return mod, calls


@pytest.mark.parametrize(
    "result, state",
    [((0, False, "drain_unverified"), "drain_unverified"), (OSError("no job"), "setup_failed")],
)
def test_the_wrapper_fails_closed_when_it_cannot_verify_the_drain(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], result: Any, state: str
) -> None:
    mod, calls = _wrapper(monkeypatch, result)
    assert mod.main(["--", "cmd", "arg"]) == mod.CONTAIN_FAILED_RC
    assert f"agy_contain: containment={state}" in capsys.readouterr().err
    argv, _env, cwd, timeout, out, err = calls[0][:6]
    # the command as given, in agy's terminal cwd, inherited stdio, no own time bound (the turn bounds it)
    assert (argv, cwd, timeout, out, err) == (["cmd", "arg"], Path.cwd(), None, 1, 2)


def test_the_wrapper_keeps_the_code_of_a_verified_command(monkeypatch: pytest.MonkeyPatch) -> None:
    for state in ("job_empty", "survivors_killed", "unverified"):
        mod, _ = _wrapper(monkeypatch, (4, False, state))
        assert mod.main(["--", "cmd"]) == 4


@pytest.mark.parametrize("argv", [[], ["cmd"], ["--"], ["-x", "--", "cmd"]])
def test_the_wrapper_refuses_a_malformed_call(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    mod, calls = _wrapper(monkeypatch, (0, False, "job_empty"))
    assert mod.main(argv) == 2 and calls == []


def test_the_matrix_record_binds_the_wrapper_bytes() -> None:
    assert ab.MATRIX_FILES["agy_contain.py"] == CONTAIN
    assert ab.CONTAIN_SCRIPT == ("tools", "agent-workflow", "agy_contain.py")


# F3: the host holds the test slot ------------------------------------------------------------------------------


def _spy_launch(monkeypatch: pytest.MonkeyPatch, events: list[str], fail: bool = False) -> None:
    real = cw.launch_turn

    def spy(*a: Any, **k: Any) -> int:
        events.append("agy-start")
        try:
            if fail:
                raise KeyboardInterrupt
            return int(real(*a, **k))
        finally:
            events.append("agy-drained")

    monkeypatch.setattr(cw, "launch_turn", spy)


def test_a_command_turn_holds_one_slot_from_before_agy_until_after_the_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)  # decision 560: the test-only grant
    events = b.w.slot_events
    _spy_launch(monkeypatch, events)
    release = b.w.slot.release
    monkeypatch.setattr(
        b.w.slot, "release", lambda s: (events.append(f"tests-run={len(b.runs)}"), release(s))
    )
    assert b.turn() == 0, b.problems()
    # the slot is the root's pool; released before the host's own test step takes its slot
    assert events == [
        f"acquire:{cw.ROOT}",
        "agy-start",
        "agy-drained",
        "tests-run=0",
        "release:slot-0",
    ]
    assert b.runs, "the host test step still runs after the turn"


def test_an_interrupted_command_turn_still_releases_the_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    _spy_launch(monkeypatch, b.w.slot_events, fail=True)
    with pytest.raises(KeyboardInterrupt):
        b.turn()
    assert b.w.slot_events[-1] == "release:slot-0"


def test_a_slot_the_root_cannot_take_refuses_the_turn_before_agy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    b.w.slot.refuse = True
    _spy_launch(monkeypatch, b.w.slot_events)
    with pytest.raises(SystemExit, match="test slot"):
        b.turn()
    assert "agy-start" not in b.w.slot_events
    assert b.w.registry["w1"]["status"] == "error refused"


def test_roles_without_a_builder_command_take_no_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)  # agy-review: no prefix
    assert w.turn({"calls": []}) == 0
    assert w.slot_events == []
    roles = ab.load_agy_config()["roles"]
    entry = {"session_id": "s1", "agy": {"tools": roles["agy-retest"]["tools"]}}
    # code review 2: a read-only command role gets the host slot too; a builder without a prefix runs no command
    lock = AW.SlotDouble([])
    monkeypatch.setattr(cw, "TEST_SLOT_LOCK", lock)
    assert cw.take_command_slot("w1", entry, ab) == (lock, "slot-0")
    dev = {
        **roles["agy-dev"]["tools"],
        "run_command": {"prefixes": [], "flags": [], "test_roots": []},
    }
    assert cw.take_command_slot("w1", {"session_id": "s1", "agy": {"tools": dev}}, ab) is None


def test_the_slot_lock_api_holds_and_releases_one_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ts, "SLOTS", tmp_path / "slots")
    slot = ts.acquire(tmp_path)
    assert slot.parent == tmp_path / "slots" / "locks"
    assert slot.read_text(encoding="ascii").split()[0] == str(os.getpid())
    ts.release(slot)
    assert not slot.exists()
    ts.release(slot)  # idempotent


def test_the_slot_lock_api_refuses_a_root_of_another_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def took(*_a: Any) -> Path:
        """TEST DOUBLE: taking the machine's real slot here would wait on this very test run."""
        raise AssertionError("a slot was taken for a foreign root")

    monkeypatch.setattr(ts, "_acquire", took)
    monkeypatch.setattr(ts, "slots_dir", lambda: tmp_path / "pool")
    with pytest.raises(ts.SlotRootError):
        ts.acquire(tmp_path)  # no `.git` entry: no main checkout, no slot
