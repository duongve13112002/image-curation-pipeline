"""Per-key validation: one accepted non-default value and one refusal per profile block (the audit rows).

`OVERRIDES` proves a value other than the example's is accepted and reaches the config object; `REFUSALS` proves
an invalid value is refused with the key path named. The generic tests walk the schema itself: every required key
refused when missing, every map refusing an unknown key, so no key escapes the checks.
"""

from __future__ import annotations

import copy
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from curation.profile import Sentinel, thaw
from curation.profile.model import PROFILE_SPEC
from curation.profile.spec import ListOf, MapOf, Obj, Spec
from profile_helpers import (
    DEV_EXAMPLE,
    EXAMPLE,
    del_path,
    get_path,
    has_problem,
    load_data,
    problems_of,
    read_yaml,
    set_path,
    text_of,
    write_profile,
)

PVC = {
    "access_mode": "ReadWriteMany",
    "mount_path": "/mnt/shared",
    "backend_fs": "nfs",
    "shared_with": ["pod-a"],
}
DELETE = object()  # marks a key to remove instead of set
GPU_LIMITED = (
    "dedup.candidate_search.k",
    "dedup.candidate_search.index.nprobe",
)  # refused above 2048 on compute gpu


def case(path: str, value: Any, label: str) -> Any:
    return pytest.param(path, value, id=f"{path}={label}")


