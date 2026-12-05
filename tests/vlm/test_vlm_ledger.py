"""The shared call ledger (decisions 88 and 92) on the posix backend and on the object backend (moto, a TEST DOUBLE).

Linux and Python 3.11 reasoning: nothing here depends on the platform's file locks (the ledger takes none); the
posix backend commits an object with an atomic replace and its listing shows only final names plus `.tmp` files,
which the ledger skips; both hold on Linux and Windows. `threading`, `concurrent.futures` and `subprocess` behave
the same on 3.11 and 3.12."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from curation.storage import Storage
from curation.vlm import BudgetExhausted, BudgetNotSet, LedgerError
from curation.vlm.ledger import CallLedger, ProbeRecord, StorageLedgerStore
from curation.vlm.settings import BackendSettings
from storage_helpers import settings_of, storage_values
from vlm_helpers import make_settings

CHILD = Path(__file__).with_name("ledger_child.py")


def backend_of(root: Path, budget: int, name: str = "main", **kw: Any) -> BackendSettings:
    import dataclasses

    b = make_settings(root).backends["main"]
    return dataclasses.replace(b, name=name, budget=budget, budget_sentinel=None, **kw)


def ledger_of(store: Storage, **kw: Any) -> CallLedger:
    return CallLedger(StorageLedgerStore(store), "vlm-budget", **kw)


class _LegacyOnlyStore:
    """TEST DOUBLE: a real store without atomic creation or existence probes. Since fix round 1 of T-AF-24 a store
    with them migrates a legacy ledger to dense slots once, so the legacy-protocol tests run through this view."""

    def __init__(self, inner: StorageLedgerStore) -> None:
        self._inner = inner

    def write_new(self, key: str, data: bytes) -> None:
        self._inner.write_new(key, data)

    def list_keys(self, prefix: str) -> Any:
        return self._inner.list_keys(prefix)

    def delete(self, key: str) -> None:
        self._inner.delete(key)

    def read(self, key: str) -> bytes | None:
        return self._inner.read(key)

    def require_atomic_commit(self) -> None:
        self._inner.require_atomic_commit()


def legacy_ledger_of(store: Storage, backend: BackendSettings) -> CallLedger:
    """Select the old protocol with a real, fully refunded historical call, through a store without atomic creation."""
    inner = StorageLedgerStore(store)
    ledger = CallLedger(_LegacyOnlyStore(inner), "vlm-budget")
    key = f"{ledger.calls_prefix(backend)}/{'9' * 32}"
    inner.write_new(key, b"{}")
    inner.write_new(f"{key}-r1", b"{}")
    return ledger


def test_vlm_ledger_counts_every_admission_and_refuses_over_budget(any_store: Storage, root: Path) -> None:
    b = backend_of(root, 3)
    led = ledger_of(any_store)
    seen = [led.admit(b, f"r{i}", "request").count for i in range(3)]
    assert seen == [1, 2, 3] and led.count(b) == 3
    with pytest.raises(BudgetExhausted, match=r"budget_calls.main is 3 and at least 3 calls were found"):
        led.admit(b, "r3", "request")
    assert led.count(b) == 3  # the refused request removed its own object: it does not eat a call


def test_vlm_ledger_budget_zero_and_sentinel_refuse_before_any_io(root: Path) -> None:
    class NoIo:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"the ledger touched the store ({name}) before refusing")

        def require_atomic_commit(self) -> None:
            return None

    led = CallLedger(NoIo(), "vlm-budget")
    with pytest.raises(BudgetExhausted, match="is 0"):
        led.admit(backend_of(root, 0), "r", "request")
    import dataclasses

    sentinel = dataclasses.replace(backend_of(root, 5), budget=None, budget_sentinel="ask_user")
    with pytest.raises(BudgetNotSet, match="ask_user"):
        led.admit(sentinel, "r", "request")


def test_vlm_ledger_survives_a_resume_with_a_new_client_and_store(any_store: Storage, root: Path) -> None:
    """A resumed run opens a new ledger object over the same storage and continues the count, never restarts it."""
    b = backend_of(root, 4)
    first = ledger_of(any_store)
    for i in range(3):
        first.admit(b, f"r{i}", "request")
    resumed = ledger_of(any_store)
    assert resumed.admit(b, "r3", "request").count == 4
    with pytest.raises(BudgetExhausted):
        resumed.admit(b, "r4", "request")


def test_vlm_ledger_is_per_provider_and_model(any_store: Storage, root: Path) -> None:
    led = ledger_of(any_store)
    a, other_model = backend_of(root, 1), backend_of(root, 1, model_id="another-model")
    led.admit(a, "r", "request")
    led.admit(other_model, "r", "request")  # a different model has its own count
    with pytest.raises(BudgetExhausted):
        led.admit(a, "r2", "request")
    cloud = backend_of(root, 1, provider="anthropic")
    led.admit(cloud, "r", "request")  # and a different provider


def test_vlm_ledger_a_raised_budget_lets_the_count_continue(any_store: Storage, root: Path) -> None:
    led = ledger_of(any_store)
    led.admit(backend_of(root, 1), "r", "request")
    with pytest.raises(BudgetExhausted):
        led.admit(backend_of(root, 1), "r2", "request")
    assert (
        led.admit(backend_of(root, 2), "r2", "request").count == 2
    )  # the profile limit is the user's, the count is shared


@pytest.mark.parametrize("serialize", [True, False])
def test_vlm_ledger_threads_never_exceed_the_budget(
    posix_store: Storage, root: Path, serialize: bool
) -> None:
    """16 threads on one ledger: never more than the budget, with or without the in-process lock (which is only an
    optimisation: without it racers may all refuse near the limit, never all be admitted)."""
    b = backend_of(root, 5)
    led = ledger_of(posix_store, serialize_local=serialize)
    barrier = threading.Barrier(16)

    def go(i: int) -> bool:
        barrier.wait()
        try:
            led.admit(b, f"r{i}", "request")
            return True
        except (BudgetExhausted, LedgerError):  # refused: spent, or lost to contention with room left
            return False

    with ThreadPoolExecutor(16) as pool:
        admitted = sum(pool.map(go, range(16)))
    assert admitted <= 5 and led.count(b) == admitted
    if serialize:
        assert admitted == 5  # serialised racers fill the budget exactly


def test_vlm_ledger_two_clients_one_store_never_exceed_the_budget(posix_store: Storage, root: Path) -> None:
    """Two ledgers with their own locks over one storage stand for two processes or machines: only the storage
    listing decides, and the total admitted never passes the budget."""
    b = backend_of(root, 6)
    leds = [ledger_of(posix_store, serialize_local=False), ledger_of(posix_store, serialize_local=False)]
    barrier = threading.Barrier(20)

    def go(i: int) -> bool:
        barrier.wait()
        try:
            leds[i % 2].admit(b, f"r{i}", "request")
            return True
        except (BudgetExhausted, LedgerError):
            return False

    with ThreadPoolExecutor(20) as pool:
        admitted = sum(pool.map(go, range(20)))
    assert admitted <= 6 and leds[0].count(b) == admitted


def test_vlm_ledger_two_processes_never_exceed_the_budget(root: Path, posix_store: Storage) -> None:
    """Two real processes with their own Storage over the same data root (stand-ins for two machines on shared
    storage). Children run with `-X faulthandler`; each reports how many admissions it won.

    What the code guarantees across processes is the hard budget, nothing about liveness: the admissions of both
    children together never pass the budget, and every admitted call is an object in the ledger. Whether the whole
    budget is spent is NOT asserted: it depends on the random pauses, on the removal time of a contender's object and
    on other contenders' new tries during the settle (the two causes of the residual risk), so an exact sum would be a bet on the scheduler (the R-A lockstep test and the
    R-B test cover the liveness rules deterministically). The children get 40 requests each for a budget of 7, so
    contention failures could not use the work up in any case; the wait for each child is bounded by a timeout."""
    values = storage_values(root, backend="posix")
    (root / "values.json").write_text(json.dumps(values), encoding="utf-8")
    env = {
        "PYTHONPATH": str(Path(__file__).parents[2] / "src")
        + _sep()
        + str(Path(__file__).parent.parent / "storage")
    }
    import os

    budget = 7
    procs = [
        subprocess.Popen(
            [sys.executable, "-X", "faulthandler", "-B", str(CHILD), str(root), "40", str(budget)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, **env, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        for _ in range(2)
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
    assert sum(wins) <= budget  # the hard budget: never more admitted than the budget, across processes
    # each admission is an object that stays; a failed removal of a refused try can only add objects (over-count)
    assert ledger_of(posix_store).count(backend_of(root, budget, model_id="shared-model")) >= sum(wins)


def _sep() -> str:
    import os

    return os.pathsep


def test_vlm_ledger_skips_a_partial_write_and_counts_a_final_object(posix_store: Storage, root: Path) -> None:
    """A crash mid-write leaves a `.tmp` name, never a final one: it was never admitted, so it is not counted."""
    b = backend_of(root, 5)
    led = legacy_ledger_of(posix_store, b)
    led.admit(b, "r0", "request")
    folder = posix_store.stat_path(led.calls_prefix(b) + "/x").parent
    (folder / ("a" * 32 + "." + "b" * 32 + ".tmp")).write_bytes(b"partial")
    assert led.count(b) == 1


def test_vlm_ledger_a_crash_between_write_and_send_over_counts(posix_store: Storage, root: Path) -> None:
    """The object is written before the send, so an admitted-but-never-sent request still counts (no refund)."""
    b = backend_of(root, 2)
    led = ledger_of(posix_store)
    led.admit(b, "crashed-before-send", "request")  # the caller dies here, nothing is released
    assert ledger_of(posix_store).count(b) == 1
    ledger_of(posix_store).admit(b, "r2", "request")
    with pytest.raises(BudgetExhausted):
        ledger_of(posix_store).admit(b, "r3", "request")


def test_vlm_ledger_failed_removal_keeps_the_count_high(root: Path) -> None:
    """If a refused request cannot remove its object it stays: the budget is over-counted, never under-counted."""
    store = _FlakyStore()
    led = CallLedger(store, "vlm-budget")
    b = backend_of(root, 1)
    led.admit(b, "r0", "request")
    store.fail_delete = True
    with pytest.raises(BudgetExhausted):
        led.admit(b, "r1", "request")
    assert led.count(b) == 2  # no second try after a failed removal: it would only leak another object


def test_vlm_ledger_contention_is_retried_and_the_budget_is_not_declared_spent(root: Path) -> None:
    """P3-2: objects of requests that are being refused at this moment must not make a false `BudgetExhausted`.
    Three phantom objects stand for three in-flight racers; they vanish when the first refusal removes its object."""
    store = _PhantomStore(phantoms=3, rounds=1)
    slept: list[float] = []
    led = CallLedger(store, "vlm-budget", sleep=slept.append)
    b = backend_of(root, 2, admission_max_tries=3, admission_pause_s=0.5)
    admission = led.admit(b, "r0", "request")
    assert admission.count == 1 and store.refusals == 1  # the first try was refused, the second admitted
    assert len(slept) == 1 and 0 < slept[0] <= 0.5  # uniform(0, pause_s * attempt), attempt 1
    assert led.count(b) == 1


def test_vlm_ledger_the_pause_between_tries_is_bounded_and_differs_for_the_same_request_id(
    root: Path,
) -> None:
    """N-5, R-A: the pause comes from the random key of each refused object, by design, and is a full jitter
    `uniform(0, pause_s * attempt)` that does not depend on the provider's `retries.*` (here `backoff_s` is 0, as in
    the CI profile that livelocked). Two admissions of the same request id do not wait alike."""
    b = backend_of(root, 2, admission_max_tries=4, admission_pause_s=0.5, backoff_s=0.0, jitter=0.0)
    runs: list[list[float]] = []
    for _ in range(2):
        slept: list[float] = []
        led = CallLedger(_PhantomStore(phantoms=3), "vlm-budget", sleep=slept.append)
        with pytest.raises(LedgerError):
            led.admit(b, "same-request-id", "request")
        assert len(slept) == 3  # four tries, a wait between two tries
        for attempt, delay in enumerate(slept, start=1):
            assert 0 < delay <= 0.5 * attempt
        runs.append(slept)
    assert runs[0] != runs[1]  # a reproducible (request id, try) wait would make two processes collide again


def test_vlm_ledger_full_ledger_is_budget_exhausted_after_the_last_try_with_a_truthful_count(
    root: Path,
) -> None:
    store = _FlakyStore()
    slept: list[float] = []
    led = CallLedger(store, "vlm-budget", sleep=slept.append)
    b = backend_of(root, 2, admission_max_tries=3, admission_pause_s=0.5)
    led.admit(b, "r0", "request")
    led.admit(b, "r1", "request")
    with pytest.raises(BudgetExhausted, match=r"at least 2 calls were found"):
        led.admit(b, "r2", "request")
    assert led.count(b) == 2 and len(store.objects) == 2  # every refused try removed its own object
    # two pauses between three tries, then the settle pause before the budget is called spent (R-B)
    assert len(slept) == 3 and all(0 < d <= 0.5 * n for n, d in enumerate(slept[:2], start=1))
    assert (
        slept[2] == 0.5 * 4
    )  # the settle wait is FIXED, `pause_s * (max_tries + 1)`: a random draw could skip it


def test_vlm_ledger_lost_contention_with_room_left_is_a_ledger_error_not_budget_exhausted(root: Path) -> None:
    """Every try sees phantoms right after its write, none after its own removal: room is left, so the budget is not
    declared spent; nothing is sent and nothing is spent."""
    store = _PhantomStore(phantoms=3)
    led = CallLedger(store, "vlm-budget", sleep=lambda s: None)
    b = backend_of(root, 2, admission_max_tries=2)
    with pytest.raises(LedgerError, match=r"stayed contended after 2 admission tries"):
        led.admit(b, "r0", "request")
    assert store.refusals == 2


class Rendezvous:
    """TEST DOUBLE: `meet()` blocks until the other party has met too, once per generation. A party that waits longer
    than `timeout` goes on alone, so a broken test never hangs; a green run never waits for it."""

    def __init__(self, timeout: float = 20.0) -> None:
        self._cond = threading.Condition()
        self._waiting = 0
        self._gen = 0
        self._timeout = timeout

    def meet(self) -> None:
        with self._cond:
            gen = self._gen
            self._waiting += 1
            if self._waiting >= 2:
                self._waiting, self._gen = 0, self._gen + 1
                self._cond.notify_all()
                return
            if not self._cond.wait_for(lambda: self._gen != gen, timeout=self._timeout):
                self._waiting -= 1


class _LockstepStore:
    """TEST DOUBLE: a ledger store over a real one that makes two contenders do their FIRST try in lockstep: both
    write before either lists, both list before either removes, and both remove before either counts again (what a
    zero or equal pause produced on CI). Later tries are free. Every step of that interleaving has its own rendezvous:
    without the one after the first listing the party that arrives second could list, refuse and remove before the
    first party had listed, and the first party would then be admitted at once (F1 of the T-012b review).
    `late_s` delays this party's first listing by a real sleep: it only changes who arrives first, never the outcome."""

    def __init__(
        self,
        inner: StorageLedgerStore,
        wrote: Rendezvous,
        listed: Rendezvous,
        removed: Rendezvous,
        late_s: float = 0.0,
    ) -> None:
        self._inner, self._wrote, self._listed, self._removed = inner, wrote, listed, removed
        self._late_s = late_s
        self._writes = self._lists = self._deletes = 0

    def write_new(self, key: str, data: bytes) -> None:
        self._inner.write_new(key, data)
        self._writes += 1
        if self._writes == 1:
            self._wrote.meet()

    def list_keys(self, prefix: str) -> Any:
        if not self._writes:
            return self._inner.list_keys(prefix)  # format detection precedes the first admission write
        self._lists += 1
        first = self._lists == 1
        if first and self._late_s:
            time.sleep(self._late_s)
        keys = list(self._inner.list_keys(prefix))  # the listing is complete before the party meets the other
        if first:
            self._listed.meet()
        return iter(keys)

    def delete(self, key: str) -> None:
        self._inner.delete(key)
        self._deletes += 1
        if self._deletes == 1:
            self._removed.meet()

    def read(self, key: str) -> bytes | None:
        return self._inner.read(key)

    def require_atomic_commit(self) -> None:
        self._inner.require_atomic_commit()


