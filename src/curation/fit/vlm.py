"""The S7 and S8 fit (T-022b): the `vlm_calibration.v0` artifact per answer mode, `vlm.keyword_verification.{form, p_min}`
and `decision.vlm_present_p_min` / `vlm_absent_p_max`, from the raw answers of a collection run (pairs.py `vlm_rows`).

Calibration (R-006, VLM_VERIFIER_RULES 3, 6, 7): one entry per exact key (mode, provider, model id and revision, prompt, image
size, image source); the modes never mix. Per key the method (Platt or isotonic) is chosen on `dev` by the K-fold Brier
score, and the map is confirmed on `test` when it does not score worse than the raw probability (Brier) and the test ECE is
reported with its interval. A key whose classes are too small has no entry: its mode then gives `CALIBRATION_MISSING` in S7.

Limits: fitted on the calibrated probability of the role's configured mode, never pooled across modes. `p_min` and
`vlm_present_p_min` by the precision rule against `fit.vlm_precision_min.*`; `vlm_absent_p_max` by the recall rule (R-001).
S8 also needs the router's second signal before it calls a pair absent; that is S6's value, not fitted here.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from curation.vlm.stage_calibration import KEY_FIELDS, Key

from .cal_cuts import Point, precision_cut, recall_cut, recall_result, small_reason
from .cal_settings import CalSettings
from .calibration import (
    ISOTONIC,
    PLATT,
    CalibrationRefused,
    IsotonicMap,
    PlattMap,
    apply_isotonic,
    apply_platt,
    brier,
    choose_method,
    reliability,
)
from .pairs import KEYWORD_SCORER, SCORER, RoleIdentity, VlmRow
from .result import DEV, EPS, FITTED, TEST, FitResult, not_run

SCHEMA_ID = "vlm_calibration.v0"  # protocol-bound: the artifact format id
PER_KEYWORD_CALLS = "per_keyword_calls"  # protocol-bound: `vlm.keyword_verification.form`
NAMES = ("vlm.calibration", "vlm.keyword", "vlm.present", "vlm.absent")
CONSTRUCTION_NOTE = (
    "labels: gold present items and construction negatives (a concept or keyword the answer key neither supports nor "
    "cannot judge for the image); gold never says 'absent', so the share of visible-but-unlabelled items among the "
    "negatives is unmeasured (an audit sample for agent review is exported). No teacher or silver label is used (R-007)"
)
KEYWORD_FORM_NOTE = (
    "form per_keyword_calls: the only form with a contract (subset_call is refused at load until experiment A16 gives it "
    "one), so no comparison of the two forms ran"
)


@dataclass(frozen=True)
class KeyFit:
    key: Key
    role: str
    method: str
    map: PlattMap | IsotonicMap

    def apply(self, raw: Any) -> np.ndarray:
        out: np.ndarray = (
            apply_platt(self.map, raw) if isinstance(self.map, PlattMap) else apply_isotonic(self.map, raw)
        )
        return out

    def entry(self) -> dict[str, Any]:
        key = dict(zip(KEY_FIELDS, self.key, strict=True))
        if isinstance(self.map, PlattMap):
            return {"key": key, "method": PLATT, "a": self.map.a, "b": self.map.b}
        return {"key": key, "method": ISOTONIC, "x": list(self.map.x), "y": list(self.map.y)}


def _group(rows: Sequence[VlmRow]) -> dict[Key, list[VlmRow]]:
    out: dict[Key, list[VlmRow]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.source_id, r.content_id, r.kind, r.raw)):
        out[r.key].append(r)
    return dict(sorted(out.items(), key=lambda kv: tuple("" if v is None else str(v) for v in kv[0])))


def _fit_key(
    key: Key, rows: Sequence[VlmRow], s: CalSettings
) -> tuple[KeyFit | None, dict[str, Any], dict[str, Any]]:
    """(the fit or None, the group's table row, the group's numbers). The row says why a key has no entry."""
    dev = [r for r in rows if r.split == DEV]
    test = [r for r in rows if r.split == TEST]
    row: dict[str, Any] = {
        "key": " | ".join("null" if v is None else str(v) for v in key),
        "dev_present": sum(r.label for r in dev),
        "dev_absent": sum(not r.label for r in dev),
        "test_present": sum(r.label for r in test),
        "test_absent": sum(not r.label for r in test),
        "status": "no_entry",
        "reason": "",
    }
    role = KEYWORD_SCORER if any(r.role == KEYWORD_SCORER for r in rows) else SCORER
    small = small_reason([(r.raw, r.label) for r in dev], [(r.raw, r.label) for r in test], s, "calibration")
    if small is not None:
        row["reason"] = small
        return None, row, {}
    try:
        choice = choose_method(
            [r.raw for r in dev],
            [r.label for r in dev],
            l2=s.l2,
            max_iter=s.max_iter,
            tolerance=s.tolerance,
            folds=s.cv_folds,
            isotonic_min_per_class=s.isotonic_min_per_class,
        )
        chosen: PlattMap | IsotonicMap = choice.platt if choice.method == PLATT else choice.isotonic  # type: ignore[assignment]
        fit = KeyFit(key, role, choice.method, chosen)
        raw_test = np.array([r.raw for r in test])
        y_test = [r.label for r in test]
        p_test = fit.apply(raw_test)
        rel = reliability(
            p_test,
            y_test,
            bins=s.reliability_bins,
            resamples=s.bootstrap_resamples,
            seed=s.seed,
            method=s.interval_method,
            confidence=s.confidence,
        )
    except CalibrationRefused as exc:
        row["reason"] = str(exc)
        return None, row, {}
    cal_brier, raw_brier = brier(p_test, y_test), brier(raw_test, y_test)
    numbers = {
        "method": choice.method,
        "cv_brier": choice.cv_brier,
        "skipped": choice.skipped,
        "test_brier_calibrated": cal_brier,
        "test_brier_raw": raw_brier,
        "test_ece": rel.ece,
        "test_ece_interval": [rel.lower, rel.upper],
        "reliability": [dict(r) for r in rel.rows],
    }
    row.update(
        method=choice.method,
        test_brier_calibrated=cal_brier,
        test_brier_raw=raw_brier,
        test_ece=rel.ece,
        test_ece_lower=rel.lower,
        test_ece_upper=rel.upper,
    )
    if cal_brier > raw_brier + EPS:
        row["status"], row["reason"] = (
            "unconfirmed",
            (f"test Brier {cal_brier:.4f} is worse than the raw probability's {raw_brier:.4f}"),
        )
        return None, row, numbers
    row["status"] = "fitted"
    return fit, row, numbers


def _calibrated(rows: Sequence[VlmRow], fit: KeyFit, split: str) -> list[Point]:
    part = [r for r in rows if r.split == split]
    p = fit.apply(np.array([r.raw for r in part]))
    return [(float(v), r.label) for r, v in zip(part, p, strict=True)]


def _the_fit(fits: Mapping[Key, KeyFit], role: str, identity: RoleIdentity) -> tuple[KeyFit | None, str]:
    """The one fitted key of the role's configured mode, or why there is none (never a pool across modes)."""
    found = [f for f in fits.values() if f.role == role and f.key[0] == identity.mode]
    if len(found) == 1:
        return found[0], ""
    return None, (
        f"{len(found)} calibrated keys for role {role!r} in its configured mode {identity.mode!r}; the limit needs exactly "
        "one (a limit is never fitted across modes, providers or models)"
    )


