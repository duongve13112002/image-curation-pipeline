"""The router fit confirmed by folds (T-FITCV, R-004, R-007): `fit.confirm_scope: folds`.

One draw of `dev` and `test` decides today's confirmation, and the diagnosis of T-022d showed that draw can fail a sound cut
(19 test folders, one confusable folder pair carrying 60 percent of the false positives). Here the pooled `dev` and `test`
rows are cut into `fit.folds.k` folds of whole `split_group`s (`folds.py`). For each fold, concurrently:

1. the head is fitted on the other folds and its cuts are chosen on them, by the same code as the single split (the other
   folds play `dev`, the held-out fold plays `test`: `_fit_head`, `precision_cut`, `_absent`, `_candidate`, `_keyword`);
2. the held-out fold is scored at that fold's own cut (never at the shipped one), by the rule `fit.confirm`.

A value is confirmed when at least `fit.folds.min_confirming_folds` folds confirm it and the pooled out-of-fold counts
confirm it too (an empty fold, or one below the class minimum, confirms nothing). The shipped head and cut are then refit on
all pooled rows, so the confirmation covers the procedure that made them and no untouched split remains; the evidence says
so. Independent folds run in a process pool bounded by `fit.folds.k`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from curation.bounded_pool import PoolDeadline, ProcessPool

from .cal_cuts import precision_cut
from .cal_settings import CalSettings
from .calibration import CalibrationRefused, Reliability, ece_confirms, reliability
from .cv_settings import CvSettings
from .errors import FitConfigError
from .folds import assignment_digest, build_folds, groups_of_fold, weights_of
from .intervals import interval
from .pairs import CONCEPT_HEAD, PairRow
from .result import DEV, FITTED, NOT_RUN, TEST, UNCONFIRMED, FitResult, Metric, meets, metric, not_run
from .router import (
    CONSTRUCTION_NOTE,
    NAMES,
    NO_FAMILY_COMPARISON,
    _absent,
    _by_role,
    _candidate,
    _candidate_strong,
    _fit_head,
    _fit_router_split,
    _keyword,
    _points,
    keyword_rows,
    role_notes,
)
from .settings import CONFIRM_RULES

OUT_OF_FOLD = "out_of_fold"  # protocol-bound: the `Metric.split` word of a pooled out-of-fold count
CONFIRMED, FAILED, NOT_FITTED = (
    "confirmed",
    "unconfirmed",
    "not_run",
)  # protocol-bound: the words of a fold's outcome
POINT_ESTIMATE = CONFIRM_RULES[0]  # protocol-bound: the `fit.confirm` value of the rule that picks a cut
FOLDS_TABLE = "cv_folds_router"  # protocol-bound: the Parquet export of every fold outcome


@dataclass(frozen=True)
class Outcome:
    """What one fold says about one named result."""

    name: str
    fold: int
    status: str
    k: int | None = None
    n: int | None = None
    ece_concept: float | None = None
    ece_keyword: float | None = None
    reason: str = ""


@dataclass(frozen=True)
class FoldRun:
    fold: int
    groups: int
    held_concept: int
    held_keyword: int
    outcomes: dict[str, Outcome]
    oof_concept: dict[
        int, float
    ]  # index of a concept row -> its probability from the head fitted without its fold
    oof_keyword: dict[int, float]


def _outcome(name: str, fold: int, r: FitResult) -> Outcome:
    held = next(
        (m for m in r.metrics if m.split == TEST and m.name.endswith(("_precision", "_recall"))), None
    )
    status = {FITTED: CONFIRMED, UNCONFIRMED: FAILED, NOT_RUN: NOT_FITTED}[r.status]
    return Outcome(
        name,
        fold,
        status,
        None if held is None else held.k,
        None if held is None else held.n,
        None,
        None,
        r.reason,
    )


def _fold_run(
    s: CalSettings, concept: Sequence[PairRow], keyword: Sequence[PairRow], fold_of: Mapping[str, int], f: int
) -> FoldRun:
    """Train on the other folds (they play `dev`), score fold `f` (it plays `test`)."""
    assert s.precision_target is not None

    def split(rows: Sequence[PairRow]) -> tuple[list[PairRow], list[int]]:
        held = [i for i, r in enumerate(rows) if fold_of[r.group] == f]
        return [replace(r, split=TEST if fold_of[r.group] == f else DEV) for r in rows], held

    c_rows, c_held = split(concept)
    k_rows, k_held = split(keyword)
    c_fit, c_why, _ = _fit_head("concept", s.features, c_rows, s)
    k_fit, k_why, _ = _fit_head("keyword", s.keyword_features, k_rows, s)
    out: dict[str, Outcome] = {}
    ece_c = None if c_fit is None else c_fit.rel.ece
    ece_k = None if k_fit is None else k_fit.rel.ece
    if c_fit is None or k_fit is None:
        out[NAMES[0]] = Outcome(
            NAMES[0],
            f,
            NOT_FITTED,
            ece_concept=ece_c,
            ece_keyword=ece_k,
            reason="; ".join(w for w in (c_why, k_why) if w),
        )
    else:
        bad = [n for n, h in (("concept", c_fit), ("keyword", k_fit)) if not h.ok]
        out[NAMES[0]] = Outcome(
            NAMES[0],
            f,
            FAILED if bad else CONFIRMED,
            ece_concept=ece_c,
            ece_keyword=ece_k,
            reason=f"held-out ECE concept {c_fit.rel.ece:.4f}, keyword {k_fit.rel.ece:.4f}"
            + (f"; {' and '.join(bad)} head above fit.calibration.ece_max {s.ece_max}" if bad else ""),
        )
    oof_c: dict[int, float] = {}
    oof_k: dict[int, float] = {}
    if c_fit is None:
        for name in (*NAMES[1:4], NAMES[5]):
            out[name] = Outcome(name, f, NOT_FITTED, reason=c_why)
    else:
        p = c_fit.predict(c_rows)
        oof_c = {i: float(p[i]) for i in c_held}
        present = precision_cut(
            NAMES[1],
            "router.present_p_min",
            _points(c_rows, p, DEV),
            _points(c_rows, p, TEST),
            s.precision_target,
            s,
            what="router_present",
        )
        out[NAMES[1]] = _outcome(NAMES[1], f, present)
        # T-ABSPOP: `_absent` caps its limit with the own-population training cut itself, so it needs no confirmed present
        out[NAMES[2]] = _outcome(NAMES[2], f, _absent(s, c_rows, p, present))
        out[NAMES[3]] = _outcome(NAMES[3], f, _candidate(s, c_rows, p))
        out[NAMES[5]] = _outcome(NAMES[5], f, _candidate_strong(s, c_rows, p))
    if k_fit is None:
        out[NAMES[4]] = Outcome(NAMES[4], f, NOT_FITTED, reason=k_why)
    else:
        out[NAMES[4]] = _outcome(NAMES[4], f, _keyword(s, k_rows, k_fit))
        pk = k_fit.predict(k_rows)
        oof_k = {i: float(pk[i]) for i in k_held}
    groups = len({g for g, fo in fold_of.items() if fo == f})
    return FoldRun(f, groups, len(c_held), len(k_held), out, oof_c, oof_k)


def _pooled_reliability(
    rows: Sequence[PairRow], oof: Mapping[int, float], s: CalSettings
) -> Reliability | str:
    """The ECE of the out-of-fold probabilities of the rows that have one, or why it cannot be computed. A fold whose head
    could not be fitted leaves its rows without a probability: they are left out here and the caller lists that fold, and
    that fold counts as one failing fold in `min_confirming_folds`; it is no veto on the other folds."""
    have = sorted(oof)
    if not have:
        return "no fold could fit this head, so no row has an out-of-fold probability"
    p = np.array([oof[i] for i in have])
    try:
        return reliability(
            p,
            [rows[i].label for i in have],
            bins=s.reliability_bins,
            resamples=s.bootstrap_resamples,
            seed=s.seed,
            method=s.interval_method,
            confidence=s.confidence,
        )
    except CalibrationRefused as exc:
        return str(exc)


def _row(o: Outcome, s: CalSettings) -> dict[str, Any]:
    rate = None if not o.n else (o.k or 0) / o.n
    lo, hi = (
        (None, None) if o.k is None or o.n is None else interval(o.k, o.n, s.interval_method, s.confidence)
    )
    return {
        "name": o.name,
        "fold": o.fold,
        "status": o.status,
        "k": o.k,
        "n": o.n,
        "rate": rate,
        "lower": lo,
        "upper": hi,
        "ece_concept": o.ece_concept,
        "ece_keyword": o.ece_keyword,
        "reason": o.reason,
    }


def fit_router_folds(
    s: CalSettings,
    pairs: Sequence[PairRow],
    info: Mapping[str, Any],
    cv: CvSettings,
    *,
    parent: PoolDeadline | None = None,
    lease: Callable[[], AbstractContextManager[None]] | None = None,
) -> list[FitResult]:
    """The five results of the router shard under `fit.confirm_scope: folds`."""
    assert s.precision_target is not None and cv.folds is not None and cv.min_confirming_folds is not None
    if cv.limits is None:
        raise FitConfigError("router folds require fit.timeout_s and runtime.teardown_timeout_s")
    k = cv.folds
    concept = [r for r in pairs if r.head == CONCEPT_HEAD]
    # the own-concept keywords S6 scores: the folds fit and gate on them only (T-REFITFIX)
    keyword, not_fitted = keyword_rows(pairs)
    fold_of = build_folds(weights_of([(r.group, r.content_id) for r in pairs]), k, cv.seed)
    clock = PoolDeadline.start(*cv.limits, parent=parent)
    with ExitStack() as resources:
        if lease is not None:
            resources.enter_context(lease())
        pool = resources.enter_context(ProcessPool("fit router folds", clock, k))
        runs = pool.collect(
            [(str(f), pool.submit(str(f), _fold_run, s, concept, keyword, fold_of, f)) for f in range(k)]
        )
        name = "pooled refit"
        return pool.collect(
            [
                (
                    name,
                    pool.submit(
                        name, _finish_folds, s, pairs, info, cv, concept, keyword, not_fitted, fold_of, runs
                    ),
                )
            ]
        )[0]


def _finish_folds(
    s: CalSettings,
    pairs: Sequence[PairRow],
    info: Mapping[str, Any],
    cv: CvSettings,
    concept: Sequence[PairRow],
    keyword: Sequence[PairRow],
    not_fitted: dict[str, int],
    fold_of: Mapping[str, int],
    runs: list[FoldRun],
) -> list[FitResult]:
    k, need = cv.folds, cv.min_confirming_folds
    assert s.precision_target is not None and k is not None and need is not None
    scope = {
        "confirm_scope": "folds",
        "folds": k,
        "min_confirming_folds": need,
        "seed": cv.seed,
        "assignment_digest": assignment_digest(fold_of),
        "groups_per_fold": [len(g) for g in groups_of_fold(fold_of, k)],
        "no_untouched_split": "every row is held out once and the shipped head and cuts are refit on all pooled rows",
    }
    # The shipped head and cuts: all pooled rows play dev and test, so only the values are taken from this fit. The
    # confirmation is the folds' (held-out rows, each fold's own cut); the in-sample copy of `test` must not judge the cut a
    # second time, and under `ci_lower` it would empty every value the folds confirmed, so this fit reads the point estimate
    # (the rule that picks a cut), which the cut passes by construction on the very rows that chose it.
    both = [replace(r, split=DEV) for r in pairs] + [replace(r, split=TEST) for r in pairs]
    in_sample = replace(s, confirm=POINT_ESTIMATE)
    shipped = {r.name: r for r in _fit_router_split(in_sample, both, info, gate_calibration=False)}
    unfitted = [run.fold for run in runs if run.outcomes[NAMES[0]].status == NOT_FITTED]
    # calibrator: held-out ECE of both heads per fold, then pooled over every row
    oof_c = {i: p for run in runs for i, p in run.oof_concept.items()}
    oof_k = {i: p for run in runs for i, p in run.oof_keyword.items()}
    rel_c = _pooled_reliability(concept, oof_c, s)
    rel_k = _pooled_reliability(keyword, oof_k, s)
    table = {name: [_row(run.outcomes[name], s) for run in runs] for name in NAMES}

    def confirming(name: str) -> int:
        return sum(1 for run in runs if run.outcomes[name].status == CONFIRMED)

    def block(name: str, pooled: dict[str, Any]) -> dict[str, Any]:
        return {
            **scope,
            "confirming_folds": confirming(name),
            "unfitted_folds": unfitted,  # folds whose head could not be fitted: no probabilities, one failing fold each
            "rows_with_out_of_fold_probability": {"concept": len(oof_c), "keyword": len(oof_k)},
            "pooled": pooled,
            "table": table[name],
        }

    failures: list[str] = []
    for what, rel in (("concept", rel_c), ("keyword", rel_k)):
        if isinstance(rel, str):
            failures.append(f"{what} head: {rel}")
        elif not ece_confirms(rel, s.ece_max, s.confirm):
            failures.append(
                f"{what} head: pooled out-of-fold ECE {rel.ece:.4f} (interval [{rel.lower:.4f}, {rel.upper:.4f}]) fails "
                f"fit.calibration.ece_max {s.ece_max} by the `{s.confirm}` rule"
            )
    if confirming(NAMES[0]) < need:
        failures.append(
            f"only {confirming(NAMES[0])} of {k} folds confirm the calibration, {need} are needed"
            + (f" (folds {unfitted} could not fit a head and count as failing)" if unfitted else "")
        )
    plain_cal = shipped[NAMES[0]]
    if plain_cal.status == NOT_RUN:
        failures.append(plain_cal.reason)
    oof = [r for r in (rel_c, rel_k) if isinstance(r, Reliability)]
    # every row is held out once, so each role's counts and ECE are out-of-fold (all of them under the `test_` names)
    have_k = sorted(oof_k)  # the keyword rows of a fold with a fitted head
    roles = (
        _by_role(
            [replace(keyword[i], split=TEST) for i in have_k],
            np.array([oof_k[i] for i in have_k]),
            s,
            (TEST,),
        )
        if isinstance(rel_k, Reliability)
        else {}
    )
    notes: tuple[str, ...] = (NO_FAMILY_COMPARISON, CONSTRUCTION_NOTE)
    notes = (*notes, *role_notes(concept, keyword, roles))
    target = {
        "ece_max": s.ece_max,
        "confirm": s.confirm,
        "reliability_bins": s.reliability_bins,
        "bootstrap_resamples": s.bootstrap_resamples,
        "min_items_per_class": s.min_items_per_class,
        "confirm_scope": "folds",
        "folds": k,
        "min_confirming_folds": need,
    }
    counts: dict[str, Any] = {
        "concept": {"rows": len(concept), "present": sum(r.label for r in concept)},
        "keyword": {
            "rows": len(keyword),
            "present": sum(r.label for r in keyword),
            "cross_rows_not_fitted": not_fitted,  # as the split path reports it (T-REFITFIX)
        },
        "folds": block(
            NAMES[0],
            {
                "concept": None if isinstance(rel_c, str) else rel_c.ece,
                "keyword": None if isinstance(rel_k, str) else rel_k.ece,
            },
        ),
    }
    if roles:
        counts["keyword"]["by_role"] = roles
    tables: dict[str, tuple[Mapping[str, Any], ...]] = {
        f"reliability_router_{name}_oof": tuple(r.rows)
        for name, r in (("concept", rel_c), ("keyword", rel_k))
        if isinstance(r, Reliability)
    }
    tables[FOLDS_TABLE] = tuple(row for name in NAMES for row in table[name])
    if failures or len(oof) != 2:
        reason = "; ".join(failures)
        return [
            not_run(NAMES[0], reason, target=target, counts=counts, notes=notes, tables=tables),
            *(
                not_run(n, "the calibrator was not fitted: " + reason, counts={"folds": block(n, {})})
                for n in NAMES[1:]
            ),
        ]
    calibrator = replace(
        plain_cal,
        reason=f"ridge logistic regression per head fitted on all pooled rows; calibration confirmed by {confirming(NAMES[0])} of {k} "
        f"folds (needs {need}) and the pooled out-of-fold ECE; no untouched split remains",
        target=target,
        counts=counts,
        notes=(
            *notes,
            f"pooled out-of-fold ECE concept {oof[0].ece:.4f} [{oof[0].lower:.4f}, {oof[0].upper:.4f}] over "
            f"{len(oof_c)} of {len(concept)} rows, keyword {oof[1].ece:.4f} [{oof[1].lower:.4f}, {oof[1].upper:.4f}] over "
            f"{len(oof_k)} of {len(keyword)} rows; bound {s.ece_max} is a design value "
            "(`fit.calibration.ece_max`, not a measurement)"
            + (f"; folds {unfitted} could not fit a head and count as failing folds" if unfitted else ""),
        ),
        tables=tables,
    )
    cuts: list[FitResult] = []
    assert s.candidate_recall_target is not None
    for name, goal, what in (
        (NAMES[1], s.precision_target, "router_present_precision"),
        (NAMES[2], s.recall_target, "router_absent_p_max_recall"),
        (NAMES[3], s.candidate_recall_target, "router_candidate_p_min_recall"),  # decisions 244, 246
        (NAMES[4], s.precision_target, "router_keyword_present_precision"),
        (NAMES[5], s.precision_target, "router_candidate_strong_precision"),  # decision 242
    ):
        got = [o for o in (run.outcomes[name] for run in runs) if o.k is not None and o.n is not None]
        total_k, total_n = sum(o.k or 0 for o in got), sum(o.n or 0 for o in got)
        pooled_ok = meets(total_k, total_n, goal, s.confirm, s.interval_method, s.confidence)
        # a fold that produced no cut has no counts; it is listed, and it already counts as a failing fold
        pooled = {"k": total_k, "n": total_n, "confirmed": pooled_ok, "folds_without_counts": k - len(got)}
        extra: dict[str, Any] = {"counts": {"folds": block(name, pooled)}}
        base = shipped[name]
        if base.status == NOT_RUN:
            cuts.append(replace(base, **extra))
            continue
        # the shipped fit read the point estimate on the rows that chose the cut, so it is FITTED unless it found no cut
        ok = confirming(name) >= need and pooled_ok and base.status == FITTED
        pm: Metric = metric(what, OUT_OF_FOLD, total_k, total_n, s.interval_method, s.confidence)
        curve = tuple(
            {key.replace("dev_", "pooled_"): v for key, v in row.items() if not key.startswith("test_")}
            for row in base.curve
        )
        say = (
            f"{confirming(name)} of {k} folds confirm it at their own cut (needs {need}); pooled out-of-fold counts "
            f"{total_k}/{total_n} against {goal} by the `{s.confirm}` rule"
        )
        common: dict[str, Any] = {
            "target": {
                **base.target,
                "confirm": s.confirm,
                "confirm_scope": "folds",
                "folds": k,
                "min_confirming_folds": need,
            },
            "metrics": (pm,),
            "curve": curve,
            "notes": (CONSTRUCTION_NOTE,),
            **extra,
        }
        if ok:
            cuts.append(
                replace(base, reason=f"cut fitted on all pooled rows; {say}", values=base.values, **common)
            )
        else:
            cuts.append(
                replace(
                    base,
                    status=UNCONFIRMED,
                    reason=f"the cut fitted on all pooled rows is not confirmed: {say}"
                    + ("" if base.status == FITTED else f"; the pooled fit itself: {base.reason}"),
                    values={},
                    **common,
                )
            )
    return [calibrator, *cuts]
