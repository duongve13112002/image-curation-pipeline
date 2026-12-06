"""Review batch export (R-034, decision 72): the items S8 sent to review become numbered batches an agent CLI judges.

Files, under `review/<run_id>/` of the data root (outside the shard folders, like every review hand-off):
`batch-<n>.parquet` (one row per item) and `batch-<n>.<png|jpg>` (the numbered contact sheet) written here, and
`verdicts-<n>.parquet` written by whoever judged batch `n`; a verdict file always belongs to the batch of the same number.

What goes out: the items of `review_queue` whose status is `pending`, from the current committed `decisions` shards (a stale
shard is refused). A file the decode pass could not describe (`unprocessed`, `too_large`) has no thumbnail: it goes out with
null thumbnail columns and an outlined, labelled cell, and never blocks the others. An item is an occurrence AND its content
(the bytes at a path can change between crawls); an item already in a batch that has no verdict yet is not sent twice; one in an answered batch is sent
again only when its verdict was unusable (`STALE_VERDICT`). `unresolved` items (`unsure`, `refused`) are never re-sent, so a
batch with verdicts is never re-sent (R-034). Each batch carries `exclude_agents[]`: the verbatim `annotator` of the silver
labels of its items, so the dispatcher never gives a scenario item to the agent that wrote its answer key (R-007).

T-NOREVIEW (decision 291): the `flagged` rows (kept in doubt by S8) are never sent as a whole; after the `pending` items
the export adds the run's monitoring sample of them (`monitor.py`, at most `review.monitor_sample_max` per run, counted
over the run's batches), marked `monitor_sample` in the batch rows, and reports the agreement of their verdicts.

T-024: with `review.audit.enabled` the export also writes audit batches of REMOVED occurrences (`audit.py`), after the doubt
batches and never mixed with them; their verdicts are measurement only (see `import_.py`)."""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from PIL import Image, ImageDraw, ImageFont

from curation import cancel
from curation.agent_family import family_key
from curation.bounded_pool import PoolDeadline, ProcessPool
from curation.decision.errors import DecisionInputError
from curation.decision.inputs import DecisionInputs, digest_parts
from curation.decision.run import STALE_VERDICT, committed_shards
from curation.decision.settings import DecisionSettings
from curation.decision.tables import DECISIONS_FILE, OCCURRENCE, QUEUE_FILE, STR_LIST
from curation.decision.verdicts import AGENT, USER, bound_key, effective
from curation.export import ExportSettings
from curation.export.manifest import remove_of
from curation.profile.paths import run_id_problem
from curation.review_paths import BATCH_FILE as BATCH_FILE
from curation.review_paths import BATCH_STEM, DISPATCH, RESERVED_FOLDERS, VERDICT_STEM
from curation.review_paths import VERDICT_FILE as VERDICT_FILE
from curation.storage import Storage
from curation.storage.tables import write_parquet

from .audit import (
    AUDIT,
    AUDIT_COLUMN,
    DUPLICATE_OUTCOME,
    REMOVED_QUEUE,
    REP_SUFFIX,
    UNAUDITABLE_FILE,
    UNAUDITABLE_SCHEMA,
    audit_key,
    is_audit_batch,
    plan_cells,
    removal_strata,
    sample_audit,
    unauditable_rows,
)
from .monitor import Candidate, SampleBuilder, item_key, quality_summary, strata_of
from .settings import ReviewSettings

S = pa.string()
CONCEPT = pa.struct(
    [
        pa.field("source_id", S, nullable=False),
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("folder", S, nullable=False),
        pa.field("keywords", STR_LIST, nullable=False),
        pa.field("description", S),
        pa.field("p_present", pa.float64()),
        pa.field("role", S, nullable=False),  # `own` or `candidate`
    ]
)
BATCH_SCHEMA = pa.schema(
    [
        pa.field("batch_id", S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),  # the number drawn on the thumbnail
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("content_id", S),
        pa.field("cluster_id", S),
        pa.field(
            "thumb_shard", S
        ),  # null with `thumb_offset`: the file has no thumbnail (`unprocessed`, `too_large`)
        pa.field("thumb_offset", pa.int64()),
        pa.field("queue_reason", S, nullable=False),
        pa.field("reasons", STR_LIST, nullable=False),
        pa.field("flags", STR_LIST, nullable=False),
        pa.field("concepts", pa.list_(CONCEPT), nullable=False),
        pa.field("exclude_agents", STR_LIST, nullable=False),
        pa.field("cross_family_check", pa.bool_(), nullable=False),
        # T-NOREVIEW: the item is a monitoring item drawn from the occurrences S8 kept in doubt (never shown to the judge)
        pa.field("monitor_sample", pa.bool_(), nullable=False),
        pa.field("sheet_file", S, nullable=False),  # the key of the contact sheet, relative to the data root
        pa.field(
            "inputs_digest", S, nullable=False
        ),  # of every table S8 read (the decisions the batch was made from)
        # T-024: set on every item of an audit batch (a REMOVED occurrence sent to measure the removal), null on a doubt item
        pa.field(AUDIT_COLUMN, AUDIT),
    ]
)
PENDING, FLAGGED = "pending", "flagged"  # protocol-bound: `review_queue.status`
DECODED = "ok"  # protocol-bound: `files.status` of a decoded file, the only one with a thumbnail
SECOND_JUDGE = "second_judge"  # protocol-bound: `review_queue.status` of an unconfirmed reject (decision 375)
MONITOR_COLUMN = "monitor_sample"
_EXT = {"png": "png", "jpeg": "jpg"}  # protocol-bound: file extension of a contact sheet by format


