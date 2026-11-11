"""Round 1: the pass index of current shards (P3-1), the redo of committed shards that hold a transient `unprocessed`
row (P3-3) and the bounded read of a file that grew after the listing (P4-1). Real storage layer, `InlinePool` and
`ScriptedPool` are labelled test doubles."""

from __future__ import annotations

import hashlib
from concurrent.futures import Future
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
from curation.decode.listing import Entry
from curation.decode.reading import ReadResult, read_and_hash
from curation.storage import Storage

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


def test_an_empty_source_gets_an_empty_index(root: Path, inp: Path, store: Storage) -> None:
    report = h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    assert report.shards == [] and report.indexes == {"main": True}
    assert read_index(store, "main") == [] and current_paths(store) == []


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