@pytest.mark.parametrize("late", [None, "A", "B"], ids=["no_one_late", "A_lists_late", "B_lists_late"])
def test_vlm_ledger_two_contenders_that_refuse_each_other_in_lockstep_do_not_leave_the_last_unit_unspent(
    posix_store: Storage, root: Path, late: str | None
) -> None:
    """R-A (CI window 16): budget 9, 8 spent, two ledgers (two processes) ask for the 9th call together and refuse each
    other on their first try. Before the fix the pause was `backoff_s * try` (0 in that profile), so they went on in
    lockstep, refused each other again on every try and ended as two `LedgerError` with 8 of 9 spent. Now each waits a
    random, positive pause. The test makes the order of the pauses explicit: A's pause ends only when B has finished,
    so B retries alone. Exactly one of them gets the 9th call and the ledger holds exactly 9.

    Deterministic whatever the scheduler does: three rendezvous (after the writes, after the first listings, after the
    first removals) force the lockstep, and `late` delays one party's first listing to show that the arrival order
    does not matter (the reviewer's forced case). The only waits are fail-safes that a green run never reaches."""
    b = backend_of(root, 9, admission_max_tries=3, admission_pause_s=0.5, backoff_s=0.0, jitter=0.0)
    inner = StorageLedgerStore(posix_store)
    pre = legacy_ledger_of(posix_store, b)
    for i in range(8):
        pre.admit(b, f"pre{i}", "request")
    wrote, listed, removed, b_done = Rendezvous(), Rendezvous(), Rendezvous(), threading.Event()
    slept: dict[str, list[float]] = {"A": [], "B": []}

    def pause_of(name: str) -> Any:
        def sleep(seconds: float) -> None:
            slept[name].append(seconds)
            if name == "A":
                assert b_done.wait(timeout=30)  # B's pause is the shorter one: B retries first, alone

        return sleep

    leds = {
        n: CallLedger(
            _LockstepStore(inner, wrote, listed, removed, late_s=0.2 if late == n else 0.0),
            "vlm-budget",
            sleep=pause_of(n),
        )
        for n in "AB"
    }
    outcome: dict[str, str] = {}

    def go(name: str) -> None:
        try:
            leds[name].admit(b, f"x{name}", "request")
            outcome[name] = "admitted"
        except (BudgetExhausted, LedgerError) as exc:
            outcome[name] = type(exc).__name__
        if name == "B":
            b_done.set()

    threads = [threading.Thread(target=go, args=(n,)) for n in "AB"]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
        assert not t.is_alive()  # a join that timed out would hide behind a truncated outcome
    assert outcome == {"A": "BudgetExhausted", "B": "admitted"}  # A: truly full once B holds the 9th call
    assert pre.count(b) == 9
    assert slept["A"] and slept["B"]  # both waited after the lockstep refusal ...
    assert (
        0 < slept["B"][0] <= 0.5 and 0 < slept["A"][0] <= 0.5
    )  # ... for a positive pause within pause_s * try


