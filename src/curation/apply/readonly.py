"""A read-only view of the data root for the apply command (T-013b F5). `Storage.open` probes the backend and writes a
capability record under `registry/` (and again at `close`); the apply command must write nothing outside its journal,
so it reads `exports/latest.json`, the committed S9 state and the published manifests through the posix backend
directly: no probe, no record, no scratch cache. It offers exactly what `currency.check_current` uses."""

from __future__ import annotations

import hashlib
from pathlib import Path

from curation.profile import paths as P
from curation.storage import ShardState, StorageSettings
from curation.storage.base import ObjectInfo
from curation.storage.errors import StorageError
from curation.storage.keys import validate_key
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from curation.storage.shards import read_state

from .errors import ApplyRefused


class ReadOnlyExport:
    def __init__(self, settings: StorageSettings, project_root: Path) -> None:
        if (
            settings.backend != "posix"
            or settings.posix is None
            or P.uri_parts(settings.data_root) is not None
        ):
            raise ApplyRefused(
                f"storage.backend {settings.backend!r}: the apply command reads the export from a posix data root "
                "only (an object-store data root is not supported yet)"
            )
        root = P.resolve_location(project_root, settings.data_root)
        if not root.is_dir():
            raise ApplyRefused(
                f"storage.data_root {root} is not a directory: no S9 export exists; run `decide` first"
            )
        self.backend = PosixBackend(root, settings.posix, Counters())

    def stat(self, key: str) -> ObjectInfo | None:
        return self.backend.stat(validate_key(key))

    def read_state(self, stage: str, shard: str) -> ShardState | None:
        return read_state(self, stage, shard)  # type: ignore[arg-type]  # uses `backend` only

    def read_listed(self, state: ShardState, key: str) -> bytes:
        """A whole listed file, checked against the size and sha256 of the state file (as `Storage.read_listed`)."""
        entry = state.entry(key)
        if entry is None:
            raise StorageError(f"{key!r} is not listed by the state file of {state.stage}/{state.shard}")
        data = self.backend.read(key)
        if len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.sha256:
            raise StorageError(f"{key!r} does not match the size or checksum in its state file")
        return data
