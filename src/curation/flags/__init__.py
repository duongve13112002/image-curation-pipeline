"""Stage S5 (soft flags) and the `dedup_rep` representative stage (docs/stages/S5-soft-flags.md).

`FlagsSettings.from_config(config)` validates the profile; `run_s5(store, settings, s4=check)` runs `flags` and then `dedup_rep`
(each resumable, each one global shard) and returns an `S5Summary`; a filter whose fitted value is still a `fit_from_*`
sentinel is reported `not_run`. This package imports neither torch nor faiss."""

from .errors import FlagsConfigError, FlagsError, FlagsInputError, FlagsStale
from .inputs import ClusterData, InputProvider, Inputs, ScoreColumn, StorageFlagInputs
from .run import (
    PhaseResult,
    S5Summary,
    flags_hash,
    rep_hash,
    run_dedup_rep,
    run_flags,
    run_lazy_election,
    run_lazy_flags,
    run_s5,
)
from .settings import FilterSettings, FlagsSettings, PossibleBand

__all__ = [
    "ClusterData",
    "FilterSettings",
    "FlagsConfigError",
    "FlagsError",
    "FlagsInputError",
    "FlagsSettings",
    "FlagsStale",
    "InputProvider",
    "Inputs",
    "PhaseResult",
    "PossibleBand",
    "S5Summary",
    "ScoreColumn",
    "StorageFlagInputs",
    "flags_hash",
    "rep_hash",
    "run_dedup_rep",
    "run_flags",
    "run_lazy_election",
    "run_lazy_flags",
    "run_s5",
]
