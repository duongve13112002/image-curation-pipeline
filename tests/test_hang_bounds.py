"""T-HANG: every bounded join, shutdown and refill wake of the build ends near `runtime.teardown_timeout_s`.

Every stuck peer here is a TEST DOUBLE (an `Event` nobody sets); `SECONDS` is a non-default teardown budget."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import curation.cli  # noqa: F401 - loads `curation.cli.main`, the module read from `sys.modules` below
from curation import cancel, teardown

main_mod = sys.modules["curation.cli.main"]  # `curation.cli.main` as an attribute is the function

SECONDS = 0.3  # non-default runtime.teardown_timeout_s of the stuck-peer doubles
SLACK = 1.5  # scheduling slack of a loaded CI host
CHILD = Path(__file__).with_name("hang_entry_child.py")


def _child_env() -> dict[str, str]:
    """The child imports the same `curation` this test imported, with or without `PYTHONPATH` in the parent."""
    src = str(Path(curation.__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src, env.get("PYTHONPATH", "")) if p)
    return env


def _stuck_thread(release: threading.Event) -> threading.Thread:
    """TEST DOUBLE of a peer that never returns until the test releases it."""
    thread = threading.Thread(target=release.wait, daemon=True)
    thread.start()
    return thread


def test_join_bounded_abandons_a_stuck_thread_at_the_cutoff() -> None:
    release = threading.Event()
    thread = _stuck_thread(release)
    before = len(teardown.abandoned())
    start = time.monotonic()
    try:
        with cancel.scope(), pytest.raises(teardown.OperationCutoff) as caught:
            teardown.join_bounded(thread, SECONDS, "stage", "op")
    finally:
        release.set()
    elapsed = time.monotonic() - start
    assert SECONDS <= elapsed < SECONDS + SLACK
    row = teardown.abandoned()[-1]
    assert len(teardown.abandoned()) == before + 1 and row.operation == "op" and row.thread_id == thread.ident
    assert "unsettled op" in str(caught.value)


def test_a_stop_moves_the_cutoff_earlier_and_raises_cancelled() -> None:
    release = threading.Event()
    thread = _stuck_thread(release)
    try:
        with cancel.scope():
            cancel.request("test")
            start = time.monotonic()
            with pytest.raises(cancel.Cancelled):
                teardown.join_bounded(thread, SECONDS, "stage", "op")
            assert time.monotonic() - start < SECONDS + SLACK
    finally:
        release.set()


def test_a_settled_peer_is_not_abandoned() -> None:
    thread = threading.Thread(target=lambda: None, daemon=True)
    thread.start()
    before = len(teardown.abandoned())
    with cancel.scope():
        teardown.join_bounded(thread, SECONDS, "stage", "op")
    assert len(teardown.abandoned()) == before


def test_no_stop_means_no_cutoff_for_a_stop_relative_wait() -> None:
    """Decision 467: no watchdog. Without a stop the future wait ends only when the peer does."""
    with cancel.scope(), ThreadPoolExecutor(1) as pool:
        future = pool.submit(time.sleep, SECONDS)
        future.add_done_callback(teardown.wake)
        teardown.await_settled("stage", "op", future.done, lambda: cancel.stop_cutoff(SECONDS))
        assert future.done()


def test_exit_settled_keeps_the_inflight_error_and_notes_the_cutoff() -> None:
    release = threading.Event()
    thread = _stuck_thread(release)
    inflight = ValueError("primary")
    try:
        with cancel.scope():
            teardown.exit_settled(inflight, lambda: teardown.join_bounded(thread, SECONDS, "stage", "op"))
    finally:
        release.set()
    assert any("teardown:" in note and "unsettled op" in note for note in inflight.__notes__)


def test_g2_dedup_failure_path_does_not_wait_for_a_stuck_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """G2 wiring: the `except` path of the pairs phase cancels queued blocks and bounds the running one."""
    import inspect

    from curation.dedup import run as dedup_run

    source = inspect.getsource(dedup_run)
    assert "shutdown(wait=True" not in source and "teardown.await_settled" in source
    release = threading.Event()
    pool = ThreadPoolExecutor(1)
    futures = [pool.submit(release.wait)]
    start = time.monotonic()
    try:
        with cancel.scope():
            pool.shutdown(wait=False, cancel_futures=True)
            entered = time.monotonic()
            teardown.exit_settled(
                RuntimeError("block failed"),
                lambda: teardown.await_settled(
                    "dedup_pairs",
                    "running pairs blocks",
                    lambda: all(f.done() for f in futures),
                    lambda: teardown.close_deadline(SECONDS, entered),
                ),
            )
    finally:
        release.set()
    assert time.monotonic() - start < SECONDS + SLACK


def test_g4_prefetcher_exit_is_bounded_by_its_teardown_budget() -> None:
    from curation.gpu_pass.shard import Prefetcher

    release = threading.Event()
    settings = SimpleNamespace(teardown_timeout_s=SECONDS, max_image_pixels=100)  # labelled settings double
    prefetcher = Prefetcher(
        [], [], 1, 1, 1, teardown_s=settings.teardown_timeout_s, max_pixels=settings.max_image_pixels
    )
    prefetcher._thread = threading.Thread(target=release.wait, daemon=True)  # TEST DOUBLE: a stuck chunk read
    start = time.monotonic()
    try:
        with cancel.scope(), pytest.raises(teardown.OperationCutoff):
            with prefetcher:
                pass
    finally:
        release.set()
    assert time.monotonic() - start < SECONDS + SLACK


@pytest.mark.parametrize("module", ["curation.storage.scratch", "curation.gpu_pass.fetch"])
def test_g5_heartbeat_exit_is_bounded_by_the_command_clock(module: str) -> None:
    import importlib

    beat_cls: Any = importlib.import_module(module)._Heartbeat
    release = threading.Event()
    beat = beat_cls.__new__(beat_cls)
    beat._stop = threading.Event()
    beat._thread = _stuck_thread(release)  # TEST DOUBLE: a touch held by a stalled mount
    start = time.monotonic()
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)
            with pytest.raises(teardown.OperationCutoff):
                beat.__exit__(None, None, None)
    finally:
        release.set()
    assert time.monotonic() - start < SECONDS + SLACK


def test_g7_a_terminal_refill_failure_wakes_the_parked_peers() -> None:
    from curation.vlm.ledger import Lease

    backend = SimpleNamespace(max_concurrency=1, admission_block_calls=1)
    entered = threading.Event()
    release = threading.Event()

    class Stop(BaseException):
        """TEST DOUBLE of a terminal exception raised inside the ledger reserve."""

    def reserve(*_: object) -> Any:
        entered.set()
        release.wait(5.0)
        raise Stop

    ledger = SimpleNamespace(reserve=reserve)
    lease = Lease(ledger, backend)  # type: ignore[arg-type]
    outcomes: list[str] = []

    def draw() -> None:
        try:
            lease.draw("r", "k")
        except BaseException as exc:  # noqa: BLE001 - the outcome is the assertion
            outcomes.append(type(exc).__name__)

    first = threading.Thread(target=draw, daemon=True)
    first.start()
    assert entered.wait(5.0)
    peer = threading.Thread(target=draw, daemon=True)
    peer.start()
    time.sleep(0.05)  # the peer parks in `_cond.wait()` behind the refiller
    release.set()
    first.join(5.0)
    entered.clear()
    peer.join(5.0)  # woken by the refiller's notify, the peer refills itself and raises the same way
    assert not peer.is_alive() and outcomes == ["Stop", "Stop"]


def test_g1_hard_entry_ends_on_a_non_systemexit_base_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    """In-process variant, through the labelled `_exit` seam."""

    class Exited(Exception):
        """TEST DOUBLE of the hard exit."""

    class Boom(BaseException):
        pass

    exits: list[int] = []

    def hard_exit(code: int) -> None:
        exits.append(code)
        raise Exited

    def command() -> int:
        raise Boom("received")

    monkeypatch.setattr(main_mod, "_exit", hard_exit)
    with pytest.raises(Exited):
        main_mod._supervise(command, hard=True)
    assert exits == [1]
    cancel.end()


def _keep_restore(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The hard entry keeps the recorder installed; the test restores the caller's handler itself."""
    restores: list[Any] = []
    real = cancel.install

    def install() -> Any:
        restores.append(real())
        return restores[-1]

    monkeypatch.setattr(cancel, "install", install)
    return restores


