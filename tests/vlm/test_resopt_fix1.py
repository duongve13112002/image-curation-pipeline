"""T-RESOPT-VLM fix round 1: F1 (append-only refunds, any listing that is not a snapshot), F2 (one representable domain
for ledger weights), F3 (`BACKEND_DOWN` since the last other outcome) and the M7 killing test."""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import OK, S7Inputs, s7s_config, settings_for, uncertain
from test_vlm_ledger import _FlakyStore, backend_of

import curation.vlm.stage as stage
from curation.storage import Storage
from curation.vlm.client import Dispatch, VlmClient
from curation.vlm.errors import BudgetExhausted, LedgerError, TransportError, VlmConfigError
from curation.vlm.ledger import CallLedger, Lease, StorageLedgerStore, count_names
from curation.vlm.settings import MAX_BLOCK_CALLS, BackendSettings
from curation.vlm.stage_settings import StageSettings
from curation.vlm.types import Outcome
from doubles import Double
from storage_helpers import storage_values

CHILD = Path(__file__).with_name("ledger_child.py")
HEX = "0123456789abcdef"


class _Paged(_FlakyStore):
    """LABELLED DOUBLE of an object-store listing (`object_store.list_pages`): one key per page, the next page starts
    after the last key returned (an ordered cursor), no snapshot across pages. `hooks` [(n, fn)] run once, in order,
    after the n-th key of whatever listing reaches it (a hook is removed before it runs)."""

    def __init__(self) -> None:
        super().__init__()
        self.hooks: list[tuple[int, Callable[[], None]]] = []

    def list_keys(self, prefix: str) -> Iterator[str]:
        cursor, n = "", 0
        while True:
            legacy = f"{prefix}/{'9' * 32}"
            names = (*self.objects, legacy, f"{legacy}-r1")
            batch = sorted(k for k in names if k.startswith(prefix + "/") and k > cursor)
            if not batch:
                return
            cursor = batch[0]
            yield cursor
            n += 1
            while self.hooks and self.hooks[0][0] == n:
                _, hook = self.hooks.pop(0)
                hook()


def _ledger(store: _Paged, tokens: Callable[[], str] | None = None) -> CallLedger:
    """A separate ledger per simulated process (its own local lock); `tokens` fixes the uuid part of each new key."""
    ledger = CallLedger(store, "budget", sleep=lambda s: None)
    if tokens is not None:

        def key(backend: BackendSettings, weight: int) -> str:
            token = tokens()
            return f"{ledger.calls_prefix(backend)}/{token if weight == 1 else f'{token}-{weight}'}"

        ledger._key = key  # type: ignore[method-assign]
    return ledger


# ---- F1 --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", [1, 2, 3, 4])
def test_fix1_a_refund_during_a_paged_listing_never_admits_more_than_the_budget(root: Path, at: int) -> None:
    """The reviewer's F1 reproduction (budget 3; one unit paid; a weight-2 block with one unit drawn), the return of
    the unused unit landing after the `at`-th key of a competitor's listing: at `2278fc8` the old `shrink` (replace,
    then delete) let the competitor count 3 and take 2 units (4 paid). Now the competitor never gets more than 1."""
    store = _Paged()
    # the reviewer's key order, then distinct tokens for any further try
    names = itertools.chain(
        ["a" * 32, "f" * 32, "e" * 32, "b" * 32], (f"c{n:031x}" for n in itertools.count())
    )
    owner, rival = _ledger(store, lambda: next(names)), _ledger(store, lambda: next(names))
    b = backend_of(root, 3, admission_block_calls=16)
    owner.reserve(b, "already-paid", "request", 1)
    block = owner.reserve(b, "lease", "request", 2)  # one unit of it is drawn
    store.hooks = [(at, lambda: owner.refund(b, block, 1, "return-unused"))]
    try:
        granted = rival.reserve(b, "new", "request", 2).weight
    except BudgetExhausted:  # the refund came too late for the rival: no unit was free during its tries
        granted = 0
    while store.hooks:  # a position no listing reached: the refund lands after the rival
        _, hook = store.hooks.pop(0)
        hook()
    assert b.budget is not None
    assert 2 + granted <= b.budget
    assert owner.count(b) == 2 + granted  # nothing under-counted once the listing is quiet