# (path, accepted non-default value, label). A value differs from the example or ready profile.
OVERRIDES = [
    case("embedding.bakeoff.language.model_path", "models/other.bin", "other model"),
    case("embedding.bakeoff.language.model_size", 11, "other size"),
    case("embedding.bakeoff.language.model_sha256", "1" * 64, "other digest"),
    case("embedding.bakeoff.language.labels", ["fr"], "other labels"),
    case("embedding.bakeoff.language.min_probability", 0.7, "other minimum"),
    case("embedding.bakeoff.language.probability_evidence", "evidence/other.md", "other evidence"),
    case("purpose", "production", "production"),
    case("deployment.where", "server", "server"),
    case("deployment.agent_runs_kubectl", True, "true"),
    case("input.sources[0].mode", "free_style", "free_style"),
    case("input.sources[0].info_root", "dataset/info", "an info tree (T-REFINFO B2)"),
    case("input.folder_mode.keyword_separator", ";", "semicolon"),
    case("input.folder_mode.folder_name_format", "verbatim", "verbatim"),
    case(
        "input.folder_mode.keyword_separator", ",", "comma (decision 152: no tag separator to collide with)"
    ),
    case("input.folder_mode.keyword_compare.unicode_normalization", "NFKC", "NFKC"),
    case("input.folder_mode.precedence", ["csv", "folder_name"], "two"),
    case("input.listing.decode_to_detect", False, "false"),
    case("paths.thumb_long_side", 512, "512"),
    case("paths.models_dir", "models/alt", "inside"),
    case("paths.cache_dir", "cache/alt", "inside"),
    case("models.siglip2-so400m.source", "url", "url"),
    case("models.siglip2-so400m.path", "models/mine", "a given folder inside the project"),
    case("model_store.download.enabled", False, "offline server"),
    case("model_store.download.max_total_gb", 5, "5"),
    case("model_store.download.hub_endpoint", "https://mirror.example", "a mirror"),
    case("model_store.download.hub_endpoint", "http://127.0.0.1:8080", "a loopback test hub"),
    case("model_store.download.hub_endpoint", "http://mirror.example", "plain http is fine without a token"),
    case("model_store.download.token_key_file", ".secrets/hf.token", "a key file"),
    case("model_store.download.block_kb", 64, "64"),
    case("model_store.download.parallel_files", 3, "3"),
    case("model_store.download.timeouts.connect_s", 5, "5"),
    case("model_store.download.timeouts.read_s", 30, "30"),
    case("model_store.download.retries.max", 5, "5"),
    case("model_store.download.retries.backoff_s", 1.5, "1.5"),
    case("model_store.download.claim.stale_s", 300, "300"),
    case("model_store.download.claim.poll_s", 1, "1"),
    case("model_store.download.claim.wait_timeout_s", 7200, "7200"),
    case("runtime.gpus", [0, 1], "two"),
    case("runtime.gpus", "auto", "auto"),
    case("runtime.vram_budget_gb", 24, "24"),
    case("runtime.cpu_workers", 8, "8"),
    case("runtime.shard_size", 500, "500"),
    case("storage.read.cache", "direct", "direct"),
    case("storage.scratch.max_gb", 5, "5"),
    case("integrity.min_side_px", 64, "64"),
    case("integrity.animated_formats", ["gif"], "gif"),
    case("features.phash_bits", 128, "128"),
    case("features.working_size_long_side", 384, "384"),
    case("embedding.main_model.chosen", "meta-clip-2-h14", "other candidate"),
    case("embedding.query_pooling", "mean", "mean"),
    case("embedding.copy_descriptor.model", "freepik-nsfw", "other registry entry"),
    case("runtime.vram_check.tolerance_mb", 128, "128"),
    case("runtime.vram_check.wait_timeout_s", 0, "no wait"),
    case("runtime.vram_check.poll_s", 0.5, "0.5"),
    case("runtime.vram_check.query_timeout_s", 5, "5"),
    case("gpu_pass.compute", "cpu", "cpu"),
    case("gpu_pass.cpu_processes", 3, "3"),
    case("gpu_pass.decode_threads", 8, "8"),
    case("gpu_pass.prefetch_batches", 4, "4"),
    case("gpu_pass.cpu_head_workers", 0, "0"),
    case("gpu_pass.worker_stop_s", 5, "5"),
    case("gpu_pass.profiling.sample_s", 0.25, "0.25"),
    case("gpu_pass.profiling.sample_s", 2147483.647, "the overflow guard of the ms conversion"),
    case("gpu_pass.shard_timeout_s", 120, "120"),
    case("gpu_pass.heads.iqa.enabled", False, "disabled"),
    case("gpu_pass.heads.nsfw_level.model", "watermark-siglip2", "other registry entry"),
    case("gpu_pass.heads.watermark_p.positive_label", "other-label", "other label"),
    case("models.siglip2-so400m.precision", "bf16", "bf16"),
    case("models.siglip2-so400m.batch_size", 16, "16"),
    case("models.siglip2-so400m.vram_gb", 2.5, "2.5"),
    case("models.siglip2-so400m.revision", "other-rev", "other revision"),
    case("models.siglip2-so400m.files[0].size_bytes", 99, "99"),
    case("models.siglip2-so400m.input.resize", "pad", "pad"),
    case("models.siglip2-so400m.input.mean", [0.1, 0.2, 0.3], "three numbers"),
    case("models.topiq-nr.metric", "musiq", "other metric"),
    case("models.siglip2-so400m.output_dim", 32, "32"),
    case("models.sscd-disc-mixup.output_dim", 256, "256"),
    case("embedding.concept_queries", ["name"], "one"),
    case("concepts.top_k", 7, "7"),
    case("concepts.max_tags", 3, "3"),
    case("concepts.max_tags", None, "null"),
    case("concepts.tree.neighbors", 3, "3"),
    case("concepts.tree.agent_review", False, "off"),
    case("concepts.tree.relations", ["parent", "child", "unrelated"], "a subset with parent and child"),
    case("concepts.tree.search.exact_below_concepts", 50, "50"),
    case("concepts.tree.search.exact_below_concepts", 0, "always approximate"),
    case("concepts.tree.search.block_rows", 64, "64"),
    case("concepts.tree.search.index.factory", "IVF8,Flat", "IVF8"),
    case("concepts.tree.search.index.nprobe", 2, "2"),
    case("concepts.tree.search.index.train_rows", 500, "500"),
    case("concepts.tree.pair_block", 7, "7"),
    case("concepts.references.top_m", 5, "5"),  # T-REFINFO B4
    case("concepts.references.ann.neighbors", 4, "4"),
    case("concepts.references.ann.exact_below_references", 0, "always approximate"),
    case("concepts.references.ann.index.factory", "IVF8,Flat", "IVF8"),
    case("concepts.references.ann.index.nprobe", 2, "2"),
    case("concepts.references.ann.index.train_rows", 500, "500"),
    case("concepts.tree.review_batch_pairs", 5, "5"),
    case("concepts.tree.rejected_reasks", 3, "3"),
    case("concepts.tree.rejected_reasks", 0, "zero is a valid choice"),
    case("dedup.near_dup.phash_hamming_max", 4, "4"),
    case("dedup.near_dup.start.phash_hamming_max", 20, "wider envelope"),
    case("dedup.near_dup.sscd_cosine_min", 0.95, "0.95"),
    case("dedup.max_cluster_size", 20, "20"),
    case("dedup.medoid_cosine_min", 0.5, "0.5"),
    case(
        "dedup.candidate_search.compute",
        "gpu",
        "gpu (the dev example sets cpu: no faiss GPU wheel on Windows)",
    ),
    case("dedup.candidate_search.k", 64, "64"),
    case("dedup.candidate_search.k", 2047, "the largest k the GPU index accepts with the query itself"),
    case("dedup.candidate_search.hash_k", 64, "64"),
    case("dedup.candidate_search.exact_below_occurrences", 0, "no exact path"),
    case("dedup.candidate_search.block_rows", 64, "64"),
    case("dedup.candidate_search.hash_chunks", 12, "12"),
    case("dedup.candidate_search.index.factory", "HNSW32", "other factory"),
    case("dedup.candidate_search.index.nprobe", 8, "8"),
    case("dedup.candidate_search.index.train_rows", 500, "500"),
    case("dedup.candidate_search.recall_probe.queries", 0, "probe off"),
    case("dedup.candidate_search.recall_probe.seed", 7, "7"),
    case("dedup.candidate_search.max_resident_gb", 2.5, "2.5"),
    case("dedup.representative_order", ["resolution"], "one"),
    case("filters.blur.threshold", 0.2, "0.2"),
    case("dedup.possible_dup_band", {"phash_hamming_max": 14, "sscd_cosine_min": 0.87}, "other band"),
    case("dedup.possible_dup_action", "review", "review"),
    # T-CROP (decision 213): the switch and the band (the helper profile: envelope 0.86, near_dup 0.9)
    case("dedup.crop_copies.enabled", True, "on"),
    case("dedup.crop_copies.band", {"sscd_cosine_min": 0.87, "semantic_cosine_min": 0.5}, "other band"),
    case(
        "dedup.crop_copies.band",
        {"sscd_cosine_min": 0.86, "semantic_cosine_min": -1},
        "envelope edge, any semantic",
    ),
    case(
        "dedup.crop_copies.band", {"sscd_cosine_min": 0.9, "semantic_cosine_min": 1}, "as tight as near_dup"
    ),
    case("filters.min_side.actions.low_quality", "review", "review"),
    case("filters.aspect.actions.low_quality", "review", "review"),
    case("filters.file_bytes.actions.low_quality", "review", "review"),
    case("filters.blur.enabled", False, "disabled"),
    case("filters.nsfw.level_map", {"a": "none", "b": "review", "c-d": "nsfw_explicit"}, "other labels"),
    case("filters.aspect.flag_above", 1.0, "a square image is the only one not flagged"),
    case("filters.min_side.flag_below", 2, "two pixels"),
    case("filters.compression.threshold", 0.999, "almost every image"),
    case("filters.watermark.slight_min", 0.01, "slight 0.01"),
    # the widest band T-022a's envelope rule allows: the `start` envelope edges (16, 0.86) of the helper profile
    case("dedup.possible_dup_band", {"phash_hamming_max": 16, "sscd_cosine_min": 0.86}, "widest band"),
    case("filters.watermark.slight_min", 0.1, "slight 0.1"),
    case("filters.watermark.medium_min", 0.6, "medium 0.6"),
    case("filters.watermark.obvious_min", 0.95, "obvious 0.95"),
    case("filters.watermark.actions.watermark_slight", "review", "slight review"),
    case("filters.nsfw.uncertain", "flag", "flag"),
    case("router.present_p_min", 0.95, "0.95"),
    # T-012 piece 2 keys
    case("router.absent_proto_cos_max", -0.5, "negative cosine"),
    case("router.calibrator.artifact", "other_calibrator.json", "other file"),
    case("router.calibrator.keyword_features", ["z"], "one feature"),
    case("router.candidates.reference_ann", True, "reference ANN candidates (T-REFINFO B5)"),
    # decision 292 (T-REFFALLBACK) replaces B5's indicator list: the reference features sit in their own block
    case(
        "router.reference",
        {
            "features": ["z", "ref_max_z"],
            "artifact": "router_reference_calibrator.json",
            "present_p_min": 0.95,
            "absent_p_max": 0.05,
            "absent_proto_cos_max": 0.1,
            "candidate_p_min": 0.3,
        },
        "reference branch block (decision 292)",
    ),
    case("ground_truth.scenarios.wrong_folder.reference_images", 2, "2 reference images (T-REFINFO B5)"),
    case("vlm.stage.chunk_requests", 7, "7"),
    case("vlm.stage.chunk_set", "sc-6333676d054a2b1b", "named chunk set"),  # T-VLMFITID
    case("vlm.stage.chunk_set", "a" * 64, "longest chunk set name"),
    case(
        "fit.vlm_runs",
        [
            {"id": "a", "data_root": None, "chunk_set": "sc-a"},
            {"id": "b", "data_root": None, "chunk_set": "sc-b"},
        ],
        "two chunk sets of one data root",
    ),
    case("vlm.stage.calibration_artifact", "other_vlm_calibration.json", "other file"),
    case("vlm.image_max_side", None, "null"),
    case("vlm.image_max_side", 2048, "2048"),
    case("vlm.budget_calls.main", 10, "10"),
    case("vlm.budget_calls.main", "ask_user", "ask_user"),
    case("vlm.backends.main.max_concurrency", 4, "4"),
    case("vlm.backends.main.dialect", "vllm", "other dialect"),  # T-012a
    case("vlm.backends.main.structured_max_tokens", 256, "256"),  # T-012a
    case("vlm.backends.main.logprobs", "unsupported", "no logprobs"),  # T-LOGPROBFB
    case("vlm.backends.main.logprobs", "supported", "logprobs stated"),  # T-LOGPROBFB
    case("vlm.budget_ledger", "other-ledger", "other folder"),  # T-012a
    case(
        "vlm.backends.main.retries.retry_429_without_retry_after", False, "no 429 retry"
    ),  # T-012a fix round 1
    case("vlm.backends.main.retries.max_retry_after_s", 7.5, "7.5"),
    case("vlm.backends.main.retries.jitter", 0.5, "0.5"),
    case("vlm.backends.main.retries.backoff_shape", "exponential", "exponential"),  # T-012b
    case("vlm.backends.main.admission.max_tries", 7, "7"),  # T-012b
    case("vlm.backends.main.admission.pause_s", 0.125, "0.125"),  # T-012b
    case(
        "vlm.backends.cloud_claude.thinking_off_wire",
        {"thinking": {"type": "between_tools"}},
        "other wire fragment",
    ),
    case(  # T-012a fix round 2: the fragment is the provider's own body shape, not a text map
        "vlm.backends.cloud_gemini.thinking_off_wire",
        {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}},
        "gemini fragment",
    ),
    case("vlm.backends.main.model.id", "another-model", "other id"),
    case("vlm.roles.teacher.sampling.temperature", 0.7, "0.7"),
    case("vlm.roles.teacher.output.format", "json_object", "json_object"),
    case("vlm.roles.relation_labeler.image", None, "null"),
    case("vlm.roles.scorer.mode", "structured_answer", "structured_answer"),
    case("review.batch_size", 40, "40"),
    case("review.cross_family_check_fraction", 0.2, "0.2"),
    case("decision.recall_target", 0.9, "0.9"),
    case("decision.review_budget_fraction", 0.0, "0"),
    case("export.format", "arrow", "arrow"),
    case("export.extra_columns", ["outcome"], "one"),
    case("export.remove.outcomes", ["reject"], "one"),
    case("apply.mode", "move", "move"),
    case("apply.workers", 4, "4"),
    case("apply.remove_mode", "delete", "delete"),
    case("apply.chunk_ops", 50, "50"),
    case("apply.teardown_timeout_s", 2.5, "2.5"),
    case("apply.spool_unlink_timeout_s", 2.5, "2.5"),
    case("ground_truth.seed", 7, "7"),
    case("ground_truth.scenarios.wrong_folder.instances", 5, "5"),
    case("ground_truth.split.strategy", "per_folder", "per_folder"),
    case("fit.dup_merge_precision_min", 0.95, "0.95"),
    case("fit.false_flag_budget.possible_dup_band", 0.0, "0"),  # T-FFBUDGET (decision 298)
    case("fit.false_flag_budget.folder_health", 1.0, "1"),
    case("fit.false_flag_budget.silver", 0.3, "0.3"),  # T-SILVERKEY (decision 313)
    case("fit.min_folders_per_class", 4, "4"),
    case("fit.confirm", "ci_lower", "ci_lower"),
    case("fit.report_root", "runs/other", "other root"),
    case("fit.evidence_root", "ev/other", "other evidence root"),
    # T-022a piece 2
    case("fit.precision_min.blur", 0.95, "blur 0.95"),
    case("fit.precision_min.compression", 0.97, "compression 0.97"),
    case("fit.precision_min.watermark_slight", 0.82, "slight 0.82"),
    case("fit.precision_min.watermark_medium", 0.86, "medium 0.86"),
    case("fit.precision_min.watermark_obvious", 0.97, "obvious 0.97"),
    case("fit.precision_min.nsfw_suggestive", 0.7, "suggestive 0.7"),
    case("fit.precision_min.nsfw_explicit", 1.0, "explicit 1.0"),
    case("fit.positive_levels.blur", ["mild", "severe"], "mild counts"),
    case("fit.positive_levels.compression", ["mild"], "only mild"),
    # T-022b
    case("fit.calibration.l2", 2.0, "l2 2"),
    case("fit.calibration.max_iter", 50, "50 steps"),
    case("fit.calibration.tolerance", 1e-6, "tolerance 1e-6"),
    case("fit.calibration.cv_folds", 3, "3 folds"),
    case("fit.calibration.isotonic_min_per_class", 10, "10 per class"),
    case("fit.calibration.isotonic_min_block_rows", 5, "5 rows per block"),  # T-KWFIX
    case("fit.vlm_label_exclusions.file", "kw_exclusions", "named exclusion table"),  # T-KWREFIT
    case("fit.calibration.reliability_bins", 20, "20 bins"),
    case("fit.calibration.bootstrap_resamples", 200, "200 resamples"),
    case("fit.calibration.ece_max", 0.1, "ece 0.1"),
    case("fit.vlm_precision_min.present", 0.97, "present 0.97"),
    case("fit.vlm_precision_min.keyword", 0.95, "keyword 0.95"),
    case("fit.nsfw.teacher_levels.low", "nsfw_suggestive", "low is suggestive"),
    case("fit.nsfw.teacher_levels.high", "none", "high is none"),
    case("ground_truth.silver.max_images", 100, "100 images"),
    case("ground_truth.silver.chunk_images", 5, "5 images per chunk"),
    case("ground_truth.silver.families", {"model-a": "family-1"}, "one family"),
]

