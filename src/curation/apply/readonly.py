"""A read-only view of the data root for the apply command (T-013b F5, T-E2EAPPLY). `Storage.open` probes the backend and
writes a capability record under `registry/` (and again at `close`); the apply command must write nothing outside its
journal. `ReadOnlyExport` is a `Storage` built WITHOUT `Storage.open` (no probe, no record, no scratch folder) over a
backend that refuses every write call, so everything a reader of the committed stages needs (`resume_check`,
`read_table`, `input_view`, the S3 chain reader, `StorageDecisionInputs`) works unchanged and the check (d) of
`currency.check_current` can run the same code S9 ran. Any write attempt raises `ApplyRefused` instead of writing; reads
of a listed file go straight to ranged reads (no scratch download)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, NoReturn

from curation.profile import paths as P
from curation.storage import ShardState, Storage, StorageSettings
from curation.storage.base import AtomicWriter, ObjectInfo, Page, RangeReader
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from curation.storage.probe import CapabilityRecord

from .errors import ApplyRefused


def _refuse(what: str) -> NoReturn:
    raise ApplyRefused(
        f"the apply command reads the data root through a read-only view: {what} is not allowed"
    )


class _ReadOnlyBackend:
    """The read calls of a `PosixBackend`; every write call raises `ApplyRefused` (nothing is created or removed)."""

    def __init__(self, inner: PosixBackend) -> None:
        self._inner = inner
        self.name = inner.name
        self.root = inner.root  # `Storage.local_root` and the key-alias guard read it

    def read(self, key: str) -> bytes:
        return self._inner.read(key)

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        return self._inner.read_range(key, offset, length)

    def stat(self, key: str) -> ObjectInfo | None:
        return self._inner.stat(key)

    def list_pages(self, prefix: str, *, shallow: bool = False) -> Iterator[Page]:
        return self._inner.list_pages(prefix, shallow=shallow)

    def delete(self, key: str) -> None:
        _refuse(f"deleting {key!r}")

    def remove_empty_dir(self, key: str) -> None:
        _refuse(f"removing the directory {key!r}")

    def open_writer(self, key: str) -> AtomicWriter:
        _refuse(f"writing {key!r}")

    def create_if_absent(self, key: str, data: bytes) -> bool:
        _refuse(f"creating {key!r}")

    def copy(self, src: str, dst: str) -> None:
        _refuse(f"copying {src!r} to {dst!r}")

    def close(self) -> None:
        self._inner.close()


class _NoScratch:
    """Stands in for the scratch cache, which a read-only view never creates (it would make a folder)."""

    def lease(self, *args: Any, **kwargs: Any) -> NoReturn:
        _refuse("a scratch download")


class ReadOnlyExport(Storage):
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
        counters = Counters()
        # a placeholder that is never stored: capabilities are asked only by writers, which this view refuses
        record = CapabilityRecord("posix", "apply-readonly", {}, probed_at="")
        super().__init__(
            settings,
            _ReadOnlyBackend(PosixBackend(root, settings.posix, counters)),
            _NoScratch(),  # type: ignore[arg-type]
            counters,
            record,
            project_root,
            read_only=True,
        )

    @contextmanager
    def open_listed(self, state: ShardState, key: str) -> Iterator[IO[bytes]]:
        """A seekable read-only file over ranged reads with the profile's `storage.read.range_read_mb` read-ahead, whatever
        `storage.read.cache` says: the scratch cache would be a write outside the journal."""
        entry = self._listed(state, key)
        block = self.settings.read.range_read_mb * 1024 * 1024
        reader = RangeReader(lambda off, n: self.backend.read_range(key, off, n), entry.size, block)
        try:
            yield reader  # type: ignore[misc]
        finally:
            reader.close()

    def shard_writer(self, *args: Any, **kwargs: Any) -> NoReturn:
        _refuse("committing a shard")

    def sweep_orphans(self, stage: str, shard: str) -> NoReturn:
        _refuse(f"sweeping {stage}/{shard}")

    def close(self, run_id: str | None = None) -> None:
        if run_id is not None:
            _refuse("storing a run record")
        super().close()