def fit_vlm(
    s: CalSettings, rows: Sequence[VlmRow], roles: Mapping[str, RoleIdentity], info: Mapping[str, Any]
) -> list[FitResult]:
    assert s.vlm_precision_present is not None and s.vlm_precision_keyword is not None
    groups = _group(rows)
    fits: dict[Key, KeyFit] = {}
    table: list[dict[str, Any]] = []
    numbers: dict[str, Any] = {}
    reliab: list[dict[str, Any]] = []
    for key, members in groups.items():
        fit, row, num = _fit_key(key, members, s)
        table.append(row)
        if fit is not None:
            fits[key] = fit
        if num:
            numbers[row["key"]] = {k: v for k, v in num.items() if k != "reliability"}
            reliab += [{"key": row["key"], **r} for r in num["reliability"]]
    tables = {"vlm_calibration_keys": tuple(table), "reliability_vlm_test": tuple(reliab)}
    target = {
        "confirm": s.confirm,
        "min_items_per_class": s.min_items_per_class,
        "cv_folds": s.cv_folds,
        "isotonic_min_per_class": s.isotonic_min_per_class,
    }
    if not fits:
        why = (
            "no key has an entry: " + "; ".join(f"{r['key']}: {r['reason']}" for r in table)
            if table
            else "no answers"
        )
        return [
            not_run(NAMES[0], why, target=target, tables=tables),
            *(not_run(n, "no calibration") for n in NAMES[1:]),
        ]
    doc = {
        "schema": SCHEMA_ID,
        "identity": {"fit_id": "", "evidence_report": ""},
        "entries": [f.entry() for f in fits.values()],
    }
    left_out = [r for r in table if r["status"] != "fitted"]
    calibration = FitResult(
        NAMES[0],
        FITTED,
        f"{len(fits)} key(s) calibrated on dev, none worse than the raw probability on test"
        + (f"; {len(left_out)} key(s) without an entry (see the table)" if left_out else ""),
        values={"vlm.stage.calibration_artifact": s.vlm_artifact},
        target=target,
        counts={"keys": numbers, "left_out": [f"{r['key']}: {r['reason']}" for r in left_out]},
        notes=(CONSTRUCTION_NOTE,),
        tables=tables,
        artifacts={s.vlm_artifact: doc},
    )
    scorer_rows = [r for r in rows if r.role == SCORER]
    keyword_rows = [r for r in rows if r.role == KEYWORD_SCORER]
    return [
        calibration,
        _keyword(s, fits, keyword_rows, roles[KEYWORD_SCORER]),
        *_limits(s, fits, scorer_rows, roles[SCORER]),
    ]


