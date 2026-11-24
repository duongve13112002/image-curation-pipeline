"""Scoring that needs the run's own tables, not only the manifest (decision 363: say what works and what does not).

Three measurements on the held-out rows of the label table, each from Parquet exports of one run (`export-run`):

* **Near-duplicate clustering**: the pipeline's S5 cluster table (`clusters_rep`) against `near_dup_group`: pair recall
  and precision (counted from the group/cluster contingency table, never all pairs), the share of groups that stayed
  whole, and the clusters that mixed two groups or a group with a foreign image. Natural duplicates of the public sets
  that the key does not know count as wrong pairs: the table says so.
* **S7 (Haiku)**: calls per request kind and band, status counts, the discrimination of the raw own-concept probability
  against the label (AUC with a DeLong interval; an accuracy only at a cut the caller names, never 0.5), spend in calls
  (ledger count, rows, answers, attempts) and tokens, against the budget. The key has no per-candidate or per-keyword
  truth, so candidate and keyword requests are counted but not scored for correctness.
* **Soft-signal separation**: how well each S2/S1 score (blur, compression, watermark, text) separates the images edited
  with the matching operation from clean images (AUC with an interval). The five soft filters are OFF in the accepted
  configuration (decision 357): these numbers are "measured, not used by any decision".
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from math import comb
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from .score import CONSTRUCTION_NEGATIVE_NOTE, construction_negative, key_says_folder_present, wilson
from .spec import SpecError, v_float, v_int, v_list, v_obj, v_str

SCHEMA = {
    "confidence": v_float(0.5, 0.999),
    "min_rows": v_int(2),  # fewest rows in each class before an AUC is printed
    "separation": v_obj(
        {
            "blur": {
                "signals": v_list(v_str, min_len=1),
                "ops": v_list(v_str),
                "pool_defects": v_list(v_str),
            },
            "compression": {
                "signals": v_list(v_str, min_len=1),
                "ops": v_list(v_str),
                "pool_defects": v_list(v_str),
            },
            "watermark": {
                "signals": v_list(v_str, min_len=1),
                "ops": v_list(v_str),
                "pool_defects": v_list(v_str),
            },
            "text": {
                "signals": v_list(v_str, min_len=1),
                "ops": v_list(v_str),
                "pool_defects": v_list(v_str),
            },
        }
    ),
}
LABEL_ONLY = "measured, not used by any decision"


def load_config(path: Path) -> dict[str, Any]:
    return dict(v_obj(SCHEMA)(yaml.safe_load(path.read_text(encoding="utf-8")), ""))


def load_labels(path: Path, split: str) -> list[dict[str, Any]]:
    rows = pq.read_table(path).to_pylist()
    return [r for r in rows if split == "all" or r["split"] == split]


def auc_delong(pos: Sequence[float], neg: Sequence[float], confidence: float) -> tuple[float, float, float]:
    """AUC = P(score of a positive > score of a negative), ties count half; DeLong's variance; normal interval."""
    x, y = np.sort(np.asarray(pos, dtype=float)), np.sort(np.asarray(neg, dtype=float))
    m, n = len(x), len(y)
    if m < 2 or n < 2:
        raise ValueError("need at least 2 rows in each class")
    v10 = (
        np.searchsorted(y, x, "left") + 0.5 * (np.searchsorted(y, x, "right") - np.searchsorted(y, x, "left"))
    ) / n
    below = m - np.searchsorted(x, y, "right")  # positives above each negative
    equal = np.searchsorted(x, y, "right") - np.searchsorted(x, y, "left")
    v01 = (below + 0.5 * equal) / m
    auc = float(v10.mean())
    se = float((np.var(v10, ddof=1) / m + np.var(v01, ddof=1) / n) ** 0.5)
    z = NormalDist().inv_cdf((1 + confidence) / 2)
    return auc, max(0.0, auc - z * se), min(1.0, auc + z * se)