# (path, invalid value or DELETE, label). The loader must name `path` (or a key below it).
REFUSALS = [
    case("embedding.bakeoff.language.model_path", "", "empty path"),
    case("embedding.bakeoff.language.model_size", 0, "zero size"),
    case("embedding.bakeoff.language.model_sha256", "", "empty digest"),
    case("embedding.bakeoff.language.labels", [], "empty labels"),
    case("embedding.bakeoff.language.min_probability", 0, "zero"),
    case("embedding.bakeoff.language.min_probability", 1, "one"),
    case("embedding.bakeoff.language.min_probability", 1.1, "above one"),
    case("embedding.bakeoff.language.min_probability", "fit_from_gt", "fit sentinel"),
    case("embedding.bakeoff.language.probability_evidence", "", "empty evidence"),
    case("status", "draft", "unknown status"),
    case("purpose", "staging", "unknown purpose"),
    case("schema_version", 2, "other version"),
    case("deployment.where", "cloud", "unknown place"),
    case("deployment.agent_runs_kubectl", "yes", "text for bool"),
    case("input.sources", [], "no source"),
    case("input.sources[0].mode", "both", "unknown mode"),
    case("input.sources[0].root", "../outside", "dotdot root"),
    case("input.sources[0].info_root", "../outside", "dotdot info root"),
    case("input.sources[0].info_root", 3, "not a location"),
    case("input.folder_mode.keyword_separator", "", "empty separator"),
    case("input.folder_mode.folder_name_format", "unknown", "unknown folder format"),
    case("input.folder_mode.precedence", [], "empty precedence"),
    case("input.listing.decode_to_detect", 1, "int for bool"),
    case("paths.thumb_jpeg_quality", 101, "quality 101"),
    case("paths.models_dir", "../outside", "dotdot"),
    case("paths.cache_dir", "../outside", "dotdot"),
    case("paths.cache_dir", DELETE, "no cache directory"),
    case("models.siglip2-so400m.source", "ftp", "unknown source"),
    case("models.siglip2-so400m.source", DELETE, "no source"),
    case("models.siglip2-so400m.path", "../outside", "dotdot"),
    case("model_store.download.enabled", "yes", "not a boolean"),
    case("model_store.download.max_total_gb", 0, "zero"),
    case("model_store.download.hub_endpoint", "not a url", "bad url"),
    case("model_store.download.token_key_file", "keys/hf.token", "key path outside .secrets"),
    case("model_store.download.token_key_file", "../.secrets/k", "dotdot key path"),
    case("model_store.download.block_kb", 0, "zero"),
    case("model_store.download.parallel_files", 0, "zero"),
    case("model_store.download.timeouts.connect_s", 0, "zero"),
    case("model_store.download.timeouts.read_s", -1, "negative"),
    case("model_store.download.retries.max", -1, "negative"),
    case("model_store.download.retries.backoff_s", -1, "negative"),
    case("model_store.download.claim.stale_s", 0, "zero"),
    case("model_store.download.claim.poll_s", 0, "zero"),
    case("model_store.download.claim.wait_timeout_s", 0, "zero"),
    case("model_store.download.claim.wait_timeout_s", 100, "not above stale_s + poll_s"),
    case("models.topiq-nr.input.mean", [0.5, 0.5, 0.5], "pyiqa input must stay in [0, 1]"),
    case("models.topiq-nr.input.std", [0.5, 0.5, 0.5], "pyiqa input must stay in [0, 1]"),
    case("model_store.download", DELETE, "no download block"),
    case("model_store.download.parallel_files", DELETE, "no parallel_files"),
    case("paths.models_dir", "models\\..\\..\\x", "backslash dotdot"),
    case("runtime.gpus", [], "empty list"),
    case("runtime.gpus", [-1], "negative id"),
    case("runtime.gpus", [0, 0], "repeated id"),
    case("runtime.gpus", "all", "unknown word"),
    case("runtime.vram_budget_gb", 0, "zero"),
    case("runtime.cpu_workers", "many", "text"),
    case("runtime.shard_size", 0, "zero"),
    case("runtime.shard_size", 1.5, "float for int"),
    case("runtime.retry_limit", -1, "negative"),
    case("storage.backend", "ftp", "unknown backend"),
    case("storage.data_root", "s3://bucket/prefix", "uri with posix backend"),
    case("storage.scratch.tier", "ramdisk", "unknown tier"),
    case("storage.scratch.tier", "pvc_rwx", "pvc_rwx without pvc block"),
    case("storage.scratch.path", "../scratch", "dotdot"),
    case("storage.read.cache", "memory", "unknown cache"),
    case("storage.write.commit", "eager", "unknown commit"),
    case("integrity.min_side_px", 0, "zero"),
    case("integrity.animated_formats", ["tiff"], "unknown format"),
    case("integrity.decode_fallbacks", ["vips", "vips"], "repeated"),
    case("features.phash_bits", 0, "zero"),
    case("dedup.near_dup.phash_hamming_max", 200, "above phash_bits"),
    case("embedding.main_model.chosen", "not-a-candidate", "not in candidates"),
    case("embedding.main_model.candidates", [], "empty"),
    case("embedding.query_pooling", "sum", "unknown pooling"),
    case("embedding.copy_descriptor.model", "ghost", "not in the registry"),
    case("runtime.vram_check.tolerance_mb", -1, "negative"),
    case("runtime.vram_check.wait_timeout_s", -1, "negative"),
    case("runtime.vram_check.poll_s", 0, "zero"),
    case("runtime.vram_check.query_timeout_s", 0, "zero"),
    case("gpu_pass.compute", "tpu", "unknown compute"),
    case("gpu_pass.cpu_processes", 0, "zero"),
    case("gpu_pass.decode_threads", 0, "zero"),
    case("gpu_pass.prefetch_batches", 0, "zero"),
    case("gpu_pass.cpu_head_workers", -1, "negative"),
    case("gpu_pass.worker_stop_s", 0, "zero"),
    case("gpu_pass.profiling.sample_s", 0, "zero"),
    case("gpu_pass.profiling.sample_s", 1e307, "above the overflow guard of the ms conversion"),
    case("gpu_pass.shard_timeout_s", 0, "zero"),
    case("gpu_pass.heads.iqa.model", "ghost", "not in the registry"),
    case("gpu_pass.heads.watermark_p.positive_label", "", "empty label"),
    case("gpu_pass.heads.text_area_ratio", {"enabled": True, "model": "x"}, "T-008b key does not exist"),
    case("models", {}, "empty registry"),
    case("models.siglip2-so400m.adapter", "guess_from_name", "unknown adapter"),
    case("models.siglip2-so400m.precision", "int4", "unknown precision"),
    case("models.siglip2-so400m.batch_size", 0, "zero"),
    case("models.siglip2-so400m.vram_gb", 0, "zero"),
    case("models.siglip2-so400m.files", [], "no file"),
    case("models.siglip2-so400m.files[0].size_bytes", 0, "zero"),
    case("models.siglip2-so400m.files[0].sha256", "ABC", "not a lower-case hex digest"),
    case("models.siglip2-so400m.revision", DELETE, "no revision"),
    case("models.siglip2-so400m.input.resize", "stretch", "unknown resize"),
    case("models.siglip2-so400m.input.mean", [0.5], "one number"),
    case("models.siglip2-so400m.metric", "topiq_nr", "metric on another adapter"),
    case("models.topiq-nr.metric", DELETE, "pyiqa without metric"),
    case("models.siglip2-so400m.output_dim", 0, "zero"),
    case("models.siglip2-so400m.output_dim", DELETE, "embedding adapter without width"),
    case("models.freepik-nsfw.output_dim", 4, "width on a classifier"),
    case("concepts.top_k", 0, "zero"),
    case("concepts.health.min_coherence", 1.5, "above 1"),
    case("concepts.tree.relations", ["friend"], "unknown relation"),
    case("concepts.max_tags", 0, "zero"),
    case("concepts.tree.neighbors", 0, "zero"),
    case("concepts.tree.relations", ["same", "parent", "unrelated"], "parent without child"),
    case("concepts.tree.relations", ["same", "child"], "child without parent"),
    case("concepts.tree.search.method", "annoy", "unknown engine"),
    case("concepts.tree.search.exact_below_concepts", -1, "negative"),
    case("concepts.tree.search.block_rows", 0, "zero"),
    case("concepts.tree.search.index.factory", "", "empty"),
    case("concepts.tree.search.index.nprobe", 0, "zero"),
    case("concepts.tree.search.index.train_rows", 0, "zero"),
    case("concepts.tree.pair_block", 0, "zero"),
    case("concepts.tree.review_batch_pairs", 0, "zero"),
    case("concepts.tree.rejected_reasks", -1, "negative"),
    case("concepts.tree.search", DELETE, "missing block"),
    case("concepts.references.top_m", 0, "zero"),  # T-REFINFO B4
    case("concepts.references.top_m", 1.5, "not an integer"),
    case("concepts.references.ann.neighbors", 0, "zero"),
    case("concepts.references.ann.exact_below_references", -1, "negative"),
    case("concepts.references.ann.index.factory", "", "empty"),
    case("concepts.references.ann.index.nprobe", 0, "zero"),
    case("concepts.references.ann.index.train_rows", 0, "zero"),
    case("concepts.references.ann", DELETE, "missing block"),
    case("dedup.near_dup.sscd_cosine_min", 2.0, "above 1"),
    case("dedup.near_dup.phash_hamming_max", 17, "above the search envelope"),
    case("dedup.near_dup.sscd_cosine_min", 0.5, "below the search envelope"),
    case("dedup.max_cluster_size", 0, "zero"),
    case("dedup.max_cluster_size", 1, "a cap of one merges nothing"),
    case("dedup.medoid_cosine_min", 1.5, "above 1"),
    case("dedup.candidate_search.method", "annoy", "unknown engine"),
    case("dedup.candidate_search.compute", "tpu", "unknown compute"),
    case("dedup.candidate_search.k", 0, "zero"),
    case("dedup.candidate_search.k", 4096, "above the FAISS GPU limit on compute gpu"),
    case("dedup.candidate_search.k", 2048, "k + 1 above the FAISS GPU limit on compute gpu"),
    case("dedup.candidate_search.hash_k", 0, "zero"),
    case("dedup.candidate_search.hash_k", True, "a boolean for a count"),
    case("dedup.candidate_search.exact_below_occurrences", -1, "negative"),
    case("dedup.candidate_search.block_rows", 0, "zero"),
    case("dedup.candidate_search.hash_chunks", 0, "zero"),
    case("dedup.candidate_search.hash_chunks", 145, "more chunks than bits"),
    case("dedup.candidate_search.hash_chunks", 2, "chunks wider than the 64-bit bucket key"),
    case("dedup.candidate_search.index.factory", 3, "number for text"),
    case("dedup.candidate_search.index.nprobe", 0, "zero"),
    case("dedup.candidate_search.index.nprobe", 4096, "above the FAISS GPU limit on compute gpu"),
    case("dedup.candidate_search.index.train_rows", 0, "zero"),
    case("dedup.candidate_search.recall_probe.queries", -1, "negative"),
    case("dedup.candidate_search.recall_probe.seed", 1.5, "float seed"),
    case("dedup.candidate_search.max_resident_gb", 0, "zero"),
    case("dedup.representative_order", ["alphabet"], "unknown order"),
    case("filters.blur.threshold", "high", "text"),
    case("filters.blur.actions.blur", "delete", "unknown action"),
    case("filters.watermark.slight_min", 0.9, "slight above medium"),
    case("filters.watermark.medium_min", 0.1, "medium below slight"),
    case("filters.watermark.medium_min", 0.8, "medium equal to obvious"),
    case("filters.watermark.obvious_min", 0.5, "obvious equal to medium"),
    case("filters.watermark.obvious_min", 1.5, "a cut point above 1"),
    case("filters.watermark.slight_min", -0.1, "a negative cut point"),
    case("filters.watermark.medium_min", "high", "text"),
    case("filters.watermark.actions.watermark_slight", "delete", "unknown action"),
    case("filters.nsfw.uncertain", "maybe", "unknown action"),
    case("filters.nsfw.uncertain", "reject", "a doubtful level is never an automatic reject"),
    # values that make a filter flag every image or nothing, whatever the data
    case("filters.nsfw.level_map", {"neutral": "none", "high": "nsfw_explict"}, "a target that is no target"),
    case("filters.nsfw.level_map", {"neutral": "reject"}, "an action is not a target"),
    case("filters.nsfw.level_map", {"neutral": "fit_from_gt"}, "a sentinel as a target"),
    case("filters.nsfw.level_map", {"a.b": "none"}, "a label that is no plain name"),
    case("filters.nsfw.level_map", {}, "no label"),
    case("filters.nsfw.level_map", ["none"], "a list"),
    case("filters.aspect.flag_above", 0.5, "below 1 flags every image"),
    case("filters.aspect.flag_above", 0, "zero"),
    case("filters.min_side.flag_below", 1, "one pixel flags nothing"),
    case("filters.blur.threshold", 0, "a share of 0 flags nothing"),
    case("filters.blur.threshold", 1, "a share of 1 flags every image"),
    case("filters.compression.threshold", 0, "a share of 0 flags nothing"),
    case("filters.compression.threshold", 1, "a share of 1 flags every image"),
    case("filters.watermark.slight_min", 0, "a cut of 0 flags every scored image"),
    case(
        "dedup.possible_dup_band", {"phash_hamming_max": 3, "sscd_cosine_min": -1}, "cosine -1 is every edge"
    ),
    case(
        "dedup.possible_dup_band", {"phash_hamming_max": 144, "sscd_cosine_min": 0.5}, "as wide as the hash"
    ),
    case("filters.blur.threshold", 1.5, "a fraction above 1"),
    case("filters.compression.threshold", -0.1, "a negative fraction"),
    case("dedup.possible_dup_action", "reject", "one signal is never a reject"),
    case("dedup.crop_copies.enabled", "yes", "a switch is a bool"),
    case("dedup.crop_copies.enabled", 1, "a switch is not a number"),
    case(
        "dedup.crop_copies.band", {"sscd_cosine_min": 0.5, "semantic_cosine_min": 0.5}, "below the envelope"
    ),
    case(
        "dedup.crop_copies.band",
        {"sscd_cosine_min": 0.95, "semantic_cosine_min": 0.5},
        "tighter than near_dup",
    ),
    case(
        "dedup.crop_copies.band",
        {"sscd_cosine_min": -1, "semantic_cosine_min": 0.5},
        "cosine -1 is every pair",
    ),
    case("dedup.crop_copies.band", {"sscd_cosine_min": 0.88, "semantic_cosine_min": 1.5}, "semantic above 1"),
    case("dedup.crop_copies.band", {"sscd_cosine_min": 0.88}, "missing semantic cut"),
    case("dedup.crop_copies.band", {"semantic_cosine_min": 0.5}, "missing SSCD cut"),
    case(
        "dedup.crop_copies.band",
        {"sscd_cosine_min": 0.88, "semantic_cosine_min": 0.5, "x": 1},
        "unknown field",
    ),
    case("dedup.possible_dup_band", {"phash_hamming_max": -1, "sscd_cosine_min": 0.5}, "negative distance"),
    case("dedup.possible_dup_band", {"phash_hamming_max": 3, "sscd_cosine_min": 1.5}, "cosine above 1"),
    case("dedup.possible_dup_band", {"phash_hamming_max": 3}, "missing cosine"),
    case(
        "dedup.possible_dup_band", {"phash_hamming_max": 200, "sscd_cosine_min": 0.5}, "above the hash width"
    ),
    case("filters.min_side.actions.low_quality", "delete", "unknown action"),
    case("filters.aspect.actions", {}, "no action for low_quality"),
    case("router.present_p_min", 1.5, "above 1"),
    case("router.absent_proto_cos_max", 1.5, "cosine above 1"),
    case("router.absent_proto_cos_max", "low", "text cosine"),
    case("router.calibrator.artifact", "a/b.json", "artifact with a separator"),
    case("router.calibrator.artifact", "", "empty artifact"),
    case("router.calibrator.keyword_features", [], "no keyword feature"),
    case("router.candidates.reference_ann", "yes", "text reference_ann"),
    # T-REFFALLBACK (decision 292): the retired indicator and an incomplete reference block
    case("router.calibrator.features", ["z", "has_references"], "retired has_references"),
    case("router.reference", {"features": ["z", "ref_max_z"]}, "reference block without its other keys"),
    case("router.candidates.reference_ann", None, "null reference_ann"),
    case("router.calibrator.features", ["z", "ref_mean_z"], "unknown reference feature"),
    case("ground_truth.scenarios.wrong_folder.reference_images", 0, "0 reference images"),
    case("ground_truth.scenarios.wrong_folder.reference_images", 1.5, "fractional reference images"),
    case("ground_truth.scenarios.wrong_folder.reference_images", True, "bool reference images"),
    case("router.calibrator.keyword_features", ["z", "z"], "duplicate keyword feature"),
    case("router.calibrator.keyword_features", ["color"], "unknown keyword feature"),
    case("vlm.stage.chunk_requests", 0, "zero chunk"),
    case("vlm.stage.chunk_requests", 2.5, "float chunk"),
    case("vlm.stage.chunk_set", DELETE, "missing chunk set (never read as null)"),  # T-VLMFITID
    case("vlm.stage.chunk_set", "12345", "chunk set of digits only"),
    case("vlm.stage.chunk_set", "a/b", "chunk set with a separator"),
    case("vlm.stage.chunk_set", "", "empty chunk set"),
    case("vlm.stage.chunk_set", "a" * 65, "chunk set over 64 characters"),
    case("vlm.stage.chunk_set", 7, "chunk set that is a number"),
    case("fit.vlm_runs", [{"id": "main", "data_root": None}], "run entry without chunk_set"),
    case(
        "fit.vlm_runs",
        [{"id": "main", "data_root": None, "chunk_set": "a/b"}],
        "run chunk set with a separator",
    ),
    case("vlm.stage.calibration_artifact", "a/b.json", "calibration with a separator"),
    case("vlm.stage.calibration_artifact", "", "empty calibration"),
    case("router.absent_p_max", 0.95, "not below present_p_min"),
    case(
        "router.absent_p_max", 0.9, "not below present_p_min"
    ),  # equal bands overlap too (present_p_min is 0.9)
    case("vlm.image_max_side", 0, "zero"),
    case("vlm.image_max_side", -5, "negative"),
    case("vlm.image_max_side", 1.5, "float"),
    case("vlm.image_max_side", "big", "text"),
    case("vlm.budget_calls.main", -1, "negative"),
    case("vlm.budget_calls.main", "unlimited", "unknown word"),
    case("vlm.budget_calls.cloud_gemini", DELETE, "backend without budget"),
    case("vlm.budget_calls.ghost", 3, "budget for no backend"),
    case("vlm.backends.main.provider", "other", "unknown provider"),
    case("vlm.backends.main.timeout_s", 0, "zero"),
    case("vlm.backends.main.dialect", None, "openai_compatible without a dialect"),  # T-012a
    case("vlm.backends.main.dialect", "other_engine", "unknown dialect"),
    case("vlm.backends.cloud_claude.dialect", "vllm", "cloud provider with a dialect"),
    case("vlm.backends.main.structured_max_tokens", 0, "zero"),
    case("vlm.backends.main.logprobs", "maybe", "unknown logprobs value"),  # T-LOGPROBFB
    case("vlm.backends.main.logprobs", DELETE, "missing logprobs value"),  # T-LOGPROBFB
    case(
        "vlm.backends.main.capability_probe", False, "logprobs probe without a capability probe"
    ),  # T-LOGPROBFB
    case("vlm.backends.cloud_claude.logprobs", "probe", "anthropic with logprobs"),  # T-LOGPROBFB
    case("vlm.budget_ledger", "a/b", "ledger folder with a separator"),
    case(
        "vlm.backends.main.retries.retry_429_without_retry_after", "yes", "text instead of a boolean"
    ),  # T-012a fix round 1
    case("vlm.backends.main.retries.max_retry_after_s", -1, "negative"),
    case("vlm.backends.main.retries.jitter", 1.5, "above one"),
    case("vlm.backends.main.retries.jitter", -0.1, "below zero"),
    case("vlm.backends.main.retries.backoff_shape", "quadratic", "unknown shape"),  # T-012b
    case("vlm.backends.main.retries.backoff_shape", None, "null shape"),
    case("vlm.backends.main.admission.max_tries", 0, "zero tries"),
    case("vlm.backends.main.admission.pause_s", 0, "zero pause"),
    case("vlm.backends.main.admission.pause_s", -1, "negative pause"),
    case("vlm.backends.main.admission.pause_s", "fast", "text instead of a number"),
    case("vlm.backends.cloud_claude.thinking_off_wire", None, "anthropic without a thinking off value"),
    case("vlm.backends.cloud_claude.thinking_off_wire", {}, "empty thinking off value"),
    case(  # the ready profile's main backend is the llama_server dialect: its switch is the template key
        "vlm.backends.main.thinking_off_wire", {"reasoning_effort": "none"}, "llama_server with a fragment"
    ),
    case("vlm.backends.cloud_gemini.thinking_off_wire", None, "gemini without a thinking off fragment"),
    case("vlm.backends.cloud_gemini.thinking_off_wire", {}, "empty gemini fragment"),
    case("vlm.budget_ledger", "", "empty ledger folder"),
    case("vlm.backends.main.base_urls", ["not a url"], "bad url"),
    case("vlm.backends.main.base_urls", DELETE, "openai_compatible without url"),
    case("vlm.backends.cloud_claude.api_key_file", None, "cloud without key file"),
    case("vlm.backends.cloud_claude.api_key_file", "../.secrets/k", "dotdot key path"),
    case("vlm.backends.cloud_claude.api_key_file", "keys/k.json", "key path outside .secrets"),
    case("vlm.roles.scorer.backend", "ghost", "unknown backend"),
    case("vlm.roles.scorer.max_tokens", 2, "score_first_token needs 1"),
    case("vlm.roles.scorer.mode", "chat", "unknown mode"),
    case("vlm.roles.scorer.image", None, "score_first_token without image"),
    case("vlm.roles.scorer.output.format", "json_schema", "scorer with structured output"),
    case("vlm.roles.teacher.sampling.top_p", 0, "top_p zero"),
    case("vlm.roles.teacher.output.validate_response", False, "json without validation"),
    case("vlm.roles.teacher.extra", 1, "unknown role key"),
    case("vlm.roles.teacher.image.long_side", 1024, "per-role long side"),
    case("vlm.roles.scorer.sampling", DELETE, "role without sampling"),
    case("review.batch_size", 0, "zero"),
    case("review.cross_family_check_fraction", 2, "above 1"),
    case("review.verdict_schema", "a/b", "path in schema id"),
    case("decision.recall_target", 0, "zero"),
    case("decision.review_budget_fraction", -0.1, "negative"),
    case("export.format", "csv", "unknown format"),
    case("export.extra_columns", ["bogus"], "unknown column"),
    case("export.remove.outcomes", ["maybe"], "unknown outcome"),
    case("apply.mode", "link", "unknown mode"),
    case("apply.remove_mode", "shred", "unknown remove mode"),
    case("apply.workers", 0, "zero"),
    case("apply.chunk_ops", 0, "zero chunk"),
    case("apply.chunk_ops", DELETE, "missing chunk_ops"),
    case("apply.teardown_timeout_s", 0, "zero teardown budget"),
    case("apply.teardown_timeout_s", DELETE, "missing teardown budget"),
    case("apply.spool_unlink_timeout_s", 0, "zero spool unlink budget"),
    case("apply.spool_unlink_timeout_s", DELETE, "missing spool unlink budget"),
    case("apply.journal", "../journal", "dotdot"),
    case("apply.output_root", "dataset/real_dataset/out", "inside the read-only input root"),
    case("ground_truth.seed", -1, "negative"),
    case("ground_truth.scenarios.wrong_folder.images_moved_fraction", 0, "zero"),
    case("ground_truth.scenarios.invented", {"enabled": True}, "unknown scenario"),
    case("ground_truth.split.dev_fraction", 1, "one"),
    case("fit.dup_merge_precision_min", 0, "zero"),
    case("fit.false_flag_budget.possible_dup_band", 1.1, "above one"),  # T-FFBUDGET (decision 298)
    case("fit.false_flag_budget.possible_dup_band", "fit_from_gt", "sentinel not listed"),
    case("fit.false_flag_budget.folder_health", -0.1, "negative"),
    case("fit.false_flag_budget.silver", 1.1, "above one"),  # T-SILVERKEY (decision 313)
    case("fit.false_flag_budget.silver", True, "boolean"),
    case("fit.false_flag_budget.silver", "0.05", "quoted text"),
    case("fit.false_flag_budget.folder_health", True, "boolean"),
    case("fit.false_flag_budget.folder_health", "0.05", "quoted text"),
    case("fit.min_folders_per_class", 0, "zero"),
    case("fit.confirm", "always", "unknown rule"),
    case("fit.report_root", "../outside", "dotdot"),
    case("fit.evidence_root", "/abs/ev", "absolute"),
    case("fit.precision_min.blur", 0, "blur zero"),
    case("fit.precision_min.compression", 1.5, "compression above one"),
    case("fit.precision_min.nsfw_explicit", "high", "not a number"),
    case("fit.precision_min.nsfw_suggestive", DELETE, "missing target"),
    case("fit.precision_min.watermark_slight", 0.95, "slight above medium"),
    case("fit.precision_min.watermark_medium", 0.7, "medium below slight"),
    case("fit.precision_min.watermark_obvious", 0.8, "obvious below medium"),
    case("fit.positive_levels.blur", [], "no level counts"),
    case("fit.positive_levels.compression", ["none"], "none is not a defect level"),
    case("fit.positive_levels.blur", ["severe", "severe"], "repeated level"),
    case("fit.calibration.l2", 0, "l2 zero"),
    case("fit.calibration.max_iter", 0, "zero steps"),
    case("fit.calibration.tolerance", 0, "tolerance zero"),
    case("fit.calibration.cv_folds", 1, "one fold"),
    case("fit.calibration.isotonic_min_per_class", 0, "zero per class"),
    case("fit.calibration.isotonic_min_block_rows", 0, "zero rows per block"),  # T-KWFIX
    case("fit.calibration.isotonic_min_block_rows", 1.5, "fractional rows per block"),
    case("fit.vlm_label_exclusions", DELETE, "missing exclusion block"),  # T-KWREFIT: never defaulted
    case("fit.vlm_label_exclusions.file", "../x", "exclusion table outside the data root"),
    case("fit.vlm_label_exclusions", {"file": None, "kind": "own"}, "exclusion block with another key"),
    case("fit.calibration.reliability_bins", 1, "one bin"),
    case("fit.calibration.bootstrap_resamples", 0, "zero resamples"),
    case("fit.calibration.ece_max", 0, "ece zero"),
    case("fit.calibration.ece_max", 1.5, "ece above one"),
    case("fit.calibration", DELETE, "missing calibration block"),
    case("fit.vlm_precision_min.present", 0, "present zero"),
    case("fit.vlm_precision_min.keyword", "high", "keyword not a number"),
    case("fit.vlm_precision_min", DELETE, "missing precision block"),
    case("fit.nsfw.teacher_levels.high", "review", "review is not a teacher meaning"),
    case("fit.nsfw.teacher_levels.low", "explicit", "unknown target"),
    case("fit.nsfw.teacher_levels", DELETE, "missing mapping"),
    case("ground_truth.silver.max_images", 0, "zero images"),
    case("ground_truth.silver.chunk_images", 0, "zero images per chunk"),
    case("ground_truth.silver.families", {"model-a": 3}, "family name not text"),
    case("ground_truth.silver", DELETE, "missing silver block"),
]


