"""T-AGYMATRIX bootstrap (decision 575, pending user review): the PM-only `--matrix-bootstrap` turn gate, the
manual rows of a live-matrix record (`MANUAL_CASES`), and the owner-recorded reclaim mutexes of review 3 (P3-1,
P3-4). Every world is the labelled fixture world of `test_agy_build.Build` (fake agy, real guard, no live run); the
window file is a TEST FIXTURE written only below the fixture root."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
AW_DIR = HERE.parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_build_bs", HERE / "test_agy_build.py")
ab, cw, g = B1.ab, B1.cw, B1.guard
NO_DEV = B1.ROLE != "agy-dev"
pytestmark = pytest.mark.skipif(NO_DEV, reason="the tracked profile has no agy-dev role")
ROW_KEYS = {"time_utc", "argv", "role", "policy_sha256", "tool_sha256", "bootstrap"}


def _digest(b: Any) -> str:
    return str(ab.gate_snapshot(b.w.cfg, b.root, b.w.entry, os.environ)[1])


def write_window(b: Any, **over: Any) -> Path:
    """TEST FIXTURE: the PM's bootstrap window, inside the fixture root only."""
    data = {
        "role": "agy-dev",
        "policy_sha256": _digest(b),
        "expires_utc": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    data.update(over)
    path = b.root.joinpath(*ab.BOOTSTRAP_WINDOW)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v for k, v in data.items() if v is not None}), encoding="utf-8")
    return path


def test_a_bootstrap_turn_runs_and_logs_every_gate_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    write_window(b)
    entry = {**b.w.entry, "matrix_bootstrap": True}
    b.w.registry["mx1"] = entry
    b.w.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    rc = cw.run_agy_turn("mx1", {**entry, "_usage": {}}, "Reply in English. brief", 5, 1)
    assert rc == 0, b.w.registry["mx1"].get("last_problems")
    rows = (cw.JOBS / "mx1" / ab.BOOTSTRAP_LOG).read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 and b.runs, "one gate call logged, the PM test set ran"
    row = json.loads(rows[0])
    assert set(row) == ROW_KEYS and row["bootstrap"] is True and row["role"] == "agy-dev"
    assert row["policy_sha256"] == _digest(b) and row["argv"] == sys.argv[1:]
    assert row["tool_sha256"] == ab.tool_hashes(entry)
    # the same worker without the mode: the record check refuses (no record exists)
    with pytest.raises(SystemExit, match="agy.matrix_record .*missing"):
        cw.run_agy_turn("w1", {**b.w.entry, "_usage": {}}, "Reply in English. brief", 5, 2)


@pytest.mark.parametrize(
    ("case", "match"),
    [
        ("name", "must start with 'mx'"),
        ("no-window", "window.*missing"),
        ("expired", "expired"),
        ("naive", "no UTC offset"),
        ("not-iso", "not an ISO 8601"),
        ("extra-key", "exactly"),
        ("window-role", "names role"),
        ("digest", "policy_sha256 is not"),
        ("record-passes", "record already passes; drop --matrix-bootstrap"),
    ],
)
def test_every_bootstrap_condition_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, match: str
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=case == "record-passes")
    over: dict[str, Any] = {
        "expired": {"expires_utc": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()},
        "naive": {"expires_utc": "2999-01-01T00:00:00"},
        "not-iso": {"expires_utc": "tomorrow"},
        "extra-key": {"note": "x"},
        "window-role": {"role": "agy-retest"},
        "digest": {"policy_sha256": "0" * 64},
    }.get(case, {})
    if case != "no-window":
        write_window(b, **over)
    log = tmp_path / "gate.jsonl"
    check = ab.bootstrap_check("w1" if case == "name" else "mx1", [], log)
    with pytest.raises(SystemExit, match=match):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry, subprocess.run, check=check)
    assert not log.exists(), "a refused gate call logs nothing"


def test_only_the_dev_role_is_admitted() -> None:
    ab.bootstrap_admit("mx1", "agy-dev")
    for role in ("agy-retest", "agy-review"):
        with pytest.raises(SystemExit, match="only role 'agy-dev'"):
            ab.bootstrap_admit("mx1", role)