# ---- near-duplicate clustering --------------------------------------------------------------------------------------
def cluster_score(
    labels: Sequence[Mapping[str, Any]], clusters: Sequence[Mapping[str, Any]], confidence: float
) -> dict[str, Any]:
    """Pair and group agreement of the S5 clusters with `near_dup_group`, on the labelled rows that have a cluster."""
    cid = {(c["source_id"], c["relative_path"]): c["cluster_id"] for c in clusters}
    scored = [(r, cid[(r["source_id"], r["relative_path_in_source"])]) for r in labels
              if (r["source_id"], r["relative_path_in_source"]) in cid]  # fmt: skip
    cells: Counter[tuple[str, str]] = Counter()
    by_group: Counter[str] = Counter()
    by_cluster: Counter[str] = Counter()
    group_clusters: dict[str, set[str]] = defaultdict(set)
    cluster_groups: dict[str, set[str | None]] = defaultdict(set)
    for r, c in scored:
        g = r["near_dup_group"]
        by_cluster[c] += 1
        cluster_groups[c].add(g)
        if g:
            by_group[g] += 1
            cells[(g, c)] += 1
            group_clusters[g].add(c)
    truth_pairs = sum(comb(n, 2) for n in by_group.values())
    cluster_pairs = sum(comb(n, 2) for n in by_cluster.values())
    hit = sum(comb(n, 2) for n in cells.values())
    groups = [g for g, n in by_group.items() if n >= 2]
    whole = sum(1 for g in groups if len(group_clusters[g]) == 1)
    mixed = sum(
        1 for c, gs in cluster_groups.items() if len(gs) > 1
    )  # two groups, or a group with ungrouped images

    def w(k: int, n: int) -> tuple[float | None, float | None]:
        return (None, None) if n == 0 else wilson(k, n, confidence)

    return {
        "rows_scored": len(scored),
        "rows_without_cluster": len(labels) - len(scored),
        "groups_with_2_or_more_scored_members": len(groups),
        "groups_kept_whole": (whole, len(groups), *w(whole, len(groups))),
        "pair_recall": (hit, truth_pairs, *w(hit, truth_pairs)),
        "pair_precision": (hit, cluster_pairs, *w(hit, cluster_pairs)),
        "foreign_pairs": cluster_pairs - hit,
        "clusters_mixing_group_and_other": mixed,
        "note": "pairs are not independent; the Wilson interval is indicative. Natural duplicates the key does not "
        "know count as foreign pairs. Crop copies are expected missed (dedup.crop_copies.enabled is false).",
    }