# (path, repr(value)) -> the key the cross-field rule names (it reports once, at the first key of the pair)
REPORTED_AT = {
    # the ordering rule reports at the key that fails to rise above its predecessor
    ("filters.watermark.slight_min", "0.9"): "filters.watermark.medium_min",
    ("filters.watermark.medium_min", "0.8"): "filters.watermark.obvious_min",
    ("fit.precision_min.watermark_slight", "0.95"): "fit.precision_min.watermark_medium",
    # `logprobs: probe` needs the capability probe: the rule reports at the logprobs key (T-LOGPROBFB)
    ("vlm.backends.main.capability_probe", "False"): "vlm.backends.main.logprobs",
}


def blocks_of(params: list[Any]) -> set[str]:
    return {p.values[0].split(".")[0].split("[")[0] for p in params}


def _apply(data: dict[str, Any], path: str, value: Any) -> None:
    if (
        path in GPU_LIMITED
    ):  # the dev example runs the S4 index on the CPU; the FAISS GPU limits bind on gpu only
        set_path(data, "dedup.candidate_search.compute", "gpu")
    if value is DELETE:
        del_path(data, path)
    else:
        set_path(data, path, value)


def _prepare_override(data: dict[str, Any], path: str, value: Any, root: Path) -> None:
    if path == "purpose" and value == "production":
        from test_t_resid_hand_copy import _unfitted_example_values

        original = copy.deepcopy(data)
        _unfitted_example_values(data, read_yaml(root, EXAMPLE))
        set_path(data, "embedding.bakeoff.language.min_probability", None)
        for point in data["fit"].get("operating_points", []):
            for key in point["keys"]:
                set_path(data, key, get_path(original, key))
    if path == "vlm.roles.scorer.mode":
        set_path(
            data, "vlm.roles.scorer.max_tokens", 1
        )  # a structured role holds 1 (T-LOGPROBFB: the limit is the backend's)
        set_path(data, "vlm.roles.scorer.output.format", "json_schema")
    if path == "vlm.roles.teacher.output.format":
        set_path(data, "vlm.roles.teacher.output.schema_id", "teacher_label.v0")
    if path == "embedding.main_model.chosen":
        data["models"][value] = copy.deepcopy(data["models"]["siglip2-so400m"])  # chosen is a registry key
    if path == "model_store.download.hub_endpoint" and str(value).startswith("http://"):
        # the dev example names the user's hub token (decision 480); the plain-http cases are about no token
        set_path(data, "model_store.download.token_key_file", None)
    if path == "export.format":
        pass


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_a_non_default_value_is_accepted_and_reaches_the_config(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    _prepare_override(ready, path, value, root)
    set_path(ready, path, value)
    config = load_data(root, ready)
    got = get_path(thaw(config.values), path)
    assert (got.name if isinstance(got, Sentinel) else got) == value


def test_the_retired_indicator_is_refused_with_the_decision_292_reason(
    root: Path, ready: dict[str, Any]
) -> None:
    """T-REFFALLBACK: a B5 profile that lists `has_references` is told why, not only that the name is unknown."""
    _apply(ready, "router.calibrator.features", ["z", "has_references"])
    text = text_of(problems_of(root, ready))
    assert "'has_references' is retired" in text and "decision 292" in text


@pytest.mark.parametrize(("path", "value"), REFUSALS)
def test_an_invalid_value_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    if path == "storage.scratch.tier" and value == "pvc_rwx":
        pass  # the pvc block is absent from the example: that is the refusal
    _apply(ready, path, value)
    problems = problems_of(root, ready)
    named = REPORTED_AT.get((path, repr(value)), path)  # a cross-field rule may report at the other key
    assert any(
        p.path == named or p.path.startswith((named + ".", named + "[")) or named.startswith(p.path + ".")
        for p in problems
    ), f"no problem names {named}:\n{text_of(problems)}"
    assert all(p.mark is not None and p.mark.file == "profile.yaml" for p in problems if p.code != "cross"), (
        text_of(problems)
    )


def test_the_thinking_off_fragment_follows_the_dialect_of_an_openai_compatible_backend(
    root: Path, ready: dict[str, Any]
) -> None:
    """T-012a fix round 2: the `openai_generic` dialect has no documented switch (the fragment is required), the
    template dialects have one (the fragment is refused), a sentinel dialect decides nothing yet."""
    wire = {"reasoning_effort": "none"}
    for dialect, fragment, ok in [
        ("openai_generic", wire, True),
        ("openai_generic", None, False),
        ("llama_server", None, True),
        ("llama_server", wire, False),
        ("vllm", None, True),
        ("vllm", wire, False),
    ]:
        data = _copy(ready)
        set_path(data, "vlm.backends.main.dialect", dialect)
        set_path(data, "vlm.backends.main.thinking_off_wire", fragment)
        problems = problems_of(root, data)
        assert has_problem(problems, "vlm.backends.main.thinking_off_wire", "cross") is not ok, (
            dialect,
            fragment,
            text_of(problems),
        )
    undecided = _copy(ready)
    set_path(undecided, "vlm.backends.main.dialect", "deploy_required")
    set_path(undecided, "vlm.backends.main.thinking_off_wire", None)
    assert not has_problem(problems_of(root, undecided), "vlm.backends.main.thinking_off_wire", "cross")


@pytest.mark.parametrize(
    ("endpoint", "refused"),
    [
        ("http://mirror.example", True),
        ("http://10.1.2.3:8080", True),
        ("https://mirror.example", False),
        ("http://127.0.0.1:8080", False),
        ("http://localhost", False),
    ],
)
def test_a_token_file_needs_an_https_or_loopback_hub(
    root: Path, ready: dict[str, Any], endpoint: str, refused: bool
) -> None:
    # review F4: the hub token never travels in clear text (cross-field rule download_token_needs_https)
    set_path(ready, "model_store.download.hub_endpoint", endpoint)
    set_path(ready, "model_store.download.token_key_file", ".secrets/hf.token")
    problems = problems_of(root, ready)
    named = [p for p in problems if p.path == "model_store.download.token_key_file"]
    assert bool(named) is refused, text_of(problems)


def test_every_block_has_an_override_and_a_refusal_row() -> None:
    # `pvc`, `fitted` and `aesthetic` are optional blocks with their own tests (test_the_pvc_block_...,
    # tests/fit/test_fit_profile.py, tests/aesthetic: every key's override and refusal, T-AESSCORE)
    blocks = {name for name in PROFILE_SPEC.fields} - {
        "schema_version",
        "status",
        "pvc",
        "fitted",
        "aesthetic",
    }
    assert blocks <= blocks_of(REFUSALS), blocks - blocks_of(REFUSALS)
    assert blocks <= blocks_of(OVERRIDES), blocks - blocks_of(OVERRIDES)


def test_the_pvc_block_is_accepted_exactly_with_the_pvc_tier(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "storage.scratch.tier", "pvc_rwx")
    set_path(ready, "pvc", dict(PVC))
    config = load_data(root, ready)
    assert config["pvc"]["mount_path"] == "/mnt/shared"
    del ready["pvc"]
    assert has_problem(problems_of(root, ready), "storage.scratch.tier", "cross")
    set_path(ready, "storage.scratch.tier", "node_local")
    set_path(ready, "pvc", dict(PVC))
    assert has_problem(problems_of(root, ready), "pvc", "cross")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("access_mode", "ReadWriteSometimes"),
        ("mount_path", ""),
        ("backend_fs", "ext4"),
        ("shared_with", []),
        ("shared_with", ["a", "a"]),
    ],
)
def test_pvc_values_are_validated(root: Path, ready: dict[str, Any], key: str, value: Any) -> None:
    set_path(ready, "storage.scratch.tier", "pvc_rwx")
    set_path(ready, "pvc", {**PVC, key: value})
    assert has_problem(problems_of(root, ready), f"pvc.{key}")