def test_an_abandoned_worker_ends_the_hard_entry_after_record_and_logging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Answer (b): only with an abandonment recorded, the hard entry ends through `_exit` with the body's status,
    after the exit record is sealed and `logging.shutdown()` ran."""

    class Exited(Exception):
        """TEST DOUBLE of the hard exit."""

    order: list[str] = []
    report = SimpleNamespace(
        header=(False,),
        freeze=lambda: order.append("freeze"),
        seal=lambda *a, **k: order.append("seal"),
    )  # TEST DOUBLE of the exit record

    def hard_exit(code: int) -> None:
        order.append(f"exit {code}")
        raise Exited

    def command() -> int:
        cancel.children.report = report  # type: ignore[assignment]
        # published as the CLI does before any stage: the bounded `logging` flush (fix round 1, F1) has a budget
        cancel.bind_teardown(SECONDS)
        return 0

    row = teardown.Abandoned("stage", "op", 0, 0.0, 0.0)
    monkeypatch.setattr(teardown, "_ABANDONED", [row])
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: order.append("logging"))
    monkeypatch.setattr(main_mod, "_exit", hard_exit)
    restores = _keep_restore(monkeypatch)
    try:
        with pytest.raises(Exited):
            main_mod._supervise(command, hard=True)
    finally:
        cancel.children.report = None
        cancel.end()
        for restore in restores:
            restore()
    assert order == ["freeze", "seal", "logging", "exit 0"]


def test_without_an_abandonment_the_hard_entry_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control of the test above: the same body and record double, no abandonment: no `_exit`, no flush."""
    report = SimpleNamespace(header=(False,), freeze=lambda: None, seal=lambda *a, **k: None)

    def command() -> int:
        cancel.children.report = report  # type: ignore[assignment]
        return 0

    monkeypatch.setattr(teardown, "_ABANDONED", [])
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: pytest.fail("logging.shutdown without an exit"))
    monkeypatch.setattr(main_mod, "_exit", lambda code: pytest.fail(f"_exit({code}) without an abandonment"))
    restores = _keep_restore(monkeypatch)
    try:
        assert main_mod._supervise(command, hard=True) == 0
    finally:
        cancel.children.report = None
        for restore in restores:
            restore()


