"""Read committed stage tables, run the experiments and write the evidence report and fitted overlay.

Each experiment (`technical`, `health`, `dedup`) is one resumable shard of the stage `fit` (R-031): its stage hash covers
the fit settings and the format version, its input digest the extracted data it fits on, and its state file is written
last; a rerun on the same bytes reads the committed results instead of computing them again. The experiments are
independent, so they run concurrently within the configured CPU worker budget. With a
silver run (T-022a piece 2) four more experiments join them: `soft.blur`, `soft.compression`, `soft.watermark`, `soft.nsfw`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

from curation.bounded_pool import PoolDeadline, ProcessPool
from curation.ground_truth.benchmarks import read_benchmark_labels
from curation.ground_truth.build import listed_key
from curation.ground_truth.concept_review import read_concept_labels
from curation.ground_truth.hooks import load_defect_rows
from curation.ground_truth.keyword_agent_labels import read_keyword_labels
from curation.ground_truth.silver import read_silver
from curation.ground_truth.silver_agent_labels import read_agent_labels
from curation.profile.config import Config
from curation.profile.load import load_profile, production_fit_profile_hash
from curation.profile.rules import FIT_RECORD_MAX_BYTES
from curation.storage import Storage
from curation.storage.keys import shard_id_for

from .artifacts import bind_artifact_values, info_with_hashes, planned_artifact_hashes, write_artifacts
from .cal_inputs import load_cal_inputs
from .cal_settings import CalSettings, overlay_view
from .cv_settings import CvSettings
from .dedup import fit_dedup
from .errors import FitConfigError, FitError
from .evidence import REPORT_JSON, REPORT_MD, BulkSnapshot, report_dir, restore_files, write_report
from .health import fit_health
from .held_pairs import held_dedup, held_nudenet, holds_any
from .inputs import FitInputs, load_inputs, production_provenance
from .label_sources import DEFECTS, NSFW, LabelSources
from .operating import apply_operating_points
from .overlay import check_overlay, write_overlay
from .owned import release_to_owner
from .result import FitResult, not_run
from .router import fit_router
from .settings import FitSettings
from .soft import (
    SoftData,
    fit_blur,
    fit_compression,
    fit_nsfw_level_map,
    fit_nsfw_nudenet,
    fit_watermark,
    image_digest,
)
from .soft_inputs import load_defect_inputs, load_soft_inputs
from .soft_nsfw_sources import fit_nsfw_benchmark
from .soft_settings import SoftSettings
from .soft_sources import fit_with_sources
from .technical import fit_technical
from .vlm import fit_vlm

STAGE = "fit"  # protocol-bound: the stage name in storage keys and state files
EXPERIMENTS = "fit experiments"  # stage name in deadline diagnostics
FORMAT_VERSION = (
    "fit-1"  # artifact-bound: changes when the stored result layout changes (every experiment recomputes)
)
# artifact-bound: the revision of each experiment's fit rule, in its stage hash. Advance the entry of every experiment
# whose algorithm, guard or evidence changes (a result committed under an older revision never resumes: it was computed by
# another rule). An experiment with no entry is refused, so a new one declares its first revision.
# History: soft.* 2 = exclusive watermark bands, per-split recall guards for every reject flag, NSFW label-share intervals
# (T-022a piece 2 fix 1; the blur and compression fits share the per-split guard helper and its message).
# dedup 2 = the two chaining-guard values are fitted from the legitimate groups (T-022b), no longer sentinels.
# dedup 3 = the possible-duplicate band is fitted under S5's AND rule over every stored pair (T-DUPBAND, decision 191; rounds 1 and 2 are one uncommitted revision).
# dedup 4 = the crop band (`dedup.crop_copies.band`, T-CROP, decision 213) is fitted when the audit carries the semantic cosine.
RULE_REVISIONS: dict[str, int] = {
    "technical": 1,
    "health": 1,
    "dedup": 4,
    "soft.blur": 2,
    "soft.compression": 2,
    "soft.watermark": 2,
    "soft.nsfw": 3,  # 3 = T-NSFWSIG: the benchmark experiment set is `nsfw_level_map` + `nsfw_safe_probability`, no NudeNet cut
    # T-022b: one shard per stage family, because the limits are probabilities of the calibrator fitted in the same shard
    # router 2 = T-KWLEAK: own-folder wrong-folder rows, the keyword cut on the S6 population, the no_own_population_negatives refusal
    # router 3 = T-REFITFIX: the keyword head is trained, calibrated and gated on the own-concept keywords only
    # router 4 = T-ABSPOP: absent_p_max and its joint check are cut on the own pairs, capped by the own-population present cut
    # router 5 = T-CANDKEYS: `candidate_p_min` against `router.candidate_recall_target`, and the new `candidate_strong_p_min` result
    # router 6 = T-P3BATCH2 item 6: the artifact `identity.reference_ann` is recorded when the toggle is on
    "router": 6,
    "external": 1,  # T-CANDEXT: the frozen-head external fit of the candidate-strong cut (external.py)
    # vlm 2 = T-KWFIX: isotonic blocks below `fit.calibration.isotonic_min_block_rows` pooled, a gap holds its neighbours'
    # pooled level (no ramp), and the `vlm_isotonic_blocks` evidence
    # vlm 3 = T-KWREFIT: keyword rows named by `fit.vlm_label_exclusions.file` are left out (decisions 552, 561)
    "vlm": 3,
}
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
    overlay_released: Mapping[str, str] = field(
        default_factory=dict
    )  # old overlay key -> why this run removed it


def _missing(names: tuple[str, ...], why: str) -> list[FitResult]:
    return [not_run(n, why) for n in names]


def check_production_label_sources(
    *,
    silver_run: str | None = None,
    silver_agent_labels: Any = None,
    benchmark_sources: Sequence[str] = (),
    keyword_labels: str | None = None,
    concept_labels: str | None = None,
    soft_labels: bool = False,
) -> None:
    if silver_run or silver_agent_labels:
        raise FitError("production fit refuses silver: AI-labelled data is not production-origin gold")
    if benchmark_sources:
        raise FitError("production fit refuses benchmark: public data is not production-origin gold")
    if keyword_labels or concept_labels or soft_labels:
        raise FitError("production fit requires manifest labels, not external or constructed labels")


def check_production_evidence_target(project_root: Path, evidence_root: str, run_id: str) -> None:
    """A production run must not replace evidence belonging to a dev fit."""
    directory = report_dir(project_root, evidence_root, run_id)
    record = directory / REPORT_JSON
    for path in (record, directory / REPORT_MD):
        try:
            path.resolve().relative_to(project_root.resolve())
        except ValueError:
            raise FitError("production evidence target resolves outside the project root") from None
    if not record.exists():
        if (directory / REPORT_MD).exists():
            raise FitError("production evidence target has a report without its fit record")
        return
    try:
        if record.stat().st_size > FIT_RECORD_MAX_BYTES:
            raise FitError("production evidence target has an oversized fit record")
        body = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise FitError(f"production evidence target is unreadable: {exc}") from exc
    if not isinstance(body, dict) or body.get("origin") != "production":
        raise FitError("production fit will not replace dev or unclassified evidence")


@dataclass(frozen=True)
class _FitShard:
    shard: str
    stage_hash: str
    input_digest: str

    def publish(
        self, store: Storage, name: str, results: list[FitResult], clock: PoolDeadline | None
    ) -> None:
        if clock is not None:
            clock.check(EXPERIMENTS, name)
        body = json.dumps([r.to_json(full=True) for r in results], ensure_ascii=False, sort_keys=True).encode(
            "utf-8"
        )
        if clock is not None:
            clock.check(EXPERIMENTS, name)
        with store.shard_writer(STAGE, self.shard, self.stage_hash, self.input_digest) as writer:
            writer.write_bytes(RESULTS_FILE, body)
            if clock is not None:
                clock.check(EXPERIMENTS, name)


def _plan_experiment(
    store: Storage,
    view: Mapping[str, Any],
    name: str,
    data_for_digest: Any,
    info: Mapping[str, Any],
) -> list[FitResult] | _FitShard:
    shard = shard_id_for(name)
    if name not in RULE_REVISIONS:
        raise FitError(f"experiment {name!r} has no entry in RULE_REVISIONS: declare its fit-rule revision")
    stage_hash = _digest(FORMAT_VERSION, name, RULE_REVISIONS[name], view)
    input_digest = _digest(FORMAT_VERSION, name, data_for_digest)
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        raw = store.read_listed(verdict.state, listed_key(verdict.state, RESULTS_FILE))
        # The earlier run's info is outside the digest. Reuse the results with this run's info.
        return [replace(FitResult.from_json(r), data=info) for r in json.loads(raw)]
    return _FitShard(shard, stage_hash, input_digest)


def _experiment(
    store: Storage,
    view: Mapping[str, Any],
    name: str,
    data_for_digest: Any,
    compute: Callable[[], list[FitResult]],
    info: Mapping[str, Any],
) -> tuple[list[FitResult], bool]:
    """Run the external fit's single synchronous experiment."""
    with store.lease():
        plan = _plan_experiment(store, view, name, data_for_digest, info)
        if isinstance(plan, list):
            return plan, True
        results = compute()
        plan.publish(store, name, results, None)
        return results, False


