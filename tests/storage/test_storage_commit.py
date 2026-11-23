"""Commit protocol, resume check, two writers and kills, on both backends (the `store` fixture runs each twice).

The object backend is exercised through a moto server (test double); see conftest.py.
"""

from __future__ import annotations

from typing import Any

import pytest

from curation.storage import (
    CommitError,
    NotListedError,
    ShardState,
    Storage,
    StorageError,
    shard_id_for,
)
from curation.storage.state import state_key
from storage_helpers import CrashingBackend, SimulatedKill, files_v, sweep_at

STAGE = "s1"
HASH_A = "hash-a"
DIGEST = "digest-1"


def commit(store: Storage, shard: str, files: dict[str, bytes], stage_hash: str = HASH_A) -> ShardState:
    with store.shard_writer(STAGE, shard, stage_hash, DIGEST) as writer:
        for name, data in files.items():
            writer.write_bytes(name, data)
    assert writer.state is not None
    return writer.state


def contents(store: Storage, state: ShardState) -> dict[str, bytes]:
    prefix = f"{state.attempt_id}/"
    return {e.key.split(prefix, 1)[1]: store.read_listed(state, e.key) for e in state.files}


def test_commit_then_resume_is_done_and_files_are_read_back(store: Storage) -> None:
    shard = shard_id_for("src", "a/b.jpg", "10")
    state = commit(store, shard, files_v("v1"))
    assert contents(store, state) == files_v("v1")
    verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
    assert verdict.done and verdict.reason == "done"
    assert store.verify_shard(state).ok


def test_an_attempt_that_raises_discards_its_files_and_keeps_the_previous_result(store: Storage) -> None:
    shard = shard_id_for("src", "raises", "1")
    previous = commit(store, shard, files_v("v1"))
    written: list[str] = []
    with pytest.raises(RuntimeError, match="stage failed"):
        with store.shard_writer(STAGE, shard, "hash-b", DIGEST) as writer:
            writer.write_bytes("part", b"partial work")
            written.append(writer.key_of("part"))
            raise RuntimeError("stage failed")
    assert store.backend.stat(written[0]) is None  # discarded, not merely unlisted
    assert store.read_state(STAGE, shard) == previous
    assert store.resume_check(STAGE, shard, HASH_A, DIGEST).done


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_kill_at_every_step_leaves_the_whole_previous_or_the_whole_new_result(
    store: Storage, when: str
) -> None:
    shard = shard_id_for("kill", when)
    previous = commit(store, shard, files_v("old"), stage_hash="hash-old")
    inner = store.backend
    n_files = len(files_v("new"))
    outcomes: list[str] = []
    for step in range(n_files + 1):  # the data files, then the state file (the last step)
        store.backend = CrashingBackend(inner, crash_at=step, when=when)
        with pytest.raises(SimulatedKill):
            commit(store, shard, files_v("new"), stage_hash="hash-new")
        store.backend = inner
        state = store.read_state(STAGE, shard)
        assert state is not None
        seen = contents(store, state)
        assert seen in (files_v("old"), files_v("new")), f"mixed result after a kill at step {step} ({when})"
        assert store.verify_shard(state).ok
        outcomes.append("new" if seen == files_v("new") else "old")
        if seen == files_v(
            "new"
        ):  # the kill came after the state file; restore the old result for the next step
            previous = commit(store, shard, files_v("old"), stage_hash="hash-old")
    expected_last = "new" if when == "after" else "old"
    assert outcomes[:-1] == ["old"] * n_files  # no data-file step can publish anything
    assert outcomes[-1] == expected_last  # only the state file is the commit point
    assert previous.stage_hash == "hash-old"


def test_a_failed_shard_without_a_state_file_is_unfinished_and_redone(store: Storage) -> None:
    shard = shard_id_for("fresh")
    inner = store.backend
    store.backend = CrashingBackend(
        inner, crash_at=len(files_v("x")), when="before"
    )  # dies at the state file
    with pytest.raises(SimulatedKill):
        commit(store, shard, files_v("x"))
    store.backend = inner
    assert store.read_state(STAGE, shard) is None
    verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
    assert not verdict.done and verdict.reason == "no_state_file"


@pytest.mark.parametrize("first", ["w1", "w2"])
def test_two_writers_of_one_shard_leave_one_complete_result_in_either_finishing_order(
    store: Storage, first: str
) -> None:
    shard = shard_id_for("race", first)
    writers = {
        "w1": store.shard_writer(STAGE, shard, HASH_A, DIGEST),
        "w2": store.shard_writer(STAGE, shard, HASH_A, DIGEST),
    }
    data = {"w1": files_v("w1"), "w2": files_v("w2")}
    for tag, writer in writers.items():  # both write all their data before either commits
        for name, payload in data[tag].items():
            writer.write_bytes(name, payload)
    second = "w2" if first == "w1" else "w1"
    writers[first].commit()
    writers[second].commit()
    state = store.read_state(STAGE, shard)
    assert state is not None
    assert state.attempt_id == writers[second].attempt_id  # the later state write wins
    assert contents(store, state) == data[second]  # whole, never a mix of the two writers
    assert store.verify_shard(state).ok
    assert store.resume_check(STAGE, shard, HASH_A, DIGEST).done
    # the loser's files are still there but unreferenced; the sweep removes them, the winner stays intact
    report = sweep_at(store, STAGE, shard, 3600)
    assert report.deleted and all(writers[first].attempt_id in k for k in report.deleted)
    assert contents(store, state) == data[second]


