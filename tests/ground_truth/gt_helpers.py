"""Helpers for the ground-truth tests: a tiny synthetic gold tree, explicit settings values and an oracle.

Everything here is a TEST value (8-pixel images, a few folders, text in several languages); the user's gold set is
never read. Settings are explicit mappings, never defaults, and every value is arbitrary but valid.
"""

from __future__ import annotations

import copy
import json
import os
import random
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.ground_truth import GroundTruthSettings
from curation.storage import Storage, StorageSettings

# folder -> (info.txt text or None, image count). Keywords of line 1 split on "|".
GOLD_SPEC: dict[str, tuple[str | None, int]] = {
    "Hoa_sen": ("hoa sen | Lotus\nMô tả hoa sen", 6),  # composite; shares "lotus" with Lotus_don
    "Lotus_don": ("LOTUS\nmột bông sen", 5),  # single keyword inside Hoa_sen's keywords after case folding
    "Chùa_cổ": (
        "chùa|temple|Chùa\nngôi chùa cổ",
        6,
    ),  # "Chùa" duplicates "chùa": dropped; accents distinguish
    "Núi": ("núi\n", 5),  # "nui" without accent would be another keyword
    "Ca_phê": (None, 4),  # no text file: the formatted folder name is the keyword
    "Xe": ("xe\nxe cộ", 5),
    "Biển": ("biển|sóng\nbiển xanh", 6),
    "Cây": ("cây", 5),
}
FORMATS = ("png", "jpg", "webp")  # chosen by image index


def make_image(path: Path, seed: str) -> None:
    rnd = random.Random(seed)
    im = Image.new("RGB", (8, 8))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(64)])
    ext = path.suffix[1:].lower()
    fmt = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}[ext]
    im.save(path, format=fmt, **({"quality": 90} if fmt != "PNG" else {}))


def make_gold(root: Path) -> Path:
    """Write the synthetic gold tree under `root/gold`; returns that path."""
    gold = root / "gold"
    for folder, (info, count) in GOLD_SPEC.items():
        d = gold / folder
        d.mkdir(parents=True)
        for i in range(1, count + 1):
            make_image(d / f"{i:02d}.{FORMATS[i % 3]}", f"{folder}-{i}")  # equal file names in every folder
        if info is not None:
            (d / "info.txt").write_text(info, encoding="utf-8")
    # dummy side files beside two images, and an orphan non-image file
    (gold / "Hoa_sen" / "01.ideogram.json").write_text('{"dummy": 1}', encoding="utf-8")
    (gold / "Hoa_sen" / "02.tags.json").write_text('{"dummy": 2}', encoding="utf-8")
    (gold / "Biển" / "failed.json").write_text("{}", encoding="utf-8")
    # an exact duplicate in another folder under another name
    (gold / "Xe" / "dup.png").write_bytes((gold / "Núi" / "01.jpg").read_bytes())
    return gold


