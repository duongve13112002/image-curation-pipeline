"""The probe fit (T-032, decision 461; R-004, R-007): `python -m curation.fit.probe`.

On the calibration root (decision 461: `data/e2elarge-cal`; the held-out root only scores), for every routed
folder-mode representative with a gold own-concept label (a labels Parquet: `source_id`, `relative_path` in the source,
`label` = the folder's concept is visible, `split` = `dev` or `test`):

1. the Platt map from the out-of-fold probe logit to `p_probe`, fitted on dev and confirmed on test by the ECE bound
   (`fit.calibration.ece_max`, `fit.confirm`); a failed bound writes no `probe_calibrator.v0` and no cut;
2. per S3 health class (`healthy`, `unhealthy`, from `routing.folder_review`), each cut by the existing cut rules
   (`fit/cal_cuts.py`), chosen on dev and confirmed on test, else its sentinel stays:
   - use A `router.probe.absent.<class>.{p_own_max, p_probe_max}`: each signal's recall cut at `decision.recall_target`
     on the single-keyword own pairs (so together they lose at most what either loses alone, R-001); both or neither;
   - use B `decision.probe.doubt_p_max.<class>`: the recall cut at `1 - fit.false_flag_budget.probe_doubt` (at most that
     share of present images flagged `PROBE_DOUBT`);
   - use C `decision.probe.confirm_p_min.<class>`: the loosest precision cut at `router.precision_target` (a wrong
     image it unflags counts as missed, so precision is the guard); its precision is measured on the items at or above
     the cut, so fewer than `ground_truth.min_items_per_class` of them on dev or on test leaves it `unconfirmed`
     (decision 469: the floor A and B apply to their populations applies to the evidence of C's cut too).

Writes the evidence report (`<fit.report_root>/<run id>/probe_fit.json`), an overlay fragment with only the confirmed
keys (`probe_overlay.yaml`, for the run's profile layer) and, with `--write-artifact`, the calibrator file under the data
root of the profile named by `--artifact-profile` (default the fit profile). Never a typed threshold."""

from __future__ import annotations

import argparse
import json
import math
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from curation.probe.settings import HEALTH_CLASSES, ProbeSettings

from .cal_cuts import Point, precision_cut, recall_cut, small_reason
from .cal_settings import CalSettings
from .calibration import CalibrationRefused, PlattMap, apply_platt, ece_confirms, fit_logistic, reliability
from .result import DEV, FITTED, NOT_RUN, TEST, UNCONFIRMED, FitResult
from .soft import at_cut

# protocol-bound: the labels Parquet contract
LABEL_COLUMNS = ("source_id", "relative_path", "label", "split")
# protocol-bound: the values of `fit.probe_confirm.rule` (profile/model.py) and the C status under `false_clear`
PRECISION_RULE, FALSE_CLEAR_RULE = "precision", "false_clear"
FALSE_CLEAR_ELSEWHERE = "fit.probe_confirm.rule is false_clear: C is fitted by curation.fit.probe_confirm"


@dataclass(frozen=True)
class ProbeRow:
    """One routed own pair with its gold label."""

    source_id: str
    relative_path: str
    split: str
    label: bool
    healthy: bool
    n_keywords: int
    p_own: float | None
    logit: float | None


