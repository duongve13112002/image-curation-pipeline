"""External validation of `router.candidate_strong_p_min` on a frozen head (T-CANDEXT, decisions 253 and 256, R-004, R-007).

The gold fit of the candidate-strong cut refits the head on the data it cuts, so a cut fitted on another dataset would sit on
another probability scale and could not be compared with it. Here the head is **frozen**: the adopted calibrator artifact
(`fit.external_validation.calibrator`, a data-root name) is loaded and applied as it is, never refitted. Its probability on
every candidate pair of the external scenarios is then cut by the same precision rule as gold (`router.precision_target`,
`precision_cut`), confirmed over `fit.folds.k` folds of whole `split_group`s: each fold's cut is chosen on the other folds and
scored on the held-out fold, and the value is confirmed when `fit.folds.min_confirming_folds` folds and the pooled held-out
counts confirm it (`fit.confirm`). Rows count once (`fit.replicated_rows: once`); both settings are required (a fit that would
count one confusable sibling many times, or confirm on one split, is refused).

The result is named `external.candidate_strong` and its value key is `external.candidate_strong_p_min`: not a profile key, so
nothing here can reach the overlay. `combine.py` (decision 256) turns two confirmed cuts into the one the profile holds.

Reported with the cut: the probability-scale shift of the frozen head on these rows (ECE of all concept rows and of the
candidate rows, the mean features per role, the mean probability against the observed rate), and a table per concept pair
(image folder, candidate concept): the rows, the positives, how many reach the cut, their precision and the highest
probability of an absent image. That table is what shows the confusable siblings.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

import numpy as np

from curation.router.artifact import load_json
from curation.router.calibrator import Calibrator, parse_calibrator
from curation.router.errors import CalibratorError
from curation.router.settings import RouterSettings

from .artifacts import _Shape
from .cal_cuts import Point, precision_cut
from .cal_settings import CalSettings
from .calibration import CalibrationRefused, ece_confirms, reliability
from .cv import CONFIRMED, FOLDS_TABLE, OUT_OF_FOLD, POINT_ESTIMATE, _outcome, _row
from .cv_settings import REPLICATED_ONCE, CvSettings
from .errors import FitConfigError, FitInputError
from .folds import assignment_digest, build_folds, groups_of_fold, weights_of
from .pairs import CONCEPT_HEAD, KIND_CANDIDATE, KIND_OWN, PairRow
from .replicas import collapse
from .result import FITTED, UNCONFIRMED, FitResult, meets, metric, not_run
from .settings import _bad, _block, _get

EXTERNAL_NAME = "external.candidate_strong"  # protocol-bound: the result name (never a profile experiment)
EXTERNAL_KEY = (
    "external.candidate_strong_p_min"  # protocol-bound: not a profile key, so no overlay can adopt it
)
PAIRS_TABLE = (
    "external_pairs_candidate_strong"  # protocol-bound: the Parquet export of the per-concept-pair table
)
PAIR_EXAMPLES = 10  # protocol-bound: how many confusable pairs the evidence names in text (a report length)
EXTERNAL_NOTE = (
    "external validation (T-CANDEXT, decision 253): the adopted calibrator is applied frozen, never refitted, so this cut is on "
    "the production probability scale; labels are the dataset's human labels (1 present, -1 absent as labelled, 0 unknown and "
    "excluded). A -1 means 'not labelled present', so a positive the dataset did not annotate counts as absent and makes "
    "the measured precision, hence the cut, conservative"
)


@dataclass(frozen=True)
class ExternalSettings:
    calibrator: str  # `fit.external_validation.calibrator`: a plain data-root artifact name

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ExternalSettings:
        fit = _block(values, "", "fit")
        if "external_validation" not in fit:
            raise FitConfigError(
                "fit.external_validation: missing; the external fit needs the frozen calibrator it applies"
            )
        block = _block(fit, "fit", "external_validation")
        unknown = sorted(set(block) - {"calibrator"})
        if unknown:
            raise _bad("fit.external_validation", f"unknown keys {unknown}")
        name = _get(block, "fit.external_validation", "calibrator")
        if not isinstance(name, str) or not name or any(c in name for c in "/\\:") or name in (".", ".."):
            raise _bad(
                "fit.external_validation.calibrator",
                f"must be a plain artifact name below the data root, got {name!r}",
            )
        return cls(name)

    @classmethod
    def from_config(cls, config: Any) -> ExternalSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        return {"calibrator": self.calibrator}


def load_frozen(store: Any, s: CalSettings, artifact: str, model_id: str) -> Calibrator:
    """The frozen calibrator, checked by the reader the S6 stage uses (schema, hash, features, embedding model)."""
    if s.reference_features is not None:
        from .router import REFERENCE_PHASE2

        raise FitInputError(REFERENCE_PHASE2.format(what="an external fit (fit.external_validation)"))
    try:
        doc = load_json(store, artifact, "fit.external_validation.calibrator", CalibratorError)
        shape = cast(
            RouterSettings,
            _Shape(str(doc.get("kind")), s.features, s.keyword_features, artifact),
        )
        return parse_calibrator(doc, shape, model_id=model_id)
    except CalibratorError as exc:
        raise FitInputError(f"fit.external_validation.calibrator {artifact!r}: {exc}") from exc


def _ece(p: np.ndarray, labels: Sequence[bool], s: CalSettings) -> dict[str, Any] | str:
    try:
        rel = reliability(
            p,
            labels,
            bins=s.reliability_bins,
            resamples=s.bootstrap_resamples,
            seed=s.seed,
            method=s.interval_method,
            confidence=s.confidence,
        )
    except CalibrationRefused as exc:
        return f"not computed: {exc}"
    return {
        "ece": rel.ece,
        "lower": rel.lower,
        "upper": rel.upper,
        "within_ece_max": ece_confirms(rel, s.ece_max, s.confirm),
    }


def _feature_means(rows: Sequence[PairRow], names: Sequence[str]) -> dict[str, float | None]:
    x = np.array([r.features for r in rows], dtype=np.float64).reshape(len(rows), len(names))
    out: dict[str, float | None] = {}
    for j, name in enumerate(names):
        seen = x[:, j][~np.isnan(x[:, j])]
        out[name] = float(seen.mean()) if seen.size else None
    return out


def pair_table(
    rows: Sequence[PairRow], p: np.ndarray, cut: float | None, folders: Mapping[tuple[str, str], str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The per-concept-pair table of the candidate rows at `cut` (None: no cut was found, nothing is flagged), and the names
    of the pairs where an absent image reaches the cut (the confusable siblings), most flagged absent images first."""
    agg: dict[tuple[str, str], dict[str, Any]] = {}
    for r, v in zip(rows, p, strict=True):
        entry = agg.setdefault(
            (folders.get((r.scenario, r.content_id), ""), r.concept_key),
            {"present": 0, "absent": 0, "flagged": 0, "flagged_present": 0, "max_p_absent": None},
        )
        entry["present" if r.label else "absent"] += 1
        if not r.label and (entry["max_p_absent"] is None or v > entry["max_p_absent"]):
            entry["max_p_absent"] = float(v)
        if cut is not None and v >= cut:
            entry["flagged"] += 1
            entry["flagged_present"] += int(r.label)
    table: list[dict[str, Any]] = []
    for (folder, key), e in sorted(agg.items()):
        words = json.loads(key)["keywords"] if key else []
        table.append(
            {
                "image_folder": folder,
                "candidate_keywords": json.dumps(words, ensure_ascii=False),
                "rows": e["present"] + e["absent"],
                "present": e["present"],
                "absent": e["absent"],
                "cut": cut,
                "flagged": e["flagged"],
                "flagged_present": e["flagged_present"],
                "precision": None if not e["flagged"] else e["flagged_present"] / e["flagged"],
                "max_p_absent": e["max_p_absent"],
            }
        )
    wrong = sorted(
        (t for t in table if t["flagged"] > t["flagged_present"]),
        key=lambda t: (-(t["flagged"] - t["flagged_present"]), t["image_folder"], t["candidate_keywords"]),
    )
    names = [
        f"{t['image_folder']} -> {t['candidate_keywords']}: {t['flagged'] - t['flagged_present']} absent of "
        f"{t['flagged']} flagged (highest absent p {t['max_p_absent']:.4g})"
        for t in wrong[:PAIR_EXAMPLES]
    ]
    return table, names