def keywords_of(folder: str) -> list[str]:
    """The oracle: keywords of a synthetic folder as S3 reads them (line 1 split on '|', trimmed, folded dedupe)."""
    info = GOLD_SPEC[folder][0]
    if info is None:
        formatted = " ".join(folder.replace("_", " ").split())
        return [formatted or folder]
    seen: set[str] = set()
    out: list[str] = []
    for piece in info.split("\n")[0].split("|"):
        text = piece.strip()
        key = unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())
        if text and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def folded(text: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def gt_values(*, scenarios: dict[str, dict[str, Any]] | None = None, **top: Any) -> dict[str, Any]:
    """An explicit `ground_truth` block; `scenarios` entries replace the test defaults one by one."""
    block: dict[str, Any] = {
        "gold_source": {"root": "gold", "layout": "folder", "exclude": []},
        "output": {"root": "gt", "materialise": "copies"},
        "seed": 7,
        "scenarios": {
            "merged_folders": {"enabled": True, "instances": 1, "folders_per_merge": 2},
            "wrong_folder": {"enabled": True, "instances": 1, "images_moved_fraction": 0.2},
            "split_folder": {"enabled": True, "instances": 1, "parts": 2},
            "near_duplicates": {
                "enabled": True,
                "instances": 1,
                "copies_fraction": 0.25,
                "copies_per_image": 2,
                "transforms": [
                    {"op": "resize", "scale": 0.5, "resample": "LANCZOS"},
                    {"op": "reencode", "format": "jpeg", "quality": 70},
                    {"op": "crop", "keep_fraction": 0.75},
                ],
            },
            "no_text_file": {"enabled": True, "instances": 1, "folders_fraction": 0.3},
            "csv_mapping": {
                "enabled": True,
                "instances": 1,
                "folders_fraction": 0.5,
                "write_text_files": False,
            },
            "free_style_mix": {"enabled": True, "instances": 1, "folders_fraction": 0.5},
            "composite_receives_single": {"enabled": True, "instances": 1, "images_moved_fraction": 0.4},
            "composite_split_by_keyword": {"enabled": True, "instances": 1},
            "shared_keyword_folders": {"enabled": True, "instances": 1},
            "composed_crawl": {
                "enabled": True,
                "instances": 1,
                "steps": [
                    "merged_folders",
                    "wrong_folder",
                    "split_folder",
                    "near_duplicates",
                    "free_style_mix",
                ],
                "folders_per_merge": 2,
                "images_moved_fraction": 0.2,
                "parts": 2,
                "copies_fraction": 0.25,
                "copies_per_image": 1,
                "transforms": [
                    {"op": "resize", "scale": 0.5, "resample": "LANCZOS"},
                    {"op": "reencode", "format": "jpeg", "quality": 70},
                    {"op": "crop", "keep_fraction": 0.75},
                ],
                "folders_fraction": 0.25,
            },
        },
        "split": {"strategy": "keyword_components", "dev_fraction": 0.5, "pinned": None},
        "intervals": {"method": "wilson", "confidence": 0.95},
        "min_items_per_class": 3,
    }
    for name, values in (scenarios or {}).items():
        block["scenarios"][name] = copy.deepcopy(values)  # never share a mutable value between tests
    block.update(copy.deepcopy(top))
    return block


def only(kind: str, **overrides: Any) -> dict[str, dict[str, Any]]:
    """`scenarios` argument for `gt_values` that disables every scenario except `kind` (with overrides)."""
    base = gt_values()["scenarios"]
    out = {name: {**cfg, "enabled": name == kind} for name, cfg in base.items()}
    out[kind].update(overrides)
    return out


def folder_mode_values() -> dict[str, Any]:
    return {
        "concept_text_file": {"enabled": True, "names": ["info.txt"], "encoding": "utf-8"},
        "reference_folder": {"enabled": True, "name": "reference", "max_images": None, "order": "natural"},
        "concept_csv": {
            "auto_name": "mapping.csv",
            "encoding": "utf-8",
            "header": True,
            "folder_column": 1,
            "name_column": 2,
            "description_column": 3,
            "name_column_enabled": True,
        },
        "keyword_separator": "|",
        "csv_match": {
            "by": ["relative_folder_path", "leaf_name"],
            "unicode_normalization": "NFC",
            "trim": True,
        },
        "folder_name_format": "spaces",
        "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
        "precedence": ["text_file", "csv", "folder_name"],
    }


def settings_of(values: dict[str, Any], folder_mode: dict[str, Any] | None = None) -> GroundTruthSettings:
    return GroundTruthSettings.from_values(copy.deepcopy(values), folder_mode or folder_mode_values())


def override(values: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value
    return out


def storage_values(root: Path) -> dict[str, Any]:
    """The `storage` block for a posix data root under the temporary project (test values)."""
    return {
        "data_root": str(root / "data"),
        "backend": "posix",
        "capabilities": "probed_at_start",
        "map_timeout_s": 30,
        "claim_lease_s": 3600,
        "posix": {  # filesystems: the example profiles' list (decision 713)
            # T-P3BATCH2 item 8 values (stage and fit helpers): 3 immediate retries lose a Windows sharing burst on the CI
            # runner (WinError 5 in the parallel crawl writes, run 47479179680); a real wait rides it out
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


def open_store(root: Path, values: dict[str, Any] | None = None) -> Storage:
    return Storage.open(
        StorageSettings.from_values(values or storage_values(root), teardown_timeout_s=5, resume=True),
        root,
        "run-1",
        sleep=lambda s: None,
    )


def make_dir_link(link: Path, target: Path) -> None:
    """A directory link `link` -> `target`: a symbolic link, else on Windows a junction (needs no privilege);
    skips the test when neither can be made. Test-only (the same helper exists in tests/storage)."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        if os.name == "nt":
            done = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
            )
            if done.returncode == 0:
                return
    pytest.skip("this account can create neither symbolic links nor junctions")


def tree_signature(base: Path) -> dict[str, tuple[int, int]]:
    """{relative path: (size, mtime_ns)} of every file below `base` (never follows links)."""
    out: dict[str, tuple[int, int]] = {}
    for path in sorted(base.rglob("*")):
        if path.is_file() and not path.is_symlink():
            st = path.stat()
            out[path.relative_to(base).as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def crawl_files(root: Path, crawl_key: str) -> dict[str, bytes]:
    """{relative path: bytes} of a finished crawl under the posix data root."""
    base = root / "data" / crawl_key
    return {p.relative_to(base).as_posix(): p.read_bytes() for p in sorted(base.rglob("*")) if p.is_file()}


def labels_by_path(labels: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["occurrence_id"]["relative_path"]: r for r in labels}


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)
