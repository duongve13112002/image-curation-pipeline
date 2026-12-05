"""T-HANG F4a (Codex re-review 1): a stop recorded while a request is still in ledger admission, before its HTTP
timeout starts, ends the S7 dispatch (and the review-run dispatch, W4) at stop + `runtime.teardown_timeout_s`, and
keeps every outcome that settled by then. Every peer here is a TEST DOUBLE: the ledger store held in `write_new`, the
loopback transport and the stuck agent job. Each call runs on a daemon thread joined with a bound, so a regression
fails the test instead of hanging it; the held write is always released and waited for."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from s7s_helpers import OK, settings_for

import vlm_helpers
from curation import cancel, teardown
from curation.review import run as review_run
from curation.storage import Storage
from curation.vlm.client import VlmClient
from curation.vlm.ledger import StorageLedgerStore
from curation.vlm.types import VlmRequest
from doubles import Double

SECONDS = 0.3  # non-default runtime.teardown_timeout_s, published as the CLI does
SLACK = 1.5  # scheduling slack of a loaded CI host
OVER = {"vlm.backends.main.max_concurrency": 2, "vlm.backends.main.admission.block_calls": 1}


class _HeldStore:
    """TEST DOUBLE: a ledger store over a real one. Its `hold_at`-th call admission write records a stop as it
    starts, then blocks until `release` and fails (so the held request never reaches the transport)."""

    def __init__(self, inner: StorageLedgerStore, hold_at: int) -> None:
        self._inner, self._hold_at = inner, hold_at
        self._writes = 0
        self._lock = threading.Lock()
        self.release, self.done = threading.Event(), threading.Event()
        self.stopped_at = 0.0

    def write_new(self, key: str, data: bytes) -> None:
        # a call admission object, not a probe record (`CallLedger.calls_prefix`)
        admission = "/calls/" in key
        with self._lock:
            self._writes += admission
            n = self._writes
        if not admission or n != self._hold_at:
            self._inner.write_new(key, data)
            return
        try:
            self.stopped_at = time.monotonic()
            cancel.request("test: a stop during ledger admission")
            self.release.wait(30.0)
            raise OSError("test: the held ledger write was released")
        finally:
            self.done.set()

    def create_if_absent(self, key: str, data: bytes) -> bool:
        admission = "/admissions/" in key
        with self._lock:
            self._writes += admission
            n = self._writes
        if not admission or n != self._hold_at:
            return self._inner.create_if_absent(key, data)
        try:
            self.stopped_at = time.monotonic()
            cancel.request("test: a stop during ledger admission")
            self.release.wait(30.0)
            raise OSError("test: the held ledger write was released")
        finally:
            self.done.set()

    def exists(self, key: str) -> bool:
        return self._inner.exists(key)

    def list_keys(self, prefix: str) -> Any:
        return self._inner.list_keys(prefix)

    def delete(self, key: str) -> None:
        self._inner.delete(key)

    def read(self, key: str) -> bytes | None:
        return self._inner.read(key)

    def require_atomic_commit(self) -> None:
        self._inner.require_atomic_commit()


def _req(i: int) -> VlmRequest:
    return VlmRequest(
        request_id=f"r{i}",
        role="scorer",
        prompt_text=f"Which {i}?",
        image=vlm_helpers.image_bytes(),
        answer_letters=("A", "B", "C", "D"),
    )


def _bounded(body: Callable[[], Any]) -> tuple[bool, BaseException | None, float]:
    """Run `body` on a daemon thread; (ended within the bound, what it raised, monotonic end)."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            body()
        except BaseException as exc:  # noqa: BLE001 - the test reads what it raised
            box["error"] = exc
        box["end"] = time.monotonic()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(SECONDS + SLACK + 5.0)
    return not t.is_alive(), box.get("error"), box.get("end", 0.0)


