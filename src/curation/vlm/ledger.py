"""The shared call ledger and the stored probe records (decisions 88 and 92).

A store with atomic create-if-absent and existence probes uses dense admission and refund slots with cumulative
weights. A writer creates only the first missing slot, so a crash cannot leave a hole. A refund first claims its
admission and then appends a refund slot, moving to the next free slot when another refund took the one it read
(each lost race means another refund was published, so the retry ends); a crash between claim and publication loses
the refund, never a call. Refunds are read before admissions so their admissions are always included.

**Selecting the dense format (fix round 1, AF24-C1/C2), once per ledger.** A client that finds no format marker
(1) creates the fence object `_FENCE_NAME` in the legacy prefix: its weight is the largest the legacy name pattern
holds, so a pre-dense client counts the budget as spent and refuses (fails closed); (2) lists the legacy prefix ONCE
and carries its count (fence excluded) into dense slot 0 as a cumulative base; (3) creates the marker. Every later
admission reads the marker and probes O(log n) slots, never the history. Why no call is admitted twice across
versions: the new client's fence write returns before its listing starts; an old client's object write returns
before its own listing starts. If the old write returned first, the new listing sees it and carries it; otherwise
the fence returned before the old listing started, so the old client sees the fence and refuses. Concurrent
migrators differ only by refused transient objects (over-count at most), and slot 0 and the marker are atomic
creates. A store without atomic creation keeps the legacy protocol below on a ledger that already has legacy
records (a fence there also counts as spent). Atomic creation and coherent existence reads are required across all
hosts.

**Admission protocol.** A request may leave the client only after the ledger has counted it durably. For each
request that is about to be sent the client writes one small object with a unique key under
`<vlm.budget_ledger>/calls/<provider>/<hash of model id>/`, lists that prefix and counts the objects; when the count
is above the budget it removes its own object and does not send. The ledger lives on the storage layer, so every process that
shares the data root shares one count, and no process-local lock decides correctness.

**Where the count is shared (decision 92).** Everything above rests on one premise: a listing sees every object whose
write returned before the listing started. The object backend (S3-compatible storage with strong list-after-write
consistency) gives it to every machine; a posix directory gives it to every process on ONE machine. A posix
directory on a network filesystem shared by SEVERAL machines (NFS, SMB) does not: each client may serve a cached
listing, so two machines could both be admitted past the budget. Several machines need the object backend or a
filesystem with a coherent directory listing; the posix ledger is for one machine, several processes. The storage
probe (`atomic_replace`) does not test listing coherence, so nothing here can detect the unsafe case.

Why no request beyond the budget is ever sent (given the premise above; the storage probe `read_after_write` only
samples it on an object backend, it is not a guarantee for every S3-compatible store): take the admitted
request whose write returned last. Its listing starts after that write and after every other admitted write, and
admitted requests never remove their objects, so it counts at least all admitted requests; it was admitted, so that
count is at most the budget. Concurrent requests may each see the others and all refuse near the limit. A refusal is therefore
not final at once (P3-2): the refused request removes its own object, lists again and, while it has tries left, runs the whole protocol again
(a new object, a new listing) up to `admission.max_tries` tries in all, with a random pause in between, because the
objects it saw may belong to requests that are being refused at this moment. Each try is a complete admission, so
the proof above holds for every try.

**Contention is not exhaustion (R-A, R-B).** The admission retry has its own profile block, `vlm.backends.<n>.admission`
(`max_tries`, `pause_s`), apart from the provider's `retries.*`: a fast local server with `retries.max: 0` or
`backoff_s: 0` must not switch contention handling off. The pause before try n is `uniform(0, pause_s * n)` (full
jitter, drawn from the random token of the refused object): two contenders that refuse each other in lockstep
must not wait alike, or they refuse each other on every try and the budget stays unspent although work is waiting
(a zero or equal pause did exactly that on CI). A transient object of a contender (written, not yet removed) looks
exactly like an admitted one, so a count at or above the budget after the last try is not yet proof that the budget
is spent. The request waits one more FIXED pause, `pause_s * (max_tries + 1)` (not a random draw, which could be
about 0), and counts again: only a count still at or above `budget` is `BudgetExhausted` (the client then stops the
backend for its life); a lower count means contention and ends as `LedgerError` (nothing was sent; the budget is not
spent). **Residual risk, two causes:** the settle wait only gives a contender's removal that is already in progress
time to finish, and the recount cannot tell a transient object from a spent call. (1) A removal that outlasts the wait
(a slow delete on an object backend, a stalled process) leaves its transient object in the recount. (2) With three or
more contenders, whatever the delete latency, other contenders' NEW refused tries written during the wait are counted
too (a pinned test builds it: X's object is removed while Y and Z write theirs, 8 spent + 2 = 10 at a budget of 9).
Either way the recount reads as spent and the client stops early while a unit is free. That unit is then in the hands
of live contenders, who spend it, but a client that holds the only remaining work stops without spending it. Keep
`pause_s * (max_tries + 1)` above the delete latency of the storage (this helps cause 1 only; nothing in the
protocol removes cause 2). Counting is conservative on purpose: a crash between the write and the send, a refused request whose
removal failed, and every retry count as calls; there are no refunds.

**Blocks (T-RESOPT-VLM).** The listing is linear in the objects stored, so `admission.block_calls` (k) lets one
admission reserve up to k units: the object's name carries its weight (`<32 hex>-<k>`; a plain `<32 hex>` weighs 1,
the original protocol, which `block_calls: 1` writes unchanged) and the count is the SUM of the weights listed, so the
listing grows with calls / k. The proof above holds with weights: the last admitted write's listing sees every other
admitted object with its weight, so the units ever granted are at most the budget. A refused try of weight w is retried
with `max(1, min(w, budget - what the others hold))`, so the last free units are still granted (never less evidence).
The weight field holds at most 18 digits, so `admission.block_calls` is refused above `MAX_BLOCK_CALLS` (settings,
schema and `reserve`): no self-written object can fall outside the name pattern.

**Refunds are append-only (fix round 1, F1).** A listing is not a snapshot (`Storage.list_pages`): on posix the names
of a folder are read once and each is then stat-ed, so an object removed in between is skipped; on an object store a
key removed or added behind the page cursor is missed. Both list exactly once every object that exists for the WHOLE
listing; nothing else is promised. So an admitted block is never removed or replaced: `Lease` draws the units of its
blocks one per attempt with no I/O and, when the client is done, `refund` writes ONE object `<block name>-r<u>` for
the `u` units no attempt ever drew (the key derives from the block, so a repeated write lands on the same key). The
count is the sum, over the blocks listed, of `weight - min(weight, refund of that block if it is listed too)`; a
refund whose block is not in the same listing is ignored, a block is counted once. Proof: take the admitted block
whose write returned last; every admitted block existed for its whole listing, so that listing counts every admitted
weight minus a SUBSET of the refunds ever written, and a refund only returns units never drawn; hence the units ever
drawn are at most that count, which is at most the budget. A listing that misses a refund over-counts (safe), one
that sees it counts exactly; this holds for every interleaving of writes and pages. A refused try still removes its
own object: it was never admitted, holds no drawn unit and is outside the proof. A failed refund write returns
nothing (over-count). A killed process leaves its blocks counted in full: up to k - 1 units per lease are lost for
all runs (over-count, never under-count). Decision 121 ("every request counts, no refunds") holds: a unit that a
request drew is never returned. **Every process that shares a ledger must run a version that counts weights:** an
older one skips `<32 hex>-<k>` (its name pattern ends at the hex) and would under-count (it also skips a refund,
which only over-counts). No marker can stop that older process: its code reads nothing but the hex objects, so the
rule is documented (docs/stages/S7-vlm.md), not checked.

`serialize_local` only keeps this process's threads from refusing each other at the limit; correctness never
depends on it."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol, cast

from .errors import BudgetExhausted, BudgetNotSet, LedgerError
from .settings import MAX_BLOCK_CALLS, BackendSettings

# An admission object, `<32 hex>` (weight 1) or `<32 hex>-<weight>` (a block), optionally followed by `-r<units>` (the
# refund of that block); a partial write has an extra suffix (posix `<name>.<32 hex>.tmp`) and is skipped.
# Protocol-bound: at most 18 digits per field (`MAX_BLOCK_CALLS`), so every weight the settings accept is listed.
_OBJECT_NAME = re.compile(r"([0-9a-f]{32}(?:-([1-9][0-9]{0,17}))?)(?:-r([1-9][0-9]{0,17}))?")
PROBE_RECORD_VERSION = 1  # artifact-bound: the schema of the stored probe record
# Protocol-bound: the fence a format-aware client creates in the legacy prefix before it selects the dense format;
# a pre-dense client sums it as MAX_BLOCK_CALLS calls and refuses every admission (any budget below that weight).
_FENCE_NAME = f"{'f' * 32}-{MAX_BLOCK_CALLS}"


class LedgerStore(Protocol):
    """What the ledger needs from the storage layer: `Storage` offers all of it (`StorageLedgerStore`)."""

    def write_new(self, key: str, data: bytes) -> None: ...

    def list_keys(self, prefix: str) -> Iterator[str]: ...

    def delete(self, key: str) -> None: ...

    def read(self, key: str) -> bytes | None: ...

    def require_atomic_commit(self) -> None: ...


class DenseLedgerStore(LedgerStore, Protocol):
    def create_if_absent(self, key: str, data: bytes) -> bool: ...

    def exists(self, key: str) -> bool: ...


class StorageLedgerStore:
    """`LedgerStore` over `curation.storage.Storage`, through its public calls (`open_writer`, `list_pages`,
    `delete`, `stat`, and `backend.read` for a key that no state file lists)."""

    def __init__(self, storage: Any) -> None:
        self._s = storage

    def write_new(self, key: str, data: bytes) -> None:
        writer = self._s.open_writer(key)
        try:
            writer.write(data)
            writer.commit()
        except BaseException:
            writer.abort()
            raise

    def list_keys(self, prefix: str) -> Iterator[str]:
        for page in self._s.list_pages(prefix):
            for item in page.items:
                yield item.key

    def delete(self, key: str) -> None:
        self._s.delete(key)

    def create_if_absent(self, key: str, data: bytes) -> bool:
        self._s._not_owned(key, "write")
        return bool(self._s.backend.create_if_absent(key, data))

    def exists(self, key: str) -> bool:
        return self._s.stat(key) is not None

    def read(self, key: str) -> bytes | None:
        if self._s.stat(key) is None:
            return None
        data: bytes = self._s.backend.read(key)
        return data

    def require_atomic_commit(self) -> None:
        self._s.require(self._s.commit_capability)


@dataclass(frozen=True, slots=True)
class Admission:
    key: str
    count: int  # the count seen at admission, this request (all its units) included
    weight: int = 1  # the units this object holds


def parse_object(name: str) -> tuple[str, int, int] | None:
    """(block name, block weight, refunded units; 0 for the block itself) of an admission object's last key segment,
    or None when the name is not one."""
    m = _OBJECT_NAME.fullmatch(name)
    if m is None:
        return None
    weight = 1 if m.group(2) is None else int(m.group(2))
    return m.group(1), weight, 0 if m.group(3) is None else int(m.group(3))


def count_names(names: Iterable[str]) -> int:
    """The units the listed names hold: every block listed (once) minus the refund of that block when it is listed
    too (the smallest one, should several exist); a refund without its block in the listing counts nothing."""
    blocks: dict[str, int] = {}
    refunds: dict[str, int] = {}
    for name in names:
        parsed = parse_object(name)
        if parsed is None:
            continue
        block, weight, refund = parsed
        if refund == 0:
            blocks[block] = weight
        else:
            refunds[block] = min(refund, refunds.get(block, refund))
    return sum(w - min(w, refunds.get(b, 0)) for b, w in blocks.items())


@dataclass(frozen=True, slots=True)
class ProbeRecord:
    shape: str
    backend: str
    provider: str
    model_id: str
    mode: str
    logprobs: bool
    dropped: dict[str, str]

    def to_bytes(self) -> bytes:
        doc = {
            "version": PROBE_RECORD_VERSION,
            "shape": self.shape,
            "backend": self.backend,
            "provider": self.provider,
            "model_id": self.model_id,
            "mode": self.mode,
            "logprobs": self.logprobs,
            "dropped": self.dropped,
        }
        return json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_bytes(cls, data: bytes, key: str) -> ProbeRecord:
        try:
            doc = json.loads(data.decode("utf-8"))
            if doc["version"] != PROBE_RECORD_VERSION:
                raise ValueError("version")
            dropped = doc["dropped"]
            if not isinstance(dropped, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in dropped.items()
            ):
                raise ValueError("dropped")
            if not isinstance(doc["logprobs"], bool):
                raise ValueError("logprobs")
            return cls(
                shape=str(doc["shape"]),
                backend=str(doc["backend"]),
                provider=str(doc["provider"]),
                model_id=str(doc["model_id"]),
                mode=str(doc["mode"]),
                logprobs=doc["logprobs"],
                dropped=dropped,
            )
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            raise LedgerError(
                f"the stored probe record {key!r} is malformed; remove it to probe again"
            ) from None


def _model_folder(model_id: str) -> str:
    return hashlib.sha256(model_id.encode("utf-8")).hexdigest()[:16]


class CallLedger:
    def __init__(
        self,
        store: LedgerStore,
        folder: str,
        *,
        serialize_local: bool = True,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._store = store
        self._folder = folder
        self._sleep = sleep
        self._local = threading.Lock() if serialize_local else None
        try:
            store.require_atomic_commit()
        except Exception as exc:
            raise LedgerError(
                f"the storage backend cannot hold the call ledger: {type(exc).__name__}: {exc}"
            ) from None

    def calls_prefix(self, backend: BackendSettings) -> str:
        return f"{self._folder}/calls/{backend.provider}/{_model_folder(backend.model_id)}"

    def probe_key(self, backend: BackendSettings, shape: str) -> str:
        return f"{self._folder}/probes/{backend.provider}/{_model_folder(backend.model_id)}/{shape}.json"

    def count(self, backend: BackendSettings) -> int:
        if self._dense_marker(backend):
            # Read refunds first: every refund refers to an admission already committed before it.
            refunds = self._dense_total(backend, "refunds")[1]
            admitted = self._dense_total(backend, "admissions")[1]
            if refunds > admitted:
                raise LedgerError("the call ledger refunds exceed its admissions")
            return admitted - refunds
        prefix = self.calls_prefix(backend)
        try:
            return count_names(key.rsplit("/", 1)[-1] for key in self._store.list_keys(prefix))
        except LedgerError:
            raise
        except Exception as exc:
            raise LedgerError(f"the call ledger cannot be listed: {type(exc).__name__}: {exc}") from None

    def admit(self, backend: BackendSettings, request_id: str, kind: str) -> Admission:
        """Count one request that is about to be sent, or raise: `BudgetNotSet` (sentinel), `BudgetExhausted`."""
        return self.reserve(backend, request_id, kind, 1)

    def reserve(self, backend: BackendSettings, request_id: str, kind: str, units: int) -> Admission:
        """Count up to `units` attempts in one object (fewer when only fewer are free; `Admission.weight` says how
        many), or raise as `admit`. `units` 1 is exactly `admit`."""
        if isinstance(units, bool) or not isinstance(units, int) or not 1 <= units <= MAX_BLOCK_CALLS:
            raise LedgerError(
                f"a reservation needs between 1 and {MAX_BLOCK_CALLS} units (the weight field of a ledger object "
                f"name), got {units!r}"
            )
        if backend.budget is None:
            raise BudgetNotSet(
                f"vlm.budget_calls.{backend.name} holds the sentinel {backend.budget_sentinel!r}: no request is sent "
                "until the user gives a number"
            )
        if backend.budget == 0:
            raise BudgetExhausted(f"vlm.budget_calls.{backend.name} is 0: no request is sent")
        if self._select_dense(backend):
            if self._local is None:
                return self._reserve_dense(backend, request_id, kind, units)
            with self._local:
                return self._reserve_dense(backend, request_id, kind, units)
        if self._local is None:
            return self._admit(backend, request_id, kind, units)
        with self._local:
            return self._admit(backend, request_id, kind, units)

    def _key(self, backend: BackendSettings, weight: int) -> str:
        token = uuid.uuid4().hex
        return f"{self.calls_prefix(backend)}/{token if weight == 1 else f'{token}-{weight}'}"

    def _dense_prefix(self, backend: BackendSettings) -> str:
        return f"{self._folder}/dense/{backend.provider}/{_model_folder(backend.model_id)}"

    def _dense_marker(self, backend: BackendSettings) -> bool:
        exists = getattr(self._store, "exists", None)
        try:
            marker = f"{self._dense_prefix(backend)}/format"
            read = getattr(self._store, "read", None)
            if read is None:
                if exists is not None and exists(marker):
                    raise ValueError("format marker cannot be read")
                return False
            value = read(marker)
            if value is not None and value != b"1":
                raise ValueError("unknown format marker")
            return value is not None
        except Exception as exc:
            raise LedgerError(
                f"the call ledger format cannot be checked: {type(exc).__name__}: {exc}"
            ) from None

    def _select_dense(self, backend: BackendSettings) -> bool:
        create = getattr(self._store, "create_if_absent", None)
        if self._dense_marker(backend):
            if create is None or getattr(self._store, "exists", None) is None:
                raise LedgerError("the dense call ledger needs atomic creation and existence probes")
            return True
        if create is None or getattr(self._store, "exists", None) is None:
            try:
                if any(
                    parse_object(key.rsplit("/", 1)[-1]) is not None
                    for key in self._store.list_keys(self.calls_prefix(backend))
                ):
                    return False
            except Exception as exc:
                raise LedgerError(f"the call ledger cannot be listed: {type(exc).__name__}: {exc}") from None
            raise LedgerError("a new call ledger needs atomic creation and existence probes")
        try:
            # Once per ledger (module docstring): fence old clients, carry the legacy count, then publish the marker.
            prefix, dense = self.calls_prefix(backend), self._dense_prefix(backend)
            fence = {"kind": "dense_fence", "backend": backend.name}
            create(f"{prefix}/{_FENCE_NAME}", json.dumps(fence).encode("utf-8"))
            names = (key.rsplit("/", 1)[-1] for key in self._store.list_keys(prefix))
            base = count_names(n for n in names if (parse_object(n) or ("",))[0] != _FENCE_NAME)
            if base > 0:
                doc = {"total": base, "kind": "legacy_base", "backend": backend.name}
                create(f"{dense}/admissions/0", json.dumps(doc).encode("utf-8"))
            create(f"{dense}/format", b"1")
            return True
        except Exception as exc:
            raise LedgerError(
                f"the call ledger cannot be written or selected: {type(exc).__name__}: {exc}"
            ) from None

    def _dense_total(self, backend: BackendSettings, stream: str) -> tuple[int, int]:
        prefix = f"{self._dense_prefix(backend)}/{stream}"
        try:
            exists = cast(DenseLedgerStore, self._store).exists
            if not exists(f"{prefix}/0"):
                return 0, 0
            low, high = 0, 1
            while exists(f"{prefix}/{high}"):
                low, high = high, high * 2
            while high - low > 1:
                mid = (low + high) // 2
                if exists(f"{prefix}/{mid}"):
                    low = mid
                else:
                    high = mid
            raw = self._store.read(f"{prefix}/{low}")
            if raw is None:
                raise ValueError("slot disappeared")
            total = json.loads(raw)["total"]
            if isinstance(total, bool) or not isinstance(total, int) or total < 0:
                raise ValueError("invalid cumulative total")
            return low + 1, total
        except Exception as exc:
            raise LedgerError(f"the call ledger slot cannot be read: {type(exc).__name__}: {exc}") from None

    def _reserve_dense(self, backend: BackendSettings, request_id: str, kind: str, units: int) -> Admission:
        assert backend.budget is not None
        create = cast(DenseLedgerStore, self._store).create_if_absent
        for attempt in range(1, backend.admission_max_tries + 1):
            refunds = self._dense_total(backend, "refunds")[1]
            index, admitted = self._dense_total(backend, "admissions")
            if refunds > admitted:
                raise LedgerError("the call ledger refunds exceed its admissions")
            weight = min(units, backend.budget + refunds - admitted)
            if weight <= 0:
                raise BudgetExhausted(
                    f"vlm.budget_calls.{backend.name} is {backend.budget} and at least {admitted - refunds} "
                    "calls were found: the request is not sent"
                )
            key = f"{self._dense_prefix(backend)}/admissions/{index}"
            document = json.loads(self._payload(backend, request_id, kind, weight))
            document["total"] = admitted + weight
            payload = json.dumps(document).encode("utf-8")
            try:
                if create(key, payload):
                    return Admission(key, admitted + weight - refunds, weight)
            except Exception as exc:
                raise LedgerError(f"the call ledger cannot be written: {type(exc).__name__}: {exc}") from None
            if attempt < backend.admission_max_tries:
                self._pause(backend, uuid.uuid4().hex, attempt)
        raise LedgerError("the call ledger remained contended: nothing was sent")

    @staticmethod
    def _payload(backend: BackendSettings, request_id: str, kind: str, weight: int) -> bytes:
        doc: dict[str, Any] = {"request_id": request_id, "kind": kind, "backend": backend.name}
        if weight != 1:  # weight 1 writes the original object, byte for byte
            doc["units"] = weight
        return json.dumps(doc).encode("utf-8")

    def _admit(self, backend: BackendSettings, request_id: str, kind: str, units: int) -> Admission:
        assert backend.budget is not None
        # a try is a complete admission: write, list, count, keep or remove
        tries = backend.admission_max_tries
        remaining = 0
        weight = min(units, backend.budget)
        for attempt in range(1, tries + 1):
            key = self._key(backend, weight)
            try:
                self._store.write_new(key, self._payload(backend, request_id, kind, weight))
            except Exception as exc:
                raise LedgerError(f"the call ledger cannot be written: {type(exc).__name__}: {exc}") from None
            try:
                count = self.count(backend)
            except BaseException:
                self._remove(key)  # best effort: the request is not sent either way
                raise
            if count <= backend.budget:
                return Admission(key, count, weight)
            removed = self._remove(key)
            remaining = self.count(backend)  # what is left without this request's own object
            if not removed:  # the leftover counts as calls; another try would only leak one more object
                break
            # the free units seen now, at least 1: a weight-1 try is the original protocol (contention or a spent budget)
            weight = max(1, min(weight, backend.budget - remaining))
            if attempt < tries:  # the objects left may belong to requests that are being refused right now
                self._pause(backend, key.rsplit("/", 1)[-1], attempt)
        if (
            remaining >= backend.budget
        ):  # full after the last try: settle before calling the budget spent (R-B)
            self._settle(backend)
            remaining = self.count(backend)
        if remaining >= backend.budget:
            raise BudgetExhausted(
                f"vlm.budget_calls.{backend.name} is {backend.budget} and at least {remaining} calls were found for "
                f"{backend.provider} model {backend.model_id!r} (all runs together, records of requests being "
                "refused at this moment included): the request is not sent"
            )
        raise LedgerError(
            f"the call ledger of {backend.provider} model {backend.model_id!r} stayed contended after {tries} "
            f"admission tries (fewer than the budget of {backend.budget} calls were recorded when it settled): "
            "nothing was sent, try again"
        )

    def _pause(self, backend: BackendSettings, token: str, attempt: int) -> None:
        """The wait after refused try `attempt`: `uniform(0, admission.pause_s * attempt)`, the fraction taken from a
        random (`uuid4`) token, so the wait is deliberately not reproducible from the request id: two processes that
        admit the same request id at the same moment must not wait the same time, and a hash of (request id, try) would
        give them the same wait. It changes timing only, never what is admitted or counted."""
        spread = int(token[:16], 16) / 16**16
        delay = backend.admission_pause_s * attempt * spread
        if delay > 0:
            self._sleep(delay)

    def _settle(self, backend: BackendSettings) -> None:
        """The wait before the recount that decides `BudgetExhausted`: a FIXED `admission.pause_s * (max_tries + 1)`,
        the upper bound of the longest pause between two tries. It is not drawn at random: a draw near 0 would skip
        the wait, and the wait only lets a contender's removal that is already in progress finish, so every settling
        contender waiting alike is harmless (it counts, it never admits). It does not make the recount exact: a delete that
        outlasts it, or (with three or more contenders) new refused tries written during it, can still leave transient
        objects in the recount (the two causes of the residual risk, see the module docstring)."""
        self._sleep(backend.admission_pause_s * (backend.admission_max_tries + 1))

    def _remove(self, key: str) -> bool:
        try:
            self._store.delete(key)
        except Exception:
            # The object stays and counts as a call: the budget is over-counted, never under-counted.
            return False
        return True

    def refund(self, backend: BackendSettings, admission: Admission, used: int, request_id: str) -> None:
        """Return the `weight - used` units of an admitted block that no attempt drew, by writing ONE refund object
        `<block name>-r<units>` beside it; the block itself is never removed (see the module docstring). Call it only
        when no unit of the block will be drawn any more. Never raises for a storage problem: a failed write returns
        nothing (over-count); a write that failed after landing leaves the same key, never a second refund."""
        unused = admission.weight - used
        if unused <= 0:
            return
        if admission.key.startswith(f"{self._dense_prefix(backend)}/admissions/"):
            if used < 0:
                return
            create = cast(DenseLedgerStore, self._store).create_if_absent
            slot = admission.key.rsplit("/", 1)[-1]
            try:
                # Claim once before publishing a refund. A crash after the claim loses the refund, never calls.
                if not create(f"{self._dense_prefix(backend)}/refund_claims/{slot}", b"1"):
                    return
                # Not capped by admission.max_tries (AF24-C3): the claim is taken, so giving up would lose the units
                # for good. Each lost create means another refund now holds that slot, so the slot index read grows on
                # every try and is bounded by the refunds that exist; a read that does not grow (incoherent storage)
                # stops conservatively.
                previous = -1
                while True:
                    index, total = self._dense_total(backend, "refunds")
                    if index <= previous:
                        return
                    previous = index
                    key = f"{self._dense_prefix(backend)}/refunds/{index}"
                    payload = json.dumps(
                        {
                            "total": total + unused,
                            "request_id": request_id,
                            "kind": "refund",
                            "backend": backend.name,
                            "units": unused,
                        }
                    ).encode("utf-8")
                    if create(key, payload):
                        return
            except Exception:
                return  # a failed or interrupted refund conservatively keeps the units counted
            return
        doc = {"request_id": request_id, "kind": "refund", "backend": backend.name, "units": unused}
        try:
            self._store.write_new(f"{admission.key}-r{unused}", json.dumps(doc).encode("utf-8"))
        except Exception:
            return

    # ---- probe records -------------------------------------------------------------------------------------
    def load_probe(self, backend: BackendSettings, shape: str) -> ProbeRecord | None:
        key = self.probe_key(backend, shape)
        try:
            data = self._store.read(key)
        except Exception as exc:
            raise LedgerError(f"the probe record cannot be read: {type(exc).__name__}: {exc}") from None
        if data is None:
            return None
        record = ProbeRecord.from_bytes(data, key)
        if (
            record.shape != shape
            or record.provider != backend.provider
            or record.model_id != backend.model_id
        ):
            raise LedgerError(
                f"the stored probe record {key!r} belongs to another provider, model or request shape"
            )
        return record

    def save_probe(self, backend: BackendSettings, record: ProbeRecord) -> None:
        try:
            self._store.write_new(self.probe_key(backend, record.shape), record.to_bytes())
        except Exception as exc:
            raise LedgerError(f"the probe record cannot be written: {type(exc).__name__}: {exc}") from None


@dataclass(slots=True)
class _Block:
    admission: Admission
    used: int = 0


class Lease:
    """The ledger units of one backend, reserved `admission.block_calls` at a time and drawn one per attempt with no
    storage I/O. Refill: the draw that leaves fewer than `max_concurrency` units free also reserves the next block (one
    refill at a time), so the other workers keep drawing during that I/O; a draw that finds nothing free waits for the
    refill or makes it itself, and only that one raises the ledger's error. `release` returns the unused units (call it
    only when no draw is running: the client does it when its last run or call ends, and at close)."""

    def __init__(self, ledger: CallLedger, backend: BackendSettings) -> None:
        self._ledger = ledger
        self._backend = backend
        self._cond = threading.Condition()
        self._blocks: list[_Block] = []
        self._refilling = False

    def _free(self) -> int:
        return sum(b.admission.weight - b.used for b in self._blocks)

    def _take(self) -> int | None:
        for b in self._blocks:
            if b.used < b.admission.weight:
                b.used += 1
                if b.used == b.admission.weight:  # spent in full: nothing to return, never looked at again
                    self._blocks.remove(b)
                return b.admission.count - b.admission.weight + b.used
        return None

    def _reserve(self, request_id: str, kind: str) -> Admission:
        return self._ledger.reserve(self._backend, request_id, kind, self._backend.admission_block_calls)

    def draw(self, request_id: str, kind: str) -> int:
        """One unit, or the ledger's error. Returns the count to report (the block's count seen, up to this unit)."""
        with self._cond:
            while True:
                count = self._take()
                if count is not None:
                    early = self._free() < self._backend.max_concurrency and not self._refilling
                    if early:
                        self._refilling = True
                    break
                if not self._refilling:
                    self._refilling = True
                    early = False
                    break
                self._cond.wait()
        if count is not None and not early:
            return count
        try:
            admission = self._reserve(request_id, kind)
        except BaseException as exc:  # T-HANG G7: a stop or exit must wake the peers too
            with self._cond:
                self._refilling = False
                self._cond.notify_all()
            # an early refill: this attempt holds its unit and the next empty draw raises; a terminal one propagates
            if count is not None and isinstance(exc, Exception):
                return count
            raise
        with self._cond:
            block = _Block(admission)
            if count is None:
                block.used = 1
                count = admission.count - admission.weight + 1
            self._blocks.append(block)
            self._refilling = False
            self._cond.notify_all()
        return count

    def release(self, request_id: str) -> None:
        with self._cond:
            blocks, self._blocks = self._blocks, []
        for b in blocks:
            self._ledger.refund(self._backend, b.admission, b.used, request_id)

    def held(self) -> list[tuple[int, int]]:
        """(weight, used) of every block held (tests and the stage log)."""
        with self._cond:
            return [(b.admission.weight, b.used) for b in self._blocks]
