"""Fits that need the teacher's silver labels: `filters.blur.threshold`, `filters.compression.threshold`,
`filters.watermark.{slight_min, medium_min, obvious_min}`, `filters.nsfw.level_map` and
`filters.nsfw.nudenet_cuts.{suggestive, explicit}` (T-022a piece 2; R-004, R-007, R-001).

One rule for every cut: the loosest cut on `dev` whose precision against the teacher's positive class reaches the profile's
target (`fit.precision_min.<flag>`), confirmed on `test` by `fit.confirm`. A cut is a score (`score >= cut` flags), except
for `blur` and `compression`, whose profile value is a SHARE of the run's own scores (S5 `lowest_fraction`): there the rule
picks the share. The class sizes must reach `ground_truth.min_items_per_class` on both splits or the fit is `not_run`.

Images with no accepted silver label for the field (the two answer orders differed, the answer was invalid or refused) are
never negatives: they stay out of the precision and are counted (R-001, R-007). A flag whose profile action is `reject` is
also refused when it would flag more than `1 - decision.recall_target` of the gold images asked (every candidate is a gold
image). A level or label that cannot be fitted keeps its sentinel or maps to `review`, with the reason.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import Any

from .held_pairs import HeldCuts, nudenet_refusal
from .result import DEV, EPS, FITTED, TEST, UNCONFIRMED, FitResult, Metric, meets, metric, not_run
from .soft_settings import SoftSettings

# protocol-bound: `teacher_label.v0` values ordered from none upward
WATERMARK_ORDER = ("none", "slight", "medium", "obvious")
WATERMARK_LEVELS = (
    ("watermark_slight", "slight_min", 1),
    ("watermark_medium", "medium_min", 2),
    ("watermark_obvious", "obvious_min", 3),
)
STRENGTH_SUFFIX = (
    ".strength"  # protocol-bound: `labels["<field>.strength"]` holds the op JSON of a constructed positive
)
NSFW_FIELD = "nsfw_level"
EXPLICIT = "nsfw_explicit"  # protocol-bound: flag names of contracts/README.md#enums
SUGGESTIVE = "nsfw_suggestive"
NONE_CLASS = "none"
REVIEW = "review"


@dataclass(frozen=True)
class SoftImage:
    """One asked gold image after the join: its split, the finite scores it has, the NSFW model's label and the silver
    values the teacher gave (only fields whose two answer orders agreed)."""

    split: str
    content_id: str
    values: Mapping[
        str, float
    ]  # score signal (lap_fixed, iqa, bytes_per_pixel, watermark_p, nudenet_*) -> value
    nsfw_label: str | None
    labels: Mapping[str, str]  # silver field -> value
    nsfw_p: tuple[float, ...] | None = (
        None  # the NSFW model's probabilities, in the order of `SoftData.nsfw_labels`
    )


@dataclass(frozen=True)
class SoftData:
    images: tuple[SoftImage, ...]
    nsfw_labels: tuple[str, ...] | None  # the labels the NSFW model stores, None while it wrote no scores
    counts: Mapping[str, Any]  # what the join dropped, by reason


def image_digest(image: SoftImage, with_probabilities: bool = False) -> dict[str, Any]:
    """The image as hashed into a fit shard. `nsfw_p` is left out unless a fit reads it (the safe-probability cut,
    T-NSFWFIT2), so the shard hash of every other fit is the one it had before the field existed."""
    row = asdict(image)
    if not with_probabilities:
        del row["nsfw_p"]
    return row


def on(images: Sequence[SoftImage], split: str) -> list[SoftImage]:
    return [i for i in images if i.split == split]


# ---- cut search --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CutRow:
    cut: float
    flagged: int  # labelled images with score >= cut
    positives: int  # of them, the positive class


def cut_curve(points: Sequence[tuple[float, bool]]) -> list[CutRow]:
    """Every observed score as a cut, loosest (lowest) first: how many labelled images it flags and how many are positive."""
    ordered = sorted(points, key=lambda p: -p[0])
    rows: list[CutRow] = []
    flagged = positives = 0
    i = 0
    while i < len(ordered):
        value = ordered[i][0]
        while i < len(ordered) and ordered[i][0] == value:
            flagged += 1
            positives += ordered[i][1]
            i += 1
        rows.append(CutRow(value, flagged, positives))
    rows.reverse()
    return rows


def at_cut(points: Sequence[tuple[float, bool]], cut: float) -> tuple[int, int]:
    """(flagged, positive) of the labelled images with score >= cut."""
    hit = [p for p in points if p[0] >= cut]
    return len(hit), sum(1 for p in hit if p[1])


def reaches(positives: int, flagged: int, target: float) -> bool:
    return flagged > 0 and positives / flagged >= target - EPS


def loosest_cut(curve: Sequence[CutRow], target: float) -> CutRow | None:
    """The lowest observed cut whose precision reaches `target`; None when no cut does."""
    for row in curve:
        if reaches(row.positives, row.flagged, target):
            return row
    return None


@dataclass(frozen=True)
class CutOutcome:
    dev: CutRow | None
    test_flagged: int
    test_positive: int
    confirmed: bool
    curve: tuple[dict[str, Any], ...]


def search_cut(
    dev: Sequence[tuple[float, bool]],
    test: Sequence[tuple[float, bool]],
    target: float,
    settings: SoftSettings,
) -> CutOutcome:
    """Fit on `dev`, confirm on `test`; the curve lists every dev cut with its test counts."""
    curve_rows = cut_curve(dev)
    chosen = loosest_cut(curve_rows, target)
    table = tuple(
        {
            "cut": r.cut,
            "dev_flagged": r.flagged,
            "dev_positive": r.positives,
            "dev_precision": r.positives / r.flagged,
            "test_flagged": at_cut(test, r.cut)[0],
            "test_positive": at_cut(test, r.cut)[1],
        }
        for r in curve_rows
    )
    if chosen is None:
        return CutOutcome(None, 0, 0, False, table)
    flagged, positive = at_cut(test, chosen.cut)
    ok = meets(positive, flagged, target, settings.confirm, settings.interval_method, settings.confidence)
    return CutOutcome(chosen, flagged, positive, ok, table)


def class_sizes(points: Sequence[tuple[float, bool]]) -> tuple[int, int]:
    """(positives, negatives) of the labelled points."""
    positive = sum(1 for p in points if p[1])
    return positive, len(points) - positive


def too_small(
    dev: Sequence[tuple[float, bool]], test: Sequence[tuple[float, bool]], settings: SoftSettings
) -> str | None:
    """Why the classes are too small for a fit, or None. Both classes of both splits need the minimum."""
    for name, pts in ((DEV, dev), (TEST, test)):
        pos, neg = class_sizes(pts)
        if pos < settings.min_items_per_class or neg < settings.min_items_per_class:
            return (
                f"{name}: {pos} positive and {neg} negative labelled images, "
                f"minimum ground_truth.min_items_per_class {settings.min_items_per_class} for each class"
            )
    return None


def gold_guard(flagged: int, total: int, flag: str, settings: SoftSettings, split: str = "") -> str | None:
    """R-001 for a flag whose action is `reject`: refuse a cut that flags more than `1 - decision.recall_target` of the
    gold images asked. Other actions only report the share. `flagged` and `total` must count the same population (the
    images of one split that the consumer would flag, over the images of that split it looks at)."""
    if not settings.rejects(flag) or total == 0:
        return None
    if flagged / total > 1 - settings.recall_target + EPS:
        where = f"{split} " if split else ""
        return (
            f"{flag} has the action reject and the cut flags {flagged} of {total} {where}gold images "
            f"({flagged / total:.4f}), above 1 - decision.recall_target {1 - settings.recall_target:.4f} (R-001)"
        )
    return None


def split_guard(flag: str, shares: Mapping[str, tuple[int, int]], settings: SoftSettings) -> str | None:
    """`gold_guard` on each split with that split's own (flagged, total): a flag emitted on the test images is judged by
    the test images too, never by a dev-only numerator over both splits."""
    for split in (DEV, TEST):
        flagged, total = shares[split]
        refused = gold_guard(flagged, total, flag, settings, split)
        if refused:
            return refused
    return None


def _points(
    images: Sequence[SoftImage], signal: str, positive: Sequence[str], field_name: str
) -> list[tuple[float, bool]]:
    """(score, is positive) of the images that have the signal and an accepted silver value for the field."""
    out: list[tuple[float, bool]] = []
    for i in images:
        value = i.labels.get(field_name)
        score = i.values.get(signal)
        if value is not None and score is not None:
            out.append((score, value in positive))
    return out


def _metrics(
    flag: str, flagged_dev: int, pos_dev: int, flagged_test: int, pos_test: int, s: SoftSettings
) -> tuple[Metric, ...]:
    return (
        metric(f"{flag}_precision", DEV, pos_dev, flagged_dev, s.interval_method, s.confidence),
        metric(f"{flag}_precision", TEST, pos_test, flagged_test, s.interval_method, s.confidence),
    )


def _target_dict(s: SoftSettings, flags: Sequence[str]) -> dict[str, Any]:
    return {
        "precision_min": {f: s.precision_min[f] for f in flags},
        "actions": {f: s.actions[f] for f in flags},
        "recall_target": s.recall_target,
        "confirm": s.confirm,
        "minimum_items_per_class": s.min_items_per_class,
    }


# ---- share search (blur, compression) ----------------------------------------------------------------------------
def entry_indices(columns: Sequence[Sequence[float]]) -> list[int]:
    """For each image the smallest `k` such that S5's `lowest_fraction` with a floor(share * n) of `k` flags it in every
    column: the largest, over the columns, of how many values are at or below its value. An image is flagged by share
    `s` exactly when its entry index is at most floor(s * n) (ties never enter early, recall first)."""
    n = len(columns[0])
    ranked = [sorted(col) for col in columns]
    return [max(bisect_right(ranked[j], columns[j][i]) for j in range(len(columns))) for i in range(n)]


def share_floor(share: float, n: int) -> int:
    """`floor(share * n)` computed exactly on the float's value, as S5 does."""
    return math.floor(Fraction(share) * n)


