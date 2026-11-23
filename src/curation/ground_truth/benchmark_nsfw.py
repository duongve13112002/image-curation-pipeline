"""UnsafeBench as an NSFW label source for `benchmark-import` (T-NSFWFIT, decision 228; R-004, R-007, R-009).

UnsafeBench labels every image `Safe` or `Unsafe` and gives a category; it never grades a level. The profile's
`label_rules` map a (category, safety label) pair to a target of the NSFW fit: `none`, `nsfw_suggestive` (read as "at
least suggestive": the fit's suggestive flag already counts suggestive plus explicit) or `exclude` (no label, the image
is not scored). A rule that names `nsfw_explicit` is refused, because a binary label cannot show that split. No category
or label name is in this module; they are profile data.

The importer reads the two parquet files read only, verifies each against the recorded size and SHA-256, and writes only
under `data_root`: the images as `<sha256>.<ext>` files (the identity of an image is its bytes) and one
`labels_defect.parquet` (field `nsfw`, level = target) per source id, resumable like the other benchmarks.

Leakage rules (the dataset's own split stays: the `dev` file and the `test` file of the profile): inside one split
identical bytes are one image (all copies are dropped when their rule targets differ); a `test` row whose bytes or
prompt also occur in the `dev` file is purged. Near-duplicates are not checked here (`not_run`, reported).
"""

from __future__ import annotations

import hashlib
import io
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from PIL import Image

from curation.storage import Storage, shard_id_for

from .benchmarks import STAGE, _bad, _commit, _project_path, _row, _sha256, _under_project
from .build import DEFECT_FILE, read_rows
from .config import only_keys, v_enum, v_text
from .errors import BuildError, GroundTruthConfigError
from .rng import digest_hex
from .transforms import format_extension

FORMAT_VERSION = "bench-nsfw-1"  # artifact-bound: changes when this importer's row layout or rules change
FIELD = "nsfw"  # protocol-bound: `labels_defect.field` of the NSFW benchmark rows
BENCHMARK = "unsafebench"  # protocol-bound: `provenance.benchmark`
SIDES = ("dev", "test")  # protocol-bound: the split sides of `labels_defect.split`
NONE_TARGET = "none"  # protocol-bound: the fit's `none` class (contracts/README.md#enums)
POSITIVE_TARGET = "nsfw_suggestive"  # protocol-bound: the fit's "at least suggestive" flag
EXCLUDE_TARGET = "exclude"  # protocol-bound: a rule target that writes no label
EXPLICIT_TARGET = "nsfw_explicit"  # protocol-bound: named only to be refused
SEED = 0  # protocol-bound: `labels_defect.seed` is required; the import is deterministic and samples nothing


@dataclass(frozen=True)
class SideFile:
    path: str  # project-relative parquet file
    manifest_file: str  # the `file` value of its entry in the manifest


@dataclass(frozen=True)
class Columns:
    image: str  # struct column with a `bytes` field
    safety_label: str
    category: str
    group_text: str  # the prompt or caption: images of one prompt are one split group
    origin: str  # provenance only (where the image came from)


@dataclass(frozen=True)
class Rule:
    category: str | None  # None matches every category (the rules are tried in order)
    safety_label: str
    target: str


@dataclass(frozen=True)
class UnsafeBenchSettings:
    source_id: str
    manifest: str
    files: Mapping[str, SideFile]  # side (`dev`, `test`) -> file
    columns: Columns
    rules: tuple[Rule, ...]

    def view(self) -> dict[str, Any]:
        """Every value that changes the labels or the extracted files (hashed into the stage hash)."""
        return {
            "files": {k: [v.path, v.manifest_file] for k, v in self.files.items()},
            "columns": [getattr(self.columns, k) for k in Columns.__dataclass_fields__],
            "rules": [[r.category, r.safety_label, r.target] for r in self.rules],
        }