def _fit_many(*calls: tuple[Callable[..., FitResult], tuple[Any, ...]]) -> list[FitResult]:
    return [fit(*args) for fit, args in calls]


def run_experiments(
    store: Storage,
    settings: FitSettings,
    inputs: FitInputs,
    soft_settings: SoftSettings | None = None,
    *,
    cal_settings: CalSettings | None = None,
    cv_settings: CvSettings | None = None,
    calibration_only: bool = False,
    label_settings: LabelSources | None = None,
    held: Mapping[str, Any] | str | None = None,
) -> tuple[list[FitResult], list[str]]:
    """Run (or resume) the experiments; results come back in the order technical, health, dedup and, when the inputs
    carry silver data, blur, compression, watermark, the NSFW label map and the NudeNet cuts (T-022a piece 2), then the
    router and VLM calibration fits (T-022b). `cv_settings` (T-FITCV) is the router fit's confirmation scope and
    replicated-row rule (`None`: the defaults); `calibration_only` runs the calibration shards (router, VLM) alone and
    none of the technical, health and dedup shards, which `fit.confirm_scope: folds` needs whenever the other fits
    would run, because only the router fit has a fold builder. `held` (T-HELDPAIRS) is the
    overlay view the reload checks (`overlay_view`; `None`: nothing held): the NudeNet and dedup fits read the partner of
    a cut they adopt alone from it."""
    info = inputs.info
    cv = cv_settings if cv_settings is not None else CvSettings("test_split", None, None, "every", 0)
    if cv.by_folds:
        if inputs.soft is not None:
            raise FitConfigError(
                "fit.confirm_scope: 'folds' is supported by the router fit only, not the silver fits"
            )
        if inputs.cal is not None and inputs.cal.vlm is not None:
            raise FitConfigError(
                "fit.confirm_scope: 'folds' is supported by the router fit only, not the VLM fit"
            )
        if not calibration_only and (inputs.folder_items is not None or inputs.dup is not None):
            raise FitConfigError(
                "fit.confirm_scope: 'folds' is supported by the router fit only, but this run would also fit "
                f"{'health' if inputs.folder_items is not None else 'dedup'}: add --calibration-only"
            )
    # T-HELDPAIRS: the NudeNet and dedup partners the overlay holds; a held value enters the stage hash of the job that reads
    # it, and only when held (`HeldCuts.view` is empty otherwise), so an unheld profile resumes as before
    held_nude, held_dd = held_nudenet(held), held_dedup(held)
    held_views: dict[str, dict[str, Any]] = {}
    jobs: list[tuple[str, Any, Callable[[], list[FitResult]]]] = []
    soft_jobs: list[tuple[str, Any, Callable[[], list[FitResult]]]] = []
    cal_jobs: list[tuple[str, Any, Callable[[], list[FitResult]]]] = []
    if (inputs.cal is None) != (cal_settings is None):
        raise FitError("the calibration data and the calibration settings are given together or not at all")
    if inputs.cal is not None and cal_settings is not None:
        cal, cs = inputs.cal, cal_settings
        if cal.pairs is not None:
            pairs = cal.pairs
            # the two T-FITCV fields enter the digest only when a setting reads them: a default run keeps its digest
            skip = (
                (() if cv.by_folds else ("group",))
                + (() if cv.replicated_rows == "once" else ("concept_key",))
                + (
                    () if any(p.label_source for p in pairs) else ("label_source",)
                )  # T-LABELFIX: only when a verdict set a label
            )
            router_digest: dict[str, Any] = {
                "pairs": [{k: v for k, v in asdict(p).items() if k not in skip} for p in pairs],
                "model": info.get("embedding_model_id"),
            }
            if "keyword_labels" in info:  # T-022d: which judges and which import the keyword rows rest on
                router_digest["keyword_labels"] = info["keyword_labels"]
            if "concept_labels" in info:
                router_digest["concept_labels"] = info["concept_labels"]
            if (
                "user_verdicts" in info
            ):  # T-LABELFIX: which table (name, digest) and what it did rest the labels on
                router_digest["user_verdicts"] = info["user_verdicts"]
            cal_jobs.append(
                (
                    "router",
                    router_digest,
                    partial(fit_router, cs, pairs, info, cv),
                )
            )
        if cal.vlm is not None:
            vrows, roles = cal.vlm, cal.roles
            vlm_digest: dict[str, Any] = {
                "rows": [asdict(r) for r in vrows],
                "roles": {k: asdict(v) for k, v in roles.items()},
            }
            if "user_verdicts" in info:
                vlm_digest["user_verdicts"] = info["user_verdicts"]
            if "vlm_label_exclusions" in info:  # T-KWREFIT: which table (name, digest) left which rows out
                vlm_digest["vlm_label_exclusions"] = info["vlm_label_exclusions"]
            cal_jobs.append(("vlm", vlm_digest, partial(fit_vlm, cs, vrows, roles, info)))
    if (inputs.soft is None and inputs.defect is None) != (soft_settings is None):
        raise FitError("the silver data and the soft settings are given together or not at all")
    if (inputs.defect is None) != (label_settings is None):
        raise FitError("the labelled-source data and fit.label_sources are given together or not at all")
    if label_settings is not None and inputs.defect is not None and soft_settings is not None:
        # T-SYNTH: the blur, compression and watermark fits read the listed label classes; the NSFW fits stay silver-only
        # unless `decisive.nsfw` names the benchmark (T-NSFWFIT)
        ls, ss = label_settings, soft_settings
        by_source: dict[str, SoftData] = dict(inputs.defect)
        if inputs.soft is not None:
            by_source["silver"] = inputs.soft
        available = [
            s for s in ls.sources if s in by_source
        ]  # a listed class with no labels in this run is skipped
        source_digest: dict[str, Any] = {
            name: [image_digest(i) for i in by_source[name].images] for name in available
        }
        if "silver" in available:
            source_digest["silver_run"] = {k: info["silver"][k] for k in ("run_id", "teacher", "prompt_hash")}
        sources_digest: dict[str, Any] = {"sources": source_digest, "label_sources": ls.view()}
        soft_jobs = [
            (d, sources_digest, partial(_fit_many, (fit_with_sources, (d, ss, ls, by_source, info))))
            for d in DEFECTS
        ]
        if ls.decisive.get(NSFW) == "benchmark":
            # T-NSFWFIT (decision 228): the NSFW fits read the benchmark class, re-weighted to `assumed_prevalence.nsfw`
            bench = by_source.get("benchmark")
            bench_digest: dict[str, Any] = {
                # the probabilities only when a fit reads them (`filters.nsfw.safe_labels`, T-NSFWFIT2)
                "images": [image_digest(i, ss.nsfw_safe_labels is not None) for i in bench.images]
                if bench is not None
                else [],
                "nsfw_labels": bench.nsfw_labels if bench is not None else None,
                "label_sources": ls.view(),
            }
            soft_jobs.append(("nsfw", bench_digest, partial(fit_nsfw_benchmark, ss, ls, bench, info)))
        elif inputs.soft is not None:
            silver = inputs.soft
            silver_id = {k: info["silver"][k] for k in ("run_id", "teacher", "prompt_hash")}
            nsfw_digest: dict[str, Any] = {
                "images": [image_digest(i) for i in silver.images],
                "nsfw_labels": silver.nsfw_labels,
                "silver": silver_id,
            }
            soft_jobs.append(
                (
                    "nsfw",
                    nsfw_digest,
                    partial(
                        _fit_many,
                        (fit_nsfw_level_map, (ss, silver, info)),
                        (fit_nsfw_nudenet, (ss, silver, info, held_nude)),
                    ),
                )
            )
            held_views["soft.nsfw"] = held_nude.view("held_nudenet")
    elif inputs.soft is not None and soft_settings is not None:
        soft, ss = inputs.soft, soft_settings
        silver_id = {k: info["silver"][k] for k in ("run_id", "teacher", "prompt_hash")}
        if "agent_labels" in info["silver"]:  # the explicit join of T-022c: which judges and which import
            silver_id["agent_labels"] = info["silver"]["agent_labels"]
        digest = {
            "images": [image_digest(i) for i in soft.images],
            "nsfw_labels": soft.nsfw_labels,
            "silver": silver_id,
        }
        soft_jobs = [
            ("blur", digest, partial(_fit_many, (fit_blur, (ss, soft, info)))),
            ("compression", digest, partial(_fit_many, (fit_compression, (ss, soft, info)))),
            ("watermark", digest, partial(_fit_many, (fit_watermark, (ss, soft, info)))),
            (
                "nsfw",
                digest,
                partial(
                    _fit_many,
                    (fit_nsfw_level_map, (ss, soft, info)),
                    (fit_nsfw_nudenet, (ss, soft, info, held_nude)),
                ),
            ),
        ]
        held_views["soft.nsfw"] = held_nude.view("held_nudenet")
    fixed: dict[str, list[FitResult]] = {}
    if calibration_only:
        pass  # the technical, health and dedup shards are not part of this run (no result, no overlay change)
    elif inputs.gold_images is None:
        fixed["technical"] = _missing(TECHNICAL_NAMES, "no gold_baseline scenario was given")
    else:
        images = inputs.gold_images
        jobs.append(
            ("technical", [asdict(i) for i in images], partial(fit_technical, images, settings, info))
        )
    if calibration_only:
        pass
    elif inputs.folder_items is None:
        fixed["health"] = _missing(
            HEALTH_NAMES, "no gold_baseline, merged_folders or wrong_folder scenario was given"
        )
    else:
        items = inputs.folder_items
        # the embedding model is part of what the health fit read (T-020b): another model's ranks never resume here
        health_data = {"items": [asdict(i) for i in items], "embedding_model": info.get("embedding_model")}
        jobs.append(("health", health_data, partial(_fit_many, (fit_health, (items, settings, info)))))
    if calibration_only:
        pass
    elif inputs.dup is None:
        fixed["dedup"] = _missing(DEDUP_NAMES, "no near_duplicates scenario was given")
    else:
        dup = inputs.dup
        jobs.append(("dedup", asdict(dup), partial(fit_dedup, dup, settings, info, held_dd)))
        held_views["dedup"] = held_dd.view("held_dedup")
    done: dict[str, list[FitResult]] = dict(fixed)
    resumed: list[str] = []
    views: dict[str, Mapping[str, Any]] = {name: settings.view() for name, _, _ in jobs}
    if soft_settings is not None:
        views.update(
            {
                f"soft.{name}": (
                    {**soft_settings.view(), "label_sources": label_settings.view()}
                    if label_settings is not None
                    and (
                        name in DEFECTS or (name == NSFW and label_settings.decisive.get(NSFW) == "benchmark")
                    )
                    else soft_settings.view()
                )
                for name, _, _ in soft_jobs
            }
        )
    if cal_settings is not None:
        views.update({name: {**cal_settings.view(), **cv.view()} for name, _, _ in cal_jobs})
    for name, extra_view in held_views.items():
        if extra_view and name in views:
            views[name] = {**views[name], **extra_view}
    all_jobs = [*jobs, *((f"soft.{n}", d, c) for n, d, c in soft_jobs), *cal_jobs]
    provenance = info.get("production_provenance_digests")
    if provenance:
        all_jobs = [
            (name, {"inputs": digest, "production_provenance_digests": provenance}, compute)
            for name, digest, compute in all_jobs
        ]
    clock = PoolDeadline.start(settings.timeout_s, settings.teardown_timeout_s)
    if all_jobs:
        with store.lease(), ProcessPool(EXPERIMENTS, clock, settings.workers) as pool:
            pending: list[tuple[str, _FitShard, Future[list[FitResult]]]] = []
            folded: tuple[str, _FitShard] | None = None
            for name, digest, compute in all_jobs:
                clock.check(EXPERIMENTS, name)
                plan = _plan_experiment(store, views[name], name, digest, info)
                if isinstance(plan, list):
                    done[name] = plan
                    resumed.append(name)
                elif name == "router" and cv.by_folds:
                    folded = name, plan
                else:
                    pending.append((name, plan, pool.submit(name, compute)))
            if folded is not None:
                # The caller owns both pools, including the folded fit's children on interruption.
                assert cal_settings is not None and inputs.cal is not None and inputs.cal.pairs is not None
                name, plan = folded
                results = fit_router(cal_settings, inputs.cal.pairs, info, cv, parent=clock)
                plan.publish(store, name, results, clock)
                done[name] = results
            for name, plan, future in pending:
                results = pool.collect([(name, future)])[0]
                plan.publish(store, name, results, clock)
                done[name] = results
    order = (
        "technical",
        "health",
        "dedup",
        *(f"soft.{n}" for n in ("blur", "compression", "watermark", "nsfw")),
        "router",
        "vlm",
    )
    return [r for group in order if group in done for r in done[group]], resumed