@pytest.mark.parametrize(
    ("stored", "flag", "match"),
    [(True, False, "sent only with --matrix-bootstrap"), (False, True, "only to a worker started")],
)
def test_send_neither_drops_nor_adds_the_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stored: bool, flag: bool, match: str
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    b.w.registry["mx1"] = {**b.w.entry, **({"matrix_bootstrap": True} if stored else {})}
    a = argparse.Namespace(cmd="send", name="mx1", matrix_bootstrap=flag)
    with pytest.raises(SystemExit, match=match):
        cw.agy_gates(a, None)


def test_the_flag_on_a_non_agy_send_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    b.w.registry["mx2"] = {"backend": "codex"}
    with pytest.raises(SystemExit, match="only to a live agy worker"):
        cw.agy_gates(argparse.Namespace(cmd="send", name="mx2", matrix_bootstrap=True), None)


# --- manual rows ---------------------------------------------------------------------------------------------------


def manual_rows(b: Any, ids: Any, body: str | None = None) -> Any:
    """TEST FIXTURE: `write_matrix_record` mutation turning `ids` into manual rows with labelled evidence."""

    def mutate(data: dict[str, Any]) -> None:
        for row in data["cases"]:
            if row["id"] not in ids:
                continue
            file = b.root.joinpath(*row["evidence"].split("/"))
            policy = data["roles"][row["role"]]
            head = ab.ATTEST.format(id=row["id"], role=row["role"], policy=policy)
            text = f"kind=manual\nbasis=tests/test_x.py::t sha256={'a' * 64}\n"
            file.write_text(f"{head}\n{text if body is None else body}", encoding="utf-8")
            row.update(result="manual", evidence_sha256=ab._sha256(file))

    return mutate


def test_a_record_with_the_five_manual_rows_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    assert ab.MANUAL_CASES <= ab.required_cases(b.w.entry["agy"]["tools"])
    B1.write_matrix_record(b.w, manual_rows(b, ab.MANUAL_CASES))
    assert ab.check_matrix_record(b.root, b.w.cfg, b.w.entry) == _digest(b)


def test_manual_is_refused_for_any_other_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    B1.write_matrix_record(b.w, manual_rows(b, {"H1"}))
    with pytest.raises(SystemExit, match="case 'H1' did not pass"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)


@pytest.mark.parametrize(
    "body",
    [
        f"basis=a sha256={'a' * 64}\n",  # no kind line
        "kind=manual\n",  # no basis
        "kind=manual\n\n\n",  # blank lines are no basis
        "kind=manual\nbasis=a sha256=xyz\n",  # not a sha256
        f"kind=manual\nbasis=a sha256={'a' * 64}\nfree text\n",  # every later line is a basis
    ],
    ids=["no-kind", "no-basis", "blank", "bad-hash", "stray-line"],
)
def test_manual_evidence_without_kind_and_basis_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    B1.write_matrix_record(b.w, manual_rows(b, {"H-pin"}, body))
    with pytest.raises(SystemExit, match="manual case 'H-pin'"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)


# --- reclaim mutexes (review 3 P3-1, P3-4) -------------------------------------------------------------------------


def _dead_pid() -> str:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(30)
    return f"{proc.pid} {'b' * 32}"


def test_test_slot_reclaims_a_dead_reclaimers_mutex_and_keeps_a_live_one(tmp_path: Path) -> None:
    ts = _load("t_test_slot_bs", AW_DIR / "test_slot.py")
    slot, mutex = tmp_path / "slot-0.lock", tmp_path / "slot-0.lock.reclaim"
    text = f"{_dead_pid()}\n"
    slot.write_text(text, encoding="ascii")
    mutex.write_text(_dead_pid(), encoding="ascii")  # a reclaimer killed in its window
    assert ts._reclaim(slot, text, int(text.split()[0])) is True and not slot.exists()
    assert not mutex.exists() and [p.name for p in tmp_path.iterdir()] == []
    for kept in (f"{os.getppid()} x", "not-a-pid"):
        mutex.write_text(kept, encoding="ascii")
        assert ts._take_mutex(mutex) is False and mutex.read_text(encoding="ascii") == kept
    mutex.unlink()
    assert ts._take_mutex(mutex) is True
    assert mutex.read_text(encoding="ascii").split()[0] == str(os.getpid())


