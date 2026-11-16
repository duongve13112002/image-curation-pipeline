"""The per-image label sidecar of the gold set (T-CANDEXT, R-007, R-013): tags an image shows beyond its folder's keywords.

Folder mode gives every image of a folder the folder's keywords and nothing else, so a multi-label dataset (an image of
`cat` that also shows `sofa`) cannot be represented: the candidate `sofa` would count as absent, a false negative made
by construction. The sidecar is a Parquet table, one row per (image, tag): `relative_path` (`folder/name`, the gold
occurrence), `tag` (a keyword of some gold folder, verbatim), `label` (1 present, -1 absent, 0 unknown). The builder
turns 1 into `known_present_tags` and 0 into `unknown_tags` of that image's answer-key row; -1 changes nothing (a tag
that is neither present nor unknown is absent by construction). 0 stays unknown and is never counted as a negative (R-007).

`ground_truth.gold_labels.file` names the file (project-relative, links resolved); its SHA-256 enters the scenario stage
hash only when the key is set, so every scenario built without it keeps its id and hash.
"""

from __future__ import annotations

import hashlib
import io
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from curation.fspath import is_under, resolve

from .errors import GroundTruthConfigError
from .gold import GoldSet

# protocol-bound: the label codes of the PASCAL VOC devkit (section 10.1.2) and the columns of the sidecar table
LABEL_PRESENT, LABEL_ABSENT, LABEL_UNKNOWN = 1, -1, 0
LABEL_CODES = (LABEL_PRESENT, LABEL_ABSENT, LABEL_UNKNOWN)
COL_PATH, COL_TAG, COL_LABEL = "relative_path", "tag", "label"
SCHEMA = pa.schema(
    [
        pa.field(COL_PATH, pa.string(), nullable=False),
        pa.field(COL_TAG, pa.string(), nullable=False),
        pa.field(COL_LABEL, pa.int8(), nullable=False),
    ]
)
MAX_BYTES = 256 * 1024 * 1024  # protocol-bound: a bounded read of the sidecar (a few short rows per image)


@dataclass(frozen=True)
class ImageLabels:
    present: tuple[str, ...]
    unknown: tuple[str, ...]


def parse_rows(rows: Iterable[tuple[object, object, object]], where: str) -> dict[str, ImageLabels]:
    """(path, tag, label) rows -> labels per image. Refused: a non-text or empty path or tag, a label outside 1, -1, 0
    (a bool or float is not a label), a (path, tag) listed twice. Absent rows (-1) are checked and then dropped."""
    seen: set[tuple[str, str]] = set()
    present: dict[str, list[str]] = defaultdict(list)
    unknown: dict[str, list[str]] = defaultdict(list)
    for path, tag, label in rows:
        if not isinstance(path, str) or not path or not isinstance(tag, str) or not tag:
            raise GroundTruthConfigError(f"{where}: a relative_path or tag is empty or not text")
        if isinstance(label, bool) or not isinstance(label, int) or label not in LABEL_CODES:
            raise GroundTruthConfigError(
                f"{where}: label {label!r} for {path!r}/{tag!r} is not one of {list(LABEL_CODES)} (1 present, -1 absent, 0 unknown)"
            )
        if (path, tag) in seen:
            raise GroundTruthConfigError(f"{where}: {path!r} lists the tag {tag!r} twice")
        seen.add((path, tag))
        if label == LABEL_PRESENT:
            present[path].append(tag)
        elif label == LABEL_UNKNOWN:
            unknown[path].append(tag)
    return {
        p: ImageLabels(tuple(present.get(p, ())), tuple(unknown.get(p, ()))) for p in {*present, *unknown}
    }


def labels_table(rows: Iterable[tuple[str, str, int]]) -> pa.Table:
    """The sidecar table of (path, tag, label) rows, in the order given."""
    data = list(rows)
    return pa.table(
        {
            COL_PATH: [r[0] for r in data],
            COL_TAG: [r[1] for r in data],
            COL_LABEL: pa.array([r[2] for r in data], type=pa.int8()),
        },
        schema=SCHEMA,
    )


def labels_path(project_root: Path, rel: str) -> Path:
    """`<project root>/<rel>` with links resolved; refused when it leaves the project root."""
    root = resolve(project_root)
    target = resolve(root / rel)
    if not is_under(target, root):
        raise GroundTruthConfigError(
            f"ground_truth.gold_labels.file: {rel!r} resolves (links included) outside the project root"
        )
    return target


def read_gold_labels(project_root: Path, rel: str) -> tuple[dict[str, ImageLabels], str]:
    """(labels per image, SHA-256 of the file bytes). Refused: a missing or oversized file, not the sidecar table."""
    where = f"ground_truth.gold_labels.file ({rel})"
    path = labels_path(project_root, rel)
    if not path.is_file():
        raise GroundTruthConfigError(f"{where}: the file does not exist")
    if path.stat().st_size > MAX_BYTES:
        raise GroundTruthConfigError(f"{where}: larger than {MAX_BYTES} bytes")
    data = path.read_bytes()
    try:
        table = pq.read_table(io.BytesIO(data))
    except (pa.ArrowException, OSError, ValueError) as exc:
        raise GroundTruthConfigError(f"{where}: not a Parquet table: {exc}") from exc
    for name, ok in (
        (COL_PATH, pa.types.is_string),
        (COL_TAG, pa.types.is_string),
        (COL_LABEL, pa.types.is_integer),
    ):
        if name not in table.column_names or not ok(table.schema.field(name).type):
            raise GroundTruthConfigError(f"{where}: needs a column {name!r} of the right type")
    rows = zip(
        table.column(COL_PATH).to_pylist(),
        table.column(COL_TAG).to_pylist(),
        table.column(COL_LABEL).to_pylist(),
        strict=True,
    )
    return parse_rows(rows, where), "sha256:" + hashlib.sha256(data).hexdigest()


def check_against_gold(labels: Mapping[str, ImageLabels], gold: GoldSet, where: str) -> None:
    """Every labelled path is an image of the gold set and every tag a keyword of some gold folder; a tag that is already a
    keyword of the image's own folder may only be present (gold says the whole folder shows it, decision 81)."""
    owner = {img.rel: f for f in gold.folders for img in f.images}
    vocabulary = {k for f in gold.folders for k in f.keywords}
    for path, item in sorted(labels.items()):
        folder = owner.get(path)
        if folder is None:
            raise GroundTruthConfigError(f"{where}: {path!r} is not an image of the gold set")
        for tag in (*item.present, *item.unknown):
            if tag not in vocabulary:
                raise GroundTruthConfigError(
                    f"{where}: tag {tag!r} of {path!r} is not a keyword of any gold folder"
                )
        clash = sorted(set(item.unknown) & set(folder.keywords))
        if clash:
            raise GroundTruthConfigError(
                f"{where}: {path!r} lists its own folder's keyword {clash} as unknown; the folder says it is present"
            )


def merge_tags(
    known: tuple[str, ...], unknown: tuple[str, ...], extra: ImageLabels | None
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The row's known and unknown tags plus the sidecar's: a tag known present is never also unknown."""
    if extra is None:
        return known, unknown
    merged_known = tuple(dict.fromkeys((*known, *extra.present)))
    merged_unknown = tuple(t for t in dict.fromkeys((*unknown, *extra.unknown)) if t not in merged_known)
    return merged_known, merged_unknown
