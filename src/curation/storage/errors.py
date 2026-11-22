"""Errors of the storage layer. Every message names what was refused and why; none carries a credential."""

from __future__ import annotations


class StorageError(Exception):
    """Base class of every storage-layer failure."""


class StorageConfigError(StorageError):
    """A profile value is missing, unfitted (a sentinel), of the wrong type or out of range."""


class StorageKeyError(StorageError):
    """A key, shard id, stage name or location is not storable on every supported platform."""


class ObjectNotFound(StorageError):
    """The key does not exist (a read of a missing object)."""


class CapabilityError(StorageError):
    """A caller needs a capability the backend lacks or that the profile did not probe. No fallback exists."""

    def __init__(self, capability: str, backend: str, status: str, detail: str = "") -> None:
        self.capability = capability
        self.backend = backend
        self.status = status
        suffix = f": {detail}" if detail else ""
        super().__init__(f"capability {capability!r} is {status} on backend {backend!r}{suffix}")


class ReadOnlyError(StorageError):
    """A write, delete or copy reached a backend opened read-only (`Storage.open_read_only`). It is refused before
    the root is touched; no fallback exists."""

    def __init__(self, operation: str, key: str, backend: str) -> None:
        self.operation = operation
        self.key = key
        self.backend = backend
        super().__init__(
            f"cannot {operation} {key!r}: the {backend} backend of this layer is read-only (opened with "
            "`Storage.open_read_only`); nothing was written"
        )


class QuotaError(StorageError):
    """The scratch limit cannot hold the files in use plus the new file."""


class StateFileError(StorageError):
    """A stage state file is malformed or does not describe the shard it was read for."""


class NotListedError(StorageError):
    """A reader asked for a file that the shard's state file does not list."""


class CommitError(StorageError):
    """A shard commit was refused before the state file was written (nothing became visible)."""