class _TransientStoreA:
    """TEST DOUBLE (contender A of the R-B test): after its first write it meets B; `own_listed` is set when A's first
    listing is complete; A removes its object only after B's first listing is complete (`other_listed`), so B's
    count always includes A's object whatever the scheduler does; `recounted` is set when A has counted again after
    removing its own object."""

    def __init__(
        self,
        inner: StorageLedgerStore,
        wrote: Rendezvous,
        recounted: threading.Event,
        own_listed: threading.Event,
        other_listed: threading.Event,
    ) -> None:
        self._inner, self._wrote, self._recounted = inner, wrote, recounted
        self._own_listed, self._other_listed = own_listed, other_listed
        self.lists = 0
        self.started = False

    def write_new(self, key: str, data: bytes) -> None:
        self._inner.write_new(key, data)
        self.started = True
        self._wrote.meet()

    def list_keys(self, prefix: str) -> Any:
        if not self.started:
            yield from self._inner.list_keys(prefix)  # format detection is not an admission listing
            return
        self.lists += 1
        yield from self._inner.list_keys(prefix)
        if self.lists == 1:  # the first count, with both objects in place
            self._own_listed.set()
        if self.lists == 2:  # the count after A removed its own object
            self._recounted.set()

    def delete(self, key: str) -> None:
        assert self._other_listed.wait(30)  # fail-safe only
        self._inner.delete(key)

    def read(self, key: str) -> bytes | None:
        return self._inner.read(key)

    def require_atomic_commit(self) -> None:
        self._inner.require_atomic_commit()