@dataclass(frozen=True)
class ProbeFit:
    calibration: dict[str, Any]
    results: list[FitResult]
    a: float | None
    b: float | None

    @property
    def values(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for r in self.results:
            if r.status == FITTED:
                out.update({k: float(v) for k, v in r.values.items()})
        return out


def _points(rows: Sequence[ProbeRow], split: str, value: Any) -> list[Point]:
    out: list[Point] = []
    for r in rows:
        v = value(r)
        if r.split == split and v is not None and math.isfinite(v):
            out.append((float(v), r.label))
    return out


def platt_on_logits(logits: Sequence[float], labels: Sequence[bool], s: CalSettings) -> PlattMap:
    """p = sigmoid(a * logit + b) by the project's ridge logistic on the one logit feature. `fit_platt` is not used:
    it takes raw probabilities in [0, 1] (the VLM maps), and a probe logit is unbounded. A slope not above 0 is refused
    (the logit does not rise with the label)."""
    ys = np.asarray(labels, dtype=bool)
    if ys.all() or not ys.any():
        raise CalibrationRefused("one class only: a calibrator needs both present and absent labels")
    x = np.asarray(logits, dtype=np.float64)[:, None]
    model = fit_logistic(x, ys, l2=s.l2, max_iter=s.max_iter, tolerance=s.tolerance)
    if not model.coef[0] > 0:
        raise CalibrationRefused(f"the Platt slope is {model.coef[0]:.6g}, not above 0")
    return PlattMap(model.coef[0], model.intercept)


def fit_probe(
    rows: Sequence[ProbeRow], s: CalSettings, *, false_flag_budget: float, confirm_rule: str = PRECISION_RULE
) -> ProbeFit:
    """The pure fit (module docstring). `rows` with a null logit carry no probe evidence and are left out. Under
    `fit.probe_confirm.rule: false_clear` (`confirm_rule`), C is left `not_run` here: `curation.fit.probe_confirm` fits it
    on the population it acts on, with this fit's Platt map and B frozen (T-032 Part 3)."""
    scored = [r for r in rows if r.logit is not None and math.isfinite(r.logit)]
    dev = [(float(r.logit), r.label) for r in scored if r.split == DEV]  # type: ignore[arg-type]
    test = [(float(r.logit), r.label) for r in scored if r.split == TEST]  # type: ignore[arg-type]
    calibration: dict[str, Any] = {"dev_rows": len(dev), "test_rows": len(test)}
    small = small_reason(dev, test, s, "probe calibration")
    if small is not None:
        return ProbeFit({**calibration, "status": NOT_RUN, "reason": small}, [], None, None)
    try:
        m = platt_on_logits([v for v, _ in dev], [y for _, y in dev], s)
    except CalibrationRefused as exc:
        return ProbeFit({**calibration, "status": UNCONFIRMED, "reason": str(exc)}, [], None, None)
    p_test = apply_platt(m, [v for v, _ in test])
    rel = reliability(
        p_test,
        [y for _, y in test],
        bins=s.reliability_bins,
        resamples=s.bootstrap_resamples,
        seed=s.seed,
        method=s.interval_method,
        confidence=s.confidence,
    )
    ok = ece_confirms(rel, s.ece_max, s.confirm)
    calibration.update(
        {
            "a": m.a,
            "b": m.b,
            "test_ece": rel.ece,
            "test_ece_interval": [rel.lower, rel.upper],
            "ece_max": s.ece_max,
            "confirm": s.confirm,
            "bins": list(rel.rows),
            "status": FITTED if ok else UNCONFIRMED,
            "reason": ""
            if ok
            else f"test ECE {rel.ece:.4f} does not meet fit.calibration.ece_max {s.ece_max}",
        }
    )
    if not ok:
        return ProbeFit(calibration, [], None, None)

    def p_of(r: ProbeRow) -> float | None:
        return None if r.logit is None else float(apply_platt(m, [r.logit])[0])

    results: list[FitResult] = []
    for cls in HEALTH_CLASSES:
        part = [r for r in scored if r.healthy == (cls == "healthy")]
        results.append(_absent(part, cls, s, p_of))
        doubt = _doubt(part, cls, s, p_of, false_flag_budget)
        results.append(doubt)
        # C is chosen strictly above B's fitted cut (the settings refuse doubt >= confirm): where the two would
        # overlap, the flagging use keeps its cut and the unflagging one moves up (R-001)
        floor = doubt.values.get(f"decision.probe.doubt_p_max.{cls}") if doubt.status == FITTED else None
        if confirm_rule == PRECISION_RULE:
            results.append(_confirm(part, cls, s, p_of, floor))
        else:
            results.append(FitResult(f"probe_confirm_{cls}", NOT_RUN, FALSE_CLEAR_ELSEWHERE))
    return ProbeFit(calibration, results, m.a, m.b)


def _absent(rows: Sequence[ProbeRow], cls: str, s: CalSettings, p_of: Any) -> FitResult:
    name = f"probe_absent_{cls}"
    keys = (f"router.probe.absent.{cls}.p_own_max", f"router.probe.absent.{cls}.p_probe_max")
    single = [r for r in rows if r.n_keywords == 1 and r.p_own is not None]
    own_dev, own_test = _points(single, DEV, lambda r: r.p_own), _points(single, TEST, lambda r: r.p_own)
    pr_dev, pr_test = _points(single, DEV, p_of), _points(single, TEST, p_of)
    small = small_reason(own_dev, own_test, s, name)
    if small is not None:
        return FitResult(name, NOT_RUN, small)
    c_own = recall_cut(own_dev, own_test, below=True, s=s)
    c_probe = recall_cut(pr_dev, pr_test, below=True, s=s)
    counts = {
        "p_own": {"value": c_own.value, "dev_kept": c_own.dev_kept, "test_kept": c_own.test_kept},
        "p_probe": {"value": c_probe.value, "dev_kept": c_probe.dev_kept, "test_kept": c_probe.test_kept},
        "joint_caught": {
            split: sum(
                1
                for r in single
                if r.split == split
                and not r.label
                and c_own.reason == ""
                and c_probe.reason == ""
                and r.p_own is not None
                and r.p_own <= c_own.value
                and (p := p_of(r)) is not None
                and p <= c_probe.value
            )
            for split in (DEV, TEST)
        },
    }
    if c_own.reason or c_probe.reason:
        return FitResult(
            name, NOT_RUN, f"p_own: {c_own.reason or 'ok'}; p_probe: {c_probe.reason or 'ok'}", counts=counts
        )
    if not (c_own.confirmed and c_probe.confirmed):
        return FitResult(
            name,
            UNCONFIRMED,
            f"test recall below decision.recall_target {s.recall_target}: p_own kept {c_own.test_kept}, "
            f"p_probe kept {c_probe.test_kept}",
            counts=counts,
        )
    return FitResult(
        name,
        FITTED,
        "",
        values={keys[0]: c_own.value, keys[1]: c_probe.value},
        target={"decision.recall_target": s.recall_target},
        counts=counts,
    )


def _doubt(rows: Sequence[ProbeRow], cls: str, s: CalSettings, p_of: Any, budget: float) -> FitResult:
    name = f"probe_doubt_{cls}"
    key = f"decision.probe.doubt_p_max.{cls}"
    dev, test = _points(rows, DEV, p_of), _points(rows, TEST, p_of)
    small = small_reason(dev, test, s, name)
    if small is not None:
        return FitResult(name, NOT_RUN, small)
    cut = recall_cut(dev, test, below=True, s=s, target=1.0 - budget)
    counts = {
        "value": cut.value,
        "dev_present_kept_unflagged": cut.dev_kept,
        "test_present_kept_unflagged": cut.test_kept,
        "dev_absent_flagged": sum(1 for v, y in dev if not y and v <= cut.value),
        "test_absent_flagged": sum(1 for v, y in test if not y and v <= cut.value),
    }
    if cut.reason:
        return FitResult(name, NOT_RUN, cut.reason, counts=counts)
    if not cut.confirmed:
        return FitResult(
            name,
            UNCONFIRMED,
            f"test false-flag share above fit.false_flag_budget.probe_doubt {budget}",
            counts=counts,
        )
    return FitResult(
        name,
        FITTED,
        "",
        values={key: cut.value},
        target={"fit.false_flag_budget.probe_doubt": budget},
        counts=counts,
    )


def _confirm(rows: Sequence[ProbeRow], cls: str, s: CalSettings, p_of: Any, floor: float | None) -> FitResult:
    """The loosest precision cut; with `floor` (B's fitted cut), only cuts strictly above it are candidates, which is
    the same as fitting on the rows above the floor (a row below any candidate cut never counts in its precision)."""
    name = f"probe_confirm_{cls}"
    key = f"decision.probe.confirm_p_min.{cls}"
    if s.precision_target is None:
        return FitResult(name, NOT_RUN, "router.precision_target is not read by this fit")
    dev, test = _points(rows, DEV, p_of), _points(rows, TEST, p_of)
    if floor is not None:
        dev, test = [q for q in dev if q[0] > floor], [q for q in test if q[0] > floor]
    result = precision_cut(name, key, dev, test, s.precision_target, s, what=f"probe confirm ({cls})")
    if result.status != FITTED:
        return result
    # `precision_cut` floors the classes of the whole population; the precision itself rests on the items past the cut,
    # so the same floor applies to them on both splits (decision 469; step 5 shipped 0.997 on 11 test items)
    cut = result.values[key]
    n_dev, n_test = at_cut(dev, cut)[0], at_cut(test, cut)[0]
    if min(n_dev, n_test) >= s.min_items_per_class:
        return result
    return replace(
        result,
        status=UNCONFIRMED,
        reason=(
            f"cut {cut:.6g} rests on {n_dev} dev and {n_test} test items at or above it, minimum "
            f"ground_truth.min_items_per_class {s.min_items_per_class} on each split"
        ),
        values={},
        counts={**result.counts, "dev_at_or_above_cut": n_dev, "test_at_or_above_cut": n_test},
    )


# ---- the command -------------------------------------------------------------------------------------------------
def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def read_labels(path: Path) -> dict[tuple[str, str], tuple[bool, str]]:
    t = pq.read_table(path)
    missing = [c for c in LABEL_COLUMNS if c not in t.column_names]
    if missing:
        raise SystemExit(f"labels file {path} lacks the column(s) {missing}")
    out: dict[tuple[str, str], tuple[bool, str]] = {}
    for sid, rel, label, split in zip(*(t[c].to_pylist() for c in LABEL_COLUMNS), strict=True):
        if split not in (DEV, TEST) or not isinstance(label, bool):
            raise SystemExit(
                f"labels file {path}: split must be dev or test and label a boolean ({sid}, {rel})"
            )
        out[(sid, _nfc(rel))] = (label, split)
    return out


def collect_rows(
    store: Any, config: Any, labels: Mapping[tuple[str, str], tuple[bool, str]]
) -> list[ProbeRow]:
    """Routed own pairs of the profile's folder-mode sources joined with the labels and the probe logits."""
    from curation.concepts.settings import ConceptsSettings
    from curation.dedup import DedupSettings
    from curation.probe.reader import ProbeScores
    from curation.router.run import probe_identity_of, read_routing

    concepts = ConceptsSettings.from_config(config)
    probe = ProbeSettings.from_config(config)
    scores = ProbeScores(store, concepts, probe, DedupSettings.from_config(config))
    # the routing of THIS profile's probe evidence (RR1-1): the fit profile runs the probe, so its index is marked
    tables, _ = read_routing(store, concepts.gpu.source_ids, probe_identity_of(config))
    folder_ids = {s.id for s in concepts.sources}
    logits: dict[str, Mapping[tuple[str, int], float | None]] = {}
    out: list[ProbeRow] = []
    for t in tables:
        for r in t.to_pylist():
            sid, o = r["source_id"], r["concept_ordinal"]
            if sid not in folder_ids or o is None:
                continue
            lab = labels.get((sid, _nfc(r["relative_path"])))
            if lab is None:
                continue
            if sid not in logits:
                logits[sid] = scores.logits(sid)
            out.append(
                ProbeRow(
                    sid,
                    r["relative_path"],
                    lab[1],
                    lab[0],
                    not bool(r["folder_review"]),
                    int(r["n_keywords"] or 0),
                    r["p_present"],
                    logits[sid].get((r["content_id"], int(o))),
                )
            )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m curation.fit.probe", description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--profile", required=True, help="the calibration profile (its data root holds S3, S4, S6, probe)"
    )
    ap.add_argument(
        "--labels", required=True, type=Path, help="labels Parquet: source_id, relative_path, label, split"
    )
    ap.add_argument("--run-id", required=True, help="the fit run id (names the report directory)")
    ap.add_argument(
        "--write-artifact", action="store_true", help="write probe_calibrator.v0 when calibration passes"
    )
    ap.add_argument(
        "--artifact-profile", help="the profile whose data root receives the calibrator (default --profile)"
    )
    args = ap.parse_args(argv)
    from curation.profile.load import load_profile
    from curation.storage import Storage, StorageSettings

    root = Path.cwd()
    config = load_profile(args.profile, project_root=root)
    probe = ProbeSettings.from_config(config)
    if not probe.enabled:
        raise SystemExit(
            "concepts.probe.enabled is false in the fit profile: there are no probe scores to fit"
        )
    target = None
    if args.write_artifact:
        # RV2-4: checked before anything is written; S6 of the destination reads its own file name
        target = load_profile(args.artifact_profile or args.profile, project_root=root)
        target_probe = destination_probe(config, target, probe)
    cal = CalSettings.from_config(config, router=True, vlm=False)
    from curation.profile import thaw

    values = thaw(config.values)
    budget = values["fit"]["false_flag_budget"]["probe_doubt"]
    report_root = root / values["fit"]["report_root"] / args.run_id
    store = Storage.open_read_only(StorageSettings.from_config(config), root)
    try:
        rows = collect_rows(store, config, read_labels(args.labels))
        model_id = _model_id(store, config)
    finally:
        store.close()
    fit = fit_probe(
        rows, cal, false_flag_budget=float(budget), confirm_rule=values["fit"]["probe_confirm"]["rule"]
    )
    report = {
        "schema": "probe_fit_report.v0",
        "run_id": args.run_id,
        "profile": args.profile,
        "labels": str(args.labels),
        "model_id": model_id,
        "probe": probe.view(),
        "rows": {"total": len(rows), "with_logit": sum(r.logit is not None for r in rows)},
        "calibration": fit.calibration,
        "results": [_result_doc(r) for r in fit.results],
        "values": fit.values,
    }
    report_root.mkdir(parents=True, exist_ok=True)
    # newline="\n": committed evidence is the same bytes on every OS (text mode wrote CRLF on Windows, T-CIFIX-1129)
    (report_root / "probe_fit.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, default=_json), "utf-8", newline="\n"
    )
    (report_root / "probe_overlay.yaml").write_text(_overlay(fit.values, args.run_id), "utf-8", newline="\n")
    if target is not None and fit.a is not None and fit.b is not None:
        from curation.probe.calibrator import build_doc

        doc = build_doc(
            fit.a,
            fit.b,
            model_id=model_id,
            probe=probe,
            evidence={
                "report": str((report_root / "probe_fit.json").relative_to(root)),
                "run_id": args.run_id,
            },
        )
        out = Storage.open(StorageSettings.from_config(target), root, args.run_id)
        try:
            from curation.storage.base import write_bytes

            write_bytes(
                out.backend,
                target_probe.calibrator_artifact,
                json.dumps(doc, sort_keys=True).encode("utf-8"),
            )
        finally:
            out.close(args.run_id)
    print(json.dumps({"calibration": fit.calibration.get("status"), "values": fit.values}, sort_keys=True))
    return 0


