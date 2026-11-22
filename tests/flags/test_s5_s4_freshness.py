"""Threshold-only S4 freshness on real stored stages with labelled S2 model doubles."""

import pytest
import t030p3_fixture as fx

from curation.dedup import DedupSettings, current_clusters, run_dedup
from curation.flags import FlagsSettings, run_s5
from curation.flags.errors import FlagsInputError
from curation.flags.run import eager_s5_current
from curation.profile import Sentinel
from curation.storage import ShardState


def test_eager_refuses_stale_clusters_then_recovers(tmp_path_factory: pytest.TempPathFactory) -> None:
    root = tmp_path_factory.mktemp("g") / "p"
    root.mkdir()
    values = fx.values(root)
    store = fx.decode_and_early(root, values)
    before = DedupSettings.from_values(values)
    flags = FlagsSettings.from_values(values)
    run_dedup(store, before)

    def original_clusters() -> ShardState:
        return current_clusters(store, before)

    original = original_clusters()
    assert [p.status for p in run_s5(store, flags, s4=original_clusters).phases] == ["done", "done"]
    assert [p.status for p in run_s5(store, flags, s4=original_clusters).phases] == ["resumed", "resumed"]
    changed_values = fx.values(root)
    changed_values["dedup"]["near_dup"]["sscd_cosine_min"] = 0.95
    changed = DedupSettings.from_values(changed_values)
    changed_flags = FlagsSettings.from_values(changed_values)
    assert (before.sscd_cosine_min, changed.sscd_cosine_min) == (0.9, 0.95)
    assert original_clusters() == original

    def changed_clusters() -> ShardState:
        return current_clusters(store, changed)

    with pytest.raises(FlagsInputError, match="dedup_clusters.*run S4"):
        summary = run_s5(store, changed_flags, s4=changed_clusters)
        pytest.fail(f"stale S4 {original.attempt_id}: S5 phases {[p.status for p in summary.phases]}")
    with pytest.raises(FlagsInputError, match="dedup_clusters.*run S4"):
        eager_s5_current(store, changed_flags, s4=changed_clusters)
    with pytest.raises(FlagsInputError, match="require the S4 currency check"):
        run_s5(store, flags)
    unfitted_values = fx.values(root)
    unfitted_values["dedup"]["near_dup"]["sscd_cosine_min"] = Sentinel("fit_from_audit")
    unfitted = DedupSettings.from_values(unfitted_values)
    with pytest.raises(FlagsInputError, match="thresholds unfitted.*sscd_cosine_min"):
        run_s5(store, flags, s4=lambda: current_clusters(store, unfitted))

    run_dedup(store, changed)
    updated = changed_clusters()
    assert updated.stage_hash != original.stage_hash and updated.attempt_id != original.attempt_id
    with pytest.raises(FlagsInputError, match="S4 clusters changed while S5 was reading"):
        run_s5(store, changed_flags, s4=lambda: original)
    assert [p.status for p in run_s5(store, changed_flags, s4=changed_clusters).phases] == ["done", "done"]
    assert [p.status for p in run_s5(store, changed_flags, s4=changed_clusters).phases] == [
        "resumed",
        "resumed",
    ]
    assert len(eager_s5_current(store, changed_flags, s4=changed_clusters)) == 2