class _TransientStoreB(_TransientStoreA):
    """Contender B: its object is still there while A counts again (it removes it only after A's count), and
    `removed` is set once it is gone."""

    def __init__(
        self,
        inner: StorageLedgerStore,
        wrote: Rendezvous,
        recounted: threading.Event,
        own_listed: threading.Event,
        other_listed: threading.Event,
        removed: threading.Event,
    ) -> None:
        super().__init__(inner, wrote, recounted, own_listed, other_listed)
        self._done = removed

    def delete(self, key: str) -> None:
        assert self._recounted.wait(30)  # fail-safe only
        self._inner.delete(key)
        self._done.set()


def test_vlm_ledger_a_transient_object_of_a_contender_is_not_a_spent_budget(
    posix_store: Storage, root: Path
) -> None:
    """R-B (CI window 16): budget 9, 8 spent, one try each. A refuses and counts again while B's object (written, about to
    be removed) is still there: 9. Before the fix that was `BudgetExhausted`, which stops A's backend for the client's
    life with a unit free. Now A settles (one more pause, then counts again): B's object is gone, 8, so A ends as a
    `LedgerError` ("contended", no breaker). The pause hook makes the order explicit: A's settle waits for B's removal.

    Deterministic: both first listings see both objects (A removes only after B's first listing, B only after A's
    recount), so the outcome does not depend on which thread runs first."""
    b = backend_of(root, 9, admission_max_tries=1, admission_pause_s=0.5)
    inner = StorageLedgerStore(posix_store)
    pre = legacy_ledger_of(posix_store, b)
    for i in range(8):
        pre.admit(b, f"pre{i}", "request")
    wrote, recounted, removed = Rendezvous(), threading.Event(), threading.Event()
    a_listed, b_listed = threading.Event(), threading.Event()
    settle: list[float] = []

    def a_sleep(seconds: float) -> None:
        settle.append(seconds)
        assert removed.wait(30)  # the settle pause lasts until B's transient object is gone

    a = CallLedger(_TransientStoreA(inner, wrote, recounted, a_listed, b_listed), "vlm-budget", sleep=a_sleep)
    other = CallLedger(
        _TransientStoreB(inner, wrote, recounted, b_listed, a_listed, removed),
        "vlm-budget",
        sleep=lambda s: None,
    )
    seen: dict[str, str] = {}

    def go(name: str, led: CallLedger) -> None:
        try:
            led.admit(b, name, "request")
            seen[name] = "admitted"
        except (BudgetExhausted, LedgerError) as exc:
            seen[name] = type(exc).__name__

    threads = [threading.Thread(target=go, args=(n, led)) for n, led in (("A", a), ("B", other))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
        assert not t.is_alive()
    assert seen["A"] == "LedgerError" and seen["B"] == "LedgerError"
    assert pre.count(b) == 8  # nothing was admitted and nothing was falsely declared spent
    assert settle == [0.5 * 2]  # the settle wait is fixed: pause_s * (max_tries + 1), no random draw


def test_vlm_ledger_pinned_residual_risk_two_other_contenders_new_tries_during_the_settle_give_a_false_exhaustion(
    posix_store: Storage, root: Path
) -> None:
    """PINNED DOCUMENTED RESIDUAL RISK (T-012c item 3, retest N1): with three or more contenders the settle wait does not
    make `BudgetExhausted` exact even when every delete is fast. Budget 9, 8 spent, one try. Contender X's transient
    object is there when A refuses and recounts (9), so A settles. During A's settle X removes it, well inside the wait,
    and the contenders Y and Z write their own next tries (each is about to be refused and removed in turn). A's recount
    sees 8 + 2 = 10, so A reports `BudgetExhausted` and stops its backend for its life while the budget is NOT spent.

    Deterministic: one thread; the settle sleep hook plays X, Y and Z. This test asserts the behaviour the module
    docstring and `docs/stages/S7-vlm.md` state; a future change that removes the residual must change this test and
    those two texts together. It is the cost the design accepts: 0 of 75 natural trials with 3 or 4 contenders
    (T-012b retest, probe P5)."""
    b = backend_of(root, 9, admission_max_tries=1, admission_pause_s=0.5)
    inner = StorageLedgerStore(posix_store)
    pre = legacy_ledger_of(posix_store, b)
    for i in range(8):
        pre.admit(b, f"pre{i}", "request")
    prefix = pre.calls_prefix(b)
    x_key = f"{prefix}/{uuid.uuid4().hex}"
    inner.write_new(x_key, b"{}")  # X's try, written and not yet removed
    new_tries: list[str] = []
    settle: list[float] = []

    def during_the_settle(seconds: float) -> None:
        settle.append(seconds)
        inner.delete(x_key)  # X removes its object well inside the wait ...
        for _ in range(
            2
        ):  # ... and Y and Z write their next tries, which A's recount cannot tell from spent calls
            key = f"{prefix}/{uuid.uuid4().hex}"
            inner.write_new(key, b"{}")
            new_tries.append(key)

    # legacy protocol: a store with atomic creation would migrate this ledger to dense slots (T-AF-24 fix round 1)
    a = CallLedger(_LegacyOnlyStore(inner), "vlm-budget", sleep=during_the_settle)
    with pytest.raises(BudgetExhausted):
        a.admit(b, "A", "request")
    assert settle == [0.5 * 2]  # one settle, the fixed pause_s * (max_tries + 1)
    for key in new_tries:  # Y and Z are refused and remove their objects
        inner.delete(key)
    assert b.budget == 9 and pre.count(b) == 8  # a unit was free: the exhaustion was false


class _PhantomStore:
    """A ledger store whose listing right after a write shows `phantoms` extra objects: in-flight requests of other
    processes that are about to be refused and remove their objects. Only that first listing of a try shows them;
    the listing after the own removal does not. `rounds` limits how many tries see them (None: every try)."""

    def __init__(self, phantoms: int, rounds: int | None = None) -> None:
        self.objects: dict[str, bytes] = {}
        self.phantoms = phantoms
        self.rounds = rounds
        self.refusals = 0
        self._fresh = False
        self._writes = 0

    def write_new(self, key: str, data: bytes) -> None:
        self.objects[key] = data
        self._writes += 1
        self._fresh = True

    def list_keys(self, prefix: str) -> Any:
        real = [k for k in sorted(self.objects) if k.startswith(prefix + "/")]
        show = self._fresh and (self.rounds is None or self._writes <= self.rounds)
        self._fresh = False
        ghosts = [f"{prefix}/{i:032x}" for i in range(self.phantoms)] if show else []
        # These are legacy-protocol tests. A fully refunded historical call selects that path without changing count.
        legacy = f"{prefix}/{'9' * 32}"
        return iter([legacy, f"{legacy}-r1", *real, *ghosts])

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
        self.refusals += 1

    def read(self, key: str) -> bytes | None:
        return self.objects.get(key)

    def require_atomic_commit(self) -> None:
        return None


class _FlakyStore:
    """A dict-backed LedgerStore with a switch that makes `delete` fail."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_delete = False

    def write_new(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def list_keys(self, prefix: str) -> Any:
        legacy = f"{prefix}/{'9' * 32}"
        return iter(
            [legacy, f"{legacy}-r1", *[k for k in sorted(self.objects) if k.startswith(prefix + "/")]]
        )

    def delete(self, key: str) -> None:
        if self.fail_delete:
            raise OSError("cannot delete")
        self.objects.pop(key, None)

    def read(self, key: str) -> bytes | None:
        return self.objects.get(key)

    def require_atomic_commit(self) -> None:
        return None


def test_vlm_ledger_unwritable_or_unlistable_store_refuses_the_request(root: Path) -> None:
    class Broken(_FlakyStore):
        def write_new(self, key: str, data: bytes) -> None:
            raise OSError("disk full")

    with pytest.raises(LedgerError, match="cannot be written"):
        CallLedger(Broken(), "vlm-budget").admit(backend_of(root, 5), "r", "request")

    class Unlistable(_FlakyStore):
        def list_keys(self, prefix: str) -> Any:
            raise OSError("listing failed")

    store = Unlistable()
    with pytest.raises(LedgerError, match="cannot be listed"):
        CallLedger(store, "vlm-budget").admit(backend_of(root, 5), "r", "request")
    assert store.objects == {}  # the object written for the refused request was removed


def test_vlm_ledger_store_without_atomic_commit_is_refused(root: Path) -> None:
    class NoAtomic(_FlakyStore):
        def require_atomic_commit(self) -> None:
            raise RuntimeError("no atomic replace")

    with pytest.raises(LedgerError, match="cannot hold the call ledger"):
        CallLedger(NoAtomic(), "vlm-budget")


def test_vlm_ledger_probe_records_round_trip_and_refuse_bad_files(any_store: Storage, root: Path) -> None:
    b = backend_of(root, 5)
    led = ledger_of(any_store)
    assert led.load_probe(b, "s" * 32) is None
    rec = ProbeRecord(
        "s" * 32, b.name, b.provider, b.model_id, "structured_answer", False, {"sampling.top_k": "why"}
    )
    led.save_probe(b, rec)
    assert led.load_probe(b, "s" * 32) == rec
    # a record that belongs to another model is refused, a damaged one is refused, never guessed
    other = backend_of(root, 5, model_id="m2")
    key = led.probe_key(other, "s" * 32)
    ledger_of(any_store)._store.write_new(key, rec.to_bytes())  # noqa: SLF001
    with pytest.raises(LedgerError, match="another provider, model or request shape"):
        led.load_probe(other, "s" * 32)
    ledger_of(any_store)._store.write_new(key, b"{not json")  # noqa: SLF001
    with pytest.raises(LedgerError, match="malformed"):
        led.load_probe(other, "s" * 32)


def test_vlm_ledger_refuses_layer_owned_folder(posix_store: Storage, root: Path) -> None:
    """The storage layer refuses a write under `registry` or `shards`: a ledger folder named so cannot be used."""
    led = CallLedger(StorageLedgerStore(posix_store), "registry")
    with pytest.raises(LedgerError, match="cannot be written"):
        led.admit(backend_of(root, 5), "r", "request")


def test_vlm_ledger_storage_layer_object_store_is_a_real_consumer(object_store: Storage, root: Path) -> None:
    """The decision-92 admission on the object backend: listing after the write decides, no local state."""
    b = backend_of(root, 2)
    a, c = ledger_of(object_store), ledger_of(object_store)
    a.admit(b, "r0", "request")
    c.admit(b, "r1", "request")
    with pytest.raises(BudgetExhausted):
        a.admit(b, "r2", "request")
    assert settings_of(storage_values(root, backend="object")).backend == "object"