@given(data=st.data())
def test_fix1_refunds_and_refused_tries_during_a_paged_listing_never_overspend(root: Path, data: Any) -> None:
    """F1 property (Hypothesis, `ci` profile): an owner holds a block with some units drawn; a rival reserves while,
    at drawn positions of the paged listings, the owner writes its refund and a contender runs a whole reservation
    (written, maybe refused and DELETED, retried smaller). Key order is drawn. Whatever the interleaving, the units
    drawn plus the units granted never pass the budget, and once quiet the count equals them exactly."""
    budget = data.draw(st.integers(1, 6), label="budget")
    b = backend_of(root, budget, admission_block_calls=budget, admission_max_tries=3)
    store = _Paged()
    serial = iter(range(1, 10**6))

    def token() -> str:
        return str(data.draw(st.sampled_from(HEX), label="first hex")) + f"{next(serial):031x}"

    owner, rival, contender = _ledger(store, token), _ledger(store, token), _ledger(store, token)
    block = owner.reserve(b, "owner", "request", data.draw(st.integers(1, budget), label="owner units"))
    used = data.draw(st.integers(0, block.weight), label="owner drew")
    granted: dict[str, int] = {}
    refunded: list[bool] = []

    def refund() -> None:
        owner.refund(b, block, used, "owner-end")
        refunded.append(True)

    def contend() -> None:
        try:
            granted["x"] = contender.reserve(
                b, "x", "request", data.draw(st.integers(1, budget), label="x units")
            ).weight
        except (BudgetExhausted, LedgerError):
            granted["x"] = 0

    events = [(data.draw(st.integers(1, 5), label="refund at"), refund)]
    if data.draw(st.booleans(), label="contender"):
        events.append((data.draw(st.integers(1, 5), label="contender at"), contend))
    store.hooks = sorted(events, key=lambda e: e[0])
    try:
        granted["y"] = rival.reserve(
            b, "y", "request", data.draw(st.integers(1, budget), label="y units")
        ).weight
    except (BudgetExhausted, LedgerError):
        granted["y"] = 0
    while (
        store.hooks
    ):  # a hook no listing reached runs now (after the rival), removed first like in a listing
        _, hook = store.hooks.pop(0)
        hook()
    spent = used + sum(granted.values())  # the rival and the contender draw everything they were granted
    assert spent <= budget
    assert refunded == [True]
    assert owner.count(b) == spent


def test_fix1_a_client_that_dies_before_its_refund_leaves_an_over_count(root: Path) -> None:
    """A client killed after drawing 2 of a 16-unit block, before `release`: its block stays counted in full (16 >= 2
    drawn: over, never under), and another client sees it."""
    store = _FlakyStore()
    b = backend_of(root, 40, admission_block_calls=16, max_concurrency=1)
    dead = Lease(CallLedger(store, "budget"), b)
    dead.draw("d1", "request")
    dead.draw("d2", "request")  # 14 still free: no early refill ran
    other = CallLedger(store, "budget")
    assert other.count(b) == 16
    assert other.reserve(b, "o", "request", 16).weight == 16
    assert other.count(b) == 32


def test_fix1_count_names_rules() -> None:
    """A refund counts only beside its block, the smallest of several refunds wins, a block is counted once, a
    refund never takes a block below 0, foreign names and temporaries are skipped."""
    a, w = "a" * 32, "b" * 32 + "-5"
    assert count_names([a, w]) == 6
    assert count_names([a, w, f"{w}-r3"]) == 3
    assert count_names([a, f"{w}-r3"]) == 1  # the refund of a block this listing missed is ignored
    assert count_names([w, f"{w}-r3", f"{w}-r1"]) == 4  # several refunds: the smallest (over-count)
    assert count_names([w, w, f"{w}-r9"]) == 0
    assert count_names([a, f"{a}-r1", f"{a}.{'c' * 32}.tmp", "x", f"{w}-r0"]) == 0


