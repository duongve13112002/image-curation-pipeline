"""Corpus soft-edit labels for the soft fits (T-E2EX, decision 367): the calibration side's edited images as `labels_defect` rows.

The label table knows which edit each corpus file carries (`edit_ops`) and which pool a defect image came from
(`pool_defect`); the blur, compression and watermark fits read `labels_defect` rows of a `defect_positives` scenario
(`fit.label_sources` class `synthetic`: the label is its provenance, R-007). This module maps each corpus operation to the
filter field it tests and writes those rows as one key scenario beside the corpus's calibration key; `install-key` copies
it with the others and `curation.fit --calibration-only --soft-labels` fits on it.

The map is a validated value of a separate spec (`soft_labels.e2elarge.yaml`), never code: an operation that is not in it is
REPORTED (`edits_without_filter`), not forced onto a filter. A positive is a calibration-side image carrying a mapped
operation (or from a pool the map names); a negative of a field is an image with no edit, no defect, no foreign content and
no near-duplicate group (so every filter reads the same clean population as `run_score.separation_score`). Edited images
whose operations the map does not cover are neither positive nor negative. The held-out side is never labelled here.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml

from curation.fit.label_sources import DEFECTS
from curation.ground_truth.build import (
    DEFECT_FILE,
    FILES_FILE,
    LABELS_FILE,
    REPORT_FILE,
    SCENARIOS_FILE,
    STAGE,
)
from curation.ground_truth.config import DEFECT_LEVELS
from curation.ground_truth.tables import (
    DEFECT_SCHEMA,
    FILES_SCHEMA,
    LABELS_SCHEMA,
    SCENARIOS_SCHEMA,
    make_table,
)
from curation.storage import shard_id_for

from .label_table import KEY_INDEX, open_key_store
from .realize import atomic_write
from .spec import CorpusSpec, SpecError, v_enum, v_float, v_obj, v_str
from .split import CALIBRATION, DEV, TEST

NONE_LEVEL = (
    "none"  # protocol-bound: the `labels_defect.level` of a clean image (ground_truth/plan.py `DefectLabel`)
)
KIND = "defect_positives"  # protocol-bound: the scenario kind the soft fits read `labels_defect` rows from
LABEL_SOURCE = (
    "synthetic"  # protocol-bound: `fit.label_sources` class of a label known from how the file was made
)
LABEL_FILE = "label_table.parquet"


def _gate(value: Any, path: str) -> dict[str, Any] | None:
    """null (every edit of the operation counts) or {param, cmp, value}: an edit whose recorded parameter fails the gate is
    left out of the positives AND the negatives (its strength is unknown)."""
    if value is None:
        return None
    return dict(v_obj({"param": v_str, "cmp": v_enum(">=", "<="), "value": v_float(-1e9, 1e9)})(value, path))


def _entry(value: Any, path: str) -> dict[str, Any]:
    out = dict(v_obj({"field": v_enum(*DEFECTS), "level": v_str, "gate": _gate})(value, path))
    if out["level"] not in DEFECT_LEVELS[out["field"]]:
        raise SpecError(
            f"{path}.level: {out['level']!r} is not a level of {out['field']} {list(DEFECT_LEVELS[out['field']])}"
        )
    return out


def _entries(value: Any, path: str) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        raise SpecError(f"{path}: must be a mapping")
    return {str(k): _entry(v, f"{path}.{k}") for k, v in value.items()}


_SCHEMA: dict[str, Any] = {
    "scenario_id": v_str,  # the key scenario of the labels (kind `defect_positives`)
    "ops": _entries,  # corpus edit operation -> {field, level, gate}
    "pools": _entries,  # defect-pool provenance (`pool_defect`) -> {field, level, gate (must be null)}
}


def load_soft_spec(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise SpecError("the soft-label specification must be a YAML mapping")
    return validate_soft_spec(raw)


def validate_soft_spec(raw: Mapping[str, Any]) -> dict[str, Any]:
    spec: dict[str, Any] = v_obj(_SCHEMA)(dict(raw), "")
    if not spec["ops"] and not spec["pools"]:
        raise SpecError("ops and pools are both empty: nothing would be labelled")
    for name, e in spec["pools"].items():
        if e["gate"] is not None:
            raise SpecError(f"pools.{name}.gate: a pool has no recorded edit parameters; must be null")
    return spec


def _passes(gate: Mapping[str, Any] | None, params: Mapping[str, Any]) -> bool | None:
    """True / False by the gate; None when the parameter is absent (the strength is unknown)."""
    if gate is None:
        return True
    value = params.get(gate["param"])
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    return bool(value >= gate["value"] if gate["cmp"] == ">=" else value <= gate["value"])


def _clean(r: Mapping[str, Any]) -> bool:
    return (
        not r["is_gold_copy"] and r["edit_count"] == 0 and r["defect"] == "none" and r["pool_defect"] == "none"
        and not r["off_topic"] and not r["near_dup_group"]
    )  # fmt: skip


def soft_edit_rows(
    rows: Sequence[Mapping[str, Any]], spec: Mapping[str, Any], seed: int, scenario_id: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """`labels_defect` rows of the calibration side and the report (pure). One row per (file, field)."""
    out: list[dict[str, Any]] = []
    unmapped: Counter[str] = Counter()
    gated_out: Counter[str] = Counter()
    fields = sorted({e["field"] for e in [*spec["ops"].values(), *spec["pools"].values()]})

    def row(
        r: Mapping[str, Any], field: str, level: str, strength: str | None, prov: Mapping[str, Any]
    ) -> dict[str, Any]:
        return {
            "occurrence_id": {"source_id": r["source_id"], "relative_path": r["relative_path_in_source"]},
            "scenario_id": scenario_id, "field": field, "level": level, "label_source": LABEL_SOURCE,
            "strength": strength, "provenance": json.dumps({**prov, "seed": seed}, ensure_ascii=False, sort_keys=True),
            "source_occurrence_id": {"source_id": r["source_dataset"], "relative_path": r["source_item_id"]},
            "split": r["fit_split"], "split_group": r["split_group"], "seed": seed,
        }  # fmt: skip

    for r in rows:
        if r["split"] != CALIBRATION or r["is_gold_copy"] or r["fit_split"] not in (DEV, TEST):
            continue
        if _clean(r):
            out += [row(r, f, NONE_LEVEL, None, {"op": None, "clean": True}) for f in fields]
            continue
        got: dict[str, tuple[str, str, dict[str, Any]]] = {}
        for step in json.loads(r["edit_chain"]):
            if not step.get("applied"):
                continue
            entry = spec["ops"].get(step["op"])
            if entry is None:
                unmapped[step["op"]] += 1
                continue
            ok = _passes(entry["gate"], step.get("params", {}))
            if not ok:
                gated_out[step["op"]] += 1
                continue
            strength = json.dumps(
                {"op": step["op"], "params": step.get("params", {})}, sort_keys=True, ensure_ascii=False
            )
            got.setdefault(
                entry["field"],
                (entry["level"], strength, {"op": step["op"], "params": step.get("params", {})}),
            )
        pool = spec["pools"].get(r["pool_defect"])
        if pool is not None:
            got.setdefault(
                pool["field"],
                (pool["level"], json.dumps({"pool": r["pool_defect"]}), {"pool": r["pool_defect"]}),
            )
        out += [row(r, f, lv, st, pv) for f, (lv, st, pv) in sorted(got.items())]
    counts: Counter[str] = Counter(f"{x['split']}/{x['field']}/{x['level']}" for x in out)
    report = {
        "rows": len(out),
        "class_sizes": dict(sorted(counts.items())),
        "edits_without_filter": dict(sorted(unmapped.items())),
        "edits_left_out_by_gate": dict(sorted(gated_out.items())),
        "fields_labelled": fields,
        "filters_without_a_soft_fit": "text_heavy, ai_detected and aesthetic have no fit in curation.fit (the soft fits are "
        f"{list(DEFECTS)}), so no label is built for them; NSFW has no matching corpus edit",
    }
    return out, report


def write_soft_labels(base: CorpusSpec, spec: Mapping[str, Any]) -> dict[str, Any]:
    """Write the `defect_positives` scenario into the corpus's calibration key store and list it in `key_index.json`."""
    table = base.output_root / LABEL_FILE
    if not table.is_file():
        raise SpecError(f"{str(table)!r} is missing: build the corpus first")
    rows = pq.read_table(table).to_pylist()
    sid = spec["scenario_id"]
    defect, report = soft_edit_rows(rows, spec, base["seed"], sid)
    if not defect:
        raise SpecError("no soft-edit label was produced: the map matches no calibration-side file")
    digest = hashlib.sha256(json.dumps([base.digest, spec], sort_keys=True).encode("utf-8")).hexdigest()
    scenario = {
        "scenario_id": sid, "kind": KIND, "instance_index": 0, "seed": base["seed"], "config_hash": digest,
        "gold_fingerprint": base.digest, "steps": json.dumps([{"op": "e2elarge_soft_edits"}]),
        "materialise": "copies", "root": None, "n_rows": len(defect), "skipped_reason": None,
    }  # fmt: skip
    store = open_key_store(base, CALIBRATION, "soft-labels-key")
    try:
        with store.shard_writer(STAGE, shard_id_for(sid), f"{digest}:{sid}", base.digest) as w:
            w.write_parquet(LABELS_FILE, make_table([], LABELS_SCHEMA))
            w.write_parquet(FILES_FILE, make_table([], FILES_SCHEMA))
            w.write_parquet(SCENARIOS_FILE, make_table([scenario], SCENARIOS_SCHEMA))
            w.write_parquet(DEFECT_FILE, make_table(defect, DEFECT_SCHEMA))
            w.write_bytes(REPORT_FILE, json.dumps({"kind": KIND, **report}, sort_keys=True).encode("utf-8"))
    finally:
        store.close("soft-labels-key")
    path = base.output_root / KEY_INDEX
    index = json.loads(path.read_text(encoding="utf-8"))
    index[CALIBRATION]["scenarios"][sid] = KIND
    atomic_write(path, json.dumps(index, sort_keys=True, indent=1).encode("utf-8"))
    return report
