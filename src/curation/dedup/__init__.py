"""Stage S4: global duplicate clusters with the audit export of experiment A7 (docs/stages/S4-dedup.md).

`DedupSettings.from_config(config)` validates the profile; `run_dedup(store, settings)` runs the three resumable phases
(`dedup_center`, `dedup_pairs`, `dedup_clusters`) and returns a `DedupSummary`; `read_audit(store, settings)` returns the
candidate pairs with both raw signals for the fit. This package imports neither torch nor faiss at import time."""

from .audit import AUDIT_COLUMNS, read_audit
from .corpus import InputProvider, RawInputs, StorageInputs
from .errors import DedupConfigError, DedupError, DedupInputError, DedupStale
from .run import DedupSummary, PhaseResult, current_clusters, run_dedup
from .settings import DedupSettings

__all__ = [
    "AUDIT_COLUMNS",
    "DedupConfigError",
    "DedupError",
    "DedupInputError",
    "DedupSettings",
    "DedupStale",
    "DedupSummary",
    "InputProvider",
    "PhaseResult",
    "RawInputs",
    "StorageInputs",
    "current_clusters",
    "read_audit",
    "run_dedup",
]
