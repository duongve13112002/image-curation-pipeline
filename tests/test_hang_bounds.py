"""T-HANG: every bounded join, shutdown and refill wake of the build ends near `runtime.teardown_timeout_s`.

Every stuck peer here is a TEST DOUBLE (an `Event` nobody sets); `SECONDS` is a non-default teardown budget."""

from __future__ import annotations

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
    prefetcher = Prefetcher([], [], 1, 1, 1, teardown_s=SECONDS)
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
    )
    assert done.returncode == 1, done.stderr[-2000:]
    assert "the process ends without waiting for threads" in done.stderr
    assert time.monotonic() - start < 30
