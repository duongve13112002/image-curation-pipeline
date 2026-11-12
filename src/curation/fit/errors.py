"""Errors of the `fit` mode. Each names what to do; none is retried silently."""

from __future__ import annotations


class FitError(Exception):
    """Base of every refusal of the fit mode."""


class FitConfigError(FitError):
    """A profile value the fit needs is missing, a sentinel, or out of range (never defaulted)."""


class FitInputError(FitError):
    """A stage output the fit reads is missing, stale, or inconsistent with the answer key; names the stage."""