# ---- S7 -------------------------------------------------------------------------------------------------------------
def s7_score(
    labels: Sequence[Mapping[str, Any]],
    calls: Sequence[Mapping[str, Any]],
    routing: Sequence[Mapping[str, Any]],
    answers: Sequence[Mapping[str, Any]],
    ledger: Mapping[str, Any],
    confidence: float,
    min_rows: int,
    p_cut: float | None,
) -> dict[str, Any]:
    """`calls`: `vlm_calls` rows; `routing`: (cluster_id, band) rows; `answers`: the answer store (attempts, tokens)."""
    band = {r["cluster_id"]: r["band"] for r in routing}
    key = {(r["source_id"], r["relative_path_in_source"]): r for r in labels}
    mine = [c for c in calls if (c["source_id"], c["relative_path"]) in key]
    per_band: Counter[tuple[str, str]] = Counter(
        (band.get(c["cluster_id"], "unknown"), c["request_kind"]) for c in mine
    )
    status = Counter((c["request_kind"], c["status"]) for c in mine)
    # T-E2EX defect 4: a row is scored by the data it carries, not by its status. An `unadjudicated` row (no calibration
    # entry, budget, ...) still holds the raw answer; selecting `status == ok` dropped every row of a run whose calibration
    # file lacked a kind (0 own rows scored). The raw AUC needs no calibration; a fitted cut applies to calibrated rows only.
    answered = [c for c in mine if c["raw_p_present"] is not None]
    own = [c for c in answered if c["request_kind"] == "own"]
    pos = [c["raw_p_present"] for c in own if key[(c["source_id"], c["relative_path"])]["folder_correct"]]
    neg = [
        c["raw_p_present"] for c in own if construction_negative(key[(c["source_id"], c["relative_path"])])
    ]
    calibrated = [c for c in own if c.get("p_present") is not None]
    cal_pos = [
        c["p_present"] for c in calibrated if key[(c["source_id"], c["relative_path"])]["folder_correct"]
    ]
    cal_neg = [
        c["p_present"] for c in calibrated if construction_negative(key[(c["source_id"], c["relative_path"])])
    ]
    unadjudicated: Counter[tuple[str, str, str]] = Counter(
        (c["request_kind"], c["status"], str(c.get("reason"))) for c in mine if c["status"] != "ok"
    )
    no_answer: Counter[str] = Counter(c["request_kind"] for c in mine if c["raw_p_present"] is None)
    left_out = sum(
        1
        for c in own
        if key[(c["source_id"], c["relative_path"])]["off_topic"]
        and key_says_folder_present(key[(c["source_id"], c["relative_path"])])
    )
    out: dict[str, Any] = {
        "calls_rows_in_scope": len(mine),
        "calls_rows_outside_scope": len(calls) - len(mine),
        "calls_per_band_and_kind": {f"{b}/{k}": n for (b, k), n in sorted(per_band.items())},
        "status_per_kind": {f"{k}/{s}": n for (k, s), n in sorted(status.items())},
        "own_requests_scored": {"in_own_folder": len(pos), "off_topic": len(neg)},
        "own_rows_answered": len(own),  # every own row that carries a raw answer, whatever its status
        "own_rows_calibrated": len(calibrated),
        "own_rows_answered_not_calibrated": len(own) - len(calibrated),
        "rows_without_answer_per_kind": dict(sorted(no_answer.items())),
        "unadjudicated_rows_per_kind_status_reason": {
            f"{k}/{s}/{r}": n for (k, s, r), n in sorted(unadjudicated.items())
        },
        "off_topic_own_requests_left_out_key_says_present": left_out,
        "off_topic_negatives": CONSTRUCTION_NEGATIVE_NOTE,
        "candidate_and_keyword": "counted only: the key has no per-candidate or per-keyword truth, correctness not scored",
    }
    if len(pos) >= min_rows and len(neg) >= min_rows:
        out["own_raw_p_present_auc"] = auc_delong(pos, neg, confidence)
    else:
        out["own_raw_p_present_auc"] = (
            f"not computed: {len(pos)} in-folder and {len(neg)} off-topic rows, need {min_rows}"
        )
    if (
        p_cut is not None
    ):  # the fitted cut is on the CALIBRATED probability: only calibrated rows are measured against it
        n_cal = len(cal_pos) + len(cal_neg)
        ok = sum(1 for p in cal_pos if p >= p_cut) + sum(1 for p in cal_neg if p < p_cut)
        out["own_accuracy_at_cut"] = {"cut": p_cut, "correct": ok, "n": n_cal,
                                      "wilson": wilson(ok, n_cal, confidence) if n_cal else None,
                                      "answered_rows_not_calibrated_left_out": len(own) - len(calibrated)}  # fmt: skip
    else:
        out["own_accuracy_at_cut"] = (
            "no cut given (a 0.5 threshold is never used; pass the fitted decision.vlm_present_p_min)"
        )
    tokens = {
        k: sum(int(a[k] or 0) for a in answers)
        for k in ("usage_input_tokens", "usage_output_tokens", "usage_thinking_tokens")
    }
    out["spend"] = {
        "ledger_counted_calls": ledger.get("counted"),
        "budget_calls": ledger.get("budget"),
        "budget_used_share": (
            ledger["counted"] / ledger["budget"]
            if ledger.get("budget") and ledger.get("counted") is not None
            else None
        ),
        "vlm_calls_rows": len(calls),
        "answers": len(answers),
        "attempts_sent_sum_over_answers": sum(int(a["attempts_sent"]) for a in answers),
        "tokens": tokens,
        "usd": "not computed: no price is verified in the repository",
    }
    return out