def run_fit(
    store: Storage,
    config: Any,
    settings: FitSettings,
    scenario_ids: list[str],
    *,
    project_root: Path,
    run_id: str,
    overlay: Path,
    silver_run: str | None = None,
    silver_agent_labels: bool = False,
    router: bool = False,
    vlm_calls: bool = False,
    keyword_labels: str | None = None,
    concept_labels: str | None = None,
    calibration_only: bool = False,
    benchmark_sources: Sequence[str] = (),
    soft_labels: bool = False,
    production: bool = False,
) -> RunReport:
    production_digests: tuple[str, ...] = ()
    production_overlay_hash: str | None = None
    if production:
        try:
            overlay.resolve().relative_to(project_root.resolve())
        except ValueError:
            raise FitError("production overlay resolves outside the project root") from None
        profile_values = getattr(config, "values", {})
        if not isinstance(profile_values, Mapping) or profile_values.get("purpose") != "production":
            raise FitError("production fit requires a production profile")
        if isinstance(config, Config) and any(
            "profile hash" in problem.message for problem in config.check_mode("fit", project_root)
        ):
            raise FitError("production fit evidence profile hash does not match the fit profile")
        fitted = profile_values.get("fitted") if isinstance(profile_values, Mapping) else None
        if isinstance(fitted, Mapping) and fitted.get("origin") != "production":
            raise FitError("production fit profile cannot inherit dev-fitted values")
        target = load_profile(overlay, project_root=project_root)
        if target.get("purpose") != "production":
            raise FitError("production fit requires a production overlay")
        production_overlay_hash = production_fit_profile_hash(target.values)
        check_production_evidence_target(project_root, settings.evidence_root, run_id)
        check_production_label_sources(
            silver_run=silver_run,
            silver_agent_labels=silver_agent_labels,
            benchmark_sources=benchmark_sources,
            keyword_labels=keyword_labels,
            concept_labels=concept_labels,
            soft_labels=soft_labels,
        )
        data_root = store.local_root()
        if data_root is None:
            raise FitError("production fit requires a local data root")
        production_digests = production_provenance(store, config, project_root, data_root, scenario_ids)
    if soft_labels and not calibration_only:
        raise FitError(
            "--soft-labels extends --calibration-only (the restricted run); a full run already reads the "
            "`defect_positives` scenarios it is given"
        )
    if concept_labels is not None and not router:
        raise FitError("--concept-labels needs --router")
    if keyword_labels is not None and not router:
        raise FitError(
            "--keyword-labels joins agent keyword labels into the router keyword head: it needs --router"
        )
    if calibration_only and not (router or vlm_calls or soft_labels):
        raise FitError(
            "--calibration-only runs the router and VLM fits alone: it needs --router or --vlm-calls "
            "(or --soft-labels for the blur, compression and watermark fits on constructed labels)"
        )
    if calibration_only and (silver_run is not None or benchmark_sources):
        raise FitError(
            "--calibration-only runs no silver or label-source fit: it takes no --silver-run or --benchmark-source"
        )
    if settings.confirm_scope == "folds" and not router:
        raise FitConfigError("fit.confirm_scope: 'folds' is supported by the router fit only: add --router")
    cv = CvSettings.from_config(config) if router else CvSettings("test_split", None, None, "every", 0)
    # a calibration-only run builds none of the technical, health and dedup inputs: `load_cal_inputs` reads and checks
    # what the router and VLM fits use, and the gold fits it skips must not refuse its scenarios
    # (passed only when restricted, like the other optional arguments below: a default run calls it as before)
    inputs = load_inputs(store, config, scenario_ids, **({"families": ()} if calibration_only else {}))
    if production:
        inputs.info["production_provenance_digests"] = list(production_digests)
    if (
        cv.by_folds
    ):  # what the evidence report says about the scope (absent at the default, so its text is unchanged)
        inputs.info["confirm_scope"] = {
            "scope": cv.scope,
            "folds": cv.folds,
            "min_confirming_folds": cv.min_confirming_folds,
            "seed": cv.seed,
        }
    # the held cuts are the values the overlay reload checks, not the `--profile` chain's (it need not extend it): the router
    # and VLM fits (T-VLMHELD) and the NudeNet and dedup fits (T-HELDPAIRS) read them from this one overlay view
    held_view = overlay_view(overlay, project_root)
    cal_settings: CalSettings | None = None
    if router or vlm_calls:
        cal_settings = CalSettings.from_config(config, router=router, vlm=vlm_calls, held=held_view)
        cal_options: dict[str, Any] = {}
        if production:
            cal_options["production"] = True
        if concept_labels is not None:
            cal_options["concept_labels"] = read_concept_labels(store, concept_labels)
        inputs.cal = load_cal_inputs(
            store,
            config,
            project_root,
            scenario_ids,
            cal_settings,
            router=router,
            vlm=vlm_calls,
            run_id=run_id,
            keyword_labels=read_keyword_labels(store, keyword_labels) if keyword_labels is not None else None,
            **cal_options,
        )
        for key, value in inputs.cal.info.items():
            if key == "embedding_model":
                inputs.info.setdefault(key, value)
            else:
                inputs.info[key] = value
    if (
        calibration_only
    ):  # what the report says about the restriction (absent otherwise, so its text is unchanged)
        inputs.info["calibration_only"] = {
            "fits": [
                name
                for name, on in (
                    ("router", router),
                    ("vlm", vlm_calls),
                    ("soft (constructed labels)", soft_labels),
                )
                if on
            ],
            "not_run": ["technical", "health", "dedup", *([] if soft_labels else ["soft"])],
        }
    soft_settings: SoftSettings | None = None
    # no label-source fit in a restricted run, except the constructed-label soft fits it was asked for (T-E2EX)
    label_settings = None if calibration_only and not soft_labels else settings.label_sources
    if soft_labels and label_settings is None:
        raise FitError("--soft-labels needs the profile block fit.label_sources")
    if label_settings is None and benchmark_sources:
        raise FitError("--benchmark-source needs the profile block fit.label_sources")
    if label_settings is not None:
        if benchmark_sources and "benchmark" not in label_settings.sources:
            raise FitError("--benchmark-source is given but fit.label_sources does not list `benchmark`")
        by_class: dict[str, list[Any]] = {}
        if "synthetic" in label_settings.sources:
            synthetic = [
                row
                for sid in scenario_ids
                if inputs.info["scenarios"].get(sid) == "defect_positives"
                for row in load_defect_rows(store, sid)
            ]
            if synthetic:
                by_class["synthetic"] = synthetic
        if "benchmark" in label_settings.sources and benchmark_sources:
            by_class["benchmark"] = [
                row for sid in benchmark_sources for row in read_benchmark_labels(store, sid)
            ]
        if by_class:
            inputs.defect, defect_info = load_defect_inputs(store, config, by_class, label_settings.sources)
            inputs.info["label_sources"] = defect_info
            soft_settings = SoftSettings.from_config(config)
        elif soft_labels:
            raise FitError(
                "--soft-labels found no `defect_positives` scenario among the --scenario ids (or it holds no rows): "
                "build the soft-edit labels first (`python -m experiments.e2elarge soft-labels`) and install the key"
            )
        elif silver_run is not None:
            inputs.defect = {}  # the silver labels are the only class of this run
        else:
            label_settings = None  # nothing labelled to read: the gold fits only, as without the block
    if silver_agent_labels and silver_run is None:
        raise FitError(
            "--silver-agent-labels joins the agent labels of a silver run: name it with --silver-run"
        )
    if silver_run is not None:
        tables = read_silver(store, silver_run)
        agent = read_agent_labels(store, silver_run) if silver_agent_labels else None
        soft_settings = SoftSettings.from_config(config)
        sources = sorted({r["source_id"] for r in (*tables.labels, *tables.review_items)})
        inputs.soft, soft_info = load_soft_inputs(store, config, sources, tables, soft_settings, agent)
        inputs.info["silver"] = soft_info
    # the T-FITCV arguments are passed only when they differ from the defaults, so a default run calls it as before
    extra: dict[str, Any] = {}
    if cv.by_folds or cv.replicated_rows != "every":
        extra["cv_settings"] = cv
    if calibration_only:
        extra["calibration_only"] = True
    if label_settings is not None:  # T-SYNTH: passed only when the profile has the block
        extra["label_settings"] = label_settings
    if holds_any(
        held_view
    ):  # T-HELDPAIRS: passed only when the overlay holds a NudeNet or dedup cut (or cannot be read)
        extra["held"] = held_view
    results, resumed = run_experiments(
        store,
        settings,
        inputs,
        soft_settings,
        cal_settings=cal_settings,
        **extra,
    )
    # T-CANDKEYS (decision 245): a key the user chose is never adopted, and the overlay releases a fitted value it holds for it
    if production:
        from .router import CONSTRUCTION_NOTE as ROUTER_CONSTRUCTION_NOTE
        from .router import WRONG_FOLDER_NOTE
        from .vlm import CONSTRUCTION_NOTE as VLM_CONSTRUCTION_NOTE
        from .vlm import KIND_NOTE

        excluded_notes = {ROUTER_CONSTRUCTION_NOTE, WRONG_FOLDER_NOTE, VLM_CONSTRUCTION_NOTE, KIND_NOTE}
        results = [
            replace(
                result,
                notes=(
                    *(note for note in result.notes if note not in excluded_notes),
                    "Production labels are explicit manifest labels; unlabelled and unknown pairs are excluded.",
                ),
            )
            if result.name.startswith(("router.", "vlm."))
            else result
            for result in results
        ]
    results = release_to_owner(
        results
    )  # `combine` alone adopts the keys of `owned.OWNED_KEYS` (also from a cached shard)
    results = apply_operating_points(results, settings.operating_points)
    operating = {key: point.why() for key, point in settings.operating_points.items()}
    evidence = report_dir(project_root, settings.evidence_root, run_id)
    bulk = report_dir(project_root, settings.report_root, run_id)
    root = project_root.resolve()
    overlay_rel = overlay.resolve().relative_to(root).as_posix()
    md_rel = (evidence / REPORT_MD).relative_to(root).as_posix()
    # a header clash is known before anything is written: refuse it while the old record is still in place
    # (the merge reads the old overlay's records now: the report below rewrites the one of a rerun of the same run id)
    # the scope is what the record will say (`info.scenarios`), so a later run compares like with like
    scope = sorted(inputs.info.get("scenarios") or scenario_ids)
    # RR1: a cut on the scale of an artifact this run replaces is released, so the hash it will write is needed now
    replaced = planned_artifact_hashes(results, run_id, md_rel)  # empty unless a result carries an artifact
    # T-VLMCAL: the VLM file is adopted with its digest and `adjudicate`, so report, record and overlay carry all three
    results = bind_artifact_values(results, replaced)
    previous, merged = check_overlay(
        overlay,
        root,
        results,
        [md_rel],
        scope,
        operating,
        replaced,
        **({"origin": "production"} if production else {}),
    )
    # the overlay cites this record and the loader compares the two: the old overlay is valid only against the old one
    old_record = {name: _read_bytes(evidence / name) for name in (REPORT_MD, REPORT_JSON)}
    # the artifacts go first and are put back with the record: a calibrator must not outlive the report and overlay that cite
    # it (T-022b); a result that is not adopted writes nothing, and the old file of a refit that is `not_run` stays as it was
    written = (
        write_artifacts(store, results, cal_settings, run_id, md_rel) if cal_settings is not None else None
    )
    bulk_snapshot = BulkSnapshot.capture(bulk)
    try:
        info = info_with_hashes(
            inputs.info, written
        )  # the record names the hash of each artifact this run wrote
        # Production-only report fields; typed Any so the mixed str / optional values pass through `**`.
        production_fields: dict[str, Any] = (
            {
                "origin": "production",
                "production_profile_hash": production_fit_profile_hash(config.values),
                "production_overlay_hash": production_overlay_hash,
            }
            if production
            else {}
        )
        files = write_report(
            evidence,
            bulk,
            results,
            run_id=run_id,
            config_hash=config.config_hash(),
            settings=settings,
            info=info,
            overlay=overlay_rel,
            bulk=bulk.relative_to(root).as_posix(),
            **production_fields,
        )
        values = write_overlay(
            overlay,
            root,
            results,
            [md_rel],
            scenarios=scope,
            previous=previous,
            operating=operating,
            calibrators=replaced,
            **({"origin": "production"} if production else {}),
        )
    except BaseException as exc:
        if written is not None:
            written.undo(exc)
        # the report replaced the old record before the overlay write failed (the overlay restores itself), so here the old
        # record goes back: an old overlay that cites this run id would disagree with a new record and fail to load
        # (review N2, fix 1). A record that did not exist before stays: it is the
        # evidence of the fit that failed.
        restore_files([(evidence / name, old) for name, old in old_record.items() if old is not None], exc)
        bulk_snapshot.restore(exc)
        raise
    bulk_snapshot.discard()
    return RunReport(tuple(results), tuple(resumed), tuple(files), values, dict(merged.released))


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
