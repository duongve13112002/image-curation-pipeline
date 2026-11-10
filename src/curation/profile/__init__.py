"""Profile schema and loader (T-005): the only way a stage reads its settings.

`load_profile(path, project_root=..., mode=...)` returns one immutable `Config` or raises `ProfileError`
listing every problem. Contract: contracts/README.md#profile-contract; run modes: docs/execution.md.
"""

from .config import Config, FrozenDict, SentinelUse, SourceFile, canonical_bytes, thaw
from .load import load_profile
from .problems import Problem, ProfileError
from .reads import MODES, READ_RULES, ReadRule
from .sentinels import SENTINEL_NAMES, Sentinel

__all__ = [
    "MODES",
    "READ_RULES",
    "SENTINEL_NAMES",
    "Config",
    "FrozenDict",
    "Problem",
    "ProfileError",
    "ReadRule",
    "Sentinel",
    "SentinelUse",
    "SourceFile",
    "canonical_bytes",
    "load_profile",
    "thaw",
]
