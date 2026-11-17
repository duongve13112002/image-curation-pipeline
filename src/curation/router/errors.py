"""Errors of stage S6 (the router). One base class, so a caller can catch the stage's refusals together."""

from __future__ import annotations


class RouterError(Exception):
    """Base of every S6 refusal."""


class RouterConfigError(RouterError):
    """A profile value S6 reads is missing, mistyped, out of range or still a `fit_from_*` sentinel (R-004)."""


class CalibratorError(RouterError):
    """The fitted calibrator file is missing, malformed or does not match this run (contracts/schemas)."""


class RouterInputError(RouterError):
    """An input table is stale, missing or holds a value S6 may not guess (R-001: never a placeholder)."""


class RouterPopulationError(RouterInputError):
    """The committed representative table was built for other sources or another S5 profile than this run's (R-031): routing
    it would send every unmatched representative to the orphan shard, or drop the clusters of a source it never saw."""