# ---- soft-signal separation -----------------------------------------------------------------------------------------
def separation_score(
    labels: Sequence[Mapping[str, Any]], signals: Sequence[Mapping[str, Any]], cfg: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Per filter and signal: AUC of the signal for images edited with the filter's operations (or from a pool with its
    defect) against clean images. Gold-copy rows, near-duplicate members, defects and foreign images are in neither class."""
    value = {(s["source_id"], s["relative_path"], s["signal"]): s["value"] for s in signals}
    rows: list[dict[str, Any]] = []
    for name, f in cfg["separation"].items():

        def hit(r: Mapping[str, Any], f: Mapping[str, Any] = f) -> bool:
            return bool(set(r["edit_ops"]) & set(f["ops"])) or r["pool_defect"] in f["pool_defects"]

        base = [
            r for r in labels if not r["is_gold_copy"] and r["defect"] == "none" and not r["near_dup_group"]
        ]
        for signal in f["signals"]:

            def val(r: Mapping[str, Any], signal: str = signal) -> float | None:
                v = value.get((r["source_id"], r["relative_path_in_source"], signal))
                return None if v is None or v != v else float(v)

            pos_rows = [r for r in base if hit(r)]
            neg_rows = [r for r in base if not hit(r) and r["edit_count"] == 0 and r["pool_defect"] == "none" and not r["off_topic"]]  # fmt: skip
            pos = [v for r in pos_rows if (v := val(r)) is not None]
            neg = [v for r in neg_rows if (v := val(r)) is not None]
            row: dict[str, Any] = {
                "filter": name,
                "signal": signal,
                "positives": len(pos),
                "clean": len(neg),
                "positives_without_value": len(pos_rows)
                - len(pos),  # dropped: the export has no value for the signal
                "clean_without_value": len(neg_rows) - len(neg),
                "label": LABEL_ONLY,
            }
            if len(pos) >= cfg["min_rows"] and len(neg) >= cfg["min_rows"]:
                auc, lo, hi = auc_delong(pos, neg, cfg["confidence"])
                row |= {
                    "auc": auc,
                    "ci_low": lo,
                    "ci_high": hi,
                    "note": "AUC above 0.5: higher score on edited images; below 0.5: lower",
                }
            else:
                row["auc"] = None
                row["note"] = (
                    f"not computed: need {cfg['min_rows']} rows in each class (signal absent from the export or too few rows)"
                )
            rows.append(row)
    return rows


# ---- too small ------------------------------------------------------------------------------------------------------
def too_small_statement(labels: Iterable[Mapping[str, Any]], min_side_px: int | None) -> str:
    tiny = [r for r in labels if r["defect"] == "tiny" and r["width"] is not None and r["height"] is not None]
    if min_side_px is None:
        return "TOO_SMALL: the run's integrity.min_side_px was not given, so whether it is tested cannot be said."
    sides = [min(r["width"], r["height"]) for r in tiny]
    if not sides or all(s >= min_side_px for s in sides):
        return (f"TOO_SMALL is NOT TESTED: integrity.min_side_px is {min_side_px}, and every generated tiny image "
                f"has a shorter side of at least {min_side_px} px, so no tiny image is a hard defect in this run.")  # fmt: skip
    cut = sum(1 for s in sides if s < min_side_px)
    return f"TOO_SMALL is tested on {cut} of {len(sides)} tiny images (integrity.min_side_px {min_side_px})."


# ---- report ---------------------------------------------------------------------------------------------------------
def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.3f}"
    if isinstance(v, tuple):
        return "(" + ", ".join(_fmt(x) for x in v) + ")"
    return str(v)


def report_markdown(split: str, parts: Mapping[str, Any]) -> str:
    lines = [
        f"# Run scoring on the `{split}` split (decision 363: failures are listed, nothing is hidden)",
        "",
    ]
    lines += [f"- {parts['too_small']}", ""]
    for key, title in (("clusters", "Near-duplicate clustering"), ("s7", "S7 (Haiku)")):
        lines += [f"## {title}", ""]
        if parts.get(key) is None:
            lines += ["not scored: its export was not given.", ""]
            continue
        lines += [f"- {k}: {_fmt(v)}" for k, v in parts[key].items()]
        lines.append("")
    lines += [
        f"## Soft-signal separation ({LABEL_ONLY})",
        "",
        "| filter | signal | positives | clean | without value (pos / clean) | AUC | interval | note |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in parts["separation"]:
        ci = f"{r['ci_low']:.3f} to {r['ci_high']:.3f}" if r["auc"] is not None else ""
        lines.append(
            f"| {r['filter']} | {r['signal']} | {r['positives']} | {r['clean']} | "
            f"{r['positives_without_value']} / {r['clean_without_value']} | {_fmt(r['auc'])} | {ci} | {r['note']} |"
        )
    return "\n".join(lines) + "\n"


def read_export(folder: Path, name: str) -> list[dict[str, Any]] | None:
    path = folder / f"{name}.parquet"
    return pq.read_table(path).to_pylist() if path.is_file() else None


def score_run(
    labels_path: Path,
    split: str,
    exports: Path,
    config: Path,
    out: Path,
    *,
    min_side_px: int | None,
    p_cut: float | None,
) -> dict[str, Any]:
    cfg = load_config(config)
    labels = load_labels(labels_path, split)
    if not labels:
        raise SpecError(f"no label rows in split {split!r}")
    clusters, calls = read_export(exports, "clusters"), read_export(exports, "vlm_calls")
    signals = read_export(exports, "signals") or []
    ledger_path = exports / "ledger.json"
    parts: dict[str, Any] = {
        "too_small": too_small_statement(labels, min_side_px),
        "clusters": None if clusters is None else cluster_score(labels, clusters, cfg["confidence"]),
        "s7": None
        if calls is None
        else s7_score(
            labels,
            calls,
            read_export(exports, "routing") or [],
            read_export(exports, "answers") or [],
            json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {},
            cfg["confidence"],
            cfg["min_rows"],
            p_cut,
        ),  # fmt: skip
        "separation": separation_score(labels, signals, cfg),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "run_score.md").write_text(report_markdown(split, parts), encoding="utf-8")
    (out / "run_score.json").write_text(
        json.dumps(parts, indent=1, default=str, ensure_ascii=False), encoding="utf-8"
    )
    sep = pa.Table.from_pylist(parts["separation"]) if parts["separation"] else None
    if sep is not None:
        pq.write_table(sep, out / "separation.parquet")
    return parts


# ---- export of a run's tables (reads the run's Storage through the pipeline's own readers) --------------------------
def routing_bands(store: Any, config: Any, sources: Sequence[str]) -> list[dict[str, Any]]:
    """(cluster id, band) of every routing row, read with the profile's own probe identity (None while its probe is
    off), as S8 reads it: a probe-on store is read under a probe-on profile (T-032 RR2-2, decision 473) and refused
    under another probe setting or calibrator file."""
    from curation.router.run import probe_identity_of, read_routing

    return [
        row
        for t in read_routing(store, sources, probe_identity_of(config))[0]
        for row in t.select(["cluster_id", "band"]).to_pylist()
    ]


def refuse_lazy(values: Mapping[str, Any]) -> None:
    """T-030 Part 3: the export reads the scores of every content (`StorageFlagInputs`). A lazy root holds the late
    heads' scores for the representatives only, so its export would be a biased subset: refused, naming the key."""
    from curation.profile.config import SCHEDULE_PATH, schedule_mode
    from curation.profile.enums import SCHEDULE_EAGER, SCHEDULE_LAZY

    if schedule_mode(values) == SCHEDULE_LAZY:
        raise SpecError(
            f"{SCHEDULE_PATH} is '{SCHEDULE_LAZY}': this export reads every content's scores; run it on a root "
            f"scored with {SCHEDULE_PATH}: {SCHEDULE_EAGER}"
        )


