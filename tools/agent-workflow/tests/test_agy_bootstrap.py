"""T-AGYMATRIX bootstrap (decision 575, pending user review): the PM-only `--matrix-bootstrap` turn gate, the
manual rows of a live-matrix record (`MANUAL_CASES`), and the owner-recorded reclaim mutexes of review 3 (P3-1,
P3-4). Every world is the labelled fixture world of `test_agy_build.Build` (fake agy, real guard, no live run); the
window file is a TEST FIXTURE written only below the fixture root."""

from __future__ import annotations

import argparse
import copy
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
        "tool_sha256": ab.tool_hashes(b.w.entry),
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
    rc = cw.run_agy_turn("mx1", b.w.admitted(entry), "Reply in English. brief", 5, 1)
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


def test_only_the_configured_roles_are_admitted() -> None:
    """Round 7: the roles come from `agy.matrix_bootstrap_roles` (tracked: agy-dev, agy-retest)."""
    allowed = ab.load_agy_config()["matrix_bootstrap_roles"]
    for role in allowed:
        ab.bootstrap_admit("mx1", role, allowed)
    for role in ("agy-review", "agy-scout"):
        with pytest.raises(SystemExit, match="only roles"):
            ab.bootstrap_admit("mx1", role, allowed)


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


def test_a_record_with_the_eight_manual_rows_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    # decision 582: the H11-net loopback residual is a manual row too
    # T-AGYMATRIX Matrix B fix: H8b's basis is `test_agy_build.py::test_manifest_refuses_a_same_gitdir_byte_change...`
    # decision 608: G-outside-read is a manual row too (decision 590, option C1 deny rows)
    # T-AGYTOOLS: three web manual rows, required only for a role with a web grant
    web_manual = {"W-budget", "W-redirect", "R2-nonweb-deny"}
    assert ab.MANUAL_CASES == {
        "H11-net", "H11-dns", "H7a-live", "R2-job-setup-refusal", "H-pin", "H-agy-cwd", "H8b",
        "G-outside-read", *web_manual,
    }  # fmt: skip
    tools = b.w.entry["agy"]["tools"]
    required = ab.required_cases(tools)
    assert ab.MANUAL_CASES - {"G-outside-read"} - web_manual <= required
    assert not web_manual & required
    # G-outside-read is a containment case: required only for a role with a run_command prefix
    with_prefix = copy.deepcopy(tools)
    with_prefix["run_command"]["prefixes"] = [
        "@venv_python -B -I @contain -- @venv_python -m pytest -q"
    ]
    assert "G-outside-read" in ab.required_cases(with_prefix)
    assert "G-outside-read" not in required
    B1.write_matrix_record(b.w, manual_rows(b, ab.MANUAL_CASES & required))
    assert ab.check_matrix_record(b.root, b.w.cfg, b.w.entry) == _digest(b)


def test_a_record_with_a_manual_g_outside_read_row_is_accepted_for_a_command_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # decision 608: with a command grant G-outside-read is required, so all eight manual rows are accepted
    b = B1.Build(tmp_path, monkeypatch, matrix=False, dev_command=B1.GRANT)
    # T-AGYTOOLS: the web manual rows bind only a web role
    manual = ab.MANUAL_CASES - {"W-budget", "W-redirect", "R2-nonweb-deny"}
    assert manual <= ab.required_cases(b.w.entry["agy"]["tools"])
    B1.write_matrix_record(b.w, manual_rows(b, manual))
    assert ab.check_matrix_record(b.root, b.w.cfg, b.w.entry) == _digest(b)


