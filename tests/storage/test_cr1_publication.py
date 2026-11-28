from __future__ import annotations

import os
import queue
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation import cancel
from curation.concepts.schedule import Execution, Node, run_nodes
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.run import PassReport, _finish_stage
from curation.gpu_pass.shard import ShardResult
from curation.storage import Storage
from curation.storage.errors import CommitError
from curation.storage.pool import BoundedPool
from storage_helpers import settings_of, storage_values


def test_abandoned_parent_cannot_publish(tmp_path: Path) -> None:
    short = 0.12
    settings = replace(settings_of(storage_values(tmp_path)), teardown_timeout_s=short)
    old = Storage.open(settings, tmp_path, "old")
    entered, release, finished = (threading.Event() for _ in range(3))
    history: list[str] = []

    def publish(store: Storage, label: str) -> str:
        with store.shard_writer("health", "one", label, label) as writer:
            writer.write_bytes("part", label.encode())
        return writer.result.attempt_id

    def parent() -> list[Any]:
        entered.set()
        try:
            assert release.wait(5)
            history.append(publish(old, "old"))
            return []
        finally:
            finished.set()

    def stop() -> None:
        if entered.wait(5):
            cancel.request("review gate")

    token = threading.Thread(target=stop)
    gpu = SimpleNamespace(
        teardown_timeout_s=short,
        cache_dir=".cache",
        vram_check=SimpleNamespace(after_must_match_baseline=False),
    )
    run = SimpleNamespace(
        overlap=True,
        worker_stop_s=short,
        parent_threads=1,
        compute="cpu",
        shard_timeout_s=10,
        worker_start_timeout_s=short,
        worker_exit_timeout_s=short,  # T-GPUSTART test-only bounds
        # `RunSettings.bounds` (R2-5)
        bounds=lambda teardown_s: WorkerBounds(short, short, short, teardown_s),
    )
    report = SimpleNamespace(executions=[])
    ex = Execution(
        old,
        cast(Any, SimpleNamespace(gpu=gpu, run=run)),
        "old",
        cast(Any, None),
        "cpu",
        None,
        None,
        time.sleep,
        time.monotonic,
        report,
    )
    try:
        with cancel.scope():
            token.start()

            with pytest.raises(cancel.Cancelled) as caught:
                run_nodes(ex, [Node((0, 0), "health", parent)], needs_models=False)

            assert entered.is_set() and not finished.is_set()
            assert any("unsettled S3 parent steps" in note for note in caught.value.__notes__)
        for resume in (False, True):
            with pytest.raises(CommitError, match="unsettled writer"):
                Storage.open(replace(settings, resume=resume), tmp_path, f"new-{resume}")
        release.set()
        assert finished.wait(5)
        assert not history and old.read_state("health", "one") is None
    finally:
        release.set()
        token.join(5)
        old.close()


def test_recorded_stop_wakes_map() -> None:
    entered, release, finished = (threading.Event() for _ in range(3))
    pool = BoundedPool(1, "review", map_timeout_s=1.0, teardown_timeout_s=0.10)
    errors: list[BaseException] = []

    def held(_: int) -> None:
        entered.set()
        assert release.wait(5)

    def owner() -> None:
        try:
            pool.map(held, [0])
        except BaseException as exc:
            errors.append(exc)
        finally:
            finished.set()

    thread = threading.Thread(target=owner)
    with cancel.scope():
        thread.start()
        try:
            assert entered.wait(5)
            # Invoke the real installed handler directly. No OS signal is sent.
            cast(Callable[..., None], signal.getsignal(signal.SIGINT))(signal.SIGINT, None)

            assert finished.wait(0.35)

            assert type(errors[0]).__name__ == "Unsettled"

        finally:
            release.set()
            thread.join(5)
    pool.close()


def test_map_keeps_eligible_indexed_failure() -> None:
    entered, failed, release = (threading.Event() for _ in range(3))
    pool = BoundedPool(2, "review", map_timeout_s=0.25, teardown_timeout_s=1.0)

    def item(index: int) -> None:
        if index == 0:
            entered.set()
            assert release.wait(5)
        else:
            assert entered.wait(5)
            failed.set()
            raise ValueError("eligible index one")

    try:
        with pytest.raises(BaseException) as caught:
            pool.map(item, [0, 1])

        assert entered.is_set() and failed.is_set() and not release.is_set()

        assert isinstance(caught.value, ValueError) and str(caught.value) == "eligible index one"
        assert any("unresolved indices [0]" in note for note in caught.value.__notes__)
    finally:
        release.set()
        pool.close()