def test_object_backend_needs_a_uri_and_posix_a_path(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "storage.backend", "object")
    assert has_problem(problems_of(root, ready), "storage.data_root", "path")  # `data` is not a URI
    set_path(ready, "storage.data_root", "s3://bucket/prefix")
    assert problems_of(root, ready) == []
    set_path(ready, "storage.data_root", "gs://bucket/prefix")  # scheme not registered
    assert has_problem(problems_of(root, ready), "storage.data_root", "path")
    set_path(ready, "storage.data_root", "s3://")
    assert has_problem(problems_of(root, ready), "storage.data_root", "path")


def test_an_input_root_may_be_an_object_uri_only_with_an_object_backend(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, "input.sources[0].root", "s3://bucket/images")
    assert has_problem(problems_of(root, ready), "input.sources[0].root", "path")
    set_path(ready, "storage.backend", "object")
    set_path(ready, "storage.data_root", "s3://bucket/work")
    assert problems_of(root, ready) == []


def test_an_info_root_is_refused_on_free_style_and_where_it_overlaps(
    root: Path, ready: dict[str, Any]
) -> None:
    """T-REFINFO B2: `info_root` must be a separate folder of a folder-mode source (rule `info_root_disjoint`)."""
    key = "input.sources[0].info_root"
    set_path(ready, key, "elsewhere/info")
    assert problems_of(root, ready) == []
    source_root = get_path(ready, "input.sources[0].root")
    data_root = get_path(ready, "storage.data_root")
    for overlapping in (source_root, f"{source_root}/info", f"{data_root}/info", data_root):
        set_path(ready, key, overlapping)
        assert has_problem(problems_of(root, ready), key, "cross"), overlapping
    set_path(ready, key, "elsewhere/info")
    set_path(ready, "input.sources[0].mode", "free_style")
    assert has_problem(problems_of(root, ready), key, "cross")
    set_path(ready, "input.sources[0].mode", "folder")
    set_path(ready, "storage.backend", "object")
    set_path(ready, "storage.data_root", "s3://bucket/work")
    set_path(ready, "input.sources[0].root", "s3://bucket/images")
    set_path(ready, key, "s3://bucket/images-info")  # a sibling prefix, not a path segment below the root
    assert problems_of(root, ready) == []
    set_path(ready, key, "s3://bucket/images/info")
    assert has_problem(problems_of(root, ready), key, "cross")


