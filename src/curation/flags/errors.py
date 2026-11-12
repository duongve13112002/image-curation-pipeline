"""Errors of stage S5 and of the representative stage. Each one names what to do (AGENTS.md section 5)."""

from __future__ import annotations


class FlagsError(RuntimeError):
    """Base of every S5 failure."""


class FlagsConfigError(FlagsError, ValueError):
    """A profile value S5 cannot use; the message starts with the dotted key."""


class FlagsInputError(FlagsError):
    """The inputs S5 reads are missing, stale or inconsistent (no decode index, a stale GPU-pass shard, a score
    table that does not match the profile, S4 clusters that do not cover the images)."""


class FlagsStale(FlagsError):
    """The representative stage was asked to read a `flags` table that no longer matches the current inputs or
    profile; run S5 again first."""
