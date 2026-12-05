"""PF-008: bounded lookup preserves the old Arrow filtering semantics."""

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from curation.decision.errors import DecisionInputError
from curation.decision.run import _cluster_rows, _ClusterIndex


@pytest.mark.parametrize("bad", [None, 0, True])
def test_cluster_budget_required_and_validated(bad):
    from s8_helpers import settings, values

    from curation.decision import DecisionConfigError

    config = values()
    if bad is None:
        del config["decision"]["run"]["cluster_index_max_bytes"]
    else:
        config["decision"]["run"]["cluster_index_max_bytes"] = bad
    with pytest.raises(DecisionConfigError, match="cluster_index_max_bytes"):
        settings(config)


@pytest.mark.parametrize("fail", [False, True])
def test_stage_releases_index_on_success_and_failure(root, monkeypatch, fail):
    from s8_helpers import settings, world

    from curation.decision import run
    from stage_helpers import open_store

    closed = []
    original = run._ClusterIndex.close

    def close(index):
        original(index)
        closed.append(index.table is None and not index.occurrences and not index.representatives)

    monkeypatch.setattr(run._ClusterIndex, "close", close)
    if fail:

        def fail_shard(*args):
            raise RuntimeError("synthetic failure")

        monkeypatch.setattr(run, "decide_shard", fail_shard)
    store = open_store(root)
    try:
        if fail:
            with pytest.raises(RuntimeError, match="synthetic failure"):
                run.run_decisions(store, settings(), world(), run_id="r")
        else:
            assert run.run_decisions(store, settings(), world(), run_id="r").status == "done"
    finally:
        store.close()
    assert closed == [True]


def test_index_once_equals_serial_filter_and_releases():
    rows = [
        {
            "occurrence_id": {"source_id": "s", "relative_path": str(i)},
            "cluster_id": str(i // 2),
            "content_id": str(i),
            "is_rep": i % 2 == 0,
        }
        for i in range(10)
    ]
    rows.append(
        {
            "occurrence_id": {"source_id": "t", "relative_path": "other"},
            "cluster_id": "2",
            "content_id": "other",
            "is_rep": True,
        }
    )
    rows.append(
        {
            "occurrence_id": {"source_id": "s", "relative_path": "0"},
            "cluster_id": "0",
            "content_id": "last",
            "is_rep": False,
        }
    )
    table = pa.Table.from_pylist(rows)

    class CountedTable:
        def __init__(self):
            self.slices = 0

        def __len__(self):
            return len(table)

        def slice(self, start, length):
            self.slices += 1
            return table.slice(start, length)

    counted = CountedTable()
    index = _ClusterIndex(counted, 100000)
    for i in range(5):
        paths = [str(i)]
        found, reps = _cluster_rows(index, "s", paths)
        occ = table["occurrence_id"]
        selected = table.filter(
            pc.and_(
                pc.equal(pc.struct_field(occ, "source_id"), "s"),
                pc.is_in(pc.struct_field(occ, "relative_path"), value_set=pa.array(paths)),
            )
        )
        expected = selected.to_pylist()
        assert found == {r["occurrence_id"]["relative_path"]: r for r in expected}
        expected_reps = {
            r["cluster_id"]: r["content_id"]
            for r in rows
            if r["is_rep"] and r["cluster_id"] in {x["cluster_id"] for x in expected}
        }
        assert reps == expected_reps
    assert counted.slices == len(rows) + 5
    index.close()
    assert index.table is None and not index.occurrences and not index.representatives
    with pytest.raises(DecisionInputError, match="cluster_index_max_bytes"):
        _ClusterIndex(table, 1)
