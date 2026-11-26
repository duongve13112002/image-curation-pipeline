"""Per-folder linear probe on the frozen S2 image embeddings (T-032, decision 461; docs/stages/S3-concept-scores.md,
"Per-folder probe"). Import the stage entry from `curation.probe.run` and S6's reader from `curation.probe.reader`;
this package root imports only the settings and errors, so the profile, S6 and S8 can read them without the S3 stack."""

from .errors import (
    ProbeCalibratorError,
    ProbeConfigError,
    ProbeError,
    ProbeInputError,
    ProbeNotConverged,
    ProbeStale,
)
from .settings import AbsentPair, ClassCuts, DecisionProbe, ProbeSettings, RouterProbe

__all__ = [
    "AbsentPair",
    "ClassCuts",
    "DecisionProbe",
    "ProbeCalibratorError",
    "ProbeConfigError",
    "ProbeError",
    "ProbeInputError",
    "ProbeNotConverged",
    "ProbeSettings",
    "ProbeStale",
    "RouterProbe",
]
