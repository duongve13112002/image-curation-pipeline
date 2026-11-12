"""The `fit` mode (T-022a piece 1, docs/execution.md): fits of values that need gold only, with evidence reports.

`python -m curation.fit` reads the committed stage tables of finished ground-truth scenarios (S0/S1, S3, S4), fits
`filters.min_side`, `filters.aspect`, `filters.file_bytes`, `concepts.health` and `dedup.near_dup` /
`dedup.possible_dup_band` on the `dev` split, confirms them on `test`, writes the evidence report (data, metric,
interval, chosen value; decision 71) and the dev-only overlay `configs/curation.dev.fitted.yaml`. It never runs a model,
a stage, or a network call. The values that need silver labels are a later piece (T-022a piece 2).
"""

from .errors import FitConfigError, FitError, FitInputError
from .intervals import interval, z_of
from .result import FitResult, Metric
from .run import RunReport, run_experiments, run_fit
from .settings import FitSettings

__all__ = [
    "FitConfigError",
    "FitError",
    "FitInputError",
    "FitResult",
    "FitSettings",
    "Metric",
    "RunReport",
    "interval",
    "run_experiments",
    "run_fit",
    "z_of",
]
