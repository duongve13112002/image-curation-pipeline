"""F-028, decision 375: mixed prior families must not exclude both available independent judges."""

from s8_helpers import jpeg, set_in, settings, values, world
from test_s8_stage import verdict

import curation.decode
from curation.decision import run_decisions
from curation.review import ReviewSettings, export_review
from curation.review.export import read_parquet
from stage_helpers import open_store


def test_second_judge_batches_remain_runnable(tmp_path, monkeypatch):
    # test double: image decoding is unrelated to the exporter's family grouping.
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))
    store, inputs = open_store(tmp_path), world()  # test double: synthetic committed stage inputs.
    inputs.verdict_rows = [
        {**verdict("dogs/2.jpg", "reject"), "agent": "judge-a"},
        {
            **verdict("free/2.jpg", "reject", content="c7"),
            "occurrence_id": {"source_id": "f", "relative_path": "free/2.jpg"},
            "agent": "judge-b",
        },
    ]
    vals = set_in(values(), "review.monitor_sample_max", 0)
    ds, rs = settings(vals), ReviewSettings.from_values(vals)
    run_decisions(store, ds, inputs, run_id="r1")
    result = export_review(store, ds, rs, inputs, "run-a")
    assert result.second_judge_items == 2
    for number in range(1, (result.items + rs.batch_size - 1) // rs.batch_size + 2):
        key = f"review/run-a/batch-{number}.parquet"
        if store.stat(key) is not None:
            for row in read_parquet(store, key).to_pylist():
                assert {"judge-a", "judge-b"} - set(row["exclude_agents"])
