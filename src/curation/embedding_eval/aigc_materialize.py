"""Materialize provenance-pinned AI-image sources and count their seeded splits."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import shutil
import stat
import sys
import tempfile
import warnings
import zipfile
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from threading import Lock
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image, ImageFile, UnidentifiedImageError

import curation
import experiments.aesthetic.locking as aesthetic_locking
from curation.review.process import EXIT, TIMEOUT, run_child
from experiments.aesthetic.locking import owned_lock

from .aigc_split import SplitRow, split_groups


@dataclass(frozen=True)
class Source:
    file: str
    kind: str
    family: str
    source_id: str


@dataclass(frozen=True)
class MaterializeConfig:
    input_root: str
    output_root: str
    provenance_file: str
    max_member_bytes: int
    max_image_bytes: int
    max_archive_members: int
    max_parquet_rows: int
    max_pixels: int
    parquet_batch_rows: int
    workers: int
    deadline_seconds: float
    termination_budget_seconds: float
    seed: int
    dev_fraction: float
    test_fraction: float
    heldout_family: str
    sources: tuple[Source, ...]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> MaterializeConfig:
        keys = set(cls.__dataclass_fields__)
        if keys - raw.keys():
            raise ValueError(f"missing materialize setting: {sorted(keys - raw.keys())[0]}")
        if keys != raw.keys():
            raise ValueError("unknown materialize setting")
        for key in ("input_root", "output_root"):
            value = raw[key]
            if not isinstance(value, str) or "\\" in value or ":" in value:
                raise ValueError(f"invalid {key}")
            path = PurePosixPath(value)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not path.is_relative_to("data")
                or path == PurePosixPath("data")
            ):
                raise ValueError(f"{key} must be under data")
        input_path, output_path = PurePosixPath(raw["input_root"]), PurePosixPath(raw["output_root"])
        if input_path.is_relative_to(output_path) or output_path.is_relative_to(input_path):
            raise ValueError("input and output roots overlap")
        for key in (
            "max_member_bytes",
            "max_image_bytes",
            "max_archive_members",
            "max_parquet_rows",
            "max_pixels",
            "parquet_batch_rows",
            "workers",
        ):
            if type(raw[key]) is not int or raw[key] <= 0:
                raise ValueError(f"{key} must be a positive integer")
        for key in ("deadline_seconds", "termination_budget_seconds"):
            value = raw[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{key} must be finite and positive")
        if type(raw["seed"]) is not int or raw["seed"] < 0:
            raise ValueError("invalid seed")
        for key in ("dev_fraction", "test_fraction"):
            if isinstance(raw[key], bool) or not isinstance(raw[key], (int, float)) or not 0 < raw[key] < 1:
                raise ValueError(f"invalid {key}")
        if raw["dev_fraction"] + raw["test_fraction"] >= 1:
            raise ValueError("split fractions must sum to less than one")
        if not isinstance(raw["heldout_family"], str) or not raw["heldout_family"]:
            raise ValueError("heldout_family is required")
        _component(raw["provenance_file"])
        if not isinstance(raw["sources"], list) or not raw["sources"]:
            raise ValueError("sources must be nonempty")
        sources = []
        for item in raw["sources"]:
            if not isinstance(item, dict) or set(item) != {"file", "kind", "family", "source_id"}:
                raise ValueError("invalid source entry")
            for key in ("file", "family", "source_id"):
                _component(item[key])
            if item["kind"] not in {"zip", "parquet"}:
                raise ValueError("unsupported source kind")
            sources.append(Source(**item))
        if len({source.file for source in sources}) != len(sources):
            raise ValueError("duplicate source file")
        if raw["heldout_family"] not in {source.family for source in sources}:
            raise ValueError("heldout family is absent")
        return cls(sources=tuple(sources), **{key: raw[key] for key in keys - {"sources"}})


def _component(value: Any) -> None:
    if (
        not isinstance(value, str)
        or not value
        or value in {".", ".."}
        or any(c in value for c in '/\\:*?"<>|')
    ):
        raise ValueError("expected a single safe path component")


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _confined(root: Path, value: str) -> Path:
    result = (root / value).resolve()
    data_root = (root / "data").resolve()
    if (
        not data_root.is_relative_to(root)
        or ".secrets" in data_root.relative_to(root).parts
        or not result.is_relative_to(data_root)
        or not result.is_relative_to(root)
        or ".secrets" in result.relative_to(root).parts
    ):
        raise ValueError("materialization path escapes project data")
    return result


def materialize(project_root: Path, config: MaterializeConfig) -> Path:
    """Verify fetched inputs, write source shards, and publish the completed provenance manifest last."""
    root = project_root.resolve(strict=True)
    scratch_root = root / ".tmp"
    if scratch_root.is_symlink():
        raise ValueError("materialization scratch is a link")
    scratch_root.mkdir(exist_ok=True)
    if not scratch_root.resolve().is_relative_to(root):
        raise ValueError("materialization scratch escapes project root")
    scratch = Path(tempfile.mkdtemp(prefix="aigc-", dir=scratch_root))
    gone = False
    try:
        config_file = scratch / "config.json"
        config_file.write_text(json.dumps(asdict(config)), encoding="utf-8")
        assert curation.__file__ is not None and aesthetic_locking.__file__ is not None
        import_roots = [
            str(Path(curation.__file__).resolve().parent.parent),
            str(Path(aesthetic_locking.__file__).resolve().parents[2]),
        ]
        env = os.environ.copy()
        if env.get("PYTHONPATH"):
            import_roots.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(import_roots)
        result = run_child(
            [
                sys.executable,
                "-P",
                "-c",
                "from curation.embedding_eval.aigc_materialize import _child_main; _child_main()",
                str(root),
                str(config_file),
            ],
            cwd=Path.cwd(),
            env=env,
            stdin_file=None,
            stdout_file=scratch / "out",
            stderr_file=scratch / "err",
            timeout_s=config.deadline_seconds,
            kill_wait_s=config.termination_budget_seconds,
            max_capture_bytes=65536,  # protocol-bound: maximum child response retained
        )
        gone = result.gone
        context = (
            f"source {root / config.input_root}; deadline {config.deadline_seconds}s; "
            f"termination budget {config.termination_budget_seconds}s"
        )
        if not gone:
            raise RuntimeError(f"materialization tree could not be confirmed stopped: {context}")
        if result.outcome == TIMEOUT:
            raise TimeoutError(f"materialization timed out: {context}")
        if result.outcome != EXIT or result.returncode != 0 or result.stdout_truncated:
            raise RuntimeError(
                f"materialization child failed: {context}; {result.error or result.stderr.decode('utf-8', 'replace')}"
            )
        response = json.loads(result.stdout)
        if "error" in response:
            message = response["error"]
            error_type = {
                "ValueError": ValueError,
                "OSError": OSError,
                "FileExistsError": FileExistsError,
            }.get(response["type"], RuntimeError)
            raise error_type(message)
        return Path(response["path"])
    finally:
        if gone:
            try:
                shutil.rmtree(scratch)
            except OSError as exc:
                warnings.warn(f"materialization scratch cleanup failed: {scratch}: {exc}", stacklevel=2)


def _child_main() -> None:
    """Child entry: transfer only an outcome; the lock and writers live in this process."""
    try:
        root, path = Path(sys.argv[1]), Path(sys.argv[2])
        config = MaterializeConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))
        response = {"path": str(_materialize(root, config))}
    except Exception as exc:
        response = {"type": type(exc).__name__, "error": str(exc)}
    print(json.dumps(response))


def _materialize(project_root: Path, config: MaterializeConfig) -> Path:
    root = project_root.resolve(strict=True)
    incoming, output = _confined(root, config.input_root), _confined(root, config.output_root)
    if not incoming.is_dir() or incoming.is_relative_to(output) or output.is_relative_to(incoming):
        raise ValueError("invalid input or output root")
    provenance = incoming / config.provenance_file
    if provenance.is_symlink() or not provenance.resolve().is_relative_to(incoming):
        raise ValueError("source provenance is a link or escapes input root")
    records = json.loads(provenance.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("invalid source provenance")
    metadata = {}
    for source in config.sources:
        match = [row for row in records if row.get("filename") == source.file]
        path = incoming / source.file
        if len(match) != 1 or path.is_symlink() or not path.is_file():
            raise ValueError(f"source provenance or file missing: {source.file}")
        record = match[0]
        if path.stat().st_size != record.get("size") or _digest(path) != record.get("sha256"):
            raise ValueError(f"source size or digest mismatch: {source.file}")
        if not all(isinstance(record.get(k), str) and record[k] for k in ("url", "revision", "licence")):
            raise ValueError(f"source provenance incomplete: {source.file}")
        metadata[source.file] = record
    output.mkdir(parents=True, exist_ok=True)
    output = output.resolve(strict=True)
    if not output.is_relative_to(root) or not output.is_relative_to((root / "data").resolve()):
        raise ValueError("output root escapes project data")
    total_lock = Lock()
    usage: dict[str, Any] = {"bytes": 0, "counted": set()}
    identity = asdict(config)
    del identity["deadline_seconds"], identity["termination_budget_seconds"]
    profile_digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    old_limit = Image.MAX_IMAGE_PIXELS
    old_truncated = ImageFile.LOAD_TRUNCATED_IMAGES
    try:
        with owned_lock(output / "materialize.lock"):
            state_dir = (output / "state").resolve()
            if not state_dir.is_relative_to(output):
                raise ValueError("source state directory escapes materialization root")
            state_dir.mkdir(parents=True, exist_ok=True)
            for source in config.sources:
                family_dir = (output / "images" / source.family).resolve()
                if not family_dir.is_relative_to(output):
                    raise ValueError("image directory escapes materialization root")
                family_dir.mkdir(parents=True, exist_ok=True)
            # Check dimensions explicitly before decoding; avoid Pillow's process-global warning threshold.
            Image.MAX_IMAGE_PIXELS = None
            ImageFile.LOAD_TRUNCATED_IMAGES = False

            def one_source(source: Source) -> list[dict[str, Any]]:
                record = metadata[source.file]
                fingerprint = hashlib.sha256(
                    (record["sha256"] + profile_digest + source.file).encode()
                ).hexdigest()
                state = state_dir / (fingerprint + ".parquet")
                if not state.is_relative_to(output):
                    raise ValueError(f"source state escapes materialization root: {state} vs {output}")
                if state.is_symlink():
                    raise ValueError("source state is a link")
                if state.exists():
                    cached_rows: list[dict[str, Any]] = pq.read_table(state).to_pylist()
                    for row in cached_rows:
                        if row["status"] == "ok":
                            target = (output / "images" / row["family"] / row["relative_path"]).resolve()
                            if (
                                not target.is_relative_to(output)
                                or not target.is_file()
                                or _digest(target) != row["content_id"][7:]
                            ):
                                raise ValueError("materialized source shard is stale")
                            _reserve(target, target.stat().st_size)
                    return cached_rows
                rows: list[dict[str, Any]] = []

                def record_member(name: str, payload: bytes) -> None:
                    digest = hashlib.sha256(payload).hexdigest()
                    row: dict[str, Any] = {
                        "source_id": source.source_id,
                        "source_file": source.file,
                        "member": name,
                        "family": source.family,
                        "role": "ai",
                        "content_id": "sha256:" + digest,
                        "group": "sha256:" + digest,
                        "relative_path": None,
                        "status": "rejected",
                        "reason": None,
                        "licence": record["licence"],
                        "revision": record["revision"],
                        "source_sha256": record["sha256"],
                    }
                    fmt = None
                    try:
                        with Image.open(io.BytesIO(payload)) as image:
                            if image.width * image.height > config.max_pixels:
                                row["reason"] = "too_many_pixels"
                            elif getattr(image, "is_animated", False):
                                row["reason"] = "animated"
                            else:
                                image.load()
                                fmt = image.format
                                if not fmt or not fmt.isascii() or not fmt.isalnum():
                                    raise ValueError("unsupported format")
                    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                        row["reason"] = "undecodable"
                    if fmt and row["reason"] is None:
                        filename = digest + "." + fmt.lower()
                        candidate = output / "images" / source.family / filename
                        if candidate.is_symlink():
                            raise ValueError("materialized image is a link")
                        target = candidate.resolve()
                        if not target.is_relative_to(output):
                            raise ValueError("materialized image escapes output root")
                        with total_lock:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            _reserve(target, len(payload), locked=True)
                            if target.exists():
                                if _digest(target) != digest:
                                    raise ValueError("materialized image digest mismatch")
                            else:
                                part = target.with_name(target.name + ".part")
                                if part.is_symlink():
                                    raise ValueError("partial image is a link")
                                part.unlink(missing_ok=True)
                                try:
                                    with part.open("xb") as stream:
                                        stream.write(payload)
                                        stream.flush()
                                        os.fsync(stream.fileno())
                                    os.replace(part, target)
                                except BaseException:
                                    part.unlink(missing_ok=True)
                                    raise
                        row.update(relative_path=filename, status="ok")
                    else:
                        row["group"] = (
                            "rejected:"
                            + hashlib.sha256((source.file + "\0" + name).encode("utf-8")).hexdigest()
                        )
                    rows.append(row)

                if source.kind == "zip":
                    with zipfile.ZipFile(incoming / source.file) as archive:
                        infos = archive.infolist()
                        if len(infos) > config.max_archive_members:
                            raise ValueError("archive member count exceeds configured bound")
                        for info in infos:
                            if info.is_dir() or PurePosixPath(info.filename).suffix.lower() == ".json":
                                continue  # DiffusionDB per-part metadata, not an image.
                            if stat.S_ISLNK(info.external_attr >> 16):
                                raise ValueError("archive contains a link")
                            if info.file_size > config.max_member_bytes:
                                raise ValueError("archive member exceeds configured bound")
                            with archive.open(info) as stream:
                                data = stream.read(config.max_member_bytes + 1)
                            if len(data) > config.max_member_bytes:
                                raise ValueError("archive member exceeds configured bound")
                            record_member(info.filename, data)
                else:
                    parquet = pq.ParquetFile(incoming / source.file)
                    if parquet.metadata.num_rows > config.max_parquet_rows:
                        raise ValueError("parquet row count exceeds configured bound")
                    index = 0
                    for batch in parquet.iter_batches(
                        batch_size=config.parquet_batch_rows, columns=["image"]
                    ):
                        for image in batch.column(0).to_pylist():
                            payload = image.get("bytes") if isinstance(image, dict) else None
                            if not isinstance(payload, bytes):
                                payload = b""
                            if len(payload) > config.max_member_bytes:
                                raise ValueError("parquet image exceeds configured bound")
                            record_member(f"row:{index}", payload)
                            index += 1
                table = pa.Table.from_pylist(rows)
                temporary = state.with_suffix(".tmp")
                if temporary.is_symlink():
                    raise ValueError("temporary source state is a link")
                pq.write_table(table, temporary)
                os.replace(temporary, state)
                return rows

            def _reserve(path: Path, size: int, *, locked: bool = False) -> None:
                def add() -> None:
                    if str(path) not in usage["counted"]:
                        if usage["bytes"] + size > config.max_image_bytes:
                            raise ValueError("materialization output budget exceeded")
                        usage["counted"].add(str(path))
                        usage["bytes"] += size

                if locked:
                    add()
                else:
                    with total_lock:
                        add()

            with ThreadPoolExecutor(max_workers=config.workers) as pool:
                rows = [row for group in pool.map(one_source, config.sources) for row in group]
            if not rows:
                raise ValueError("no image records found")
            seen_content: dict[str, str] = {}
            for row in rows:
                if row["status"] != "ok":
                    continue
                content_id = row["content_id"]
                if content_id in seen_content:
                    if seen_content[content_id] != row["family"]:
                        raise ValueError("duplicate content has conflicting generator provenance")
                    row["status"] = "duplicate"
                    row["reason"] = "duplicate_content"
                else:
                    seen_content[content_id] = row["family"]
            splits = split_groups(
                [SplitRow(row["group"], row["family"]) for row in rows],
                seed=config.seed,
                dev_fraction=config.dev_fraction,
                test_fraction=config.test_fraction,
                heldout_family=config.heldout_family,
            )
            for row, split in zip(rows, splits, strict=True):
                row["split"] = split
            manifest = output / "manifest.parquet"
            if manifest.is_symlink():
                raise ValueError("manifest is a link")
            if manifest.exists() and pq.read_table(manifest).to_pylist() == rows:
                return manifest
            temporary = output / "manifest.parquet.tmp"
            if temporary.is_symlink():
                raise ValueError("temporary manifest is a link")
            pq.write_table(pa.Table.from_pylist(rows), temporary)
            os.replace(temporary, manifest)
            return manifest
    finally:
        Image.MAX_IMAGE_PIXELS = old_limit
        ImageFile.LOAD_TRUNCATED_IMAGES = old_truncated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("materialize")
    run.add_argument("--project-root", type=Path, required=True)
    run.add_argument("--profile", type=Path, required=True)
    count = sub.add_parser("count")
    count.add_argument("--project-root", type=Path, required=True)
    count.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    root = args.project_root.resolve(strict=True)
    if args.command == "materialize":
        profile = (root / args.profile).resolve(strict=True)
        if not profile.is_relative_to(root) or ".secrets" in profile.relative_to(root).parts:
            raise ValueError("materialization profile must be inside the project outside secrets")
        config = MaterializeConfig.from_dict(json.loads(profile.read_text(encoding="utf-8")))
        print(materialize(root, config))
    else:
        manifest = (root / args.manifest).resolve(strict=True)
        if not manifest.is_relative_to(root / "data"):
            raise ValueError("manifest must be inside project data")
        rows = pq.read_table(manifest, columns=["family", "split", "status"]).to_pylist()
        counts: dict[tuple[str, str, str], int] = {}
        for row in rows:
            key = (row["family"], row["split"], row["status"])
            counts[key] = counts.get(key, 0) + 1
        for (family, split, status), value in sorted(counts.items()):
            print(f"{family} {split} {status}: {value}")


if __name__ == "__main__":
    main()
