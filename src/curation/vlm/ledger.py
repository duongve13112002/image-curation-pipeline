"""The shared call ledger and the stored probe records (decisions 88 and 92).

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

The listing is linear in the calls made, so a very large budget makes every admission slower; a blocked design is
the answer for budgets of many thousands (not needed for the call limits of decision 88).

`serialize_local` only keeps this process's threads from refusing each other at the limit; correctness never
depends on it."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

from .errors import BudgetExhausted, BudgetNotSet, LedgerError
from .settings import BackendSettings

_OBJECT_NAME = re.compile(
    r"[0-9a-f]{32}"
)  # an admission object; a partial write has an extra suffix and is skipped
PROBE_RECORD_VERSION = 1  # artifact-bound: the schema of the stored probe record


class LedgerStore(Protocol):
    """What the ledger needs from the storage layer: `Storage` offers all of it (`StorageLedgerStore`)."""

    def write_new(self, key: str, data: bytes) -> None: ...

    def list_keys(self, prefix: str) -> Iterator[str]: ...

    def delete(self, key: str) -> None: ...

    def read(self, key: str) -> bytes | None: ...

    def require_atomic_commit(self) -> None: ...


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
    count: int  # the count seen at admission, this request included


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
        prefix = self.calls_prefix(backend)
        try:
            return sum(
                1 for key in self._store.list_keys(prefix) if _OBJECT_NAME.fullmatch(key.rsplit("/", 1)[-1])
            )
        except LedgerError:
            raise
        except Exception as exc:
            raise LedgerError(f"the call ledger cannot be listed: {type(exc).__name__}: {exc}") from None

    def admit(self, backend: BackendSettings, request_id: str, kind: str) -> Admission:
        """Count one request that is about to be sent, or raise: `BudgetNotSet` (sentinel), `BudgetExhausted`."""
        if backend.budget is None:
            raise BudgetNotSet(
                f"vlm.budget_calls.{backend.name} holds the sentinel {backend.budget_sentinel!r}: no request is sent "
                "until the user gives a number"
            )
        if backend.budget == 0:
            raise BudgetExhausted(f"vlm.budget_calls.{backend.name} is 0: no request is sent")
        if self._local is None:
            return self._admit(backend, request_id, kind)
        with self._local:
            return self._admit(backend, request_id, kind)

    def _admit(self, backend: BackendSettings, request_id: str, kind: str) -> Admission:
        assert backend.budget is not None
        payload = json.dumps({"request_id": request_id, "kind": kind, "backend": backend.name}).encode(
            "utf-8"
        )
        # a try is a complete admission: write, list, count, keep or remove
        tries = backend.admission_max_tries
        remaining = 0
        for attempt in range(1, tries + 1):
            key = f"{self.calls_prefix(backend)}/{uuid.uuid4().hex}"
            try:
                self._store.write_new(key, payload)
            except Exception as exc:
                raise LedgerError(f"the call ledger cannot be written: {type(exc).__name__}: {exc}") from None
            try:
                count = self.count(backend)
            except BaseException:
                self._remove(key)  # best effort: the request is not sent either way
                raise
            if count <= backend.budget:
                return Admission(key, count)
            removed = self._remove(key)
            remaining = self.count(backend)  # what is left without this request's own object
            if not removed:  # the leftover counts as a call; another try would only leak one more object
                break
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
