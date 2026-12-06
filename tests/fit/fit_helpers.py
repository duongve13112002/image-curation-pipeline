"""Helpers of the fit tests (test-only code): explicit profile values, synthetic answer-key and stage rows, a posix store.

Every value is a test value, not a recommendation. The rows are labelled doubles of the committed tables of S0/S1
(`files`), S3 (`concepts`, `concept_scores`) and S4 (the audit export): no stage ran, no model was called.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from curation.fit import FitSettings
from curation.storage import Storage, StorageSettings


def fit_values(**overrides: Any) -> dict[str, Any]:
    """The blocks `FitSettings.from_values` reads; `overrides` maps dotted keys to values."""
    values: dict[str, Any] = {
        "runtime": {"teardown_timeout_s": 5, "cpu_workers": 2},
        "decision": {"recall_target": 0.9, "review_budget_fraction": 0.2},
        "ground_truth": {"intervals": {"method": "wilson", "confidence": 0.95}, "min_items_per_class": 5},
        "fit": {
            "timeout_s": 60,
            "dup_merge_precision_min": 0.9,
            # T-FFBUDGET: the fits' own budgets, at the value the old shared `review_budget_fraction` had here
            "false_flag_budget": {"possible_dup_band": 0.2, "folder_health": 0.2},
            "min_folders_per_class": 2,
            "confirm": "point_estimate",
            "report_root": "runs/fit",
            "evidence_root": "evidence/fit",
        },
        "filters": {
            "min_side": {"enabled": True, "start": 256},
            "aspect": {"enabled": True, "start": 3.0},
            "file_bytes": {"enabled": True, "start": 5120},
        },
        "dedup": {"near_dup": {"start": {"phash_hamming_max": 16, "sscd_cosine_min": 0.5}}},
    }
    for dotted, value in overrides.items():
        cur: Any = values
        *parents, leaf = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[leaf] = value
    return values


def fit_settings(**overrides: Any) -> FitSettings:
    return FitSettings.from_values(fit_values(**overrides))


def fit_minus(values: dict[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    *parents, leaf = dotted.split(".")
    for part in parents:
        cur = cur[part]
    del cur[leaf]
    return out


def fit_set(values: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    *parents, leaf = dotted.split(".")
    for part in parents:
        cur = cur[part]
    cur[leaf] = value
    return out


# ---- rows -----------------------------------------------------------------------------------------------------
def fit_label(
    scenario: str,
    rel: str,
    *,
    split: str = "dev",
    tier: str = "gold",
    annotator: str = "user",
    certainty: str = "gold_exact",
    outcome: str | None = "keep",
    mixed: bool = False,
    near_group: str | None = None,
    strategy: str = "keyword_components",
    split_group: str | None = None,
) -> dict[str, Any]:
    """A `labels_gt` row with the columns the fit reads (`split_group` only when given: older builds wrote none)."""
    row: dict[str, Any] = {
        "occurrence_id": {"source_id": scenario, "relative_path": rel},
        "label_certainty": certainty,
        "expected_outcome": outcome,
        "tier": tier,
        "annotator": annotator,
        "split": split,
        "mixed_folder": mixed,
        "near_dup_group": near_group,
        "split_strategy": strategy,
    }
    if split_group is not None:
        row["split_group"] = split_group
    return row


def fit_file(
    scenario: str,
    rel: str,
    *,
    folder: str = "f",
    content: str | None = None,
    status: str = "ok",
    width: int | None = 512,
    height: int | None = 512,
    size: int | None = 10000,
) -> dict[str, Any]:
    """An S0 `files` row with the columns the fit reads."""
    return {
        "source_id": scenario,
        "relative_path": rel,
        "folder": folder,
        "content_id": content if content is not None else f"c-{scenario}-{rel}",
        "status": status,
        "width": width,
        "height": height,
        "size_bytes": size,
    }


def fit_audit(a: str, b: str, dist: int, cos: float) -> dict[str, Any]:
    return {"a_content_id": a, "b_content_id": b, "phash_dist": dist, "sscd_cos": cos}


# ---- store ----------------------------------------------------------------------------------------------------
def fit_storage_values(root: Path) -> dict[str, Any]:
    return {
        "data_root": str(root / "data"),
        "backend": "posix",
        "capabilities": "probed_at_start",
        "map_timeout_s": 30,
        "claim_lease_s": 3600,
        "posix": {  # item 8 values; filesystems: the example profiles' list (decision 713)
            "replace_retries": {"max": 6, "backoff_s": 0.02},
            "filesystems": ["ntfs", "ext4", "tmpfs", "xfs", "btrfs"],
        },
        "scratch": {
            "tier": "node_local",
            "path": str(root / "scratch"),
            "max_gb": 1,
            "evict": "lru",
            "one_writer_per_file": True,
            "claim_stale_s": 5,
            "claim_poll_s": 1,
        },
        "read": {"parallel_reads": 4, "prefetch_shards": 2, "range_read_mb": 1, "cache": "scratch"},
        "write": {
            "commit": "manifest_last",
            "shard_target_mb": 64,
            "key_prefix_spread": "shard_id",
            "parallel_writes": 4,
            "orphan_min_age_s": 60,
        },
    }


def fit_open_store(root: Path, run_id: str = "run-1") -> Storage:
    # the layer's real sleep (T-P3BATCH2 F5): a no-op sleep made the replace backoff void
    return Storage.open(
        StorageSettings.from_values(fit_storage_values(root), teardown_timeout_s=5, resume=True), root, run_id
    )