def destination_probe(source: Any, target: Any, probe: ProbeSettings) -> ProbeSettings:
    """The destination profile's validated probe settings, refused (`SystemExit`, before any write) when its S6 would
    refuse or never read the calibrator: the probe is off there, its result settings (`ProbeSettings.view`, which
    `probe.calibrator.parse_doc` compares) differ, or it scores with another embedding model."""
    from curation.concepts.settings import ConceptsSettings

    dest = ProbeSettings.from_config(target)
    where = "the --artifact-profile destination"
    if not dest.enabled:
        raise SystemExit(f"{where} has concepts.probe.enabled false: its S6 would never read the calibrator")
    if dest.view() != probe.view():
        raise SystemExit(
            f"{where} has other concepts.probe result settings than the fit profile: its S6 would refuse the calibrator"
        )
    model = ConceptsSettings.from_config(source).main.identity()
    if ConceptsSettings.from_config(target).main.identity() != model:
        raise SystemExit(
            f"{where} scores with another embedding model than the fit profile (R-004: refit there)"
        )
    return dest


def _model_id(store: Any, config: Any) -> str:
    from curation.concepts.settings import ConceptsSettings
    from curation.router.inputs import StorageInputs

    return str(StorageInputs(store, ConceptsSettings.from_config(config), None).model_id())


def _result_doc(r: FitResult) -> dict[str, Any]:
    d = asdict(r)
    return {k: d[k] for k in ("name", "status", "reason", "values", "target", "counts", "metrics")}


def _json(v: Any) -> Any:
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, tuple):
        return list(v)
    raise TypeError(f"not JSON: {type(v).__name__}")


def _overlay(values: Mapping[str, float], run_id: str) -> str:
    """The confirmed keys as a YAML fragment (nested mappings), to be layered by the run's profile; empty when none."""
    tree: dict[str, Any] = {}
    for key, v in sorted(values.items()):
        cur = tree
        parts = key.split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = v
    lines = [f"# T-032 probe fit {run_id}: confirmed keys only (evidence: probe_fit.json beside this file)"]

    def emit(node: Mapping[str, Any], depth: int) -> None:
        for k, v in node.items():
            if isinstance(v, Mapping):
                lines.append("  " * depth + f"{k}:")
                emit(v, depth + 1)
            else:
                lines.append("  " * depth + f"{k}: {v!r}")

    emit(tree, 0)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
