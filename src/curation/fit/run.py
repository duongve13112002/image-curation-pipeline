"""The fit run: read the committed stage tables, run the experiments, write the evidence report and the dev overlay.

Each experiment (`technical`, `health`, `dedup`) is one resumable shard of the stage `fit` (R-031): its stage hash covers
the fit settings and the format version, its input digest the extracted data it fits on, and its state file is written
last; a rerun on the same bytes reads the committed results instead of computing them again. The experiments are
independent, so they run concurrently (one thread each: three tiny CPU jobs, not a deployment choice).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from curation.ground_truth.build import listed_key
from curation.storage import Storage
from curation.storage.keys import shard_id_for

from .dedup import fit_dedup
from .evidence import REPORT_JSON, REPORT_MD, report_dir, write_atomic, write_report
from .health import fit_health
from .inputs import FitInputs, load_inputs
from .overlay import check_overlay, write_overlay
from .result import FitResult, not_run
from .settings import FitSettings
from .technical import fit_technical

STAGE = "fit"  # protocol-bound: the stage name in storage keys and state files
FORMAT_VERSION = "fit-1"  # artifact-bound: changes when the stored result layout or a fit rule changes
RESULTS_FILE = "results.json"

TECHNICAL_NAMES = ("technical.min_side", "technical.aspect", "technical.file_bytes")
HEALTH_NAMES = ("concepts.health",)
DEDUP_NAMES = (
    "dedup.near_dup",
    "dedup.possible_dup_band",
    "dedup.max_cluster_size",
    "dedup.medoid_cosine_min",
)


def _digest(*parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


@dataclass(frozen=True)
class RunReport:
    results: tuple[FitResult, ...]
    resumed: tuple[str, ...]  # experiments read back from a committed shard
    report_files: tuple[Path, ...]
    overlay_values: Mapping[str, Any]


def _missing(names: tuple[str, ...], why: str) -> list[FitResult]:
    return [not_run(n, why) for n in names]


def _experiment(
    store: Storage,
    settings: FitSettings,
    name: str,
    data_for_digest: Any,
    compute: Callable[[], list[FitResult]],
    info: Mapping[str, Any],
) -> tuple[list[FitResult], bool]:
    shard = shard_id_for(name)
    stage_hash = _digest(FORMAT_VERSION, name, settings.view())
    input_digest = _digest(FORMAT_VERSION, name, data_for_digest)
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        raw = store.read_listed(verdict.state, listed_key(verdict.state, RESULTS_FILE))
        # the stored `data` is the earlier run's `info`; the digest covers only the extracted rows, so refresh it
        return [replace(FitResult.from_json(r), data=info) for r in json.loads(raw)], True
    results = compute()
    body = json.dumps([r.to_json(full=True) for r in results], ensure_ascii=False, sort_keys=True).encode(
        "utf-8"
    )
    with store.shard_writer(STAGE, shard, stage_hash, input_digest) as writer:
        writer.write_bytes(RESULTS_FILE, body)
    return results, False


def run_experiments(
    store: Storage, settings: FitSettings, inputs: FitInputs
) -> tuple[list[FitResult], list[str]]:
    """Run (or resume) the three experiments; results come back in the order technical, health, dedup."""
    info = inputs.info
    jobs: list[tuple[str, Any, Callable[[], list[FitResult]]]] = []
    fixed: dict[str, list[FitResult]] = {}
    if inputs.gold_images is None:
        fixed["technical"] = _missing(TECHNICAL_NAMES, "no gold_baseline scenario was given")
    else:
        images = inputs.gold_images
        jobs.append(("technical", [asdict(i) for i in images], lambda: fit_technical(images, settings, info)))
    if inputs.folder_items is None:
        fixed["health"] = _missing(
            HEALTH_NAMES, "no gold_baseline, merged_folders or wrong_folder scenario was given"
        )
    else:
        items = inputs.folder_items
        # the embedding model is part of what the health fit read (T-020b): another model's ranks never resume here
        health_data = {"items": [asdict(i) for i in items], "embedding_model": info.get("embedding_model")}
        jobs.append(("health", health_data, lambda: [fit_health(items, settings, info)]))
    if inputs.dup is None:
        fixed["dedup"] = _missing(DEDUP_NAMES, "no near_duplicates scenario was given")
    else:
        dup = inputs.dup
        jobs.append(("dedup", asdict(dup), lambda: fit_dedup(dup, settings, info)))
    done: dict[str, list[FitResult]] = dict(fixed)
    resumed: list[str] = []
    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        futures = {
            name: pool.submit(_experiment, store, settings, name, digest, compute, info)
            for name, digest, compute in jobs
        }
        for name, future in futures.items():
            results, was_resumed = future.result()
            done[name] = results
            if was_resumed:
                resumed.append(name)
    return [r for group in ("technical", "health", "dedup") for r in done[group]], resumed


def run_fit(
    store: Storage,
    config: Any,
    settings: FitSettings,
    scenario_ids: list[str],
    *,
    project_root: Path,
    run_id: str,
    overlay: Path,
) -> RunReport:
    inputs = load_inputs(store, config, scenario_ids)
    results, resumed = run_experiments(store, settings, inputs)
    evidence = report_dir(project_root, settings.evidence_root, run_id)
    bulk = report_dir(project_root, settings.report_root, run_id)
    root = project_root.resolve()
    overlay_rel = overlay.resolve().relative_to(root).as_posix()
    md_rel = (evidence / REPORT_MD).relative_to(root).as_posix()
    # a header clash is known before anything is written: refuse it while the old record is still in place
    check_overlay(overlay, results, [md_rel])
    # the overlay cites this record and the loader compares the two: the old overlay is valid only against the old one
    old_record = {name: _read_bytes(evidence / name) for name in (REPORT_MD, REPORT_JSON)}
    try:
        files = write_report(
            evidence,
            bulk,
            results,
            run_id=run_id,
            config_hash=config.config_hash(),
            settings=settings,
            info=inputs.info,
            overlay=overlay_rel,
            bulk=bulk.relative_to(root).as_posix(),
        )
        values = write_overlay(overlay, root, results, [md_rel])
    except BaseException:
        # the report deletes the old record before it writes the new one and the overlay restores itself on any
        # failure, so here the old record goes back: an old overlay that cites this run id would disagree with a new
        # or missing record and fail to load (review N2, fix 1). A record that did not exist before stays: it is the
        # evidence of the fit that failed.
        for name, old in old_record.items():
            if old is not None:
                write_atomic(evidence / name, old)
        raise
    return RunReport(tuple(results), tuple(resumed), tuple(files), values)


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
