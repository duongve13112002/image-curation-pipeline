"""Experiment A4 (T-020a): main embedding bake-off on the gold scenarios. Stored image and text vectors in, intervals and a
verdict out; no model is loaded here (docs/stages/G-ground-truth.md for the answer key, docs/note/N153 for the statistics)."""

from __future__ import annotations

from .compare import CompareError, KeyRow, compare, load_key, verdict
from .retrieval import concept_scores, hits, keyword_ranks, ranks_of
from .settings import BakeoffConfigError, BakeoffSettings, QueryForm
from .snapshot import Arm, SnapshotError, load_arm, save_arm
from .stats import interval, paired_group_bootstrap

__all__ = [
    "Arm",
    "BakeoffConfigError",
    "BakeoffSettings",
    "CompareError",
    "KeyRow",
    "QueryForm",
    "SnapshotError",
    "compare",
    "concept_scores",
    "hits",
    "interval",
    "keyword_ranks",
    "load_arm",
    "load_key",
    "paired_group_bootstrap",
    "ranks_of",
    "save_arm",
    "verdict",
]
