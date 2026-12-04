"""The review batch export: chunking, numbering, the contact sheet, `exclude_agents`, the cross-family sample and the rules
that decide what is sent (never twice, never a stale decision, never an item a verdict has settled)."""

from __future__ import annotations

import io
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from PIL import Image
from s8_helpers import (
    MemInputs,
    cluster_row,
    feature_row,
    file_row,
    jpeg,
    route_row,
    routing_table,
    set_in,
    settings,
    values,
    world,
)

import curation.decode
from curation.decision import DecisionInputError, DecisionNotRun, run_decisions
from curation.review import ReviewSettings, contact_sheet, cross_family_sampled, exclude_agents, export_review
from curation.review.export import BATCH_SCHEMA, read_parquet
from curation.storage import Storage
from stage_helpers import open_store

D = settings()


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`: one coloured JPEG per (shard, offset)."""
    monkeypatch.setattr(
        curation.decode,
        "read_thumbnail",
        lambda store, shard, offset: ("m.jpg", jpeg((offset % 250, 40, 90))),
    )


def rs(**over: Any) -> ReviewSettings:
    v = values()
    for path, value in over.items():
        v = set_in(v, path.replace("__", "."), value)
    return ReviewSettings.from_values(v)


def ready(root: Path) -> tuple[Storage, MemInputs]:
    store, w = open_store(root), world()
    run_decisions(store, D, w, run_id="r1")
    return store, w


def batch_rows(store: Storage, n: int, run: str = "run-a") -> list[dict[str, Any]]:
    return list(read_parquet(store, f"review/{run}/batch-{n}.parquet").to_pylist())


def test_the_queue_becomes_one_numbered_batch_with_its_sheet(root: Path) -> None:
    store, w = ready(root)
    report = export_review(store, D, rs(), w, "run-a")
    assert report.written == ["review/run-a/batch-1.parquet"] and report.items == 2
    rows = batch_rows(store, 1)
    assert [(r["sheet_index"], r["occurrence_id"]["relative_path"]) for r in rows] == [
        (1, "dogs/2.jpg"),
        (2, "free/2.jpg"),
    ]
    dog, free = rows
    assert dog["queue_reason"] == "uncertain_concept" and dog["reasons"] == ["UNCERTAIN_CONCEPT"]
    assert [(c["folder"], c["keywords"], c["role"]) for c in dog["concepts"]] == [("dogs", ["Dog"], "own")]
    assert free["flags"] == ["text_heavy"] and free["concepts"] == [] and free["queue_reason"] == "filter"
    assert {r["batch_id"] for r in rows} == {"1"} and {r["sheet_file"] for r in rows} == {
        "review/run-a/batch-1.png"
    }
    assert pa.Table.from_pylist(rows, schema=BATCH_SCHEMA).schema == BATCH_SCHEMA
    sheet = Image.open(io.BytesIO(store.backend.read("review/run-a/batch-1.png")))
    assert sheet.size == (64, 32) and sheet.format == "PNG"


def test_a_batch_size_below_the_queue_makes_several_batches_numbered_on(root: Path) -> None:
    store, w = ready(root)
    report = export_review(store, D, rs(review__batch_size=1), w, "run-a")
    assert report.written == ["review/run-a/batch-1.parquet", "review/run-a/batch-2.parquet"]
    assert [batch_rows(store, n)[0]["occurrence_id"]["relative_path"] for n in (1, 2)] == [
        "dogs/2.jpg",
        "free/2.jpg",
    ]


def test_an_unanswered_batch_is_not_sent_twice(root: Path) -> None:
    store, w = ready(root)
    export_review(store, D, rs(), w, "run-a")
    again = export_review(store, D, rs(), w, "run-a")
    assert (again.written, again.skipped_in_batch) == ([], 2)
    assert export_review(store, D, rs(), w, "run-b").items == 2  # another run is another folder


@pytest.mark.parametrize("folder", ["", "user/"], ids=["agent", "user"])
def test_an_item_a_verdict_settled_is_not_resent_but_an_unusable_one_is(root: Path, folder: str) -> None:
    store, w = ready(root)
    export_review(store, D, rs(), w, "run-a")
    from curation.review.export import _put_table

    # Test double: a readable verdict table covers every batch occurrence.
    occurrences = [{"occurrence_id": row["occurrence_id"]} for row in batch_rows(store, 1)]
    _put_table(store, f"review/run-a/{folder}verdicts-1.parquet", pa.Table.from_pylist(occurrences))
    assert export_review(store, D, rs(), w, "run-a").skipped_in_batch == 2
    row = _verdict("dogs/2.jpg", "keep", ["Unicorn"])  # a tag that no longer belongs to the run: stale
    if folder:
        row.update(source="user", agent=None)
    w.verdict_rows = [row]
    w.digest = "g1+v"
    run_decisions(store, D, w, run_id="r2")
    resent = export_review(store, D, rs(), w, "run-a")
    assert [r["occurrence_id"]["relative_path"] for r in batch_rows(store, 2)] == [
        "dogs/2.jpg"
    ] and resent.items == 1


def _verdict(path: str, v: str, tags: list[str]) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "a", "relative_path": path},
        "content_id": "c4",  # the content of `dogs/2.jpg` in `world()`
        "batch_id": "1",
        "verdict": v,
        "tags": tags,
        "source": "agent",
        "agent": "judge",
        "model": None,
        "effort": None,
        "prompt_id": None,
        "reason": None,
        "reviewed_at": "2026-11-12T10:00:00+00:00",
        "run_id": "run-a",
        "inputs_digest": "d",
        "stage_hash": "h",
    }


def test_unresolved_items_are_never_resent(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [_verdict("dogs/2.jpg", "unsure", [])]
    summary = run_decisions(store, D, w, run_id="r1")
    assert summary.counts["verdict:unresolved"] == 1
    report = export_review(store, D, rs(), w, "run-a")
    assert (report.items, report.skipped_unresolved) == (1, 1)
    assert [r["occurrence_id"]["relative_path"] for r in batch_rows(store, 1)] == ["free/2.jpg"]


def test_a_stale_decision_is_refused(root: Path) -> None:
    store, w = ready(root)
    w.digest = "g2"
    with pytest.raises(DecisionNotRun):
        export_review(store, D, rs(), w, "run-a")


def test_an_empty_queue_writes_nothing(root: Path) -> None:
    store, w = open_store(root), world()
    w.flag_rows = [r for r in w.flag_rows if r["content_id"] != "c7"]
    w.vlm = [*w.vlm]
    from s8_helpers import vlm_row

    w.vlm.append(vlm_row("C4", "c4", "own", "a", 1, p=0.95))
    run_decisions(store, D, w, run_id="r1")
    assert export_review(store, D, rs(), w, "run-a").written == []


@pytest.mark.parametrize("bad", ["", "a/b", "..", ".hidden", "a b"])
def test_a_run_id_that_cannot_name_a_folder_is_refused(root: Path, bad: str) -> None:
    store, w = ready(root)
    with pytest.raises(DecisionInputError, match="run_id"):
        export_review(store, D, rs(), w, bad)


def test_exclude_agents_lists_the_annotators_of_silver_labels_of_the_batch_only(root: Path) -> None:
    store, w = ready(root)
    labels = pa.Table.from_pylist(
        [
            {
                "occurrence_id": {"source_id": "a", "relative_path": "dogs/2.jpg"},
                "tier": "silver",
                "annotator": "judge-x",
            },
            {
                "occurrence_id": {"source_id": "a", "relative_path": "dogs/2.jpg"},
                "tier": "silver",
                "annotator": "judge-y",
            },
            {
                "occurrence_id": {"source_id": "a", "relative_path": "dogs/2.jpg"},
                "tier": "gold",
                "annotator": "user",
            },
            {
                "occurrence_id": {"source_id": "a", "relative_path": "other.jpg"},
                "tier": "silver",
                "annotator": "judge-z",
            },
            {
                "occurrence_id": {"source_id": "a", "relative_path": "free/2.jpg"},
                "tier": "silver",
                "annotator": None,
            },
        ]
    )
    export_review(store, D, rs(), w, "run-a", labels_gt=labels)
    batches = [batch_rows(store, n) for n in (1, 2)]
    exclusions = {
        r["occurrence_id"]["relative_path"]: r["exclude_agents"] for batch in batches for r in batch
    }
    assert exclusions["dogs/2.jpg"] == ["judge-x", "judge-y"]
    assert exclusions["free/2.jpg"] == []
    assert exclude_agents(None, [("a", "x")]) == []


def test_the_cross_family_sample_is_a_pure_function_of_seed_run_and_number() -> None:
    assert not any(cross_family_sampled(1, "r", n, 0.0) for n in range(50))
    assert all(cross_family_sampled(1, "r", n, 1.0) for n in range(50))
    picks = [cross_family_sampled(1, "r", n, 0.5) for n in range(200)]
    assert picks == [cross_family_sampled(1, "r", n, 0.5) for n in range(200)] and 60 < sum(picks) < 140
    assert picks != [
        cross_family_sampled(2, "r", n, 0.5) for n in range(200)
    ]  # another seed samples other batches


def test_the_sample_reaches_the_batch_rows(root: Path) -> None:
    store, w = ready(root)
    export_review(store, D, rs(review__cross_family_check_fraction=1.0), w, "run-a")
    assert {r["cross_family_check"] for r in batch_rows(store, 1)} == {True}
    export_review(store, D, rs(review__cross_family_check_fraction=0.0), w, "run-b")
    assert {r["cross_family_check"] for r in batch_rows(store, 1, "run-b")} == {False}


# ---- the contact sheet ------------------------------------------------------------------------------------------------------
def test_the_sheet_is_a_pure_function_of_thumbnails_and_settings() -> None:
    thumbs = [jpeg((10, 200, 10)), jpeg((200, 10, 10), (20, 60))]
    assert contact_sheet(thumbs, rs()) == contact_sheet(thumbs, rs())
    assert contact_sheet(thumbs, rs()) != contact_sheet(thumbs[::-1], rs())


def test_the_sheet_layout_follows_the_profile() -> None:
    thumbs = [jpeg((10, 200, 10))] * 3
    settings3 = rs(
        review__contact_sheet__grid=[2, 2],
        review__batch_size=3,
        review__contact_sheet__thumb_long_side=50,
        review__contact_sheet__background_rgb=[1, 2, 3],
        review__contact_sheet__format="jpeg",
        review__contact_sheet__jpeg_quality=95,
    )
    img = Image.open(io.BytesIO(contact_sheet(thumbs, settings3)))
    assert img.format == "JPEG" and img.size == (100, 100)
    px = img.convert("RGB").getpixel((99, 99))  # the fourth cell is empty: the background shows
    assert isinstance(px, tuple) and all(abs(a - b) <= 6 for a, b in zip(px, (1, 2, 3), strict=True))


def test_each_cell_carries_a_number_drawn_on_the_thumbnail() -> None:
    plain = Image.open(
        io.BytesIO(contact_sheet([jpeg((10, 200, 10), (32, 32))], rs(review__contact_sheet__label_px=1)))
    ).convert("RGB")
    big = Image.open(
        io.BytesIO(contact_sheet([jpeg((10, 200, 10), (32, 32))], rs(review__contact_sheet__label_px=16)))
    ).convert("RGB")
    assert plain != big  # the label size is a profile value and changes the drawing
    assert big.getpixel((0, 0)) == (255, 255, 255)  # the white label box in the top-left corner of cell 1


def test_an_unreadable_thumbnail_is_an_error_not_a_blank_cell() -> None:
    with pytest.raises(Exception, match="cannot identify"):
        contact_sheet([b"not an image"], rs())


# ---- an item with no thumbnail (T-012 piece 3 fix round 1, F1) ------------------------------------------------------------------
def test_an_item_without_a_thumbnail_gets_a_labelled_outlined_cell_and_never_blocks_the_sheet() -> None:
    thumbs: list[bytes | None] = [None, jpeg((10, 200, 10), (32, 32))]
    img = Image.open(io.BytesIO(contact_sheet(thumbs, rs()))).convert("RGB")
    assert img.getpixel((0, 0)) == (255, 255, 255)  # the number box of cell 1 is still drawn
    assert img.getpixel((31, 31)) == (0, 0, 0)  # the outline that tells an empty cell from a blank one
    assert img.getpixel((63, 31)) != (0, 0, 0)  # the second cell holds its thumbnail
    assert contact_sheet(thumbs, rs()) == contact_sheet(thumbs, rs())


@pytest.mark.parametrize("status", ["unprocessed", "too_large"])
@pytest.mark.parametrize("content", ["c8", None])
def test_a_queued_file_with_no_thumbnail_is_exported_and_the_others_still_go(
    root: Path, status: str, content: str | None
) -> None:
    """`unprocessed` and `too_large` files go to review (policy) and have no `features` row; the content id may be null."""
    from s8_helpers import file_row

    store, w = open_store(root), world()
    w.data["s1"].files.append(file_row("a", "dogs/9.jpg", content, status=status))
    run_decisions(store, D, w, run_id="r1")
    report = export_review(store, D, rs(review__contact_sheet__grid=[1, 3], review__batch_size=3), w, "run-a")
    assert report.items == 3
    rows = {r["occurrence_id"]["relative_path"]: r for r in batch_rows(store, 1)}
    blind = rows["dogs/9.jpg"]
    assert (blind["thumb_shard"], blind["thumb_offset"], blind["queue_reason"]) == (None, None, status)
    assert blind["content_id"] == content
    # no route, but the file sits in the folder `dogs`: that folder's concept is its own (T-FUP-B, R-011)
    assert [(c["source_id"], c["concept_ordinal"], c["role"], c["p_present"]) for c in blind["concepts"]] == [
        ("a", 1, "own", None)
    ]
    assert blind["concepts"][0]["folder"] == "dogs" and blind["concepts"][0]["keywords"] == ["Dog"]
    assert rows["dogs/2.jpg"]["thumb_shard"] is not None and rows["free/2.jpg"]["thumb_offset"] is not None
    sheet = Image.open(io.BytesIO(store.backend.read("review/run-a/batch-1.png")))
    assert sheet.size == (96, 32)


def test_a_folder_item_without_a_route_lists_its_own_folder_concept_free_style_and_unknown_folders_list_none(
    root: Path,
) -> None:
    """Every no-route kind (`unprocessed`, `too_large`): a folder-mode file gets the concept of its folder, a free-style file
    none, and a folder with no concept row goes out with none and is counted (never a guessed concept)."""
    from s8_helpers import file_row

    store, w = open_store(root), world()
    w.data["s1"].files += [
        file_row("a", "cats/9.jpg", None, status="unprocessed"),
        file_row("a", "birds/9.jpg", "c8", status="too_large"),
        file_row("a", "misc/9.jpg", None, status="unprocessed"),
    ]
    w.data["s2"].files.append(file_row("f", "free/9.jpg", None, status="unprocessed"))
    run_decisions(store, D, w, run_id="r1")
    report = export_review(store, D, rs(review__contact_sheet__grid=[1, 6], review__batch_size=6), w, "run-a")
    rows = {r["occurrence_id"]["relative_path"]: r for r in batch_rows(store, 1)}
    assert [c["concept_ordinal"] for c in rows["cats/9.jpg"]["concepts"]] == [0]
    assert rows["cats/9.jpg"]["concepts"][0]["keywords"] == ["Cat", "Feline"]
    assert [c["concept_ordinal"] for c in rows["birds/9.jpg"]["concepts"]] == [2]
    assert rows["misc/9.jpg"]["concepts"] == [] and rows["free/9.jpg"]["concepts"] == []
    assert report.no_folder_concept == 1 and len(report.warnings) == 1  # the free-style item is not counted


def test_the_own_folder_concept_of_a_nested_folder_is_the_whole_folder_path_not_a_segment(root: Path) -> None:
    """`files.folder` is the path up to the last `/`: `pets/dogs/9.jpg` belongs to the concept `pets/dogs`, not to `pets`
    (the first segment, which is a concept of its own here) and not to a deeper folder that has no concept row."""
    from s8_helpers import file_row

    store, w = open_store(root), world()
    w.keywords |= {("a", 3): ("Hound",), ("a", 4): ("Pet",)}
    w.folders |= {("a", 3): ("pets/dogs", None), ("a", 4): ("pets", None)}
    w.data["s1"].files += [
        file_row("a", "pets/dogs/9.jpg", None, status="unprocessed"),
        file_row("a", "pets/9.jpg", None, status="unprocessed"),
        file_row("a", "pets/dogs/deep/9.jpg", None, status="unprocessed"),
    ]
    run_decisions(store, D, w, run_id="r1")
    report = export_review(store, D, rs(review__contact_sheet__grid=[1, 6], review__batch_size=6), w, "run-a")
    rows = {r["occurrence_id"]["relative_path"]: r for r in batch_rows(store, 1)}
    nested = rows["pets/dogs/9.jpg"]["concepts"]
    assert [(c["concept_ordinal"], c["folder"], c["keywords"], c["role"]) for c in nested] == [
        (3, "pets/dogs", ["Hound"], "own")
    ]
    assert [c["concept_ordinal"] for c in rows["pets/9.jpg"]["concepts"]] == [4]
    assert (
        rows["pets/dogs/deep/9.jpg"]["concepts"] == []
    )  # no ancestor folder stands in for a missing concept row
    assert report.no_folder_concept == 1


def test_an_ok_file_whose_thumbnail_is_missing_is_still_a_stale_decode_table(root: Path) -> None:
    store, w = ready(root)
    del w.data["s1"].features["c4"]  # `dogs/2.jpg` is `ok`: its features row must exist
    with pytest.raises(DecisionInputError, match="no `features` row with a thumbnail"):
        export_review(store, D, rs(), w, "run-a")


# ---- T-RESOPT-CONCEPTS (decision 296): thumbnail read-ahead -------------------------------------------------------
def _exported(base: Path, depth: int) -> dict[str, bytes]:
    root = base / f"d{depth}"
    root.mkdir()
    store, w = ready(root)
    report = export_review(
        store, D, rs(review__batch_size=1, review__run__read_ahead_batches=depth), w, "run-a"
    )
    assert len(report.written) == 2
    files = {
        k: store.backend.read(k) for k in ("review/run-a/batch-1.parquet", "review/run-a/batch-2.parquet")
    }
    files.update({k: store.backend.read(k) for k in ("review/run-a/batch-1.png", "review/run-a/batch-2.png")})
    return files


def test_read_ahead_keeps_every_byte(tmp_path_factory: pytest.TempPathFactory) -> None:
    base = tmp_path_factory.mktemp("ra")
    plain = _exported(base, 0)
    assert _exported(base, 1) == plain and _exported(base, 3) == plain


@pytest.mark.parametrize("depth", [0, 1])
def test_read_ahead_overlaps_the_render(root: Path, monkeypatch: pytest.MonkeyPatch, depth: int) -> None:
    """With read-ahead the next batch's thumbnail is read while the first batch renders; without, never before it."""
    import curation.review.export as export_mod

    reads: list[int] = []
    second_read = threading.Event()

    def read(store: Any, shard: str, offset: int) -> tuple[str, bytes]:
        reads.append(offset)
        if len(reads) == 2:
            second_read.set()
        return "m.jpg", jpeg((offset % 250, 40, 90))

    real_sheet = export_mod.contact_sheet
    seen: list[bool] = []

    def sheet(images: Any, settings_: Any) -> bytes:
        if not seen:  # the first batch: did the second batch's read start? (bounded wait with read-ahead)
            seen.append(second_read.wait(10) if depth else second_read.is_set())
        return real_sheet(images, settings_)

    monkeypatch.setattr(curation.decode, "read_thumbnail", read)
    monkeypatch.setattr(export_mod, "contact_sheet", sheet)
    store, w = ready(root)
    export_review(store, D, rs(review__batch_size=1, review__run__read_ahead_batches=depth), w, "run-a")
    assert seen == [bool(depth)] and len(reads) == 2


# ---- fix round 1, RC2: at most 1 + read_ahead_batches batches of thumbnail bytes are alive at any time ---------------
class _Live:
    """Counts the thumbnail payloads alive (TEST DOUBLE bytes, one per item; batch_size 1, so one per batch)."""

    def __init__(self) -> None:
        self.now = self.peak = 0
        self.lock = threading.Lock()

    def make(self, value: bytes) -> bytes:
        live = self

        class Tracked(bytes):
            def __del__(self) -> None:
                with live.lock:
                    live.now -= 1

        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        return Tracked(value)


class _InlinePool:
    """LABELLED DOUBLE of the reader pool: each read runs at submit, so what is alive depends only on the references
    the export keeps, never on thread timing."""

    def __init__(self, max_workers: int, thread_name_prefix: str = "") -> None:
        del max_workers, thread_name_prefix

    def submit(self, fn: Any, *args: Any) -> Future[Any]:
        done: Future[Any] = Future()
        try:
            done.set_result(fn(*args))
        except BaseException as exc:  # noqa: BLE001 - kept in the future, as the real pool does
            done.set_exception(exc)
        return done

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        del wait, cancel_futures


def _four_batches(
    root: Path, monkeypatch: pytest.MonkeyPatch, inline: bool
) -> tuple[Storage, MemInputs, _Live]:
    """The `world()` queue (dogs/2, free/2) plus two more uncertain dogs with no VLM row: four review items."""
    import curation.review.export as export_mod

    live = _Live()
    monkeypatch.setattr(
        curation.decode,
        "read_thumbnail",
        lambda store, shard, offset: ("m.jpg", live.make(jpeg((offset, 40, 90)))),
    )
    if inline:
        monkeypatch.setattr(export_mod, "ThreadPoolExecutor", _InlinePool)
    store, w = open_store(root), world()
    more = [("dogs/4.jpg", "c8", "C8", 120), ("dogs/5.jpg", "c9", "C9", 130)]
    w.add_shard(
        "a",
        "s3",
        [file_row("a", p, c) for p, c, _, _ in more],
        [feature_row(c, offset=o) for _, c, _, o in more],
    )
    for p, c, cl, _ in more:
        w.cluster_rows.append(cluster_row("a", p, c, cl, ("a", p), True))
    w.routing_tables.append(
        routing_table([route_row(cl, c, "a", p, "uncertain", 1, p=0.5) for p, c, cl, _ in more])
    )
    run_decisions(store, D, w, run_id="r1")
    return store, w, live


@pytest.mark.parametrize(("depth", "inline"), [(0, False), (0, True), (1, True), (2, True)])
def test_read_ahead_holds_at_most_one_plus_depth_batches(
    root: Path, monkeypatch: pytest.MonkeyPatch, depth: int, inline: bool
) -> None:
    store, w, live = _four_batches(root, monkeypatch, inline)
    report = export_review(
        store, D, rs(review__batch_size=1, review__run__read_ahead_batches=depth), w, "run-a"
    )
    assert report.items == 4 and len(report.written) == 4
    assert live.peak == 1 + depth and live.now == 0


def test_a_failed_render_holds_no_thumbnail_once_the_export_raised(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.review.export as export_mod

    store, w, live = _four_batches(root, monkeypatch, inline=True)
    real_sheet, calls = export_mod.contact_sheet, []

    def sheet(images: Any, settings_: Any) -> bytes:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("labelled render failure")
        return real_sheet(images, settings_)

    monkeypatch.setattr(export_mod, "contact_sheet", sheet)
    with pytest.raises(RuntimeError, match="labelled render failure") as failure:
        export_review(store, D, rs(review__batch_size=1, review__run__read_ahead_batches=1), w, "run-a")
    # the traceback (its frames, the batch list the render got) is still alive here
    assert failure.traceback and live.peak == 2 and live.now == 0
