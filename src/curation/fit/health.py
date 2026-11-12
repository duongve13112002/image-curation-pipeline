"""Fit of `concepts.health.{coherence_rank_fraction, min_coherence}` (experiment A1 part; docs/stages/S3-concept-scores.md).

A folder is healthy when the share of its images whose own concept ranks within `coherence_rank_fraction` of the concept
count reaches `min_coherence`. The unit is the folder of one scenario, because gold says nothing about single images in
a mixed folder (`unknown_tags`, R-007); the truth is the answer key's `mixed_folder`. Clean folders come from every
scenario (the untouched ones and the folders a scenario left whole), mixed folders from `merged_folders` and
`wrong_folder`.

Rule (R-001: a clean folder wrongly sent to review costs more than a mixed one kept): among the settings on `dev` that
keep at least `decision.recall_target` of the clean folders healthy, take the one that flags the most mixed folders;
ties go to the higher clean share, then the smaller fraction, then the larger `min_coherence`. A setting that flags no
mixed folder is not a fit (`not_run`). The `test` split confirms by `fit.confirm` on the clean share and needs at least
one mixed folder flagged. Every number is reported with its interval; a class below `fit.min_folders_per_class` on
either split is `not_run` with the counts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .result import DEV, FITTED, TEST, UNCONFIRMED, FitResult, meets, metric, not_run
from .settings import FitSettings

NAME = "concepts.health"
KEY_FRACTION = "concepts.health.coherence_rank_fraction"
KEY_MIN = "concepts.health.min_coherence"


@dataclass(frozen=True)
class FolderItem:
    """One folder of one scenario: the 1-based own ranks of its images among `n_concepts` concepts and its truth."""

    scenario_id: str
    folder: str
    split: str
    mixed: bool
    n_concepts: int
    ranks: tuple[int, ...]


def _fractions(items: Sequence[FolderItem]) -> list[tuple[np.ndarray, int]]:
    return [(np.asarray(it.ranks, dtype=np.float64), it.n_concepts) for it in items]


def _shares(folders: list[tuple[np.ndarray, int]], fraction: float) -> np.ndarray:
    """Per folder: the share of images ranked within `fraction` of the concept count (0 for an empty folder). The test
    is `rank <= fraction * n_concepts`, the one S3 applies (`concepts/health.py`), so a fitted value reproduces here."""
    out = np.zeros(len(folders))
    for i, (ranks, n_concepts) in enumerate(folders):
        if len(ranks):
            out[i] = float(np.count_nonzero(ranks <= fraction * n_concepts)) / len(ranks)
    return out


def _counts(shares: np.ndarray, mixed: np.ndarray, min_coherence: float) -> tuple[int, int]:
    """(clean folders that stay healthy, mixed folders flagged unhealthy)."""
    healthy = shares >= min_coherence
    return int(np.count_nonzero(healthy & ~mixed)), int(np.count_nonzero(~healthy & mixed))


def fit_health(items: Sequence[FolderItem], settings: FitSettings, data: Mapping[str, Any]) -> FitResult:
    split = {DEV: [i for i in items if i.split == DEV], TEST: [i for i in items if i.split == TEST]}
    n = {s: (sum(1 for i in v if not i.mixed), sum(1 for i in v if i.mixed)) for s, v in split.items()}
    counts = {
        "dev_clean": n[DEV][0],
        "dev_mixed": n[DEV][1],
        "test_clean": n[TEST][0],
        "test_mixed": n[TEST][1],
        "minimum_folders_per_class": settings.min_folders_per_class,
    }
    target = {
        "recall_target": settings.recall_target,
        "confirm": settings.confirm,
        "unit": "folder of one scenario",
    }
    common: dict[str, Any] = {"target": target, "counts": counts, "data": data}
    short = [f"{s} {kind} {c}" for s in (DEV, TEST) for kind, c in zip(("clean", "mixed"), n[s], strict=True)]
    if min(n[DEV] + n[TEST]) < settings.min_folders_per_class:
        return not_run(
            NAME,
            f"too few folders per class: {', '.join(short)}; minimum fit.min_folders_per_class "
            f"{settings.min_folders_per_class}",
            **common,
        )
    dev_rf = _fractions(split[DEV])
    dev_mixed = np.asarray([i.mixed for i in split[DEV]], dtype=bool)
    n_clean, n_mixed = n[DEV]
    # candidate fractions: every distinct rank fraction seen on dev (the share only changes there)
    fractions = sorted({float(x) / n_c for r, n_c in dev_rf for x in r})
    rows: list[dict[str, Any]] = []
    best: tuple[tuple[float, ...], float, float, int, int] | None = None
    for f in fractions:
        shares = _shares(dev_rf, f)
        for m in sorted({float(s) for s in shares} | {0.0}):
            clean_ok, flagged = _counts(shares, dev_mixed, m)
            ok = meets(
                clean_ok,
                n_clean,
                settings.recall_target,
                "point_estimate",
                settings.interval_method,
                settings.confidence,
            )
            rows.append(
                {
                    "coherence_rank_fraction": f,
                    "min_coherence": m,
                    "dev_clean_healthy": clean_ok,
                    "dev_mixed_flagged": flagged,
                    "meets_clean_target": ok,
                }
            )
            if ok and flagged > 0:
                key = (-float(flagged), -clean_ok / n_clean, f, -m)
                if best is None or key < best[0]:
                    best = (key, f, m, clean_ok, flagged)
    if best is None:
        return not_run(
            NAME,
            f"no setting keeps at least {settings.recall_target} of the {n_clean} clean dev folders healthy and "
            f"flags a mixed one ({n_mixed} mixed dev folders)",
            curve=tuple(rows),
            **common,
        )
    _, f, m, clean_ok, flagged = best
    t_rf = _fractions(split[TEST])
    t_mixed = np.asarray([i.mixed for i in split[TEST]], dtype=bool)
    t_clean_ok, t_flagged = _counts(_shares(t_rf, f), t_mixed, m)
    method, conf = settings.interval_method, settings.confidence
    metrics = (
        metric("clean_folders_healthy", DEV, clean_ok, n_clean, method, conf),
        metric("mixed_folders_flagged", DEV, flagged, n_mixed, method, conf),
        metric("clean_folders_healthy", TEST, t_clean_ok, n[TEST][0], method, conf),
        metric("mixed_folders_flagged", TEST, t_flagged, n[TEST][1], method, conf),
    )
    confirmed = (
        meets(t_clean_ok, n[TEST][0], settings.recall_target, settings.confirm, method, conf)
        and t_flagged > 0
    )
    detail = (
        f"coherence_rank_fraction {f:.6g}, min_coherence {m:.6g}: dev clean healthy {clean_ok}/{n_clean}, "
        f"mixed flagged {flagged}/{n_mixed}; test clean healthy {t_clean_ok}/{n[TEST][0]}, "
        f"mixed flagged {t_flagged}/{n[TEST][1]}"
    )
    shared: dict[str, Any] = {
        "target": target,
        "counts": counts,
        "data": data,
        "metrics": metrics,
        "curve": tuple(rows),
    }
    if not confirmed:
        return FitResult(
            NAME,
            UNCONFIRMED,
            f"the test split does not confirm the dev setting (rule {settings.confirm}, target "
            f"{settings.recall_target}, at least one mixed folder flagged); {detail}",
            **shared,
        )
    return FitResult(
        NAME,
        FITTED,
        detail,
        values={KEY_FRACTION: f, KEY_MIN: m},
        notes=("folders are few: read the intervals before trusting the value outside the dev machine",),
        **shared,
    )