def parse_unsafebench(block: Any, path: str) -> UnsafeBenchSettings:
    only_keys(block, path, ("source_id", "manifest", "files", "columns", "label_rules"))
    files_block = only_keys(block["files"], f"{path}.files", SIDES)
    files: dict[str, SideFile] = {}
    for side in SIDES:
        p = f"{path}.files.{side}"
        entry = only_keys(files_block[side], p, ("path", "manifest_file"))
        files[side] = SideFile(
            _project_path(entry["path"], f"{p}.path"), v_text(entry["manifest_file"], f"{p}.manifest_file")
        )
    if files["dev"].path == files["test"].path:
        raise _bad(f"{path}.files", "the dev and the test file must differ")
    cols = only_keys(
        block["columns"], f"{path}.columns", ("image", "safety_label", "category", "group_text", "origin")
    )
    columns = Columns(*(v_text(cols[k], f"{path}.columns.{k}") for k in Columns.__dataclass_fields__))
    names = [getattr(columns, k) for k in Columns.__dataclass_fields__]
    if len(set(names)) != len(names):
        raise _bad(f"{path}.columns", "the five column names must be distinct")
    raw = block["label_rules"]
    if not isinstance(raw, list) or not raw:
        raise _bad(f"{path}.label_rules", "must be a non-empty list of rules")
    rules: list[Rule] = []
    for i, item in enumerate(raw):
        p = f"{path}.label_rules[{i}]"
        only_keys(item, p, ("category", "safety_label", "target"))
        category = item["category"]
        if category is not None:
            category = v_text(category, f"{p}.category")
        target = item["target"]
        if target == EXPLICIT_TARGET:
            raise _bad(
                f"{p}.target",
                "a binary safety label cannot show a suggestive/explicit split; use "
                f"{POSITIVE_TARGET!r} (at least suggestive), {NONE_TARGET!r} or {EXCLUDE_TARGET!r}",
            )
        rules.append(
            Rule(
                category,
                v_text(item["safety_label"], f"{p}.safety_label"),
                v_enum(NONE_TARGET, POSITIVE_TARGET, EXCLUDE_TARGET)(target, f"{p}.target"),
            )
        )
    pairs = [(r.category, r.safety_label) for r in rules]
    if len(set(pairs)) != len(pairs):
        raise _bad(
            f"{path}.label_rules", "two rules name the same (category, safety_label): the later one is dead"
        )
    targets = {r.target for r in rules}
    if NONE_TARGET not in targets or POSITIVE_TARGET not in targets:
        raise _bad(f"{path}.label_rules", f"needs a rule for {NONE_TARGET!r} and one for {POSITIVE_TARGET!r}")
    return UnsafeBenchSettings(
        v_text(block["source_id"], f"{path}.source_id"),
        _project_path(block["manifest"], f"{path}.manifest"),
        files,
        columns,
        tuple(rules),
    )


def target_of(rules: Sequence[Rule], category: str, label: str) -> str | None:
    """The target of the first rule that matches the pair, or None when no rule does."""
    for r in rules:
        if r.safety_label == label and (r.category is None or r.category == category):
            return r.target
    return None


@dataclass(frozen=True)
class Record:
    side: str
    index: int  # row number inside the side's file
    sha: str  # SHA-256 of the image bytes
    target: str
    category: str
    label: str
    origin: str
    text: str  # prompt or caption
    ext: str


def select(records: Sequence[Record]) -> tuple[list[Record], dict[str, int]]:
    """The rows that become labels, and the count of every row dropped, by reason. Pure.

    Order: copies of one image inside a side (all dropped when their targets differ, else the first row stays), rows
    whose rule target is `exclude`, then `test` rows whose bytes or prompt occur anywhere in the `dev` file."""
    counts = {"conflict": 0, "repeat": 0, "excluded": 0, "purged_bytes": 0, "purged_prompt": 0}
    groups: dict[tuple[str, str], list[Record]] = {}
    for r in sorted(records, key=lambda x: (x.side, x.index)):
        groups.setdefault((r.side, r.sha), []).append(r)
    unique: list[Record] = []
    for copies in groups.values():
        if len({c.target for c in copies}) > 1:
            counts["conflict"] += len(copies)
            continue
        counts["repeat"] += len(copies) - 1
        unique.append(copies[0])
    dev_bytes = {r.sha for r in records if r.side == "dev"}
    dev_prompts = {r.text for r in records if r.side == "dev" and r.text}
    kept: list[Record] = []
    for r in sorted(unique, key=lambda x: (x.side, x.index)):
        if r.target == EXCLUDE_TARGET:
            counts["excluded"] += 1
        elif r.side == "test" and r.sha in dev_bytes:
            counts["purged_bytes"] += 1
        elif r.side == "test" and r.text and r.text in dev_prompts:
            counts["purged_prompt"] += 1
        else:
            kept.append(r)
    return kept, counts