def share_for(k: int, n: int) -> float:
    """The smallest float share in (0, 1) with `floor(share * n) == k` (1 <= k <= n - 1), so S5 flags the first `k` ranks."""
    share = k / n
    while share_floor(share, n) < k:
        share = math.nextafter(share, 1.0)
    return share


@dataclass(frozen=True)
class ShareRow:
    k: int
    flagged: int  # images of the population flagged (labelled or not)
    labelled: int
    positives: int


def share_curve(entries: Sequence[int], positive: Sequence[bool | None]) -> list[ShareRow]:
    """For each distinct entry index `k` in 1 .. n - 1 the flagged set `{entry <= k}`; `positive[i]` is None for an image
    with no accepted label (flagged, never a negative)."""
    n = len(entries)
    order = sorted(range(n), key=lambda i: entries[i])
    rows: list[ShareRow] = []
    flagged = labelled = positives = 0
    i = 0
    while i < n:
        k = entries[order[i]]
        while i < n and entries[order[i]] == k:
            flagged += 1
            label = positive[order[i]]
            if label is not None:
                labelled += 1
                positives += label
            i += 1
        if 1 <= k <= n - 1:
            rows.append(ShareRow(k, flagged, labelled, positives))
    return rows


def flagged_at(entries: Sequence[int], share: float) -> int:
    k = share_floor(share, len(entries))
    return sum(1 for e in entries if e <= k)