def _keyword(
    s: CalSettings, fits: Mapping[Key, KeyFit], rows: Sequence[VlmRow], identity: RoleIdentity
) -> FitResult:
    assert s.vlm_precision_keyword is not None
    fit, why = _the_fit(fits, KEYWORD_SCORER, identity)
    if fit is None:
        return not_run(NAMES[1], why)
    mine = [r for r in rows if r.key == fit.key]
    return precision_cut(
        NAMES[1],
        "vlm.keyword_verification.p_min",
        _calibrated(mine, fit, DEV),
        _calibrated(mine, fit, TEST),
        s.vlm_precision_keyword,
        s,
        what="vlm_keyword",
        extra_values={"vlm.keyword_verification.form": PER_KEYWORD_CALLS},
        notes=(KEYWORD_FORM_NOTE, CONSTRUCTION_NOTE),
    )


def _limits(
    s: CalSettings, fits: Mapping[Key, KeyFit], rows: Sequence[VlmRow], identity: RoleIdentity
) -> list[FitResult]:
    assert s.vlm_precision_present is not None
    fit, why = _the_fit(fits, SCORER, identity)
    if fit is None:
        return [not_run(NAMES[2], why), not_run(NAMES[3], why)]
    mine = [r for r in rows if r.key == fit.key]
    dev, test = _calibrated(mine, fit, DEV), _calibrated(mine, fit, TEST)
    present = precision_cut(
        NAMES[2],
        "decision.vlm_present_p_min",
        dev,
        test,
        s.vlm_precision_present,
        s,
        what="vlm_present",
        notes=(CONSTRUCTION_NOTE,),
    )
    small = small_reason(dev, test, s, "vlm_absent")
    if small is not None:
        return [present, not_run(NAMES[3], small)]
    present_cut = present.values.get("decision.vlm_present_p_min")
    if present_cut is None:
        return [
            present,
            not_run(
                NAMES[3],
                f"vlm_present_p_min is not fitted ({present.status}): vlm_absent_p_max is capped below it",
            ),
        ]
    cut = recall_cut(dev, test, below=True, s=s, limit=present_cut)  # strictly below `present` (S8 load rule)
    absent = recall_result(
        NAMES[3],
        {"decision.vlm_absent_p_max": cut.value},
        cut,
        dev,
        test,
        s,
        what="vlm_absent_p_max",
        below=True,
        notes=(
            CONSTRUCTION_NOTE,
            "S8 calls a pair absent only when the router's second signal agrees (decision.policy); this limit is the VLM's half",
        ),
    )
    return [present, absent]
