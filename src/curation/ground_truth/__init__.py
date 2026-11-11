"""Ground-truth builder (T-003b): gold folders in, scenario crawls and answer-key tables out.

`build_all(GroundTruthSettings.from_config(config), store, project_root)` builds or resumes every enabled scenario
of docs/stages/G-ground-truth.md; `load_scenario` and the functions of `hooks` read the result. The builder opens
the gold folders for reading only and never runs a model.
"""

from .build import ScenarioResult, build_all, jobs_of, scenario_id_for
from .config import GroundTruthSettings
from .errors import BuildError, GoldChangedError, GoldError, GroundTruthConfigError, GroundTruthError
from .hooks import (
    LoadedScenario,
    concept_reference_rows,
    invariance_pairs,
    load_scenario,
    require_copies_for_pilot,
    without_annotators,
)

__all__ = [
    "BuildError",
    "GoldChangedError",
    "GoldError",
    "GroundTruthConfigError",
    "GroundTruthError",
    "GroundTruthSettings",
    "LoadedScenario",
    "ScenarioResult",
    "build_all",
    "concept_reference_rows",
    "invariance_pairs",
    "jobs_of",
    "load_scenario",
    "require_copies_for_pilot",
    "scenario_id_for",
    "without_annotators",
]