def _fit_share(
    name: str,
    flag: str,
    key: str,
    signals: Sequence[str],
    field_name: str,
    settings: SoftSettings,
    data: SoftData,
    info: Mapping[str, Any],
) -> FitResult:
    target = _target_dict(settings, (flag,))
    common: dict[str, Any] = {"target": target, "data": info}
    filter_name = "blur" if flag == "blur" else "compression"
    if not settings.enabled[filter_name]:
        return not_run(name, f"filters.{filter_name}.enabled is false: nothing to fit", **common)
    positive = settings.positive_levels[filter_name]
    sides: dict[str, tuple[list[int], list[bool | None], int]] = {}
    population: dict[str, int] = {}
    for split in (DEV, TEST):
        imgs = [i for i in on(data.images, split) if all(s in i.values for s in signals)]
        population[split] = len(imgs)
        sides[split] = (
            entry_indices([[i.values[s] for i in imgs] for s in signals]) if imgs else [],
            [None if i.labels.get(field_name) is None else i.labels[field_name] in positive for i in imgs],
            len(on(data.images, split)) - len(imgs),
        )
    counts: dict[str, Any] = {
        "population": population,
        "without_signal": {s: sides[s][2] for s in sides},
        "labelled": {s: sum(1 for v in sides[s][1] if v is not None) for s in sides},
        "positive_levels": list(positive),
    }
    if not population[DEV] or not population[TEST]:
        return not_run(
            name,
            f"no asked image has every signal {list(signals)}: dev {population[DEV]}, test {population[TEST]}",
            counts=counts,
            **common,
        )
    lab = {s: [v for v in sides[s][1] if v is not None] for s in sides}
    for s in (DEV, TEST):
        pos = sum(lab[s])
        neg = len(lab[s]) - pos
        if pos < settings.min_items_per_class or neg < settings.min_items_per_class:
            return not_run(
                name,
                f"{s}: {pos} positive ({'+'.join(positive)}) and {neg} other labelled images, minimum "
                f"ground_truth.min_items_per_class {settings.min_items_per_class} for each class",
                counts=counts,
                **common,
            )
    dev_entries, dev_pos, _ = sides[DEV]
    test_entries, test_pos, _ = sides[TEST]
    curve_rows = share_curve(dev_entries, dev_pos)
    n_dev, n_test = len(dev_entries), len(test_entries)
    table = tuple(
        {
            "share": share_for(r.k, n_dev),
            "k": r.k,
            "dev_flagged": r.flagged,
            "dev_labelled": r.labelled,
            "dev_positive": r.positives,
            "dev_precision": None if not r.labelled else r.positives / r.labelled,
        }
        for r in curve_rows
    )
    chosen = next(
        (r for r in reversed(curve_rows) if reaches(r.positives, r.labelled, settings.precision_min[flag])),
        None,
    )
    if chosen is None:
        return not_run(
            name,
            f"no share reaches precision {settings.precision_min[flag]} (fit.precision_min.{flag}) on dev",
            counts=counts,
            curve=table,
            **common,
        )
    share = share_for(chosen.k, n_dev)
    test_k = share_floor(share, n_test)
    t_flag = sum(1 for e in test_entries if e <= test_k)
    t_lab = sum(1 for e, p in zip(test_entries, test_pos, strict=True) if e <= test_k and p is not None)
    t_pos = sum(1 for e, p in zip(test_entries, test_pos, strict=True) if e <= test_k and p)
    metrics = _metrics(flag, chosen.labelled, chosen.positives, t_lab, t_pos, settings)
    counts["flagged"] = {DEV: chosen.flagged, TEST: t_flag}
    counts["flagged_share_of_population"] = {DEV: chosen.flagged / n_dev, TEST: t_flag / n_test}
    notes = (
        "the value is a SHARE of the run's own scores, not a score cut: it transfers to a crawl only if that crawl's share "
        "of this defect resembles the fit sample's (S5 `lowest_fraction`)",
        f"population: asked gold images that have every signal {list(signals)}; images without an accepted silver label "
        f"count as flagged or not but never as negatives ({counts['labelled']} labelled)",
    )
    refused = split_guard(flag, {DEV: (chosen.flagged, n_dev), TEST: (t_flag, n_test)}, settings)
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "curve": table, "notes": notes}
    if refused:
        return not_run(name, refused, **shared)
    detail = (
        f"share {share:.6g} (the first {chosen.k} of {n_dev} dev ranks): dev precision {chosen.positives}/{chosen.labelled}, "
        f"test precision {t_pos}/{t_lab}"
    )
    if not meets(
        t_pos,
        t_lab,
        settings.precision_min[flag],
        settings.confirm,
        settings.interval_method,
        settings.confidence,
    ):
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {detail}; rule {settings.confirm}, target {settings.precision_min[flag]}",
            **shared,
        )
    return FitResult(
        name, FITTED, f"loosest share on dev that reaches the target; {detail}", values={key: share}, **shared
    )


