"""Errors of stage S9 (docs/stages/S9-export.md)."""

from __future__ import annotations


class ExportConfigError(ValueError):
    """An `export.*` value is missing, mistyped, a sentinel, or contradicts another key; the message names the key."""


class ExportPublishError(RuntimeError):
    """A published copy under `exports/` does not match the committed S9 shard it was copied from."""


class ManifestError(ValueError):
    """A manifest, or the decisions it is built from, breaks the contract (contracts/README.md#manifest-s9); the message
    names the file, the column and what was found."""