def test_g1_hard_entry_process_does_not_hang_on_a_stuck_non_daemon_thread(tmp_path: Path) -> None:
    start = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-B", str(CHILD), str(SECONDS)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
        env=_child_env(),
    )
    assert done.returncode == 1, done.stderr[-2000:]
    assert "the process ends without waiting for threads" in done.stderr
    assert time.monotonic() - start < 30


# Fix round 1 (Codex review F1-F3): each review reproduction as a subprocess of the real hard supervisor.
EXIT_CHILD = Path(__file__).with_name("hang_exit_child.py")
# test-only (T-HANG T1): the child must be gone by its published cutoff plus this platform slack (process exit,
# pipe drain and reap on a loaded Windows or Linux CI host); the review's probe used 0.75 s
EXIT_SLACK = 0.75


def _exit_child(
    tmp_path: Path, scenario: str, seconds: float = SECONDS
) -> tuple[subprocess.CompletedProcess[str], float, tuple[Any, ...]]:
    """Run one scenario; return the process, how far past its published cutoff it was reaped (seconds, negative
    when before) and the sealed `command.bin` header. The cutoff is the sealed deadline (`_hard_end`), else the
    seal time + `seconds` (the abandonment branch reads `forced_deadline()` after its seal, no stop recorded).
    `time.monotonic()` is one system-wide clock on Windows and Linux, so the child's values compare with ours."""
    from curation import exit_record

    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-B", str(EXIT_CHILD), scenario, str(tmp_path), str(seconds)],
        capture_output=True,
        text=True,
        timeout=20,  # subprocess.run kills its own child at the timeout
        cwd=tmp_path,
        env=_child_env(),
    )
    reaped = time.monotonic()
    records = sorted((tmp_path / ".tmp" / "teardown" / "probe").glob("*/command.bin"))
    assert len(records) == 1, records
    header = exit_record.HEADER.unpack(records[0].read_bytes()[: exit_record.HEADER.size])
    deadline, sealed_at = header[5], header[6]
    assert sealed_at > 0.0, header
    cutoff = deadline if deadline > 0.0 else sealed_at + seconds
    return done, reaped - cutoff, header


