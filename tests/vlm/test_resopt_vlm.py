"""T-RESOPT-VLM (decision 296, R-006, R-030, R-031, R-001): the S7 sliding window, block leases and the image memo.

The pre-mortem items P1-P12 of `tasks/active/T-RESOPT-VLM.md`, the override and refusal tests of the four new keys,
and the differential test of the stream at width 1 (the serial path) against wider runs. Every transport is a
loopback double (`doubles.Double`); no provider, GPU or network call. Pure threads: the same on Windows and Linux."""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import OK, S7Inputs, calls, s7s_config, settings_for, uncertain
from test_vlm_ledger import _FlakyStore, backend_of

import vlm_helpers
from curation.storage import Storage
from curation.vlm.client import VlmClient
from curation.vlm.errors import VlmConfigError
from curation.vlm.images import PreparedMemo
from curation.vlm.ledger import CallLedger, Lease, StorageLedgerStore
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_answers import AnswerStore
from curation.vlm.stage_settings import StageSettings
from curation.vlm.types import VlmRequest
from doubles import Double, Reply
from storage_helpers import settings_of, storage_values

WIDE = {"vlm.backends.main.max_concurrency": 4}
SERIAL = {"vlm.backends.main.max_concurrency": 1}
LETTERS4 = ("A", "B", "C", "D")


def _client(s: StageSettings, store: Storage) -> VlmClient:
    """A client with a fixed clock (`latency_ms`, the only timing column, is the same in every run) and no sleeps."""
    return VlmClient(s.vlm, store, clock=lambda: 0.0, sleep=lambda _s: None)


@contextmanager
def _fresh(factory: pytest.TempPathFactory) -> Iterator[tuple[Path, Storage]]:
    """A second project root and store, built as the `posix_store` fixture builds one."""
    root = vlm_helpers.new_root(factory.mktemp("r"))
    store = Storage.open(
        settings_of(storage_values(root, backend="posix")), root, "run-1", sleep=lambda s: None
    )
    try:
        yield root, store
    finally:
        store.close()


def _tables(store: Storage) -> list[dict[str, Any]]:
    """Every `vlm_calls` row of every chunk, in chunk and row order."""
    return calls(store)


def _req(i: int, img: bytes, prompt: str = "Which option?") -> VlmRequest:
    return VlmRequest(
        request_id=f"r{i}", role="scorer", prompt_text=prompt, image=img, answer_letters=LETTERS4
    )


def _answers(store: Storage) -> dict[str, Any]:
    a = AnswerStore(store)
    a.load()
    return dict(a.answers)  # ask key -> the stored `Answer` (a dataclass: compared field by field)


def _jitter(r: Any) -> Reply:
    """A reply after a delay drawn from the request bytes: completion order differs from submission order."""
    time.sleep((hashlib.sha256(r.body).digest()[0] % 7) / 1000.0)
    return OK(r)


def _run(root: Path, store: Storage, d: Double, over: dict[str, Any], n: int, budget: int = 100) -> Any:
    s = settings_for(root, store, d, budget=budget, over={"vlm.stage.chunk_requests": 3, **over})
    c = _client(s, store)
    try:
        summary = run_adjudication(store, s, S7Inputs(uncertain(n)), client=c)
    finally:
        c.close()
    print(f"in flight peak {summary.peak_in_flight}, idle waits {summary.idle_waits}")  # the decision 296 log
    return summary


# ---- P7, P8 and the differential test: width 1 (serial) vs wide vs leases vs memo --------------------------------------
@pytest.mark.parametrize(
    "over",
    [
        WIDE,
        {**WIDE, "vlm.stage.prefetch_requests": 2, "vlm.stage.commit_answers": 1},
        {**WIDE, "vlm.backends.main.admission.block_calls": 1, "vlm.image_memo_bytes": 0},
    ],
    ids=["wide", "wide-small-window", "wide-no-lease-no-memo"],
)
def test_resopt_the_stream_writes_the_serial_path_tables_and_answers(
    tmp_path_factory: pytest.TempPathFactory, make_double: Callable[..., Double], over: dict[str, Any]
) -> None:
    results = []
    for case in (SERIAL, over):
        with _fresh(tmp_path_factory) as (root, store):
            d = make_double(_jitter)
            summary = _run(root, store, d, case, 11)
            bodies = sorted(hashlib.sha256(r.body).hexdigest() for r in d.received)
            results.append((_tables(store), _answers(store), bodies, summary.status_counts(), summary.n_sent))
            assert summary.stopped is None and summary.chunks_not_run == 0
    assert results[0] == results[1]  # P7 rows and answers, P8 request bodies: identical


