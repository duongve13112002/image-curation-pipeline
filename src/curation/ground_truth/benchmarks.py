"""`python -m curation.ground_truth benchmark-import`: downloaded benchmarks as a labelled source (T-SYNTH, decision 222).

The label of a benchmark row comes from the benchmark's own classes, set by the profile (`ground_truth.benchmarks`); it
is a separate label class (`label_source = benchmark` in `labels_defect`), never gold (`labels_gt`) and never silver
(R-007). The importer reads the benchmark folders read only, verifies every file against the recorded SHA-256, and writes
only under `data_root`: one `labels_defect.parquet` per source (stage `benchmark_import`, one shard per source id,
resumable) and, for PITA, a seeded sample of images as files so that the pipeline can run S0 to S2 on them.

Kwentar (N182): the class is the folder; a triplet (sharp, defocused, motion) shares a base name, which is the split
group. PITA (N181): every row is watermarked, so it has positives only; strength is not graded, so one profile level
labels them all (`category_id` is unused until the text/logo mapping of N181 is checked).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow.parquet as pq
from PIL import Image

from curation.fspath import is_under, resolve
from curation.storage import Storage, shard_id_for

from .build import DEFECT_FILE, REPORT_FILE, check_output_root, listed_key, read_rows, resolve_gold_root
from .config import (
    DEFECT_LEVELS,
    GroundTruthSettings,
    only_keys,
    v_enum,
    v_fraction_open,
    v_int,
    v_text,
)
from .errors import BuildError, GroundTruthConfigError
from .rng import Stream, digest_hex
from .split import FolderUnit, components_of
from .tables import DEFECT_SCHEMA, make_table
from .transforms import format_extension

if TYPE_CHECKING:
    from .benchmark_nsfw import UnsafeBenchSettings

STAGE = "benchmark_import"  # protocol-bound: the stage name in storage keys and state files
FORMAT_VERSION = "bench-2"  # artifact-bound: content-identical benchmark images share a split
LABEL_SOURCE = "benchmark"  # protocol-bound: `labels_defect.label_source`
NONE_LEVEL = "none"  # protocol-bound: `teacher_label.v0` value of a field the file does not show
FIELDS = tuple(DEFECT_LEVELS)  # blur, compression, watermark


def _bad(path: str, message: str) -> GroundTruthConfigError:
    return GroundTruthConfigError(f"{path}: {message}")


@dataclass(frozen=True)
class KwentarClass:
    folder: str
    level: str  # blur level: `none` or a defect level
    suffix: str  # file-name marker of the class (before the extension); the rest of the name is the triplet
    clean_fields: tuple[str, ...]  # other fields this class's files are labelled `none` for (clean negatives)


@dataclass(frozen=True)
class KwentarSettings:
    source_id: str
    root: str
    checksums: str
    dev_fraction: float
    seed: int
    classes: tuple[KwentarClass, ...]


@dataclass(frozen=True)
class PitaSettings:
    source_id: str
    root: str
    manifest: str
    manifest_key: str
    level: str  # watermark level of every PITA row
    max_images: int
    dev_fraction: float
    seed: int


@dataclass(frozen=True)
class BenchmarkSettings:
    kwentar: KwentarSettings | None
    pita: PitaSettings | None
    unsafebench: UnsafeBenchSettings | None = (
        None  # T-NSFWFIT: absent block = not imported (no source default)
    )

    @classmethod
    def from_values(cls, block: Mapping[str, Any] | None) -> BenchmarkSettings | None:
        """None when the profile has no `ground_truth.benchmarks`."""
        if block is None:
            return None
        p = "ground_truth.benchmarks"
        if not isinstance(block, Mapping):
            raise _bad(p, "must be a mapping")
        extra = sorted(set(block) - {"kwentar", "pita", "unsafebench"})
        if extra:
            raise _bad(p, f"unknown key(s) {extra}")
        from .benchmark_nsfw import parse_unsafebench  # lazy: that module imports the helpers of this one

        return cls(
            _kwentar(block["kwentar"], f"{p}.kwentar") if "kwentar" in block else None,
            _pita(block["pita"], f"{p}.pita") if "pita" in block else None,
            parse_unsafebench(block["unsafebench"], f"{p}.unsafebench") if "unsafebench" in block else None,
        )

    @classmethod
    def from_config(cls, config: Any) -> BenchmarkSettings | None:
        from curation.profile import thaw

        return cls.from_values(thaw(config.get("ground_truth")).get("benchmarks"))


def _project_path(value: Any, path: str) -> str:
    text = v_text(value, path)
    if "\\" in text or text.startswith("/") or ":" in text or ".." in text.split("/"):
        raise _bad(path, f"must be a project-relative path with forward slashes, got {text!r}")
    return text


def _kwentar(block: Any, path: str) -> KwentarSettings:
    only_keys(block, path, ("source_id", "root", "checksums", "dev_fraction", "seed", "classes"))
    classes_block = block["classes"]
    if not isinstance(classes_block, Mapping) or not classes_block:
        raise _bad(f"{path}.classes", "must be a non-empty mapping of class folder to its entry")
    classes: list[KwentarClass] = []
    for folder, entry in classes_block.items():
        p = f"{path}.classes.{folder}"
        only_keys(entry, p, ("level", "suffix", "clean_fields"))
        clean = entry["clean_fields"]
        if not isinstance(clean, list) or any(c not in FIELDS or c == "blur" for c in clean):
            raise _bad(
                f"{p}.clean_fields", f"must be a list of values of {[f for f in FIELDS if f != 'blur']}"
            )
        classes.append(
            KwentarClass(
                str(folder),
                v_enum(NONE_LEVEL, *DEFECT_LEVELS["blur"])(entry["level"], f"{p}.level"),
                v_text(entry["suffix"], f"{p}.suffix"),
                tuple(clean),
            )
        )
    if not any(c.level == NONE_LEVEL for c in classes) or all(c.level == NONE_LEVEL for c in classes):
        raise _bad(
            f"{path}.classes", "needs at least one `none` class (negatives) and one defect class (positives)"
        )
    return KwentarSettings(
        v_text(block["source_id"], f"{path}.source_id"),
        _project_path(block["root"], f"{path}.root"),
        _project_path(block["checksums"], f"{path}.checksums"),
        v_fraction_open(block["dev_fraction"], f"{path}.dev_fraction"),
        v_int(0)(block["seed"], f"{path}.seed"),
        tuple(classes),
    )


def _pita(block: Any, path: str) -> PitaSettings:
    only_keys(
        block,
        path,
        ("source_id", "root", "manifest", "manifest_key", "level", "max_images", "dev_fraction", "seed"),
    )
    return PitaSettings(
        v_text(block["source_id"], f"{path}.source_id"),
        _project_path(block["root"], f"{path}.root"),
        _project_path(block["manifest"], f"{path}.manifest"),
        v_text(block["manifest_key"], f"{path}.manifest_key"),
        v_enum(*DEFECT_LEVELS["watermark"])(block["level"], f"{path}.level"),
        v_int(1)(block["max_images"], f"{path}.max_images"),
        v_fraction_open(block["dev_fraction"], f"{path}.dev_fraction"),
        v_int(0)(block["seed"], f"{path}.seed"),
    )


# ---- helpers ------------------------------------------------------------------------------------------------------
def _under_project(project_root: Path, rel: str, what: str) -> Path:
    path = resolve(project_root / rel)
    if not is_under(path, resolve(project_root)):
        raise GroundTruthConfigError(f"{what} {rel!r} resolves outside the project")
    return path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def split_groups(groups: Sequence[str], dev_fraction: float, stream: Stream) -> dict[str, str]:
    """Seeded dev/test side per group; both sides get at least one group when there are two or more."""
    order = stream.shuffled(sorted(set(groups)))
    n_dev = (
        min(max(1, round(dev_fraction * len(order))), max(1, len(order) - 1))
        if len(order) > 1
        else len(order)
    )
    return {g: ("dev" if i < n_dev else "test") for i, g in enumerate(order)}


def _row(
    source_id: str,
    rel: str,
    field: str,
    level: str,
    strength: str | None,
    provenance: dict[str, Any],
    split: str,
    group: str,
    seed: int,
) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": source_id, "relative_path": rel},
        "scenario_id": source_id,
        "field": field,
        "level": level,
        "label_source": LABEL_SOURCE,
        "strength": strength,
        "provenance": json.dumps({**provenance, "seed": seed}, ensure_ascii=False, sort_keys=True),
        "source_occurrence_id": {"source_id": source_id, "relative_path": rel},
        "split": split,
        "split_group": group,
        "seed": seed,
    }


def _commit(
    store: Storage,
    source_id: str,
    stage_hash: str,
    input_digest: str,
    rows: list[dict[str, Any]],
    report: dict[str, Any],
) -> None:
    rows.sort(key=lambda r: (r["occurrence_id"]["relative_path"], r["field"]))
    with store.shard_writer(STAGE, shard_id_for(source_id), stage_hash, input_digest) as writer:
        writer.write_parquet(DEFECT_FILE, make_table(rows, DEFECT_SCHEMA))
        writer.write_bytes(
            REPORT_FILE, json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
        )


# ---- Kwentar --------------------------------------------------------------------------------------------------------
def import_kwentar(s: KwentarSettings, store: Storage, project_root: Path) -> dict[str, Any]:
    root = _under_project(project_root, s.root, "ground_truth.benchmarks.kwentar.root")
    sums_path = _under_project(project_root, s.checksums, "ground_truth.benchmarks.kwentar.checksums")
    if not root.is_dir() or not sums_path.is_file():
        raise GroundTruthConfigError(
            "ground_truth.benchmarks.kwentar: the root or the checksums file is missing"
        )
    recorded: dict[str, dict[str, Any]] = json.loads(sums_path.read_text(encoding="utf-8"))
    files: list[tuple[KwentarClass, str, Path]] = []
    for cls in s.classes:
        folder = root / cls.folder
        if not folder.is_dir():
            raise BuildError(f"kwentar class folder {cls.folder!r} is not a directory under the root")
        for entry in sorted(os.scandir(folder), key=lambda e: e.name):
            if entry.is_symlink() or not entry.is_file():
                raise BuildError(
                    f"kwentar: {cls.folder}/{entry.name} is not a plain file (links are never followed)"
                )
            files.append((cls, entry.name, Path(entry.path)))
    if not files:
        raise BuildError("kwentar: no file found in the class folders")
    base = root.parent  # the recorded keys are `<root folder name>/<class>/<file>` (N182: `blur_dataset/...`)
    actual = {path.relative_to(base).as_posix() for _, _, path in files}
    prefixes = tuple(f"{root.name}/{cls.folder}/" for cls in s.classes)
    missing = sorted(key for key in recorded if key.startswith(prefixes) and key not in actual)
    if missing:
        raise BuildError(f"kwentar: recorded files missing from class folders: {missing}")

    def check(item: tuple[KwentarClass, str, Path]) -> tuple[str, int, str]:
        _, _, path = item
        key = path.relative_to(base).as_posix()
        want = recorded.get(key)
        if want is None:
            raise BuildError(f"kwentar: {key} has no recorded SHA-256 in {s.checksums}")
        size, digest = path.stat().st_size, _sha256(path)
        if size != want["bytes"] or digest != want["sha256"]:
            raise BuildError(f"kwentar: {key} does not match its recorded size and SHA-256")
        return key, size, digest

    verified = store.map_reads(check, files, preserve=(BuildError,))
    input_digest = "sha256:" + digest_hex(*[f"{k}|{n}|{d}" for k, n, d in verified])
    stage_hash = "sha256:" + digest_hex(FORMAT_VERSION, json.dumps(_kwentar_view(s), sort_keys=True))
    shard = shard_id_for(s.source_id)
    groups: dict[str, str] = {}
    for cls, name, _ in files:
        stem = Path(name).stem
        if not stem.endswith(cls.suffix):
            raise BuildError(
                f"kwentar: {cls.folder}/{name} does not end with the class suffix {cls.suffix!r}"
            )
        groups[f"{cls.folder}/{name}"] = stem[: -len(cls.suffix)]
    content_by_group: dict[str, set[str]] = {}
    content_labels: dict[str, tuple[str, str]] = {}
    for (cls, name, _), (_, _, digest) in zip(files, verified, strict=True):
        prior = content_labels.setdefault(digest, (cls.level, f"{cls.folder}/{name}"))
        if prior[0] != cls.level:
            raise BuildError(
                f"kwentar: identical content has conflicting benchmark labels: {prior[1]} and {cls.folder}/{name}"
            )
        content_by_group.setdefault(groups[f"{cls.folder}/{name}"], set()).add(digest)
    units = [
        FolderUnit(group, frozenset(), 1, frozenset(contents)) for group, contents in content_by_group.items()
    ]
    blocks = components_of(units, keywords=False)
    group_of = {name: block[0] for block in blocks for name in block}
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        return {
            "source_id": s.source_id,
            "status": "resumed",
            "rows": len(read_rows(store, verdict.state, DEFECT_FILE)),
        }
    side = split_groups(list(group_of.values()), s.dev_fraction, Stream(s.seed, "kwentar-split"))
    rows: list[dict[str, Any]] = []
    for (cls, name, _), (_key, size, digest) in zip(files, verified, strict=True):
        rel, triplet = f"{cls.folder}/{name}", groups[f"{cls.folder}/{name}"]
        group = group_of[triplet]
        prov = {
            "benchmark": "kwentar",
            "class": cls.folder,
            "sha256": digest,
            "bytes": size,
            "triplet": triplet,
        }
        strength = (
            None
            if cls.level == NONE_LEVEL
            else json.dumps({"benchmark": "kwentar", "class": cls.folder}, sort_keys=True)
        )
        rows.append(_row(s.source_id, rel, "blur", cls.level, strength, prov, side[group], group, s.seed))
        rows.extend(
            _row(
                s.source_id,
                rel,
                f,
                NONE_LEVEL,
                None,
                {**prov, "note": "clean by the benchmark's class"},
                side[group],
                group,
                s.seed,
            )
            for f in cls.clean_fields
        )
    report = {
        "source_id": s.source_id,
        "benchmark": "kwentar",
        "files": len(files),
        "triplets": len(set(groups.values())),
        "split_groups": {k: sum(1 for v in side.values() if v == k) for k in ("dev", "test")},
    }
    _commit(store, s.source_id, stage_hash, input_digest, rows, report)
    return {"source_id": s.source_id, "status": "built", "rows": len(rows), "input_root": s.root}


def _kwentar_view(s: KwentarSettings) -> dict[str, Any]:
    return {
        "dev_fraction": s.dev_fraction,
        "seed": s.seed,
        "classes": [[c.folder, c.level, c.suffix, list(c.clean_fields)] for c in s.classes],
    }


# ---- PITA -------------------------------------------------------------------------------------------------------------
def import_pita(s: PitaSettings, store: Storage, project_root: Path, out_prefix: str) -> dict[str, Any]:
    root = _under_project(project_root, s.root, "ground_truth.benchmarks.pita.root")
    manifest_path = _under_project(project_root, s.manifest, "ground_truth.benchmarks.pita.manifest")
    if not root.is_dir() or not manifest_path.is_file():
        raise GroundTruthConfigError("ground_truth.benchmarks.pita: the root or the manifest file is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = manifest.get(s.manifest_key)
    if not isinstance(entry, Mapping) or "files" not in entry:
        raise GroundTruthConfigError(
            f"ground_truth.benchmarks.pita.manifest_key {s.manifest_key!r} is not in the manifest"
        )
    entries = entry["files"]
    if not isinstance(entries, list) or not entries:
        raise BuildError("pita: manifest files must be a non-empty list")
    if any(
        not isinstance(f, Mapping) or not isinstance(f.get("file"), str) or not f["file"] for f in entries
    ):
        raise BuildError("pita: manifest files must each name a file")
    for item in entries:
        if type(item.get("bytes")) is not int or item["bytes"] < 0:
            raise BuildError(f"pita: manifest file {item['file']!r} lacks a valid byte count")
        sha = item.get("sha256")
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise BuildError(f"pita: manifest file {item['file']!r} lacks a valid SHA-256")
    wanted = {resolve(project_root / f["file"]): f for f in entries}
    if len(wanted) != len(entries):
        raise BuildError("pita: manifest contains duplicate parquet files")
    parquets = sorted(p for p in root.rglob("*.parquet") if not p.is_symlink())
    found = {resolve(p) for p in parquets}
    if not parquets or found != set(wanted):
        missing = sorted(str(p) for p in set(wanted) - found)
        unexpected = sorted(str(p) for p in found - set(wanted))
        raise BuildError(
            f"pita: parquet files differ from manifest; missing: {missing}; unexpected: {unexpected}"
        )

    def check(path: Path) -> tuple[str, int, str]:
        want = wanted[resolve(path)]
        size, digest = path.stat().st_size, _sha256(path)
        if size != want["bytes"] or digest != want["sha256"]:
            raise BuildError(f"pita: {path.name} does not match its recorded size and SHA-256")
        return path.relative_to(root).as_posix(), size, digest

    verified = store.map_reads(check, parquets, preserve=(BuildError,))
    input_digest = "sha256:" + digest_hex(*[f"{k}|{n}|{d}" for k, n, d in verified])
    view = {"level": s.level, "max_images": s.max_images, "dev_fraction": s.dev_fraction, "seed": s.seed}
    stage_hash = "sha256:" + digest_hex(FORMAT_VERSION, json.dumps(view, sort_keys=True), out_prefix)
    shard = shard_id_for(s.source_id)
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    crawl = f"{out_prefix}/{s.source_id}"
    if verdict.done and verdict.state is not None:
        done = read_rows(store, verdict.state, DEFECT_FILE)
        if all(store.stat(f"{crawl}/{r['occurrence_id']['relative_path']}") is not None for r in done):
            return {"source_id": s.source_id, "status": "resumed", "rows": len(done), "crawl": crawl}
    ids: list[tuple[int, int]] = []  # (file index, row index) of every row, in file order
    keys: list[Any] = []
    for fi, path in enumerate(parquets):
        table = pq.read_table(path, columns=["image_id"])
        for ri, value in enumerate(table.column("image_id").to_pylist()):
            ids.append((fi, ri))
            keys.append(value)
    if len(set(keys)) != len(keys):
        raise BuildError("pita: image_id is not unique across the files")
    chosen = Stream(s.seed, "pita-sample").sample(list(range(len(ids))), min(s.max_images, len(ids)))
    picked = {keys[i]: ids[i] for i in chosen}
    records: list[tuple[str, dict[str, Any], str]] = []
    first_with_content: dict[str, str] = {}
    for fi, path in enumerate(parquets):
        want_rows = {ri for (f, ri) in picked.values() if f == fi}
        if not want_rows:
            continue
        handle = pq.ParquetFile(path)
        offset = 0
        for group in range(handle.num_row_groups):
            n = handle.metadata.row_group(group).num_rows
            hit = [r - offset for r in want_rows if offset <= r < offset + n]
            if hit:
                table = handle.read_row_group(group, columns=["image", "image_id", "category_id"])
                for r in sorted(hit):
                    image_id, category = (
                        table.column("image_id")[r].as_py(),
                        table.column("category_id")[r].as_py(),
                    )
                    data = table.column("image")[r].as_py()["bytes"]
                    with Image.open(io.BytesIO(data)) as im:
                        ext = format_extension(str(im.format))
                    rel = f"{image_id}{ext}"
                    with store.open_writer(f"{crawl}/{rel}") as writer:
                        writer.write(data)
                        writer.commit()
                    content_sha = hashlib.sha256(data).hexdigest()
                    first_with_content.setdefault(content_sha, str(image_id))
                    prov = {
                        "benchmark": "pita",
                        "source_file": parquets[fi].relative_to(root).as_posix(),
                        "image_id": image_id,
                        "category_id": category,
                        "sha256": content_sha,
                    }
                    records.append((rel, prov, content_sha))
            offset += n
    side = split_groups(list(first_with_content.values()), s.dev_fraction, Stream(s.seed, "pita-split"))
    strength = json.dumps({"benchmark": "pita"}, sort_keys=True)
    rows = [
        _row(
            s.source_id,
            rel,
            "watermark",
            s.level,
            strength,
            prov,
            side[first_with_content[sha]],
            first_with_content[sha],
            s.seed,
        )
        for rel, prov, sha in records
    ]
    report = {
        "source_id": s.source_id,
        "benchmark": "pita",
        "images_total": len(ids),
        "images_used": len(rows),
        "crawl": crawl,
        "split_groups": {k: sum(1 for v in side.values() if v == k) for k in ("dev", "test")},
    }
    _commit(store, s.source_id, stage_hash, input_digest, rows, report)
    return {"source_id": s.source_id, "status": "built", "rows": len(rows), "crawl": crawl}


def import_benchmarks(
    gt: GroundTruthSettings, settings: BenchmarkSettings, store: Storage, project_root: Path
) -> list[dict[str, Any]]:
    """Import every configured benchmark (one shard per source id). Reads under `data/datasets/` only."""
    gold_root = resolve_gold_root(gt, project_root)
    prefix = check_output_root(gt, store, gold_root) + "/benchmarks"
    out: list[dict[str, Any]] = []
    if settings.kwentar is not None:
        out.append(import_kwentar(settings.kwentar, store, project_root))
    if settings.pita is not None:
        out.append(import_pita(settings.pita, store, project_root, prefix))
    if settings.unsafebench is not None:
        from .benchmark_nsfw import import_unsafebench

        out.append(import_unsafebench(settings.unsafebench, store, project_root, prefix))
    return out


def read_benchmark_labels(store: Storage, source_id: str) -> list[dict[str, Any]]:
    """The `labels_defect` rows a finished benchmark import committed; refused while it is absent."""
    state = store.read_state(STAGE, shard_id_for(source_id))
    if state is None:
        raise BuildError(
            f"stage {STAGE}: benchmark source {source_id!r} is not imported; run `python -m curation.ground_truth benchmark-import`"
        )
    listed_key(state, DEFECT_FILE)
    return read_rows(store, state, DEFECT_FILE)


__all__ = [
    "BenchmarkSettings",
    "import_benchmarks",
    "read_benchmark_labels",
    "split_groups",
]