def _group_of(r: Record) -> str:
    """The split group: the prompt when there is one, else the image itself."""
    return digest_hex("prompt", r.text)[:16] if r.text else digest_hex("image", r.sha)[:16]


def _verify(s: UnsafeBenchSettings, store: Storage, project_root: Path) -> list[tuple[str, Path, int, str]]:
    manifest_path = _under_project(project_root, s.manifest, "ground_truth.benchmarks.unsafebench.manifest")
    if not manifest_path.is_file():
        raise GroundTruthConfigError("ground_truth.benchmarks.unsafebench: the manifest file is missing")
    entries = {e["file"]: e for e in json.loads(manifest_path.read_text(encoding="utf-8"))}
    items: list[tuple[str, Path, Any]] = []
    for side in SIDES:
        f = s.files[side]
        path = _under_project(project_root, f.path, f"ground_truth.benchmarks.unsafebench.files.{side}.path")
        if not path.is_file() or path.is_symlink():
            raise GroundTruthConfigError(
                f"ground_truth.benchmarks.unsafebench.files.{side}.path is not a plain file"
            )
        want = entries.get(f.manifest_file)
        if want is None:
            raise GroundTruthConfigError(
                f"ground_truth.benchmarks.unsafebench.files.{side}.manifest_file {f.manifest_file!r} is not in the manifest"
            )
        items.append((side, path, want))

    def check(item: tuple[str, Path, Any]) -> tuple[str, Path, int, str]:
        side, path, want = item
        size, digest = path.stat().st_size, _sha256(path)
        if size != want["size"] or digest != want["sha256"]:
            raise BuildError(f"unsafebench: the {side} file does not match its recorded size and SHA-256")
        return side, path, size, digest

    return store.map_reads(check, items, preserve=(BuildError,))


def _scan(
    s: UnsafeBenchSettings, side: str, path: Path
) -> tuple[list[Record], Counter[str], set[tuple[str, str]]]:
    """Pass 1: every row of one file as a Record (hash of the bytes, target, extension). No bytes are kept."""
    cols = s.columns
    wanted = [cols.image, cols.safety_label, cols.category, cols.group_text, cols.origin]
    handle = pq.ParquetFile(path)
    missing = [c for c in wanted if c not in handle.schema_arrow.names]
    if missing:
        raise BuildError(f"unsafebench: the {side} file has no column(s) {missing}")
    records: list[Record] = []
    seen: Counter[str] = Counter()
    unmatched: set[tuple[str, str]] = set()
    index = 0
    for group in range(handle.num_row_groups):
        table = handle.read_row_group(group, columns=wanted)
        images = table.column(cols.image).to_pylist()
        labels = table.column(cols.safety_label).to_pylist()
        categories = table.column(cols.category).to_pylist()
        texts = table.column(cols.group_text).to_pylist()
        origins = table.column(cols.origin).to_pylist()
        for image, label, category, text, origin in zip(
            images, labels, categories, texts, origins, strict=True
        ):
            index += 1
            seen[side] += 1
            data = image.get("bytes") if isinstance(image, Mapping) else None
            target = target_of(s.rules, str(category), str(label))
            if target is None:
                unmatched.add((str(category), str(label)))
                continue
            if not data:
                seen["no_bytes"] += 1
                continue
            ext = ""
            if target != EXCLUDE_TARGET:
                try:
                    with Image.open(io.BytesIO(data)) as im:
                        ext = format_extension(str(im.format))
                except (OSError, ValueError, BuildError, Image.DecompressionBombError):
                    seen["unreadable"] += 1
                    continue
            records.append(
                Record(
                    side,
                    index - 1,
                    hashlib.sha256(data).hexdigest(),
                    target,
                    str(category),
                    str(label),
                    str(origin),
                    "" if text is None else str(text),
                    ext,
                )
            )
    return records, seen, unmatched