def _two_sources(ready: dict[str, Any]) -> list[dict[str, Any]]:
    """The profile's one source plus a second folder-mode source on disjoint places (and no info trees)."""
    first = get_path(ready, "input.sources")[0]
    first.update(root="in/first", info_root=None)
    second = {**first, "id": "second", "root": "in/second", "info_root": None}
    set_path(ready, "input.sources", [first, second])
    return get_path(ready, "input.sources")  # type: ignore[no-any-return]


def _link(target: Path, link: Path) -> None:
    """A symlink, or a junction where the platform refuses symlinks; skip when neither is possible."""
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        # The platform check lets mypy skip `_winapi` on Linux, where the module (and its stub) does not exist.
        if sys.platform == "win32":
            import _winapi

            try:
                _winapi.CreateJunction(str(target), str(link))
                return
            except OSError:
                pass
        pytest.skip("this platform allows neither a symlink nor a junction")


def test_an_info_root_never_overlaps_another_sources_root_or_info_root(
    root: Path, ready: dict[str, Any]
) -> None:
    """QA item (T-REFINFO B2): an info tree inside, around or equal to any source's root (or another info tree) would
    turn its reference images into image rows; refused with both sources and both paths named."""
    first, second = _two_sources(ready)
    first["info_root"], second["info_root"] = "info/first", "info/second"
    assert problems_of(root, ready) == []  # disjoint roots and info roots pass
    key = "input.sources[0].info_root"
    for bad in ("in/second", "in/second/info", "in", "in/second/deeper/info"):
        first["info_root"] = bad
        found = [
            p for p in problems_of(root, ready) if p.path == key and "input.sources[1].root" in p.message
        ]
        assert len(found) == 1, bad  # "in" also holds the first root: that is another message
        problem = found[0]
        assert problem.code == "cross" and "input.sources[1].root (in/second)" in problem.message, bad
        assert f"({bad})" in problem.message and "input.sources[0].info_root" in problem.message
    second["root"], first["info_root"] = "in/second", "info/first"
    first["root"] = "in/first"
    second["info_root"] = "in/first"  # the second source's tree lies on the first source's root
    assert has_problem(problems_of(root, ready), "input.sources[1].info_root", "cross")
    second["info_root"], first["info_root"] = "info/same", "info/same"
    (problem,) = [p for p in problems_of(root, ready) if p.path == key]
    assert "input.sources[1].info_root (info/same)" in problem.message
    second["info_root"] = "info/same/below"
    assert has_problem(problems_of(root, ready), key, "cross")
    second["info_root"] = "info/second"
    first["info_root"] = "info/first"
    free = {**second, "id": "free", "mode": "free_style", "root": "info/first/free", "info_root": None}
    get_path(ready, "input.sources").append(free)  # a free-style source's root counts too
    assert has_problem(problems_of(root, ready), key, "cross")


