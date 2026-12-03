"""The S7 and S8 fit (T-022b, T-VLMKINDS): the `vlm_calibration.v2` artifact per answer mode and request kind,
`vlm.keyword_verification.{form, p_min}` and the per-kind `decision.vlm_*` limits, from the raw answers of the collection
runs listed in `fit.vlm_runs` (pairs.py `vlm_rows`, `merge_runs`).

Calibration (R-006, VLM_VERIFIER_RULES 3, 6, 7): one entry per exact key (mode, provider, model id and revision, prompt, image
size, image source, request kind group); the modes never mix, and the kinds mix only when `vlm.stage.calibration_kinds`
gives them one group name. Per key the method (Platt or isotonic) is chosen on `dev` by the K-fold Brier score, and the map
is confirmed on `test` when it does not score significantly worse than the raw probability (Brier: the paired bootstrap
interval of map minus raw, `fit.calibration.bootstrap_resamples` resamples seeded by `ground_truth.seed` at
`ground_truth.intervals.confidence`, contains 0 or lies below it; decision 268) and its test ECE is within
`fit.calibration.ece_max` (the router head's `ece_confirms` rule, `fit.confirm`). A map clearly worse than the raw probability, or over the bound, gives way to the identity (raw probability as is, an isotonic
entry with x = y = [0, 1], labelled `identity` in the fit's table) when the raw probability passes the same bound; when it
does not either, or a key's classes are too small, the key has no entry: S7 then refuses to start and names the kind, and the
fit result carries the reason.

Limits: one pair of cuts per kind, fitted on that kind's rows only through the map of the kind's group (a limit is never
fitted across modes or kinds): own (`decision.vlm_present_p_min`, `vlm_absent_p_max`), candidate (`decision.vlm_candidate_*`)
and keyword (`vlm.keyword_verification.p_min`). `p_min` and the present cuts by the precision rule against
`fit.vlm_precision_min.*`; the absent cuts by the recall rule (R-001). S8 also needs the router's second signal before it
calls a pair absent; that is S6's value, not fitted here.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from curation.vlm.stage_calibration import KEY_FIELDS, SCHEMA_ID, Key

from .cal_cuts import Point, precision_cut, recall_cut, recall_result, small_reason
from .cal_settings import VLM_BAND_KEYS, CalSettings
from .calibration import (
    ISOTONIC,
    PLATT,
    BrierDifference,
    CalibrationRefused,
    IsotonicMap,
    PlattMap,
    Reliability,
    apply_isotonic,
    apply_platt,
    brier,
    brier_difference,
    choose_method,
    ece_confirms,
    reliability,
)
from .pairs import KEYWORD_SCORER, KIND_CANDIDATE, KIND_KEYWORD, KIND_OWN, SCORER, RoleIdentity, VlmRow
from .result import DEV, FITTED, TEST, FitResult, not_run

PER_KEYWORD_CALLS = "per_keyword_calls"  # protocol-bound: `vlm.keyword_verification.form`
# protocol-bound: the labels of the fit table's `rule` column (the rule that chose the key's entry, decision 268)
RULE_MAP = "map"
RULE_IDENTITY_BRIER = "identity_map_brier_worse"
RULE_IDENTITY_ECE = "identity_map_ece_over"
RULE_IDENTITY_NO_MAP = "identity_no_map"
RULE_RAW_OVER = "no_entry_raw_ece_over"
RULE_NO_RAW = "no_entry_raw_refused"
RULE_SMALL = "no_entry_small"
IDENTITY = "identity"  # protocol-bound: the fit's label of a raw-probability entry; the artifact carries an isotonic map
IDENTITY_MAP = IsotonicMap(
    (0.0, 1.0), (0.0, 1.0)
)  # protocol-bound: the collection file's identity form (artifacts.py)
NAMES = (
    "vlm.calibration",
    "vlm.keyword",
    "vlm.present",
    "vlm.absent",
    "vlm.candidate_present",
    "vlm.candidate_absent",
)
ROLE_OF = {
    KIND_OWN: SCORER,
    KIND_CANDIDATE: SCORER,
    KIND_KEYWORD: KEYWORD_SCORER,
}  # protocol-bound: the S7 role (so the prompt) of each request kind
CONSTRUCTION_NOTE = (
    "labels: gold present items and construction negatives (a concept or keyword the answer key neither supports nor "
    "cannot judge for the image); gold never says 'absent', so the share of visible-but-unlabelled items among the "
    "negatives is unmeasured (an audit sample for agent review is exported). No teacher or silver label is used (R-007). "
    "A keyword of another concept asked by a calibration probe (the top-ranked candidate concept's keyword, or a seeded "
    "concept's) is a construction negative under the same assumption as a candidate row"
)
KIND_NOTE = (
    "per request kind (T-VLMKINDS): each kind's calibration and cuts rest on that kind's labelled rows only. Own-concept "
    "negatives are `own_wrong_folder` rows: the image sits in a folder whose keywords the key cannot judge and the key "
    "supports another folder, labelled absent under the pessimistic assumption (a visible sibling topic counts wrong, so a "
    "false-accept rate measured on them is an upper bound); the table `vlm_kind_balance` counts every kind, class, split "
    "and population"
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


def _test_reliability(p: Any, y: Sequence[bool], s: CalSettings) -> Reliability:
    return reliability(
        p,
        y,
        bins=s.reliability_bins,
        resamples=s.bootstrap_resamples,
        seed=s.seed,
        method=s.interval_method,
        confidence=s.confidence,
    )


def _ece_text(what: str, rel: Reliability, s: CalSettings) -> str:
    return (
        f"{what} test ECE {rel.ece:.4f} (interval [{rel.lower:.4f}, {rel.upper:.4f}]) fails "
        f"fit.calibration.ece_max {s.ece_max} by the `{s.confirm}` rule"
    )


def _fit_key(
    key: Key, rows: Sequence[VlmRow], s: CalSettings
) -> tuple[KeyFit | None, dict[str, Any], dict[str, Any]]:
    """(the fit or None, the group's table row, the group's numbers). The row says why a key has no entry.

    The order of T-VLMFIT2 with the Brier test of decision 268: the fitted map, when its test Brier is not significantly
    worse than the raw probability's (the paired bootstrap interval of map minus raw, `brier_difference`, contains 0 or
    lies below it) and its test ECE is within `fit.calibration.ece_max` (the router head's `ece_confirms`); else the
    identity (raw probability as is), when the raw test ECE is within the same bound; else no entry. The row records the
    difference, its interval and the `rule` that chose the entry."""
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
        "rule": RULE_SMALL,
    }
    role = KEYWORD_SCORER if any(r.role == KEYWORD_SCORER for r in rows) else SCORER
    kinds = ", ".join(sorted({r.kind for r in rows}))
    small = small_reason(
        [(r.raw, r.label) for r in dev],
        [(r.raw, r.label) for r in test],
        s,
        f"calibration of the {kinds} requests",
    )
    if small is not None:
        row["reason"] = small
        return None, row, {}
    raw_test = np.array([r.raw for r in test])
    y_test = [r.label for r in test]
    raw_brier = brier(raw_test, y_test)
    numbers: dict[str, Any] = {}
    lost: list[str] = []  # why each candidate before the identity did not qualify
    map_fit: KeyFit | None = None
    shown: Reliability | None = None
    gap: BrierDifference | None = None
    fallback = RULE_IDENTITY_NO_MAP  # the rule of the identity entry: why the map did not qualify
    try:
        choice = choose_method(
            [r.raw for r in dev],
            [r.label for r in dev],
            l2=s.l2,
            max_iter=s.max_iter,
            tolerance=s.tolerance,
            folds=s.cv_folds,
            isotonic_min_per_class=s.isotonic_min_per_class,
            isotonic_min_block_rows=s.isotonic_min_block_rows,
        )
        chosen: PlattMap | IsotonicMap = choice.platt if choice.method == PLATT else choice.isotonic  # type: ignore[assignment]
        if isinstance(chosen, IsotonicMap):  # T-KWFIX: each dev level with its raw range and rows
            numbers["isotonic_blocks"] = [b.view() for b in chosen.blocks]
        map_fit = KeyFit(key, role, choice.method, chosen)
        p_test = map_fit.apply(raw_test)
        shown = _test_reliability(p_test, y_test, s)
        gap = brier_difference(
            p_test, raw_test, y_test, resamples=s.bootstrap_resamples, seed=s.seed, confidence=s.confidence
        )
    except CalibrationRefused as exc:
        lost.append(f"no map: {exc}")
    if map_fit is not None and shown is not None and gap is not None:
        cal_brier = brier(p_test, y_test)
        numbers.update(
            method=choice.method,
            cv_brier=choice.cv_brier,
            skipped=choice.skipped,
            test_brier_calibrated=cal_brier,
            test_brier_raw=raw_brier,
            test_ece=shown.ece,
            test_ece_interval=[shown.lower, shown.upper],
            brier_diff=gap.diff,
            brier_diff_interval=[gap.lower, gap.upper],
            reliability=[dict(r) for r in shown.rows],
        )
        row.update(
            method=choice.method,
            brier_diff=gap.diff,
            brier_diff_lower=gap.lower,
            brier_diff_upper=gap.upper,
            test_brier_calibrated=cal_brier,
            test_brier_raw=raw_brier,
            test_ece=shown.ece,
            test_ece_lower=shown.lower,
            test_ece_upper=shown.upper,
        )
        compared = (
            f"test Brier {cal_brier:.4f} against the raw probability's {raw_brier:.4f}: difference {gap.diff:+.4f}, "
            f"{round(s.confidence * 100, 2):g}% paired bootstrap interval [{gap.lower:+.4f}, {gap.upper:+.4f}]"
        )
        if not gap.not_worse:
            fallback = RULE_IDENTITY_BRIER
            lost.append(f"{compared}, entirely above 0: the map is significantly worse")
        elif not ece_confirms(shown, s.ece_max, s.confirm):
            fallback = RULE_IDENTITY_ECE
            # the map's Brier numbers leave the identity row's columns (below); the reason keeps them
            lost.append(f"{compared}, contains 0 or lies below it: not significantly worse")
            lost.append(_ece_text(f"the {choice.method} map's", shown, s))
        else:
            row["status"] = "fitted"
            row["rule"] = RULE_MAP
            if gap.diff > 0:  # kept inside the noise: say so where a reader looks
                row["reason"] = f"{compared}, contains 0: not significantly worse, the map is kept"
            return map_fit, row, numbers
    try:
        raw_rel = _test_reliability(raw_test, y_test, s)
    except CalibrationRefused as exc:
        row["reason"] = "; ".join([*lost, f"the raw probability: {exc}"])
        row["rule"] = RULE_NO_RAW
        return None, row, numbers
    raw_numbers = {
        "raw_test_ece": raw_rel.ece,
        "raw_test_ece_interval": [raw_rel.lower, raw_rel.upper],
    }
    numbers.update(raw_numbers)
    numbers.setdefault("test_brier_raw", raw_brier)
    row.update(raw_test_ece=raw_rel.ece, raw_test_ece_lower=raw_rel.lower, raw_test_ece_upper=raw_rel.upper)
    if "reliability" not in numbers:
        numbers["reliability"] = [dict(r) for r in raw_rel.rows]
    if not ece_confirms(raw_rel, s.ece_max, s.confirm):
        row["status"] = "unconfirmed"
        row["rule"] = RULE_RAW_OVER
        row["reason"] = "; ".join([*lost, _ece_text("the raw probability's (identity)", raw_rel, s)])
        return None, row, numbers
    # the identity entry: the fitted map did not qualify, the raw probability is already calibrated within the bound
    # The identity carries no other method's numbers: the refused map's Brier difference (and its interval) is null here, the
    # columns stay in the schema, and the numbers stay readable in `reason` (T-P3BATCH1 item 2).
    numbers.update(
        method=IDENTITY,
        test_brier_calibrated=raw_brier,
        test_brier_raw=raw_brier,
        test_ece=raw_rel.ece,
        test_ece_interval=[raw_rel.lower, raw_rel.upper],
        brier_diff=None,
        brier_diff_interval=None,
        reliability=[dict(r) for r in raw_rel.rows],
    )
    row.update(
        brier_diff=None,
        brier_diff_lower=None,
        brier_diff_upper=None,
        method=IDENTITY,
        test_brier_calibrated=raw_brier,
        test_brier_raw=raw_brier,
        test_ece=raw_rel.ece,
        test_ece_lower=raw_rel.lower,
        test_ece_upper=raw_rel.upper,
        status="fitted",
        rule=fallback,
        reason="identity (raw probability as is); the fitted map did not qualify: " + "; ".join(lost),
    )
    return KeyFit(key, role, IDENTITY, IDENTITY_MAP), row, numbers


def _calibrated(rows: Sequence[VlmRow], fit: KeyFit, split: str) -> list[Point]:
    part = [r for r in rows if r.split == split]
    p = fit.apply(np.array([r.raw for r in part]))
    return [(float(v), r.label) for r, v in zip(part, p, strict=True)]


def _kind_fit(
    fits: Mapping[Key, KeyFit], kind: str, role: str, identity: RoleIdentity, group: str
) -> tuple[KeyFit | None, str]:
    """The one fitted key of the kind's calibration group in the role's configured mode, or why there is none (never a pool
    across modes, kinds or groups). Fix round 1 (F4): every other mode S7 expects the answers in (`answer_modes`, a
    `probe` backend may answer in either) needs its own key too, or S7 refuses the adopted file."""

    def of(mode: str) -> list[KeyFit]:
        return [
            f
            for f in fits.values()
            if f.role == role and f.key[0] == mode and f.key[KEY_FIELDS.index("request_kind")] == group
        ]

    found = of(identity.mode)
    if len(found) != 1:
        return None, (
            f"{len(found)} calibrated keys for the {kind!r} requests (calibration group {group!r}, role {role!r}, "
            f"configured mode {identity.mode!r}); the limit needs exactly one (a limit is never fitted across modes, "
            "providers, models or request kinds)"
        )
    short = [m for m in identity.answer_modes if m != identity.mode and len(of(m)) != 1]
    if short:
        return None, (
            f"no single calibrated key for the {kind!r} requests (calibration group {group!r}, role {role!r}) in the "
            f"answer mode(s) {', '.join(short)}: S7 expects answers in {', '.join(identity.answer_modes)} and refuses "
            "a file without an exact entry for each under 'adjudicate'; collect answers in each mode, or resolve the "
            "backend's vlm.backends.<name>.logprobs so one mode is expected"
        )
    return found[0], ""


def _group_reasons(left_out: Sequence[Mapping[str, Any]], group: str) -> str:
    """Why the keys of one calibration group have no entry (the last key member is the group): S7 cannot name it, since the
    artifact holds no reason, so the fit result does."""
    mine = [f"{r['key']}: {r['reason']}" for r in left_out if str(r["key"]).rsplit(" | ", 1)[-1] == group]
    return f"; the fit left them out: {' | '.join(mine)}" if mine else ""


def _short_cells(rows: Sequence[VlmRow], kind: str, s: CalSettings) -> str:
    """Each split x class cell of one request kind below the minimum, with its count ("none" when every cell reaches it:
    the kind's group then lacks an entry for another reason, which the reason before this text says)."""
    short = [
        f"{split} {cls} {n}"
        for split in (DEV, TEST)
        for cls, want in (("present", True), ("absent", False))
        if (n := sum(1 for r in rows if r.kind == kind and r.split == split and bool(r.label) == want))
        < s.min_items_per_class
    ]
    return ", ".join(short) if short else "none"


def balance_table(rows: Sequence[VlmRow]) -> tuple[dict[str, Any], ...]:
    """Rows per request kind x split x class x population (where the label comes from): what each kind's calibration and
    cuts rest on, readable before any fitted number."""
    counts: Counter[tuple[str, str, str, str]] = Counter(
        (r.kind, r.split, "present" if r.label else "absent", r.population) for r in rows
    )
    return tuple(
        {"kind": k, "split": sp, "class": c, "population": p, "n": n}
        for (k, sp, c, p), n in sorted(counts.items())
    )


def fit_vlm(
    s: CalSettings, rows: Sequence[VlmRow], roles: Mapping[str, RoleIdentity], info: Mapping[str, Any]
) -> list[FitResult]:
    assert s.vlm_precision_present is not None and s.vlm_precision_keyword is not None
    assert s.vlm_precision_candidate is not None
    groups = _group(rows)
    fits: dict[Key, KeyFit] = {}
    table: list[dict[str, Any]] = []
    numbers: dict[str, Any] = {}
    reliab: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    for key, members in groups.items():
        fit, row, num = _fit_key(key, members, s)
        table.append(row)
        if fit is not None:
            fits[key] = fit
        if num:
            numbers[row["key"]] = {k: v for k, v in num.items() if k != "reliability"}
            reliab += [{"key": row["key"], **r} for r in num.get("reliability", [])]
            blocks += [
                {"key": row["key"], "block": i, **b} for i, b in enumerate(num.get("isotonic_blocks", []))
            ]
    tables = {
        "vlm_calibration_keys": tuple(table),
        "reliability_vlm_test": tuple(reliab),
        "vlm_kind_balance": balance_table(rows),
        "vlm_isotonic_blocks": tuple(blocks),  # T-KWFIX: the dev levels of every offered isotonic map
    }
    target = {
        "confirm": s.confirm,
        "min_items_per_class": s.min_items_per_class,
        "cv_folds": s.cv_folds,
        "isotonic_min_per_class": s.isotonic_min_per_class,
        "isotonic_min_block_rows": s.isotonic_min_block_rows,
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
    # a configured kind whose group has no fitted entry: S7 refuses to start on this file and names the kind (T-VLMKINDS)
    blocked = {
        kind: why + _group_reasons(left_out, group)
        for kind, group in s.vlm_kind_groups.items()
        if (why := _kind_fit(fits, kind, ROLE_OF[kind], roles[ROLE_OF[kind]], group)[1])
    }
    if blocked:
        # T-E2ESRC (defect 3): S7 refuses this file, so the fit adopts nothing that stands on it: no file name and no cut
        # (each cut is on the probability scale of the file's maps). The tables stay as the evidence of what is short.
        why = (
            f"the calibration file {s.vlm_artifact!r} is not adopted: S7 refuses a file that lacks an entry for any configured "
            "request kind (`vlm.stage.calibration_kinds`), and the cuts below stand on its maps, so none is adopted either. "
            + " | ".join(
                f"kind {kind!r}: no entry ({blocked[kind]}); cells below ground_truth.min_items_per_class "
                f"{s.min_items_per_class}: {_short_cells(rows, kind, s)}"
                for kind in sorted(blocked)
            )
        )
        return [
            not_run(
                NAMES[0],
                why,
                target=target,
                counts={
                    "keys": numbers,
                    "left_out": [f"{r['key']}: {r['reason']}" for r in left_out],
                    "kinds_without_entry": blocked,
                },
                notes=(CONSTRUCTION_NOTE, KIND_NOTE),
                tables=tables,
            ),
            *(not_run(n, why) for n in NAMES[1:]),
        ]
    identity_keys = [r["key"] for r in table if r.get("method") == IDENTITY and r["status"] == "fitted"]
    followed = dict(info.get("calibration", {}).get("vlm_mode_follows_answers") or {})
    calibration = FitResult(
        NAMES[0],
        FITTED,
        f"{len(fits)} key(s) with an entry, each within fit.calibration.ece_max {s.ece_max} on test (`{s.confirm}` rule) "
        "and none significantly worse than the raw probability (paired bootstrap interval of the Brier difference)"
        + (
            f"; {len(identity_keys)} of them use the raw probability as is (identity: no fitted map qualified): "
            + ", ".join(identity_keys)
            if identity_keys
            else ""
        )
        + (f"; {len(left_out)} key(s) without an entry (see the table)" if left_out else "")
        + (
            "; the answers were scored in another mode than the profile's roles name ("
            + ", ".join(
                f"role {n}: stored {v['stored']}, configured {v['configured']}"
                for n, v in sorted(followed.items())
            )
            + "): the entries are keyed on the stored mode; S7 starts on this file when the role's backend answers in that mode "
            "(`vlm.backends.<n>.logprobs`), whatever the role's configured mode"
            if followed
            else ""
        ),
        values={"vlm.stage.calibration_artifact": s.vlm_artifact},
        target=target,
        counts={
            "keys": numbers,
            "left_out": [f"{r['key']}: {r['reason']}" for r in left_out],
            "kinds_without_entry": blocked,
        },
        notes=(CONSTRUCTION_NOTE, KIND_NOTE),
        tables=tables,
        artifacts={s.vlm_artifact: doc},
    )
    by_kind = {kind: [r for r in rows if r.kind == kind] for kind in ROLE_OF}
    return keep_vlm_bands_ordered(
        s,
        [
            calibration,
            _keyword(s, fits, by_kind[KIND_KEYWORD], roles[KEYWORD_SCORER]),
            *_limits(
                s,
                fits,
                by_kind[KIND_OWN],
                roles[SCORER],
                kind=KIND_OWN,
                names=(NAMES[2], NAMES[3]),
                keys=VLM_BAND_KEYS[KIND_OWN],
                precision=s.vlm_precision_present,
            ),
            *_limits(
                s,
                fits,
                by_kind[KIND_CANDIDATE],
                roles[SCORER],
                kind=KIND_CANDIDATE,
                names=(NAMES[4], NAMES[5]),
                keys=VLM_BAND_KEYS[KIND_CANDIDATE],
                precision=s.vlm_precision_candidate,
            ),
        ],
    )


def _keyword(
    s: CalSettings, fits: Mapping[Key, KeyFit], rows: Sequence[VlmRow], identity: RoleIdentity
) -> FitResult:
    assert s.vlm_precision_keyword is not None
    fit, why = _kind_fit(fits, KIND_KEYWORD, KEYWORD_SCORER, identity, s.vlm_kind_groups[KIND_KEYWORD])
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
        notes=(KEYWORD_FORM_NOTE, CONSTRUCTION_NOTE, KIND_NOTE),
    )


def _limits(
    s: CalSettings,
    fits: Mapping[Key, KeyFit],
    rows: Sequence[VlmRow],
    identity: RoleIdentity,
    *,
    kind: str,
    names: tuple[str, str],
    keys: tuple[str, str],
    precision: float,
) -> list[FitResult]:
    """The present (precision) and absent (recall) cuts of ONE request kind, on that kind's rows only, through the map of the
    kind's calibration group. The absent cut stays strictly below the stricter of this run's present cut and the present cut
    the profile holds (T-VLMHELD)."""
    present_name, absent_name = names
    fit, why = _kind_fit(fits, kind, SCORER, identity, s.vlm_kind_groups[kind])
    if fit is None:
        return [not_run(present_name, why), not_run(absent_name, why)]
    mine = [r for r in rows if r.key == fit.key]
    dev, test = _calibrated(mine, fit, DEV), _calibrated(mine, fit, TEST)
    present = precision_cut(
        present_name,
        keys[0],
        dev,
        test,
        precision,
        s,
        what=f"vlm_{kind}_present",
        notes=(CONSTRUCTION_NOTE, KIND_NOTE),
    )
    small = small_reason(dev, test, s, f"vlm_{kind}_absent")
    if small is not None:
        return [present, not_run(absent_name, small)]
    if (problem := s.held_vlm_problem(keys[0])) is not None:
        return [present, not_run(absent_name, f"{problem}: {keys[1]} has no present bound to stay below")]
    # two bounds, the stricter wins (T-VLMHELD): the present cut adopted in this run, and the present cut the profile already
    # holds from an earlier fit (the merge keeps it when this run does not adopt a new one; `profile/rules.py` then
    # refuses an absent cut at or above it). A sentinel or absent key is not held.
    caps: list[tuple[float, str]] = []
    adopted = present.values.get(keys[0])
    if adopted is not None:
        caps.append((adopted, f"{keys[0]} adopted in this run"))
    held = s.held_vlm_cut(keys[0])
    if held is not None:
        caps.append((held, f"{keys[0]} held by the overlay"))
    if (
        not caps
    ):  # no held key reaches this branch, so its text is the base's (R-031: same stage hash, same bytes)
        return [
            present,
            not_run(
                absent_name,
                f"{keys[0]} is not fitted ({present.status}): {keys[1]} is capped below it",
            ),
        ]
    limit, source = min(caps)
    cut = recall_cut(dev, test, below=True, s=s, limit=limit)  # strictly below the bound (S8 load rule)
    if cut.reason and held is not None:
        # held diagnostics only with a held present value (it is in the stage hash through `view()`); with nothing held the
        # result below is the base's, serialized by the same `recall_result` path (target and notes included)
        cut = replace(cut, reason=f"{cut.reason} (strictly below {limit:.6g}, {source}; {keys[0]})")
    absent = recall_result(
        absent_name,
        {keys[1]: cut.value},
        cut,
        dev,
        test,
        s,
        what=keys[1],
        below=True,
        notes=(
            CONSTRUCTION_NOTE,
            KIND_NOTE,
            "S8 calls a pair absent only when the router's second signal agrees (decision.policy); this limit is the VLM's half",
            # only when the profile holds the present key, so a run with nothing held keeps its report bytes
            *(
                (
                    f"{keys[1]} is bounded strictly below {limit:.6g} ({source}); the profile holds {keys[0]} {held:.6g}, "
                    f"this run adopted {'none' if adopted is None else format(adopted, '.6g')}",
                )
                if held is not None
                else ()
            ),
        ),
    )
    return [present, absent]


def keep_vlm_bands_ordered(s: CalSettings, results: list[FitResult]) -> list[FitResult]:
    """The VLM band pairs the profile orders (`vlm_decision_bands`, `vlm_candidate_bands`, `profile/rules.py`): the absent
    cut below the present cut. The merged profile holds a key this run does not adopt (an earlier fit's value), so a value
    adopted here must sit on the right side of the held one, or the reload refuses the overlay and restores it. `_limits`
    already caps an absent cut by the held present cut; this pass covers the other direction (a new present cut at or
    below a held absent cut) and re-checks the first. The side that breaks the order becomes `not_run` with a reason
    naming both keys; nothing is moved or loosened. When this run adopts both keys of a pair the held values are gone, so
    the pair is left alone. Like the router's pass it errs toward not adopting: a held key the merge would release anyway
    still counts, and the next run is free of it (T-ABSPOP, `router.keep_bands_ordered`). The keyword kind has no pair."""
    by_name = {r.name: r for r in results}
    refused: dict[str, str] = {}
    for kind, (present_name, absent_name), (present_key, absent_key) in (
        (KIND_OWN, (NAMES[2], NAMES[3]), VLM_BAND_KEYS[KIND_OWN]),
        (KIND_CANDIDATE, (NAMES[4], NAMES[5]), VLM_BAND_KEYS[KIND_CANDIDATE]),
    ):
        present, absent = by_name.get(present_name), by_name.get(absent_name)
        if present is None or absent is None:
            continue
        new_present = present.values.get(present_key) if present.adopted else None
        new_absent = absent.values.get(absent_key) if absent.adopted else None
        if new_present is not None and new_absent is None:
            held_absent = s.held_vlm_cut(absent_key)
            if (problem := s.held_vlm_problem(absent_key)) is not None:
                refused[present_name] = f"{problem}: {present_key} cannot be kept above it"
            elif held_absent is not None and held_absent >= new_present:
                refused[present_name] = (
                    f"{present_key} {new_present:.6g} is not above {absent_key} {held_absent:.6g} that the overlay holds "
                    f"from an earlier fit and this run does not replace ({kind} band rule)"
                )
        if new_absent is not None and new_present is None:
            held_present = s.held_vlm_cut(present_key)
            if (problem := s.held_vlm_problem(present_key)) is not None:
                refused[absent_name] = f"{problem}: {absent_key} cannot be kept below it"
            elif held_present is not None and new_absent >= held_present:
                refused[absent_name] = (
                    f"{absent_key} {new_absent:.6g} is not below {present_key} {held_present:.6g} that the overlay holds "
                    f"from an earlier fit and this run does not replace ({kind} band rule)"
                )
    return [not_run(r.name, refused[r.name]) if r.name in refused else r for r in results]