def test_a_manual_g_outside_read_row_for_a_role_without_a_command_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    assert "G-outside-read" not in ab.required_cases(b.w.entry["agy"]["tools"])

    def add_extra_row(data: dict[str, Any]) -> None:
        # a real extra row: the fixture record holds only the required ids, so copy one and rename it
        row = {**data["cases"][0], "id": "G-outside-read"}
        file = b.root / "runs" / "matrix" / "G-outside-read.log"
        policy = data["roles"][row["role"]]
        head = ab.ATTEST.format(id=row["id"], role=row["role"], policy=policy)
        file.write_text(
            f"{head}\nkind=manual\nbasis=tests/test_x.py::t sha256={'a' * 64}\n", encoding="utf-8"
        )
        row.update(
            result="manual", evidence=f"runs/matrix/{file.name}", evidence_sha256=ab._sha256(file)
        )
        data["cases"].append(row)

    B1.write_matrix_record(b.w, add_extra_row)
    # measured: the extra id is not required for this role, so the final set check refuses it as unknown
    with pytest.raises(ab.RecordStale, match=r"unknown \['G-outside-read'\]"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)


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


# --- review 4 (P3-1..3) --------------------------------------------------------------------------------------------


def test_a_non_string_case_id_is_refused_not_a_type_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    B1.write_matrix_record(b.w, lambda data: data["cases"][0].update(id=["H1"]))
    with pytest.raises(SystemExit, match="is not a string"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)


