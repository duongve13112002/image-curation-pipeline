"""Fit of `concepts.health.{coherence_rank_fraction, min_coherence}` (experiment A1 part; docs/stages/S3-concept-scores.md).

A folder is healthy when the share of its images whose own concept ranks within `coherence_rank_fraction` of the concept
count reaches `min_coherence`. The unit is the folder of one scenario, because gold says nothing about single images in
a mixed folder (`unknown_tags`, R-007); the truth is the answer key's `mixed_folder`. Clean folders come from every
scenario (the untouched ones and the folders a scenario left whole), mixed folders from `merged_folders` and
`wrong_folder`.

Rule (R-001: a clean folder wrongly sent to review costs more than a mixed one kept): among the settings on `dev` that
keep at least `decision.recall_target` of the clean folders healthy and whose clean false-flag share (budget A, the
review a setting adds on clean data) stays within `fit.false_flag_budget.folder_health` (decision 298: its own budget,
not the doubt rate `decision.review_budget_fraction`), take the one that flags the most
mixed folders; ties go to the higher clean share, then an interior setting over a boundary one (below), then the smaller
fraction, then the smaller `min_coherence` (the more permissive gate). Budget A is vacuous while `1 - recall_target` is below the budget. The share of all folders flagged
(B) is printed beside it on every candidate but binds nothing: it prices a correct flag of a mixed folder as cost and
is set by the mixed share of the composed scenarios.

The fit refuses a boundary solution (T-HEALTHFIT, R-004): the chosen `min_coherence` is the largest candidate of its
fraction, or every candidate of that fraction keeps every clean folder healthy (hand-sorted gold never ranks a clean
image badly, so the clean constraint never bound). Status `unconfirmed`, reason `edge_value`, sentinel kept, the curve
(with both shares) in the evidence for the user to choose an operating point. No setting within the budget is
`unconfirmed` with reason `review_budget`; a setting that flags no mixed folder is not a fit (`not_run`).

The `test` split confirms by `fit.confirm` on the clean share, needs its clean false-flag share within the same review
budget (point estimate, as the near-duplicate fit) and at least one mixed folder flagged. Every number
is reported with its interval; the sample size of an interval is the number of split-group components, not the number
of folders, because the scenarios copy the same gold folders (folders that share a `split_group` are not independent).
A class below `fit.min_folders_per_class` on either split is `not_run` with the counts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .errors import FitInputError
from .intervals import interval
from .result import DEV, EPS, FITTED, TEST, UNCONFIRMED, FitResult, Metric, meets, not_run
from .settings import FitSettings

NAME = "concepts.health"
KEY_FRACTION = "concepts.health.coherence_rank_fraction"
KEY_MIN = "concepts.health.min_coherence"
# T-CANDKEYS fix 1 (R-004): this result may yield a USER'S operating point, so only its keys may be listed in
# `fit.operating_points`. Gold alone cannot identify them (a plateau, or an edge value the fit refuses, T-HEALTHFIT);
# the fit keeps the curve and the user chooses from it (decision 245). `fit/operating.py` reads this declaration.
OPERATING_POINT_KEYS: tuple[str, ...] = (KEY_FRACTION, KEY_MIN)
EDGE_VALUE = (
    "edge_value"  # protocol-bound: the reason code of a boundary solution (docs/stages/S3-concept-scores.md)
)
REVIEW_BUDGET = (
    "review_budget"  # protocol-bound: the reason code of "no setting stays within the review budget"
)


@dataclass(frozen=True)
class FolderItem:
    """One folder of one scenario: the 1-based own ranks of its images among `n_concepts` concepts, its truth and the
    split groups of its images (the unit the intervals resample)."""

    scenario_id: str
    folder: str
    split: str
    mixed: bool
    n_concepts: int
    ranks: tuple[int, ...]
    groups: tuple[str, ...]  # the answer key's `split_group` of every image of the folder; never empty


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


def _components(items: Sequence[FolderItem]) -> list[int]:
    """Per item, the id of its connected component of split groups. A folder that carries several groups joins them, so
    the copies of one gold folder over many scenarios, and a merged folder with its parts, are one independent unit."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for it in items:
        if not it.groups:
            raise FitInputError(
                f"folder {it.folder!r} of scenario {it.scenario_id} has no split group: the labelled rows come from a "
                "build that wrote no `split_group`, so the health intervals cannot tell scenario copies of one gold "
                "folder from independent folders"
            )
        first = find(it.groups[0])
        for g in it.groups[1:]:
            parent[find(g)] = first
    ids: dict[str, int] = {}
    return [ids.setdefault(find(it.groups[0]), len(ids)) for it in items]


