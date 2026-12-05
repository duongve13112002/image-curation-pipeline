"""Helpers for the decode-pass tests: explicit profile values (no test relies on a default), tiny synthetic files
generated in memory, and a posix store under a temporary project root. Every value is a test value, not a
recommendation. Test doubles are labelled where used (`InlinePool`, counting wrappers)."""

from __future__ import annotations

import copy
import io
import struct
import sys
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from curation.decode import STAGE, DecodeSettings, InlinePool, PassReport, run_decode_pass
from curation.storage import ShardState, Storage, StorageSettings

# Child processes import this helper without pytest's tests/ path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import owned_stores  # noqa: E402

# test-only: the default test profile's `integrity.max_image_pixels` (conftest preloads OpenCV with twice this)
MAX_IMAGE_PIXELS = 200000
REFERENCE_FOLDER = {"enabled": True, "name": "reference", "max_images": None, "order": "natural"}

# the `configure_process` fixture of tests/stages/conftest.py: applies the settings for the rest of the test only
ConfigureProcess = Callable[[DecodeSettings], None]


def storage_block(root: Path) -> dict[str, Any]:
    return {
        "data_root": str(root / "data"),
        "backend": "posix",
        "capabilities": "probed_at_start",
        "map_timeout_s": 30,
        "claim_lease_s": 3600,
        # a real wait between retries (T-P3BATCH2 item 8): Windows refuses a replace while another process holds the
        # file, and 3 retries with no wait all fall inside one such moment under load (smoke profile: 5 / 0.05)
        "posix": {  # filesystems: the example profiles' list (decision 713)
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


def profile_values(root: Path, input_root: Path, **sources_extra: Any) -> dict[str, Any]:
    """Blocks the decode pass reads, with explicit values (the `storage` block is separate: `storage_block`)."""
    return {
        "input": {
            "sources": [
                {
                    "id": "main",
                    "root": str(input_root),
                    "mode": "folder",
                    "concept_csv": "auto",
                    "info_root": None,
                    **sources_extra,
                }
            ],
            "folder_mode": {
                "concept_text_file": {"enabled": True, "names": ["info.txt"], "encoding": "utf-8"},
                "reference_folder": REFERENCE_FOLDER,
                "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
                "concept_csv": {"auto_name": "mapping.csv"},
            },
            "listing": {"decode_to_detect": True, "exclude_concept_files": True},
        },
        "paths": {
            "thumb_long_side": 64,
            "thumb_jpeg_quality": 90,
            "thumb_color": {"alpha": "composite", "background_rgb": [255, 255, 255], "icc": "ignore"},
            "thumb_resample": "BILINEAR",
            "thumb_jpeg_subsampling": "4:2:0",
        },
        "runtime": {
            "cpu_workers": 2,
            "teardown_timeout_s": 5,
            "shard_size": 4,
            "resume": True,
            "retry_limit": 1,
            "redo_undecided_shards": True,
        },
        "integrity": {
            "max_image_pixels": MAX_IMAGE_PIXELS,
            "decode_fallbacks": ["opencv"],
            "animated_formats": ["gif", "apng", "webp"],
            "other_multi_frame": "first_frame_and_flag",
            "min_side_px": 20,
            "decode_time_limit_s": 30,
            "worker_start_timeout_s": 60,
            "max_file_bytes": 5_000_000,
        },
        "features": {"phash_bits": 144, "working_size_long_side": 48},
    }


def override(values: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value
    return out


def settings_of(values: dict[str, Any]) -> DecodeSettings:
    return DecodeSettings.from_values(values)


def open_store(
    root: Path, *, resume: bool = True, run_id: str = "run-1", teardown_timeout_s: float = 5
) -> Storage:
    # the layer's real sleep: a no-op sleep made the backoff above void (every retry ran at once)
    return owned_stores.own(
        Storage.open(
            StorageSettings.from_values(
                storage_block(root), teardown_timeout_s=teardown_timeout_s, resume=resume
            ),
            root,
            run_id,
        )
    )


def write_tree(base: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


# ---- synthetic images -------------------------------------------------------------------------------------------
def noise(width: int = 96, height: int = 64, seed: int = 1) -> Image.Image:
    rng = np.random.default_rng(seed)
    return Image.fromarray((rng.random((height, width, 3)) * 255).astype("uint8"))


def gradient(width: int = 96, height: int = 64, *, vertical: bool = False) -> Image.Image:
    """Known gradient: horizontal ramp 0..255 across the width (or the height when `vertical`)."""
    if vertical:
        ramp = np.linspace(0, 255, height).astype("uint8")[:, None].repeat(width, axis=1)
    else:
        ramp = np.linspace(0, 255, width).astype("uint8")[None, :].repeat(height, axis=0)
    return Image.fromarray(np.stack([ramp] * 3, axis=2))


def encode(img: Image.Image, fmt: str, **kw: Any) -> bytes:
    out = io.BytesIO()
    img.save(out, fmt, **kw)
    return out.getvalue()


def jpeg(seed: int = 1, *, size: tuple[int, int] = (96, 64), quality: int = 90) -> bytes:
    return encode(noise(size[0], size[1], seed), "JPEG", quality=quality)


def png(seed: int = 1, *, size: tuple[int, int] = (96, 64)) -> bytes:
    return encode(noise(size[0], size[1], seed), "PNG")


def solid(color: tuple[int, int, int] = (7, 7, 7), size: tuple[int, int] = (40, 30)) -> bytes:
    return encode(Image.new("RGB", size, color), "PNG")


def frames(n: int = 3, size: tuple[int, int] = (24, 24)) -> list[Image.Image]:
    return [Image.fromarray(np.full((size[1], size[0], 3), 40 * (i + 1), "uint8")) for i in range(n)]


def png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def quantization(im: Image.Image) -> Any:
    """JPEG quantisation tables of an opened image (typed as Any: Pillow's stubs omit the attribute)."""
    return getattr(im, "quantization", None)


def with_png_text(data: bytes, key: str, value: str) -> bytes:
    """Insert a tEXt chunk before IEND."""
    return data[:-12] + png_chunk(b"tEXt", key.encode() + b"\x00" + value.encode()) + data[-12:]


# ---- running the pass and reading results ---------------------------------------------------------------------
def run_inline(store: Storage, settings: DecodeSettings) -> PassReport:
    """Run the pass with `InlinePool`, a labelled TEST DOUBLE (decodes in threads of this process)."""
    pool = InlinePool(settings)
    try:
        return run_decode_pass(store, settings, pool=pool)
    finally:
        pool.close()


def read_table(store: Storage, state: ShardState, suffix: str) -> list[dict[str, Any]]:
    key = next(f.key for f in state.files if f.key.endswith(suffix))
    with store.open_parquet(state, key) as pf:
        rows: list[dict[str, Any]] = pf.read().to_pylist()
    return rows


def read_all(store: Storage, report: PassReport) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every `files` and `features` row of the committed shards, in report order."""
    files: list[dict[str, Any]] = []
    feats: list[dict[str, Any]] = []
    for s in report.shards:
        state = store.read_state(STAGE, s.shard_id)
        assert state is not None
        files += read_table(store, state, "files.parquet")
        feats += read_table(store, state, "features.parquet")
    return files, feats


def by_path(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out = {r["relative_path"]: r for r in rows}
    assert len(out) == len(rows), "a relative_path appears twice"
    return out


def committed_bytes(store: Storage, report: PassReport) -> dict[str, bytes]:
    """Content of every committed data file by shard id and file name (the attempt directory is random)."""
    out: dict[str, bytes] = {}
    for s in report.shards:
        state = store.read_state(STAGE, s.shard_id)
        assert state is not None
        for f in state.files:
            out[f"{s.shard_id}/{f.key.rpartition('/')[2]}"] = store.read_listed(state, f.key)
    return out