def test_f4a_a_stop_during_ledger_admission_ends_the_dispatch_and_close_at_the_cutoff(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over=OVER)
    held = _HeldStore(StorageLedgerStore(posix_store), hold_at=1)
    before = len(teardown.abandoned())
    client = VlmClient(s.vlm, held, sleep=lambda _s: None)
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)

            def body() -> None:
                try:
                    client.run([_req(0)])
                finally:
                    client.close()  # the held worker must not be joined

            ended, error, end = _bounded(body)
            assert ended, "the dispatch or close still waits on the request held in ledger admission"
            assert isinstance(error, cancel.Cancelled), error
            assert end - held.stopped_at < SECONDS + SLACK
            rows = teardown.abandoned()[before:]
            assert any(r.stage == "VLM client" for r in rows), rows
            assert d.max_in_flight == 0  # the held request never reached the transport
    finally:
        held.release.set()
        assert held.done.wait(10.0)


def test_f4a_the_answers_settled_before_the_cutoff_are_kept_for_salvage(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Two requests: the first is admitted and answered, the second is held in its ledger write (recording the
    stop). The answered outcome is yielded or returned by `drain` (S7 `_salvage` stores it); the held one is
    abandoned and the `Cancelled` leaves the dispatch."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over=OVER)
    held = _HeldStore(StorageLedgerStore(posix_store), hold_at=2)
    client = VlmClient(s.vlm, held, sleep=lambda _s: None)
    kept: list[Any] = []
    box: dict[str, Any] = {}
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)

            def body() -> None:
                with client.dispatch([_req(0), _req(1)], buffer=2) as disp:
                    box["d"] = disp
                    try:
                        kept.extend(disp)
                    except BaseException:
                        kept.extend(disp.drain())  # as S7 `_salvage` does
                        raise

            ended, error, _ = _bounded(body)
            assert ended, "the dispatch still waits on the request held in ledger admission"
            assert isinstance(error, cancel.Cancelled), error
            assert [out.error for _, out in kept] == [None]
            assert len(box["d"].abandoned) == 1
            assert {pos for pos, _ in kept} | set(box["d"].abandoned) == {0, 1}
    finally:
        held.release.set()
        assert held.done.wait(10.0)
        client.close()


def test_w4_review_dispatch_honours_a_stop_recorded_before_the_child_starts() -> None:
    """The review-run owner wait (W4): a job held in its pre-child record I/O (TEST DOUBLE) records a stop; the
    dispatch sets the runner's `cancel` (the children stop) and ends at stop + the teardown cutoff."""
    release, done = threading.Event(), threading.Event()
    stopped: list[float] = []
    passed_on: list[bool] = []

    def stuck() -> tuple[str, str]:
        try:
            stopped.append(time.monotonic())
            cancel.request("test: a stop during the job's record write")
            # the stop reaches the children at once, not only at the cutoff (`runner.cancel` is what they poll)
            passed_on.append(runner.cancel.wait(SECONDS / 2))
            release.wait(30.0)
            return ("failed", "test")
        finally:
            done.set()

    runner = object.__new__(review_run._S8Runner)
    runner.ags = SimpleNamespace(providers=[SimpleNamespace(concurrency=1)])  # type: ignore[assignment]
    runner.cancel = threading.Event()

    def assign(pool: Any, futures: dict[Any, Any]) -> None:  # TEST DOUBLE of `_assign`: one job, once
        if not futures and not stopped:
            job = pool.submit(stuck)
            job.add_done_callback(teardown.wake)
            futures[job] = (0, SimpleNamespace(name="p"))

    runner._assign = assign  # type: ignore[method-assign]
    try:
        with cancel.scope():
            cancel.bind_teardown(SECONDS)
            ended, error, end = _bounded(runner.dispatch)
            assert ended, "the review dispatch still waits on the job held before its child"
            assert isinstance(error, cancel.Cancelled), error
            assert passed_on == [True]
            assert end - stopped[0] < SECONDS + SLACK
    finally:
        release.set()
        assert done.wait(10.0)
