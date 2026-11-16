"""`storage_state.v2` hash parts, the config-only resume rule and the pre-flight (T-ADOPTSTALE, decision 265)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import (
    AdoptRefused,
    StageAdoption,
    StateFileError,
    Storage,
    adopt_preflight,
    is_current,
    parse_state,
    shard_id_for,
)
from curation.storage.adopt import CONFIG, classify, describe, identity_changes
from curation.storage.state import MAX_HASH_PARTS, ShardState, dumps
from storage_helpers import files_v, settings_of

STAGE = "adoptable"
DIGEST = "digest-1"


def h(tag: str) -> str:
    return "sha256:" + tag.encode().hex().ljust(64, "0")[:64]


def parts(config: str = "c1", **others: str) -> dict[str, str]:
    base = {CONFIG: h(config), "libraries": h("lib1"), "code": h("code1"), "model.main": h("m1")}
    base.update({k.replace("__", "."): h(v) for k, v in others.items()})
    return base


def commit(
    store: Storage, shard: str, stage_hash: str, hash_parts: dict[str, str] | None, digest: str = DIGEST
) -> ShardState:
    with store.shard_writer(STAGE, shard, stage_hash, digest, hash_parts) as w:
        for name, data in files_v("v1").items():
            w.write_bytes(name, data)
    assert w.state is not None
    return w.state


# ---- the state schema ------------------------------------------------------------------------------------
def test_a_writer_without_parts_writes_v1_bytes_and_a_writer_with_parts_writes_v2(store: Storage) -> None:
    v1 = commit(store, shard_id_for("src", "a", "1"), "hash-a", None)
    v2 = commit(store, shard_id_for("src", "b", "1"), "hash-a", parts())
    raw1 = json.loads(dumps(v1))
    raw2 = json.loads(dumps(v2))
    assert raw1["schema"] == "storage_state.v1" and "hash_parts" not in raw1
    assert raw2["schema"] == "storage_state.v2" and raw2["hash_parts"] == parts()
    assert parse_state(dumps(v1)).hash_parts is None
    assert parse_state(dumps(v2)).parts() == parts()


def test_v1_and_v2_stay_strict_about_their_field_sets(store: Storage) -> None:
    v1 = json.loads(dumps(commit(store, shard_id_for("src", "a", "1"), "hash-a", None)))
    v2 = json.loads(dumps(commit(store, shard_id_for("src", "b", "1"), "hash-a", parts())))
    with pytest.raises(StateFileError, match="unexpected"):
        parse_state(json.dumps({**v1, "hash_parts": parts()}).encode())  # a v1 file that carries parts
    del v2["hash_parts"]
    with pytest.raises(StateFileError, match="missing"):
        parse_state(json.dumps(v2).encode())  # a v2 file without parts
    with pytest.raises(StateFileError, match="unknown state schema"):
        parse_state(json.dumps({**v1, "schema": "storage_state.v3"}).encode())


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"config": "sha256:xyz"},
        {"config": "a" * 64},
        {"Config": h("x")},
        {"config": h("x").upper()},
        {"config": 5},
        {f"c{i}": h("x") for i in range(MAX_HASH_PARTS + 1)},
        [h("x")],
    ],
)
def test_malformed_parts_are_refused_by_the_parser(store: Storage, bad: Any) -> None:
    doc = json.loads(dumps(commit(store, shard_id_for("src", "b", "1"), "hash-a", parts())))
    doc["hash_parts"] = bad
    with pytest.raises(StateFileError):
        parse_state(json.dumps(doc).encode())


def test_a_writer_refuses_malformed_parts_before_it_writes(store: Storage) -> None:
    with pytest.raises(StateFileError):
        store.shard_writer(STAGE, shard_id_for("src", "a", "1"), "hash-a", DIGEST, {"config": "nope"})


# ---- the resume rule -------------------------------------------------------------------------------------
def test_a_config_only_difference_is_kept_and_the_state_is_not_rewritten(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    old = commit(store, shard, "hash-old", parts("c-old"))
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST, StageAdoption.of(parts("c-new")))
    assert verdict.done and verdict.adopted and verdict.reason == "adopted_stale_config"
    assert verdict.state == old and store.read_state(STAGE, shard) == old  # keeps the hash it was made with


def test_without_adoption_the_check_is_what_it_always_was(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", parts("c-old"))
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST)
    assert not verdict.done and verdict.reason == "stage_hash_mismatch" and not verdict.adopted


@pytest.mark.parametrize(
    ("changed", "text"),
    [
        ({"model__main": "m2"}, "model identity or revision changed: main"),
        ({"libraries": "lib2"}, "library versions changed"),
        ({"code": "code2"}, "stage code version changed"),
        ({"format__features.phash_bits": "x"}, "format key changed: features.phash_bits"),
    ],
)
def test_an_identity_difference_is_not_kept_and_names_the_component(
    store: Storage, changed: dict[str, str], text: str
) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", parts("c-old"))
    current = parts("c-new", **changed)
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST, StageAdoption.of(current))
    assert not verdict.done and verdict.reason.startswith("identity_changed") and text in verdict.reason


def test_a_changed_input_digest_is_redone_not_refused(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", parts("c-old"))
    verdict = store.resume_check(
        STAGE, shard, "hash-new", "other", StageAdoption.of(parts("c-new", libraries="l2"))
    )
    assert not verdict.done and verdict.reason == "input_digest_mismatch"


def test_a_v1_state_cannot_be_kept(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", None)
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST, StageAdoption.of(parts("c-new")))
    assert not verdict.done and verdict.reason == "adopt_no_parts"


def test_parts_that_agree_with_a_different_hash_are_unproven(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", parts("c1"))
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST, StageAdoption.of(parts("c1")))
    assert not verdict.done and "unclassified" in verdict.reason


def test_a_missing_listed_file_still_redoes_an_adoptable_shard(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    state = commit(store, shard, "hash-old", parts("c-old"))
    store.backend.delete(state.files[0].key)
    verdict = store.resume_check(STAGE, shard, "hash-new", DIGEST, StageAdoption.of(parts("c-new")))
    assert not verdict.done and verdict.reason.startswith("file_missing")


def test_resume_false_keeps_nothing(root: Path, posix_values: dict[str, Any]) -> None:
    on = Storage.open(settings_of(posix_values), root, "run-1", sleep=lambda s: None)
    shard = shard_id_for("src", "a", "1")
    try:
        commit(on, shard, "hash-old", parts("c-old"))
    finally:
        on.close()
    off = Storage.open(settings_of(posix_values, resume=False), root, "run-2", sleep=lambda s: None)
    try:
        adoption = StageAdoption.of(parts("c-new"))
        assert off.resume_check(STAGE, shard, "hash-new", DIGEST, adoption).reason == "resume_disabled"
        summary = adopt_preflight(off, STAGE, [(shard, DIGEST)], "hash-new", adoption)
        assert summary.adopt == 0
    finally:
        off.close()


# ---- the pre-flight --------------------------------------------------------------------------------------
def test_the_preflight_counts_and_refuses_a_whole_stage_on_one_identity_change(store: Storage) -> None:
    ids = [shard_id_for("src", f"f{i}", "1") for i in range(5)]
    commit(store, ids[0], "hash-new", parts("c-new"))  # current
    commit(store, ids[1], "hash-old", parts("c-old"))  # kept
    commit(store, ids[2], "hash-old", None)  # v1: no parts
    commit(
        store, ids[3], "hash-old", parts("c-old", libraries="lib0"), digest="other"
    )  # digest differs: redone
    items = [(i, DIGEST) for i in ids]  # ids[4] has no state
    adoption = StageAdoption.of(parts("c-new"))
    summary = adopt_preflight(store, STAGE, items, "hash-new", adoption)
    assert summary.as_dict() == {"current": 1, "kept_stale": 1, "no_parts": 1, "redo": 2}
    commit(store, ids[4], "hash-old", parts("c-old", model__main="m0"))  # a shard with another model
    with pytest.raises(AdoptRefused, match=r"model identity or revision changed: main") as exc:
        adopt_preflight(store, STAGE, items, "hash-new", adoption)
    assert ids[4] in str(exc.value) and "nothing is kept" in str(exc.value)


def test_the_preflight_does_nothing_for_an_unlisted_stage(store: Storage) -> None:
    shard = shard_id_for("src", "a", "1")
    commit(store, shard, "hash-old", parts("c-old", model__main="m0"))
    assert adopt_preflight(store, STAGE, [(shard, DIGEST)], "hash-new", None).adopt == 0


def test_a_corrupt_state_is_redone_by_the_preflight(store: Storage) -> None:
    from curation.storage.state import state_key

    shard = shard_id_for("src", "a", "1")
    with store.backend.open_writer(state_key(STAGE, shard)) as w:
        w.write(b"{not json")
        w.commit()
    summary = adopt_preflight(store, STAGE, [(shard, DIGEST)], "hash-new", StageAdoption.of(parts()))
    assert summary.redo == 1


# ---- pure rules ------------------------------------------------------------------------------------------
def test_is_current_follows_the_same_rule_as_the_resume(store: Storage) -> None:
    state = commit(store, shard_id_for("src", "a", "1"), "hash-old", parts("c-old"))
    assert is_current(state, "hash-old", None)
    assert not is_current(state, "hash-new", None)
    assert is_current(state, "hash-new", StageAdoption.of(parts("c-new")))
    assert not is_current(state, "hash-new", StageAdoption.of(parts("c-new", code="code2")))
    assert not is_current(state, "hash-new", StageAdoption.of(parts("c-old")))  # unclassified


def test_stage_adoption_needs_a_config_component_and_unique_names() -> None:
    from curation.storage import StorageError

    with pytest.raises(StorageError, match="config"):
        StageAdoption.of({"code": h("x")})
    with pytest.raises(StorageError, match="invalid"):
        StageAdoption.of({"config": "bad"})


names = st.sampled_from(["config", "code", "libraries", "model.main", "model.text", "format.paths.x"])
hashes = st.sampled_from([h("a"), h("b"), h("c")])


@given(old=st.dictionaries(names, hashes), new=st.dictionaries(names, hashes))
def test_identity_changes_property(old: dict[str, str], new: dict[str, str]) -> None:
    changes = identity_changes(old, new)
    assert list(changes) == sorted(changes) and CONFIG not in changes
    for name in changes:
        assert old.get(name) != new.get(name)
    others = (set(old) | set(new)) - {CONFIG}
    assert set(changes) == {n for n in others if old.get(n) != new.get(n)}
    assert identity_changes(old, old) == ()
    assert all(describe(n) for n in changes)


@given(old=st.dictionaries(names, hashes, min_size=1), new=st.dictionaries(names, hashes, min_size=1))
def test_classify_adopts_only_when_config_alone_differs(old: dict[str, str], new: dict[str, str]) -> None:
    from curation.storage.state import ShardState

    old = {**old, CONFIG: old.get(CONFIG, h("a"))}
    new = {**new, CONFIG: new.get(CONFIG, h("b"))}
    state = ShardState(
        "s",
        "x",
        "hash-old",
        DIGEST,
        "a" * 32,
        "2026-01-01T00:00:00+00:00",
        (),
        hash_parts=tuple(sorted(old.items())),
    )
    kind = classify(state, "hash-new", DIGEST, StageAdoption.of(new)).kind
    only_config = identity_changes(old, new) == () and old[CONFIG] != new[CONFIG]
    assert (kind == "adopt") == only_config