def fit_blur(settings: SoftSettings, data: SoftData, info: Mapping[str, Any]) -> FitResult:
    return _fit_share(
        "soft.blur", "blur", "filters.blur.threshold", settings.blur_signals, "blur", settings, data, info
    )


def fit_compression(settings: SoftSettings, data: SoftData, info: Mapping[str, Any]) -> FitResult:
    return _fit_share(
        "soft.compression",
        "compression",
        "filters.compression.threshold",
        ("bytes_per_pixel",),
        "compression",
        settings,
        data,
        info,
    )


# ---- watermark ---------------------------------------------------------------------------------------------------
def _level_curve(curves: Mapping[str, tuple[dict[str, Any], ...]]) -> tuple[dict[str, Any], ...]:
    """The dev curves of the levels fitted so far, slight first (each is the curve of that level's own band)."""
    return tuple({"level": f, **row} for f, _, _ in WATERMARK_LEVELS if f in curves for row in curves[f])


def fit_watermark(settings: SoftSettings, data: SoftData, info: Mapping[str, Any]) -> FitResult:
    name = "soft.watermark"
    flags = [f for f, _, _ in WATERMARK_LEVELS]
    common: dict[str, Any] = {"target": _target_dict(settings, flags), "data": info}
    if not settings.enabled["watermark"]:
        return not_run(name, "filters.watermark.enabled is false: nothing to fit", **common)
    scored = [i for i in data.images if "watermark_p" in i.values]
    if not scored:
        return not_run(
            name, "no asked image has a `watermark_p` score (gpu_pass.heads.watermark_p)", **common
        )
    rank = {level: n for n, level in enumerate(WATERMARK_ORDER)}
    counts: dict[str, Any] = {"scored": {s: len(on(scored, s)) for s in (DEV, TEST)}, "levels": {}}
    outcomes: dict[str, CutOutcome] = {}
    curves: dict[str, tuple[dict[str, Any], ...]] = {}
    level_metrics: dict[str, tuple[Metric, ...]] = {}
    # S5 emits the highest level an image reaches, so each flag's set is a band `cut <= score < next level's cut`. The cuts
    # are chosen top-down: `obvious` on all scores, then `medium` on the scores below the obvious cut, then `slight` below
    # the medium cut; the precision of each is measured, and confirmed on test, on exactly the band S5 emits. A positive
    # is an image whose teacher level is at least the flag's. The cuts rise strictly by construction.
    upper = math.inf
    cuts_by_flag: dict[str, float] = {}
    for flag, _key, level in reversed(WATERMARK_LEVELS):
        wanted = tuple(v for v in WATERMARK_ORDER if rank[v] >= level)
        dev = [p for p in _points(on(scored, DEV), "watermark_p", wanted, "watermark") if p[0] < upper]
        test = [p for p in _points(on(scored, TEST), "watermark_p", wanted, "watermark") if p[0] < upper]
        # lists, not tuples: a result read back from its shard (JSON) must equal the fresh one
        counts["levels"][flag] = {
            DEV: list(class_sizes(dev)),
            TEST: list(class_sizes(test)),
            "upper_cut": None if math.isinf(upper) else upper,
        }
        small = too_small(dev, test, settings)
        if small:
            return not_run(
                name,
                f"{flag}: {small} (the images below the next level's cut)",
                counts=counts,
                curve=_level_curve(curves),
                **common,
            )
        out = search_cut(dev, test, settings.precision_min[flag], settings)
        outcomes[flag], curves[flag] = out, out.curve
        if out.dev is None:
            return not_run(
                name,
                f"{flag}: no cut reaches precision {settings.precision_min[flag]} (fit.precision_min.{flag}) on dev",
                counts=counts,
                curve=_level_curve(curves),
                **common,
            )
        level_metrics[flag] = _metrics(
            flag, out.dev.flagged, out.dev.positives, out.test_flagged, out.test_positive, settings
        )
        counts["levels"][flag]["cut"] = out.dev.cut
        cuts_by_flag[flag] = out.dev.cut
        upper = out.dev.cut
    cuts = [cuts_by_flag[f] for f in flags]
    metrics = [m for f in flags for m in level_metrics[f]]
    shared: dict[str, Any] = {
        **common,
        "counts": counts,
        "metrics": tuple(metrics),
        "curve": _level_curve(curves),
    }
    if cuts[0] <= 0:
        return not_run(name, "the loosest `slight` cut is 0, which would flag every scored image", **shared)
    # R-001 on what S5 emits: the images of each split inside the flag's band, over the scored images of that split
    uppers = {f: (cuts[i + 1] if i + 1 < len(cuts) else math.inf) for i, f in enumerate(flags)}
    emitted: dict[str, dict[str, int]] = {}
    for flag, cut in zip(flags, cuts, strict=True):
        emitted[flag] = {
            s: sum(1 for i in on(scored, s) if cut <= i.values["watermark_p"] < uppers[flag])
            for s in (DEV, TEST)
        }
    counts["emitted"] = emitted
    for flag in flags:
        refused = split_guard(
            flag, {s: (emitted[flag][s], len(on(scored, s))) for s in (DEV, TEST)}, settings
        )
        if refused:
            return not_run(name, refused, **shared)
    values = {
        f"filters.watermark.{key}": cut for (_, key, _), cut in zip(WATERMARK_LEVELS, cuts, strict=True)
    }
    failed = [f for f in flags if not outcomes[f].confirmed]
    detail = ", ".join(f"{f} {cut:.6g}" for f, cut in zip(flags, cuts, strict=True))
    if failed:
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {failed} (rule {settings.confirm}); dev cuts: {detail}",
            **shared,
        )
    return FitResult(
        name,
        FITTED,
        f"loosest cut per level on dev that reaches its precision target on the band S5 emits, confirmed on test: {detail}",
        values=values,
        notes=(
            "S5 emits the highest level an image reaches (`cut <= watermark_p < next cut`); each precision is measured on that "
            "band, the cuts are chosen top-down (obvious, medium, slight) and are observed dev scores",
        ),
        **shared,
    )


