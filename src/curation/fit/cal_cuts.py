"""Cut points on calibrated probabilities (T-022b), the two rules every S6, S7 and S8 limit uses:

- a precision cut (`present_p_min`, `keyword_present_p_min`, `keyword_verification.p_min`, `vlm_present_p_min`): the loosest
  observed cut on `dev` whose precision reaches the profile's target, confirmed on `test` by `fit.confirm` (the rule of
  piece 2's `soft.search_cut`, with this piece's settings);
- a recall cut (`absent_p_max`, `absent_proto_cos_max`, `vlm_absent_p_max`, `candidate_p_min`): the extreme observed cut on
  `dev` that still lets `decision.recall_target` of the present items through (R-001), confirmed on `test` the same way.

Pure functions of (value, is present) points; the fits add the data and the evidence words.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .cal_settings import CalSettings
from .result import DEV, EPS, FITTED, TEST, UNCONFIRMED, FitResult, Metric, meets, metric, not_run
from .soft import at_cut, cut_curve, loosest_cut

Point = tuple[float, bool]


def small_reason(dev: Sequence[Point], test: Sequence[Point], s: CalSettings, what: str) -> str | None:
    """Why the classes are too small for a fit of `what`, or None: both classes of both splits need the minimum."""
    for name, pts in ((DEV, dev), (TEST, test)):
        pos = sum(1 for p in pts if p[1])
        neg = len(pts) - pos
        if pos < s.min_items_per_class or neg < s.min_items_per_class:
            return (
                f"{what}, {name}: {pos} present and {neg} absent labelled pairs, minimum "
                f"ground_truth.min_items_per_class {s.min_items_per_class} for each class"
            )
    return None


def precision_cut(
    name: str,
    key: str,
    dev: Sequence[Point],
    test: Sequence[Point],
    target: float,
    s: CalSettings,
    *,
    what: str,
    extra_values: Mapping[str, Any] | None = None,
    notes: Sequence[str] = (),
) -> FitResult:
    """`key` = the loosest dev cut with precision >= `target`, confirmed on test; else the sentinel stays."""
    target_info = {
        "precision_min": target,
        "confirm": s.confirm,
        "min_items_per_class": s.min_items_per_class,
    }
    small = small_reason(dev, test, s, what)
    if small is not None:
        return not_run(name, small, target=target_info, notes=tuple(notes))
    rows = cut_curve(dev)
    chosen = loosest_cut(rows, target)
    curve = tuple(
        {
            "cut": r.cut,
            "dev_flagged": r.flagged,
            "dev_positive": r.positives,
            "test_flagged": at_cut(test, r.cut)[0],
            "test_positive": at_cut(test, r.cut)[1],
        }
        for r in rows
    )
    if chosen is None:
        return not_run(
            name,
            f"no observed cut reaches precision {target} on dev for {what}",
            target=target_info,
            curve=curve,
            notes=tuple(notes),
        )
    flagged, positive = at_cut(test, chosen.cut)
    metrics = (
        metric(f"{what}_precision", DEV, chosen.positives, chosen.flagged, s.interval_method, s.confidence),
        metric(f"{what}_precision", TEST, positive, flagged, s.interval_method, s.confidence),
    )
    ok = meets(positive, flagged, target, s.confirm, s.interval_method, s.confidence)
    values = {key: chosen.cut, **(extra_values or {})}
    if not ok:
        return FitResult(
            name,
            UNCONFIRMED,
            f"cut {chosen.cut:.6g} reaches precision {target} on dev ({chosen.positives}/{chosen.flagged}) but not on "
            f"test ({positive}/{flagged}) by the `{s.confirm}` rule",
            target=target_info,
            metrics=metrics,
            curve=curve,
            notes=tuple(notes),
        )
    return FitResult(
        name,
        FITTED,
        f"loosest dev cut with precision >= {target}, confirmed on test ({positive}/{flagged})",
        values=values,
        target=target_info,
        metrics=metrics,
        curve=curve,
        notes=tuple(notes),
    )


@dataclass(frozen=True)
class RecallCut:
    value: float
    dev_kept: tuple[int, int]  # (positives past the cut on the safe side, positives)
    test_kept: tuple[int, int]
    confirmed: bool
    curve: tuple[dict[str, Any], ...]
    reason: str  # why there is no cut, else ""


def recall_cut(
    dev: Sequence[Point],
    test: Sequence[Point],
    *,
    below: bool,
    s: CalSettings,
    limit: float | None = None,
    target: float | None = None,
) -> RecallCut:
    """The extreme observed dev cut that still lets `decision.recall_target` of the present items through (`target`, when
    given, replaces it: `router.candidate_recall_target` for `candidate_p_min`, T-CANDKEYS).

    `below=True` is an *absent* limit: an item with value <= cut is called absent, so the present items at or below the cut
    are the losses; the highest cut that loses at most `1 - recall_target` of them. `below=False` is a *candidate* limit: an
    item with value >= cut is asked, the highest cut that keeps at least `recall_target` of the present items.

    `limit` (an absent limit only) keeps the cut strictly below another limit, the band's `present` edge: any lower cut loses
    no more present items, so the cap never breaks the recall guard, and the two bands cannot overlap."""
    pos = sorted(v for v, label in dev if label)
    if not pos:
        return RecallCut(math.nan, (0, 0), (0, 0), False, (), "no present item on dev")

    def lost(points: Sequence[Point], cut: float) -> int:
        return sum(1 for v, label in points if label and (v <= cut if below else v < cut))

    def kept(points: Sequence[Point], cut: float) -> tuple[int, int]:
        n = sum(1 for _, label in points if label)
        return n - lost(points, cut), n

    candidates = sorted({v for v, _ in dev if limit is None or v < limit})
    if not candidates:
        return RecallCut(
            math.nan, (0, 0), (0, 0), False, (), f"no observed dev value below the limit {limit}"
        )
    goal = s.recall_target if target is None else target
    allowed = math.floor((1 - goal) * len(pos) + EPS)
    ok = [c for c in candidates if lost(dev, c) <= allowed]
    if below:
        if not ok:
            return RecallCut(
                math.nan, (0, 0), (0, 0), False, (), "every observed cut loses too many present items"
            )
        cut = max(ok)
    else:
        # the highest cut with at most `allowed` present items under it (v < cut): the (allowed + 1)-th lowest present value
        cut = pos[allowed]
        if cut not in candidates:  # pos values are dev values, so this holds; kept explicit for the reader
            return RecallCut(math.nan, (0, 0), (0, 0), False, (), "no observed cut")
    curve = tuple(
        {
            "cut": c,
            "dev_present_lost": lost(dev, c),
            "dev_absent_past": sum(1 for v, label in dev if not label and (v <= c if below else v >= c)),
            "test_present_lost": lost(test, c),
            "test_absent_past": sum(1 for v, label in test if not label and (v <= c if below else v >= c)),
        }
        for c in candidates
    )
    dev_k, test_k = kept(dev, cut), kept(test, cut)
    confirmed = meets(test_k[0], test_k[1], goal, s.confirm, s.interval_method, s.confidence)
    return RecallCut(cut, dev_k, test_k, confirmed, curve, "")


def recall_result(
    name: str,
    values: Mapping[str, Any],
    cut: RecallCut,
    dev: Sequence[Point],
    test: Sequence[Point],
    s: CalSettings,
    *,
    what: str,
    below: bool,
    notes: Sequence[str] = (),
    recall: float | None = None,
    recall_key: str = "decision.recall_target",
) -> FitResult:
    """A `FitResult` of a recall cut with its metrics: present items kept (recall) and absent items past the cut (the
    benefit, what the limit saves) on both splits, each with its interval. `recall` / `recall_key` name a target other than
    `decision.recall_target` (the one the cut was made with) so the report says which profile key set it."""
    goal = s.recall_target if recall is None else recall
    target = {
        "recall_target": goal,
        "confirm": s.confirm,
        "min_items_per_class": s.min_items_per_class,
    }
    if (
        recall is not None
    ):  # only a result with its own target names the key, so the others keep their report bytes
        target["recall_target_key"] = recall_key
    if cut.reason:
        return not_run(name, f"{what}: {cut.reason}", target=target, notes=tuple(notes))

    def benefit(points: Sequence[Point], split: str) -> Metric:
        neg = [v for v, label in points if not label]
        past = sum(1 for v in neg if (v <= cut.value if below else v >= cut.value))
        return metric(f"{what}_absent_past_cut", split, past, len(neg), s.interval_method, s.confidence)

    metrics = (
        metric(f"{what}_recall", DEV, cut.dev_kept[0], cut.dev_kept[1], s.interval_method, s.confidence),
        metric(f"{what}_recall", TEST, cut.test_kept[0], cut.test_kept[1], s.interval_method, s.confidence),
        benefit(dev, DEV),
        benefit(test, TEST),
    )
    if not cut.confirmed:
        return FitResult(
            name,
            UNCONFIRMED,
            f"cut {cut.value:.6g} keeps recall >= {goal} on dev but not on test "
            f"({cut.test_kept[0]}/{cut.test_kept[1]}) by the `{s.confirm}` rule",
            target=target,
            metrics=metrics,
            curve=cut.curve,
            notes=tuple(notes),
        )
    return FitResult(
        name,
        FITTED,
        f"extreme dev cut that keeps recall >= {goal}, confirmed on test "
        f"({cut.test_kept[0]}/{cut.test_kept[1]})",
        values=values,
        target=target,
        metrics=metrics,
        curve=cut.curve,
        notes=tuple(notes),
    )