def test_f1_a_crash_ends_past_a_held_logging_handler(tmp_path: Path) -> None:
    done, past, header = _exit_child(tmp_path, "crash-held-lock")
    assert done.returncode == 1, done.stderr[-2000:]
    assert past < EXIT_SLACK and header[0] == 1
    assert "the process ends without waiting for threads" in done.stderr


def test_f1_an_abandonment_ends_past_a_held_logging_handler(tmp_path: Path) -> None:
    done, past, header = _exit_child(tmp_path, "abandon-held-lock")
    assert done.returncode == 0, done.stderr[-2000:]
    assert past < EXIT_SLACK and header[0] == 1 and "RETURNED" not in done.stdout


def test_f1_a_flush_that_settles_still_runs_before_the_exit(tmp_path: Path) -> None:
    """Control of the two above: with no held handler the flush ends inside the cutoff and its marker is written."""
    # This control needs enough time to schedule the logging lane on a loaded CI host.
    done, past, header = _exit_child(tmp_path, "abandon-flush", seconds=2.0)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "LOGGING-FLUSHED" in done.stdout and header[0] == 1 and past < EXIT_SLACK


def test_f2_a_blocking_received_formatter_never_runs_on_the_exit_path(tmp_path: Path) -> None:
    done, past, header = _exit_child(tmp_path, "hostile-str")
    assert done.returncode == 1, done.stderr[-2000:]
    assert "HOSTILE-STR-ENTERED" not in done.stderr
    assert "the command raised Hostile: received" in done.stderr
    assert past < EXIT_SLACK and header[0] == 1


def test_f3_a_crash_seals_the_record_with_its_notice_writer_and_cutoff(tmp_path: Path) -> None:
    done, past, header = _exit_child(tmp_path, "crash-record")
    marker, forced, ended, delivered, status, deadline, _sealed_at, writer_id = header
    assert done.returncode == 1, done.stderr[-2000:]
    assert past < EXIT_SLACK
    assert (marker, forced, ended, delivered, status) == (1, 0, 1, 1, 1)
    assert deadline > 0.0 and writer_id != 0
    assert "the command raised Boom: received" in done.stderr


def test_f3_a_crash_after_an_abandonment_keeps_its_notice(tmp_path: Path) -> None:
    done, past, header = _exit_child(tmp_path, "abandon-then-crash")
    assert done.returncode == 1, done.stderr[-2000:]
    assert past < EXIT_SLACK
    assert "the command raised Boom: received" in done.stderr
    assert header[0] == 1 and header[5] > 0.0 and header[7] != 0


def test_f5_router_shards_after_a_stop_are_bounded_by_the_command_clock() -> None:
    from curation.router import run as router_run

    release = threading.Event()

    def work(job: Any) -> Any:  # TEST DOUBLE of a routing shard held in a storage write
        release.wait()
        return job

    start = time.monotonic()
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)
            cancel.request("test stop")
            with pytest.raises(cancel.Cancelled):
                router_run._route_jobs(work, [("s", None, "a", "d")], 1)
    finally:
        release.set()
    assert time.monotonic() - start < SECONDS + SLACK


def test_f5_a_router_failure_does_not_wait_for_a_stuck_shard() -> None:
    from curation.router import run as router_run

    release, running = threading.Event(), threading.Event()

    def work(job: Any) -> Any:  # TEST DOUBLE: shard a fails once shard b, stuck, runs
        if job[2] == "a":
            running.wait(5.0)
            raise ValueError("shard a failed")
        running.set()
        release.wait()
        return job

    start = time.monotonic()
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)
            with pytest.raises(ValueError, match="shard a failed") as caught:
                router_run._route_jobs(work, [("s", None, "a", "d"), ("s", None, "b", "d")], 2)
    finally:
        release.set()
    assert time.monotonic() - start < SECONDS + SLACK
    assert any("running routing shards" in note for note in caught.value.__notes__)


def test_f5_router_results_keep_job_order() -> None:
    from curation.router import run as router_run

    def work(job: Any) -> Any:  # TEST DOUBLE: later jobs finish first
        time.sleep(0.05 * (3 - int(job[2])))
        return job[2]

    jobs: list[Any] = [("s", None, str(i), "d") for i in range(3)]
    results: list[Any] = router_run._route_jobs(work, jobs, 3)
    assert results == ["0", "1", "2"]
