"""Errors of the apply script (docs/execution.md, "Apply script"). Every refusal names what was found and what to do."""

from __future__ import annotations


class ApplyError(Exception):
    """Base of every apply refusal."""


class ApplyConfigError(ApplyError):
    """A missing, mistyped, sentinel or inconsistent profile value (named by its dotted key)."""


class ApplyRefused(ApplyError):
    """The manifest is stale, a name maps badly, a root is nested or a path leaves its root: nothing was touched."""


class ApplyLocked(ApplyError):
    """Another apply or undo holds the journal lock."""
