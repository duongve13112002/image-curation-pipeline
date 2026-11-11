"""The shared call ledger and the stored probe records (decisions 88 and 92).

**Admission protocol.** A request may leave the client only after the ledger has counted it durably. For each
request that is about to be sent the client writes one small object with a unique key under
`<vlm.budget_ledger>/calls/<provider>/<hash of model id>/`, lists that prefix and counts the objects; when the count
is above the budget it removes its own object and refuses the request. The ledger lives on the storage layer, so
every process and every machine that shares the data root shares one count, and no process-local lock decides
correctness.

Why no request beyond the budget is ever sent (given that a listing sees every object whose write returned before
the listing started, which the storage probe `read_after_write`/`atomic_replace` establishes): take the admitted
request whose write returned last. Its listing starts after that write and after every other admitted write, and
admitted requests never remove their objects, so it counts at least all admitted requests; it was admitted, so that
count is at most the budget. Concurrent requests may each see the others and all refuse near the limit: the budget
may be left unused for an instant, never exceeded. Counting is conservative on purpose: a crash between the write
and the send, a refused request whose removal failed, and every retry count as calls; there are no refunds.

The listing is linear in the calls made, so a very large budget makes every admission slower; a blocked design is
the answer for budgets of many thousands (not needed for the call limits of decision 88).

`serialize_local` only keeps this process's threads from refusing each other at the limit; correctness never
depends on it."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from collections.abc import Iterator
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
    def __init__(self, store: LedgerStore, folder: str, *, serialize_local: bool = True) -> None:
        self._store = store
        self._folder = folder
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
        key = f"{self.calls_prefix(backend)}/{uuid.uuid4().hex}"
        payload = json.dumps({"request_id": request_id, "kind": kind, "backend": backend.name}).encode(
            "utf-8"
        )
        try:
            self._store.write_new(key, payload)
        except Exception as exc:
            raise LedgerError(f"the call ledger cannot be written: {type(exc).__name__}: {exc}") from None
        try:
            count = self.count(backend)
        except BaseException:
            self._remove(key)  # best effort: the request is not sent either way
            raise
        if count > backend.budget:
            self._remove(key)
            raise BudgetExhausted(
                f"vlm.budget_calls.{backend.name} is {backend.budget} and {count - 1} calls were already made "
                f"to {backend.provider} model {backend.model_id!r} (all runs together): the request is not sent"
            )
        return Admission(key, count)

    def _remove(self, key: str) -> None:
        try:
            self._store.delete(key)
        except Exception:
            # The object stays and counts as a call: the budget is over-counted, never under-counted.
            pass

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