# ---- NSFW --------------------------------------------------------------------------------------------------------
def _nsfw_class(image: SoftImage, settings: SoftSettings) -> str | None:
    value = image.labels.get(NSFW_FIELD)
    return None if value is None else settings.teacher_levels[value]


@dataclass(frozen=True)
class LabelDecision:
    label: str
    target: str
    reason: str
    dev_n: int
    test_n: int
    shares: Mapping[str, float]


def _decide_label(
    label: str, dev: Sequence[str], test: Sequence[str], settings: SoftSettings
) -> LabelDecision:
    """The target of one model label from the classes the teacher gave its images (module docstring, rule of Q5)."""
    minimum = settings.min_items_per_class
    shares = {c: (dev.count(c) / len(dev) if dev else 0.0) for c in (NONE_CLASS, SUGGESTIVE, EXPLICIT)}
    if len(dev) < minimum:
        return LabelDecision(
            label,
            REVIEW,
            f"{len(dev)} dev images, minimum {minimum}: doubt goes to review (R-001)",
            len(dev),
            len(test),
            shares,
        )
    if len(test) < minimum:
        return LabelDecision(
            label,
            REVIEW,
            f"{len(test)} test images, minimum {minimum}: unconfirmable, so review",
            len(dev),
            len(test),
            shares,
        )
    method, conf = settings.interval_method, settings.confidence
    options = (
        (EXPLICIT, {EXPLICIT}, settings.precision_min[EXPLICIT], f"fit.precision_min.{EXPLICIT}"),
        (
            SUGGESTIVE,
            {SUGGESTIVE, EXPLICIT},
            settings.precision_min[SUGGESTIVE],
            f"fit.precision_min.{SUGGESTIVE}",
        ),
        ("none", {NONE_CLASS}, settings.recall_target, "decision.recall_target"),
    )
    for target, members, bound, key in options:
        k_dev = sum(1 for c in dev if c in members)
        if not reaches(k_dev, len(dev), bound):
            continue
        k_test = sum(1 for c in test if c in members)
        if meets(k_test, len(test), bound, settings.confirm, method, conf):
            return LabelDecision(
                label,
                target,
                f"{k_dev}/{len(dev)} dev and {k_test}/{len(test)} test images are {sorted(members)} (bound {bound} from {key})",
                len(dev),
                len(test),
                shares,
            )
        return LabelDecision(
            label,
            REVIEW,
            f"dev supports {target} ({k_dev}/{len(dev)}) but test does not ({k_test}/{len(test)}, rule {settings.confirm}): review",
            len(dev),
            len(test),
            shares,
        )
    return LabelDecision(
        label,
        REVIEW,
        "no class of the teacher reaches its bound for this label: review",
        len(dev),
        len(test),
        shares,
    )


