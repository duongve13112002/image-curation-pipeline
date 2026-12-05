"""T-032 profile fragments of the per-folder probe for hand-built settings dicts (test-only values, never fitted ones).
The examples ship the probe disabled with every cut at `fit_from_gt`, so S6 and S8 behave as before T-032 by default."""

from __future__ import annotations

from typing import Any

from curation.profile.sentinels import Sentinel


def probe_values(*, enabled: bool = False, **overrides: Any) -> dict[str, Any]:
    """`concepts.probe` with test values."""
    return {
        "enabled": enabled,
        "compute": "cpu",
        "cpu_processes": 1,
        "population_cache_max_bytes": 1000000,
        "precision": "float64",
        "folds": 3,
        "min_positives": 1,
        "negatives_per_concept": 8,
        "l2": 0.05,
        "max_iter": 5000,
        "tolerance": 1e-7,
        "seed": 0,
        "concept_block": 2,
        "calibrator_artifact": "probe_calibrator.json",
        "hard_negatives": {"count": 0, "neighbors": 2},  # T-032X: off (inert)
    } | overrides


def router_probe_values() -> dict[str, Any]:
    """`router.probe` with both cuts of both health classes at the sentinel (use A inert) and today's S7 order."""
    fg = Sentinel("fit_from_gt")
    return {
        "absent": {c: {"p_own_max": fg, "p_probe_max": fg} for c in ("healthy", "unhealthy")},
        "priority": "p_own",
    }


def decision_probe_values() -> dict[str, Any]:
    """`decision.probe` with every cut at the sentinel (uses B and C inert)."""
    fg = Sentinel("fit_from_gt")
    return {k: {"healthy": fg, "unhealthy": fg} for k in ("doubt_p_max", "confirm_p_min")}