def test_an_info_root_behind_a_link_is_seen_as_the_other_sources_root(
    root: Path, ready: dict[str, Any]
) -> None:
    first, second = _two_sources(ready)
    _link(root / "in" / "second", root / "elsewhere" / "view")
    first["info_root"] = "elsewhere/view"  # spelled apart, resolves onto the second source's root
    assert has_problem(problems_of(root, ready), "input.sources[0].info_root", "cross")
    first["info_root"] = "info/first"
    assert problems_of(root, ready) == []


def test_a_missing_info_root_names_the_key_and_the_value_to_add(root: Path, ready: dict[str, Any]) -> None:
    """F4 (upgrade hint): an existing profile without the key is told to add `info_root: null`; other keys get no hint."""
    key = "input.sources[0].info_root"
    del_path(ready, key)
    (problem,) = [p for p in problems_of(root, ready) if p.path == key]
    assert problem.code == "missing_key"
    assert "missing key 'info_root'" in problem.message and "add `info_root: null`" in problem.message
    set_path(ready, key, None)
    del_path(ready, "input.sources[0].concept_csv")
    (other,) = [p for p in problems_of(root, ready) if p.code == "missing_key"]
    assert other.message == "missing key 'concept_csv'"


# --- generic walks over the schema ------------------------------------------------------------------------


