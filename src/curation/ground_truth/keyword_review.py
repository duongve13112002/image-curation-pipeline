"""Review batches of the keyword-visibility question (T-022d, decision 182, R-034, R-007, R-013).

Gold says every image of a folder shows all of that folder's keywords (decision 81), so for a multi-keyword folder gold has no
negative of the form "this own-folder keyword is not visible here". The router's keyword head needs exactly those. This module
picks the gold images of multi-keyword folders and writes sheets that ask an agent, per image and per keyword of its folder,
whether the keyword is visible. The answers are agent labels kept apart from gold (`keyword_agent_labels`); gold is unchanged.

Why not `silver_review`: a silver sheet row lists teacher disagreements (field plus two answers); a keyword question has no
teacher and its options are fixed. Own files beside the S8 and silver ones under `review/<run_id>/`: `keyword-<n>.parquet`
(one row per image, its keywords in order) and `keyword-<n>.<png|jpg>` (the numbered contact sheet). The names match neither
`review.export.BATCH_FILE` nor `silver_review.SILVER_BATCH_FILE`, so the other runners never see them.

Selection (profile values only): the candidates are the `gold_exact` rows of the answer key whose folder has more than one
distinct keyword, in a seeded hash order (`ground_truth.seed`, the order of the silver step). `max_images_per_folder` is applied
first, then `max_images_per_split` to each split on its own, so a cap never starves one split. An image is asked about all its
folder's keywords, so every keyword position is covered by construction.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from curation.review.export import contact_sheet, numbered, read_parquet, review_prefix
from curation.review.settings import ReviewSettings
from curation.storage import Storage

from .errors import SilverError
from .hooks import concept_reference_rows
from .judgment_seal import sheet_digest
from .silver_review import _put, _put_table

KEYWORD_BATCH_FILE = re.compile(
    r"keyword-([0-9]+)\.parquet"
)  # protocol-bound: never matches `batch-<n>.parquet` or `silver-<n>.parquet`
_EXT = {"png": "png", "jpeg": "jpg"}  # protocol-bound: file extension of a contact sheet by format
SPLITS = ("dev", "test")  # protocol-bound: the two splits of the answer key
_S = pa.string()
KEYWORD_BATCH_SCHEMA = pa.schema(
    [
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),  # the number drawn on the thumbnail
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("folder", _S, nullable=False),
        pa.field("keywords", pa.list_(_S), nullable=False),  # distinct, verbatim, in the order asked
        pa.field(
            "exclude_agents", pa.list_(_S), nullable=False
        ),  # always empty: no teacher wrote these labels
        pa.field("keyword_run_id", _S, nullable=False),
        pa.field("sheet_file", _S, nullable=False),  # the key of the contact sheet, relative to the data root
        # `sha256:` + the hash of the contact sheet's bytes at export: the runner checks the copy it shows a judge and the import
        # checks the stored sheet against it, so a sheet replaced under the same key is refused (review round 2)
        pa.field("sheet_sha256", _S, nullable=False),
        # `sha256:` + the hash of the image bytes the sheet shows: the S0 `content_id` of the same file. The fit join compares it, so
        # labels of an image that was replaced under the same path are refused, never attached to the new content
        pa.field("content_id", _S, nullable=False),
    ]
)


class KeywordJudgingError(SilverError):
    """A keyword-judging input or setting is refused (same family as the silver step: a ground-truth refusal)."""


@dataclass(frozen=True)
class KeywordJudgingSettings:
    """`ground_truth.keyword_judging.*` and the seed; each comes from the profile and a missing value is refused."""

    max_images_per_split: int | None
    max_images_per_folder: int | None
    seed: int

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> KeywordJudgingSettings:
        truth = _block(values, "", "ground_truth")
        block = _block(truth, "ground_truth", "keyword_judging")
        seed = _get(truth, "ground_truth", "seed")
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise KeywordJudgingError(f"ground_truth.seed: must be an integer >= 0, got {seed!r}")
        return cls(
            _cap(block, "max_images_per_split"),
            _cap(block, "max_images_per_folder"),
            seed,
        )

    @classmethod
    def from_config(cls, config: Any) -> KeywordJudgingSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        return {
            "max_images_per_split": self.max_images_per_split,
            "max_images_per_folder": self.max_images_per_folder,
            "seed": self.seed,
        }


def _block(values: Mapping[str, Any], path: str, key: str) -> Mapping[str, Any]:
    got = _get(values, path, key)
    if not isinstance(got, Mapping):
        raise KeywordJudgingError(f"{_dotted(path, key)}: must be a mapping, got {got!r}")
    return got


def _get(values: Mapping[str, Any], path: str, key: str) -> Any:
    if key not in values:
        raise KeywordJudgingError(f"{_dotted(path, key)}: missing from the profile")
    return values[key]


def _dotted(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _cap(block: Mapping[str, Any], key: str) -> int | None:
    value = _get(block, "ground_truth.keyword_judging", key)
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
        raise KeywordJudgingError(
            f"ground_truth.keyword_judging.{key}: must be null or an integer >= 1, got {value!r}"
        )
    return value


@dataclass(frozen=True)
class KeywordCandidate:
    source_id: str
    relative_path: str
    split: str
    folder: str
    keywords: tuple[str, ...]  # distinct, in the answer key's order


def sheet_identity(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """(key, `sha256:` hash) of the one contact sheet a keyword batch's rows name. Every row of a batch must name the same sheet,
    and a batch exported before the hash existed is refused, never judged on a sheet nothing pins (review round 2)."""
    identities = {(r.get("sheet_file"), r.get("sheet_sha256")) for r in rows}
    if len(identities) != 1:
        raise KeywordJudgingError(
            f"the rows of batch {rows[0].get('batch_id')!r} do not name one sheet and hash: {sorted(map(str, identities))}"
        )
    key, digest_ = next(iter(identities))
    if not isinstance(key, str) or not isinstance(digest_, str) or not digest_:
        raise KeywordJudgingError(
            f"batch {rows[0].get('batch_id')!r} records no sheet hash (exported before it existed): export again under a new run id"
        )
    return key, digest_


def folder_of(relative_path: str) -> str:
    """The concept folder of an image: the path up to the last `/`, the rule of S0 (`decode/tables.py`)."""
    return relative_path.rpartition("/")[0]


def select_keyword_candidates(
    labels: Sequence[Mapping[str, Any]], settings: KeywordJudgingSettings
) -> tuple[list[KeywordCandidate], dict[str, Any]]:
    """The gold images of multi-keyword folders to ask about (module docstring) and the counts of what was left out."""
    seen: set[tuple[str, str]] = set()
    pool: list[KeywordCandidate] = []
    counts: Counter[str] = Counter()
    for row in concept_reference_rows([dict(r) for r in labels]):
        occ = row["occurrence_id"]
        key = (occ["source_id"], occ["relative_path"])
        if key in seen:
            continue
        seen.add(key)
        split = row["split"]
        if split not in SPLITS:
            raise KeywordJudgingError(
                f"labels_gt row {key} has split {split!r}, expected one of {list(SPLITS)}"
            )
        keywords = tuple(dict.fromkeys(str(k) for k in row["expected_tags"]))
        counts["gold_images"] += 1
        if len(keywords) < 2:
            counts["single_keyword_or_none"] += 1
            continue
        pool.append(KeywordCandidate(key[0], key[1], str(split), folder_of(key[1]), keywords))

    def rank(c: KeywordCandidate) -> str:
        return hashlib.sha256(f"{settings.seed}|{c.source_id}|{c.relative_path}".encode()).hexdigest()

    pool.sort(key=lambda c: (rank(c), c.source_id, c.relative_path))
    per_folder: dict[tuple[str, str, str], int] = defaultdict(int)
    folder_kept: list[KeywordCandidate] = []
    for c in pool:
        f = (c.source_id, c.split, c.folder)
        if settings.max_images_per_folder is not None and per_folder[f] >= settings.max_images_per_folder:
            counts["not_asked_folder_cap"] += 1
            continue
        per_folder[f] += 1
        folder_kept.append(c)
    per_split: dict[str, int] = defaultdict(int)
    kept: list[KeywordCandidate] = []
    for c in folder_kept:
        if settings.max_images_per_split is not None and per_split[c.split] >= settings.max_images_per_split:
            counts["not_asked_split_cap"] += 1
            continue
        per_split[c.split] += 1
        kept.append(c)
    out: dict[str, Any] = {
        "gold_images": counts["gold_images"],
        "single_keyword_or_none": counts["single_keyword_or_none"],
        "multi_keyword_images": len(pool),
        "not_asked_folder_cap": counts["not_asked_folder_cap"],
        "not_asked_split_cap": counts["not_asked_split_cap"],
        "asked": len(kept),
        "asked_by_split": {s: per_split[s] for s in SPLITS},
        "keyword_questions": sum(len(c.keywords) for c in kept),
    }
    return kept, out


@dataclass(slots=True)
class KeywordExport:
    written: list[str] = field(default_factory=list)  # keys of the batch files written now
    images: int = 0
    skipped_in_batch: int = 0  # images already in a keyword batch of this run


def export_keyword_review(
    store: Storage,
    rs: ReviewSettings,
    run_id: str,
    candidates: Sequence[KeywordCandidate],
    read_image: Callable[[str, str], bytes],
) -> KeywordExport:
    """Write the batches of the candidates not yet in a batch of this run, `rs.batch_size` images per batch. The sheet is
    written first and the parquet last: the parquet's existence makes the batch. Idempotent: a rerun writes nothing."""
    prefix = review_prefix(run_id)
    report = KeywordExport()
    held = numbered(store, prefix, KEYWORD_BATCH_FILE)
    sent: set[tuple[str, str]] = set()
    for held_key in held.values():
        table = read_parquet(store, held_key).select(["source_id", "relative_path"])
        sent.update(zip(table["source_id"].to_pylist(), table["relative_path"].to_pylist(), strict=True))
    todo = [
        c
        for c in sorted(candidates, key=lambda c: (c.source_id, c.relative_path))
        if (c.source_id, c.relative_path) not in sent
    ]
    report.skipped_in_batch = len(candidates) - len(todo)
    number = max(held, default=0)
    for start in range(0, len(todo), rs.batch_size):
        number += 1
        chunk = todo[start : start + rs.batch_size]
        sheet_key = f"{prefix}/keyword-{number}.{_EXT[rs.format]}"
        images = [read_image(c.source_id, c.relative_path) for c in chunk]
        sheet = contact_sheet(images, rs)
        sheet_sha256 = sheet_digest(sheet)
        rows = [
            {
                "batch_id": str(number),
                "sheet_index": i + 1,
                "source_id": c.source_id,
                "relative_path": c.relative_path,
                "split": c.split,
                "folder": c.folder,
                "keywords": list(c.keywords),
                "exclude_agents": [],
                "keyword_run_id": run_id,
                "sheet_file": sheet_key,
                "sheet_sha256": sheet_sha256,
                "content_id": "sha256:" + hashlib.sha256(data).hexdigest(),
            }
            for i, (c, data) in enumerate(zip(chunk, images, strict=True))
        ]
        _put(store, sheet_key, sheet)
        parquet_key = f"{prefix}/keyword-{number}.parquet"
        _put_table(store, parquet_key, pa.Table.from_pylist(rows, schema=KEYWORD_BATCH_SCHEMA))
        report.written.append(parquet_key)
        report.images += len(chunk)
    return report