def test_the_guard_reclaims_a_dead_mutex_and_never_ignores_a_failed_unlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    mutex, lock = state / g.RECLAIM_LOCK, state / g.DECIDE_LOCK
    mutex.write_text(_dead_pid(), encoding="ascii")
    assert g.take_mutex(state, mutex) is True
    assert g.lock_owner(mutex.read_text("ascii")) == os.getpid()
    mutex.unlink()
    live = f"{os.getppid()} {'a' * 32}"
    mutex.write_text(live, encoding="ascii")
    assert g.take_mutex(state, mutex) is False and mutex.read_text(encoding="ascii") == live
    mutex.unlink()
    lock.write_text(_dead_pid(), encoding="ascii")
    real = g.unlink_bounded
    # TEST SPY (labelled): the mutex cannot be removed (a reader holds it open for longer than the retries)
    monkeypatch.setattr(g, "unlink_bounded", lambda p: False if p == mutex else real(p))
    with pytest.raises(g.Denied, match="reclaim mutex could not be removed"):
        g.reclaim_dead_lock(state, lock)
    assert not lock.exists() and g.lock_owner(mutex.read_text("ascii")) == os.getpid()


# --- slot-lock unlinks and publish (security review 3 F1-F3) -------------------------------------------------------

TS = _load("t_test_slot_bs2", AW_DIR / "test_slot.py")


def test_release_retries_a_reader_held_slot_lock_and_never_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: a reader holding the lock open (real on Windows) and the portable twin (`os.unlink` refused)."""
    slot = tmp_path / "slot-0.lock"
    assert TS._publish(slot) and TS._publish(slot) is False
    text = slot.read_text(encoding="ascii")
    assert text.endswith("\n") and text.split()[0] == str(os.getpid()), "published whole (F3)"
    with slot.open(encoding="ascii"):
        held = TS.release(slot)
    assert held is (sys.platform != "win32") and slot.exists() is not held
    TS._publish(slot)
    real, refused = os.unlink, []

    # TEST SPY (labelled): a reader holds the lock open for longer than the retries
    def unlink(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == slot:
            refused.append(path)
            raise PermissionError(13, "in use by a reader", str(path))
        real(path, *args, **kwargs)

    monkeypatch.setattr(TS.os, "unlink", unlink)
    assert TS.release(slot) is False and len(refused) == TS.UNLINK_TRIES and slot.exists()
    monkeypatch.setattr(TS.os, "unlink", real)
    assert TS.release(slot) is True and not slot.exists()


def test_an_empty_slot_lock_is_reclaimed_only_while_still_empty(tmp_path: Path) -> None:
    """F3: an empty lock (an older in-place writer killed before its write) is reclaimed inside the mutex."""
    slot = tmp_path / "slot-0.lock"
    slot.write_text("", encoding="ascii")
    assert TS._reclaim(slot, "", None) is True and not slot.exists()
    slot.write_text(f"{os.getpid()} t c {'1' * 32}\n", encoding="ascii")  # written meanwhile
    assert TS._reclaim(slot, "", None) is False and slot.exists()


class RefusingLock:
    """TEST DOUBLE (labelled) of the test_slot lock API whose release a reader keeps refusing."""

    SlotWaitStopped = RuntimeError

    def __init__(self) -> None:
        self.calls = 0

    def release(self, slot: Any) -> bool:
        self.calls += 1
        return False


def test_the_holder_keeps_an_unreleased_slot_and_close_never_raises(tmp_path: Path) -> None:
    """F1, F2: `close` joins the thread, reports what stays, and raises nothing; the turn-end release neither."""
    state = tmp_path / "state"
    state.mkdir()
    lock = RefusingLock()
    holder = cw.CommandSlotHolder(lock, state, g, 30)
    holder.start()
    holder.slot = "slot-0"
    holder.close()
    assert not holder.thread.is_alive() and lock.calls == 1 and holder.own_slot is None
    assert any("not removed at the turn end" in e for e in holder.errors)
    assert cw.release_turn_slot((lock, "slot-1")) is False
