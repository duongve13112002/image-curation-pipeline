"""S8 reads `flags` and `dedup_rep` through a store the REAL S5 writer committed (the T-012 piece 3 add-on, class sweep).

The S8 stage tests feed the stage a labelled in-memory provider, so they could not see a reader looking under another shard id
than the writer's (the router had exactly that defect). Here `run_s5` writes the stages and `StorageDecisionInputs` reads them.
`S5Memory` is the only double (the S5 numeric inputs; its content ids are synthetic). No source is listed, so no S3 chain,
decode index or routing is needed for these two tables."""

from __future__ import annotations

from pathlib import Path

import pytest

from c_helpers import s3_settings
from curation.decision import DecisionNotRun
from curation.decision.inputs import StorageDecisionInputs
from curation.flags import run_s5
from curation.flags.tables import FLAGS_STAGE, REP_STAGE
from curation.storage import Storage, shard_id_for
from s5_helpers import S5Image, S5Memory, s5_inputs, s5_settings
from stage_helpers import open_store

CLUSTERS = {"hi": "X", "lo": "X", "solo": "solo"}


def committed_store(root: Path) -> Storage:
    images = [
        S5Image("hi", width=900, height=900, watermark=0.95),
        S5Image("lo", width=400, height=400, watermark=0.1),
        S5Image("solo", width=300, height=300, watermark=0.0),
    ]
    summary = run_s5(
        open_store(root), s5_settings(root), provider=S5Memory(s5_inputs(images, clusters=CLUSTERS))
    )
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "done")]
    return open_store(root)


def reader(store: Storage, root: Path) -> StorageDecisionInputs:
    return StorageDecisionInputs(store, [], s3_settings(root))


def test_s8_reads_the_flags_and_the_representatives_the_s5_writer_committed(root: Path) -> None:
    inputs = reader(committed_store(root), root)
    assert {r["flag"] for r in inputs.flags().to_pylist()} == {"watermark_obvious"}
    clusters = inputs.clusters().to_pylist()
    assert sorted(r["occurrence_id"]["relative_path"] for r in clusters) == ["hi.jpg", "lo.jpg", "solo.jpg"]
    assert sorted(r["rep_occurrence_id"]["relative_path"] for r in clusters if r["is_rep"]) == [
        "lo.jpg",  # `hi` is flagged `reject`, so the representative prefers its cluster mate
        "solo.jpg",
    ]


def test_s8_the_global_digest_stops_at_the_routing_it_does_not_have_after_reading_the_s5_states(
    root: Path,
) -> None:
    store = committed_store(root)
    for stage in (FLAGS_STAGE, REP_STAGE):
        assert store.read_state(stage, shard_id_for(stage, "all")) is not None
    with pytest.raises(DecisionNotRun, match="route|routing|S6"):
        reader(store, root).global_digest()  # both S5 states were found; the first missing input is S6's


def test_s8_before_s5_has_committed_the_reader_says_not_run(root: Path) -> None:
    inputs = reader(open_store(root), root)
    with pytest.raises(DecisionNotRun, match="`flags`"):
        inputs.flags()
    with pytest.raises(DecisionNotRun, match="dedup_rep"):
        inputs.clusters()
    with pytest.raises(DecisionNotRun, match="`flags`"):
        inputs.global_digest()