def review_prefix(run_id: str) -> str:
    problem = run_id_problem(run_id)
    if problem is not None:
        raise DecisionInputError(problem)
    return f"review/{run_id}"


def numbered(store: Storage, prefix: str, pattern: re.Pattern[str]) -> dict[int, str]:
    """`<prefix>/<name>-<n>.<ext>` files directly under the prefix, by number."""
    found: dict[int, str] = {}
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, name = item.key.rpartition("/")
            m = pattern.fullmatch(name)
            if m and folder == prefix:
                found[int(m.group(1))] = item.key
    return found


def read_parquet(store: Storage, key: str) -> pa.Table:
    return pq.read_table(pa.BufferReader(store.backend.read(key)))


def reserved_crosscheck_numbers(store: Storage, prefix: str) -> set[int]:
    """Honor batch numbers reserved before an interrupted crosscheck publication."""
    folder = f"{prefix}/{DISPATCH}"
    result: set[int] = set()
    for page in store.list_pages(folder):
        for item in page.items:
            parent, _, name = item.key.rpartition("/")
            if parent != folder or re.fullmatch(r"crosscheck-[0-9]+\.json", name) is None:
                continue
            try:
                value = json.loads(store.backend.read(item.key))
                number = value["batch"]
            except (ValueError, KeyError, TypeError) as exc:
                raise DecisionInputError(f"{item.key}: invalid crosscheck reservation") from exc
            if not isinstance(number, int) or isinstance(number, bool) or number < 1 or number in result:
                raise DecisionInputError(f"{item.key}: invalid crosscheck batch number")
            result.add(number)
    return result


def verdict_files(
    store: Storage, prefix: str, user_folder: str, *, ignored: list[str] | None = None
) -> Iterator[tuple[str, int, str]]:
    """Discover verdicts in the two exact submission paths and optionally collect ignored candidates."""
    sources = {prefix: AGENT, f"{prefix}/{user_folder}": USER}
    # List from the run prefix so POSIX listing skips linked children, including a linked user folder.
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, filename = item.key.rpartition("/")
            source = sources.get(folder)
            number = VERDICT_FILE.fullmatch(filename)
            if source is not None and number is not None:
                yield source, int(number[1]), item.key
            elif (
                ignored is not None
                and folder.removeprefix(prefix).lstrip("/").partition("/")[0] not in RESERVED_FOLDERS
            ):
                folded = filename.casefold()
                if folded.startswith(f"{VERDICT_STEM}-") and folded.endswith(".parquet"):
                    ignored.append(item.key)


