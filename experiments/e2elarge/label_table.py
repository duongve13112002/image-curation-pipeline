"""The ground-truth label table (one row per output file) and the key tables in the format `curation` consumes.

Expected outcomes and `certainty` follow `curation.ground_truth.plan` and contracts/README.md; nothing new is invented:
`keep` for an image whose topic is exactly known; null where the pipeline decides (near-duplicate groups, soft defects,
foreign images: R-003); `non_image` for files that are no image; `invalid` (a documented decision outcome) for
truncated, animated, tiny and zero-variance files. Public-set rows are `tier gold`, annotator `benchmark` in the LABEL
table; the KEY tables carry `annotator user` for them (PM decision pending user review: the fit readers take nothing
else), so "gold" in fit evidence means public-benchmark class labels plus construction rows, NOT the user's hand-sorted
set (the run procedure writes that statement beside the evidence and forbids the silver, keyword-review and technical
fits on these data roots). The gold copy keeps the rows `build.py` wrote (annotator `user`, the user's own folders).
Key tables are written per side through the same Storage layer `build.py` uses, so `load_scenario` reads them back.
The calibration side has its own dev/test split (`fit_split`), because every fit fits on dev and confirms on test.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.ground_truth.build import (
    FILES_FILE,
    LABELS_FILE,
    REPORT_FILE,
    SCENARIOS_FILE,
    STAGE,
)
from curation.ground_truth.plan import (
    CONSTRUCTION_ONLY,
    GOLD_EXACT,
    GOLD_PARTIAL,
    KEEP,
    REJECT_NO_MATCH,
    TASK_CONCEPT,
)
from curation.ground_truth.tables import FILES_SCHEMA, LABELS_SCHEMA, SCENARIOS_SCHEMA, make_table
from curation.storage import Storage, StorageSettings, shard_id_for

from .defects import EXPECTED
from .layout import BASE, COPY, DEFECT, FREE, MODE_FOLDER, OFF, ROOT, Out, Plan
from .sources import fold
from .spec import CorpusSpec
from .split import CALIBRATION, DEV, FIT_LABEL, HELD_OUT, TEST, assign_split

SIDES = (CALIBRATION, HELD_OUT)
# `labels_gt.split` accepts dev and test only: the held-out key is all `test`; the calibration key is `dev` or `test`
# by the calibration side's own split (`fit_split`), so a fit can fit on dev and confirm on test
HELD_OUT_KEY_SPLIT = TEST
GOLD_SIDE_SPLIT = {CALIBRATION: "dev", HELD_OUT: "test"}  # the gold builder's own split name of each side
# The fit readers (`pairs.truth_of`, `hooks.concept_reference_rows`) take only `tier gold`, `annotator user` rows of gold
# certainty; the key tables therefore say `user` where the label is a human's exact knowledge (a benchmark's class, the
# user's folder) and `builder` for construction-only rows. The label table keeps `benchmark` and the dataset name.
KEY_ANNOTATOR = {GOLD_EXACT: "user", GOLD_PARTIAL: "user", CONSTRUCTION_ONLY: "builder"}
KEY_INDEX = "key_index.json"
SPLIT_STRATEGY = "per_source_item_stratified"
_L = pa.list_(pa.string())
LABEL_SCHEMA = pa.schema(
    [
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("source_name", pa.string(), nullable=False),
        pa.field("source_mode", pa.string(), nullable=False),
        pa.field("relative_path_in_source", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("source_item_id", pa.string(), nullable=False),
        pa.field("seen_by_earlier_fits", pa.bool_(), nullable=False),
        pa.field("true_topic", pa.string(), nullable=False),
        pa.field("true_tags", _L, nullable=False),
        pa.field("folder_name", pa.string(), nullable=False),
        pa.field("folder_name_kind", pa.string(), nullable=False),
        pa.field("keyword_origin", pa.string(), nullable=False),
        pa.field("folder_concept_tags", _L, nullable=False),
        pa.field("folder_correct", pa.bool_(), nullable=False),
        pa.field("off_topic", pa.bool_(), nullable=False),
        pa.field("is_gold_copy", pa.bool_(), nullable=False),
        pa.field("near_dup_group", pa.string()),
        pa.field("is_dup_representative", pa.bool_(), nullable=False),
        pa.field("edit_chain", pa.string(), nullable=False),
        pa.field("edit_ops", _L, nullable=False),
        pa.field("edit_count", pa.int64(), nullable=False),
        pa.field("soft_edit", pa.bool_(), nullable=False),
        pa.field("defect", pa.string(), nullable=False),
        pa.field("pool_defect", pa.string(), nullable=False),
        pa.field("hard_reason_expected", pa.string(), nullable=False),
        pa.field("expected_outcome", pa.string()),
        pa.field("forbidden_outcomes", _L, nullable=False),
        pa.field("expected_tags", _L, nullable=False),
        pa.field("known_present_tags", _L, nullable=False),
        pa.field("unknown_tags", _L, nullable=False),
        pa.field("certainty", pa.string(), nullable=False),
        pa.field("annotator", pa.string(), nullable=False),
        pa.field("mixed_folder", pa.bool_(), nullable=False),
        pa.field("gold_folder", pa.string(), nullable=False),
        pa.field("split", pa.string(), nullable=False),
        pa.field(
            "fit_split", pa.string(), nullable=False
        ),  # dev | test on the calibration side, "" on the held-out side
        pa.field("split_group", pa.string(), nullable=False),
        pa.field("seed", pa.int64(), nullable=False),
        pa.field("config_hash", pa.string(), nullable=False),
        pa.field("size_bytes", pa.int64(), nullable=False),
        pa.field("sha256", pa.string(), nullable=False),
        pa.field("width", pa.int64()),
        pa.field("height", pa.int64()),
    ]
)


def expectation(o: Out, soft_ops: Sequence[str], applied_ops: Sequence[str]) -> dict[str, Any]:
    """The answer-key content of one output file (plan.py semantics). Pure function of the plan row."""
    folded_true = {fold(t) for t in o.true_tags}
    unknown = tuple(k for k in o.folder_keywords if fold(k) not in folded_true) if o.folder_keywords else ()
    soft = any(op in soft_ops for op in applied_ops)
    base: dict[str, Any] = {
        "expected_outcome": None, "forbidden": (), "expected": (), "known": o.true_tags, "unknown": (),
        "certainty": CONSTRUCTION_ONLY, "hard_reason": "", "soft_edit": soft,
    }  # fmt: skip
    if o.kind == DEFECT:
        reason, outcome = EXPECTED[o.defect]
        return {**base, "expected_outcome": outcome, "hard_reason": reason, "known": ()}
    if o.src.pool_defect != "none":  # a soft defect known from the pool's provenance: the pipeline decides
        return {**base, "known": ()}
    if o.kind == COPY:
        return {**base, "expected": o.true_tags, "unknown": unknown}
    if o.kind == OFF:
        forbidden = REJECT_NO_MATCH if folded_true & {fold(k) for k in o.folder_keywords} else ()
        return {
            **base,
            "forbidden": forbidden,
            "expected": o.true_tags,
            "unknown": unknown,
            "certainty": GOLD_PARTIAL,
        }
    undecided = o.group is not None or soft
    folderless = o.kind in (FREE, ROOT)
    return {
        **base,
        "expected_outcome": None if undecided else KEEP,
        "expected": () if folderless else (o.folder_keywords or o.true_tags),
        "certainty": CONSTRUCTION_ONLY if soft else GOLD_PARTIAL if folderless else GOLD_EXACT,
    }


def build_rows(
    spec: CorpusSpec,
    plan: Plan,
    realized: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    soft_ops = spec["augment"]["soft_ops"]
    by_sha: Counter[tuple[str, str]] = Counter((o.source_id, realized[o.out_id]["sha256"]) for o in plan.outs)
    mixed: dict[tuple[str, str], bool] = defaultdict(bool)
    for o in plan.outs:
        if o.kind in (OFF, COPY):
            mixed[(o.source_id, o.folder)] = True
    seen = {s["name"]: s["seen_by_earlier_fits"] for s in spec["public_sets"]}
    rows: list[dict[str, Any]] = []
    for o in plan.outs:
        r = realized[o.out_id]
        applied = json.loads(r["applied_chain"])
        ops = [a["op"] for a in applied if a["applied"]]
        e = expectation(o, soft_ops, ops)
        in_src = r["relative_path"][len(spec.prefix(o.source_id, o.side)) :]
        dup = by_sha[(o.source_id, r["sha256"])] > 1
        outcome = None if dup and e["expected_outcome"] == KEEP else e["expected_outcome"]
        rows.append(
            {
                "relative_path": r["relative_path"], "source_id": spec.source_id(o.source_id, o.side),
                "source_name": o.source_id, "source_mode": o.source_mode,
                "relative_path_in_source": in_src, "source_dataset": o.src.dataset, "source_item_id": o.src.item_id,
                "seen_by_earlier_fits": bool(seen.get(o.src.dataset, False)), "true_topic": o.topic,
                "true_tags": list(o.true_tags), "folder_name": o.folder if o.source_mode == MODE_FOLDER else "",
                "folder_name_kind": o.folder_name_kind, "keyword_origin": o.keyword_origin,
                "folder_concept_tags": list(o.folder_keywords), "folder_correct": o.kind == BASE,
                "off_topic": o.kind == OFF, "is_gold_copy": False, "near_dup_group": o.group,
                "is_dup_representative": o.is_rep, "edit_chain": r["applied_chain"], "edit_ops": ops,
                "edit_count": len(ops), "soft_edit": e["soft_edit"], "defect": o.defect,
                "pool_defect": o.src.pool_defect, "hard_reason_expected": e["hard_reason"],
                "expected_outcome": outcome, "forbidden_outcomes": list(e["forbidden"]),
                "expected_tags": list(e["expected"]), "known_present_tags": list(e["known"]),
                "unknown_tags": list(e["unknown"]), "certainty": e["certainty"], "annotator": "benchmark",
                "mixed_folder": bool(mixed[(o.source_id, o.folder)]), "gold_folder": "",
                "split": o.side, "fit_split": o.fit, "split_group": o.unit or o.group or o.src.item_id,
                "seed": spec["seed"], "config_hash": spec.digest, "size_bytes": r["size_bytes"],
                "sha256": r["sha256"], "width": r["width"], "height": r["height"],
            }
        )  # fmt: skip
    return rows


def source_hashes(plan: Plan, workers: int) -> dict[str, str]:
    """Source item id -> SHA-256 of the SOURCE file bytes (read in place, never written), for every item of the plan.

    Public sets hold a few byte-identical images under different names; two such items must land on one side (F7)."""
    paths = {o.src.item_id: o.src.path for o in plan.outs}

    def one(path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip(paths, pool.map(one, paths.values()), strict=True))


@dataclass(frozen=True)
class SplitPlan:
    side: dict[str, str]  # unit id -> calibration | held_out (every unit of the plan)
    fit: dict[str, str]  # unit id -> dev | test, calibration-side units only
    canon: dict[str, str]  # unit id -> its split unit (equal source bytes are merged into one unit)
    merged: int  # units folded into another unit because their source bytes are equal


def split_plan(
    spec: CorpusSpec,
    plan: Plan,
    edit_ops: Mapping[str, Sequence[str]] | None = None,
    content: Mapping[str, str] | None = None,
) -> SplitPlan:
    """Side and calibration-side dev/test of every unit (near-duplicate group, else source item), stratified by source,
    topic and edit chain; units of equal source bytes (`content`: item id -> hash, from `source_hashes`) are one unit.

    The edit signature is the PLANNED chain (known before any file exists, so files are written straight into their
    side's folder); `edit_ops` overrides it per output id (tests)."""
    seen: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    digest: dict[str, str] = {}
    for o in plan.outs:
        unit = o.group or o.src.item_id
        stratum = f"defect/{o.defect}" if o.kind == DEFECT else f"{o.source_id}/{o.topic}"
        ops = tuple(edit_ops.get(o.out_id, ()) if edit_ops is not None else (c["op"] for c in o.chain))
        if unit not in seen or (o.is_rep and o.group):  # the original represents its group
            seen[unit] = (unit, stratum, (str(len(ops)), ops[0] if ops else ""))
        if content is not None:
            digest[unit] = content[
                o.src.item_id
            ]  # a group's members all copy the original: one hash per unit
    canon = {u: u for u in seen}
    if content is not None:
        first: dict[str, str] = {}
        for u in sorted(seen):
            canon[u] = first.setdefault(digest[u], u)
    units = sorted(v for u, v in seen.items() if canon[u] == u)
    share, seed = spec["split"]["calibration_share"], spec["seed"]
    by_unit = assign_split(units, share, seed)
    mine = [u for u in units if by_unit[u[0]] == CALIBRATION]
    fit = assign_split(mine, spec["split"]["fit_dev_share"], seed, FIT_LABEL, (DEV, TEST))
    return SplitPlan(
        {u: by_unit[c] for u, c in canon.items()},
        {u: fit[c] for u, c in canon.items() if c in fit},
        canon,
        sum(1 for u, c in canon.items() if u != c),
    )


def split_units(
    spec: CorpusSpec,
    plan: Plan,
    edit_ops: Mapping[str, Sequence[str]] | None = None,
    content: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Unit id -> side (`split_plan(...).side`)."""
    return split_plan(spec, plan, edit_ops, content).side


def gold_fit_groups(spec: CorpusSpec, gold: Mapping[str, Any]) -> dict[str, str]:
    """`split_group` (a keyword component: its folders and their copies stay together) -> dev | test, for the gold
    copy's calibration-side groups."""
    groups = sorted({g["split_group"] for g in gold["labels"] if g["split"] == GOLD_SIDE_SPLIT[CALIBRATION]})
    units = [(g, f"gold/{spec['gold_copy']['name']}", ("",)) for g in groups]
    return assign_split(units, spec["split"]["fit_dev_share"], spec["seed"], FIT_LABEL, (DEV, TEST))


# ---- key tables ----------------------------------------------------------------------------------------------------
def open_key_store(spec: CorpusSpec, name: str, run_id: str) -> Storage:
    """A Storage root under the output folder for one split (or the gold build): same layer as `build.py`."""
    root = spec.output_root / "key" / name if name != "gold_gt" else spec.output_root / name
    values = {**spec["storage"], "data_root": str(root)}
    values["scratch"] = {**spec["storage"]["scratch"], "path": str(spec.output_root / ".scratch" / name)}
    return Storage.open(StorageSettings.from_values(values, resume=True), spec.project_root, run_id)


def key_split(row: Mapping[str, Any]) -> str:
    """`labels_gt.split` of a label-table row: held-out rows are `test`; calibration rows are their `fit_split`."""
    if row["split"] == HELD_OUT:
        return HELD_OUT_KEY_SPLIT
    if row["fit_split"] not in (DEV, TEST):
        raise ValueError(
            f"calibration row {row['relative_path']!r} has no dev/test split ({row['fit_split']!r})"
        )
    return str(row["fit_split"])


def key_label_row(
    row: Mapping[str, Any], scenario_id: str, dup: str | None, outcome: str | None
) -> dict[str, Any]:
    in_src = row["relative_path_in_source"]
    return {
        "occurrence_id": {"source_id": scenario_id, "relative_path": in_src},
        "scenario_id": scenario_id,
        "task": TASK_CONCEPT,
        "expected_outcome": outcome,
        "forbidden_outcomes": list(row["forbidden_outcomes"]),
        "expected_tags": list(row["expected_tags"]),
        "known_present_tags": list(row["known_present_tags"]),
        "unknown_tags": list(row["unknown_tags"]),
        "label_certainty": row["certainty"],
        "source_occurrence_id": {"source_id": row["source_dataset"], "relative_path": row["source_item_id"]},
        "dup_group": dup,
        "near_dup_group": row["near_dup_group"],
        "mixed_folder": row["mixed_folder"],
        "label": None,
        "tier": "gold",
        "annotator": KEY_ANNOTATOR[row["certainty"]],
        "seed": row["seed"],
        "split": key_split(row),
        "split_group": row["split_group"],
        "split_strategy": SPLIT_STRATEGY,
    }


def write_key_tables(
    spec: CorpusSpec,
    rows: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Any] | None,
    log: Any = None,
) -> dict[str, dict[str, int]]:
    """One Storage root per split under `<output>/key/`, one finished `ground_truth` shard per corpus source in it.

    Non-gold rows are written here; the gold copy's rows are the ones `build.py` wrote, with the scenario id changed to
    the source name and filtered by side (dev -> calibration, test -> held_out). Returns {split: {scenario: n_rows}}."""
    kinds = {
        spec["layout"]["folder_source"]["name"]: spec["key_scenarios"]["folder"],
        spec["layout"]["free_style_source"]["name"]: spec["key_scenarios"]["free_style"],
        spec["layout"]["root_source"]["name"]: spec["key_scenarios"]["root"],
    }
    gold_name = spec["gold_copy"]["name"]
    if gold is not None:
        kinds[gold_name] = spec["key_scenarios"]["gold_copy"]
    counts: dict[str, dict[str, int]] = {}
    index: dict[str, Any] = {}
    fingerprint = spec.digest
    fit_groups = gold_fit_groups(spec, gold) if gold is not None else {}
    for side in SIDES:
        store = open_key_store(spec, side, f"key-{side}")
        try:
            counts[side] = {}
            index[side] = {"root": f"key/{side}", "scenarios": {}}
            for name, kind in sorted(kinds.items()):
                scenario = spec.source_id(name, side)  # the id the run profile gives this source
                if name == gold_name and gold is not None:
                    labels = [
                        {
                            **g,
                            "occurrence_id": {**g["occurrence_id"], "source_id": scenario},
                            "scenario_id": scenario,
                            "split": HELD_OUT_KEY_SPLIT if side == HELD_OUT else fit_groups[g["split_group"]],
                        }
                        for g in gold["labels"]
                        if g["split"] == GOLD_SIDE_SPLIT[side]
                    ]
                    files = [
                        f
                        for f in gold["files"]
                        if f["relative_path"] in {g["occurrence_id"]["relative_path"] for g in labels}
                    ]
                else:
                    mine = [r for r in rows if r["source_name"] == name and r["split"] == side]
                    sha_count = Counter(r["sha256"] for r in mine)
                    labels = [
                        key_label_row(
                            r, scenario,
                            f"dg-{r['sha256'][:16]}" if sha_count[r["sha256"]] > 1 else None,
                            None if sha_count[r["sha256"]] > 1 and r["expected_outcome"] == KEEP else r["expected_outcome"],
                        )
                        for r in mine
                    ]  # fmt: skip
                    files = [
                        {"relative_path": r["relative_path_in_source"], "role": "image", "size": r["size_bytes"],
                         "sha256": r["sha256"], "source_relative_path": r["source_item_id"]}
                        for r in mine
                    ]  # fmt: skip
                labels.sort(key=lambda r: r["occurrence_id"]["relative_path"])
                files.sort(key=lambda r: r["relative_path"])
                scenario_row = {
                    "scenario_id": scenario, "kind": kind, "instance_index": 0, "seed": spec["seed"],
                    "config_hash": spec.digest, "gold_fingerprint": fingerprint,
                    "steps": json.dumps([{"op": "e2elarge_corpus", "split": side}]), "materialise": "copies",
                    "root": f"{spec.crawl_root}/{spec.prefix(name, side)}".rstrip("/"), "n_rows": len(labels),
                    "skipped_reason": None,
                }  # fmt: skip
                report = {
                    "kind": kind,
                    "split": side,
                    "images": len(labels),
                    "source": "experiments.e2elarge",
                }
                stage_hash = f"{spec.digest}:{side}:{scenario}"
                with store.shard_writer(STAGE, shard_id_for(scenario), stage_hash, fingerprint) as writer:
                    writer.write_parquet(LABELS_FILE, make_table(labels, LABELS_SCHEMA))
                    writer.write_parquet(FILES_FILE, make_table(files, FILES_SCHEMA))
                    writer.write_parquet(SCENARIOS_FILE, make_table([scenario_row], SCENARIOS_SCHEMA))
                    writer.write_bytes(REPORT_FILE, json.dumps(report, sort_keys=True).encode("utf-8"))
                counts[side][scenario] = len(labels)
                index[side]["scenarios"][scenario] = kind
                if log:
                    log(f"key[{side}] {scenario}: {len(labels)} rows")
        finally:
            store.close(f"key-{side}")
    data = json.dumps(index, sort_keys=True, indent=1).encode("utf-8")
    tmp = spec.output_root / (KEY_INDEX + ".part")
    tmp.write_bytes(data)
    tmp.replace(spec.output_root / KEY_INDEX)
    return counts


def gold_rows(spec: CorpusSpec, gold: Mapping[str, Any], seed_hash: str) -> list[dict[str, Any]]:
    """Gold-copy rows in the unified table: the `build.py` key row, mapped to the label-table columns."""
    name = spec["gold_copy"]["name"]
    files = {f["relative_path"]: f for f in gold["files"]}
    steps = {s["dest"]: s for s in gold["steps"] if "dest" in s}
    out: list[dict[str, Any]] = []
    fit_groups = gold_fit_groups(spec, gold)
    # a folder's own keywords: the expected tags of its exactly-labelled own images (a foreign image's expected tags are
    # its SOURCE folder's, so the folder concept of a foreign row is the destination's, not `expected + unknown`)
    dest_keywords: dict[str, list[str]] = {}
    for g in gold["labels"]:
        rel = g["occurrence_id"]["relative_path"]
        if "/" in rel and g["label_certainty"] == GOLD_EXACT:
            dest_keywords.setdefault(rel.split("/")[0], list(g["expected_tags"]))
    for g in gold["labels"]:
        rel = g["occurrence_id"]["relative_path"]
        side = CALIBRATION if g["split"] == GOLD_SIDE_SPLIT[CALIBRATION] else HELD_OUT
        f = files[rel]
        st = steps.get(rel, {})
        chain = (
            [{"op": st["op"], "chain": st.get("chain", []), "transform": st.get("transform")}] if st else []
        )
        folderless = "/" not in rel
        known = list(g["known_present_tags"])
        out.append(
            {
                "relative_path": f"{spec.prefix(name, side)}{rel}", "source_id": spec.source_id(name, side),
                "source_name": name, "source_mode": MODE_FOLDER,
                "relative_path_in_source": rel, "source_dataset": name,
                "source_item_id": g["source_occurrence_id"]["relative_path"],
                "seen_by_earlier_fits": bool(spec["gold_copy"]["seen_by_earlier_fits"]), "true_topic": g["source_occurrence_id"]["relative_path"].split("/")[0],
                "true_tags": known, "folder_name": "" if folderless else rel.split("/")[0],
                "folder_name_kind": "gold", "keyword_origin": "gold",
                "folder_concept_tags": dest_keywords.get(rel.split("/")[0], [])
                if not folderless and rel.split("/")[0] in dest_keywords
                else list(dict.fromkeys([*g["expected_tags"], *g["unknown_tags"]])),
                "folder_correct": g["label_certainty"] == GOLD_EXACT, "off_topic": g["label_certainty"] == GOLD_PARTIAL and not folderless,
                "is_gold_copy": True, "near_dup_group": g["near_dup_group"], "is_dup_representative": False,
                "edit_chain": json.dumps(chain, ensure_ascii=False, sort_keys=True), "edit_ops": [c["op"] for c in chain],
                "edit_count": len(chain), "soft_edit": False, "defect": "none", "pool_defect": "none",
                "hard_reason_expected": "", "expected_outcome": g["expected_outcome"],
                "forbidden_outcomes": list(g["forbidden_outcomes"]), "expected_tags": list(g["expected_tags"]),
                "known_present_tags": known, "unknown_tags": list(g["unknown_tags"]), "certainty": g["label_certainty"],
                "annotator": g["annotator"], "mixed_folder": bool(g["mixed_folder"]),
                "gold_folder": g["source_occurrence_id"]["relative_path"].split("/")[0],
                "split": side, "fit_split": fit_groups.get(g["split_group"], "") if side == CALIBRATION else "",
                "split_group": g["split_group"],
                "seed": spec["seed"], "config_hash": seed_hash, "size_bytes": f["size"], "sha256": f["sha256"],
                "width": None, "height": None,
            }
        )  # fmt: skip
    return out


def write_label_table(rows: Sequence[Mapping[str, Any]], path: Path) -> None:
    import pyarrow.parquet as pq

    table = pa.Table.from_pylist([dict(r) for r in rows], schema=LABEL_SCHEMA)
    tmp = path.with_name(path.name + ".part")
    pq.write_table(table, tmp)
    tmp.replace(path)
