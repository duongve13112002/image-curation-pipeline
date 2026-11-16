"""T-VLMFITID (B): `vlm.stage.chunk_set` puts the chunks of one S7 run under their own shard ids (`vlm/<name>/N`), so the runs of
several sources share one data root, one answer store and one call ledger and each run stays readable; `null` keeps the
unnamed `vlm/N` layout of every existing data root. The set decides where a view sits, not what it holds. The backend is the
loopback TEST DOUBLE of `doubles.Double`; a double is never live evidence."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from s7s_helpers import OK, S7Inputs, calls, settings_for, uncertain

from curation.storage import Storage
from curation.storage.keys import shard_id_for
from curation.vlm.chunk_sets import chunk_set_problem, chunk_shard_id
from curation.vlm.stage import StageSummary, run_adjudication
from curation.vlm.stage_tables import STAGE
from doubles import Double

SMALL = {"vlm.stage.chunk_requests": 3}


def run(root: Path, store: Storage, d: Double, chunk_set: str | None, n: int = 5) -> StageSummary:
    s = settings_for(root, store, d, over={**SMALL, "vlm.stage.chunk_set": chunk_set})
    return run_adjudication(store, s, S7Inputs(uncertain(n)))


def test_the_unnamed_layout_is_the_one_every_existing_data_root_has() -> None:
    """Pinned against the literal call the stage made before sets existed: a data root written by it stays readable."""
    for i in range(5):
        assert chunk_shard_id(None, i) == shard_id_for("vlm", str(i))
        assert chunk_shard_id("sc-a", i) == shard_id_for("vlm", "sc-a", str(i))


def test_a_set_never_gives_the_id_of_another_set_or_of_the_unnamed_layout() -> None:
    ids = {chunk_shard_id(s, i) for s in (None, "a", "b", "a-0", "0a") for i in range(40)}
    assert len(ids) == 5 * 40
    # the length-prefixed parts rule out a collision with the two-part unnamed id even for a name that looks like an index
    assert chunk_shard_id("0", 0) != chunk_shard_id(None, 0) and chunk_shard_id("0", 0) != chunk_shard_id(
        None, 1
    )


@pytest.mark.parametrize("name", ["a", "sc-6333676d054a2b1b", "A_b-9", "a" * 64, "1a", "a1"])
def test_a_shard_id_safe_name_is_a_chunk_set(name: str) -> None:
    assert chunk_set_problem(name) is None
    assert chunk_set_problem(None) is None


@pytest.mark.parametrize(
    "name", ["", "0", "12345", "a" * 65, "a/b", "a\\b", ".", "..", "_a", "-a", "a b", "a.b", "é", "a\n", 3]
)
def test_anything_else_is_not_a_chunk_set(name: object) -> None:
    assert chunk_set_problem(name) is not None


def test_a_named_set_writes_only_under_its_own_ids(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    summary = run(root, posix_store, d, "sc-a")
    assert [c.shard for c in summary.chunks] == [chunk_shard_id("sc-a", 0), chunk_shard_id("sc-a", 1)]
    assert len(calls(posix_store, "sc-a")) == 5 and d.count == 5
    assert (
        calls(posix_store) == [] and calls(posix_store, "sc-b") == []
    )  # nothing under the unnamed layout or another set
    assert posix_store.read_state(STAGE, shard_id_for("vlm", "0")) is None


def test_the_runs_of_two_sets_share_the_answer_store_and_keep_their_own_chunks(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The use of a set: a second run over the same questions in another set sends nothing (the answers are in the store),
    builds its own chunks, and leaves the first set's chunks as they were (no replacement as with one `vlm/N` layout)."""
    d = make_double(OK)
    first = run(root, posix_store, d, "sc-a")
    before = [posix_store.read_state(STAGE, chunk_shard_id("sc-a", i)) for i in range(2)]
    rows_a = calls(posix_store, "sc-a")
    second = run(root, posix_store, d, "sc-b")
    assert (second.n_asked, second.n_sent) == (
        0,
        0,
    ) and d.count == 5  # free: every answer came from the store
    assert [c.status for c in second.chunks] == ["done", "done"]  # built now, not resumed from set a
    after = [posix_store.read_state(STAGE, chunk_shard_id("sc-a", i)) for i in range(2)]
    assert [s.attempt_id for s in after if s] == [s.attempt_id for s in before if s]  # set a untouched
    assert calls(posix_store, "sc-a") == rows_a
    assert {r["ask_key"] for r in calls(posix_store, "sc-b")} == {r["ask_key"] for r in rows_a}
    assert first.stage_hash == second.stage_hash  # the set is in neither the stage hash nor the answer key


