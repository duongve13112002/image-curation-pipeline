"""Shard workers: write the output files of one shard, atomically, and record what was really written.

A shard is done when its Parquet result exists and every file it lists is on disk with the recorded size (the result
is written last, through a temporary name). Resume therefore starts at the first unfinished shard (AGENTS.md 8). The
result rows carry what the planner could not know: the extension after the edits, size, hash, decoded size, and the
chain as it was really applied (a skipped op is recorded as skipped, never hidden).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from curation.ground_truth.rng import Stream
from curation.ground_truth.transforms import TransformSkip, apply_transform

from .augment import apply_chain
from .defects import make_defect
from .layout import COPY, DEFECT, Out
from .spec import source_prefix

SHARD_SCHEMA = pa.schema(
    [
        pa.field("out_id", pa.string(), nullable=False),
        pa.field("plan_digest", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("size_bytes", pa.int64(), nullable=False),
        pa.field("sha256", pa.string(), nullable=False),
        pa.field("width", pa.int64()),
        pa.field("height", pa.int64()),
        pa.field("applied_chain", pa.string(), nullable=False),
        pa.field("record", pa.string(), nullable=False),
    ]
)


def out_path(split_dirs: Mapping[str, str] | None, o: Out, ext: str) -> str:
    """Path below the crawl root: `<split dir>/<source>/<folder>/<stem><ext>` (no split dir in a flat tree)."""
    parts = [*([o.folder] if o.folder else []), o.stem + ext]
    return source_prefix(split_dirs, o.source_id, o.side) + "/".join(parts)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".part{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _dims(data: bytes) -> tuple[int | None, int | None]:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.width, im.height
    except Exception:
        return None, None


def _downscale(data: bytes, max_side: int, quality: int) -> tuple[bytes, str] | None:
    """A pool image larger than `max_side` is shrunk (JPEG) so the corpus stays small; None when it already fits."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    if max(im.size) <= max_side:
        return None
    rgb = im.convert("RGB")
    rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    rgb.save(out, format="JPEG", quality=quality)
    return out.getvalue(), ".jpeg"


def realize_one(o: Out, values: Mapping[str, Any], corpus: Path) -> dict[str, Any]:
    seed = values["seed"]
    st = Stream(seed, "real", o.out_id)
    data = Path(o.src.path).read_bytes()
    ext = Path(o.src.path).suffix.lower()
    record: dict[str, Any] = {"source_bytes": len(data)}
    applied: list[dict[str, Any]] = []
    if o.src.cls == "":  # defect pool image
        limits = {p["name"]: p["max_side_px"] for p in values["defect_pools"]}
        shrunk = _downscale(data, limits[o.src.dataset], values["defects"]["jpeg_quality"])
        if shrunk is not None:
            data, ext = shrunk
            record["pool_downscaled"] = True
    if o.kind == DEFECT:
        data, ext, rec = make_defect(o.defect, data, ext, values["defects"], st)
        record.update(rec)
    elif o.kind == COPY:
        assert o.copy_transform is not None
        t = dict(o.copy_transform)
        op = t.pop("op")
        try:
            data, ext, rec = apply_transform(op, t, data, st)
            record["near_dup_transform"] = {"op": op, **t}
        except TransformSkip as exc:  # an animated or undecodable original: the copy stays an exact copy
            record["near_dup_transform"] = {"op": op, "skipped": str(exc)}
    elif o.chain:
        data, ext, applied = apply_chain(o.chain, data, ext, st)
    width, height = _dims(data)
    rel = out_path(values["layout"]["split_dirs"], o, ext)
    atomic_write(corpus / rel, data)
    return {
        "out_id": o.out_id,
        "relative_path": rel,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": width,
        "height": height,
        "applied_chain": json.dumps(applied, ensure_ascii=False, sort_keys=True),
        "record": json.dumps(record, ensure_ascii=False, sort_keys=True),
    }


def shard_file(shards_dir: Path, index: int) -> Path:
    return shards_dir / f"shard-{index:05d}.parquet"


def shard_done(shards_dir: Path, index: int, chunk: Sequence[Out], plan_digest: str, corpus: Path) -> bool:
    path = shard_file(shards_dir, index)
    if not path.is_file():
        return False
    try:
        rows = pq.read_table(path).to_pylist()
    except Exception:
        return False
    if {r["out_id"] for r in rows} != {o.out_id for o in chunk} or any(
        r["plan_digest"] != plan_digest for r in rows
    ):
        return False
    for r in rows:
        f = corpus / r["relative_path"]
        if not f.is_file() or f.stat().st_size != r["size_bytes"]:
            return False
    return True


def run_shard(
    index: int,
    chunk: list[Out],
    values: Mapping[str, Any],
    corpus_str: str,
    shards_str: str,
    plan_digest: str,
) -> tuple[int, int]:
    """Worker entry point: realise every output of the chunk, then write the shard result (the done marker)."""
    corpus, shards = Path(corpus_str), Path(shards_str)
    rows = [{**realize_one(o, values, corpus), "plan_digest": plan_digest} for o in chunk]
    shards.mkdir(parents=True, exist_ok=True)
    path = shard_file(shards, index)
    tmp = path.with_name(path.name + f".part{os.getpid()}")
    pq.write_table(pa.Table.from_pylist(rows, schema=SHARD_SCHEMA), tmp)
    os.replace(tmp, path)
    return index, len(rows)