def _label_metrics(
    label: str, dev: Sequence[str], test: Sequence[str], settings: SoftSettings
) -> tuple[Metric, ...]:
    """For one model label, on each split that has images: the share of its images in each target's teacher classes, with
    the configured interval (R-004: no map is adopted without its uncertainty on the page). Recorded for every label,
    mapped or sent to review, because a review verdict also rests on these counts."""
    members = {EXPLICIT: {EXPLICIT}, SUGGESTIVE: {SUGGESTIVE, EXPLICIT}, "none": {NONE_CLASS}}
    out: list[Metric] = []
    for target, classes in members.items():
        for split, classified in ((DEV, dev), (TEST, test)):
            if classified:
                k = sum(1 for c in classified if c in classes)
                out.append(
                    metric(
                        f"label_{label}_share_{target}",
                        split,
                        k,
                        len(classified),
                        settings.interval_method,
                        settings.confidence,
                    )
                )
    return tuple(out)


def fit_nsfw_level_map(settings: SoftSettings, data: SoftData, info: Mapping[str, Any]) -> FitResult:
    name = "soft.nsfw_level_map"
    common: dict[str, Any] = {"target": _target_dict(settings, (SUGGESTIVE, EXPLICIT)), "data": info}
    if not settings.enabled["nsfw"]:
        return not_run(name, "filters.nsfw.enabled is false: nothing to fit", **common)
    if data.nsfw_labels is None:
        return not_run(name, "no asked image has an `nsfw_level` score (gpu_pass.heads.nsfw_level)", **common)
    by_label: dict[str, dict[str, list[str]]] = {lab: {DEV: [], TEST: []} for lab in data.nsfw_labels}
    for image in data.images:
        cls = _nsfw_class(image, settings)
        if image.nsfw_label is not None and cls is not None:
            by_label[image.nsfw_label][image.split].append(cls)
    decisions = [
        _decide_label(lab, by_label[lab][DEV], by_label[lab][TEST], settings) for lab in data.nsfw_labels
    ]
    counts: dict[str, Any] = {
        "labels": {
            d.label: {
                "target": d.target,
                "dev": d.dev_n,
                "test": d.test_n,
                "reason": d.reason,
                "dev_class_shares": dict(d.shares),
            }
            for d in decisions
        }
    }
    notes = tuple(f"label {d.label!r} -> {d.target}: {d.reason}" for d in decisions)
    metrics = tuple(
        m
        for lab in data.nsfw_labels
        for m in _label_metrics(lab, by_label[lab][DEV], by_label[lab][TEST], settings)
    )
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "notes": notes}
    if all(d.target == REVIEW for d in decisions):
        return not_run(
            name,
            "no label of the NSFW model could be mapped away from review: "
            + "; ".join(f"{d.label}: {d.reason}" for d in decisions),
            **shared,
        )
    # R-001 for every flag the map emits whose action is `reject`: per split, the asked images the map would flag over
    # the asked images of that split that carry a model label
    emitted: dict[str, dict[str, int]] = {}
    for flag in (SUGGESTIVE, EXPLICIT):
        labels = {d.label for d in decisions if d.target == flag}
        emitted[flag] = {s: sum(1 for i in on(data.images, s) if i.nsfw_label in labels) for s in (DEV, TEST)}
    asked = {s: sum(1 for i in on(data.images, s) if i.nsfw_label is not None) for s in (DEV, TEST)}
    counts["emitted"] = emitted
    counts["asked"] = asked
    for flag in (SUGGESTIVE, EXPLICIT):
        refused = split_guard(flag, {s: (emitted[flag][s], asked[s]) for s in (DEV, TEST)}, settings)
        if refused:
            return not_run(name, refused, **shared)
    values = {"filters.nsfw.level_map": {d.label: d.target for d in decisions}}
    return FitResult(
        name,
        FITTED,
        "per model label: the target whose teacher class reaches its bound on dev and on test; the others map to review. "
        + ", ".join(f"{d.label} -> {d.target}" for d in decisions),
        values=values,
        **shared,
    )