def test_resopt_a_budget_stop_at_any_width_loses_no_paid_answer_and_a_resume_completes_the_serial_tables(
    tmp_path_factory: pytest.TempPathFactory, make_double: Callable[..., Double]
) -> None:
    """P5, P6 and the differential stop case: the stop point depends on timing at width 4, the end state does not."""
    finals = []
    for case in (SERIAL, WIDE):
        with _fresh(tmp_path_factory) as (root, store):
            d = make_double(_jitter)
            first = _run(root, store, d, case, 9, budget=4)
            assert first.stopped == "BUDGET_EXHAUSTED" and d.count == 4 and first.n_sent == 4
            assert len(_answers(store)) == 4  # every paid answer is stored (P5)
            stored = set(_answers(store))
            again = _run(root, store, d, case, 9, budget=100)
            # five more, none bought twice (P6; the bodies of two clusters on one image are equal, the ask keys not)
            assert again.stopped is None and d.count == 9 and again.n_asked == 5
            assert stored < set(_answers(store)) and len(_answers(store)) == 9
            finals.append((_tables(store), _answers(store)))
    assert finals[0] == finals[1]


def test_resopt_a_backend_that_is_down_stops_the_stream_at_any_width(
    tmp_path_factory: pytest.TempPathFactory, make_double: Callable[..., Double]
) -> None:
    for case in (SERIAL, WIDE):
        with _fresh(tmp_path_factory) as (root, store):
            d = make_double(lambda r: Reply(close_early=True))
            summary = _run(root, store, d, case, 30)
            assert summary.stopped == "BACKEND_DOWN" and summary.chunks_not_run >= 1
            assert all(r["retryable"] for r in calls(store))
            assert summary.n_asked < 30  # the stream stopped pulling


# ---- P4: a fatal error mid-stream ----------------------------------------------------------------------------------------
def test_resopt_a_fatal_error_mid_stream_stores_every_paid_answer_and_a_resume_buys_none_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.vlm.stage as stage

    d = make_double(_jitter)
    s = settings_for(
        root, posix_store, d, over={"vlm.stage.chunk_requests": 3, "vlm.stage.commit_answers": 100, **WIDE}
    )
    real_write = stage._Run._write  # noqa: SLF001
    writes = []

    def write(self: Any, chunk: Any, reason: Any) -> None:
        writes.append(chunk.index)
        if len(writes) == 1:
            raise OSError("storage failed while writing a calls table")
        real_write(self, chunk, reason)

    monkeypatch.setattr(stage._Run, "_write", write)  # noqa: SLF001
    c = _client(s, posix_store)
    try:
        with pytest.raises(OSError, match="calls table"):
            run_adjudication(posix_store, s, S7Inputs(uncertain(9)), client=c)
    finally:
        c.close()
    sent = d.count
    assert sent >= 1 and len(_answers(posix_store)) == sent  # every sent request's final answer is stored
    monkeypatch.setattr(stage._Run, "_write", real_write)  # noqa: SLF001
    again = _run(root, posix_store, d, WIDE, 9)
    assert again.stopped is None and d.count == 9  # only the requests never sent are bought now