@pytest.mark.parametrize("block", [1, 16])
def test_fix1_processes_sharing_a_lease_ledger_never_pass_the_budget(
    root: Path, posix_store: Storage, block: int
) -> None:
    """Three real processes, each with its own Storage and a `Lease` of `block` units (unused units refunded at the
    end), 20 attempts each for a budget of 9: the draws together never pass the budget and, once all ended, the
    ledger counts exactly the draws (every unused unit came back, none drawn came back). Liveness beyond 1 is not
    asserted (contention timing, see the ledger test)."""
    values = storage_values(root, backend="posix")
    (root / "values.json").write_text(json.dumps(values), encoding="utf-8")
    tests = Path(__file__).parent.parent
    env = {**os.environ, "PYTHONPATH": str(tests.parent / "src") + os.pathsep + str(tests / "storage")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    budget = 9
    argv = [sys.executable, "-X", "faulthandler", "-B", str(CHILD), str(root), "20", str(budget), str(block)]
    procs = [
        subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for _ in range(3)
    ]
    wins = []
    try:
        for p in procs:
            out, err = p.communicate(timeout=120)
            assert p.returncode == 0, err.decode()[-800:]
            wins.append(int(out.decode().strip().splitlines()[-1]))
    finally:
        for p in procs:
            if p.poll() is None:  # only a child this test started, by handle
                p.kill()
                p.communicate()
    ledger = CallLedger(StorageLedgerStore(posix_store), "vlm-budget")
    assert 1 <= sum(wins) <= budget
    assert ledger.count(backend_of(root, budget, model_id="shared-model")) == sum(wins)


# ---- F2 --------------------------------------------------------------------------------------------------------


def test_fix1_block_calls_above_the_name_field_is_refused_everywhere(root: Path) -> None:
    """F2: `admission.block_calls` is refused above `MAX_BLOCK_CALLS` (10**18 - 1, the 18-digit weight field) by the
    settings, the exported schema and `reserve`; the largest accepted value is drawn AND counted."""
    assert MAX_BLOCK_CALLS == 10**18 - 1
    key = "vlm.backends.main.admission.block_calls"
    with pytest.raises(VlmConfigError, match="block_calls"):
        StageSettings.from_config(s7s_config(root, budget=10**18, over={key: 10**18}), root)
    s = StageSettings.from_config(s7s_config(root, budget=10**18, over={key: MAX_BLOCK_CALLS}), root)
    assert s.vlm.backends["main"].admission_block_calls == MAX_BLOCK_CALLS

    schema = json.loads(
        (Path(__file__).parents[2] / "contracts" / "schemas" / "profile.v0.schema.json").read_text(
            encoding="utf-8"
        )
    )

    def found(node: Any) -> Iterator[Any]:
        if isinstance(node, dict):
            if isinstance(node.get("block_calls"), dict):
                yield node["block_calls"]
            for v in node.values():
                yield from found(v)
        elif isinstance(node, list):
            for v in node:
                yield from found(v)

    specs = list(found(schema))
    assert specs and all(spec.get("maximum") == MAX_BLOCK_CALLS for spec in specs)

    ledger = CallLedger(_FlakyStore(), "budget")
    big = backend_of(root, 10**18, admission_block_calls=MAX_BLOCK_CALLS)
    with pytest.raises(LedgerError, match="units"):
        ledger.reserve(big, "r", "request", 10**18)
    lease = Lease(ledger, big)
    lease.draw("r", "request")
    assert ledger.count(big) == MAX_BLOCK_CALLS  # the reviewer's probe counted 0 here
    lease.release("end")
    assert ledger.count(big) == 1


# ---- F3 --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("width", "sent", "in_flight", "down"),
    [
        (4, [False, True], 0, True),  # an answer, a connection failure, nothing in flight (F3)
        (4, [False, True], 2, False),  # ... with two still in flight that could answer
        (4, [True], 0, True),  # a failed probe (sent alone)
        (4, [True, True, True, False], 0, False),  # the last outcome answered
        (2, [False, True, True], 1, True),  # the last-W arm
        (1, [True], 1, True),  # width 1: the first connection failure, as before
        (1, [False], 0, False),
    ],
)
def test_fix1_backend_down_counts_failures_since_the_last_other_outcome(
    width: int, sent: list[bool], in_flight: int, down: bool
) -> None:
    watch = stage._DownWatch(width)
    for failure in sent:
        watch.sent(failure)
    assert watch.down(in_flight) is down


def test_fix1_backend_down_after_an_answer_then_a_connection_failure_stops_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F3 through `_Run._outcome` (the reviewer's probe; surrounding bookkeeping replaced by labelled no-op doubles)."""
    run = object.__new__(stage._Run)
    run.stop = None
    run._leaders = [("k", cast(stage.QueueItem, None))]  # labelled double: `_outcome` reads only the key
    run.n_asked = run.n_sent = 0
    run._pending = []
    run._settings = cast(StageSettings, SimpleNamespace(commit_answers=16))  # labelled double
    monkeypatch.setattr(stage._Run, "_result", lambda *args: None)  # noqa: SLF001
    monkeypatch.setattr(stage._Run, "_write_ready", lambda *args: None)  # noqa: SLF001
    d = cast(Dispatch, SimpleNamespace(in_flight=0, stop=lambda: None))  # labelled double
    watch = stage._DownWatch(4)
    watch.sent(False)  # an answer came back earlier
    run._outcome(0, Outcome("r", None, TransportError("main", "connection failed"), 1), watch, d)
    assert run.stop == stage.BACKEND_DOWN


# ---- M7 --------------------------------------------------------------------------------------------------------


def test_fix1_an_unsent_stop_trigger_writes_no_chunk(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], monkeypatch: pytest.MonkeyPatch
) -> None:
    """M7 (`if not trigger` -> `if True` survived the builder's mutants): when every request comes back unsent with
    a stop (no budget left), none is recorded, so no chunk is touched: every chunk is "not reached", none written."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 1})
    monkeypatch.setattr(
        VlmClient,
        "_guard",
        lambda self, r, probe: Outcome(r.request_id, None, BudgetExhausted("budget 0"), 0),
    )
    with VlmClient(s.vlm, posix_store) as c:
        result = stage.run_adjudication(posix_store, s, S7Inputs(uncertain(5)), client=c)
    assert d.count == 0 and result.n_sent == 0
    assert result.chunks_not_run == 5
    assert not result.chunks
