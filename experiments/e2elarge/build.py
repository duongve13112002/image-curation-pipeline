"""The corpus build: plan, parallel resumable shards, the gold copy, the label table and the key tables.

Order: plan (pure) -> concept text files and mapping CSV -> shards on a process pool (the worker count comes from the
spec; a shard with a valid result is skipped, so an interrupted build resumes at the first unfinished shard) -> the
gold copy (through `composed_crawl` and `build.py`, unchanged) -> label table -> key tables -> disk verification.
Sources are read in place; every output is a new file under `output_root` (S41). A leftover `.part` file or a file
the table does not list fails the verification, never passes silently.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from curation.ground_truth import GroundTruthSettings, build_all, load_scenario

from .label_table import (
    build_rows,
    gold_rows,
    open_key_store,
    split_units,
    write_key_tables,
    write_label_table,
)
from .layout import load_names, metadata_files, plan_corpus
from .realize import atomic_write, run_shard, shard_done, shard_file
from .spec import CorpusSpec, SpecError

LABEL_FILE, REPORT = "label_table.parquet", "build_report.json"


def _gold_copy(spec: CorpusSpec, corpus: Path, log: Callable[[str], None]) -> dict[str, Any]:
    """Build the gold copy with `build_all` (only `composed_crawl` is enabled in the spec) and copy its crawl into the
    corpus as the source `gold_copy.name`. The gold folders are read in place by the builder."""
    gold = spec["gold_copy"]
    store = open_key_store(spec, "gold_gt", "gold-build")
    try:
        settings = GroundTruthSettings.from_values(
            copy.deepcopy(gold["ground_truth"]), copy.deepcopy(gold["folder_mode"])
        )
        results = build_all(settings, store, spec.project_root, log=log)
        res = next(r for r in results if r.kind == "composed_crawl")
        if res.root is None or res.skipped_reason:
            raise SpecError(f"the gold copy was not built: {res.skipped_reason}")
        loaded = load_scenario(store, res.scenario_id)
        local = store.local_root()
        if loaded is None or local is None:
            raise SpecError("the gold build left no readable scenario in a local store")
        crawl = local / res.root
        for f in loaded.files:
            dest = corpus / gold["name"] / f["relative_path"]
            src = crawl / f["relative_path"]
            if not (dest.is_file() and dest.stat().st_size == f["size"]):
                atomic_write(dest, src.read_bytes())
        return {
            "labels": loaded.labels,
            "files": loaded.files,
            "steps": json.loads(loaded.scenario["steps"]),
            "scenario_id": res.scenario_id,
        }
    finally:
        store.close("gold-build")


def verify_disk(corpus: Path, rows: list[dict[str, Any]], extra: set[str]) -> dict[str, int]:
    """Counts in the label table equal the files on disk: every listed file exists with its size, nothing else is there."""
    on_disk = {p.relative_to(corpus).as_posix() for p in corpus.rglob("*") if p.is_file()}
    listed = {r["relative_path"] for r in rows}
    missing = sorted(listed - on_disk)
    unlisted = sorted(on_disk - listed - extra)
    wrong_size = [
        r["relative_path"]
        for r in rows
        if r["relative_path"] in on_disk and (corpus / r["relative_path"]).stat().st_size != r["size_bytes"]
    ]
    if missing or unlisted or wrong_size:
        raise SpecError(
            f"corpus on disk differs from the label table: missing {missing[:3]}, unlisted {unlisted[:3]}, "
            f"wrong size {wrong_size[:3]} ({len(missing)}/{len(unlisted)}/{len(wrong_size)})"
        )
    return {
        "label_rows": len(rows),
        "files_on_disk": len(on_disk),
        "metadata_files": len(on_disk) - len(listed),
    }


def build_corpus(spec: CorpusSpec, log: Callable[[str], None] = print) -> dict[str, Any]:
    t0 = time.time()
    out = spec.output_root
    corpus, shards = out / "corpus", out / ".shards"
    state = out / "build_state.json"
    if state.is_file() and json.loads(state.read_text(encoding="utf-8"))["spec_digest"] != spec.digest:
        raise SpecError(f"{str(out)!r} holds a build of another specification; use another output_root")
    out.mkdir(parents=True, exist_ok=True)
    atomic_write(state, json.dumps({"spec_digest": spec.digest}).encode("utf-8"))

    names = load_names(spec.names_file)
    plan = plan_corpus(spec, names)
    ident = "|".join(
        f"{o.out_id}:{o.src.item_id}:{o.kind}:{o.group}:{json.dumps(o.chain, sort_keys=True)}"
        for o in plan.outs
    )
    plan_digest = hashlib.sha256((spec.digest + ident).encode("utf-8")).hexdigest()
    log(f"plan: {len(plan.outs)} files, {len(plan.folders)} folders")

    meta = metadata_files(spec, plan)
    for rel, data in meta.items():
        atomic_write(corpus / rel, data)

    size = spec["parallel"]["shard_size"]
    chunks = [plan.outs[i : i + size] for i in range(0, len(plan.outs), size)]
    pending = [i for i, c in enumerate(chunks) if not shard_done(shards, i, c, plan_digest, corpus)]
    log(f"shards: {len(chunks)} total, {len(chunks) - len(pending)} already done, {len(pending)} to build")
    if pending:
        with ProcessPoolExecutor(max_workers=spec["parallel"]["workers"]) as pool:
            futures = [
                pool.submit(run_shard, i, chunks[i], dict(spec.values), str(corpus), str(shards), plan_digest)
                for i in pending
            ]
            for fut in as_completed(futures):
                i, n = fut.result()
                log(f"shard {i}: {n} files")

    realized: dict[str, dict[str, Any]] = {}
    for i in range(len(chunks)):
        for r in pq.read_table(shard_file(shards, i)).to_pylist():
            realized[r["out_id"]] = r
    edit_ops = {
        oid: [a["op"] for a in json.loads(r["applied_chain"]) if a["applied"]] for oid, r in realized.items()
    }
    units = split_units(spec, plan, edit_ops)
    rows = build_rows(spec, plan, realized, units)

    gold: dict[str, Any] | None = None
    extra = set(meta)
    if spec["gold_copy"]["enabled"]:
        gold = _gold_copy(spec, corpus, log)
        rows += gold_rows(spec, gold, spec.digest)
        extra |= {
            f"{spec['gold_copy']['name']}/{f['relative_path']}" for f in gold["files"] if f["role"] != "image"
        }
    rows.sort(key=lambda r: r["relative_path"])
    write_label_table(rows, out / LABEL_FILE)
    disk = verify_disk(corpus, rows, extra)
    key_counts = write_key_tables(spec, rows, gold, log)
    shutil.rmtree(out / ".scratch", ignore_errors=True)  # the storage layer's own scratch, ours to remove

    report: dict[str, Any] = {
        "spec_digest": spec.digest,
        "plan_digest": plan_digest,
        "files_planned": len(plan.outs),
        "label_rows": len(rows),
        "disk": disk,
        "shards": {"total": len(chunks), "built_now": len(pending), "resumed": len(chunks) - len(pending)},
        "workers": spec["parallel"]["workers"],
        "by_source": dict(Counter(r["source_id"] for r in rows)),
        "by_split": dict(Counter(r["split"] for r in rows)),
        "by_defect": dict(Counter(r["defect"] for r in rows)),
        "by_edit_count": dict(
            sorted(Counter(r["edit_count"] for r in rows if not r["is_gold_copy"]).items())
        ),
        "edited_share_non_gold": round(
            sum(1 for r in rows if not r["is_gold_copy"] and r["edit_count"] > 0)
            / max(1, sum(1 for r in rows if not r["is_gold_copy"])),
            4,
        ),
        "key_tables": key_counts,
        "plan_notes": plan.notes,
        "seconds": round(time.time() - t0, 1),
    }
    atomic_write(
        out / REPORT, json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
    )
    return report
