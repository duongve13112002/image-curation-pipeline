"""Review batches of the silver disagreements (G step 3: "disagreement goes to agent review", R-034, decision 72).

Why not `review.export_review`: that function exports the items S8 queued (`review_queue`, concept candidates and
keyword verdicts); a disagreement about a watermark or blur level is a question about the image, not a concept, and its
answer is a label, not a keep/reject verdict. So this module writes batches of its own beside the S8 ones, reusing the
review helpers that are not specific to S8 (`review_prefix`, `contact_sheet`, `numbered`, `ReviewSettings`) and leaving
`review/` untouched (T-022a piece 2, confirmed by decision 167).

Files under `review/<run_id>/` of the data root: `silver-<n>.parquet` (one row per image, listing its disagreeing fields)
and `silver-<n>.<png|jpg>` (the numbered contact sheet). The names do not match `review.export.BATCH_FILE`, so the S8
export and the verdict import never see them. The agent judge and import of T-022c (`silver_judge`,
`silver_agent_labels`) read them; a disagreeing field is excluded from every fit and counted unless a fit asks for the
agent labels. Each row lists `exclude_agents`: the annotator of the teacher
whose answers differed, so the dispatcher never gives an item to the agent that wrote it (R-007).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from curation.review.export import contact_sheet, numbered, read_parquet, review_prefix
from curation.review.settings import ReviewSettings
from curation.storage import Storage
from curation.storage.tables import write_parquet

from .judgment_seal import sheet_digest

SILVER_BATCH_FILE = re.compile(
    r"silver-([0-9]+)\.parquet"
)  # protocol-bound: never matches `batch-<n>.parquet`
_EXT = {"png": "png", "jpeg": "jpg"}  # protocol-bound: file extension of a contact sheet by format
_S = pa.string()
DISAGREEMENT = pa.struct(
    [
        pa.field("field", _S, nullable=False),
        pa.field("answer_forward", _S, nullable=False),
        pa.field("answer_reverse", _S, nullable=False),
    ]
)
SILVER_BATCH_SCHEMA = pa.schema(
    [
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),  # the number drawn on the thumbnail
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keywords", pa.list_(_S), nullable=False),
        pa.field("disagreements", pa.list_(DISAGREEMENT), nullable=False),
        pa.field("exclude_agents", pa.list_(_S), nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("sheet_file", _S, nullable=False),  # the key of the contact sheet, relative to the data root
        pa.field("sheet_sha256", _S, nullable=False),
    ]
)


@dataclass(slots=True)
class SilverExport:
    written: list[str] = field(default_factory=list)  # keys of the batch files written now
    images: int = 0
    skipped_in_batch: int = 0  # images already in a silver batch of this run


def _put(store: Storage, key: str, data: bytes) -> None:
    writer = store.open_writer(key)
    try:
        writer.write(data)
        writer.commit()
    except BaseException:
        writer.abort()
        raise


def _put_table(store: Storage, key: str, table: pa.Table) -> None:
    writer = store.open_writer(key)
    try:
        write_parquet(writer, table)
        writer.commit()
    except BaseException:
        writer.abort()
        raise


def export_silver_review(
    store: Storage,
    rs: ReviewSettings,
    run_id: str,
    items: Sequence[Mapping[str, Any]],
    read_image: Callable[[str, str], bytes],
) -> SilverExport:
    """Write the batches of the disagreements not yet in a batch of this run, `rs.batch_size` images per batch. The sheet
    is written first and the parquet last: the parquet's existence makes the batch. Idempotent: a rerun writes nothing."""
    prefix = review_prefix(run_id)
    report = SilverExport()
    held = numbered(store, prefix, SILVER_BATCH_FILE)
    sent: set[tuple[str, str]] = set()
    for held_key in held.values():
        table = read_parquet(store, held_key).select(["source_id", "relative_path"])
        sent.update(zip(table["source_id"].to_pylist(), table["relative_path"].to_pylist(), strict=True))
    by_image: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for item in items:
        by_image[(item["source_id"], item["relative_path"])].append(item)
    todo = [k for k in sorted(by_image) if k not in sent]
    report.skipped_in_batch = len(by_image) - len(todo)
    number = max(held, default=0)
    for start in range(0, len(todo), rs.batch_size):
        number += 1
        chunk = todo[start : start + rs.batch_size]
        sheet_key = f"{prefix}/silver-{number}.{_EXT[rs.format]}"
        images = [read_image(source, path) for source, path in chunk]
        sheet = contact_sheet(images, rs)
        sheet_sha256 = sheet_digest(sheet)
        rows = []
        for i, key in enumerate(chunk):
            group = by_image[key]
            first = group[0]
            rows.append(
                {
                    "batch_id": str(number),
                    "sheet_index": i + 1,
                    "source_id": key[0],
                    "relative_path": key[1],
                    "split": first["split"],
                    "keywords": list(first["keywords"]),
                    "disagreements": [
                        {
                            "field": g["field"],
                            "answer_forward": g["answer_forward"],
                            "answer_reverse": g["answer_reverse"],
                        }
                        for g in sorted(group, key=lambda g: g["field"])
                    ],
                    "exclude_agents": sorted({g["annotator"] for g in group}),
                    "silver_run_id": run_id,
                    "sheet_file": sheet_key,
                    "sheet_sha256": sheet_sha256,
                }
            )
        _put(store, sheet_key, sheet)
        parquet_key = f"{prefix}/silver-{number}.parquet"
        _put_table(store, parquet_key, pa.Table.from_pylist(rows, schema=SILVER_BATCH_SCHEMA))
        report.written.append(parquet_key)
        report.images += len(chunk)
    return report