def test_a_writer_that_dies_after_its_data_and_before_its_state_file_publishes_nothing(
    store: Storage,
) -> None:
    shard = shard_id_for("dies")
    with pytest.raises(SimulatedKill), store.shard_writer(STAGE, shard, HASH_A, DIGEST) as dead:
        for name, payload in files_v("dead").items():
            dead.write_bytes(name, payload)
        with pytest.raises(CommitError, match="prepare owns"):
            store.sweep_orphans(STAGE, shard)
        raise SimulatedKill  # the writer ends without committing or removing its attempt files
    assert store.read_state(STAGE, shard) is None
    assert not store.resume_check(STAGE, shard, HASH_A, DIGEST).done
    state = commit(store, shard, files_v("live"))
    assert contents(store, state) == files_v("live")
    young = store.sweep_orphans(STAGE, shard)  # younger than orphan_min_age_s: kept
    assert young.deleted == [] and young.kept_young > 0
    old = sweep_at(store, STAGE, shard, 3600)
    assert all(dead.attempt_id in k for k in old.deleted) and len(old.deleted) == len(files_v("dead"))
    assert contents(store, state) == files_v("live")


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [({"stage_hash": "other"}, "stage_hash_mismatch"), ({"input_digest": "other"}, "input_digest_mismatch")],
)
def test_resume_refuses_a_state_for_another_stage_hash_or_input_digest(
    store: Storage, kwargs: dict[str, str], reason: str
) -> None:
    shard = shard_id_for("mismatch", reason)
    commit(store, shard, files_v("v"))
    args: dict[str, Any] = {"stage_hash": HASH_A, "input_digest": DIGEST} | kwargs
    verdict = store.resume_check(STAGE, shard, args["stage_hash"], args["input_digest"])
    assert not verdict.done and verdict.reason == reason


def test_resume_refuses_a_state_whose_listed_file_is_missing_or_resized(store: Storage) -> None:
    shard = shard_id_for("damaged")
    state = commit(store, shard, files_v("v"))
    victim = state.files[0]
    store.backend.delete(victim.key)
    verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
    assert not verdict.done and verdict.reason == f"file_missing: {victim.key}"
    with store.backend.open_writer(victim.key) as writer:
        writer.write(b"short")
        writer.commit()
    verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
    assert not verdict.done and verdict.reason == f"size_mismatch: {victim.key}"


def test_a_same_size_corruption_passes_the_resume_check_and_fails_verify_shard(store: Storage) -> None:
    shard = shard_id_for("samesize")
    state = commit(store, shard, files_v("v"))
    victim = state.files[0]
    with store.backend.open_writer(victim.key) as writer:
        writer.write(b"X" * victim.size)
        writer.commit()
    assert store.resume_check(STAGE, shard, HASH_A, DIGEST).done  # documented limit of the size check
    report = store.verify_shard(state)
    assert not report.ok and report.problems == (f"checksum_mismatch: {victim.key}",)
    with pytest.raises(StorageError, match="checksum"):
        store.read_listed(state, victim.key)


def test_resume_false_answers_not_done_even_with_a_valid_state(
    posix_values: dict[str, Any], root: Any
) -> None:
    from storage_helpers import settings_of

    store = Storage.open(settings_of(posix_values, resume=False), root, "run-r", sleep=lambda s: None)
    try:
        shard = shard_id_for("noresume")
        commit(store, shard, files_v("v"))
        verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
        assert not verdict.done and verdict.reason == "resume_disabled"
    finally:
        store.close()


def test_a_malformed_state_file_is_unfinished_for_resume_and_refused_for_readers(store: Storage) -> None:
    from curation.storage import StateFileError
    from curation.storage.base import write_bytes

    shard = shard_id_for("badstate")
    write_bytes(store.backend, state_key(STAGE, shard), b'{"schema": "storage_state.v1"')
    verdict = store.resume_check(STAGE, shard, HASH_A, DIGEST)
    assert not verdict.done and verdict.reason.startswith("invalid_state_file")
    with pytest.raises(StateFileError):
        store.read_state(STAGE, shard)


def test_readers_trust_only_listed_files(store: Storage) -> None:
    shard = shard_id_for("listed")
    state = commit(store, shard, files_v("v"))
    stray = f"shards/{shard}/{STAGE}/{state.attempt_id}/stray.bin"
    from curation.storage.base import write_bytes

    write_bytes(store.backend, stray, b"not in the state file")
    with pytest.raises(NotListedError):
        store.read_listed(state, stray)
    with pytest.raises(NotListedError):
        with store.open_listed(state, stray):
            pass


def test_a_commit_whose_file_vanished_is_refused_and_publishes_nothing(store: Storage) -> None:
    shard = shard_id_for("vanish")
    writer = store.shard_writer(STAGE, shard, HASH_A, DIGEST)
    writer.write_bytes("a.bin", b"1" * 50)
    store.backend.delete(writer.key_of("a.bin"))  # what a sweep of a "young" attempt would do
    with pytest.raises(CommitError, match="missing"):
        writer.commit()
    assert store.read_state(STAGE, shard) is None


def test_two_names_that_differ_only_by_case_are_refused_at_commit(store: Storage) -> None:
    shard = shard_id_for("case")
    writer = store.shard_writer(STAGE, shard, HASH_A, DIGEST)
    writer.write_bytes("Data.bin", b"1")
    writer.write_bytes("data.bin", b"2")
    with pytest.raises(CommitError, match="differ only by case"):
        writer.commit()
    assert store.read_state(STAGE, shard) is None