def _group_counts(items: Sequence[FolderItem]) -> tuple[int, int]:
    """(components among the clean folders, components among the mixed folders) of one split."""
    comp = _components(items)
    clean = {c for c, it in zip(comp, items, strict=True) if not it.mixed}
    mixed = {c for c, it in zip(comp, items, strict=True) if it.mixed}
    return len(clean), len(mixed)


def _effective(k: int, n: int, groups: int) -> tuple[int, int]:
    """k of n folders restated on `groups` independent units (about the same rate on the sample size of the interval).
    The rounded count is clamped so a rate that is neither 0 nor 1 never becomes 0 or 1 (169 of 170 on 20 groups is
    19 of 20, not 20 of 20): the interval must not describe a perfect or empty rate the data does not show."""
    if n == 0:
        return 0, 0
    g = min(groups, n)
    ke = round(k * g / n)
    if 0 < k < n:
        ke = max(
            0, min(max(ke, 1), g - 1)
        )  # g - 1 is 0 for one group: a partial rate on one unit counts as no success
    return ke, g


def _metric(name: str, split: str, k: int, n: int, groups: int, method: str, confidence: float) -> Metric:
    """A folder count whose interval is taken on the number of independent groups (the rate stays k / n)."""
    ke, ne = _effective(k, n, groups)
    lo, hi = interval(ke, ne, method, confidence)
    return Metric(name, split, k, n, lo, hi)


def _confirms(k: int, n: int, groups: int, settings: FitSettings) -> bool:
    """`fit.confirm` on folder counts: a point estimate stays k / n, a lower bound uses the groups as sample size."""
    if settings.confirm != "point_estimate":
        k, n = _effective(k, n, groups)
    return meets(
        k, n, settings.recall_target, settings.confirm, settings.interval_method, settings.confidence
    )


