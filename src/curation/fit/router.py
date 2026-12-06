"""The S6 fit (T-022b): the `router_calibrator.v0` artifact (a ridge logistic regression per head) and the band limits.

One shard, six results: `router.calibrator`, `router.present`, `router.absent`, `router.candidate`,
`router.keyword_present`, `router.candidate_strong`. The limits are probabilities of the fitted calibrator, so they are fitted only when it is.

Calibrator rule (decision 161: an experiment decides, not an assumption): fitted on `dev`; its calibration on `test` is
checked by the expected calibration error (`fit.calibration.reliability_bins` equal-width bins, a seeded bootstrap
interval) against the design bound `fit.calibration.ece_max` by the `fit.confirm` rule. A calibrator that fails the check,
or whose data cannot be fitted, is `not_run` with the reason and no file is written. Only the logistic family exists (no
tree trainer, no scikit-learn in the project environment), so no family comparison runs; the report says so.

Own population (T-KWLEAK): S6 scores the own concept of an image and its keywords, so a head is fitted only when that
population has at least `ground_truth.min_items_per_class` negatives on `dev` and on `test` (`no_own_population_negatives`),
and `keyword_present_p_min` is cut on that population, not on the construction rows of other concepts.
T-REFITFIX: the keyword head itself is trained, calibrated and ECE-gated on the own-concept keywords only (`keyword_rows`);
the `keyword_cross` rows (S6 never scores them) leave the fit and are only counted (`cross_rows_not_fitted`). With
`is_own` gone from the head, a fit on the pooled rows calibrated the mixture and missed the population S6 asks.
The own population is about 93% present, so its ECE is carried by the present rows: `counts.keyword.by_role` gives the ECE of
each role (the absent own-folder rows are the weak spot) and the report says so (`OWN_IMBALANCE_NOTE`).

Limits (R-001, R-004): `present_p_min` and `keyword_present_p_min` by the precision rule against
`router.precision_target`; `absent_p_max` and `absent_proto_cos_max` by the recall rule (each signal alone loses at most
`1 - decision.recall_target` of the present items, and so do the two together); `candidate_p_min` by the recall rule on
candidate pairs against `router.candidate_recall_target` (T-CANDKEYS, decisions 244, 246); `candidate_strong_p_min` by the
precision rule on the candidate pairs (decision 242). Labels are gold plus construction negatives (pairs.py); the reports say so.
T-ABSPOP: `absent_p_max` and its joint check are cut on the own pairs (`own`, `own_wrong_folder`) S6 applies them to, never
on candidate rows, and capped below the own-population dev present cut (computed here, not written) and below an adopted
`present_p_min`; `absent` no longer needs `present_p_min` to be fitted.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from curation.bounded_pool import PoolDeadline

from .cal_cuts import Point, RecallCut, precision_cut, recall_cut, recall_result, small_reason
from .cal_settings import NULLABLE, CalSettings
from .calibration import (
    CalibrationRefused,
    Logistic,
    Reliability,
    ece_confirms,
    fit_logistic,
    predict_logistic,
    reliability,
)
from .cv_settings import REPLICATED_ONCE, CvSettings
from .errors import FitError
from .owned import release_to_owner
from .pairs import (
    CONCEPT_HEAD,
    CONCEPT_OWN_ROLES,
    KEYWORD_AGENT_ROLES,
    KEYWORD_HEAD,
    KEYWORD_OWN_ROLES,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
    KIND_OWN,
    KIND_OWN_WRONG_FOLDER,
    REFERENCE_HEAD,
    PairRow,
)
from .replicas import collapse
from .result import DEV, EPS, TEST, FitResult, not_run
from .soft import cut_curve, loosest_cut

LOGISTIC = "logistic"  # protocol-bound: the only calibrator family this fit builds (`router.calibrator.kind`)
SCHEMA_ID = "router_calibrator.v0"  # protocol-bound: the artifact format id
NAMES = (
    "router.calibrator",
    "router.present",
    "router.absent",
    "router.candidate",
    "router.keyword_present",
    "router.candidate_strong",  # T-CANDKEYS: appended, so every index above is unchanged
)
# T-REFFALLBACK (decision 292): the reference branch's results, artifact format and cut keys (`router.reference.*`)
REFERENCE_NAMES = (
    "router.reference.calibrator",
    "router.reference.present",
    "router.reference.absent",
    "router.reference.candidate",
)
# protocol-bound: `router/calibrator.py` REFERENCE_SCHEMA_ID
REFERENCE_SCHEMA_ID = "router_reference_calibrator.v0"
REFERENCE_CUT_KEYS = ("present_p_min", "absent_p_max", "absent_proto_cos_max", "candidate_p_min")
REFERENCE_NOTE = (
    "reference branch (decision 292): head and cuts fitted only on the pairs whose concept has references; every other pair "
    "keeps router.calibrator and its cuts, fitted as without references. S8 still applies the one router.candidate_strong_p_min "
    "and router.absent_p_max to every pair (known limit until T-REFFALLBACK-2)"
)
# the folds scope, external fits and `combine` with router.reference are not built yet (PM answer 2 of T-REFFALLBACK)
REFERENCE_PHASE2 = (
    "router.reference (decision 292) is fitted in the split scope only: {what} with the reference branch is T-REFFALLBACK-2; "
    "remove router.reference or use fit.cv.confirm_scope `test_split`"
)
CANDIDATE_STRONG_NOTE = (
    "candidate_strong_p_min (T-CANDKEYS, decision 242): cut on the candidate pairs only (mostly absent: see the counts), the "
    "population whose probability S8 compares to it, never on the own-concept pairs `present_p_min` is cut on; the "
    "precision is `router.precision_target`, and when no cut reaches it the key stays a sentinel and S8 sends the "
    "candidates that need score evidence to review"
)
NO_FAMILY_COMPARISON = (
    "only the logistic family is built (no tree trainer, no scikit-learn in the project environment): no calibrator-family "
    "comparison ran; a gradient-boosted comparison is a listed follow-up"
)
CONSTRUCTION_NOTE = (
    "labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what "
    "the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact "
    "visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)"
)
WRONG_FOLDER_NOTE = (
    "own-folder rows of an image the key places in another folder (`own_wrong_folder`, `keyword_own_wrong_folder`) are labelled "
    "absent under a pessimistic assumption: the key lists the sitting folder's other keywords as unknown, not absent, so an "
    "unknown tag counts as not visible here. A sibling topic that is in fact visible is counted wrong, so a false-accept rate "
    "measured on these rows is an upper bound"
)
_WRONG_FOLDER_ROLES = (
    KIND_OWN_WRONG_FOLDER,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
)  # protocol-bound: the pessimistic roles
USER_VERDICT_NOTE = (
    "T-LABELFIX: some own-folder rows of an image the key places in another folder were judged by the user (`label_source` "
    "`user_verdict`); their label is gold, not the pessimistic assumption of the wrong-folder note, so they are counted apart in "
    "`counts.keyword.by_role` (`<role>:user_verdict`) and the upper-bound statement does not cover them"
)
NO_OWN_NEGATIVES = (
    "no_own_population_negatives"  # protocol-bound: the refusal code of a head with no S6-time negatives
)
OWN_IMBALANCE_NOTE = (
    "keyword head (T-REFITFIX): trained, calibrated and gated on the own-concept keywords S6 scores; the `keyword_cross` rows "
    "are not fitted (counted in `cross_rows_not_fitted`). That population is mostly present, so the pooled ECE is carried by "
    "the present rows: read the per-role ECE in `counts.keyword.by_role` (the absent own-folder rows are the weak spot) before "
    "trusting the probability of a low-ranked keyword"
)
KEYWORD_AGENT_NOTE = (
    "keyword head with agent labels (T-022d, decision 182): rows of `keyword_own_agent` are own-folder keywords of "
    "multi-keyword folders labelled visible or not visible by the agent judges, so on those rows the test ECE measures "
    "agreement with the agents, not with ground truth; `keyword_own_gold` rows keep gold's label; `keyword_cross` rows (construction "
    "negatives) are not fitted since T-REFITFIX. `counts.keyword.by_role` gives the class counts and the test ECE of each role apart"
)


@dataclass(frozen=True)
class HeadFit:
    features: tuple[str, ...]
    fill: dict[str, float]
    coef: tuple[float, ...]
    intercept: float
    rel: Reliability
    ok: bool  # the test-split calibration check passed

    def matrix(self, rows: Sequence[PairRow]) -> np.ndarray:
        x = np.array([r.features for r in rows], dtype=np.float64).reshape(len(rows), len(self.features))
        for j, name in enumerate(self.features):
            if name in self.fill:
                col = x[:, j]
                col[np.isnan(col)] = self.fill[name]
        return x

    def predict(self, rows: Sequence[PairRow]) -> np.ndarray:
        out: np.ndarray = predict_logistic(Logistic(self.coef, self.intercept, 0), self.matrix(rows))
        return out


def _fill_and_fit(name: str, names: tuple[str, ...], dev: Sequence[PairRow], s: CalSettings) -> HeadFit | str:
    """The ridge head fitted on `dev` rows (the fill values of the nullable features are their dev medians), or why not."""
    fill: dict[str, float] = {}
    for j, feature in enumerate(names):
        if feature in NULLABLE:
            seen = [r.features[j] for r in dev if not math.isnan(r.features[j])]
            if not seen:
                return f"{name} head: feature {feature!r} is null on every dev pair, so it has no fill value"
            fill[feature] = float(np.median(seen))
    shell = HeadFit(names, fill, (), 0.0, Reliability(0.0, 0.0, 0.0, ()), False)
    try:
        model = fit_logistic(
            shell.matrix(dev),
            [r.label for r in dev],
            l2=s.l2,
            max_iter=s.max_iter,
            tolerance=s.tolerance,
        )
    except CalibrationRefused as exc:
        return f"{name} head: {exc}"
    return HeadFit(names, fill, model.coef, model.intercept, shell.rel, False)


def own_population(head: str, rows: Sequence[PairRow]) -> list[PairRow]:
    """The rows that look like what S6 asks the head: the own concept of an image (concept head) or the keywords of the own
    concept (keyword head). Candidate and cross-concept rows are construction rows S6 never scores through that head."""
    roles = CONCEPT_OWN_ROLES if head == CONCEPT_HEAD else KEYWORD_OWN_ROLES
    return [r for r in rows if r.role in roles]


def keyword_rows(pairs: Sequence[PairRow]) -> tuple[list[PairRow], dict[str, int]]:
    """The keyword head's rows (T-REFITFIX): the own concept's keywords S6 scores, and how many cross rows left the fit.
    The head is trained, calibrated and gated on this population only; one function for the split and the folds scope, so
    neither can fit or gate on rows S6 never scores (a pooled mix with 84% cross rows calibrated the wrong population)."""
    every = [r for r in pairs if r.head == KEYWORD_HEAD]
    own = own_population(KEYWORD_HEAD, every)
    left_out = {
        split: sum(1 for r in every if r.split == split) - sum(1 for r in own if r.split == split)
        for split in (DEV, TEST)
    }
    return own, left_out


def own_negatives_reason(head: str, rows: Sequence[PairRow], s: CalSettings) -> str | None:
    """Why a head is refused: its S6-time population has fewer than `ground_truth.min_items_per_class` negatives on `dev` or
    on `test`. A head fitted without them has never seen what it must reject there (the fit would learn the label from a
    flag or a prior that S6 never reproduces), so its probabilities cannot be trusted on the population S6 asks."""
    own = own_population(head, rows)
    for split in (DEV, TEST):
        n = sum(1 for r in own if r.split == split and r.label is False)
        if n < s.min_items_per_class:
            return (
                f"{head} head: {NO_OWN_NEGATIVES}: {n} negative own-population rows on {split}, fewer than "
                f"ground_truth.min_items_per_class {s.min_items_per_class}"
            )
    return None


def _fit_head(
    name: str, names: tuple[str, ...], rows: Sequence[PairRow], s: CalSettings
) -> tuple[HeadFit | None, str, dict[str, Any]]:
    dev = [r for r in rows if r.split == DEV]
    test = [r for r in rows if r.split == TEST]
    counts: dict[str, Any] = {
        f"{split}_{kind}": sum(1 for r in part if r.label is flag)
        for split, part in ((DEV, dev), (TEST, test))
        for kind, flag in (("present", True), ("absent", False))
    }
    # the own-population refusal first: the keyword head's rows are the own rows now, so the class-count check below would
    # shadow its code with the same floor on the same rows (T-REFITFIX)
    no_negatives = own_negatives_reason(name, rows, s)
    if no_negatives is not None:
        return None, no_negatives, counts
    small = small_reason([(0.0, r.label) for r in dev], [(0.0, r.label) for r in test], s, f"{name} head")
    if small is not None:
        return None, small, counts
    fitted = _fill_and_fit(name, names, dev, s)
    if isinstance(fitted, str):
        return None, fitted, counts
    fill, model = fitted.fill, fitted
    try:
        p_test = fitted.predict(test)
        rel = reliability(
            p_test,
            [r.label for r in test],
            bins=s.reliability_bins,
            resamples=s.bootstrap_resamples,
            seed=s.seed,
            method=s.interval_method,
            confidence=s.confidence,
        )
    except CalibrationRefused as exc:
        return None, f"{name} head: {exc}", counts
    ok = ece_confirms(rel, s.ece_max, s.confirm)
    counts.update({"test_ece": rel.ece, "test_ece_lower": rel.lower, "test_ece_upper": rel.upper})
    return HeadFit(names, fill, model.coef, model.intercept, rel, ok), "", counts


def _head_doc(h: HeadFit) -> dict[str, Any]:
    return {
        "features": list(h.features),
        "fill": dict(h.fill),
        "coef": list(h.coef),
        "intercept": h.intercept,
    }


def _pessimistic(r: PairRow) -> bool:
    """A row whose label is the pessimistic negative of `WRONG_FOLDER_NOTE` (a role of the sitting-folder family whose label no
    user verdict set); a verdict-confirmed one is gold (T-LABELFIX)."""
    return r.role in _WRONG_FOLDER_ROLES and not r.label_source


def _role_key(r: PairRow) -> str:
    """The role a row is counted under in `by_role`: a wrong-folder role a user verdict confirmed is counted apart
    (`<role>:user_verdict`), as the VLM side counts population `user_verdict`; every other row keeps its role. Counting only."""
    return f"{r.role}:{r.label_source}" if r.role in _WRONG_FOLDER_ROLES and r.label_source else r.role


def _by_role(
    rows: Sequence[PairRow], p: np.ndarray, s: CalSettings, splits: tuple[str, ...] = (DEV, TEST)
) -> dict[str, Any]:
    """The keyword head's class counts and test-split calibration per row role (T-022d), so an ECE carried by the cross rows is
    visible next to the own-folder rows the agents labelled. Only built when the rows have more than the plain `keyword` role.
    A role whose test rows cannot give an ECE says why instead of a number."""
    roles = sorted({_role_key(r) for r in rows})
    if roles == [KIND_KEYWORD]:
        return {}
    out: dict[str, Any] = {}
    for role in roles:
        part = [(r, float(v)) for r, v in zip(rows, p, strict=True) if _role_key(r) == role]
        entry: dict[str, Any] = {
            f"{split}_{kind}": sum(1 for r, _ in part if r.split == split and r.label is flag)
            for split in splits
            for kind, flag in (("present", True), ("absent", False))
        }
        test = [(v, r.label) for r, v in part if r.split == TEST]
        if test:
            try:
                rel = reliability(
                    [v for v, _ in test],
                    [y for _, y in test],
                    bins=s.reliability_bins,
                    resamples=s.bootstrap_resamples,
                    seed=s.seed,
                    method=s.interval_method,
                    confidence=s.confidence,
                )
                entry.update({"test_ece": rel.ece, "test_ece_lower": rel.lower, "test_ece_upper": rel.upper})
            except CalibrationRefused as exc:
                entry["test_ece"] = f"not computed: {exc}"
        else:
            entry["test_ece"] = "not computed: no test rows of this role"
        out[role] = entry
    return out


def _points(rows: Sequence[PairRow], p: np.ndarray, split: str, role: str | None = None) -> list[Point]:
    return [
        (float(v), r.label)
        for r, v in zip(rows, p, strict=True)
        if r.split == split and (role is None or r.role == role)
    ]


def fit_router(
    s: CalSettings,
    pairs: Sequence[PairRow],
    info: Mapping[str, Any],
    cv: CvSettings | None = None,
    *,
    parent: PoolDeadline | None = None,
    lease: Callable[[], AbstractContextManager[None]] | None = None,
) -> list[FitResult]:
    """The five results of the router shard. `info["embedding_model_id"]` names the model S3 scored with. `cv` (T-FITCV)
    names the confirmation scope and the replicated-row rule; `None` is the defaults: every row, confirmed on `test`."""
    assert s.precision_target is not None, "the router fit reads router.precision_target"
    replicated: dict[str, Any] | None = None
    if cv is not None and cv.replicated_rows == REPLICATED_ONCE:
        pairs, replicated = collapse(pairs)
    if cv is not None and cv.by_folds:
        if s.reference_features is not None:
            raise FitError(REFERENCE_PHASE2.format(what="fit.cv.confirm_scope `folds`"))
        from .cv import fit_router_folds  # imported here: cv.py builds on this module's helpers

        results = fit_router_folds(s, pairs, info, cv, parent=parent, lease=lease)
    else:
        results = _fit_router_split(s, [r for r in pairs if r.head != REFERENCE_HEAD], info)
    results = keep_bands_ordered(s, results)
    if s.reference_features is not None:
        results = [*results, *_fit_reference(s, [r for r in pairs if r.head == REFERENCE_HEAD], info)]
    # decisions 253 and 256: `combine` alone adopts candidate_strong_p_min; the gold cut stays in the record as evidence
    results = release_to_owner(results)
    if replicated is None:
        return results
    note = (
        f"fit.replicated_rows is `once`: {replicated['rows_before']} rows became {replicated['rows_after']} "
        f"(one per head, role, image and concept); {replicated['pairs_with_differing_features']} of "
        f"{replicated['pairs']} kept pairs had copies whose features or label differ (the first copy in scenario order "
        "is kept)"
    )
    first = results[0]
    counts = {**first.counts, "replicated_rows": replicated}
    return [replace(first, counts=counts, notes=(*first.notes, note)), *results[1:]]


def _fit_router_split(
    s: CalSettings, pairs: Sequence[PairRow], info: Mapping[str, Any], *, gate_calibration: bool = True
) -> list[FitResult]:
    """The fit of today: head and cuts on `dev`, confirmed on `test`. `gate_calibration=False` (the folds scope) leaves the
    ECE check to the caller: the head is still fitted and its ECE reported, but a failing ECE does not stop the cuts."""
    assert s.precision_target is not None, "the router fit reads router.precision_target"
    concept = [r for r in pairs if r.head == CONCEPT_HEAD]
    keyword, not_fitted = keyword_rows(pairs)
    c_fit, c_why, c_counts = _fit_head("concept", s.features, concept, s)
    k_fit, k_why, k_counts = _fit_head("keyword", s.keyword_features, keyword, s)
    k_counts["cross_rows_not_fitted"] = {DEV: not_fitted[DEV], TEST: not_fitted[TEST]}
    counts = {"concept": c_counts, "keyword": k_counts}
    roles = _by_role(keyword, k_fit.predict(keyword), s) if k_fit is not None else {}
    if roles:
        k_counts["by_role"] = roles
    tables = {
        f"reliability_router_{name}_test": tuple(h.rel.rows)
        for name, h in (("concept", c_fit), ("keyword", k_fit))
        if h is not None
    }
    notes: tuple[str, ...] = (NO_FAMILY_COMPARISON, CONSTRUCTION_NOTE)
    notes = (*notes, *role_notes(concept, keyword, roles))
    target = {
        "ece_max": s.ece_max,
        "confirm": s.confirm,
        "reliability_bins": s.reliability_bins,
        "bootstrap_resamples": s.bootstrap_resamples,
        "min_items_per_class": s.min_items_per_class,
    }
    failures = [why for why in (c_why, k_why) if why]
    for name, h in (("concept", c_fit), ("keyword", k_fit)):
        if gate_calibration and h is not None and not h.ok:
            failures.append(
                f"{name} head: test-split ECE {h.rel.ece:.4f} (interval [{h.rel.lower:.4f}, {h.rel.upper:.4f}]) "
                f"fails fit.calibration.ece_max {s.ece_max} by the `{s.confirm}` rule"
            )
    if failures or c_fit is None or k_fit is None:
        reason = "; ".join(failures)
        why_cuts = "the calibrator was not fitted: " + reason
        return [
            not_run(NAMES[0], reason, target=target, counts=counts, notes=notes, tables=tables),
            *(not_run(n, why_cuts) for n in NAMES[1:]),
        ]
    doc = {
        "schema": SCHEMA_ID,
        "kind": LOGISTIC,
        "identity": {
            "embedding_model_id": str(info["embedding_model_id"]),
            "fit_id": "",
            "evidence_report": "",
            # decision 292: never `reference_ann` here; the no-reference head is fitted on the rows of a run without
            # references, so its bytes (and hash) are that run's; the reference artifact carries the toggle
        },
        "heads": {"concept": _head_doc(c_fit), "keyword": _head_doc(k_fit)},
    }
    calibrator = FitResult(
        NAMES[0],
        "fitted",
        "ridge logistic regression per head fitted on dev; calibration on test within the ECE bound",
        values={"router.calibrator.kind": LOGISTIC, "router.calibrator.artifact": s.router_artifact},
        target=target,
        counts=counts,
        notes=(
            *notes,
            f"test ECE concept {c_fit.rel.ece:.4f} [{c_fit.rel.lower:.4f}, {c_fit.rel.upper:.4f}], keyword "
            f"{k_fit.rel.ece:.4f} [{k_fit.rel.lower:.4f}, {k_fit.rel.upper:.4f}]; bound {s.ece_max} is a design value "
            "(`fit.calibration.ece_max`, not a measurement)",
        ),
        tables=tables,
        artifacts={s.router_artifact: doc},
    )
    p = c_fit.predict(concept)
    both = [(float(v), r) for r, v in zip(concept, p, strict=True)]
    dev: list[Point] = [(v, r.label) for v, r in both if r.split == DEV]
    test: list[Point] = [(v, r.label) for v, r in both if r.split == TEST]
    present = precision_cut(
        NAMES[1],
        "router.present_p_min",
        dev,
        test,
        s.precision_target,
        s,
        what="router_present",
        notes=(CONSTRUCTION_NOTE,),
    )
    return [
        calibrator,
        present,
        _absent(s, concept, p, present),
        _candidate(s, concept, p),
        _keyword(s, keyword, k_fit),
        _candidate_strong(s, concept, p),
    ]


def _as_reference(r: FitResult, name: str) -> FitResult:
    """A cut result of the shared cut code renamed to the reference branch: its name and its `router.<key>` values."""
    values = {
        f"router.reference.{k.removeprefix('router.')}"
        if k.removeprefix("router.") in REFERENCE_CUT_KEYS
        else k: v
        for k, v in r.values.items()
    }
    return replace(r, name=name, values=values)


def _fit_reference(s: CalSettings, rows: Sequence[PairRow], info: Mapping[str, Any]) -> list[FitResult]:
    """Decision 292 (T-REFFALLBACK): the reference head and its cuts (present, absent, candidate), fitted on `rows`, the
    pairs whose concept has references only (`REFERENCE_HEAD`), with the same head and cut code as the no-reference branch.
    The cuts are bounded by this branch alone: the held no-reference cuts bound the other branch (`keep_bands_ordered`)."""
    assert s.reference_features is not None and s.reference_artifact is not None
    assert s.precision_target is not None, "the router fit reads router.precision_target"
    # the absent cap reads the held present cut; the held keys are the no-reference branch's, so this view drops them
    rs = replace(
        s,
        held_present_p_min=None,
        held_present_problem=None,
        held_absent_p_max=None,
        held_absent_problem=None,
    )
    fit, why, counts = _fit_head(CONCEPT_HEAD, s.reference_features, rows, rs)
    target = {
        "ece_max": s.ece_max,
        "confirm": s.confirm,
        "reliability_bins": s.reliability_bins,
        "bootstrap_resamples": s.bootstrap_resamples,
        "min_items_per_class": s.min_items_per_class,
    }
    tables = {} if fit is None else {"reliability_router_reference_test": tuple(fit.rel.rows)}
    notes = (NO_FAMILY_COMPARISON, CONSTRUCTION_NOTE, REFERENCE_NOTE)
    if fit is not None and not fit.ok:
        why = (
            f"test-split ECE {fit.rel.ece:.4f} (interval [{fit.rel.lower:.4f}, {fit.rel.upper:.4f}]) fails "
            f"fit.calibration.ece_max {s.ece_max} by the `{s.confirm}` rule"
        )
    if fit is None or why:
        reason = f"reference head (pairs whose concept has references): {why}"
        return [
            not_run(REFERENCE_NAMES[0], reason, target=target, counts=counts, notes=notes, tables=tables),
            *(not_run(n, "the reference calibrator was not fitted: " + reason) for n in REFERENCE_NAMES[1:]),
        ]
    doc = {
        "schema": REFERENCE_SCHEMA_ID,
        "kind": LOGISTIC,
        "identity": {
            "embedding_model_id": str(info["embedding_model_id"]),
            "fit_id": "",
            "evidence_report": "",
            "reference_ann": bool(s.reference_ann),
        },
        "heads": {"concept": _head_doc(fit)},
    }
    calibrator = FitResult(
        REFERENCE_NAMES[0],
        "fitted",
        "ridge logistic regression fitted on dev pairs whose concept has references; calibration on test within the ECE bound",
        values={"router.reference.artifact": s.reference_artifact},
        target=target,
        counts=counts,
        notes=(
            *notes,
            f"test ECE {fit.rel.ece:.4f} [{fit.rel.lower:.4f}, {fit.rel.upper:.4f}]; bound {s.ece_max} is a design value",
        ),
        tables=tables,
        artifacts={s.reference_artifact: doc},
    )
    p = fit.predict(rows)
    both = [(float(v), r) for r, v in zip(rows, p, strict=True)]
    dev: list[Point] = [(v, r.label) for v, r in both if r.split == DEV]
    test: list[Point] = [(v, r.label) for v, r in both if r.split == TEST]
    # under the shared key first: `absent_cuts` caps the absent cut below this run's `router.present_p_min` value
    present = precision_cut(
        NAMES[1],
        "router.present_p_min",
        dev,
        test,
        s.precision_target,
        rs,
        what="router_reference_present",
        notes=(CONSTRUCTION_NOTE, REFERENCE_NOTE),
    )
    return [
        calibrator,
        _as_reference(present, REFERENCE_NAMES[1]),
        _as_reference(_absent(rs, rows, p, present), REFERENCE_NAMES[2]),
        _as_reference(_candidate(rs, rows, p), REFERENCE_NAMES[3]),
    ]


@dataclass(frozen=True)
class AbsentCuts:
    """What `_absent` measured on the own population: both cuts, the cap that bounded the p cut, the joint loss of present
    pairs and, per split, how many own pairs each signal catches (so a report can say whether p is independent evidence)."""

    p_cut: RecallCut
    c_cut: RecallCut
    limit: float
    limit_source: str
    dev: list[Point]
    test: list[Point]
    joint: dict[str, tuple[int, int]]
    signals: dict[str, dict[str, int]]


def own_present_limit(s: CalSettings, dev: Sequence[Point]) -> float | None:
    """The loosest dev cut of the own population whose precision reaches `router.precision_target`: the present edge S6 sees
    for an own pair. Its held-out confirmation is not asked (the folds scope capped its absent limit the same way): a lower
    cap only narrows the absent band. Derived in the fit and never written; None when no dev cut reaches the target."""
    assert s.precision_target is not None
    chosen = loosest_cut(cut_curve(dev), s.precision_target)
    return None if chosen is None else chosen.cut


def _signal_counts(
    own: Sequence[tuple[PairRow, float]], split: str, p_cut: float, c_cut: float, limit: float
) -> dict[str, int]:
    """On the own pairs of `split`: the absent ones each signal catches alone and both together, and the pairs whose p lies
    between the absent cut and the cap (there p separates nothing: only the prototype signal can)."""
    rows = [(r, v) for r, v in own if r.split == split]
    absent = [(r, v) for r, v in rows if not r.label]
    by_p = [(r, v) for r, v in absent if v <= p_cut]
    by_proto = [(r, v) for r, v in absent if r.proto is not None and r.proto <= c_cut]
    both = [(r, v) for r, v in by_p if r.proto is not None and r.proto <= c_cut]
    between = [(r, v) for r, v in rows if p_cut < v < limit]
    return {
        "own_pairs": len(rows),
        "absent_pairs": len(absent),
        "caught_by_p": len(by_p),
        "caught_by_prototype": len(by_proto),
        "caught_by_both": len(both),
        "between_cut_and_limit": len(between),
        "between_present": sum(1 for r, _ in between if r.label),
        "between_absent": sum(1 for r, _ in between if not r.label),
    }


def absent_cuts(
    s: CalSettings, concept: Sequence[PairRow], p: np.ndarray, present: FitResult
) -> AbsentCuts | str:
    """`absent_p_max` and `absent_proto_cos_max` on the population S6 applies them to (T-ABSPOP): the own pair, so the roles
    `own` and `own_wrong_folder`, never the candidate rows (97% absent, they pulled the cut to a probability no own pair
    reaches). Each cut by the recall rule, then both together (R-001: two signals agree). The p cut stays strictly below the
    own-population present cut and below an adopted `present_p_min`, so the bands cannot overlap. Returns why not as text."""
    own = [(r, float(v)) for r, v in zip(concept, p, strict=True) if r.role in CONCEPT_OWN_ROLES]
    dev = [(v, r.label) for r, v in own if r.split == DEV]
    test = [(v, r.label) for r, v in own if r.split == TEST]
    # the prototype cut keeps its population: present own pairs that have a prototype cosine (its confirmation is out of scope)
    has_proto = [(r, v) for r, v in own if r.role == KIND_OWN and r.proto is not None]
    dev_proto: list[Point] = [
        (r.proto, r.label) for r, _ in has_proto if r.split == DEV and r.proto is not None
    ]
    test_proto: list[Point] = [
        (r.proto, r.label) for r, _ in has_proto if r.split == TEST and r.proto is not None
    ]
    small = small_reason(dev, test, s, "absent_p_max")
    if small is None:
        for name, pts in (("dev", dev_proto), ("test", test_proto)):
            if sum(1 for _, label in pts if label) < s.min_items_per_class:
                small = (
                    f"absent_proto_cos_max, {name}: fewer than ground_truth.min_items_per_class "
                    f"{s.min_items_per_class} present own pairs with a prototype cosine"
                )
    if small is not None:
        return small
    own_cut = own_present_limit(s, dev)
    if own_cut is None:
        return (
            f"no observed dev cut of the own population reaches router.precision_target {s.precision_target}: "
            "absent_p_max has no present edge to stay below"
        )
    if s.held_present_problem is not None:
        return f"{s.held_present_problem}: absent_p_max has no present bound to stay below"
    # three bounds, the tightest wins: the derived own-population cut, the present cut adopted in this run, and the present
    # cut the profile already holds from an earlier fit (the merge keeps it when this run does not adopt a new one)
    caps = [(own_cut, "own-population dev present cut")]
    adopted = present.values.get("router.present_p_min")
    if adopted is not None:
        caps.append((adopted, "adopted router.present_p_min"))
    if s.held_present_p_min is not None:
        caps.append((s.held_present_p_min, "router.present_p_min held by the overlay"))
    limit, source = min(caps)
    p_cut = recall_cut(
        dev, test, below=True, s=s, limit=limit
    )  # strictly below the limit: no overlap (S6 load rule)
    c_cut = recall_cut(dev_proto, test_proto, below=True, s=s)
    if p_cut.reason or c_cut.reason:
        return f"absent_p_max: {p_cut.reason or 'ok'}; absent_proto_cos_max: {c_cut.reason or 'ok'}"
    joint = {
        split: (
            sum(
                1
                for r, v in has_proto
                if r.split == split and r.label and v <= p_cut.value and (r.proto or 0.0) <= c_cut.value
            ),
            sum(1 for r, _ in has_proto if r.split == split and r.label),
        )
        for split in (DEV, TEST)
    }
    signals = {split: _signal_counts(own, split, p_cut.value, c_cut.value, limit) for split in (DEV, TEST)}
    return AbsentCuts(p_cut, c_cut, limit, source, dev, test, joint, signals)


def _absent(s: CalSettings, concept: Sequence[PairRow], p: np.ndarray, present: FitResult) -> FitResult:
    """The `router.absent` result: the cuts of `absent_cuts`, the joint guard, the dev/test confirmation."""
    got = absent_cuts(s, concept, p, present)
    if isinstance(got, str):
        return not_run(NAMES[2], got)
    p_cut, c_cut, joint = got.p_cut, got.c_cut, got.joint
    allowed = {split: math.floor((1 - s.recall_target) * n + EPS) for split, (_, n) in joint.items()}
    if any(joint[sp][0] > allowed[sp] for sp in joint):
        return not_run(NAMES[2], f"the two absent signals together lose too many present items: {joint}")
    first = recall_result(
        NAMES[2],
        {"router.absent_p_max": p_cut.value, "router.absent_proto_cos_max": c_cut.value},
        p_cut,
        got.dev,
        got.test,
        s,
        what="router_absent_p_max",
        below=True,
        notes=(
            CONSTRUCTION_NOTE,
            f"absent_p_max {p_cut.value:.6g} is cut on the own pairs S6 scores (roles {', '.join(CONCEPT_OWN_ROLES)}; "
            f"candidate rows excluded), capped below {got.limit:.6g} ({got.limit_source})",
            f"absent_proto_cos_max {c_cut.value:.6g}: present own pairs kept on dev {c_cut.dev_kept[0]}/{c_cut.dev_kept[1]}, "
            f"on test {c_cut.test_kept[0]}/{c_cut.test_kept[1]}, confirmed {c_cut.confirmed}; both signals together lose "
            f"{joint[DEV][0]}/{joint[DEV][1]} (dev) and {joint[TEST][0]}/{joint[TEST][1]} (test) present own pairs. Gold has "
            "no absent own pair, so the benefit of the prototype signal is not measured, only its guard",
            f"signals on the own pairs, dev {got.signals[DEV]}, test {got.signals[TEST]}: own pairs between the absent cut "
            "and the cap are separated by the prototype signal alone",
        ),
    )
    if first.adopted and not c_cut.confirmed:
        return not_run(NAMES[2], f"absent_proto_cos_max {c_cut.value:.6g} is not confirmed on test")
    return first


def keep_bands_ordered(s: CalSettings, results: list[FitResult]) -> list[FitResult]:
    """The one pair of band keys the profile orders (`router_bands`, `profile/rules.py:518`): `absent_p_max` below
    `present_p_min`. The merged profile holds a key this run does not adopt (an earlier fit's value), so a value adopted
    here must sit on the right side of the held one, or the reload refuses the overlay and restores it. The absent cut is
    already capped by the held present cut; this final check covers the other direction (a new present cut at or below a held
    absent cut) and the folds scope, where the confirmed statuses are known only at the end. The side that breaks the order
    becomes `not_run` with the reason; nothing is moved or loosened. It errs toward not adopting: a held key that the merge
    would release anyway (same scenarios, not adopted) still counts, and the next run is free of it."""
    by_name = {r.name: r for r in results}
    present, absent = by_name.get(NAMES[1]), by_name.get(NAMES[2])
    if present is None or absent is None:
        return results
    new_present = present.values.get("router.present_p_min") if present.adopted else None
    new_absent = absent.values.get("router.absent_p_max") if absent.adopted else None
    refused: dict[str, str] = {}
    if new_present is not None and new_absent is None:
        if s.held_absent_problem is not None:
            refused[NAMES[1]] = f"{s.held_absent_problem}: present_p_min cannot be kept above it"
        elif s.held_absent_p_max is not None and s.held_absent_p_max >= new_present:
            refused[NAMES[1]] = (
                f"present_p_min {new_present:.6g} is not above router.absent_p_max {s.held_absent_p_max:.6g} that the "
                "overlay holds from an earlier fit and this run does not replace (router_bands)"
            )
    if new_absent is not None and new_present is None:
        if s.held_present_problem is not None:
            refused[NAMES[2]] = f"{s.held_present_problem}: absent_p_max cannot be kept below it"
        elif s.held_present_p_min is not None and new_absent >= s.held_present_p_min:
            refused[NAMES[2]] = (
                f"absent_p_max {new_absent:.6g} is not below router.present_p_min {s.held_present_p_min:.6g} that the "
                "overlay holds from an earlier fit and this run does not replace (router_bands)"
            )
    return [not_run(r.name, refused[r.name]) if r.name in refused else r for r in results]


def _candidate(s: CalSettings, concept: Sequence[PairRow], p: np.ndarray) -> FitResult:
    """`candidate_p_min` by the recall rule on the candidate pairs, against `router.candidate_recall_target` (decisions 244,
    246), not `decision.recall_target`."""
    assert s.candidate_recall_target is not None, "the router fit reads router.candidate_recall_target"
    dev = _points(concept, p, DEV, KIND_CANDIDATE)
    test = _points(concept, p, TEST, KIND_CANDIDATE)
    small = small_reason(dev, test, s, "candidate_p_min")
    if small is not None:
        return not_run(NAMES[3], small)
    cut = recall_cut(dev, test, below=False, s=s, target=s.candidate_recall_target)
    return recall_result(
        NAMES[3],
        {"router.candidate_p_min": cut.value},
        cut,
        dev,
        test,
        s,
        what="router_candidate_p_min",
        below=False,
        notes=(CONSTRUCTION_NOTE,),
        recall=s.candidate_recall_target,
        recall_key="router.candidate_recall_target",
    )


def _candidate_strong(s: CalSettings, concept: Sequence[PairRow], p: np.ndarray) -> FitResult:
    """`candidate_strong_p_min` (T-CANDKEYS, decision 242): S8's evidence for a retag, a precision cut on the candidate
    population (the roles `candidate`: what S8 compares), at `router.precision_target`, confirmed on `test`. The key stays a
    sentinel when no cut reaches the target or the test split does not confirm it (R-004: no looser target)."""
    assert s.precision_target is not None
    return precision_cut(
        NAMES[5],
        "router.candidate_strong_p_min",
        _points(concept, p, DEV, KIND_CANDIDATE),
        _points(concept, p, TEST, KIND_CANDIDATE),
        s.precision_target,
        s,
        what="router_candidate_strong",
        notes=(CONSTRUCTION_NOTE, CANDIDATE_STRONG_NOTE),
    )


def _keyword(s: CalSettings, keyword: Sequence[PairRow], head: HeadFit) -> FitResult:
    """`keyword_present_p_min`, cut on the S6 population only (the own concept's keywords): the cross rows are 94% negative
    in the fit and S6 never scores them, so a cut on the mix sits on a probability scale S6 does not see."""
    assert s.precision_target is not None
    own = own_population(KEYWORD_HEAD, keyword)
    p = head.predict(own)
    return precision_cut(
        NAMES[4],
        "router.keyword_present_p_min",
        _points(own, p, DEV),
        _points(own, p, TEST),
        s.precision_target,
        s,
        what="router_keyword_present",
        notes=(CONSTRUCTION_NOTE, WRONG_FOLDER_NOTE),
    )


def role_notes(
    concept: Sequence[PairRow], keyword: Sequence[PairRow], roles: Mapping[str, Any]
) -> tuple[str, ...]:
    """The labelling notes of the roles the rows actually hold (one place for the split fit and the folds scope)."""
    out: list[str] = []
    if keyword:
        out.append(OWN_IMBALANCE_NOTE)
    if any(r in roles for r in KEYWORD_AGENT_ROLES):
        out.append(KEYWORD_AGENT_NOTE)
    everyone = (*concept, *keyword)
    if any(_pessimistic(r) for r in everyone):
        out.append(WRONG_FOLDER_NOTE)
    if any(r.role in _WRONG_FOLDER_ROLES and r.label_source for r in everyone):
        out.append(USER_VERDICT_NOTE)
    return tuple(out)
