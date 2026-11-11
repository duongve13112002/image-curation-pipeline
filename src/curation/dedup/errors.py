"""Errors of stage S4. Each one names what to do, so a run stops with a usable message (AGENTS.md section 5)."""

from __future__ import annotations


class DedupError(RuntimeError):
    """Base of every S4 failure."""


class DedupConfigError(DedupError, ValueError):
    """A profile value S4 cannot use, or a library the profile asks for that is missing; the message starts with
    the dotted key or the package."""


class DedupInputError(DedupError):
    """The inputs S4 reads are missing, stale or inconsistent (no decode index, a stale GPU-pass shard, two
    descriptor models in one corpus, a corpus above the memory budget)."""


class DedupStale(DedupError):
    """A phase was asked to read a result of an earlier phase that no longer matches the current inputs."""