def fit_health(items: Sequence[FolderItem], settings: FitSettings, data: Mapping[str, Any]) -> FitResult:
    split = {DEV: [i for i in items if i.split == DEV], TEST: [i for i in items if i.split == TEST]}
    n = {s: (sum(1 for i in v if not i.mixed), sum(1 for i in v if i.mixed)) for s, v in split.items()}
    groups = {s: _group_counts(v) for s, v in split.items()}
    counts = {
        "dev_clean": n[DEV][0],
        "dev_mixed": n[DEV][1],
        "test_clean": n[TEST][0],
        "test_mixed": n[TEST][1],
        "dev_clean_groups": groups[DEV][0],
        "dev_mixed_groups": groups[DEV][1],
        "test_clean_groups": groups[TEST][0],
        "test_mixed_groups": groups[TEST][1],
        "minimum_folders_per_class": settings.min_folders_per_class,
    }
    target = {
        "recall_target": settings.recall_target,
        "false_flag_budget": settings.health_false_flag_budget,
        "confirm": settings.confirm,
        "unit": "folder of one scenario; the interval sample size is the number of split-group components",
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
    budget = settings.health_false_flag_budget
    # candidate fractions: every distinct rank fraction seen on dev (the share only changes there)
    fractions = sorted({float(x) / n_c for r, n_c in dev_rf for x in r})
    rows: list[dict[str, Any]] = []
    best: tuple[tuple[float, ...], float, float, int, int, bool, bool] | None = None
    over_budget = (
        False  # a setting met the clean target and flagged a mixed folder, but not within the budget
    )
    for f in fractions:
        shares = _shares(dev_rf, f)
        candidates = sorted({float(s) for s in shares} | {0.0})
        # plateau: the clean target cannot bind at this fraction (every clean folder is healthy even at the top candidate)
        plateau = _counts(shares, dev_mixed, candidates[-1])[0] == n_clean
        for m in candidates:
            clean_ok, flagged = _counts(shares, dev_mixed, m)
            ok = meets(
                clean_ok,
                n_clean,
                settings.recall_target,
                "point_estimate",
                settings.interval_method,
                settings.confidence,
            )
            false_flag = (n_clean - clean_ok) / n_clean  # budget A: the review a setting adds on clean data
            within = false_flag <= budget + EPS
            rows.append(
                {
                    "coherence_rank_fraction": f,
                    "min_coherence": m,
                    "dev_clean_healthy": clean_ok,
                    "dev_mixed_flagged": flagged,
                    "meets_clean_target": ok,
                    "dev_clean_false_flag_share": false_flag,
                    "dev_flagged_share_all_folders": (flagged + n_clean - clean_ok) / (n_clean + n_mixed),
                    "within_review_budget": within,
                }
            )
            if not (ok and flagged > 0):
                continue
            if not within:
                over_budget = True
                continue
            edge = m >= candidates[-1]
            # equal detection and clean share: an interior setting beats a boundary one, then the smaller fraction and
            # the smaller (more permissive) min_coherence
            key = (-float(flagged), -clean_ok / n_clean, float(edge or plateau), f, m)
            if best is None or key < best[0]:
                best = (key, f, m, clean_ok, flagged, edge, plateau)
    if best is None:
        if over_budget:
            return FitResult(
                NAME,
                UNCONFIRMED,
                f"{REVIEW_BUDGET}: every setting that keeps at least {settings.recall_target} of the {n_clean} "
                f"clean dev folders healthy and flags a mixed one sends more than fit.false_flag_budget.folder_health "
                f"{budget} of the clean folders to review; the curve is in the evidence for the user to choose",
                curve=tuple(rows),
                **common,
            )
        return not_run(
            NAME,
            f"no setting keeps at least {settings.recall_target} of the {n_clean} clean dev folders healthy and "
            f"flags a mixed one ({n_mixed} mixed dev folders)",
            curve=tuple(rows),
            **common,
        )
    _, f, m, clean_ok, flagged, on_edge, plateau = best
    t_rf = _fractions(split[TEST])
    t_mixed = np.asarray([i.mixed for i in split[TEST]], dtype=bool)
    t_clean_ok, t_flagged = _counts(_shares(t_rf, f), t_mixed, m)
    method, conf = settings.interval_method, settings.confidence
    metrics = (
        _metric("clean_folders_healthy", DEV, clean_ok, n_clean, groups[DEV][0], method, conf),
        _metric("mixed_folders_flagged", DEV, flagged, n_mixed, groups[DEV][1], method, conf),
        _metric("clean_folders_healthy", TEST, t_clean_ok, n[TEST][0], groups[TEST][0], method, conf),
        _metric("mixed_folders_flagged", TEST, t_flagged, n[TEST][1], groups[TEST][1], method, conf),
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
    if on_edge or plateau:
        cases = []
        if on_edge:
            cases.append("the chosen min_coherence is the largest candidate of its fraction")
        if plateau:
            cases.append(
                "every candidate of the chosen fraction keeps every clean dev folder healthy, so the clean-recall "
                "target never bound there"
            )
        return FitResult(
            NAME,
            UNCONFIRMED,
            f"{EDGE_VALUE}: {' and '.join(cases)}; the value is a boundary of the candidate set, not a fit "
            f"(R-004); the curve with the clean false-flag share (A) and the share of all folders flagged (B) is in "
            f"the evidence for the user to choose an operating point; {detail}",
            **shared,
        )
    # the held-out split confirms both constraints the dev split chose under: clean recall and the review budget (A),
    # as the near-duplicate fit does (`dedup.py`); the budget uses the point estimate, whatever `fit.confirm` says
    t_false_flag = (n[TEST][0] - t_clean_ok) / n[TEST][0]
    recall_ok = _confirms(t_clean_ok, n[TEST][0], groups[TEST][0], settings)
    budget_ok = t_false_flag <= budget + EPS
    if not (recall_ok and budget_ok and t_flagged > 0):
        return FitResult(
            NAME,
            UNCONFIRMED,
            f"the test split does not confirm the dev setting (rule {settings.confirm}, target "
            f"{settings.recall_target}, at least one mixed folder flagged, test clean false-flag share "
            f"{t_false_flag:.4g} against fit.false_flag_budget.folder_health {budget}); {detail}",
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