def export_run(
    profile: Path, project_root: Path, chunk_set: str | None, out: Path, run_id: str
) -> dict[str, int]:
    """Write `clusters`, `signals`, `vlm_calls`, `routing`, `answers` (Parquet) and `ledger.json` of a finished run.

    Reads through `StorageFlagInputs` (S0/S1/S2 tables), `clusters_rep` (S5), `read_routing` (S6), the `vlm_calls`
    chunks and the answer store (S7) and the ledger objects. NOT RUN in this task (no pipeline run exists yet): only the
    scorers above are tested, on synthetic tables."""
    from curation.concepts.inputs import read_listed_table
    from curation.dedup import DedupSettings, current_clusters
    from curation.fit.cal_inputs import _vlm_calls
    from curation.flags.inputs import StorageFlagInputs
    from curation.flags.settings import FlagsSettings
    from curation.flags.tables import REP_FILE, REP_STAGE, rep_shard_id
    from curation.profile import load_profile, thaw
    from curation.vlm.ledger import StorageLedgerStore, _model_folder, count_names
    from curation.vlm.stage_answers import AnswerStore

    from .install import open_store, profile_storage

    root = project_root.resolve()
    config = load_profile(profile, project_root=root, mode="route")
    refuse_lazy(config.values)  # before the store is opened
    store = open_store(profile_storage(profile, project_root), project_root, run_id)
    out.mkdir(parents=True, exist_ok=True)
    try:
        dedup = DedupSettings.from_config(config)
        inputs = StorageFlagInputs(
            store, FlagsSettings.from_config(config), s4=lambda: current_clusters(store, dedup)
        ).load()
        node_signals: dict[str, dict[int, float]] = {
            "blur_lap": dict(enumerate(inputs.blur_lap.tolist())),
            "bytes_per_pixel": dict(enumerate(inputs.bytes_per_pixel.tolist())),
        }
        for name, col in inputs.scores.items():
            node_signals[name] = dict(zip(col.node.tolist(), col.value.tolist(), strict=True))
        sig_rows = [
            {"source_id": s, "relative_path": p, "signal": name, "value": float(vals[n])}
            for s, p, n in zip(inputs.occ_source, inputs.occ_path, inputs.occ_node.tolist(), strict=True)
            for name, vals in node_signals.items()
            if n in vals
        ]
        rep_state = store.read_state(REP_STAGE, rep_shard_id())
        if rep_state is None:
            raise SpecError("the `dedup_rep` (S5 representatives) stage has not committed in this data root")
        rep = read_listed_table(store, rep_state, REP_FILE).to_pylist()
        clusters = [
            {"source_id": r["occurrence_id"]["source_id"], "relative_path": r["occurrence_id"]["relative_path"],
             "cluster_id": r["cluster_id"], "is_rep": r["is_rep"]} for r in rep
        ]  # fmt: skip
        values = thaw(config.values)
        sources = [s["id"] for s in values["input"]["sources"]]
        routing = routing_bands(store, config, sources)
        calls = _vlm_calls(store, run_id, chunk_set)
        loader = AnswerStore(store)
        loader.load()
        answers = [
            {"ask_key": k, "attempts_sent": a.attempts_sent, "usage_input_tokens": a.usage_input_tokens,
             "usage_output_tokens": a.usage_output_tokens, "usage_thinking_tokens": a.usage_thinking_tokens}
            for k, a in sorted(loader.answers.items())
        ]  # fmt: skip
        vlm = values["vlm"]
        names = {c["provider"]: c["model_id"] for c in calls if c.get("provider")}
        counted = 0
        for provider, model in names.items():
            prefix = f"{vlm['budget_ledger']}/calls/{provider}/{_model_folder(model)}"
            counted += count_names(k.rsplit("/", 1)[-1] for k in StorageLedgerStore(store).list_keys(prefix))
        ledger = {"counted": counted, "budget": sum(v for v in vlm["budget_calls"].values() if isinstance(v, int)),
                  "providers": names}  # fmt: skip
    finally:
        store.close(run_id)
    for name, rows in (
        ("signals", sig_rows),
        ("clusters", clusters),
        ("routing", routing),
        ("vlm_calls", calls),
        ("answers", answers),
    ):
        if rows:
            pq.write_table(pa.Table.from_pylist(rows), out / f"{name}.parquet")
    (out / "ledger.json").write_text(json.dumps(ledger, indent=1), encoding="utf-8")
    return {
        "signals": len(sig_rows),
        "clusters": len(clusters),
        "routing": len(routing),
        "vlm_calls": len(calls),
        "answers": len(answers),
    }


__all__ = [
    "auc_delong",
    "cluster_score",
    "export_run",
    "s7_score",
    "score_run",
    "separation_score",
    "too_small_statement",
]
