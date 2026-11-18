"""Errors of stage S8 (decisions) and of the review hand-off. One base class, so a caller can catch the refusals together."""

from __future__ import annotations


class DecisionError(Exception):
    """Base of every S8 refusal."""


class DecisionConfigError(DecisionError):
    """A profile value S8 reads is missing, mistyped, out of range or still a `fit_from_*` sentinel (R-004)."""


class DecisionNotRun(DecisionError):
    """An input stage reported `not_run` or has not committed: S8 never decides on guesses (the message names why)."""


class DecisionInputError(DecisionError):
    """An input table is stale, inconsistent or holds a value S8 may not guess (R-001: never a placeholder)."""


class DecisionPopulationError(DecisionInputError):
    """The committed representative table was built for other sources or another S5 profile than this run's (R-031). It is
    not a `DecisionNotRun`: the stage did run, for another population, so the step fails instead of reporting `not_run`."""