# ---- P9: the window stays full -------------------------------------------------------------------------------------------
def test_resopt_exactly_width_requests_are_in_flight_while_work_is_queued(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    held = threading.Semaphore(0)
    arrived = threading.Semaphore(0)

    def gated(r: Any) -> Reply:
        arrived.release()
        held.acquire(timeout=30)
        return OK(r)

    d = make_double(gated)
    # no probe: a probe runs alone first and would hold the window at one
    over = {
        "vlm.stage.chunk_requests": 4,
        "vlm.backends.main.capability_probe": False,
        "vlm.backends.main.logprobs": "supported",
        **WIDE,
    }
    s = settings_for(root, posix_store, d, over=over)
    c = _client(s, posix_store)
    out: list[Any] = []
    t = threading.Thread(
        target=lambda: out.append(run_adjudication(posix_store, s, S7Inputs(uncertain(10)), client=c))
    )
    t.start()
    try:
        for _ in range(4):
            assert arrived.acquire(timeout=30)
        assert not arrived.acquire(timeout=0.3)  # no fifth while four are held
        held.release()  # one finishes ...
        assert arrived.acquire(timeout=30)  # ... and the next one starts at once
    finally:
        for _ in range(10):
            held.release()
        t.join(timeout=60)
        c.close()
    (summary,) = out
    assert summary.peak_in_flight == {"main": 4} and summary.idle_waits == 0 and d.count == 10


# ---- P1, P2, P3: leases on one ledger ------------------------------------------------------------------------------------
@pytest.mark.parametrize("block", [1, 3, 16])
def test_resopt_three_clients_on_one_ledger_never_overspend_and_spend_it_all(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], block: int
) -> None:
    d = make_double(OK)
    over = {"vlm.backends.main.admission.block_calls": block, **WIDE}
    s = settings_for(root, posix_store, d, budget=10, over=over)
    clients = [VlmClient(s.vlm, posix_store) for _ in range(3)]
    img = vlm_helpers.image_bytes()
    # each client has more work than the whole budget, so whichever client holds the last units can spend them
    req = [_req(k * 12 + i, img) for k in range(3) for i in range(12)]
    outs: list[Any] = []
    threads = [
        threading.Thread(target=lambda c=c, k=k: outs.extend(c.run(req[k * 12 : (k + 1) * 12])))
        for k, c in enumerate(clients)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    for c in clients:
        c.close()
    ledger = CallLedger(StorageLedgerStore(posix_store), "vlm-budget")
    assert d.count <= 10 and sum(o.attempts_sent for o in outs) == d.count  # never over the budget (P1)
    assert d.count == 10  # and all of it was spent while work remained
    assert ledger.count(s.vlm.backends["main"]) == d.count  # released leases leave the exact count


class _Failing(_FlakyStore):
    """TEST DOUBLE: the dict-backed ledger store of `test_vlm_ledger`, whose writes and deletes fail on the given
    call numbers (a failed write leaves nothing; a failed delete leaves the object)."""

    def __init__(self, fail: set[int]) -> None:
        super().__init__()
        self.fail, self.n = fail, 0

    def _tick(self) -> None:
        self.n += 1
        if self.n in self.fail:
            raise OSError(f"injected storage failure {self.n}")

    def write_new(self, key: str, data: bytes) -> None:
        self._tick()
        super().write_new(key, data)

    def delete(self, key: str) -> None:
        self._tick()
        super().delete(key)


@given(
    budget=st.integers(1, 12),
    block=st.integers(1, 6),
    width=st.integers(1, 4),
    draws=st.integers(0, 20),
    fail=st.sets(st.integers(1, 12), max_size=3),
)
def test_resopt_lease_accounting_never_undercounts_or_overspends(
    root: Path, budget: int, block: int, width: int, draws: int, fail: set[int]
) -> None:
    """P2, P3 (Hypothesis, `ci` profile): whatever the budget, block size, width, number of draws and failing
    storage steps, the drawn units never pass the budget and the listing never counts fewer than were drawn, at
    every observed instant and after the release."""
    backend = backend_of(root, budget, admission_block_calls=block, max_concurrency=width)
    ledger = CallLedger(_Failing(fail), "vlm-budget")
    lease = Lease(ledger, backend)
    drawn = 0
    for i in range(draws):
        try:
            lease.draw(f"r{i}", "request")
        except Exception:
            continue
        drawn += 1
        assert ledger.count(backend) >= drawn  # P3 at every observed instant
    try:
        lease.release("end")
    except Exception:
        pass
    assert drawn <= budget  # P2
    assert ledger.count(backend) >= drawn


# ---- P10, P11: breaker after a trip on the lease path; no thread left ------------------------------------------------------
def test_resopt_after_a_refused_key_no_lease_attempt_is_sent_beyond_the_width(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(401, {"error": {"message": "key refused"}}))
    s = settings_for(root, posix_store, d, over={"vlm.backends.main.admission.block_calls": 16, **WIDE})
    summary = _run(root, posix_store, d, {"vlm.backends.main.admission.block_calls": 16, **WIDE}, 20)
    assert summary.stopped is not None and 1 <= d.count <= 4  # only those already past the last check
    ledger = CallLedger(StorageLedgerStore(posix_store), "vlm-budget")
    assert ledger.count(s.vlm.backends["main"]) >= d.count  # every sent attempt is counted


def test_resopt_close_leaves_no_client_thread(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    _run(root, posix_store, d, WIDE, 6)
    assert not [t for t in threading.enumerate() if t.name.startswith("vlm-client")]


# ---- P12 and the memo override -------------------------------------------------------------------------------------------
def test_resopt_the_memo_keeps_its_bound_and_a_changed_setting_misses() -> None:
    memo = PreparedMemo(100)
    for i in range(20):
        memo.get(bytes([i]), ("q", 90), lambda: SimpleNamespace(data=b"x" * 30))  # type: ignore[arg-type,return-value]
        assert memo.size <= 100
    memo.get(b"same", ("q", 90), lambda: SimpleNamespace(data=b"y" * 10))  # type: ignore[arg-type,return-value]
    memo.get(b"same", ("q", 90), lambda: SimpleNamespace(data=b"y" * 10))  # type: ignore[arg-type,return-value]
    hits = memo.hits
    memo.get(b"same", ("q", 80), lambda: SimpleNamespace(data=b"y" * 10))  # type: ignore[arg-type,return-value]
    assert hits == 1 and memo.hits == hits  # the other quality is a miss


@pytest.mark.parametrize(("bound", "hits"), [(0, 0), (268435456, 1)])
def test_resopt_image_memo_bytes_override_decides_whether_one_image_is_prepared_once(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], bound: int, hits: int
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.image_memo_bytes": bound, **SERIAL})
    with VlmClient(s.vlm, posix_store) as c:
        img = vlm_helpers.image_bytes()
        c.run([_req(i, img, f"Which {i}?") for i in range(2)])
        assert c.memo.max_bytes == bound and c.memo.hits == hits


# ---- the other three keys: non-default overrides and refusals ----------------------------------------------------------------
def test_resopt_commit_answers_override_sets_the_answers_per_shard(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    _run(root, posix_store, d, {**SERIAL, "vlm.stage.commit_answers": 2}, 6)
    a = AnswerStore(posix_store)
    a.load()
    assert a.next_shard == 3 and len(a.answers) == 6  # 6 answers, 2 per shard


@pytest.mark.parametrize("block", [1, 16])
def test_resopt_block_calls_override_sets_the_units_per_ledger_admission(
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
    block: int,
) -> None:
    weights: list[int] = []
    real = CallLedger.reserve

    def reserve(self: CallLedger, backend: Any, request_id: str, kind: str, units: int) -> Any:
        weights.append(units)
        return real(self, backend, request_id, kind, units)

    monkeypatch.setattr(CallLedger, "reserve", reserve)
    d = make_double(OK)
    _run(root, posix_store, d, {**SERIAL, "vlm.backends.main.admission.block_calls": block}, 6)
    assert weights == ([1] * 6 if block == 1 else [16])


def test_resopt_prefetch_requests_override_bounds_the_reads_ahead(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], monkeypatch: pytest.MonkeyPatch
) -> None:
    held, first = threading.Event(), threading.Event()

    def gated(r: Any) -> Reply:
        first.set()
        held.wait(timeout=30)
        return OK(r)

    d = make_double(gated)
    s = settings_for(root, posix_store, d, over={"vlm.stage.prefetch_requests": 2, **SERIAL})
    inputs = S7Inputs(uncertain(10))
    reads: list[str] = []
    real_read = inputs.read_image

    def read_image(source: str, path: str) -> bytes:
        reads.append(path)
        return real_read(source, path)

    monkeypatch.setattr(inputs, "read_image", read_image)
    c = _client(s, posix_store)
    t = threading.Thread(target=lambda: run_adjudication(posix_store, s, inputs, client=c))
    t.start()
    try:
        assert first.wait(timeout=30)
        time.sleep(0.3)  # the dispatcher is blocked on the held request; reads already submitted finish
        assert len(set(reads)) <= 1 + 2  # one in flight plus the window of two
    finally:
        held.set()
        t.join(timeout=60)
        c.close()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("vlm.stage.prefetch_requests", 0),
        ("vlm.stage.prefetch_requests", True),
        ("vlm.stage.prefetch_requests", 1.5),
        ("vlm.stage.commit_answers", 0),
        ("vlm.stage.commit_answers", False),
        ("vlm.stage.commit_answers", "16"),
    ],
)
def test_resopt_the_stage_keys_refuse_a_bad_value(root: Path, key: str, value: Any) -> None:
    with pytest.raises(VlmConfigError, match=key.rpartition(".")[2]):
        StageSettings.from_config(
            s7s_config(root, urls={"main": "http://127.0.0.1:9"}, over={key: value}), root
        )
