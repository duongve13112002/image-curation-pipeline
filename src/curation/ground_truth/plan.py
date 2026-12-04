"""The plan of one scenario instance: which crawl file comes from which gold file, and its answer-key row.

A scenario function returns a `Plan` and touches nothing on disk. The builder realises the plan (reads, transforms
and writes the files) and turns the rows into `labels_gt`. Names: scenarios that move, mix, rename or add files give
every image an opaque name drawn from the seeded stream, so no name or path reveals the source folder, the original
stem or the label (answer 3 of T-003b); the mapping lives only in the key (`source_occurrence_id`).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .config import FolderModeSettings, GroundTruthSettings
from .gold import GoldFile, GoldFolder, GoldSet
from .gold_labels import ImageLabels
from .rng import NameSource, Stream
from .split import SplitResult

OPAQUE_HEX_DIGITS = (
    20  # protocol-bound: length of an opaque name; long enough that a collision is not a concern
)
GOLD_SOURCE_ID = "gold"  # protocol-bound: `source_id` of gold occurrences in `source_occurrence_id`
TASK_CONCEPT = "concept"  # protocol-bound: `task` of the builder's rows
NON_IMAGE, KEEP = "non_image", "keep"
# protocol-bound (T-REFINFO B5): the entry role of a scenario's reference image (no row) and the label of the seeded
# child stream that picks them
REFERENCE = "reference"
REJECT_NO_MATCH = ("reject", "no_match")
GOLD_EXACT, GOLD_PARTIAL, CONSTRUCTION_ONLY = "gold_exact", "gold_partial", "construction_only"


@dataclass
class Row:
    """The answer-key content of one crawl file (docs/stages/G-ground-truth.md, Vocabulary)."""

    source_rel: str  # gold occurrence the row derives from
    expected_outcome: str | None
    forbidden: tuple[str, ...]
    expected: tuple[str, ...]
    known: tuple[str, ...]
    unknown: tuple[str, ...]
    certainty: str
    side: str
    split_group: str
    mixed_folder: bool = False
    near_dup_group: str | None = None
    annotator: str = "user"


@dataclass
class DefectLabel:
    """One `labels_defect` row of a crawl file (T-SYNTH): the level of one field, known from how the file was made."""

    field: str  # blur | compression | watermark
    level: str  # `none`, or the level the profile gave the defect entry
    strength: str | None  # canonical JSON of the op and its parameters; None for a negative
    provenance: dict[str, Any]
    source_rel: str  # gold occurrence the file derives from
    side: str
    split_group: str


@dataclass
class Entry:
    dest: str  # relative path inside the crawl, forward slashes
    role: str  # image | side | orphan | concept | csv | reference (T-REFINFO B5: no row)
    source: GoldFile | None = None
    data: bytes | None = (
        None  # bytes given by the plan (rewritten concept file, mapping CSV, transformed image)
    )
    row: Row | None = None  # None for concept files and the mapping CSV (they are never listed, S0)
    defects: tuple[DefectLabel, ...] = ()  # `defect_positives` only; such an entry has no `labels_gt` row


@dataclass
class Plan:
    entries: list[Entry] = field(default_factory=list)
    ops: list[dict[str, Any]] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    skipped_reason: str | None = None


@dataclass
class Ctx:
    settings: GroundTruthSettings
    gold: GoldSet
    split: SplitResult
    labels: Mapping[str, ImageLabels] = field(default_factory=dict)  # T-CANDEXT: sidecar tags by gold `rel`
    labels_digest: str | None = None  # SHA-256 of the sidecar file, None without one

    @property
    def folders(self) -> tuple[GoldFolder, ...]:
        return self.gold.folders

    def side_folders(self, side: str) -> list[GoldFolder]:
        return [f for f in self.gold.folders if self.split.side[f.name] == side]


def count_of(fraction: float, total: int) -> int:
    """How many of `total` a fraction selects: at least one, at most all (rounded to 9 places first so that
    0.3 of 10 is 3, not 4)."""
    if total <= 0:
        return 0
    return max(1, min(total, math.ceil(round(fraction * total, 9))))


def unknown_tags(src: GoldFolder, dest: GoldFolder, ctx: Ctx) -> tuple[str, ...]:
    """Keywords of the receiving folder that gold cannot judge for an image from `src`."""
    fold = ctx.settings.folder_mode.compare.fold
    return tuple(k for k in dest.keywords if fold(k) not in src.folds)


def own_row(ctx: Ctx, folder: GoldFolder, f: GoldFile, *, certainty: str = GOLD_EXACT) -> Row:
    """An untouched gold image in its own folder."""
    return Row(
        source_rel=f.rel,
        expected_outcome=KEEP,
        forbidden=(),
        expected=folder.keywords,
        known=folder.keywords,
        unknown=(),
        certainty=certainty,
        side=ctx.split.side[folder.name],
        split_group=ctx.split.group[folder.name],
    )


def foreign_row(
    ctx: Ctx, src: GoldFolder, dest: GoldFolder, f: GoldFile, *, certainty: str = GOLD_PARTIAL
) -> Row:
    """A gold image of `src` placed in `dest`: gold knows `K(src)`, not `K(dest) - K(src)`; the outcome is not
    exactly known; reject and no_match are ruled out only when the keyword sets intersect."""
    return Row(
        source_rel=f.rel,
        expected_outcome=None,
        forbidden=REJECT_NO_MATCH if src.folds & dest.folds else (),
        expected=src.keywords,
        known=src.keywords,
        unknown=unknown_tags(src, dest, ctx),
        certainty=certainty,
        side=ctx.split.side[src.name],
        split_group=ctx.split.group[src.name],
        mixed_folder=True,
    )


def non_image_row(ctx: Ctx, folder: GoldFolder, f: GoldFile) -> Row:
    """A side file or orphan non-image file: a technical fact, true by construction."""
    return Row(
        source_rel=f.rel,
        expected_outcome=NON_IMAGE,
        forbidden=(),
        expected=(),
        known=(),
        unknown=(),
        certainty=CONSTRUCTION_ONLY,
        side=ctx.split.side[folder.name],
        split_group=ctx.split.group[folder.name],
        annotator="builder",
    )


@dataclass
class Item:
    """One image of an opaque-named crawl."""

    src: GoldFile
    dest_folder: str  # "" for a flat crawl
    row: Row
    kind: str  # copy | move | transform_copy | split_part
    order: int = 0  # tie-break for several copies of one source
    data: bytes | None = None
    ext: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class FolderOut:
    """A folder of an opaque-named crawl and the concept file it holds (None: no concept file)."""

    concept_name: str | None = None
    concept_source: GoldFile | None = None
    concept_data: bytes | None = None
    csv_metadata: tuple[tuple[str, ...], str] | None = None


def csv_metadata_entry(fm: FolderModeSettings, rows: Mapping[str, tuple[tuple[str, ...], str]]) -> Entry:
    """Encode folder metadata using the configured mapping CSV format."""
    width = max(fm.csv_folder_column, fm.csv_name_column, fm.csv_description_column)

    def cells(folder: str, name: str, description: str) -> list[str]:
        result = [""] * width
        result[fm.csv_folder_column - 1] = folder
        result[fm.csv_name_column - 1] = name
        result[fm.csv_description_column - 1] = description
        return result

    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    if fm.csv_header:
        writer.writerow(cells("folder", "keywords", "description"))
    for name, (keywords, description) in sorted(rows.items()):
        writer.writerow(cells(name, fm.separator.join(keywords), description))
    return Entry(fm.csv_name, "csv", data=buf.getvalue().encode(fm.csv_encoding))


def finish_opaque(
    stream: Stream,
    items: Sequence[Item],
    folders: dict[str, FolderOut],
    *,
    folder_mode: FolderModeSettings | None = None,
    mixed_folders: set[str],
    omitted: Sequence[GoldFile],
    ops: list[dict[str, Any]],
    report: dict[str, Any],
) -> Plan:
    """Turn items into entries with opaque image names; side files and orphans are omitted and listed."""
    names = NameSource(stream.child("names"), OPAQUE_HEX_DIGITS)
    plan = Plan(ops=list(ops), report=report)
    for item in sorted(items, key=lambda i: (i.dest_folder, i.src.rel, i.order)):
        ext = item.ext if item.ext is not None else item.src.suffix
        dest = f"{item.dest_folder}/{names.next()}{ext}" if item.dest_folder else f"{names.next()}{ext}"
        if item.dest_folder in mixed_folders:
            item.row.mixed_folder = True
        plan.entries.append(
            Entry(dest, "image", None if item.data is not None else item.src, item.data, item.row)
        )
        plan.ops.append({"op": item.kind, "source": item.src.rel, "dest": dest, **item.detail})
    for name, out in sorted(folders.items()):
        if out.concept_name is not None:
            plan.entries.append(
                Entry(f"{name}/{out.concept_name}", "concept", out.concept_source, out.concept_data)
            )
    csv_rows = {name: out.csv_metadata for name, out in folders.items() if out.csv_metadata is not None}
    if csv_rows:
        if folder_mode is None:
            raise ValueError("folder mode settings required for CSV metadata")
        plan.entries.append(csv_metadata_entry(folder_mode, csv_rows))
    for f in sorted(omitted, key=lambda x: x.rel):
        plan.ops.append({"op": "omit_side_file", "source": f.rel})
    return plan
