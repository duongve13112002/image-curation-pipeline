"""Apply check (d) with `runtime.adopt_stale_config` listing a stage (T-ADOPTSTALE fix round 1, F1): S9 binds the
provenance counts into its input digest, so check (d) must hash the same inputs through the same function, or
`apply.remove_mode: delete` would refuse every manifest right after S9. The adoption mapping is built from real
committed states (the decisions shards stand in for a decode stage's shards: only their stage hashes matter to the
counts); `collect` itself is covered by `tests/export/test_s9_adopt.py`."""

from __future__ import annotations

from pathlib import Path

import pytest
from apply_helpers import World, apply_settings, make_world, snapshot
from s9_helpers import export_block

from curation.apply import ApplyRefused, run_apply
from curation.decision.run import committed_shards
from curation.export import ExportSettings, run_export
from curation.export.adopted import StageStates


def _listed(w: World, *, current: str) -> dict[str, StageStates]:
    """A listed `decode` whose current hash is `current`: a real state with another hash counts as stale."""
    return {
        "decode": StageStates(current, tuple(st for _ref, st in committed_shards(w.store, w.s8, w.inputs)))
    }


def _world_exported_with(root: Path) -> tuple[World, dict[str, StageStates]]:
    """S8 and S9 as the default world, then S9 again with a listed stage: the counts enter the digest, so S9 rebuilds."""
    w = make_world(root)
    listed = _listed(w, current="sha256:" + "c" * 64)
    assert listed["decode"].states
    summary = run_export(
        w.store,
        ExportSettings.from_values(
            {"purpose": "production", "export": export_block()},
            config_hash=w.s8.config_hash,
        ),
        w.s8,
        w.inputs,
        run_id="r2",
        adopted=listed,
    )
    assert summary.status == "done", summary.text()
    w.adopted = listed
    return w, listed


def test_delete_mode_passes_check_d_right_after_s9_when_a_stage_is_listed(root: Path) -> None:
    w, _ = _world_exported_with(root)
    settings = apply_settings(root, **{"apply.remove_mode": "delete"})
    result = run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert result.plan.summary()["checks"]["d_decisions_current"] == "passed"
    assert result.counts["failed"] == 0 and result.counts["done"] == 9, result.text()


def test_check_d_without_the_provenance_refuses_what_s9_bound_it_to(root: Path) -> None:
    w, _ = _world_exported_with(root)
    before = snapshot(root / "in")
    settings = apply_settings(root, **{"apply.remove_mode": "delete"})
    with pytest.raises(ApplyRefused, match="not the ones S9 published"):
        run_apply(w.store, settings, execute=True, s8=w.s8_check(adopted={}))
    assert snapshot(root / "in") == before and not (root / "out").exists()


def test_check_d_with_other_provenance_or_changed_decisions_still_refuses(root: Path) -> None:
    w, listed = _world_exported_with(root)
    settings = apply_settings(root, **{"apply.remove_mode": "delete"})
    fresh = _listed(w, current=next(iter(listed["decode"].states)).stage_hash)  # no shard is stale any more
    with pytest.raises(ApplyRefused, match="not the ones S9 published"):
        run_apply(w.store, settings, execute=True, s8=w.s8_check(adopted=fresh))
    w.inputs.digest = "g2"  # an earlier stage was rerun: the committed decisions are stale
    with pytest.raises(ApplyRefused, match="not current"):
        run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert not (root / "out").exists()


def test_without_a_listed_stage_check_d_is_the_digest_it_was(root: Path) -> None:
    w = make_world(root)
    assert w.adopted is None and w.s8_check().adopted is None
    result = run_apply(w.store, apply_settings(root), execute=True, s8=w.s8_check())
    assert result.plan.summary()["checks"]["d_decisions_current"] == "passed"