def cross_family_sampled(seed: int, run_id: str, number: int, fraction: float) -> bool:
    """Whether batch `number` of the run goes to a second agent of another family: a pure function of the profile's seed,
    the run and the batch number (no random state), so a rerun samples the same batches."""
    h = hashlib.sha256(f"{seed}|{run_id}|{number}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64 < fraction


def exclude_agents(labels_gt: pa.Table | None, occurrences: Sequence[tuple[str, str]]) -> list[str]:
    """The verbatim `annotator` of every silver label of these occurrences (R-007), sorted, distinct. Mapping an annotator to
    an agent family stays with the dispatcher."""
    if labels_gt is None:
        return []
    want = set(occurrences)
    found: set[str] = set()
    for occ, tier, who in zip(
        labels_gt["occurrence_id"].to_pylist(),
        labels_gt["tier"].to_pylist(),
        labels_gt["annotator"].to_pylist(),
        strict=True,
    ):
        if tier == "silver" and who is not None and (occ["source_id"], occ["relative_path"]) in want:
            found.add(who)
    return sorted(found)


NO_THUMBNAIL = "none"  # protocol-bound: the word drawn in the cell of an item that has no thumbnail


def contact_sheet(
    thumbs: Sequence[bytes | None], rs: ReviewSettings, labels: Sequence[str] | None = None
) -> bytes:
    """One numbered sheet: `rows x cols` cells of `thumb_long_side` pixels, the thumbnail fitted and centred in its cell, its
    number (1-based, the `sheet_index` of the batch row) drawn in the top-left corner on a white box so it reads on any
    image. An item with no thumbnail (`None`) gets an outlined cell that says so, so the judge sees it is empty and not a
    blank image. `labels` (T-024: an audit cell that holds a representative is labelled `<n>R`) replaces the numbers. The
    bytes are a pure function of the thumbnails, the labels and the settings."""
    cell = rs.thumb_long_side
    sheet = Image.new("RGB", (rs.cols * cell, rs.rows * cell), rs.background_rgb)
    font = ImageFont.load_default(size=rs.label_px)
    draw = ImageDraw.Draw(sheet)
    for i, data in enumerate(thumbs):
        x0, y0 = (i % rs.cols) * cell, (i // rs.cols) * cell
        if data is None:
            draw.rectangle((x0, y0, x0 + cell - 1, y0 + cell - 1), outline=(0, 0, 0))
            draw.text((x0 + 2, y0 + cell // 2), NO_THUMBNAIL, fill=(0, 0, 0), font=font)
        else:
            with Image.open(io.BytesIO(data)) as raw:
                tile = raw.convert("RGB")
            tile.thumbnail((cell, cell))
            sheet.paste(tile, (x0 + (cell - tile.width) // 2, y0 + (cell - tile.height) // 2))
        label = str(i + 1) if labels is None else labels[i]
        left, top, right, bottom = draw.textbbox((x0 + 1, y0 + 1), label, font=font)
        draw.rectangle((x0, y0, right + 1, bottom + 1), fill=(255, 255, 255))
        draw.text((x0 + 1, y0 + 1), label, fill=(0, 0, 0), font=font)
    buf = io.BytesIO()
    if rs.format == "jpeg":
        sheet.save(buf, "JPEG", quality=rs.jpeg_quality)
    else:
        sheet.save(buf, "PNG")
    return buf.getvalue()


@dataclass(slots=True)
class ExportReport:
    written: list[str] = field(default_factory=list)  # keys of the batch files written now
    items: int = 0
    skipped_in_batch: int = 0  # pending items already in a batch (unanswered, or answered and usable)
    skipped_unresolved: int = 0  # not pending: `unsure` or `refused` is final for the export
    second_judge_items: int = 0  # unconfirmed rejects sent to another judge now (decision 375)
    no_folder_concept: int = (
        0  # folder-mode items with no route and no concept row for their folder (sent with none)
    )
    warnings: list[str] = field(default_factory=list)
    # T-NOREVIEW: the occurrences kept in doubt not yet in a batch, the monitoring items sent now and before, and the
    # agreement of their verdicts by stratum (monitor.quality_summary)
    monitor_pool: int = 0
    monitor_items: int = 0
    monitor_sent_before: int = 0
    monitor_quality: dict[str, dict[str, Any]] = field(default_factory=dict)
    monitor_reviewed: int = (
        0  # decision 394: chosen items that already have a verdict (any run), so are not sent again
    )
    # T-024: removed occurrences seen (auditable or not), the auditable pool size per removal reason, the audit items sent
    # now and before; decision 395: the removed rows with no thumbnail per reason, never sampled
    audit_pool: int = 0
    audit_strata: dict[str, int] = field(default_factory=dict)
    audit_unauditable: dict[str, int] = field(default_factory=dict)
    audit_items: int = 0
    audit_sent_before: int = 0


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


def _item(r: dict[str, Any]) -> tuple[str, str, str | None]:
    return (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"], r["content_id"])


def _pending(
    store: Storage,
    dsettings: DecisionSettings,
    inputs: DecisionInputs,
    report: ExportReport,
    monitor: SampleBuilder,
    in_batch: set[tuple[str, str, str | None]],
    rs: ReviewSettings,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The `pending` rows and the `second_judge` rows (an unconfirmed reject waiting for another judge, decision 375), each
    sorted; every `flagged` row not yet in a batch goes to the monitoring pool instead."""
    rows: list[dict[str, Any]] = []
    second: list[dict[str, Any]] = []
    for _ref, state in committed_shards(store, dsettings, inputs):
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == QUEUE_FILE)
        for r in store.read_table(state, key).to_pylist():
            if r["status"] == PENDING:
                rows.append(r)
            elif r["status"] == SECOND_JUDGE:
                second.append(r)
            elif r["status"] == FLAGGED:
                item = _item(r)
                if item not in in_batch:
                    key_ = item_key(rs.monitor_sample_seed, item)
                    monitor.add(Candidate(key_, item, strata_of(r["queue_reason"], r["reasons"]), r))
            else:
                report.skipped_unresolved += 1
    for group in (rows, second):
        group.sort(key=lambda r: (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]))
    return rows, second


def _thumb_refs(inputs: DecisionInputs, todo: Sequence[dict[str, Any]]) -> list[tuple[str, int] | None]:
    """The thumbnail of every item, in order; None for a file the decode pass could not describe (`unprocessed`,
    `too_large`: no `features` row, the content id may be null). An `ok` file without a thumbnail is a stale decode table."""
    wanted = {r["content_id"] for r in todo if r["content_id"] is not None}
    keys = {(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]) for r in todo}
    found: dict[str, tuple[str, int]] = {}
    status: dict[tuple[str, str], str] = {}
    for ref in inputs.shards():
        if len(found) == len(wanted) and len(status) == len(keys):
            break
        data = inputs.shard(ref)
        for f in data.files:
            if (f["source_id"], f["relative_path"]) in keys:
                status[(f["source_id"], f["relative_path"])] = f["status"]
        for cid, feat in data.features.items():
            if cid in wanted and cid not in found:
                found[cid] = (feat["thumb_shard"], int(feat["thumb_offset"]))
    out: list[tuple[str, int] | None] = []
    for r in todo:
        key = (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])
        thumb = found.get(r["content_id"]) if r["content_id"] is not None else None
        if thumb is None and status.get(key, DECODED) == DECODED:
            raise DecisionInputError(
                f"{r['content_id'] or key} has no `features` row with a thumbnail (stale decode tables)"
            )
        out.append(thumb)
    return out


def _own_folder_concept(
    occurrence: dict[str, str],
    dsettings: DecisionSettings,
    by_folder: dict[tuple[str, str], int],
    folders: dict[tuple[str, int], tuple[str, str | None]],
    keywords: dict[tuple[str, int], tuple[str, ...]],
) -> dict[str, Any] | None:
    """The concept of the folder that holds a folder-mode item the router never routed (`unprocessed`, `too_large`, an
    unrouted representative): the item has no route to name candidates, but its own folder is its concept (R-011), found
    by folder equality (`files.folder` is the path up to the last `/`, as S2 stores it and S3 names its concepts). Free-style
    items have none. With no concept row for the folder the item goes out with none (counted by the caller). No concept is
    chosen or ranked here: `p_present` is null, the judge decides (R-001, R-002)."""
    source = occurrence["source_id"]
    if dsettings.occurrence_mode(source, occurrence["relative_path"]) != "folder":
        return None  # a free-style item, or a file directly in a folder-mode root (decision 307)
    ordinal = by_folder.get((source, occurrence["relative_path"].rpartition("/")[0]))
    if ordinal is None:
        return None
    folder, description = folders[(source, ordinal)]
    return {
        "source_id": source,
        "concept_ordinal": ordinal,
        "folder": folder,
        "keywords": list(keywords[(source, ordinal)]),
        "description": description,
        "p_present": None,
        "role": "own",
    }


@dataclass(slots=True)
class Unauditable:
    """The removed rows with no thumbnail (decision 395): how many rows, and how many per removal reason."""

    rows: int = 0
    by_stratum: dict[str, int] = field(default_factory=dict)

    def add(self, strata: Sequence[str]) -> None:
        self.rows += 1
        for s in strata:
            self.by_stratum[s] = self.by_stratum.get(s, 0) + 1


def _judged_families(
    judged: dict[tuple[str, str, str | None], set[str]], row: dict[str, Any]
) -> tuple[str, ...]:
    """The agent families that already judged the row, in the one comparison form (`agent_family.family_key`)."""
    return tuple(sorted({family_key(a) for a in judged.get(_item(row), ())}))


def _removed_candidates(
    store: Storage,
    dsettings: DecisionSettings,
    inputs: DecisionInputs,
    export: ExportSettings,
    run_id: str,
    seed: int,
    without: Unauditable,
) -> Iterator[Candidate]:
    """The audit pool, streamed shard by shard: every `decisions` row the export profile removes (see `audit.py`) that an
    image judge can see, keyed for the sampler. `Candidate.row` is the decisions row. A removed row whose decode status is
    not `ok` has no thumbnail (decision 395): it is not yielded and `without` counts it."""
    for ref, state in committed_shards(store, dsettings, inputs):
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == DECISIONS_FILE)
        status: dict[tuple[str, str], str] | None = None
        for r in store.read_table(state, key).to_pylist():
            strata = removal_strata(
                r["outcome"],
                r["reasons"],
                r["flags"],
                removed_outcome=remove_of(r["outcome"], (), export),
                remove_flags=export.remove_flags,
            )
            if not strata:
                continue
            if status is None:  # the decode shard is read once, and only when the shard has a removed row
                status = {(f["source_id"], f["relative_path"]): f["status"] for f in inputs.shard(ref).files}
            item = _item(r)
            if status.get((item[0], item[1]), DECODED) != DECODED:
                without.add(strata)
                continue
            yield Candidate(audit_key(seed, run_id, item), item, strata, r)


def _audit_plan(
    paired: Sequence[bool], families: Sequence[tuple[str, ...]], max_items: int, max_cells: int
) -> list[list[int]]:
    """The audit batches: `plan_cells` within each run of consecutive rows judged by the same families (the rows are sorted
    by them), so no batch bars a family that judged only some of its items."""
    out: list[list[int]] = []
    start = 0
    for end in range(1, len(families) + 1):
        if end == len(families) or families[end] != families[start]:
            out += [[start + j for j in b] for b in plan_cells(paired[start:end], max_items, max_cells)]
            start = end
    return out


def _representatives(inputs: DecisionInputs, cluster_ids: set[str]) -> dict[str, dict[str, Any]]:
    """cluster_id -> the `is_rep` row of `clusters_rep` (occurrence and content of the representative)."""
    if not cluster_ids:
        return {}
    table = inputs.clusters()
    wanted = pa.array(sorted(cluster_ids), S)
    mask = pc.and_(pc.is_in(table["cluster_id"], value_set=wanted), table["is_rep"])
    rows = table.filter(mask).select(["cluster_id", "occurrence_id", "content_id"]).to_pylist()
    return {r["cluster_id"]: r for r in rows}


def _reader_pool(store: Storage, rs: ReviewSettings, clock: PoolDeadline) -> ProcessPool:
    return ProcessPool("review export", clock, rs.workers, store.worker_reader())


def _read_cell(
    store: Storage, ref: tuple[str, int] | None, read: Callable[[Storage, str, int], tuple[str, bytes]]
) -> bytes | None:
    return None if ref is None else read(store, *ref)[1]


def export_review(
    store: Storage,
    dsettings: DecisionSettings,
    rs: ReviewSettings,
    inputs: DecisionInputs,
    run_id: str,
    *,
    labels_gt: pa.Table | None = None,
    export: ExportSettings | None = None,
) -> ExportReport:
    """Write the batches of this run that are still missing; the report names the keys written. With `review.audit.enabled`
    (T-024) `export` (the S9 settings: what the manifest removes) is required and the audit batches go after the doubt
    batches, never mixed with them."""
    from curation.decode import read_thumbnail

    if rs.audit_enabled and export is None:
        raise DecisionInputError(
            "review.audit.enabled needs the export settings (`export.remove.*`) to know what is removed"
        )
    prefix = review_prefix(run_id)
    report = ExportReport()
    held = numbered(store, prefix, BATCH_FILE)
    # Only a damaged trailing, unanswered publication can be reconstructed without renumbering later evidence.
    while held:
        last = max(held)
        try:
            read_parquet(store, held[last])
            break
        except (pa.ArrowInvalid, OSError):
            if any(n == last for _, n, _ in verdict_files(store, prefix, rs.user_folder)):
                raise DecisionInputError(f"{held[last]}: truncated batch has verdict evidence") from None
            del held[last]
    answered: dict[int, set[tuple[str, str]]] = defaultdict(set)
    for _, n, key in verdict_files(store, prefix, rs.user_folder):
        answered[n].update(
            (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])
            for r in read_parquet(store, key).select(["occurrence_id"]).to_pylist()
        )
    # an item is (occurrence, content): the bytes at a path can change, and the new image was never in those batches
    outstanding: set[tuple[str, str, str | None]] = set()
    sent: set[tuple[str, str, str | None]] = set()
    audit_sent: set[tuple[str, str, str | None]] = (
        set()
    )  # T-024: items of earlier audit batches, answered or not
    monitored: list[tuple[tuple[str, str, str | None], list[str]]] = []  # monitoring items of earlier batches
    for n, key in held.items():
        table = read_parquet(store, key)
        if is_audit_batch(
            table
        ):  # an audit item is a removed occurrence: it never joins the doubt-review bookkeeping
            audit_sent.update(_item(r) for r in table.select(["occurrence_id", "content_id"]).to_pylist())
            continue
        cols = ["occurrence_id", "content_id", "queue_reason", "reasons"]
        flags = (
            table[MONITOR_COLUMN].to_pylist()
            if MONITOR_COLUMN in table.column_names
            else [False] * len(table)  # a batch written before T-NOREVIEW holds no monitoring item
        )
        keys = set()
        for r, is_monitor in zip(table.select(cols).to_pylist(), flags, strict=True):
            item = _item(r)
            keys.add(item)
            if is_monitor:
                monitored.append((item, list(strata_of(r["queue_reason"], r["reasons"]))))
        if n in answered:
            sent.update(k for k in keys if (k[0], k[1]) in answered[n])
        else:
            outstanding.update(keys)
    cap = rs.monitor_sample_max
    earlier = dict(monitored)  # item -> strata of the monitoring items already in a batch of the run
    report.monitor_sent_before = len(earlier)
    # fix round 1 F2: the earlier monitoring items go back in as candidates and the sample is chosen with the whole cap,
    # so an export resumed after a partial write chooses what one uninterrupted export chooses (R-031); only the chosen
    # items not yet sent go out, and never more than the cap leaves (a pool that changed between the runs may leave an
    # earlier item unchosen: it still counts)
    monitor = SampleBuilder(cap)
    for item, strata in earlier.items():
        monitor.add(Candidate(item_key(rs.monitor_sample_seed, item), item, tuple(strata)))
    pending, again = _pending(
        store, dsettings, inputs, report, monitor, sent | outstanding | set(earlier), rs
    )
    verdict_rows = inputs.verdicts()
    # decision 394: the monitoring sample is a function of the data and the seed, so an item chosen under another run id
    # that already has a verdict (any judge, any run) keeps its slot in the sample but is never sent again
    reviewed = {bound_key(v) for v in verdict_rows}
    # decision 375: an unconfirmed reject goes to another judge unless a batch holding it is still unanswered. The agents
    # that already judged the item (any verdict, any run) are barred from its new batch through `exclude_agents`, the
    # column the runner and the import already enforce (R-007), so the second judge is never the first judge again
    second = [r for r in again if _item(r) not in outstanding]
    chosen = [c for c in monitor.choose() if c.item not in earlier]
    done_elsewhere = [c for c in chosen if c.item in reviewed]
    fresh = [c for c in chosen if c.item not in reviewed]
    sample = fresh if cap is None else fresh[: max(0, cap - len(earlier))]
    report.monitor_pool = monitor.pool - len(earlier)
    report.monitor_reviewed = len(done_elsewhere)
    if earlier or done_elsewhere:
        counted = [*earlier.items(), *((c.item, list(c.strata)) for c in done_elsewhere)]
        report.monitor_quality = quality_summary(counted, effective(verdict_rows, key=bound_key))
    todo: list[dict[str, Any]] = []
    for r in pending:
        k = _item(r)
        if k in outstanding or (k in sent and STALE_VERDICT not in r["warnings"]):
            report.skipped_in_batch += 1
        else:
            todo.append(r)
    monitor_items = {c.item for c in sample}
    todo += [c.row for c in sample]
    # T-024: the audit sample of the removed occurrences; the chosen set is a pure function of the pool, the seed and the run,
    # so a resumed export chooses what one uninterrupted export chooses and sends only the items not yet in an audit batch
    audit_rows: list[dict[str, Any]] = []
    audit_drawn: dict[tuple[str, str, str | None], tuple[str, ...]] = {}
    if rs.audit_enabled:
        assert export is not None
        without = Unauditable()
        picked = sample_audit(
            _removed_candidates(store, dsettings, inputs, export, run_id, rs.audit_seed, without),
            rs.audit_per_reason_max,
        )
        report.audit_strata, report.audit_unauditable = picked.pool, dict(sorted(without.by_stratum.items()))
        report.audit_pool = picked.total + without.rows
        report.audit_sent_before = len(audit_sent & {c.item for c in picked.chosen})
        audit_drawn = picked.drawn
        audit_rows = [c.row for c in picked.chosen if c.item not in audit_sent]
        # decision 395: the reasons with no thumbnail are written for the report (the same bytes on every export)
        removed = {s: picked.pool.get(s, 0) + n for s, n in without.by_stratum.items()}
        _put_table(
            store,
            f"{prefix}/{UNAUDITABLE_FILE}",
            pa.Table.from_pylist(unauditable_rows(removed, without.by_stratum), schema=UNAUDITABLE_SCHEMA),
        )
    # decision 375 and R-007: the agents that already judged an item (any verdict, any run) are barred from its new batch
    # through `exclude_agents`, the column the runner and the import already enforce, so a second judge is never the first
    # judge again and the audit judge of a removed row is never a family that judged the row
    judged: dict[tuple[str, str, str | None], set[str]] = defaultdict(set)
    want = {_item(r) for r in [*second, *audit_rows]}
    if want:
        for v in verdict_rows:
            if v["source"] == AGENT and v["agent"] is not None and bound_key(v) in want:
                judged[bound_key(v)].add(v["agent"])
    # an audit batch bars the families of ALL its items, so rows with the same judged families share batches (a batch of
    # rows judged by different families would bar every provider)
    silver: dict[tuple[str, str], set[str]] = defaultdict(set)
    if labels_gt is not None:
        for row in labels_gt.select(["occurrence_id", "tier", "annotator"]).to_pylist():
            if row["tier"] == "silver" and row["annotator"] is not None:
                occ = row["occurrence_id"]
                silver[(occ["source_id"], occ["relative_path"])].add(family_key(row["annotator"]))

    def families_of(row: dict[str, Any]) -> tuple[str, ...]:
        item = _item(row)
        return tuple(sorted(set(_judged_families(judged, row)) | silver[(item[0], item[1])]))

    audit_rows.sort(key=families_of)
    if not todo and not second and not audit_rows:
        return report
    # the second-judge items fill batches of their own, so the agents barred for them never bar a first-line item
    second.sort(key=families_of)
    todo = [*second, *todo]
    family_bounds = _audit_plan(
        [False] * len(second), [families_of(r) for r in second], rs.batch_size, rs.rows * rs.cols
    )
    ordinary = todo[len(second) :]
    ordinary_bounds = _audit_plan(
        [False] * len(ordinary), [families_of(r) for r in ordinary], rs.batch_size, rs.rows * rs.cols
    )
    bounds = [(group[0], group[-1] + 1) for group in family_bounds] + [
        (len(second) + group[0], len(second) + group[-1] + 1) for group in ordinary_bounds
    ]
    report.second_judge_items = len(second)
    # v2 (T-NOREVIEW): the batches also carry the monitoring sample of the occurrences kept in doubt
    digest = digest_parts("review.export.v2", inputs.global_digest(), dsettings.stage_hash)
    audit_digest = digest_parts(
        "review.audit.v1",
        inputs.global_digest(),
        dsettings.stage_hash,
        export.stage_hash if export is not None else "",
        str(rs.audit_per_reason_max),
        str(rs.audit_seed),
    )
    reps = _representatives(
        inputs, {r["cluster_id"] for r in audit_rows if r["outcome"] == DUPLICATE_OUTCOME and r["cluster_id"]}
    )
    # a duplicate is shown with its representative only when the sheet has room for the pair (two cells); with a one-cell
    # grid it is judged alone and the representative's thumbnail is never resolved (T-024 P3)
    paired = [
        r["cluster_id"] in reps and r["outcome"] == DUPLICATE_OUTCOME and rs.rows * rs.cols >= 2
        for r in audit_rows
    ]
    rep_rows = [
        {
            "occurrence_id": reps[r["cluster_id"]]["occurrence_id"],
            "content_id": reps[r["cluster_id"]]["content_id"],
        }
        for r, pair in zip(audit_rows, paired, strict=True)
        if pair
    ]
    all_refs = _thumb_refs(inputs, [*todo, *audit_rows, *rep_rows])
    thumbs = all_refs[: len(todo)]
    audit_refs = all_refs[len(todo) : len(todo) + len(audit_rows)]
    rep_refs = iter(all_refs[len(todo) + len(audit_rows) :])
    folders, keywords = inputs.concept_folders(), inputs.concept_keywords()
    by_folder = {(src, folder): ordinal for (src, ordinal), (folder, _) in folders.items()}
    routes: dict[str, dict[str, Any]] = {}
    for table in inputs.routing():
        for row in table.to_pylist():
            routes[row["cluster_id"]] = row
    flag_names: dict[str, list[str]] = defaultdict(list)
    flags = inputs.flags()
    for cid, flag in zip(flags["content_id"].to_pylist(), flags["flag"].to_pylist(), strict=True):
        flag_names[cid].append(flag)
    number = max({*held, *reserved_crosscheck_numbers(store, prefix)}, default=0)

    def check_deadline(boundary: str) -> None:
        cancel.check("review export")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"review export timed out {boundary}")

    def emit(
        number: int,
        chunk: list[dict[str, Any]],
        refs: list[tuple[str, int] | None],
        images: list[bytes | None],
        labels: list[str] | None = None,
    ) -> None:
        """Render and write batch `number` (its sheet, then its table: the table's existence makes the batch). An audit batch
        (rows carrying `audit`) has its own digest and no cross-family check (it measures removals, no second judge)."""
        check_deadline(f"before rendering batch {number}")
        sheet_key = f"{prefix}/{BATCH_STEM}-{number}.{_EXT[rs.format]}"
        occs = [(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]) for r in chunk]
        # decision 375: the families that already judged a second-judge item are barred from its batch
        excluded = sorted(
            {*exclude_agents(labels_gt, occs), *(a for r in chunk for a in judged.get(_item(r), ()))}
        )
        is_audit = bool(chunk) and chunk[0].get(AUDIT_COLUMN) is not None
        cross = not is_audit and cross_family_sampled(
            rs.cross_family_seed, run_id, number, rs.cross_family_fraction
        )
        rows = []
        for i, r in enumerate(chunk):
            route = routes.get(r["cluster_id"]) if r["cluster_id"] is not None else None
            concepts = []
            if route is None:
                own = _own_folder_concept(r["occurrence_id"], dsettings, by_folder, folders, keywords)
                if own is not None:
                    concepts.append(own)
                elif (
                    dsettings.occurrence_mode(
                        r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]
                    )
                    == "folder"
                ):
                    report.no_folder_concept += 1
            else:
                found = []
                if route["concept_ordinal"] is not None:
                    found.append((route["source_id"], route["concept_ordinal"], route["p_present"], "own"))
                found += [
                    (c["source_id"], c["concept_ordinal"], c["p_present"], "candidate")
                    for c in route["candidates"]
                ]
                for src, ordinal, p, role in found:
                    folder, description = folders[(src, ordinal)]
                    concepts.append(
                        {
                            "source_id": src,
                            "concept_ordinal": ordinal,
                            "folder": folder,
                            "keywords": list(keywords[(src, ordinal)]),
                            "description": description,
                            "p_present": p,
                            "role": role,
                        }
                    )
            thumb = refs[i]
            shard, offset = (None, None) if thumb is None else thumb
            rows.append(
                {
                    "batch_id": str(number),
                    "sheet_index": i + 1,
                    "occurrence_id": r["occurrence_id"],
                    "content_id": r["content_id"],
                    "cluster_id": r["cluster_id"],
                    "thumb_shard": shard,
                    "thumb_offset": offset,
                    "queue_reason": r["queue_reason"],
                    "reasons": list(r["reasons"]),
                    "flags": sorted(set(flag_names.get(r["content_id"], ()))),
                    "concepts": concepts,
                    "exclude_agents": excluded,
                    "cross_family_check": cross,
                    MONITOR_COLUMN: _item(r) in monitor_items,
                    "sheet_file": sheet_key,
                    "inputs_digest": audit_digest if is_audit else digest,
                    AUDIT_COLUMN: r.get(AUDIT_COLUMN),
                }
            )
        sheet = contact_sheet(images, rs) if labels is None else contact_sheet(images, rs, labels)
        table = pa.Table.from_pylist(rows, schema=BATCH_SCHEMA)
        check_deadline(f"before publishing batch {number}")
        # Once admitted, finish the sheet/table pair so a timeout leaves a resumable batch.
        _put(store, sheet_key, sheet)
        key = f"{prefix}/{BATCH_STEM}-{number}.parquet"  # written last: its existence makes the batch
        _put_table(store, key, table)
        check_deadline(f"after publishing batch {number}")
        report.written.append(key)
        report.items += len(chunk)
        if is_audit:
            report.audit_items += len(chunk)
        report.monitor_items += sum(1 for r in chunk if _item(r) in monitor_items)

    # T-RESOPT-CONCEPTS (decision 296): one reader pool for the whole export; the thumbnails of the next
    # `review.run.read_ahead_batches` batches are read while the current batch renders, so at most 1 + that many
    # batches of thumbnail bytes are held. The batches, their order and their bytes do not change.
    reads: deque[list[tuple[str, Future[bytes | None]]]] = deque()
    images: list[bytes | None] = []
    deadline = time.monotonic() + rs.timeout_s

    def submit(ref: tuple[str, int] | None, pool: ProcessPool) -> tuple[str, Future[bytes | None]]:
        check_deadline("before submitting a thumbnail read")
        name = "thumbnail placeholder" if ref is None else f"thumbnail {ref[0]}:{ref[1]}"
        return name, pool.submit(name, _read_cell, ref, read_thumbnail)

    with (
        store.lease(),
        ExitStack() as cleanup,
        _reader_pool(store, rs, PoolDeadline(deadline, rs.teardown_timeout_s)) as pool,
    ):
        cleanup.callback(reads.clear)
        cleanup.callback(lambda: images.clear())
        for index, (start, end) in enumerate(bounds):
            for a, b in bounds[index + len(reads) : index + 1 + rs.read_ahead_batches]:
                reads.append([submit(ref, pool) for ref in thumbs[a:b]])
            images = pool.collect(reads.popleft())
            number += 1
            emit(number, todo[start:end], thumbs[start:end], images)
            images.clear()  # fix round 1 (RC2): this batch is gone before the next window is read
        # T-024: the audit batches, one batch in memory at a time. A removed duplicate takes two cells (the item, then its
        # cluster representative labelled `<n>R`) when the sheet has room for the pair.
        families = [families_of(r) for r in audit_rows]
        for members in _audit_plan(paired, families, rs.batch_size, rs.rows * rs.cols):
            chunk, cell_refs, labels = [], [], []
            for slot, i in enumerate(members, start=1):
                r = audit_rows[i]
                rep = reps[r["cluster_id"]] if paired[i] else None
                rep_ref = next(rep_refs) if rep is not None else None  # `rep_rows` is in the same order
                cell_refs.append(audit_refs[i])
                labels.append(str(slot))
                if rep is not None:
                    cell_refs.append(rep_ref)
                    labels.append(f"{slot}{REP_SUFFIX}")
                chunk.append(
                    {
                        "occurrence_id": r["occurrence_id"],
                        "content_id": r["content_id"],
                        "cluster_id": r["cluster_id"],
                        "queue_reason": REMOVED_QUEUE,
                        "reasons": list(r["reasons"]),
                        AUDIT_COLUMN: {
                            "strata": list(audit_drawn[_item(r)]),
                            "outcome": r["outcome"],
                            "rep_content_id": None if rep is None else rep["content_id"],
                            "rep_thumb_shard": None if rep_ref is None else rep_ref[0],
                            "rep_thumb_offset": None if rep_ref is None else rep_ref[1],
                        },
                    }
                )
            images = pool.collect([submit(ref, pool) for ref in cell_refs])
            number += 1
            emit(number, chunk, [audit_refs[i] for i in members], images, labels)
            images.clear()
    if report.no_folder_concept:
        report.warnings.append(
            f"{report.no_folder_concept} folder-mode item(s) without a route have no concept row for their folder: "
            "sent with no concept"
        )
    return report


__all__ = [
    "BATCH_SCHEMA",
    "ExportReport",
    "contact_sheet",
    "cross_family_sampled",
    "exclude_agents",
    "export_review",
    "numbered",
    "review_prefix",
]
