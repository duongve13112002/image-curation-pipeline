"""Every configurable profile field changes the approved profile hash when overridden."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from experiments.aesthetic.check_profile import check_profile
from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.test_profile import _ready_profile


def _expanded_profile() -> dict[str, Any]:
    data = _ready_profile()
    for name in ("siglip2", "laion", "v25"):
        original = next(row for row in data["artifacts"] if row["id"] == name)
        extra = dict(original, id=f"{name}-extra", path=f"models/aesthetic/{name}-extra/x.bin")
        data["artifacts"].append(extra)
        data["models"][name].append(extra["id"])
    data["embedding"]["artifact_ids"] = list(data["models"]["siglip2"])
    data["artifacts"].append(
        {
            "id": "dataset-extra",
            "category": "dataset",
            "path": "data/datasets/demo/x.bin",
            "revision": "a" * 40,
            "filename": "x.bin",
            "size": 8,
            "sha256": "b" * 64,
            "url": "https://example.org/data",
        }
    )
    return data


OVERRIDES: dict[str, dict[str, Any]] = {
    "paths": {
        "images": "data/datasets/other/images",
        "models": "models/alternate",
        "cache": ".cache/alternate",
        "state": "data/aesthetic/other",
        "download_ledger": "data/datasets/alternate-ledger.json",
        "embedding_table": "data/aesthetic/state/alternate-emb.parquet",
        "head_artifact": "data/aesthetic/state/alternate-head.parquet",
        "score_table": "data/aesthetic/state/alternate-score.parquet",
        "evidence_report": "evidence/aesthetic/alternate.json",
        "dataset_table": "data/aesthetic/state/alternate-dataset.parquet",
        "embedding_shards": "data/aesthetic/state/alternate-emb-shards",
        "score_shards": "data/aesthetic/state/alternate-score-shards",
    },
    "download": {
        "budget_bytes": 19_000_000_000,
        "extract_budget_bytes": 39_000_000_000,
        "workers": 3,
        "timeout_seconds": 61,
        "chunk_bytes": 8192,
        "retries": 3,
    },
    "head": {"seed": 43, "epochs": 21, "learning_rate": 0.002, "batch_size": 33},
    "runtime": {
        "device": "cpu",
        "precision": "bfloat16",
        "batch_size": 9,
        "decode_workers": 3,
        "shard_size": 129,
        "vram_budget_bytes": 3_000_000_000,
        "max_image_pixels": 49_000_000,
    },
    "embedding": {
        "tower_kind": "clip",
        "artifact_ids": ["siglip2-extra", "siglip2"],
        "storage_dtype": "float32",
    },
    "scoring": {
        "candidate": 5,
        "embedding_table_sha256": "c" * 64,
        "head_artifact_id": "laion-extra",
        "leak": "yes",
        "leak_source": "alternate",
        "pipeline_profile": "configs/curation.dev.example.yaml",
        "pipeline_role": "alternate",
        "run_id": "alternate",
    },
    "vlm": {
        "provider": "gemini",
        "mode": "structured_answer",
        "endpoint": "http://localhost:4321/v1",
        "model": "alternate",
        "prompt_id": "alternate",
        "prompt": "alternate",
        "timeout_seconds": 121,
        "concurrency": 2,
        "retries": 2,
        "call_budget": 999,
        "max_tokens": 129,
        "structured_max_tokens": 129,
        "temperature": 0.2,
        "top_k": 2,
        "seed": 43,
        "image_max_side": 512,
        "score_key": "alternate",
        "fallback_prompt": "alternate",
        "choice_letters": ["A", "B", "C"],
        "choice_scores_artifact": "data/aesthetic/state/alternate-choice-scores.parquet",
        "work_dir": "data/aesthetic/state/alternate-vlm-work",
        "fit": {"lambda_grid": [0.5, 5.0], "min_items": 31},
        "sample": {"fit_items": 141, "tune_items": 61, "test_items": 151, "seed": 43, "strata": 5},
        "smoke_items": 6,
        "retry_reserve": 21,
        "rejection_stop_after": 6,
        "time_budget_seconds": 99.0,
        "swap_items": 51,
        "swap_prompt": "alternate",
        "swap_fallback_prompt": "alternate",
    },
    "qjudger": {
        "provider": "anthropic",
        "sampling_fields": ["seed", "top_p", "top_k", "temperature", "repetition_penalty"],
        "extra_headers": {"anthropic-version": "2026-10-21"},
        "thinking_off_wire": {"thinking": {"type": "disabled"}},
        "pilot_items": 9,
        "pilot_repeats": 3,
        "endpoint": "http://localhost:4321/v1",
        "model": "alternate",
        "timeout_seconds": 121,
        "concurrency": 2,
        "retries": 2,
        "backoff_seconds": 2.0,
        "call_budget": 999,
        "ledger": "data/aesthetic/state/alternate-ledger.json",
        "key_file": ".secrets/alternate.key",
        "max_tokens": 4095,
        "temperature": 0.2,
        "top_k": 2,
        "top_p": 0.9,
        "repetition_penalty": 1.1,
        "seed": 43,
        "prompt_source": "fixed",
        "fixed_prompt": "alternate",
        "image_mode": "keep_ratio_max_side",
        "image_max_side": 512,
        "image_format": "jpeg",
        "jpeg_quality": 80,
        "prompt_data": "experiments/aesthetic/alternate.json",
        "prompt_sha256": "f" * 64,
        "score_fail": 1,
        "score_pass": 61,
        "score_excel": 99,
    },
    "metrics": {"human_low_cut": 2.5, "flag_cut": 3.5},
    "models": {
        "siglip2": ["siglip2-extra", "siglip2"],
        "laion": ["laion-extra", "laion"],
        "v25": ["v25-extra", "v25"],
    },
    "artifacts": {
        "id": "dataset-alternate",
        "revision": "c" * 40,
        "filename": "alternate.bin",
        "size": 9,
        "sha256": "d" * 64,
        "url": "https://example.org/alternate",
        "category": "model",
        "path": "data/datasets/alternate/x.bin",
    },
}


def _apply_override(data: dict[str, Any], section: str, key: str, value: Any) -> None:
    if section == "artifacts":
        row = data["artifacts"][-1]
        row[key] = value
        if key == "filename":
            row["path"] = "data/datasets/demo/" + value
        elif key == "category":
            row["path"] = "models/aesthetic/dataset-extra/x.bin"
    else:
        data[section][key] = copy.deepcopy(value)
    if (section, key) == ("vlm", "provider"):
        data["vlm"]["endpoint"] = None  # a cloud provider owns its endpoint
    if section == "qjudger" and key in {"provider", "extra_headers", "thinking_off_wire"}:
        # The cloud-only fields are valid only together with the cloud provider (T-QJCLOUD): switch the whole route.
        route = data["qjudger"]
        route.update(
            provider="anthropic",
            sampling_fields=[],
            temperature=None,
            top_k=None,
            top_p=None,
            repetition_penalty=None,
            seed=None,
            endpoint="http://localhost:4321",
        )
        if key != "extra_headers":
            route["extra_headers"] = {"anthropic-version": "2026-10-21"}
        if key != "thinking_off_wire":
            route["thinking_off_wire"] = {"thinking": {"type": "disabled"}}
    if (section, key) == ("paths", "models"):
        for row in data["artifacts"]:
            if row["category"] == "model":
                row["path"] = row["path"].replace("models/aesthetic/", "models/alternate/")
    if (section, key) == ("paths", "state"):
        for name in (
            "embedding_table",
            "head_artifact",
            "score_table",
            "dataset_table",
            "embedding_shards",
            "score_shards",
        ):
            data["paths"][name] = data["paths"][name].replace("data/aesthetic/state/", value + "/")
        data["qjudger"]["ledger"] = value + "/qjudger-calls.json"
        for name in ("choice_scores_artifact", "work_dir"):
            data["vlm"][name] = data["vlm"][name].replace("data/aesthetic/state/", value + "/")
    if (section, key) in {("embedding", "artifact_ids"), ("models", "siglip2")}:
        data["embedding"]["artifact_ids"] = ["siglip2-extra", "siglip2"]
        data["models"]["siglip2"] = ["siglip2-extra", "siglip2"]
    if (section, key) in {
        ("embedding", "tower_kind"),
        ("scoring", "head_artifact_id"),
        ("scoring", "embedding_table_sha256"),
    }:
        data["scoring"].update(candidate=2, head_artifact_id="laion-extra")
        data["embedding"].update(tower_kind="clip", artifact_ids=["laion"])


def test_override_matrix_covers_all_profile_fields() -> None:
    data = _expanded_profile()
    assert set(OVERRIDES) == set(data)
    for section, cases in OVERRIDES.items():
        actual = set(data[section][-1] if section == "artifacts" else data[section])
        if section in {"vlm", "qjudger"}:
            # R-006 requires verifier thinking off; True is refused rather than a valid override.
            actual.remove("thinking")
        assert set(cases) == actual


@pytest.mark.parametrize(
    "section,key,value",
    [(section, key, value) for section, entries in OVERRIDES.items() for key, value in entries.items()],
)
def test_each_profile_override_changes_approved_hash(
    tmp_path: Path, section: str, key: str, value: Any
) -> None:
    path = tmp_path / "profile.json"
    baseline = _expanded_profile()
    path.write_text(json.dumps(baseline, sort_keys=True), encoding="utf-8")
    old = hashlib.sha256(path.read_bytes()).hexdigest()
    assert check_profile(path, tmp_path, old) == old
    changed = copy.deepcopy(baseline)
    _apply_override(changed, section, key, value)
    path.write_text(json.dumps(changed, sort_keys=True), encoding="utf-8")
    new = hashlib.sha256(path.read_bytes()).hexdigest()
    assert new != old
    with pytest.raises(ValueError, match="SHA-256"):
        check_profile(path, tmp_path, old)
    assert check_profile(path, tmp_path, new) == new


@pytest.mark.parametrize(
    "section",
    [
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
    ],
)
def test_each_top_level_profile_section_is_required(tmp_path: Path, section: str) -> None:
    data = _expanded_profile()
    del data[section]
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path, tmp_path)


def test_removed_unread_fields_are_refused(tmp_path: Path) -> None:
    """`purpose` and `artifacts.repository` were read by no stage and were removed (exact-key schema)."""
    path = tmp_path / "profile.json"
    data = _expanded_profile()
    data["purpose"] = "aesthetic_dev_experiment"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="profile must contain exactly"):
        load_profile(path, tmp_path)
    data = _expanded_profile()
    data["artifacts"][0]["repository"] = "owner/repo"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="artifact must contain exactly"):
        load_profile(path, tmp_path)
