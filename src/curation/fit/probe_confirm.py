"""Use C's cut on the population it acts on (T-032 Part 3; decisions 499, 500, 505; R-001, R-004, R-007):
`python -m curation.fit.probe_confirm`, under `fit.probe_confirm.rule: false_clear`.

1. **Cohort (RV2-2).** S8 is replayed read-only (`decision.run.replay_decisions`) on the calibration profile's bound
   inputs under two policies that differ only in C: the profile's (C at its sentinel) and an eligibility policy (C cut 0
   in each class, B unchanged). A representative is in the cohort only when the sentinel decision is queued (`review` or
   `uncertain`) and the eligibility decision is a `KEEP` without the `uncertain` flag carrying `PROBE_CONFIRMED`: the
   rows C really clears. Since C compares `p_probe >= cut` per row, a cut `c` clears exactly the cohort rows at or above
   it. Rows with the marker whose doubt stays (outer filter doubt) are counted apart, never cleared.
2. **Floor (decision 500).** Per health class, at least `ground_truth.min_items_per_class` present and absent cohort pairs
   on dev and on the calibration test, else that class keeps its sentinel (`not_run`).
3. **Dev choice, frozen (RV2-3).** From dev points alone: the lowest observed dev `p_probe` strictly above B's frozen
   cut (every one when B is a sentinel) whose cleared absent pairs (`p >= cut`) are at most
   `floor(fit.false_clear_budget.probe_confirm x dev absent)`; it must clear at least one present dev pair. The choice is
   written to the report before the test points are read.
4. **Confirmation, once.** The frozen cut on the calibration test: the share of absent pairs it leaves uncleared must
   meet `1 - budget` under `fit.confirm` and `fit.intervals`. That split also served B, so the result is labelled
   **conditional development evidence** (decision 505); the held-out comparison decides.

Writes `<fit.report_root>/<run id>/probe_confirm_fit.json` and `probe_confirm_overlay.yaml` (the C keys only; the header
names the report and its sha256). Never a calibrator, never a typed threshold."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.decision.policy import KEEP as KEEP_OUTCOME
from curation.decision.policy import PROBE_CONFIRMED as CONFIRMED
from curation.decision.policy import REVIEW as REVIEW_OUTCOME
from curation.decision.policy import UNCERTAIN_FLAG as UNCERTAIN
from curation.probe.settings import HEALTH_CLASSES, ClassCuts, DecisionProbe

from .cal_cuts import Point, small_reason
from .cal_settings import CalSettings
from .result import DEV, FITTED, NOT_RUN, TEST, UNCONFIRMED, meets

# protocol-bound: the replay variants and the label every report of this fit carries (decision 505)
SENTINEL, ELIGIBLE = "sentinel", "eligible"
CONDITIONAL = "conditional development evidence"
# protocol-bound: the eligibility cut, "every eligible row" (in memory only, never a profile value or an output)
EVERY_ROW = 0.0


@dataclass(frozen=True)
class CohortRow:
    source_id: str
    relative_path: str
    split: str
    label: bool
    healthy: bool
    p_probe: float


@dataclass(frozen=True)
class ConfirmResult:
    cls: str
    status: str
    reason: str
    cut: float | None = None
    counts: dict[str, Any] = field(default_factory=dict)


def _queued(d: Mapping[str, Any]) -> bool:
    return d["outcome"] == REVIEW_OUTCOME or UNCERTAIN in d["flags"]


def _cleared(d: Mapping[str, Any]) -> bool:
    return d["outcome"] == KEEP_OUTCOME and UNCERTAIN not in d["flags"] and CONFIRMED in d["reasons"]


def transitions(sentinel: pa.Table, eligible: pa.Table) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """(cleared, marker only): occurrences `(source_id, relative_path)` a C cut of 0 clears (queued under the sentinel,
    an unflagged `KEEP` with `PROBE_CONFIRMED` under the eligibility policy), and those that carry the marker while the
    decision is not cleared that way."""
    cols = ("occurrence_id", "outcome", "flags", "reasons")
    before = {
        (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]): r
        for r in sentinel.select(list(cols)).to_pylist()
    }
    cleared: set[tuple[str, str]] = set()
    marker: set[tuple[str, str]] = set()
    for r in eligible.select(list(cols)).to_pylist():
        key = (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])
        if CONFIRMED not in r["reasons"]:
            continue
        b = before.get(key)
        if b is not None and _queued(b) and _cleared(r) and CONFIRMED not in b["reasons"]:
            cleared.add(key)
        else:
            marker.add(key)
    return cleared, marker


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def cohort_rows(
    cleared: set[tuple[str, str]],
    routing: Sequence[Mapping[str, Any]],
    labels: Mapping[tuple[str, str], tuple[bool, str]],
) -> list[CohortRow]:
    """The labelled cleared representatives, with the S6 `probe_p` and health class of their routing row."""
    keys = {(sid, _nfc(rel)) for sid, rel in cleared}
    out: list[CohortRow] = []
    for r in routing:
        sid, rel = r["source_id"], r["relative_path"]
        if (sid, _nfc(rel)) not in keys or r["concept_ordinal"] is None:
            continue
        lab = labels.get((sid, _nfc(rel)))
        p = r["probe_p"]
        if lab is None or p is None or not math.isfinite(p):
            continue
        out.append(CohortRow(sid, rel, lab[1], lab[0], not bool(r["folder_review"]), float(p)))
    return out


def census(rows: Sequence[CohortRow], floors: Mapping[str, float | None]) -> dict[str, Any]:
    """Counts only (predeclared, RV2-3): per class and split, present and absent cohort pairs, and those above B."""
    out: dict[str, Any] = {}
    for cls in HEALTH_CLASSES:
        b = floors.get(cls)
        part = [r for r in rows if r.healthy == (cls == "healthy")]
        out[cls] = {
            split: {
                "present": sum(1 for r in part if r.split == split and r.label),
                "absent": sum(1 for r in part if r.split == split and not r.label),
                "present_above_b": sum(
                    1 for r in part if r.split == split and r.label and (b is None or r.p_probe > b)
                ),
                "absent_above_b": sum(
                    1 for r in part if r.split == split and not r.label and (b is None or r.p_probe > b)
                ),
            }
            for split in (DEV, TEST)
        }
    return out


def choose_cut(
    dev: Sequence[Point], budget: float, b_floor: float | None
) -> tuple[float | None, dict[str, Any]]:
    """The dev choice (step 3 of the module docstring), from dev points alone; `(None, counts)` when no candidate meets
    the budget or the cut clears no present pair."""
    absent = sum(1 for _, y in dev if not y)
    allowed = math.floor(budget * absent + 1e-9)  # numeric tolerance of a float product, not a threshold
    candidates = sorted({v for v, _ in dev if b_floor is None or v > b_floor})
    counts: dict[str, Any] = {
        "dev_absent": absent,
        "allowed_false_clears": allowed,
        "candidates": len(candidates),
    }
    for c in candidates:
        wrong = sum(1 for v, y in dev if not y and v >= c)
        if wrong <= allowed:
            right = sum(1 for v, y in dev if y and v >= c)
            counts.update({"dev_absent_cleared": wrong, "dev_present_cleared": right})
            if right == 0:
                counts["reason"] = "the lowest cut within the budget clears no present dev pair"
                return None, counts
            return c, counts
    counts["reason"] = "no candidate cut keeps the dev false clears within the budget"
    return None, counts


def confirm_cut(
    test: Sequence[Point], cut: float, budget: float, s: CalSettings
) -> tuple[bool, dict[str, Any]]:
    """The one evaluation of the frozen cut on the calibration test."""
    absent = sum(1 for _, y in test if not y)
    wrong = sum(1 for v, y in test if not y and v >= cut)
    right = sum(1 for v, y in test if y and v >= cut)
    ok = meets(absent - wrong, absent, 1.0 - budget, s.confirm, s.interval_method, s.confidence)
    return ok, {"test_absent": absent, "test_absent_cleared": wrong, "test_present_cleared": right}


def fit_confirm(
    rows: Sequence[CohortRow],
    s: CalSettings,
    *,
    budget: float,
    floors: Mapping[str, float | None],
    log: list[str] | None = None,
) -> list[ConfirmResult]:
    """Steps 2-4 per health class. `log` receives the order of reads (a dev choice is always logged before its test)."""
    order = log if log is not None else []
    out: list[ConfirmResult] = []
    for cls in HEALTH_CLASSES:
        part = [r for r in rows if r.healthy == (cls == "healthy")]
        dev = [(r.p_probe, r.label) for r in part if r.split == DEV]
        test = [(r.p_probe, r.label) for r in part if r.split == TEST]
        small = small_reason(dev, test, s, f"probe confirm cohort ({cls})")
        if small is not None:
            out.append(ConfirmResult(cls, NOT_RUN, small))
            continue
        cut, counts = choose_cut(dev, budget, floors.get(cls))
        counts["b_floor"] = floors.get(cls)
        order.append(f"dev:{cls}")
        if cut is None:
            out.append(ConfirmResult(cls, NOT_RUN, str(counts.pop("reason")), None, counts))
            continue
        ok, test_counts = confirm_cut(test, cut, budget, s)
        order.append(f"test:{cls}")
        counts.update(test_counts)
        if not ok:
            reason = (
                f"calibration test: false-clear share above fit.false_clear_budget.probe_confirm {budget}"
            )
            out.append(ConfirmResult(cls, UNCONFIRMED, reason, cut, counts))
        else:
            out.append(ConfirmResult(cls, FITTED, "", cut, counts))
    return out


# ---- the command -------------------------------------------------------------------------------------------------
def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def cohort_digest(rows: Sequence[CohortRow]) -> str:
    keys = sorted((r.source_id, _nfc(r.relative_path), r.label, r.split, r.p_probe) for r in rows)
    return _sha(json.dumps(keys).encode("utf-8"))


def overlay_text(results: Sequence[ConfirmResult], run_id: str, report_sha: str) -> str:
    lines = [
        f"# T-032 Part 3 C fit {run_id} ({CONDITIONAL}): fitted C keys only; evidence probe_confirm_fit.json "
        f"beside this file, {report_sha}"
    ]
    fitted = [r for r in results if r.status == FITTED and r.cut is not None]
    if fitted:
        lines += ["decision:", "  probe:", "    confirm_p_min:"]
        lines += [f"      {r.cls}: {r.cut!r}" for r in fitted]
    return "\n".join(lines) + "\n"


def frozen_policies(probe: DecisionProbe | None) -> dict[str, DecisionProbe | None]:
    """The two replay variants: the profile's probe (C must be a sentinel) and C at 0 with B unchanged. Built
    directly, so the profile rule B < C (`DecisionProbe.from_values`) is not applied to the in-memory 0 cut."""
    b = probe.doubt_p_max if probe is not None else ClassCuts(None, None)
    return {SENTINEL: probe, ELIGIBLE: DecisionProbe(b, ClassCuts(EVERY_ROW, EVERY_ROW))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m curation.fit.probe_confirm", description=__doc__.split("\n\n")[0]
    )
    ap.add_argument("--profile", required=True, help="the calibration profile (B frozen, C at its sentinel)")
    ap.add_argument(
        "--labels", required=True, type=Path, help="labels Parquet: source_id, relative_path, label, split"
    )
    ap.add_argument("--run-id", required=True, help="the fit run id (names the report directory)")
    args = ap.parse_args(argv)
    from curation.cli.compose import decision_inputs, decision_parts
    from curation.decision.run import replay_decisions
    from curation.probe.settings import ProbeSettings
    from curation.profile import thaw
    from curation.profile.load import load_profile
    from curation.router.run import probe_artifact_identity, probe_identity_of, read_routing
    from curation.storage import Storage, StorageSettings

    from .probe import read_labels

    root = Path.cwd()
    config = load_profile(args.profile, project_root=root)
    values = thaw(config.values)
    from .evidence import report_dir

    out = report_dir(root, values["fit"]["report_root"], args.run_id)
    if values["fit"]["probe_confirm"]["rule"] != "false_clear":
        raise SystemExit("fit.probe_confirm.rule is not false_clear: C is fitted by curation.fit.probe")
    stage = ProbeSettings.from_config(config)
    if not stage.enabled:
        raise SystemExit(
            "concepts.probe.enabled is false in the fit profile: there are no probe scores to fit"
        )
    budget = float(values["fit"]["false_clear_budget"]["probe_confirm"])
    ds, concepts = decision_parts(config)
    if ds.probe is not None and any(ds.probe.confirm_p_min.of(h) is not None for h in (True, False)):
        raise SystemExit(
            "decision.probe.confirm_p_min is fitted in the fit profile: C is fitted from its sentinel"
        )
    floors = {
        cls: None if ds.probe is None else ds.probe.doubt_p_max.of(cls == "healthy") for cls in HEALTH_CLASSES
    }
    cal = CalSettings.from_config(config, router=True, vlm=False)
    labels_bytes = args.labels.read_bytes()
    labels = read_labels(args.labels)
    store = Storage.open_read_only(StorageSettings.from_config(config), root)
    try:
        calibrator = probe_artifact_identity(store, stage)
        tables, _ = read_routing(store, concepts.gpu.source_ids, probe_identity_of(config))
        routing = [r for t in tables for r in t.to_pylist()]
        if not any(r["probe_p"] is not None for r in routing):
            raise SystemExit(
                "the routing index carries no probe_p (an uncalibrated index): route with the calibrator"
            )
        inputs = decision_inputs(store, config, ds, concepts)
        replay = replay_decisions(ds, inputs, frozen_policies(ds.probe))
    finally:
        store.close()
    cleared, marker = transitions(replay[SENTINEL], replay[ELIGIBLE])
    rows = cohort_rows(cleared, routing, labels)
    order: list[str] = []
    results = fit_confirm(rows, cal, budget=budget, floors=floors, log=order)
    report = {
        "schema": "probe_confirm_fit_report.v0",
        "label": CONDITIONAL,
        "run_id": args.run_id,
        "profile": args.profile,
        "labels": str(args.labels),
        "labels_sha256": _sha(labels_bytes),
        "rule": "false_clear",
        "budget": budget,
        "confirm": cal.confirm,
        "b_frozen": floors,
        "calibrator_identity": calibrator,
        "replay_stage_hash": ds.stage_hash,
        "replay": {k: v.num_rows for k, v in replay.items()},
        "cleared_occurrences": len(cleared),
        "marker_only_occurrences": len(marker),
        "cohort_digest": cohort_digest(rows),
        "census": census(rows, floors),
        "read_order": order,
        "results": [r.__dict__ for r in results],
    }
    from . import evidence as evidence_mod

    out.mkdir(parents=True, exist_ok=True)
    fit_path = out / "probe_confirm_fit.json"
    overlay_path = out / "probe_confirm_overlay.yaml"
    old_fit = fit_path.read_bytes() if fit_path.exists() else None
    old_overlay = overlay_path.read_bytes() if overlay_path.exists() else None
    body = json.dumps(report, indent=2, sort_keys=True).encode("utf-8")
    # newline="\n": the overlay is the same bytes on every OS, like the report beside it (T-CIFIX-1129)
    overlay_bytes = overlay_text(results, args.run_id, _sha(body)).encode("utf-8")
    try:
        evidence_mod.write_atomic(fit_path, body)
        evidence_mod.write_atomic(overlay_path, overlay_bytes)
    except BaseException as exc:
        evidence_mod.restore_files([(fit_path, old_fit), (overlay_path, old_overlay)], exc)
        raise
    print(json.dumps({r.cls: [r.status, r.cut] for r in results}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