def fit_external(
    s: CalSettings,
    pairs: Sequence[PairRow],
    info: Mapping[str, Any],
    cv: CvSettings,
    frozen: Calibrator,
    artifact: str,
    folders: Mapping[tuple[str, str], str],
) -> FitResult:
    """The external cut of the candidate pairs under the frozen head (module docstring). `not_run` when no cut is confirmed."""
    if not cv.by_folds or cv.replicated_rows != REPLICATED_ONCE:
        raise FitConfigError(
            "the external fit needs fit.confirm_scope: folds and fit.replicated_rows: once (a sibling pair counted once per "
            "scenario, or confirmed on one split, would decide the cut)"
        )
    assert s.precision_target is not None and cv.folds is not None and cv.min_confirming_folds is not None
    k, need, goal = cv.folds, cv.min_confirming_folds, s.precision_target
    rows, replicated = collapse([r for r in pairs if r.head == CONCEPT_HEAD])
    if not rows:
        return not_run(EXTERNAL_NAME, "the external scenarios hold no concept pair")
    width = len(frozen.concept.features)
    p = frozen.concept.predict(
        np.array([r.features for r in rows], dtype=np.float64).reshape(len(rows), width)
    )
    fold_of = build_folds(weights_of([(r.group, r.content_id) for r in rows]), k, cv.seed)
    candidates = [i for i, r in enumerate(rows) if r.role == KIND_CANDIDATE]
    held_target = {"precision_min": goal, "confirm": s.confirm, "min_items_per_class": s.min_items_per_class}
    outcomes = []
    for f in range(k):
        dev: list[Point] = [(float(p[i]), rows[i].label) for i in candidates if fold_of[rows[i].group] != f]
        held: list[Point] = [(float(p[i]), rows[i].label) for i in candidates if fold_of[rows[i].group] == f]
        outcomes.append(
            _outcome(
                EXTERNAL_NAME,
                f,
                precision_cut(
                    EXTERNAL_NAME, EXTERNAL_KEY, dev, held, goal, s, what="external_candidate_strong"
                ),
            )
        )
    all_points: list[Point] = [(float(p[i]), rows[i].label) for i in candidates]
    # the shipped cut: every candidate row plays dev and test, so it reads the point estimate (the rule that picks a cut);
    # the confirmation is the folds' (held-out rows, each fold's own cut), as in `cv.fit_router_folds`
    shipped = precision_cut(
        EXTERNAL_NAME,
        EXTERNAL_KEY,
        all_points,
        all_points,
        goal,
        replace(s, confirm=POINT_ESTIMATE),
        what="external_candidate_strong",
    )
    confirming = sum(1 for o in outcomes if o.status == CONFIRMED)
    got = [o for o in outcomes if o.k is not None and o.n is not None]
    total_k, total_n = sum(o.k or 0 for o in got), sum(o.n or 0 for o in got)
    pooled_ok = meets(total_k, total_n, goal, s.confirm, s.interval_method, s.confidence)
    cut = shipped.values.get(EXTERNAL_KEY)
    table, siblings = pair_table(
        [rows[i] for i in candidates], np.array([p[i] for i in candidates], dtype=np.float64), cut, folders
    )
    own = [i for i, r in enumerate(rows) if r.role == KIND_OWN]
    present = sum(1 for i in candidates if rows[i].label)
    counts: dict[str, Any] = {
        "external": {
            "frozen_calibrator": {
                "artifact": artifact,
                "sha256": frozen.sha256,
                "fit_id": frozen.fit_id,
                "evidence_report": frozen.evidence_report,
                "embedding_model_id": frozen.model_id,
            },
            "candidate_rows": len(candidates),
            "candidate_present": present,
            "candidate_absent": len(candidates) - present,
            "concept_pairs": len(table),
            "confusable_pairs_above_cut": len([t for t in table if t["flagged"] > t["flagged_present"]]),
            "replicated_rows": replicated,
            "scale_shift": {
                "mean_p_candidate": float(np.mean([p[i] for i in candidates])) if candidates else None,
                "observed_rate_candidate": present / len(candidates) if candidates else None,
                "ece_all_concept_rows": _ece(p, [r.label for r in rows], s),
                "ece_candidate_rows": _ece(
                    np.array([p[i] for i in candidates]), [rows[i].label for i in candidates], s
                )
                if candidates
                else "not computed: no candidate rows",
                "mean_features_candidate": _feature_means(
                    [rows[i] for i in candidates], frozen.concept.features
                ),
                "mean_features_own": _feature_means([rows[i] for i in own], frozen.concept.features)
                if own
                else None,
            },
            "folds": {
                "confirm_scope": "folds",
                "folds": k,
                "min_confirming_folds": need,
                "seed": cv.seed,
                "assignment_digest": assignment_digest(fold_of),
                "groups_per_fold": [len(g) for g in groups_of_fold(fold_of, k)],
                "confirming_folds": confirming,
                "pooled": {
                    "k": total_k,
                    "n": total_n,
                    "confirmed": pooled_ok,
                    "folds_without_counts": k - len(got),
                },
                "table": [_row(o, s) for o in outcomes],
            },
        }
    }
    say = (
        f"{confirming} of {k} folds confirm it at their own cut (needs {need}); pooled held-out counts {total_k}/{total_n} "
        f"against {goal} by the `{s.confirm}` rule"
    )
    notes = (
        EXTERNAL_NOTE,
        *(f"confusable pair: {name}" for name in siblings),
    )
    common: dict[str, Any] = {
        "target": {**held_target, "confirm_scope": "folds", "folds": k, "min_confirming_folds": need},
        "metrics": (
            metric(
                "external_candidate_strong_out_of_fold",
                OUT_OF_FOLD,
                total_k,
                total_n,
                s.interval_method,
                s.confidence,
            ),
        ),
        "curve": tuple(
            {key.replace("dev_", "pooled_"): v for key, v in row.items() if not key.startswith("test_")}
            for row in shipped.curve
        ),
        "counts": counts,
        "notes": notes,
        "tables": {PAIRS_TABLE: tuple(table), FOLDS_TABLE + "_external": tuple(_row(o, s) for o in outcomes)},
    }
    if (
        shipped.status != FITTED
    ):  # no observed cut reaches the target (or a class is too small): the sentinel stays
        return replace(shipped, **common)
    if confirming >= need and pooled_ok:
        return replace(shipped, reason=f"cut fitted on all external candidate rows; {say}", **common)
    return replace(
        shipped,
        status=UNCONFIRMED,
        reason=f"the external cut is not confirmed: {say}",
        values={},
        **common,
    )
