"""The S5 rules: stored signal -> level -> action, a pure function of the stored tables and the settings (R-002).

No model runs and no word list is used (AGENTS.md section 10): a level comes from a fitted cut point, a fraction of the run's
own scores or the NSFW model's own label; the action of a level comes from `filters.<name>.actions`. A filter whose
fitted value is still a `fit_from_*` sentinel, or whose signal no model writes yet, is `not_run` with the reason and
writes no row (R-004); S5 never re-derives a technical fact S0/S1 stored (R-003).

Known limits, recorded in docs/implementation-notes.md: `blur` and `compression` rank an image against the whole run
because no image-type model exists yet (the document asks for a low percentile within an image type). The three
`watermark` levels share one detector and an image gets exactly the highest level its score reaches."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .errors import FlagsInputError
from .inputs import ClusterData, Inputs, ScoreColumn
from .settings import FilterSettings, FlagsSettings
from .tables import ACTION_RANK

F64 = NDArray[np.float64]
B8 = NDArray[np.bool_]

# protocol-bound: the score signals written by the two NSFW detectors.
NSFW_SIGNALS = ("nsfw_level", "nudenet_suggestive", "nudenet_explicit")
# protocol-bound: signals no head writes yet, so their filters cannot run (docs/stages/S2-gpu-pass.md)
NO_MODEL = {
    "ai_detected": "no head writes `aigc_p` yet (phase 2)",
    "aesthetic": "ranking or oversampling only, no flag rule (N027)",
}


@dataclass(frozen=True, slots=True)
class FlagRow:
    node: int
    flag: str
    filter: str
    level: str
    action: str
    signal_value: float


@dataclass(frozen=True, slots=True)
class FilterOutcome:
    name: str
    status: (
        str  # ran | not_run | disabled (`resumed` only in the lines of a resumed run: `flags/run.py:_lines`)
    )
    reason: str = ""
    rows: int = 0
    notes: dict[str, int] = field(default_factory=dict)

    def text(self) -> str:
        tail = f": {self.reason}" if self.reason else ""
        return f"{self.name} {self.status}{tail}" + (
            f" ({self.rows} flags)" if self.status in ("ran", "resumed") else ""
        )


@dataclass(frozen=True, slots=True)
class FlagsResult:
    rows: list[FlagRow]  # merged: one row per (node, flag), sorted by content id then flag
    outcomes: list[FilterOutcome]


class _NotRun(Exception):
    """A filter that cannot run on these inputs: the message is the reason."""


def lowest_fraction(values: F64, fraction: float) -> B8:
    """The images whose value is among the lowest `fraction` of the finite values, never more than that share.

    With n finite values the cut is the (k+1)-th smallest, k = floor(fraction * n) computed exactly on the float's
    value; an image is flagged when it is strictly below the cut, so a tie at the cut stays unflagged (recall first)
    and fraction 0 flags nothing, fraction 1 flags every finite value."""
    finite = np.isfinite(values)
    ranked = np.sort(values[finite])
    n = int(ranked.size)
    k = math.floor(Fraction(fraction) * n)
    if n == 0:
        return np.zeros(values.shape, dtype=bool)
    cut = float(ranked[k]) if k < n else math.inf
    out: B8 = finite & (np.where(finite, values, math.inf) < cut)
    return out


def dense(col: ScoreColumn, n: int) -> F64:
    out = np.full(n, np.nan, dtype=np.float64)
    out[col.node] = col.value
    return out


# ---- one function per filter: (inputs, settings) -> rows, or _NotRun ------------------------------------------


def _min_side(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    cut = f.thresholds["flag_below"]
    side = np.minimum(x.width, x.height)
    hit = (x.width > 0) & (x.height > 0) & (side < cut)
    return _rows(hit, "low_quality", f, "below", f.actions["low_quality"], side.astype(np.float64))


def _aspect(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    cut = f.thresholds["flag_above"]
    ok = np.isfinite(x.aspect) & (x.aspect > 0)
    ratio = np.where(
        ok, np.maximum(x.aspect, 1.0 / np.where(ok, x.aspect, 1.0)), np.nan
    )  # long over short side
    hit = ok & (ratio > cut)
    return _rows(hit, "low_quality", f, "above", f.actions["low_quality"], ratio)


def _file_bytes(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    cut = f.thresholds["flag_below"]
    hit = (x.size_bytes >= 0) & (x.size_bytes < cut)
    return _rows(hit, "low_quality", f, "below", f.actions["low_quality"], x.size_bytes.astype(np.float64))


def _blur(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    n = len(x.content_ids)
    columns: list[F64] = []
    for signal in f.signals:
        if signal == "lap_fixed":
            col = x.blur_lap
        else:  # iqa
            if "iqa" not in x.scores:
                raise _NotRun(
                    "signal iqa has no scores (gpu_pass.heads.iqa); remove it from filters.blur.signals"
                )
            col = dense(x.scores["iqa"], n)
        if not np.isfinite(col).any():
            raise _NotRun(f"signal {signal} has no values in this run")
        columns.append(col)
    hit = np.ones(n, dtype=bool)
    for col in columns:  # every listed signal must agree: a missing value never flags (R-001)
        hit &= lowest_fraction(col, f.thresholds["threshold"])
    return _rows(hit, "blur", f, "+".join(f.signals), f.actions["blur"], columns[0])


def _compression(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    hit = lowest_fraction(x.bytes_per_pixel, f.thresholds["threshold"])
    return _rows(
        hit, "over_compressed", f, "bytes_per_pixel", f.actions["over_compressed"], x.bytes_per_pixel
    )


def _watermark(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    if "watermark_p" not in x.scores:
        raise _NotRun("no `watermark_p` scores (gpu_pass.heads.watermark_p)")
    slight_min, medium_min, obvious_min = (
        f.thresholds[k] for k in ("slight_min", "medium_min", "obvious_min")
    )
    value = dense(x.scores["watermark_p"], len(x.content_ids))
    with np.errstate(invalid="ignore"):  # a missing score (NaN) compares false: it never flags (R-001)
        obvious = value >= obvious_min
        medium = (value >= medium_min) & ~obvious
        slight = (value >= slight_min) & ~obvious & ~medium
    # three ordered levels: an image gets exactly the highest level its score reaches
    return (
        _rows(obvious, "watermark_obvious", f, "obvious", f.actions["watermark_obvious"], value)
        + _rows(medium, "watermark_medium", f, "medium", f.actions["watermark_medium"], value)
        + _rows(slight, "watermark_slight", f, "slight", f.actions["watermark_slight"], value)
    )


def _text_heavy(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    """`text_heavy` when the stored text-area fraction reaches the fitted cut point (R-003: soft, the action is the
    profile's). The signal is the one `filters.text_heavy.signal` names; a run without that head has no scores and the
    filter is `not_run`. `screenshot_document` has no signal yet (it needs an image-type head, phase 2): it writes
    nothing, and area alone cannot tell a screenshot from a poster (R-001, R-032)."""
    assert f.signal is not None
    if f.signal not in x.scores:
        raise _NotRun(f"no `{f.signal}` scores (gpu_pass.heads.{f.signal})")
    value = dense(x.scores[f.signal], len(x.content_ids))
    with np.errstate(invalid="ignore"):  # a missing score (NaN) compares false: it never flags (R-001)
        hit = value >= f.thresholds["threshold"]
    return _rows(hit, "text_heavy", f, f.signal, f.actions["text_heavy"], value)


def _nsfw(f: FilterSettings, x: Inputs) -> tuple[list[FlagRow], dict[str, int]]:
    col = x.scores.get("nsfw_level")
    level_map: dict[str, str] = f.thresholds["level_map"]
    labels: tuple[str, ...] | None = None
    rows: list[FlagRow] = []
    notes = {"capped_to_review": 0, "uncertain": 0}
    safe_labels: tuple[str, ...] = f.thresholds.get("safe_labels", ())
    safe_cut: float | None = f.thresholds.get("safe_probability_max")  # None: the pair is absent
    if safe_cut is not None:
        notes.update({"safe_cut_promoted": 0, "safe_cut_capped_to_review": 0})
    cuts = f.thresholds["nudenet_cuts"]
    fitted = cuts["suggestive"] is not None and cuts["explicit"] is not None
    nude = {
        level: dense(x.scores[signal], len(x.content_ids))
        for level, signal in (("suggestive", "nudenet_suggestive"), ("explicit", "nudenet_explicit"))
        if signal in x.scores
    }
    if col is None and (not fitted or not nude):
        raise _NotRun("no `nsfw_level` scores (gpu_pass.heads.nsfw_level)")
    scored = set(col.node.tolist()) if col is not None else set()
    entries = zip(col.node.tolist(), col.value.tolist(), col.extra, strict=True) if col is not None else ()
    for node, value, extra in entries:
        got, probs = _labels_and_probs(extra, x.content_ids[node])
        if labels is None:
            labels = got
            if set(level_map) != set(labels):
                raise FlagsInputError(
                    f"filters.nsfw.level_map has the labels {sorted(level_map)} but the model stores "
                    f"{list(labels)}; the map needs exactly one target per label"
                )
            if not set(safe_labels) <= set(labels):
                raise FlagsInputError(
                    f"filters.nsfw.safe_labels {list(safe_labels)} is not within the labels the model stores "
                    f"{list(labels)}"
                )
        elif got != labels:
            raise FlagsInputError(
                f"the NSFW labels of {x.content_ids[node]} differ from the others; run S2 again"
            )
        label = labels[max(range(len(probs)), key=lambda i: (probs[i], -i))]  # first label of the largest p
        target = level_map[label]
        classifier_target = target
        explicit = fitted and "explicit" in nude and nude["explicit"][node] >= cuts["explicit"]
        suggestive = fitted and "suggestive" in nude and nude["suggestive"][node] >= cuts["suggestive"]
        if target != "nsfw_explicit" and explicit:
            target = "nsfw_explicit"
            if f.reject_requires_two_models:
                action = f.actions[target]
                if action == "reject":
                    action = "review"
                    notes["capped_to_review"] += 1
                rows.append(FlagRow(node, target, f.name, f"uncertain:{label}", action, value))
                continue
        elif target == "none" and suggestive:
            target = "nsfw_suggestive"
        if fitted and target == "nsfw_explicit" and not explicit and f.reject_requires_two_models:
            action = f.actions[target]
            if action == "reject":
                action = "review"
                notes["capped_to_review"] += 1
            rows.append(FlagRow(node, target, f.name, f"uncertain:{label}", action, value))
            continue
        # The fitted cut on the summed safe probability only promotes (T-NSFWFIT2): a `none` or `review` row becomes
        # `nsfw_suggestive`; a row the map already made suggestive or explicit is left alone, and the action never falls
        # below the one the map gave. It never writes `nsfw_explicit` and never reads `level_map` for its own level.
        cut_hit = (
            safe_cut is not None
            and target in ("none", "review")
            and sum(p for lab, p in zip(labels, probs, strict=True) if lab in safe_labels) <= safe_cut
        )
        if cut_hit:
            action = f.actions["nsfw_suggestive"]
            if action == "reject" and f.reject_requires_two_models:
                action = "review"  # the cut is one model's evidence: it never rejects alone (R-001)
                notes["safe_cut_capped_to_review"] += 1
            if target == "review":
                assert f.uncertain is not None
                action = max(action, f.uncertain, key=lambda a: ACTION_RANK[a])
            notes["safe_cut_promoted"] += 1
            rows.append(FlagRow(node, "nsfw_suggestive", f.name, f"safe_p<=cut:{label}", action, value))
            continue
        if target == "none":
            continue
        if target == "review":
            assert f.uncertain is not None
            notes["uncertain"] += 1
            rows.append(FlagRow(node, "nsfw_suggestive", f.name, f"uncertain:{label}", f.uncertain, value))
            continue
        action = f.actions[target]
        agreement = (
            classifier_target == "nsfw_explicit" and explicit
            if target == "nsfw_explicit"
            else classifier_target == "nsfw_suggestive" and suggestive
        )
        if action == "reject" and f.reject_requires_two_models and not agreement:
            action = "review"  # one model never rejects alone (R-001)
            notes["capped_to_review"] += 1
        rows.append(FlagRow(node, target, f.name, label, action, value))
    if fitted:
        nude_nodes = {
            int(node)
            for signal in ("nudenet_suggestive", "nudenet_explicit")
            if signal in x.scores
            for node in x.scores[signal].node
        }
        for node in sorted(nude_nodes - scored):
            explicit = "explicit" in nude and nude["explicit"][node] >= cuts["explicit"]
            suggestive = "suggestive" in nude and nude["suggestive"][node] >= cuts["suggestive"]
            if explicit:
                action = f.actions["nsfw_explicit"]
                if f.reject_requires_two_models and action == "reject":
                    action = "review"
                    notes["capped_to_review"] += 1
                rows.append(
                    FlagRow(node, "nsfw_explicit", f.name, "nudenet:explicit", action, nude["explicit"][node])
                )
            elif suggestive:
                action = f.actions["nsfw_suggestive"]
                if f.reject_requires_two_models and action == "reject":
                    action = "review"
                    notes["capped_to_review"] += 1
                rows.append(
                    FlagRow(
                        node,
                        "nsfw_suggestive",
                        f.name,
                        "nudenet:suggestive",
                        action,
                        nude["suggestive"][node],
                    )
                )
    return rows, notes


def _labels_and_probs(extra: str | None, content_id: str) -> tuple[tuple[str, ...], list[float]]:
    try:
        body: Any = json.loads(extra) if extra is not None else None
        labels = tuple(body["labels"])
        probs = [float(p) for p in body["p"]]
    except (TypeError, KeyError, ValueError) as exc:
        raise FlagsInputError(
            f"the `nsfw_level` row of {content_id} has no labels and probabilities: {exc!r}"
        ) from exc
    if not labels or len(labels) != len(probs) or not all(isinstance(lab, str) for lab in labels):
        raise FlagsInputError(
            f"the `nsfw_level` row of {content_id} has {len(labels)} labels for {len(probs)} values"
        )
    return labels, probs


def _ai_metadata(f: FilterSettings, x: Inputs) -> list[FlagRow]:
    return [
        FlagRow(node, f"ai_metadata_{mark}", f.name, mark, f.actions[mark], 1.0)
        for node, src in enumerate(x.ai_meta)
        for mark in src
    ]


def _rows(hit: B8, flag: str, f: FilterSettings, level: str, action: str, value: F64) -> list[FlagRow]:
    return [FlagRow(int(n), flag, f.name, level, action, float(value[n])) for n in np.flatnonzero(hit)]


# ---- possible_dup (the S4 `possible` pairs, dedup.possible_dup_band) ------------------------------------------

POSSIBLE_DUP_LEVEL = "phash+sscd"  # protocol-bound: an edge in the band met both bounds (decision 191)


def in_band(edge_possible: B8, dist: NDArray[Any], cos: NDArray[Any], ham: int, cos_min: float) -> B8:
    """The `possible` edges inside the band: the signal that failed the near bounds is also close, i.e. the hash distance
    is within `ham` AND the cosine reaches `cos_min` (decision 191, which supersedes the OR of decision 183). The one
    definition of the rule, shared with the fit that sets the two values (`fit/dedup.py`), so the fit counts an edge as
    flagged exactly when this stage does."""
    with np.errstate(invalid="ignore"):
        return (
            edge_possible & (dist <= ham) & (cos >= cos_min)
        )  # NaN (no usable descriptor) is never in the band


def possible_dup_rows(c: ClusterData, ham: int, cos: float, action: str) -> tuple[list[FlagRow], int]:
    """`possible` edges inside the band, as one row per image. An edge between two images of one cluster is no news
    (S4 already merged them) and is skipped. Level `phash+sscd`: an edge in the band met both bounds; signal value: the
    best cosine over the image's edges."""
    hit = in_band(c.edge_possible, c.phash_dist, c.sscd_cos, ham, cos)
    best: dict[int, float] = {}  # node -> best cosine over its edges in the band
    used = 0
    for e in np.flatnonzero(hit).tolist():
        a, b = int(c.edge_a[e]), int(c.edge_b[e])
        if c.cluster_id[a] == c.cluster_id[b]:
            continue
        used += 1
        for node in (a, b):
            best[node] = max(best.get(node, -math.inf), float(c.sscd_cos[e]))
    rows = [
        FlagRow(node, "possible_dup", "possible_dup", POSSIBLE_DUP_LEVEL, action, best[node])
        for node in sorted(best)
    ]
    return rows, used


# ---- the whole stage ---------------------------------------------------------------------------------------------

_SIMPLE: dict[str, Callable[[FilterSettings, Inputs], list[FlagRow]]] = {
    "min_side": _min_side,
    "aspect": _aspect,
    "file_bytes": _file_bytes,
    "blur": _blur,
    "compression": _compression,
    "watermark": _watermark,
    "text_heavy": _text_heavy,
    "ai_metadata": _ai_metadata,
}


# protocol-bound (T-030 Part 3): the filters whose cut depends on the other images of the run (`lowest_fraction`), so
# they must see every content; and, below, the S2 score signals each filter reads under a profile. `curation.schedule`
# derives the lazy partition from these two declarations; a test runs every filter on a recording `scores` mapping and
# fails when a filter reads a signal this table does not name.
RUN_RELATIVE = frozenset({"blur", "compression"})


def filter_signals(f: FilterSettings) -> tuple[str, ...]:
    """The `scores.signal` values filter `f` reads; empty for a filter of decode-pass features or of no model."""
    if f.name == "blur":
        return tuple(s for s in f.signals if s == "iqa")
    if f.name == "watermark":
        return ("watermark_p",)
    if f.name == "text_heavy":
        return (f.signal,) if f.signal is not None else ()
    if f.name == "nsfw":
        cuts = f.thresholds["nudenet_cuts"]
        return (
            NSFW_SIGNALS
            if all(cuts[level] is not None for level in ("suggestive", "explicit"))
            else ("nsfw_level",)
        )
    return ()


def compute_flags(settings: FlagsSettings, x: Inputs, only: Collection[str] | None = None) -> FlagsResult:
    """Every enabled filter, then `possible_dup`. `only` (the lazy election, T-030 Part 3): the filters outside it
    are skipped without an outcome; `possible_dup` always runs. None runs them all."""
    rows: list[FlagRow] = []
    outcomes: list[FilterOutcome] = []
    for name, f in settings.filters.items():
        if only is not None and name not in only:
            continue
        if not f.enabled:
            outcomes.append(FilterOutcome(name, "disabled"))
            continue
        try:
            why = ([NO_MODEL[name]] if name in NO_MODEL else []) + (
                ["not fitted: " + ", ".join(f.unfitted())] if f.unfitted() else []
            )
            if why:
                raise _NotRun("; ".join(why))
            notes: dict[str, int] = {}
            if name == "nsfw":
                got, notes = _nsfw(f, x)
            else:
                got = _SIMPLE[name](f, x)
        except _NotRun as why:
            outcomes.append(FilterOutcome(name, "not_run", str(why)))
            continue
        rows.extend(got)
        outcomes.append(FilterOutcome(name, "ran", rows=len(got), notes=notes))
    outcomes.append(_possible(settings, x, rows))
    return FlagsResult(_merge(rows, x.content_ids), outcomes)


def _possible(settings: FlagsSettings, x: Inputs, rows: list[FlagRow]) -> FilterOutcome:
    if settings.possible_band is None:
        return FilterOutcome("possible_dup", "not_run", "not fitted: dedup.possible_dup_band")
    if x.clusters is None:
        return FilterOutcome(
            "possible_dup",
            "not_run",
            "the S4 clusters phase has not committed (its thresholds are not fitted)",
        )
    got, used = possible_dup_rows(
        x.clusters,
        settings.possible_band.phash_hamming_max,
        settings.possible_band.sscd_cosine_min,
        settings.possible_action,
    )
    rows.extend(got)
    return FilterOutcome("possible_dup", "ran", rows=len(got), notes={"edges_in_band": used})


def _merge(rows: list[FlagRow], content_ids: list[str]) -> list[FlagRow]:
    """One row per (content id, flag): where two filters raise the same flag (the three resolution and size filters
    all write `low_quality`) the filters and levels are joined and the most severe action wins; the signal value is the
    first one in filter order."""
    grouped: dict[tuple[int, str], list[FlagRow]] = {}
    for r in rows:
        grouped.setdefault((r.node, r.flag), []).append(r)
    merged: list[FlagRow] = []
    for (node, flag), group in grouped.items():
        if len(group) == 1:
            merged.append(group[0])
            continue
        action = max((r.action for r in group), key=lambda a: ACTION_RANK[a])
        merged.append(
            FlagRow(
                node,
                flag,
                "+".join(r.filter for r in group),
                "+".join(r.level for r in group),
                action,
                group[0].signal_value,
            )
        )
    merged.sort(key=lambda r: (content_ids[r.node], r.flag))
    return merged