def test_the_stage_hash_and_the_chunk_rows_do_not_depend_on_the_set(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    hashes = {run(root, posix_store, d, cs).stage_hash for cs in (None, "sc-a", "sc-b")}
    assert len(hashes) == 1
    plain = sorted((r["call_id"], r["ask_key"], r["status"]) for r in calls(posix_store))
    assert plain == sorted((r["call_id"], r["ask_key"], r["status"]) for r in calls(posix_store, "sc-a"))
    assert d.count == 5  # one set paid; the others read the store


def test_an_interrupted_run_resumes_in_its_own_set_only(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    tight = settings_for(root, posix_store, d, budget=2, over={**SMALL, "vlm.stage.chunk_set": "sc-a"})
    first = run_adjudication(posix_store, tight, S7Inputs(uncertain(5)))
    assert first.stopped == "BUDGET_EXHAUSTED" and first.chunks_not_run == 1
    assert [c.shard for c in first.chunks] == [chunk_shard_id("sc-a", 0)]  # the stop left chunk 1 unwritten
    assert posix_store.read_state(STAGE, chunk_shard_id("sc-a", 1)) is None
    assert calls(posix_store) == [] and calls(posix_store, "sc-b") == []  # no other set has a chunk
    # another set does not resume it: it starts at its own chunk 0
    other = run(root, posix_store, d, "sc-b", n=3)
    assert [c.status for c in other.chunks] == ["done"]
    # the same set resumes: the finished chunk is not rebuilt where nothing is retryable, the rest is asked
    roomy = settings_for(root, posix_store, d, budget=50, over={**SMALL, "vlm.stage.chunk_set": "sc-a"})
    resumed = run_adjudication(posix_store, roomy, S7Inputs(uncertain(5)))
    assert [c.shard for c in resumed.chunks] == [chunk_shard_id("sc-a", 0), chunk_shard_id("sc-a", 1)]
    assert resumed.stopped is None and len(calls(posix_store, "sc-a")) == 5
    again = run_adjudication(posix_store, roomy, S7Inputs(uncertain(5)))
    assert [c.status for c in again.chunks] == ["resumed", "resumed"] and again.n_sent == 0


# ---- T-VLMFITP3 (F2): the marker of a named set ---------------------------------------------------------------------------
def test_the_marker_id_is_never_a_chunk_id_of_any_set() -> None:
    from curation.vlm.chunk_sets import chunk_marker_shard

    markers = {chunk_marker_shard(s) for s in ("a", "b", "set", "0a")}
    chunks = {chunk_shard_id(s, i) for s in (None, "a", "b", "set", "0a") for i in range(60)}
    assert len(markers) == 4 and not markers & chunks


def test_a_named_set_commits_a_file_less_marker_and_the_unnamed_layout_none(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    from curation.vlm.chunk_sets import chunk_marker_shard, chunk_set_status

    d = make_double(OK)
    run(root, posix_store, d, None)
    assert chunk_set_status(posix_store, STAGE, "sc-a") == (
        False,
        False,
    )  # the unnamed run vouches for no name
    run(root, posix_store, d, "sc-a")
    state = posix_store.read_state(STAGE, chunk_marker_shard("sc-a"))
    assert state is not None and state.files == ()
    assert chunk_set_status(posix_store, STAGE, "sc-a") == (True, True)
    assert chunk_set_status(posix_store, STAGE, "sc-b") == (False, False)


def test_a_run_that_dies_before_chunk_0_still_leaves_the_marker(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A budget stop writes its chunk first, so the real way to end before chunk 0 is a failure while chunk 0 is built (a
    kill, a full disk, a client error). The marker is committed before the loop, so the set stays a known set."""
    from curation.vlm.chunk_sets import chunk_set_status

    real = posix_store.shard_writer
    first = chunk_shard_id("sc-a", 0)

    def failing(stage: str, shard: str, *args: object, **kwargs: object) -> object:
        if shard == first:
            raise OSError("disk full (TEST DOUBLE)")
        return real(stage, shard, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(posix_store, "shard_writer", failing)
    with pytest.raises(OSError, match="disk full"):
        run(root, posix_store, make_double(OK), "sc-a")
    assert chunk_set_status(posix_store, STAGE, "sc-a") == (True, False)


def test_a_rerun_does_not_rewrite_the_marker(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    from curation.vlm.chunk_sets import chunk_marker_shard

    d = make_double(OK)
    run(root, posix_store, d, "sc-a")
    first = posix_store.read_state(STAGE, chunk_marker_shard("sc-a"))
    run(root, posix_store, d, "sc-a")
    again = posix_store.read_state(STAGE, chunk_marker_shard("sc-a"))
    assert first is not None and again is not None and again.attempt_id == first.attempt_id