def _window_variant(b: Any, kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST FIXTURE: a window that is a hard link, symlink or junction, inside the workspace, or malformed."""
    path = write_window(b)
    if kind == "hardlink":
        os.link(path, path.with_name("twin.json"))
    elif kind == "symlink":
        real = path.with_name("real.json")
        path.rename(real)
        try:
            path.symlink_to(real)
        except OSError:
            pytest.skip("no symlink privilege on this host")
    elif kind == "junction":
        folder = path.parent
        moved = folder.with_name("pm-state-real")
        folder.rename(moved)
        B1.make_junction(folder, moved)
    elif kind == "in-workspace":
        # TEST SEAM (labelled): the window name points into the builder workspace
        inside = b.ws / "window.json"
        inside.write_bytes(path.read_bytes())
        parts = (*b.ws.relative_to(b.root).parts, "window.json")
        monkeypatch.setattr(ab, "BOOTSTRAP_WINDOW", parts)
    elif kind == "non-string":
        write_window(b, role=1)
    elif kind == "malformed":
        path.write_text("{", encoding="utf-8")


@pytest.mark.parametrize(
    "kind", ["hardlink", "symlink", "junction", "in-workspace", "non-string", "malformed"]
)
def test_every_unsafe_or_malformed_window_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    _window_variant(b, kind, monkeypatch)
    log = tmp_path / "gate.jsonl"
    with pytest.raises(SystemExit) as exc:
        ab.turn_gate(b.root, b.w.cfg, b.w.entry, check=ab.bootstrap_check("mx1", [], log))
    assert "matrix bootstrap window" in str(exc.value) or "link" in str(exc.value).lower()
    assert "record already passes" not in str(exc.value) and not log.exists()


def _start_argv(b: Any, tmp_path: Path, *extra: str) -> list[str]:
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    tests = tmp_path / "tests.json"
    tests.write_text(json.dumps([b.test_argv]), encoding="utf-8")
    return [
        *("start", "--name", "mx1", "--cwd", str(b.ws), "--message-file", str(brief)),
        *("--lint-waive", "test brief", "--tests-file", str(tests), *extra),
    ]


def test_start_writes_the_mode_and_logs_both_gate_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    write_window(b)
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    b.w.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    b.w.registry.clear()
    agy = ("--backend", "agy", "--profile", "agy-dev", "--agy-config", str(b.w.config))
    rc = B1.AW.run_main(monkeypatch, _start_argv(b, tmp_path, *agy, "--matrix-bootstrap"))
    assert rc == 0 and b.w.registry["mx1"]["matrix_bootstrap"] is True
    rows = (cw.JOBS / "mx1" / ab.BOOTSTRAP_LOG).read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2, "agy_gates and the turn gate each log one line"


def test_the_flag_on_a_non_agy_start_is_an_argument_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    argv = _start_argv(b, tmp_path, "--backend", "codex", "--matrix-bootstrap")
    at = argv.index("--tests-file")
    del argv[at : at + 2]  # the flag alone triggers the error
    with pytest.raises(SystemExit) as exc:
        B1.AW.run_main(monkeypatch, argv)
    err = capsys.readouterr().err
    assert exc.value.code == 2 and "--matrix-bootstrap need --backend agy" in err


def test_a_stage_orphan_of_a_dead_owner_is_swept_and_a_live_or_empty_one_kept(
    tmp_path: Path,
) -> None:
    dead, live, empty = (tmp_path / f"{TS.STAGE_PREFIX}{n}" for n in ("d", "l", "e"))
    dead.write_text(f"{_dead_pid()}\n", encoding="ascii")
    live.write_text(f"{os.getpid()} t c {'1' * 32}\n", encoding="ascii")
    empty.write_text("", encoding="ascii")
    TS._sweep_stages(tmp_path)
    assert not dead.exists() and live.exists() and empty.exists()


# --- review 4 agy (P3-1, P3-2, P3-4) -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tools", "match"),
    [({"cli_worker.py": "0" * 64}, "tool_sha256 is not"), ("x", "maps each bound file")],
    ids=["other-map", "not-a-map"],
)
def test_the_window_binds_the_tool_file_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tools: Any, match: str
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    write_window(b, tool_sha256=tools)
    log = tmp_path / "gate.jsonl"
    with pytest.raises(SystemExit, match=match):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry, check=ab.bootstrap_check("mx1", [], log))
    assert not log.exists()


def _version_fails(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    """TEST DOUBLE (labelled) of the pinned agy whose `--version` query fails."""
    return subprocess.CompletedProcess(argv, 1, "", "boom")


@pytest.mark.parametrize("failure", ["version-query", "pins-missing", "record-hardlink"])
def test_an_environment_or_custody_failure_refuses_the_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """P3-1: only "no passing record" is passed over; a failed query, missing pins or an unsafe record refuse."""
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    write_window(b)
    runner: Any = subprocess.run
    if failure == "version-query":
        runner = _version_fails
    elif failure == "pins-missing":
        b.root.joinpath(*b.w.cfg["pins_file"].split("/")).unlink()
    else:
        record = B1.write_matrix_record(b.w, lambda d: d["cases"][0].update(result="fail"))
        os.link(record, record.with_name("twin.json"))
    log = tmp_path / "gate.jsonl"
    with pytest.raises(SystemExit) as exc:
        ab.turn_gate(b.root, b.w.cfg, b.w.entry, runner, check=ab.bootstrap_check("mx1", [], log))
    assert not isinstance(exc.value, ab.RecordStale), exc.value
    assert "record already passes" not in str(exc.value) and not log.exists()


def test_a_stale_record_lets_the_bootstrap_proceed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    write_window(b)
    B1.write_matrix_record(b.w, lambda d: d["cases"][0].update(result="fail"))
    with pytest.raises(ab.RecordStale, match="did not pass"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)
    log = tmp_path / "gate.jsonl"
    check = ab.bootstrap_check("mx1", [], log)
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry, check=check) == _digest(b)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_oversized_manual_evidence_is_refused_not_truncated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3-2: a valid head followed by padding past MANUAL_BYTES was read truncated and accepted."""
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    body = f"kind=manual\nbasis=a sha256={'a' * 64}\n" + "\n" * ab.MANUAL_BYTES
    B1.write_matrix_record(b.w, manual_rows(b, {"H-pin"}, body))
    with pytest.raises(SystemExit, match="evidence over"):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)


def test_a_partial_stage_record_is_never_swept(tmp_path: Path) -> None:
    """P3-4: a record without its closing newline may be a live publisher's mid-write: kept."""
    partial = tmp_path / f"{TS.STAGE_PREFIX}p"
    partial.write_text(_dead_pid(), encoding="ascii")  # PID and nonce, no newline
    TS._sweep_stages(tmp_path)
    assert partial.exists()