def _extract(
    s: UnsafeBenchSettings, store: Storage, crawl: str, side: str, path: Path, kept: Sequence[Record]
) -> None:
    """Pass 2: write the kept images of one file as `<sha256>.<ext>`; a file already there with the same size stays."""
    want = {r.index: r for r in kept if r.side == side}
    if not want:
        return
    handle = pq.ParquetFile(path)
    offset = 0
    for group in range(handle.num_row_groups):
        n = handle.metadata.row_group(group).num_rows
        hits = sorted(i for i in want if offset <= i < offset + n)
        if hits:
            column = handle.read_row_group(group, columns=[s.columns.image]).column(s.columns.image)
            for i in hits:
                data = column[i - offset].as_py()["bytes"]
                r = want[i]
                if hashlib.sha256(data).hexdigest() != r.sha:
                    raise BuildError(
                        f"unsafebench: row {i} of the {side} file changed between the two passes"
                    )
                key = f"{crawl}/{r.sha}{r.ext}"
                info = store.stat(key)
                if info is not None and info.size == len(data):
                    continue
                with store.open_writer(key) as writer:
                    writer.write(data)
                    writer.commit()
        offset += n


def import_unsafebench(
    s: UnsafeBenchSettings, store: Storage, project_root: Path, out_prefix: str
) -> dict[str, Any]:
    verified = _verify(s, store, project_root)
    input_digest = "sha256:" + digest_hex(*[f"{side}|{size}|{digest}" for side, _, size, digest in verified])
    stage_hash = "sha256:" + digest_hex(FORMAT_VERSION, json.dumps(s.view(), sort_keys=True), out_prefix)
    shard = shard_id_for(s.source_id)
    crawl = f"{out_prefix}/{s.source_id}"
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        done = read_rows(store, verdict.state, DEFECT_FILE)
        if all(store.stat(f"{crawl}/{r['occurrence_id']['relative_path']}") is not None for r in done):
            return {"source_id": s.source_id, "status": "resumed", "rows": len(done), "crawl": crawl}
    records: list[Record] = []
    rows_seen: Counter[str] = Counter()
    unmatched: set[tuple[str, str]] = set()
    paths = {side: path for side, path, _, _ in verified}
    for side in SIDES:
        got, seen, miss = _scan(s, side, paths[side])
        records += got
        rows_seen.update(seen)
        unmatched |= miss
    if unmatched:
        raise BuildError(
            f"unsafebench: no ground_truth.benchmarks.unsafebench.label_rules entry for (category, safety_label) {sorted(unmatched)}"
        )
    kept, dropped = select(records)
    for side in SIDES:
        _extract(s, store, crawl, side, paths[side], kept)
    rows: list[dict[str, Any]] = []
    for r in kept:
        rel = f"{r.sha}{r.ext}"
        prov = {
            "benchmark": BENCHMARK,
            "source_file": s.files[r.side].path,
            "row": r.index,
            "sha256": r.sha,
            "category": r.category,
            "safety_label": r.label,
        }
        strength = json.dumps(
            {"benchmark": BENCHMARK, "category": r.category, "safety_label": r.label, "origin": r.origin},
            ensure_ascii=False,
            sort_keys=True,
        )
        rows.append(_row(s.source_id, rel, FIELD, r.target, strength, prov, r.side, _group_of(r), SEED))
    per_class = Counter(f"{r.side}/{r.target}" for r in kept)
    report = {
        "source_id": s.source_id,
        "benchmark": BENCHMARK,
        "rows_read": {k: rows_seen[k] for k in SIDES},
        "dropped": {**dropped, "no_bytes": rows_seen["no_bytes"], "unreadable": rows_seen["unreadable"]},
        "kept": dict(sorted(per_class.items())),
        "crawl": crawl,
        "near_duplicate_check": "not_run",
    }
    _commit(store, s.source_id, stage_hash, input_digest, rows, report)
    return {
        "source_id": s.source_id,
        "status": "built",
        "rows": len(rows),
        "crawl": crawl,
        "dropped": report["dropped"],
    }
