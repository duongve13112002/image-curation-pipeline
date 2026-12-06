"""Check (d) `d_decisions_current` in the apply command and the read-only view it reads through (T-E2EAPPLY; defect 5 of the
T-E2ELARGE live run; R-002, R-029, R-031). Pre-mortem rows F1 to F7 of tasks/active/T-E2EAPPLY.md are the tests.

Labelled double: `MemInputs` stands in for `StorageDecisionInputs` in the CLI tests (the real reader needs S0 to S7 shards); the
profile loader, the settings builders, the composition helpers, S8, S9, the storage layer and the view are real. Two tests
use the real reader: one over the view on a store without a decode index (a refusal), and one for the adopted-stage hand-off.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from apply_helpers import World, make_world
from test_apply_cli import _args, _profile, _world

from curation.apply import ApplyRefused, ApplySettings
from curation.apply.__main__ import main
from curation.apply.readonly import ReadOnlyExport
from curation.cli.compose import adopted_states, decision_inputs, decision_parts
from curation.decision import DecisionPopulationError, DecisionSettings
from curation.decision.run import committed_shards, run_decisions, shard_id
from curation.decision.tables import STAGE as DECISIONS
from curation.flags import FlagsSettings, rep_hash
from curation.profile import load_profile
from curation.storage import Storage
from curation.storage.posix import PosixBackend
from curation.vlm.stage import expected_stage_hash
from curation.vlm.stage_settings import StageSettings, vlm_binding_of
from profile_helpers import make_root


def _tree(*bases: Path) -> dict[str, bytes | None]:
    """Every path under `bases` (directories as None, files with their bytes)."""
    out: dict[str, bytes | None] = {}
    for base in bases:
        if base.exists():
            out.update({str(p): (p.read_bytes() if p.is_file() else None) for p in sorted(base.rglob("*"))})
    return out


def _run(root: Path, profile: Path, capsys: pytest.CaptureFixture[str], *rest: str) -> tuple[int, str, str]:
    code = main(["run", *_args(root, profile), *rest])
    got = capsys.readouterr()
    return code, got.out, got.err


@pytest.fixture
def world(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[World, Path]:
    make_root(root)
    profile = _profile(root)
    return _world(root, profile, monkeypatch), profile


# ---- the command: check (d) passes on a current manifest, refuses on a stale one -------------------------------------
def test_check_d_passes_on_the_current_manifest(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, profile = world
    code, out, err = _run(root, profile, capsys)
    assert code == 0, err
    assert "'d_decisions_current': 'passed'" in out and "not_run" not in out  # the defect: it was `not_run`


def test_check_d_refuses_when_an_s8_setting_changed_after_the_decisions_were_made(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, profile = world
    before = DecisionSettings.from_config(load_profile(profile, project_root=root.resolve(), mode="apply"))
    changed = _profile(
        root, **{"concepts.max_tags": 9}
    )  # an S8 key: a new S8 stage hash, the same export block
    after = DecisionSettings.from_config(load_profile(changed, project_root=root.resolve(), mode="apply"))
    assert before.stage_hash != after.stage_hash  # the probe is not vacuous
    code, out, err = _run(root, changed, capsys)
    assert code == 2 and "the S8 decisions are not current" in err
    assert "has no current `decisions` shard" in err and "decide" in err  # the new stage hash finds no shard
    assert "plan id" not in out


def test_check_d_refuses_when_the_inputs_changed_after_the_decisions_were_made(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    w, profile = world
    w.inputs.digest = "g2"  # an earlier stage was rerun: the digest S8 hashed is no longer the current one
    code, out, err = _run(root, profile, capsys)
    assert code == 2 and "the S8 decisions are not current" in err and "plan id" not in out
    assert "has no current `decisions` shard" in err  # the input digest no longer matches the committed shard


def test_check_d_is_refused_not_skipped_when_the_real_reader_finds_no_decode_index(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # F2: the real `StorageDecisionInputs` runs over the read-only view on a data root that holds the published export but no
    # S0 to S7 stage; that is a refusal naming the missing stage, never `not_run`
    make_root(root)
    profile = _profile(root)
    make_world(
        root,
        purpose="smoke",
    )  # S8 and S9 under the helper settings; the profile's own S8 hash differs, and there is no decode index
    code, out, err = _run(root, profile, capsys)
    assert code == 2 and "plan id" not in out
    assert "not_run" not in out
    assert "the S8 decisions are not current" in err and "no committed decode index" in err
    assert "decode pass" in err  # the missing stage, named by the real reader


def test_unfitted_dedup_settings_are_refused_without_traceback(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_root(root)
    profile = _profile(root, **{"dedup.candidate_search.k": "fit_from_bench"})
    make_world(root, purpose="smoke")
    code, out, err = _run(root, profile, capsys)
    assert code == 2 and "plan id" not in out
    assert "dedup.candidate_search.k" in err and "Traceback" not in err


def test_delete_mode_plans_on_a_current_manifest_and_is_refused_on_a_stale_one(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # F7: `remove_mode: delete` needs check (d) passed; the command can now prove it. A dry run still only plans.
    w, _ = world
    delete = _profile(root, **{"apply.remove_mode": "delete"})
    code, out, err = _run(root, delete, capsys)
    assert code == 0 and "dry run" in out, err
    w.inputs.digest = "g3"
    code, out, err = _run(root, delete, capsys)
    assert code == 2 and "the S8 decisions are not current" in err
    assert "has no current `decisions` shard" in err


@pytest.mark.parametrize("listing", [[], ["decode"]])
def test_the_profiles_adopted_stages_are_collected_for_check_d_only_when_listed(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, listing: list[str]
) -> None:
    # F3: the digest S9 binds includes the adopted provenance, so the command must collect it exactly as `decide` does
    make_root(root)
    profile = _profile(root, **{"runtime.adopt_stale_config": listing})
    _world(root, profile, monkeypatch)
    asked: list[tuple[str, ...]] = []

    def collect(store: Any, listed: Any, decode: Any, concepts: Any) -> dict[str, Any]:
        asked.append(tuple(listed))
        assert isinstance(store, ReadOnlyExport)  # collected through the read-only view
        return {}  # no stage kept a stale shard: the digest is the one of a run without the key

    monkeypatch.setattr("curation.export.adopted.collect", collect)
    code, out, err = _run(root, profile, capsys)
    assert code == 0, err
    assert asked == ([tuple(listing)] if listing else [])


# ---- F1: the command opens nothing for writing ---------------------------------------------------------------------------
@pytest.mark.parametrize("remove_mode", ["quarantine", "delete"])
def test_a_dry_run_opens_no_write_handle_and_never_opens_the_storage_layer(
    world: tuple[World, Path],
    root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    remove_mode: str,
) -> None:
    w, _ = world
    profile = _profile(root, **{"apply.remove_mode": remove_mode})
    opened: list[str] = []

    def spy(name: str) -> Any:
        def call(self: Any, *a: Any, **k: Any) -> Any:
            opened.append(name)
            raise AssertionError(f"a write handle was opened: {name}{a!r}")

        return call

    for name in ("open_writer", "delete", "copy", "remove_empty_dir"):
        monkeypatch.setattr(PosixBackend, name, spy(name))
    monkeypatch.setattr(Storage, "open", classmethod(lambda cls, *a, **k: opened.append("Storage.open")))
    root_r = root.resolve()
    scratch = root_r / "scratch"
    before = _tree(root_r / "data", scratch)
    code, out, err = _run(root, profile, capsys)
    assert code == 0, err
    assert opened == []  # no write handle, no probe, no run record
    # only the apply journal (the plan and its report) is new; every shard, registry file and scratch file is byte-equal
    journal = ApplySettings.from_config(
        load_profile(profile, project_root=root_r, mode="apply"), project_root=root_r
    ).journal
    after = _tree(root_r / "data", scratch)
    assert {
        k for k in after if k not in before and journal not in Path(k).parents and Path(k) != journal
    } == set()
    assert all(after.get(k) == v for k, v in before.items())
    assert w.root == root


def test_a_refused_run_closes_the_view_once(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # F6: the read pool and the backend never outlive the command, on success or on a refusal
    w, profile = world
    closed: list[int] = []
    real = ReadOnlyExport.close

    def counted_close(self: ReadOnlyExport, run_id: str | None = None) -> None:
        closed.append(1)
        real(self, run_id)

    monkeypatch.setattr(ReadOnlyExport, "close", counted_close)
    assert _run(root, profile, capsys)[0] == 0
    w.inputs.digest = "g4"
    assert _run(root, profile, capsys)[0] == 2
    assert closed == [1, 1]


# ---- F1 at the view: every write call is refused, scratch is never used, reads equal the writer's -------------------------
def test_every_write_call_of_the_view_is_refused_and_nothing_changes(world: tuple[World, Path]) -> None:
    w, _ = world
    root = w.root.resolve()
    view = ReadOnlyExport(w.store.settings, root)
    before = _tree(root / "data", root / "scratch")
    calls: list[Any] = [
        lambda: view.open_writer("exports/x.bin"),
        lambda: view.delete("exports/latest.json"),
        lambda: view.remove_empty_dir("exports"),
        lambda: view.shard_writer("decisions", "s", "h", "d"),
        lambda: view.sweep_orphans("decisions", "s"),
        lambda: view.close("run-9"),
        lambda: view.backend.open_writer("exports/x.bin"),
        lambda: view.backend.create_if_absent("exports/x.bin", b"data"),
        lambda: view.backend.delete("exports/latest.json"),
        lambda: view.backend.copy("exports/latest.json", "exports/copy.json"),
        lambda: view.backend.remove_empty_dir("exports"),
        lambda: view.scratch.lease("n", 1, lambda part: None),
    ]
    for call in calls:
        with pytest.raises(ApplyRefused, match="read-only view"):
            call()
    assert _tree(root / "data", root / "scratch") == before
    view.close()


def test_the_view_reads_what_the_writer_committed_without_the_scratch_cache(
    world: tuple[World, Path],
) -> None:
    w, _ = world
    root = w.root.resolve()
    assert (
        w.store.settings.read.cache == "scratch"
    )  # the profile asks for a scratch download; the view never makes one
    view = ReadOnlyExport(w.store.settings, root)
    scratch = _tree(root / "scratch")
    from_writer = committed_shards(w.store, w.s8, w.inputs)
    from_view = committed_shards(view, w.s8, w.inputs)  # resume_check through the view
    assert [(r, s.attempt_id) for r, s in from_view] == [(r, s.attempt_id) for r, s in from_writer]
    for ref, state in from_writer:
        key = next(f.key for f in state.files if f.key.endswith("decisions.parquet"))
        seen = view.read_state(DECISIONS, shard_id(ref))
        assert seen is not None and seen.attempt_id == state.attempt_id
        assert view.read_table(seen, key).equals(
            w.store.read_table(state, key)
        )  # `read_table` through ranged reads
    assert _tree(root / "scratch") == scratch
    view.close()


def test_check_d_refuses_decisions_that_were_rerun_after_the_export_was_published(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # S8 ran again on new inputs and committed new shards, S9 did not: the manifest is the older decisions'
    w, profile = world
    w.inputs.digest = "g5"
    assert run_decisions(w.store, w.s8, w.inputs, run_id="r2").status == "done"
    code, out, err = _run(root, profile, capsys)
    assert code == 2 and "not the ones S9 published" in err and "plan id" not in out


def test_a_population_error_of_the_reader_is_a_refusal_not_a_traceback(
    world: tuple[World, Path], root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # `DecisionPopulationError` and `DecisionInputError` are not `DecisionNotRun`; they still mean "not current"
    w, profile = world

    def refuse() -> str:
        raise DecisionPopulationError("the router index was not built for this profile's sources")

    w.inputs.global_digest = refuse  # type: ignore[method-assign]
    code, out, err = _run(root, profile, capsys)
    assert code == 2 and "not current" in err and "router index" in err and "plan id" not in out


def test_the_shared_composition_hands_the_reader_what_decide_hands_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F3: `decide`, the review chains and the apply command build the S8 reader through `decision_inputs`
    make_root(root)
    profile = _profile(
        root, **{"vlm.stage.chunk_set": "set-a"}
    )  # a named set: the default null would hide a dropped argument
    config = load_profile(profile, project_root=root.resolve(), mode="apply")
    ds, concepts = decision_parts(config)
    assert ds.chunk_set == "set-a"
    seen: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []

    def reader(*a: Any, **k: Any) -> str:
        seen.append((a[0], a[1:], k))
        return "reader"

    monkeypatch.setattr("curation.decision.StorageDecisionInputs", reader)
    # the S7 stage hash is built against the store's project root
    # T-AF-09 (F-055): composing asks whether a concept-tree pairs shard is committed (test double: none is)
    sentinel = SimpleNamespace(project_root=root.resolve(), read_state=lambda stage, shard: None)
    assert decision_inputs(sentinel, config, ds, concepts) == "reader"
    store, rest, kwargs = seen[0]
    assert store is sentinel and rest == (["a", "f"], concepts)
    # T-VLMCAL: the S7 binding of the profile, and (fix round 1, F1/G1) a lazy S7 stage hash that is this profile's
    stage_hash = kwargs.pop("vlm_stage_hash")
    assert stage_hash() == expected_stage_hash(StageSettings.from_config(config, root.resolve()))
    assert callable(kwargs.pop("eager"))
    assert kwargs.pop("check_routing") is True
    assert kwargs == {
        "chunk_set": ds.chunk_set,
        "rep_stage_hash": rep_hash(FlagsSettings.from_config(config)),
        # T-030 Part 3: an eager profile hands no chain check and no routing binding (both are lazy only)
        "lazy": None,
        "routing": None,
        # T-032 fix round 1 (RV2-3): the profile's probe identity, None while its probe is off
        "routing_probe": None,
        "vlm_binding": vlm_binding_of(config),
        # T-AF-09 (F-055): no committed concept-tree pairs shard, so S8 reads no relations
        "relations": None,
    }
    assert adopted_states(sentinel, config, concepts) is None  # the profile lists no adopted stage
    assert decision_inputs(sentinel, config, ds, concepts, "given-hash") == "reader"
    assert (
        seen[-1][2]["rep_stage_hash"] == "given-hash"
    )  # a hash computed at composition time is used as given


@pytest.mark.parametrize("chain", ["decide", "review-export", "review-import"])
def test_the_representative_hash_is_computed_when_the_chain_is_composed_not_when_the_store_is_open(
    root: Path, monkeypatch: pytest.MonkeyPatch, chain: str
) -> None:
    # an S5 key refusal must surface before `Storage.open` writes its probe record (as before the shared helper)
    from curation.cli import compose

    make_root(root)
    config = load_profile(_profile(root), project_root=root.resolve(), mode="apply")

    class Refusal(Exception):
        pass

    def refuse(config: Any) -> str:
        raise Refusal("an S5 key is refused")

    monkeypatch.setattr(compose, "_rep_stage_hash", refuse)
    with pytest.raises(Refusal):
        compose._CHAINS[chain](config, root, "run-1", None)  # type: ignore[arg-type]  # composing needs no runners