def _objs(spec: Spec, data: Any, path: str = "") -> Iterator[tuple[str, Obj, dict[str, Any]]]:
    """Every `Obj` of the schema that has a counterpart in `data`, with its key path."""
    if isinstance(spec, Obj) and isinstance(data, dict):
        yield path, spec, data
        for name, sub in spec.fields.items():
            if name in data:
                yield from _objs(sub, data[name], f"{path}.{name}" if path else name)
    elif isinstance(spec, MapOf) and isinstance(data, dict):
        for name, value in data.items():
            yield from _objs(spec.value, value, f"{path}.{name}")
    elif isinstance(spec, ListOf) and isinstance(data, list):
        for i, item in enumerate(data):
            yield from _objs(spec.item, item, f"{path}[{i}]")


def _required_keys(ready: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (path, name)
        for path, obj, data in _objs(PROFILE_SPEC, ready)
        for name in obj.fields
        if name in data and name not in obj.optional
    ]


def test_the_walk_reaches_the_whole_profile(ready: dict[str, Any]) -> None:
    paths = {p for p, _, _ in _objs(PROFILE_SPEC, ready)}
    assert {
        "",
        "vlm.backends.main",
        "vlm.backends.main.model",
        "input.sources[0]",
        "filters.blur.actions",
    } <= paths
    assert len(_required_keys(ready)) > 150


def test_every_required_key_is_refused_when_missing(root: Path, ready: dict[str, Any]) -> None:
    failures = []
    for path, name in _required_keys(ready):
        data = _copy(ready)
        parent = get_path(data, path) if path else data
        del parent[name]
        full = f"{path}.{name}" if path else name
        problems = problems_of(root, data)
        if not has_problem(problems, full, "missing_key"):
            failures.append(full)
    assert not failures, failures


def test_every_map_refuses_an_unknown_key(root: Path, ready: dict[str, Any]) -> None:
    failures = []
    for path, _, _ in _objs(PROFILE_SPEC, ready):
        data = _copy(ready)
        (get_path(data, path) if path else data)["zz_unknown"] = 1
        full = f"{path}.zz_unknown" if path else "zz_unknown"
        if not has_problem(problems_of(root, data), full, "unknown_key"):
            failures.append(full)
    assert not failures, failures


def test_the_removed_tag_separator_is_refused_as_an_unknown_key_that_names_decision_152(
    root: Path, ready: dict[str, Any]
) -> None:
    data = _copy(ready)
    assert "tag_separator" not in data["export"]  # the example no longer carries it
    data["export"]["tag_separator"] = ","
    problems = problems_of(root, data)
    assert has_problem(problems, "export.tag_separator", "unknown_key")
    (message,) = [p.message for p in problems if p.path == "export.tag_separator"]
    assert "decision 152" in message and "removed" in message
    data["export"].pop("tag_separator")
    assert not has_problem(problems_of(root, data), "export.tag_separator")
    # an unknown key that was never a profile key gets the plain message
    data["export"]["zz_unknown"] = 1
    (plain,) = [p.message for p in problems_of(root, data) if p.path == "export.zz_unknown"]
    assert "decision 152" not in plain


def _copy(data: dict[str, Any]) -> dict[str, Any]:
    import copy

    return copy.deepcopy(data)


def test_a_sentinel_is_refused_where_the_key_does_not_list_it(root: Path, ready: dict[str, Any]) -> None:
    for path, sentinel in [
        ("decision.recall_target", "fit_from_gt"),
        ("export.format", "design_required"),
        ("vlm.roles.scorer.mode", "design_required"),
        ("vlm.roles.scorer.backend", "deploy_required"),
        ("vlm.roles.scorer.output.format", "design_required"),
        ("vlm.budget_calls.main", "deploy_required"),
        ("input.folder_mode.keyword_separator", "design_required"),
    ]:
        data = _copy(ready)
        set_path(data, path, sentinel)
        problems = problems_of(root, data)
        assert any(p.path == path and p.code in ("sentinel_not_allowed", "role") for p in problems), (
            path,
            text_of(problems),
        )


def test_a_quoted_sentinel_word_is_text_and_a_plain_one_is_a_sentinel(
    root: Path, ready: dict[str, Any]
) -> None:
    from curation.profile import load_profile

    ready["input"]["folder_mode"]["keyword_separator"] = "design_required"
    file = write_profile(root, ready)
    plain = file.read_text(encoding="utf-8")
    assert "keyword_separator: design_required" in plain  # the dumper leaves the word plain
    assert has_problem(
        problems_of(root, ready), "input.folder_mode.keyword_separator", "sentinel_not_allowed"
    )
    file.write_text(
        plain.replace("keyword_separator: design_required", 'keyword_separator: "design_required"'), "utf-8"
    )
    config = load_profile(file.name, project_root=root)
    assert config["input"]["folder_mode"]["keyword_separator"] == "design_required"
    assert config.sentinels == ()


def test_a_quoted_sentinel_word_is_refused_on_a_role_key_that_lists_sentinels_and_is_text_elsewhere(
    root: Path, ready: dict[str, Any]
) -> None:
    from curation.profile import ProfileError, load_profile

    ready["vlm"]["roles"]["teacher"]["prompt_id"] = "design_required"
    file = write_profile(root, ready)
    file.write_text(
        file.read_text("utf-8").replace("prompt_id: design_required", 'prompt_id: "design_required"'), "utf-8"
    )
    with pytest.raises(ProfileError) as raised:
        load_profile(file.name, project_root=root)
    assert "in any quoting" in str(raised.value)
    ready["vlm"]["roles"]["teacher"]["prompt_id"] = "p_teacher"
    file = write_profile(root, ready)
    assert load_profile(file.name, project_root=root).sentinels == ()


def test_the_dev_example_is_a_valid_overlay_of_the_base_example(root: Path) -> None:
    from curation.profile import load_profile

    config = load_profile(DEV_EXAMPLE, project_root=root)
    assert config["runtime"]["gpus"] == (0,)
    assert config["vlm"]["image_max_side"] == 1024
    assert config["vlm"]["budget_calls"]["main"] == 200