def fit_nsfw_nudenet(
    settings: SoftSettings, data: SoftData, info: Mapping[str, Any], held: HeldCuts | None = None
) -> FitResult:
    """`held`: the NudeNet cuts the overlay holds (`held_pairs.held_nudenet`); `None` holds nothing."""
    name = "soft.nsfw_nudenet"
    flags = (SUGGESTIVE, EXPLICIT)
    common: dict[str, Any] = {"target": _target_dict(settings, flags), "data": info}
    if not settings.enabled["nsfw"]:
        return not_run(name, "filters.nsfw.enabled is false: nothing to fit", **common)
    signal = {SUGGESTIVE: "nudenet_suggestive", EXPLICIT: "nudenet_explicit"}
    members = {SUGGESTIVE: {SUGGESTIVE, EXPLICIT}, EXPLICIT: {EXPLICIT}}
    key = {SUGGESTIVE: "filters.nsfw.nudenet_cuts.suggestive", EXPLICIT: "filters.nsfw.nudenet_cuts.explicit"}
    counts: dict[str, Any] = {}
    adopted: dict[str, float] = {}
    notes: list[str] = []
    metrics: list[Metric] = []
    curve: list[dict[str, Any]] = []
    reasons: list[str] = []
    all_confirmed = True
    for flag in flags:
        scored = [i for i in data.images if signal[flag] in i.values and _nsfw_class(i, settings) is not None]
        counts[flag] = {s: len(on(scored, s)) for s in (DEV, TEST)}
        if not scored:
            reasons.append(
                f"{flag}: no asked image has a `{signal[flag]}` row (an absent row is not run, never a negative)"
            )
            continue
        dev = [(i.values[signal[flag]], _nsfw_class(i, settings) in members[flag]) for i in on(scored, DEV)]
        test = [(i.values[signal[flag]], _nsfw_class(i, settings) in members[flag]) for i in on(scored, TEST)]
        small = too_small(dev, test, settings)
        if small:
            reasons.append(f"{flag}: {small}")
            continue
        out = search_cut(dev, test, settings.precision_min[flag], settings)
        curve += [{"flag": flag, **r} for r in out.curve]
        if out.dev is None:
            reasons.append(f"{flag}: no cut reaches precision {settings.precision_min[flag]} on dev")
            continue
        metrics += _metrics(
            flag, out.dev.flagged, out.dev.positives, out.test_flagged, out.test_positive, settings
        )
        # R-001: the cut's flagged share on each split, over every asked image of that split that has the score (an
        # image with no teacher label is flagged all the same), never dev flags over both splits
        rows = [i for i in data.images if signal[flag] in i.values]
        cut = out.dev.cut
        refused = split_guard(
            flag,
            {
                s: (sum(1 for i in on(rows, s) if i.values[signal[flag]] >= cut), len(on(rows, s)))
                for s in (DEV, TEST)
            },
            settings,
        )
        if refused:
            reasons.append(refused)
            continue
        if not out.confirmed:
            reasons.append(
                f"{flag}: the test split does not confirm cut {out.dev.cut:.6g} (rule {settings.confirm})"
            )
            all_confirmed = False
            continue
        if out.dev.cut <= 0:
            reasons.append(f"{flag}: the loosest cut is 0, which would flag every scored image")
            continue
        adopted[key[flag]] = out.dev.cut
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": tuple(metrics), "curve": tuple(curve)}
    if len(adopted) == 2 and adopted[key[SUGGESTIVE]] > adopted[key[EXPLICIT]]:
        return not_run(
            name,
            f"the suggestive cut {adopted[key[SUGGESTIVE]]:.6g} lies above the explicit cut {adopted[key[EXPLICIT]]:.6g}: S5 refuses that order, neither is adopted",
            **shared,
        )
    if not adopted:
        status_reason = "; ".join(reasons) or "no cut could be fitted"
        if not all_confirmed:
            return FitResult(name, UNCONFIRMED, status_reason, **shared)
        return not_run(name, status_reason, **shared)
    # T-HELDPAIRS: a lone cut sits next to the partner the overlay keeps, which the reload checks (rule `nudenet_cuts`)
    refusal, held_note = nudenet_refusal(adopted, held)
    if refusal is not None:
        return not_run(name, refusal + ("; not fitted: " + "; ".join(reasons) if reasons else ""), **shared)
    if reasons:
        notes.append("not fitted: " + "; ".join(reasons))
    notes.append(
        "S5 does not read these cuts yet (T-008c): `score >= cut` is assumed, like the watermark cuts; decision 143's two-model agreement stays S5's logic"
    )
    if held_note is not None:
        notes.append(held_note)
    return FitResult(
        name,
        FITTED,
        "loosest cut on dev that reaches the precision target, confirmed on test: "
        + ", ".join(f"{k.rsplit('.', 1)[1]} {v:.6g}" for k, v in adopted.items()),
        values=adopted,
        notes=tuple(notes),
        **shared,
    )


# protocol-bound: the experiment names, in the order the report lists them (also the names of their shards)
SOFT_NAMES = ("soft.blur", "soft.compression", "soft.watermark", "soft.nsfw_level_map", "soft.nsfw_nudenet")
