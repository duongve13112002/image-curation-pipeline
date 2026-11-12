"""The separate apply script (docs/execution.md, "Apply script"; R-029, R-031, R-001): reads the current S9 manifests and
copies or moves kept files into one folder per tag, moves removed files to a quarantine root with an undo journal.
Dry run by default; the pipeline itself never moves, copies or deletes an image."""

from __future__ import annotations

from .currency import CurrentExport, S8Check, check_current
from .errors import ApplyConfigError, ApplyError, ApplyLocked, ApplyRefused
from .execute import ApplyResult, run_apply
from .naming import SafeName, safe_name
from .plan import Op, Plan, build_plan
from .settings import ApplySettings, SourceRoot
from .undo import UndoResult, run_undo

__all__ = [
    "ApplyConfigError",
    "ApplyError",
    "ApplyLocked",
    "ApplyRefused",
    "ApplyResult",
    "ApplySettings",
    "CurrentExport",
    "Op",
    "Plan",
    "S8Check",
    "SafeName",
    "SourceRoot",
    "UndoResult",
    "build_plan",
    "check_current",
    "run_apply",
    "run_undo",
    "safe_name",
]
