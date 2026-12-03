"""S0/S1 `runtime.adopt_stale_config` behaviour (T-ADOPTSTALE, decision 265): a listed `decode` keeps committed shards that
differ only in a row-policy key, refuses (nothing kept, nothing written) when a format key, a library version, the code
version or a committed shard of the same listing differs in identity, and an unlisted pass is unchanged. Real storage
layer; `InlinePool` is a labelled test double; library and code versions are patched at the module seam (test-only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.decode import STAGE, read_current_rows, read_index
from curation.decode import run as run_mod
from curation.decode.settings import DecodeSettings
from curation.storage import Storage
from curation.storage.adopt import CONFIG, AdoptRefused

ADOPT = "runtime.adopt_stale_config"


def eight(inp: Path) -> None:
    h.write_tree(
        inp,
        {
            f"{d}/{i:02d}.png": h.png(i, size=(40 + i, 30))
            for d, r in (("b", range(4)), ("c", range(4, 8)))
            for i in r
        },
    )


def values(root: Path, inp: Path, **dotted: Any) -> dict[str, Any]:
    out = h.profile_values(root, inp)
    for key, value in dotted.items():
        out = h.override(out, key.replace("__", "."), value)
    return out


def settings(root: Path, inp: Path, *, adopt: list[str] | None = None, **dotted: Any) -> DecodeSettings:
    vals = values(root, inp, **dotted)
    if adopt is not None:
        vals = h.override(vals, ADOPT, adopt)
    return h.settings_of(vals)


def states(store: Storage, report: Any) -> dict[str, Any]:
    return {s.shard_id: store.read_state(STAGE, s.shard_id) for s in report.shards}


def test_a_row_policy_change_keeps_every_shard_and_a_new_file_makes_one_new_shard(
    root: Path, inp: Path, store: Storage
) -> None:
    eight(inp)
    first = h.run_inline(store, settings(root, inp))
    before = states(store, first)
    assert len(before) == 2 and all(s is not None and s.hash_parts is not None for s in before.values())

    h.write_tree(
        inp, {"d/00.png": h.png(30, size=(50, 30))}
    )  # lists last: a third shard, the first two keep their digest
    changed = settings(root, inp, adopt=["decode"], integrity__decode_time_limit_s=45)
    assert run_mod.stage_hash_of(changed) != first.stage_hash
    second = h.run_inline(store, changed)

    by_id = {s.shard_id: s for s in second.shards}
    kept = [s for s in second.shards if s.skipped]
    assert len(second.shards) == 3 and len(kept) == 2
    assert all(s.resume_reason == "adopted_stale_config" and s.adopted for s in kept)
    assert second.adopted == {"current": 0, "kept_stale": 2, "no_parts": 0, "redo": 1, "ran_new": 1}
    for sid, old in before.items():  # a kept shard is not rewritten: same attempt, same (old) stage hash
        assert store.read_state(STAGE, sid) == old
        assert by_id[sid].attempt_id == old.attempt_id
    new = next(s for s in second.shards if not s.skipped)
    new_state = store.read_state(STAGE, new.shard_id)
    assert new_state is not None and new_state.stage_hash == second.stage_hash
    # the pass index is rewritten once under the new hash and names every current shard
    assert second.indexes == {"main": True}
    assert {e.shard_id: e.attempt_id for e in read_index(store, "main")} == {
        s.shard_id: s.attempt_id for s in second.shards
    }
    assert len(list(read_current_rows(store, "main"))) == 9
    # a rerun with the same listed profile is a plain resume of all three
    third = h.run_inline(store, changed)
    assert third.skipped == 3 and third.indexes == {"main": False}


def test_the_stage_hash_does_not_read_the_list_and_an_unlisted_pass_redoes_everything(
    root: Path, inp: Path, store: Storage
) -> None:
    eight(inp)
    h.run_inline(store, settings(root, inp))
    base = settings(root, inp, integrity__min_side_px=21)
    listed = settings(root, inp, adopt=["decode"], integrity__min_side_px=21)
    assert run_mod.stage_hash_of(base) == run_mod.stage_hash_of(listed)
    redo = h.run_inline(store, base)
    assert redo.skipped == 0 and redo.adopted == {}
    assert all(s.resume_reason == "stage_hash_mismatch" for s in redo.shards)


def test_an_empty_list_writes_v2_states_with_parts_and_changes_no_hash(
    root: Path, inp: Path, store: Storage
) -> None:
    eight(inp)
    plain = settings(root, inp)
    listed_empty = settings(root, inp, adopt=[])
    assert run_mod.stage_hash_of(plain) == run_mod.stage_hash_of(listed_empty)
    first = h.run_inline(store, listed_empty)
    state = store.read_state(STAGE, first.shards[0].shard_id)
    assert state is not None and state.hash_parts is not None and CONFIG in dict(state.hash_parts)
    again = h.run_inline(store, plain)
    assert again.skipped == 2 and again.adopted == {}


@pytest.mark.parametrize(
    ("what", "message"),
    [
        ("thumb", "format key changed: paths.thumb_long_side"),
        ("working", "format key changed: features.working_size_long_side"),
        ("library", "library versions changed"),
        ("code", "stage code version changed"),
    ],
)
def test_an_identity_change_refuses_before_any_write(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch, what: str, message: str
) -> None:
    eight(inp)
    first = h.run_inline(store, settings(root, inp))
    before = states(store, first)
    index_before = read_index(store, "main")
    extra: dict[str, Any] = {"integrity__decode_time_limit_s": 45}
    if what == "thumb":
        extra["paths__thumb_long_side"] = 80
    if what == "working":
        extra["features__working_size_long_side"] = 56
    if what == "library":
        real = run_mod.library_versions
        monkeypatch.setattr(run_mod, "library_versions", lambda s: {**real(s), "pillow": "0.0.test"})
    if what == "code":
        monkeypatch.setattr(run_mod, "CODE_VERSION", "decode.v0-test")
    with pytest.raises(AdoptRefused, match=message):
        h.run_inline(store, settings(root, inp, adopt=["decode"], **extra))
    assert states(store, first) == before and read_index(store, "main") == index_before  # nothing written
    # without the listing the same change is today's plain redo, not a refusal
    redo = h.run_inline(store, settings(root, inp, **extra))
    assert redo.skipped == 0


def test_a_v1_state_keeps_nothing_and_is_redone_without_a_refusal(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    eight(inp)
    monkeypatch.setattr(run_mod, "hash_parts", lambda s, m: None)  # a state written before storage_state.v2
    first = h.run_inline(store, settings(root, inp))
    state = store.read_state(STAGE, first.shards[0].shard_id)
    assert state is not None and state.hash_parts is None
    monkeypatch.undo()
    second = h.run_inline(store, settings(root, inp, adopt=["decode"], integrity__min_side_px=21))
    assert second.skipped == 0 and second.adopted["no_parts"] == 2 and second.adopted["kept_stale"] == 0
    assert all(s.resume_reason == "adopt_no_parts" for s in second.shards)
    redone = store.read_state(STAGE, second.shards[0].shard_id)
    assert redone is not None and redone.hash_parts is not None  # the redone shard now carries parts


def test_resume_off_keeps_nothing_and_refuses_nothing(root: Path, inp: Path, store: Storage) -> None:
    eight(inp)
    h.run_inline(store, settings(root, inp))
    off = h.open_store(root, resume=False, run_id="run-off")
    try:
        report = h.run_inline(off, settings(root, inp, adopt=["decode"], paths__thumb_long_side=80))
    finally:
        off.close()
    assert report.skipped == 0 and report.adopted == {"ran_new": 2}  # nothing classified


def test_one_identity_stale_source_refuses_the_whole_stage_and_keeps_the_config_stale_one(
    root: Path, inp: Path
) -> None:
    """A mixed corpus: source `main` is config-stale (adoptable), source `second` was made under another thumbnail size.
    The pre-flight sees both, so neither is kept and nothing is written."""
    second_in = root / "in2"
    second_in.mkdir()
    eight(inp)
    h.write_tree(second_in, {f"e/{i:02d}.png": h.png(i + 20, size=(40 + i, 30)) for i in range(4)})

    def both(**dotted: Any) -> dict[str, Any]:
        vals = values(root, inp, **dotted)
        vals["input"]["sources"].append(
            {
                "id": "second",
                "root": str(second_in),
                "mode": "folder",
                "concept_csv": "auto",
                "info_root": None,
            }
        )
        return vals

    main_only = values(root, inp)
    second_only = h.override(
        values(root, second_in, paths__thumb_long_side=80),
        "input.sources",
        [
            {
                "id": "second",
                "root": str(second_in),
                "mode": "folder",
                "concept_csv": "auto",
                "info_root": None,
            }
        ],
    )
    store = h.open_store(root)
    try:
        first = h.run_inline(store, h.settings_of(main_only))  # main under the base config
        other = h.run_inline(store, h.settings_of(second_only))  # second under another thumbnail size
        before = {**states(store, first), **states(store, other)}
        final = h.override(both(integrity__decode_time_limit_s=45), ADOPT, ["decode"])
        with pytest.raises(AdoptRefused, match="paths.thumb_long_side"):
            h.run_inline(store, h.settings_of(final))
        assert {**states(store, first), **states(store, other)} == before
    finally:
        store.close()