def test_teardown_keeps_done_once() -> None:
    entered, release = threading.Event(), threading.Event()

    class Tail(queue.Queue[Any]):
        def get_nowait(self) -> Any:
            try:
                return super().get_nowait()
            except queue.Empty:
                entered.set()
                assert release.wait(5)
                raise

    raw = Tail()
    raw.put(("done", 0, ShardResult("test-shard", "s", 0, attempt_id="a" * 32)))
    results = ResultChannel(raw, WorkerBounds(0.2, 0.05, 0.2, 0.2))  # test-only bounds
    launcher = SimpleNamespace(close_queue=lambda raw: None)
    report = PassReport("test")
    try:
        with pytest.raises(GpuPassError, match="unsettled worker result drain"):
            # the stage entry (T-GPUSTART fix round 1 W2): graceful = entry + stop_s = now, deadline = now + exit_s
            _finish_stage([], results, cast(Any, launcher), report, time.monotonic() - 0.05)
        assert entered.is_set() and not results.items and not results.reader_done.is_set()
        assert [(r.shard_id, r.attempt_id) for r in report.shards] == [("test-shard", "a" * 32)]
    finally:
        release.set()
        results.retire()
        assert results.released.wait(2)


def test_losing_parent_formatter_is_disposable(tmp_path: Path) -> None:
    short = 0.10
    settings = replace(settings_of(storage_values(tmp_path)), teardown_timeout_s=short)
    store = Storage.open(settings, tmp_path, "review-rank")
    rendezvous = threading.Barrier(2)
    formatter, release, returned = (threading.Event() for _ in range(3))
    observed: list[int] = []
    failures: list[BaseException] = []

    class HeldError(OSError):
        def __str__(self) -> str:
            observed.append(threading.get_ident())
            formatter.set()
            assert release.wait(5)
            return "held losing payload"

    def ordinary() -> list[Any]:
        rendezvous.wait(5)
        raise HeldError()

    def terminal() -> list[Any]:
        rendezvous.wait(5)
        raise KeyboardInterrupt("terminal from parent step")

    gpu = SimpleNamespace(
        teardown_timeout_s=short,
        cache_dir=".cache",
        vram_check=SimpleNamespace(after_must_match_baseline=False),
    )
    run = SimpleNamespace(
        overlap=True,
        worker_stop_s=short,
        parent_threads=2,
        compute="cpu",
        shard_timeout_s=10,
        worker_start_timeout_s=short,
        worker_exit_timeout_s=short,  # T-GPUSTART test-only bounds
        # `RunSettings.bounds` (R2-5)
        bounds=lambda teardown_s: WorkerBounds(short, short, short, teardown_s),
    )
    report = SimpleNamespace(executions=[])
    ex = Execution(
        store,
        cast(Any, SimpleNamespace(gpu=gpu, run=run)),
        "review-rank",
        cast(Any, None),
        "cpu",
        None,
        None,
        time.sleep,
        time.monotonic,
        report,
    )

    def owner() -> None:
        try:
            run_nodes(
                ex,
                [Node((0, 0), "ordinary", ordinary), Node((0, 1), "terminal", terminal)],
                needs_models=False,
            )
        except BaseException as error:
            failures.append(error)
        finally:
            returned.set()

    worker = threading.Thread(target=owner)
    try:
        worker.start()
        assert formatter.wait(5) and worker.ident not in observed

        assert returned.wait(0.35)

        release.set()
        assert returned.wait(2) and type(failures[0]) is KeyboardInterrupt

    finally:
        release.set()
        worker.join(5)
        store.close()


@pytest.mark.skipif(os.name != "nt", reason="Win32 process query")
@pytest.mark.parametrize(("error", "gone"), [(5, False), (87, True)])
def test_pid_query_needs_positive_absence(monkeypatch: pytest.MonkeyPatch, error: int, gone: bool) -> None:
    import _winapi

    from curation.storage import authority

    def refuse(*args: object) -> None:
        raise OSError(0, "query refused", None, error)

    monkeypatch.setattr(_winapi, "OpenProcess", refuse)
    assert authority._gone(24) is gone
