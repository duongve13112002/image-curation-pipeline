"""Validated experiment configuration; no deployment values are defaulted."""

from __future__ import annotations

import ipaddress
import json
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .dataset_profile import _unique_object
from .flag_fit import FIT_FROM_TUNE
from .manifest import Artifact
from .qjudger import QJudgerSettings
from .qjudger_anthropic import validate_route
from .storage import WRITE_TYPES


def _object(value: Any, keys: set[str], where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError(f"{where} must contain exactly {sorted(keys)}")
    return value


VECTOR_SOURCE_KINDS = frozenset(
    {"pipeline_s2"}
)  # protocol-bound: the one producer besides the experiment's own tower


def check_vector_source(value: Any) -> dict[str, Any]:
    """`embedding.vector_source`: where the vectors came from when the experiment did not embed them itself.

    `{kind: pipeline_s2, settings: {...}}`; `settings` holds the S2 values that change a stored vector (written by
    `pipeline_vectors.vector_source`), so a head fitted on pipeline vectors binds to them and a head fitted on the
    experiment's raw vectors (no `vector_source`) differs from it (decisions 352, 377)."""
    source = _object(value, {"kind", "settings"}, "embedding.vector_source")
    if source["kind"] not in VECTOR_SOURCE_KINDS:
        raise ValueError(f"embedding.vector_source.kind must be one of {sorted(VECTOR_SOURCE_KINDS)}")
    settings = source["settings"]
    if not isinstance(settings, dict) or not settings:
        raise ValueError("embedding.vector_source.settings must be a non-empty object")
    for key, item in settings.items():
        if (
            not isinstance(key, str)
            or not key
            or not isinstance(item, (str, int, float, bool, list))
            or item is None
        ):
            raise ValueError(
                f"embedding.vector_source.settings.{key} must be a string, number, boolean or list"
            )
    return source


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or value in {"pin_required", "deploy_required"}:
        raise ValueError(f"{where} is required")
    return value


def _int(value: Any, where: str, *, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{where} must be an integer >= {minimum}")
    return value


def _number(value: Any, where: str, *, positive: bool) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or (value <= 0 if positive else value < 0):
        raise ValueError(f"{where} must be finite and {'positive' if positive else 'nonnegative'}")
    return float(value)


def _path(root: Path, value: Any, where: str) -> Path:
    text = _text(value, where)
    if "\\" in text or ":" in text or Path(text).is_absolute():
        raise ValueError(f"{where} must be project-relative")
    path = (root / text).resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError(f"{where} escapes the project")
    return path


def _share(value: Any, where: str) -> None:
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1:
        raise ValueError(f"{where} must be a finite number in (0, 1]")


RANK_ONLY_KEYS = frozenset({"rank_only", "evidence_label", "label_source_commit"})


def _rank_only(metrics: dict[str, Any]) -> None:
    """Rank-only evaluation: no cut exists on this scale, so any cut, `flag_fit` block or sentinel is refused."""
    if {"human_low_cut", "flag_cut", "flag_fit"} & set(metrics):
        raise ValueError("metrics.rank_only refuses human_low_cut, flag_cut and flag_fit")
    _object(metrics, set(RANK_ONLY_KEYS), "metrics")
    if metrics["rank_only"] is not True:
        raise ValueError("metrics.rank_only must be true; use two explicit cuts or flag_fit otherwise")
    _text(metrics["evidence_label"], "metrics.evidence_label")
    commit = metrics["label_source_commit"]
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("metrics.label_source_commit must be a lowercase 40-hex commit")


def _metrics(metrics: Any, root: Path, evidence_report: Path) -> None:
    """Validate `metrics`: rank-only with its label, two explicit cuts, or `fit_from_tune` with `flag_fit`."""
    if isinstance(metrics, dict) and "rank_only" in metrics:
        _rank_only(metrics)
        return
    cuts = {"human_low_cut", "flag_cut"}
    fitted = isinstance(metrics, dict) and "flag_fit" in metrics
    metrics = _object(metrics, cuts | {"flag_fit"} if fitted else cuts, "metrics")
    for key in cuts - ({"flag_cut"} if fitted else set()):
        if type(metrics[key]) not in (int, float) or not math.isfinite(metrics[key]):
            raise ValueError(f"metrics.{key} must be fitted and finite")
    if not fitted:
        return
    if metrics["flag_cut"] != FIT_FROM_TUNE:
        raise ValueError(f"metrics.flag_cut must be {FIT_FROM_TUNE!r} when metrics.flag_fit is present")
    block = _object(
        metrics["flag_fit"],
        {"target_recall", "fit_split", "report", "max_flag_rate", "sensitivity_targets"},
        "metrics.flag_fit",
    )
    _share(block["target_recall"], "metrics.flag_fit.target_recall")
    _share(block["max_flag_rate"], "metrics.flag_fit.max_flag_rate")
    if block["fit_split"] not in {"tune"}:  # the test split must never fit a cut it is later scored with
        raise ValueError("metrics.flag_fit.fit_split must be tune")
    extra = block["sensitivity_targets"]
    if not isinstance(extra, list) or len({repr(v) for v in extra}) != len(extra):
        raise ValueError("metrics.flag_fit.sensitivity_targets must be a list without duplicates")
    for value in extra:
        _share(value, "metrics.flag_fit.sensitivity_targets entry")
    report = _path(root, block["report"], "metrics.flag_fit.report")
    if report.parent != root / "evidence" / "aesthetic" or report == evidence_report:
        raise ValueError(
            "metrics.flag_fit.report must be directly under evidence/aesthetic and differ from "
            "paths.evidence_report"
        )
    block["report"] = report


VLM_PROVIDERS = frozenset(
    {"openai_compatible", "anthropic", "gemini"}
)  # protocol-bound: the pipeline's providers
VLM_MODES = frozenset(
    {"generate", "score_first_token", "structured_answer"}
)  # protocol-bound: its role modes
_VLM_KEYS = {
    "provider",
    "mode",
    "endpoint",
    "model",
    "timeout_seconds",
    "concurrency",
    "retries",
    "call_budget",
    "max_tokens",
    "structured_max_tokens",
    "temperature",
    "top_k",
    "seed",
    "thinking",
    "image_max_side",
    "prompt_id",
    "prompt",
    "fallback_prompt",
    "score_key",
    "choice_letters",
    "choice_scores_artifact",
    "work_dir",
    "fit",
    "sample",
    "smoke_items",
    "retry_reserve",
    "rejection_stop_after",
    "time_budget_seconds",
    "swap_items",
    "swap_prompt",
    "swap_fallback_prompt",
}


def _endpoint(value: Any, where: str) -> None:
    endpoint = urlsplit(_text(value, where))
    if (
        endpoint.scheme not in {"http", "https"}
        or not endpoint.netloc
        or endpoint.username
        or endpoint.password
    ):
        raise ValueError(f"{where} is invalid")
    if endpoint.scheme == "http":
        host = endpoint.hostname or ""
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host.lower() == "localhost"
        if not loopback:
            raise ValueError(f"{where} requires HTTPS outside loopback")


def _vlm_section(raw: Any, root: Path, paths: dict[str, Path]) -> None:
    """Validate `vlm` (candidate 4) and resolve its two paths. Every value is a profile value; none is defaulted."""
    section = _object(raw, _VLM_KEYS, "vlm")
    if section["provider"] not in VLM_PROVIDERS:
        raise ValueError("vlm.provider is unsupported")
    if section["mode"] not in VLM_MODES:
        raise ValueError("vlm.mode is unsupported")
    if section["provider"] == "openai_compatible":
        _endpoint(section["endpoint"], "vlm.endpoint")
    elif section["endpoint"] is not None:
        raise ValueError("vlm.endpoint must be null for a cloud provider (the adapter owns its endpoint)")
    for key in ("model", "prompt_id", "prompt", "fallback_prompt", "score_key", "swap_prompt"):
        _text(section[key], f"vlm.{key}")
    _text(section["swap_fallback_prompt"], "vlm.swap_fallback_prompt")
    for key in ("concurrency", "call_budget", "max_tokens", "structured_max_tokens", "rejection_stop_after"):
        _int(section[key], f"vlm.{key}", minimum=1)
    _int(section["retries"], "vlm.retries", minimum=0)
    _number(section["timeout_seconds"], "vlm.timeout_seconds", positive=True)
    _number(section["time_budget_seconds"], "vlm.time_budget_seconds", positive=True)
    # a null sampling value means the provider takes no such field (the pipeline role holds null too)
    if section["temperature"] is not None:
        _number(section["temperature"], "vlm.temperature", positive=False)
    if section["top_k"] is not None:
        _int(section["top_k"], "vlm.top_k", minimum=1)
    if section["seed"] is not None:
        _int(section["seed"], "vlm.seed", minimum=0)
    if type(section["thinking"]) is not bool:
        raise ValueError("vlm.thinking must be boolean")
    if section["thinking"]:
        raise ValueError("vlm.thinking must be disabled for judge scoring")
    if section["image_max_side"] is not None:
        _int(section["image_max_side"], "vlm.image_max_side", minimum=1)
    letters = section["choice_letters"]
    if (
        not isinstance(letters, list)
        or len(letters) < 2
        or any(not isinstance(x, str) or not x or x != x.strip() for x in letters)
        or len(set(letters)) != len(letters)
    ):
        raise ValueError("vlm.choice_letters must be at least two unique, unpadded, ordered letters")
    for key in ("choice_scores_artifact", "work_dir"):
        section[key] = _path(root, section[key], f"vlm.{key}")
        if not section[key].is_relative_to(paths["state"]) or section[key] == paths["state"]:
            raise ValueError(f"vlm.{key} must be under paths.state")
    work, artifact = section["work_dir"], section["choice_scores_artifact"]
    if artifact == work or artifact.is_relative_to(work) or work.is_relative_to(artifact):
        raise ValueError("vlm.choice_scores_artifact and vlm.work_dir must be distinct and not nested")
    fit = _object(section["fit"], {"lambda_grid", "min_items"}, "vlm.fit")
    grid = fit["lambda_grid"]
    if (
        not isinstance(grid, list)
        or not grid
        or any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in grid)
        or any(b <= a for a, b in zip(grid, grid[1:], strict=False))
    ):
        raise ValueError(
            "vlm.fit.lambda_grid must be a nonempty, strictly increasing list of positive numbers"
        )
    _int(fit["min_items"], "vlm.fit.min_items", minimum=len(letters))
    sample = _object(
        section["sample"], {"fit_items", "tune_items", "test_items", "seed", "strata"}, "vlm.sample"
    )
    for key in ("fit_items", "tune_items", "test_items", "strata"):
        _int(sample[key], f"vlm.sample.{key}", minimum=1)
    _int(sample["seed"], "vlm.sample.seed", minimum=0)
    if sample["fit_items"] < fit["min_items"] or sample["tune_items"] < fit["min_items"]:
        raise ValueError("vlm.sample fit_items and tune_items must reach vlm.fit.min_items")
    _int(section["smoke_items"], "vlm.smoke_items", minimum=1)
    _int(section["retry_reserve"], "vlm.retry_reserve", minimum=0)
    _int(section["swap_items"], "vlm.swap_items", minimum=0)
    if section["smoke_items"] > sample["fit_items"] or section["swap_items"] > sample["test_items"]:
        raise ValueError("vlm.smoke_items and vlm.swap_items must fit inside their samples")
    planned = (
        sample["fit_items"]
        + sample["tune_items"]
        + sample["test_items"]
        + section["smoke_items"]
        + section["swap_items"]
        + section["retry_reserve"]
    )
    if planned > section["call_budget"]:
        raise ValueError("vlm sample, smoke, swap and retry reserve exceed vlm.call_budget")


def load_profile(path: Path, project_root: Path) -> dict[str, Any]:
    """Validate a complete declarative profile before a run; return resolved paths."""
    root = project_root.resolve(strict=True)
    profile_path = path.resolve(strict=True)
    if not profile_path.is_relative_to(root):
        raise ValueError("profile escapes project root")
    with profile_path.open(encoding="utf-8") as stream:
        data = json.load(stream, object_pairs_hook=_unique_object)
    data = _object(
        data,
        {
            "paths",
            "download",
            "head",
            "runtime",
            "embedding",
            "scoring",
            "vlm",
            "qjudger",
            "metrics",
            "artifacts",
            "models",
        },
        "profile",
    )
    paths = _object(
        data["paths"],
        {
            "images",
            "models",
            "cache",
            "state",
            "download_ledger",
            "embedding_table",
            "head_artifact",
            "score_table",
            "evidence_report",
            "dataset_table",
            "embedding_shards",
            "score_shards",
        },
        "paths",
    )
    for key in paths:
        paths[key] = _path(root, paths[key], f"paths.{key}")
    if not all(
        paths[key].is_relative_to(paths["state"])
        for key in (
            "embedding_table",
            "head_artifact",
            "score_table",
            "dataset_table",
            "embedding_shards",
            "score_shards",
        )
    ):
        raise ValueError("embedding and head paths must be under paths.state")
    if paths["evidence_report"].parent != root / "evidence" / "aesthetic":
        raise ValueError("evidence report must be directly under evidence/aesthetic")
    stage_paths = [
        paths[key]
        for key in (
            "dataset_table",
            "embedding_table",
            "head_artifact",
            "score_table",
            "embedding_shards",
            "score_shards",
        )
    ]
    if len(set(stage_paths)) != len(stage_paths):
        raise ValueError("experiment stage paths must be distinct")
    for shard_dir in (paths["embedding_shards"], paths["score_shards"]):
        if any(path != shard_dir and path.is_relative_to(shard_dir) for path in stage_paths):
            raise ValueError("stage paths must not be nested inside shard directories")
    download = _object(
        data["download"],
        {"budget_bytes", "extract_budget_bytes", "workers", "timeout_seconds", "chunk_bytes", "retries"},
        "download",
    )
    for key in ("budget_bytes", "extract_budget_bytes", "workers", "chunk_bytes"):
        _int(download[key], f"download.{key}", minimum=1)
    _int(download["retries"], "download.retries", minimum=0)
    _number(download["timeout_seconds"], "download.timeout_seconds", positive=True)
    if download["budget_bytes"] > 20_000_000_000:
        raise ValueError("download budget exceeds the authorized 20 GB")
    head = _object(data["head"], {"seed", "epochs", "learning_rate", "batch_size"}, "head")
    for key in ("epochs", "batch_size"):
        _int(head[key], f"head.{key}", minimum=1)
    _int(head["seed"], "head.seed", minimum=0)
    _number(head["learning_rate"], "head.learning_rate", positive=True)
    runtime = _object(
        data["runtime"],
        {
            "device",
            "precision",
            "batch_size",
            "decode_workers",
            "shard_size",
            "vram_budget_bytes",
            "max_image_pixels",
        },
        "runtime",
    )
    device = _text(runtime["device"], "runtime.device")
    if not re.fullmatch(r"(?:cpu|cuda(?::[0-9]+)?)", device):
        raise ValueError("runtime.device is unsupported")
    if not isinstance(runtime["precision"], str) or runtime["precision"] not in {
        "float32",
        "float16",
        "bfloat16",
    }:
        raise ValueError("runtime.precision is unsupported")
    for key in ("batch_size", "decode_workers", "shard_size", "vram_budget_bytes", "max_image_pixels"):
        _int(runtime[key], f"runtime.{key}", minimum=1)
    embedding_keys = {"tower_kind", "artifact_ids", "storage_dtype"}
    if isinstance(data["embedding"], dict) and "vector_source" in data["embedding"]:
        embedding_keys = embedding_keys | {"vector_source"}  # optional: vectors made by the pipeline's own S2
    embedding = _object(data["embedding"], embedding_keys, "embedding")
    if "vector_source" in embedding:
        check_vector_source(embedding["vector_source"])
    if embedding["tower_kind"] not in {"clip", "siglip"}:
        raise ValueError("embedding.tower_kind must be clip or siglip")
    if not isinstance(embedding["storage_dtype"], str) or embedding["storage_dtype"] not in WRITE_TYPES:
        raise ValueError(f"embedding.storage_dtype must be one of {sorted(WRITE_TYPES)}")
    scoring = _object(
        data["scoring"],
        {
            "candidate",
            "embedding_table_sha256",
            "head_artifact_id",
            "leak",
            "leak_source",
            "pipeline_profile",
            "pipeline_role",
            "run_id",
        },
        "scoring",
    )
    if type(scoring["candidate"]) is not int or scoring["candidate"] not in {1, 2, 3, 4, 5}:
        raise ValueError("scoring.candidate must be one of the five candidates")
    table_digest = scoring["embedding_table_sha256"]
    if table_digest is not None and (
        not isinstance(table_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", table_digest)
    ):
        raise ValueError("scoring.embedding_table_sha256 must be null or a lowercase SHA-256")
    if table_digest is not None and scoring["candidate"] not in {1, 2, 3}:
        raise ValueError("scoring.embedding_table_sha256 must be null for a candidate without embeddings")
    if scoring["leak"] not in {"yes", "no", "unknown"}:
        raise ValueError("scoring.leak is invalid")
    for key in ("leak_source", "pipeline_role", "run_id"):
        _text(scoring[key], f"scoring.{key}")
    scoring["pipeline_profile"] = _path(root, scoring["pipeline_profile"], "scoring.pipeline_profile")
    common = {
        "endpoint",
        "model",
        "timeout_seconds",
        "concurrency",
        "retries",
        "call_budget",
        "max_tokens",
        "temperature",
        "top_k",
        "seed",
        "thinking",
    }
    _vlm_section(data["vlm"], root, paths)
    for name in ("qjudger",):
        extra = {
            "provider",
            "pilot_items",
            "pilot_repeats",
            "prompt_source",
            "fixed_prompt",
            "score_fail",
            "score_pass",
            "score_excel",
            "top_p",
            "repetition_penalty",
            "image_mode",
            "image_max_side",
            "image_format",
            "jpeg_quality",
            "prompt_data",
            "prompt_sha256",
            "key_file",
            "backoff_seconds",
            "ledger",
            "sampling_fields",
            "extra_headers",
            "thinking_off_wire",
        }
        section = _object(data[name], common | extra, name)
        _endpoint(section["endpoint"], f"{name}.endpoint")
        _text(section["model"], f"{name}.model")
        validate_route(
            section
        )  # provider, sampling_fields, headers, thinking fragment, cloud endpoint (F3, F4, F9, F10)
        listed = set(section["sampling_fields"])
        for key in ("concurrency", "call_budget", "max_tokens"):
            _int(section[key], f"{name}.{key}", minimum=1)
        _int(section["retries"], f"{name}.retries", minimum=0)
        if "top_k" in listed:
            _int(section["top_k"], f"{name}.top_k", minimum=1)
        if "seed" in listed:
            _int(section["seed"], f"{name}.seed", minimum=0)
        _number(section["timeout_seconds"], f"{name}.timeout_seconds", positive=True)
        if "temperature" in listed:
            _number(section["temperature"], f"{name}.temperature", positive=False)
        if type(section["thinking"]) is not bool:
            raise ValueError(f"{name}.thinking must be boolean")
        if section["thinking"]:
            raise ValueError(f"{name}.thinking must be disabled for judge scoring")
        if name == "qjudger":
            for key in ("pilot_items", "pilot_repeats"):
                _int(section[key], f"qjudger.{key}", minimum=2)
            if section["pilot_items"] * section["pilot_repeats"] > section["call_budget"]:
                raise ValueError("judge pilot exceeds call budget")
            key_file = _text(section["key_file"], "qjudger.key_file")
            if (
                not key_file.startswith(".secrets/")
                or any(part in {"", ".", ".."} for part in key_file.split("/"))
                or "\\" in key_file
                or ":" in key_file
            ):
                raise ValueError("qjudger.key_file must be under .secrets/")
            _number(section["backoff_seconds"], "qjudger.backoff_seconds", positive=True)
            section["ledger"] = _path(root, section["ledger"], "qjudger.ledger")
            if not section["ledger"].is_relative_to(paths["state"]):
                raise ValueError("qjudger.ledger must be under paths.state")
            if "top_p" in listed:
                _number(section["top_p"], "qjudger.top_p", positive=True)
                if section["top_p"] > 1:
                    raise ValueError("qjudger.top_p must be at most one")
            if "repetition_penalty" in listed:
                _number(section["repetition_penalty"], "qjudger.repetition_penalty", positive=True)
            if section["image_mode"] not in {"upstream_square_1024", "keep_ratio_max_side"}:
                raise ValueError("unsupported Q-Judger image mode")
            _int(section["image_max_side"], "qjudger.image_max_side", minimum=1)
            if section["image_format"] not in {"png", "jpeg"}:
                raise ValueError("unsupported Q-Judger image format")
            quality = _int(section["jpeg_quality"], "qjudger.jpeg_quality", minimum=1)
            if quality > 100:
                raise ValueError("qjudger.jpeg_quality must not exceed 100")
            section["prompt_data"] = _path(root, section["prompt_data"], "qjudger.prompt_data")
            digest = section["prompt_sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("qjudger.prompt_sha256 must be a lowercase SHA-256")
            QJudgerSettings(
                *(
                    section[key]
                    for key in ("prompt_source", "fixed_prompt", "score_fail", "score_pass", "score_excel")
                )
            )
    _metrics(data["metrics"], root, paths["evidence_report"])
    artifacts = data["artifacts"]
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("artifact manifest is required")
    names: set[tuple[str, str]] = set()
    destinations: set[Path] = set()
    for item in artifacts:
        item = _object(
            item,
            {"id", "revision", "filename", "size", "sha256", "url", "category", "path"},
            "artifact",
        )
        _text(item["id"], "artifact.id")
        if item["category"] not in {"dataset", "model"}:
            raise ValueError("artifact category must be dataset or model")
        Artifact(item["url"], item["revision"], item["filename"], item["size"], item["sha256"])
        destination = _path(root, item["path"], "artifact.path")
        allowed = paths["models"] if item["category"] == "model" else (root / "data" / "datasets").resolve()
        if not destination.is_relative_to(allowed):
            raise ValueError("artifact path is outside its configured storage root")
        if destination.name != item["filename"] or destination in destinations:
            raise ValueError("artifact path must have its filename and a unique destination")
        item["path"] = destination
        destinations.add(destination)
        identity = (item["category"], item["id"])
        if identity in names:
            raise ValueError("duplicate artifact destination")
        names.add(identity)
    models = _object(data["models"], {"siglip2", "laion", "v25"}, "models")
    ids = embedding["artifact_ids"]
    if (
        not isinstance(ids, list)
        or not ids
        or any(not isinstance(item, str) or ("model", item) not in names for item in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("embedding.artifact_ids must identify unique pinned model files")
    head_id = scoring["head_artifact_id"]
    if scoring["candidate"] in {2, 3}:
        if not isinstance(head_id, str) or ("model", head_id) not in names:
            raise ValueError("scoring.head_artifact_id must identify a pinned head")
        if head_id in ids:
            raise ValueError("the head artifact must be distinct from tower artifacts")
    elif head_id is not None:
        raise ValueError("scoring.head_artifact_id must be null for this candidate")
    for name, artifact_ids in models.items():
        if (
            not isinstance(artifact_ids, list)
            or not artifact_ids
            or any(
                not isinstance(artifact_id, str) or ("model", artifact_id) not in names
                for artifact_id in artifact_ids
            )
        ):
            raise ValueError(f"models.{name} needs pinned model artifact IDs")
        if len(set(artifact_ids)) != len(artifact_ids):
            raise ValueError(f"models.{name} has duplicate artifacts")
    candidate = scoring["candidate"]
    if candidate in {1, 2, 3}:
        model_key = {1: "siglip2", 2: "laion", 3: "v25"}[candidate]
        expected_ids = set(ids) | ({head_id} if head_id is not None else set())
        if expected_ids != set(models[model_key]):
            raise ValueError("candidate tower and head bindings must match its model artifact list")
        if embedding["tower_kind"] != ("clip" if candidate == 2 else "siglip"):
            raise ValueError("candidate and tower kind are incompatible")
    return data
