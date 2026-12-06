"""Round 1: the pass index of current shards (P3-1), the redo of committed shards that hold a transient `unprocessed`
row (P3-3) and the bounded read of a file that grew after the listing (P4-1). Real storage layer, `InlinePool` and
`ScriptedPool` are labelled test doubles."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.decode import (
    STAGE,
    IndexStale,
    InlinePool,
    read_current_rows,
    read_index,
    run_decode_pass,
)
from curation.decode import run as run_mod
from curation.decode import shard as shard_mod
from curation.decode.analyse import Analysis, analyse, unknown_facts
from curation.decode.index import INDEX_STAGE, OPEN_DIGEST, index_shard_id, is_open_marker, mark_open
from curation.decode.listing import Entry, list_source, plan_shards
from curation.decode.reading import ReadResult, read_and_hash
from curation.storage import ShardWriter, Storage, StorageSettings

# ---- the pass index ---------------------------------------------------------------------------------------------------


def eight(inp: Path) -> dict[str, bytes]:
    files = {
        f"{d}/{i:02d}.png": h.png(i, size=(40 + i, 30))
        for d, rng in (("b", range(4)), ("c", range(4, 8)))
        for i in rng
    }
    h.write_tree(inp, files)
    return files


def current_paths(store: Storage) -> list[str]:
    return [r["relative_path"] for r in read_current_rows(store, "main")]


def test_the_index_gives_exactly_one_row_per_listed_file_after_an_insertion_and_a_deletion(
    root: Path, inp: Path, store: Storage
) -> None:
    """The reviewer's probe: 8 files, shard size 4; add a file that lists first (every later shard is re-cut), then
    delete one. Superseded shards stay committed (history), but the index lists only the current ones."""
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    first = h.run_inline(store, settings)
    assert first.indexes == {"main": True}
    assert sorted(current_paths(store)) == sorted(
        f"{d}/{i:02d}.png" for d, rng in (("b", range(4)), ("c", range(4, 8))) for i in rng
    )
    old_ids = {s.shard_id for s in first.shards}

    h.write_tree(inp, {"a/00.png": h.png(20, size=(44, 30))})  # lists before b/ and c/
    second = h.run_inline(store, settings)
    rows = current_paths(store)
    assert len(rows) == 9 and len(set(rows)) == 9 and rows[0] == "a/00.png"
    assert {e.shard_id for e in read_index(store, "main")} == {s.shard_id for s in second.shards}
    superseded = old_ids - {s.shard_id for s in second.shards}
    assert superseded and all(
        store.read_state(STAGE, sid) is not None for sid in superseded
    )  # history is kept

    (inp / "c" / "07.png").unlink()
    third = h.run_inline(store, settings)
    rows = current_paths(store)
    assert len(rows) == 8 and len(set(rows)) == 8 and "c/07.png" not in rows
    assert {e.shard_id for e in read_index(store, "main")} == {s.shard_id for s in third.shards}
    assert [e.position for e in read_index(store, "main")] == list(range(len(third.shards)))


def test_an_unchanged_rerun_does_not_rewrite_the_index_and_a_redone_shard_does(
    root: Path, inp: Path, store: Storage
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    assert h.run_inline(store, settings).indexes == {"main": True}
    again = h.run_inline(store, settings)
    assert again.indexes == {"main": False} and again.skipped == len(again.shards)
    (inp / "b" / "00.png").write_bytes(h.png(99, size=(50, 30)))  # one file changed: its shard is redone
    changed = h.run_inline(store, settings)
    assert changed.indexes == {"main": True} and changed.skipped == len(changed.shards) - 1


def test_old_decode_version_is_recomputed(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run_mod.CODE_VERSION == "decode.v3"
    settings = h.settings_of(h.profile_values(root, inp))
    h.write_tree(inp, {"a.png": h.png(1, size=(40, 30))})
    with monkeypatch.context() as old:
        old.setattr(run_mod, "CODE_VERSION", "decode.v2")
        previous = h.run_inline(store, settings)
    current = h.run_inline(store, settings)
    assert previous.stage_hash != current.stage_hash
    assert current.shards and current.skipped == 0
    assert {s.shard_id for s in previous.shards} == {s.shard_id for s in current.shards}
    assert h.run_inline(store, settings).skipped == len(current.shards)


def test_an_empty_source_gets_an_empty_index(root: Path, inp: Path, store: Storage) -> None:
    report = h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    assert report.shards == [] and report.indexes == {"main": True}
    assert read_index(store, "main") == [] and current_paths(store) == []


def test_a_resumed_pass_gets_a_write_timeout_per_source_index(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = h.profile_values(root, inp, mode="free_style", concept_csv=None)
    h.write_tree(inp, {"one.png": h.png()})
    with closing(h.open_store(root)) as store:
        first = h.run_inline(store, h.settings_of(values))

    for name in ("second", "third"):
        source = root / name
        source.mkdir()
        values["input"]["sources"].append({**values["input"]["sources"][0], "id": name, "root": str(source)})
    settings = h.settings_of(values)

    storage = h.storage_block(root)
    storage["map_timeout_s"] = 1.7
    storage["write"]["parallel_writes"] = 1
    config = StorageSettings.from_values(storage, resume=True, teardown_timeout_s=5)
    from curation.decode.index import (
        sweep_index as sweep,
    )  # the original; run_mod's imported name is patched below

    def slow_sweep(*args: Any) -> str:
        # Labelled latency injection. Each sweep finishes inside its own window, but the three together cannot.
        time.sleep(0.7)
        return sweep(*args)

    monkeypatch.setattr(run_mod, "sweep_index", slow_sweep)
    with closing(Storage.open(config, root, "resume")) as store:
        resumed = h.run_inline(store, settings)
        assert resumed.skipped == len(first.shards) == 1
        assert resumed.indexes == {"main": False, "second": True, "third": True}
        assert set(resumed.index_notes) == set(resumed.indexes)
        assert read_index(store, "main")[0].attempt_id == first.shards[0].attempt_id
        assert read_index(store, "second") == read_index(store, "third") == []


def test_no_index_is_written_when_a_shard_fails(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    eight(inp)

    def broken(*args: Any, **kwargs: Any) -> ReadResult:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(shard_mod, "read_and_hash", broken)
    with pytest.raises(RuntimeError, match="disk on fire"):
        h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    with pytest.raises(LookupError):
        read_index(store, "main")


def test_a_reader_notices_a_shard_replaced_after_the_index_was_written(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    h.run_inline(store, settings)
    monkeypatch.setattr(run_mod, "write_index", lambda *a, **k: False)  # the index is not refreshed this time
    redo = h.open_store(root, resume=False, run_id="run-2")  # resume off: every shard is committed again
    try:
        h.run_inline(redo, settings)
        with pytest.raises(IndexStale):
            list(read_current_rows(redo, "main"))
    finally:
        redo.close()


# ---- D-N1 (T-007a): a reader can never silently get the rows of an older listing -----------------------------------------


def add_trailing_shard(inp: Path) -> None:
    """Four more files that list after everything else: the old shards stay as they are, one new shard is appended."""
    h.write_tree(inp, {f"d/{i:02d}.png": h.png(30 + i, size=(41 + i, 30)) for i in range(4)})


def kill_where(monkeypatch: pytest.MonkeyPatch, when: Callable[[ShardWriter], bool]) -> list[int]:
    """TEST FAULT INJECTION: the first commit that `when` selects dies before its state file is written, the way a kill
    does (`KeyboardInterrupt` is a `BaseException`: no cleanup of the attempt runs)."""
    seen: list[int] = []
    real = ShardWriter.commit

    def commit(self: ShardWriter) -> Any:
        if not seen and when(self):
            seen.append(1)
            raise KeyboardInterrupt("injected kill before the state file")
        return real(self)

    monkeypatch.setattr(ShardWriter, "commit", commit)
    return seen


def kill_index_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST FAULT INJECTION: the process dies after the last shard commit, before the pass index is written."""

    def killed(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt("injected kill before the index write")

    monkeypatch.setattr(run_mod, "_write_indexes", killed)


def marker_commit(w: ShardWriter) -> bool:
    return w.stage == INDEX_STAGE and w.input_digest == OPEN_DIGEST


def new_shard_commit(w: ShardWriter) -> bool:
    return w.stage == STAGE


def final_image_index_commit(w: ShardWriter) -> bool:
    # The reference index may commit first. These tests inspect the image index of the main source.
    return w.stage == INDEX_STAGE and w.shard == index_shard_id("main") and w.input_digest != OPEN_DIGEST


def assert_completed(store: Storage, report: Any, expected_files: int) -> None:
    assert report.indexes == {"main": True}  # the index (re)written: the marker is replaced
    rows = current_paths(store)
    assert len(rows) == expected_files and len(set(rows)) == expected_files
    state = store.read_state(INDEX_STAGE, index_shard_id("main"))
    assert state is not None and not is_open_marker(state)
    assert [e.position for e in read_index(store, "main")] == list(range(len(report.shards)))


def test_a_pass_killed_after_the_last_shard_commit_and_before_the_index_write_is_never_read_silently(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's N1: the change only appends a shard; before T-007a the old index kept being returned."""
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    h.run_inline(store, settings)
    assert len(current_paths(store)) == 8
    add_trailing_shard(inp)
    kill_index_write(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        h.run_inline(store, settings)
    monkeypatch.undo()
    with pytest.raises(
        IndexStale
    ):  # the new shard is committed, the index is not: stale, never the 8 old rows
        list(read_current_rows(store, "main"))
    with pytest.raises(IndexStale):
        read_index(store, "main")
    resumed = h.run_inline(
        store, settings
    )  # resume: every shard is done, the index is written and clears the marker
    assert resumed.skipped == len(resumed.shards) == 3
    assert_completed(store, resumed, 12)


@pytest.mark.parametrize(
    ("point", "when", "stale"),
    [
        ("before_the_marker_state_file", marker_commit, False),  # nothing of this pass is committed yet
        ("before_the_first_changing_shard_commit", new_shard_commit, True),
        ("before_the_final_index_state_file", final_image_index_commit, True),
    ],
)
def test_each_kill_point_between_the_marker_and_the_index_write_is_stale_or_still_true_and_a_resume_completes(
    root: Path,
    inp: Path,
    store: Storage,
    monkeypatch: pytest.MonkeyPatch,
    point: str,
    when: Callable[[ShardWriter], bool],
    stale: bool,
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    first = h.run_inline(store, settings)
    add_trailing_shard(inp)
    seen = kill_where(monkeypatch, when)
    with pytest.raises(KeyboardInterrupt):
        h.run_inline(store, settings)
    assert seen == [1]  # the injection fired at the named point
    monkeypatch.undo()
    if stale:
        with pytest.raises(IndexStale):
            list(read_current_rows(store, "main"))
    else:
        # the marker's state file was not written, so the old index is still exactly true: no shard of the new
        # listing has committed (the marker precedes every changing commit)
        assert current_paths(store) == [r["relative_path"] for r in read_current_rows(store, "main")]
        assert len(current_paths(store)) == 8
        assert {e.shard_id for e in read_index(store, "main")} == {s.shard_id for s in first.shards}
        spec = settings.sources[0]
        plans = list(plan_shards(spec.id, list_source(store.input_view(spec.root), spec, settings), 4))
        assert len(plans) == 3 and store.read_state(STAGE, plans[-1].shard_id) is None
    resumed = h.run_inline(store, settings)
    assert_completed(store, resumed, 12)


def test_two_changed_shards_on_two_consumer_threads_end_with_one_complete_index(
    root: Path, inp: Path, store: Storage
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    h.run_inline(store, settings)
    (inp / "b" / "00.png").write_bytes(h.png(98, size=(50, 30)))  # shard 0 redone
    (inp / "c" / "07.png").write_bytes(
        h.png(99, size=(51, 30))
    )  # shard 1 redone, on the other consumer thread
    changed = h.run_inline(store, settings)
    assert changed.skipped == 0
    assert_completed(store, changed, 8)


def test_a_rerun_that_changes_nothing_writes_no_marker_and_keeps_the_index_attempt(
    root: Path, inp: Path, store: Storage
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    h.run_inline(store, settings)
    before = store.read_state(INDEX_STAGE, index_shard_id("main"))
    assert before is not None
    again = h.run_inline(store, settings)
    after = store.read_state(INDEX_STAGE, index_shard_id("main"))
    assert again.indexes == {"main": False} and after is not None
    assert after.attempt_id == before.attempt_id  # not even the marker was committed in between


def test_the_open_marker_is_written_once_and_never_when_no_index_exists(
    root: Path, inp: Path, store: Storage
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    assert mark_open(store, "sha256:h", "main") is False  # no index yet: a reader gets LookupError anyway
    h.run_inline(store, settings)
    assert mark_open(store, "sha256:h", "main") is True
    assert mark_open(store, "sha256:h", "main") is False  # already open: nothing more is committed
    with pytest.raises(IndexStale, match="started and did not finish"):
        read_index(store, "main")


# ---- D-N3 (T-007a): the index shard's own leftovers are swept, nothing else -------------------------------------------------


def attempt_dirs(store: Storage, stage: str, shard_id: str) -> set[str]:
    keys = [i.key for page in store.list_pages(f"shards/{shard_id}") for i in page.items]
    return {k.rsplit("/", 1)[0] for k in keys if f"/{stage}/" in k}


def test_superseded_index_attempts_are_swept_and_the_current_one_and_every_decode_shard_stay(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    h.run_inline(store, settings)
    add_trailing_shard(inp)
    second = h.run_inline(store, settings)
    sid = index_shard_id("main")
    # young leftovers (the first index, the marker) are kept: a reader may still hold them (`orphan_min_age_s`)
    assert len(attempt_dirs(store, INDEX_STAGE, sid)) == 3 and "deleted=0" in second.index_notes["main"]
    (inp / "d" / "03.png").write_bytes(h.png(77, size=(60, 30)))
    real_time = store.store_time
    monkeypatch.setattr(
        store, "store_time", lambda: real_time() + 10_000
    )  # the store clock moves past the age bound
    third = h.run_inline(store, settings)
    current = store.read_state(INDEX_STAGE, sid)
    assert current is not None
    assert {d.rsplit("/", 1)[1] for d in attempt_dirs(store, INDEX_STAGE, sid)} == {current.attempt_id}
    assert "deleted=" in third.index_notes["main"] and not third.index_notes["main"].startswith(
        "sweep failed"
    )
    assert_completed(store, third, 12)  # the swept index is the one the reader follows
    # decision 107: no decode shard of any cut was deleted (the redone shard's own superseded attempt may go)
    for s in (*second.shards, *third.shards):
        state = store.read_state(STAGE, s.shard_id)
        assert state is not None and store.verify_shard(state).ok


def test_an_index_write_that_fails_every_time_still_gets_its_leftovers_swept(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    eight(inp)
    sid = index_shard_id("main")
    real_time = store.store_time
    monkeypatch.setattr(store, "store_time", lambda: real_time() + 10_000)
    for _ in range(3):
        seen = kill_where(monkeypatch, final_image_index_commit)
        with pytest.raises(KeyboardInterrupt):
            h.run_inline(store, settings)
        assert seen == [1]
    # each run failed its index write after the data file landed (no state file yet); the sweep that follows every
    # write attempt, successful or not, removes the unnamed attempt once the (moved) store clock says it is old
    assert attempt_dirs(store, INDEX_STAGE, sid) == set()


# ---- redo of undecided shards ---------------------------------------------------------------------------------------


class ScriptedPool:
    """TEST DOUBLE of the decode pool: answers the file whose bytes are `bad` with the scripted `unprocessed` problem and
    decodes everything else for real."""

    def __init__(self, settings: Any, bad: bytes | None, problem: str | None) -> None:
        self._inner = InlinePool(settings)
        self._bad, self._problem = bad, problem

    def submit(self, data: bytes) -> Future[Analysis]:
        if self._problem is not None and data == self._bad:
            done: Future[Analysis] = Future()
            done.set_result(Analysis(unknown_facts("unprocessed", self._problem), None, None, 1))
            return done
        return self._inner.submit(data)

    def close(self) -> None:
        self._inner.close()


def read_fault(problem: str, victim: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the storage read of `victim` end the way `problem` says (labelled fault injection)."""
    real = read_and_hash

    def faulty(view: Any, entry: Entry, settings: Any, chunk: int) -> ReadResult:
        if entry.relative_path == victim:
            size = entry.size if problem == "over_byte_cap" else None
            cid = "sha256:" + "0" * 64 if problem == "over_byte_cap" else None
            return ReadResult(cid, None, size, None, None, problem)
        return real(view, entry, settings, chunk)

    monkeypatch.setattr(shard_mod, "read_and_hash", faulty)


def run_with(store: Storage, settings: Any, pool: ScriptedPool) -> Any:
    try:
        return run_decode_pass(store, settings, pool=pool)
    finally:
        pool.close()


@pytest.mark.parametrize(
    ("problem", "redone"),
    [
        ("read_failed", True),
        ("worker_crash", True),
        ("decode_timeout", True),
        ("key_refused", False),
        ("over_byte_cap", False),
        ("decoder_exception", False),
    ],
)
def test_resume_redoes_only_shards_that_hold_a_transient_undecided_row(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch, problem: str, redone: bool
) -> None:
    files = eight(inp)
    victim = "c/05.png"
    settings = h.settings_of(h.profile_values(root, inp))
    assert settings.redo_undecided_shards is True
    with monkeypatch.context() as broken:
        if problem in ("read_failed", "key_refused", "over_byte_cap"):
            read_fault(problem, victim, broken)
            pool = ScriptedPool(settings, None, None)
        else:
            pool = ScriptedPool(settings, files[victim], problem)
        first = run_with(store, settings, pool)
    rows = {r["relative_path"]: r for r in read_current_rows(store, "main")}
    assert (rows[victim]["status"], rows[victim]["problem"]) == ("unprocessed", problem)
    assert first.statuses["ok"] == 7

    second = run_with(store, settings, ScriptedPool(settings, None, None))  # the cause has gone
    rows = {r["relative_path"]: r for r in read_current_rows(store, "main")}
    assert len(rows) == 8 and second.indexes == {"main": redone}
    if redone:
        assert rows[victim]["status"] == "ok"
        assert [s.resume_reason for s in second.shards if not s.skipped] == ["redo_undecided"]
        assert second.skipped == len(second.shards) - 1  # only the shard that held the row
    else:
        assert (rows[victim]["status"], rows[victim]["problem"]) == ("unprocessed", problem)
        assert second.skipped == len(second.shards)


def test_with_redo_off_a_committed_shard_with_a_transient_row_stays_committed(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    eight(inp)
    on = h.settings_of(h.profile_values(root, inp))
    off = h.settings_of(h.override(h.profile_values(root, inp), "runtime.redo_undecided_shards", False))
    with monkeypatch.context() as broken:
        read_fault("read_failed", "c/05.png", broken)
        run_with(store, on, ScriptedPool(on, None, None))
    second = run_with(store, off, ScriptedPool(off, None, None))
    assert second.skipped == len(second.shards)  # the present behaviour: the shard is trusted
    assert {r["relative_path"]: r["problem"] for r in read_current_rows(store, "main")}[
        "c/05.png"
    ] == "read_failed"
    third = run_with(store, on, ScriptedPool(on, None, None))  # switching it on later redoes that shard
    assert third.skipped == len(third.shards) - 1
    assert {r["relative_path"]: r["status"] for r in read_current_rows(store, "main")}["c/05.png"] == "ok"


# ---- a file that grew after the listing --------------------------------------------------------------------------------


class RecordingView:
    """TEST DOUBLE: records every ranged read and refuses an unbounded whole-file read."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.lengths: list[int] = []

    def read(self, key: str) -> bytes:
        raise AssertionError("the pass must not read a whole file without a bound")

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        self.lengths.append(length)
        data: bytes = self._inner.read_range(key, offset, length)
        return data

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def test_a_file_that_grew_past_the_cap_after_listing_is_stream_hashed_and_never_read_whole(
    root: Path, inp: Path, store: Storage
) -> None:
    data = bytes(range(256)) * (2_500_000 // 256)  # 2.5 MB on disk, 1 MB read chunks
    h.write_tree(inp, {"grown.bin": data})
    settings = h.settings_of(h.override(h.profile_values(root, inp), "integrity.max_file_bytes", 1000))
    view = RecordingView(store.input_view(str(inp)))
    chunk = 1024 * 1024
    got = read_and_hash(view, Entry("grown.bin", 10, 1.0), settings, chunk)  # type: ignore[arg-type]  # listed at 10 bytes
    assert (got.problem, got.data, got.size) == ("over_byte_cap", None, len(data))
    assert got.content_id == "sha256:" + hashlib.sha256(data).hexdigest()
    assert max(view.lengths) <= chunk  # no read ever asked for the whole file
    assert view.lengths == [
        1001
    ]  # the bounded read asked for the cap plus one byte and stopped; the rest was streamed


def test_a_file_under_the_cap_is_read_in_one_ranged_read(root: Path, inp: Path, store: Storage) -> None:
    data = h.png(1)
    h.write_tree(inp, {"a.png": data})
    settings = h.settings_of(h.profile_values(root, inp))
    view = RecordingView(store.input_view(str(inp)))
    got = read_and_hash(view, Entry("a.png", len(data), 1.0), settings, 1024 * 1024)  # type: ignore[arg-type]
    assert got.data == data and got.problem is None and len(view.lengths) == 1


def test_the_analysis_of_a_decoded_file_is_unchanged_by_the_bounded_read(
    root: Path, inp: Path, store: Storage
) -> None:
    data = h.png(2)
    h.write_tree(inp, {"a.png": data})
    settings = h.settings_of(h.profile_values(root, inp))
    got = read_and_hash(
        store.input_view(str(inp)), Entry("a.png", len(data), 1.0), settings, 64
    )  # many small chunks
    assert got.data == data and analyse(got.data, settings).facts.status == "ok"
