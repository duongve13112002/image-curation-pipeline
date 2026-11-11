"""Arrow schemas and row building for the two tables of the pass (contracts/README.md, Tables).

Column order, types and nullability are fixed here so a table written by two runs has the same bytes. A column that is
unknown for a row is null, never a placeholder value.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from .analyse import FileFacts
from .features import FeatureValues

PHASH_BYTES = 18  # 144 bits

FILES_SCHEMA = pa.schema(
    [
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("content_id", pa.string()),
        pa.field("folder", pa.string(), nullable=False),
        pa.field("size_bytes", pa.int64()),
        pa.field("format", pa.string()),
        pa.field("status", pa.string(), nullable=False),
        pa.field("problem", pa.string()),
        pa.field("decoder", pa.string()),
        pa.field("flags", pa.list_(pa.string()), nullable=False),
        pa.field("mime_declared", pa.string()),
        pa.field("magic", pa.string()),
        pa.field("width", pa.int64()),
        pa.field("height", pa.int64()),
        pa.field("mode", pa.string()),
        pa.field("n_frames", pa.int32()),
        pa.field("exif_orientation", pa.int8()),
    ]
)

FEATURES_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("phash144", pa.binary(PHASH_BYTES), nullable=False),
        pa.field("blur_lap", pa.float64()),
        pa.field("tenengrad", pa.float64()),
        pa.field("brightness_mean", pa.float64(), nullable=False),
        pa.field("brightness_std", pa.float64(), nullable=False),
        pa.field("entropy", pa.float64(), nullable=False),
        pa.field("zero_variance", pa.bool_(), nullable=False),
        pa.field("jpeg_q_est", pa.float64()),
        pa.field("bytes_per_pixel", pa.float64(), nullable=False),
        pa.field("aspect", pa.float64(), nullable=False),
        pa.field("ai_meta_source", pa.list_(pa.string()), nullable=False),
        pa.field("below_min_side", pa.bool_()),
        pa.field("thumb_shard", pa.string(), nullable=False),
        pa.field("thumb_offset", pa.int64(), nullable=False),
    ]
)


@dataclass(frozen=True, slots=True)
class FilesRow:
    source_id: str
    relative_path: str
    content_id: str | None
    size_bytes: int | None
    facts: FileFacts
    mime_declared: str | None
    magic: str | None


@dataclass(frozen=True, slots=True)
class FeaturesRow:
    content_id: str
    values: FeatureValues
    size_bytes: int
    width: int
    height: int
    min_side_px: int | None
    thumb_shard: str
    thumb_offset: int


def storable_path(relative_path: str) -> str:
    """The path as UTF-8 text: a name that is not valid UTF-8 (possible on Linux) cannot be stored in a string column,
    so its undecodable bytes are written as escapes. Every valid name is stored byte for byte."""
    try:
        relative_path.encode("utf-8")
        return relative_path
    except UnicodeEncodeError:
        return relative_path.encode("utf-8", errors="surrogateescape").decode(
            "utf-8", errors="backslashreplace"
        )


def files_table(rows: Sequence[FilesRow]) -> pa.Table:
    cols: dict[str, list[Any]] = {f.name: [] for f in FILES_SCHEMA}
    for r in rows:
        f = r.facts
        path = storable_path(r.relative_path)
        cols["source_id"].append(r.source_id)
        cols["relative_path"].append(path)
        cols["content_id"].append(r.content_id)
        cols["folder"].append(path.rpartition("/")[0])
        cols["size_bytes"].append(r.size_bytes)
        cols["format"].append(f.format)
        cols["status"].append(f.status)
        cols["problem"].append(f.problem)
        cols["decoder"].append(f.decoder)
        cols["flags"].append(list(f.flags))
        cols["mime_declared"].append(r.mime_declared)
        cols["magic"].append(r.magic)
        cols["width"].append(f.width)
        cols["height"].append(f.height)
        cols["mode"].append(f.mode)
        cols["n_frames"].append(f.n_frames)
        cols["exif_orientation"].append(f.exif_orientation)
    return pa.table(cols, schema=FILES_SCHEMA)


def features_table(rows: Sequence[FeaturesRow]) -> pa.Table:
    cols: dict[str, list[Any]] = {f.name: [] for f in FEATURES_SCHEMA}
    for r in rows:
        v = r.values
        cols["content_id"].append(r.content_id)
        cols["phash144"].append(v.phash)
        cols["blur_lap"].append(v.blur_lap)
        cols["tenengrad"].append(v.tenengrad)
        cols["brightness_mean"].append(v.brightness_mean)
        cols["brightness_std"].append(v.brightness_std)
        cols["entropy"].append(v.entropy)
        cols["zero_variance"].append(v.zero_variance)
        cols["jpeg_q_est"].append(v.jpeg_q_est)
        cols["bytes_per_pixel"].append(r.size_bytes / (r.width * r.height))
        cols["aspect"].append(v.aspect)
        cols["ai_meta_source"].append(list(v.ai_meta_source))
        cols["below_min_side"].append(
            None if r.min_side_px is None else min(r.width, r.height) < r.min_side_px
        )
        cols["thumb_shard"].append(r.thumb_shard)
        cols["thumb_offset"].append(r.thumb_offset)
    return pa.table(cols, schema=FEATURES_SCHEMA)
