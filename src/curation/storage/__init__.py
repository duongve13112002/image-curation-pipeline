"""Storage layer (T-005a): the one way a stage reads and writes durable data.

`Storage.open(StorageSettings.from_config(config), project_root, run_id)` builds the backend the profile selects
(`posix` or `object`), probes its capabilities and returns the layer. Interface and guarantees:
docs/storage-backends.md; commit protocol: contracts/README.md.
"""

from .base import AtomicWriter, ObjectInfo, Page, RangeReader, WriteResult
from .errors import (
    CapabilityError,
    CommitError,
    NotListedError,
    ObjectNotFound,
    QuotaError,
    StateFileError,
    StorageConfigError,
    StorageError,
    StorageKeyError,
)
from .keys import shard_id_for
from .layer import ReadOnlyView, Storage
from .probe import CapabilityRecord
from .settings import StorageSettings
from .shards import ResumeVerdict, ShardWriter, SweepReport, VerifyReport
from .state import FileEntry, ShardState, parse_state

__all__ = [
    "AtomicWriter",
    "CapabilityError",
    "CapabilityRecord",
    "CommitError",
    "FileEntry",
    "NotListedError",
    "ObjectInfo",
    "ObjectNotFound",
    "Page",
    "QuotaError",
    "RangeReader",
    "ReadOnlyView",
    "ResumeVerdict",
    "ShardState",
    "ShardWriter",
    "StateFileError",
    "Storage",
    "StorageConfigError",
    "StorageError",
    "StorageKeyError",
    "StorageSettings",
    "SweepReport",
    "VerifyReport",
    "WriteResult",
    "parse_state",
    "shard_id_for",
]
