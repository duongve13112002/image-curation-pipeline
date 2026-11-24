"""S8 reads `flags` and `dedup_rep` through a store the REAL S5 writer committed (the T-012 piece 3 add-on, class sweep).

The S8 stage tests feed the stage a labelled in-memory provider, so they could not see a reader looking under another shard id
than the writer's (the router had exactly that defect). Here `run_s5` writes the stages and `StorageDecisionInputs` reads them.
`S5Memory` is the only double (the S5 numeric inputs; its content ids are synthetic). No source is listed, so no S3 chain,
decode index or routing is needed for these two tables."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from c_helpers import s3_settings
from curation.decision import DecisionInputError, DecisionNotRun
from curation.decision.inputs import StorageDecisionInputs
from curation.flags import rep_hash, run_s5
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


def reader(store: Storage, root: Path, chunk_set: str | None = None) -> StorageDecisionInputs:
    free = {
        "input.sources": [{"id": "main", "root": str(root / "in"), "mode": "free_style", "info_root": None}]
    }
    return StorageDecisionInputs(
        store, [], s3_settings(root, **free), chunk_set=chunk_set, rep_stage_hash=rep_hash(s5_settings(root))
    )  # no folder source: no S3 chain is read; the default is the unnamed chunk layout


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


def commit(store: Storage, stage: str, shard: str, name: str = "x.bin") -> None:
    """A small committed shard of another stage: only its attempt id matters to the digest."""
    with store.shard_writer(stage, shard, "sha256:test-stage", "sha256:test-inputs") as w:
        w.write_bytes(name, b"x")


def test_s8_the_global_digest_binds_the_verdicts_and_every_vlm_chunk(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-012 piece 3 fix round 1, F4: the stage tests stand in for the whole digest, so nothing pinned these two inputs.
    `read_routing` is a labelled double here (the router has its own tests); the rest is read from the real store."""
    from curation.decision import inputs as decision_inputs
    from curation.decision.inputs import REVIEWS_FILE, REVIEWS_STAGE
    from curation.decision.verdicts import REVIEWS_SCHEMA
    from curation.vlm.stage_tables import STAGE as VLM_STAGE

    monkeypatch.setattr(
        decision_inputs, "RoutingReader", lambda store, ids, probe=None: lambda: ([], "sha256:routing")
    )
    store = committed_store(root)
    digests = [reader(store, root).global_digest()]
    commit(store, VLM_STAGE, shard_id_for("vlm", "0"))
    digests.append(reader(store, root).global_digest())
    commit(store, VLM_STAGE, shard_id_for("vlm", "1"))
    digests.append(reader(store, root).global_digest())
    with store.shard_writer(REVIEWS_STAGE, shard_id_for(REVIEWS_STAGE, "all"), "sha256:s", "sha256:i") as w:
        w.write_parquet(REVIEWS_FILE, pa.Table.from_pylist([], schema=REVIEWS_SCHEMA))
    digests.append(reader(store, root).global_digest())
    commit(store, VLM_STAGE, shard_id_for("vlm", "0"))  # chunk 0 rewritten: a new attempt
    digests.append(reader(store, root).global_digest())
    assert len(set(digests)) == 5
    assert reader(store, root).global_digest() == digests[-1]  # and it is stable while nothing is committed


def test_s8_reads_the_chunks_of_the_configured_set_only(root: Path) -> None:
    """T-VLMFITID: the unnamed layout `vlm/N` and each set `vlm/<name>/N` are separate runs of one data root; S8 follows
    `vlm.stage.chunk_set` and never reads the chunks of another set, in the rows or in the digest (labelled real store)."""
    from curation.vlm.chunk_sets import chunk_shard_id
    from curation.vlm.stage_tables import STAGE as VLM_STAGE

    store = open_store(root)
    layout = {None: 1, "sc-a": 2, "sc-b": 1}  # set -> number of committed chunks
    for chunk_set, n in layout.items():
        for index in range(n):
            commit(store, VLM_STAGE, chunk_shard_id(chunk_set, index))
    for chunk_set, n in layout.items():
        states = reader(store, root, chunk_set)._chunk_states()
        wanted = [store.read_state(VLM_STAGE, chunk_shard_id(chunk_set, i)) for i in range(n)]
        assert [s.attempt_id for s in states] == [w.attempt_id for w in wanted if w is not None]
    assert reader(store, root, "unwritten")._chunk_states() == []
    # a later chunk written under another set leaves this set's reading alone
    before = [s.attempt_id for s in reader(store, root, "sc-b")._chunk_states()]
    commit(store, VLM_STAGE, chunk_shard_id("sc-a", 2))
    assert [s.attempt_id for s in reader(store, root, "sc-b")._chunk_states()] == before


def test_s8_a_named_set_needs_its_marker_or_a_chunk_0_and_the_unnamed_layout_is_exempt(root: Path) -> None:
    """T-VLMFITP3 (F2), labelled real store: a wrong name has neither; a set S7 stopped in before chunk 0 has the marker; a set
    written before markers existed has chunk 0 and no marker (it stays readable with no migration)."""
    from curation.vlm.chunk_sets import chunk_marker_shard, chunk_shard_id
    from curation.vlm.stage_tables import STAGE as VLM_STAGE

    store = open_store(root)
    commit(store, VLM_STAGE, chunk_marker_shard("marked"))
    commit(store, VLM_STAGE, chunk_shard_id("legacy", 0))
    reader(store, root, "marked").require_chunk_set()
    reader(store, root, "legacy").require_chunk_set()
    reader(store, root, None).require_chunk_set()  # no marker, no chunk: every existing data root
    with pytest.raises(DecisionNotRun, match="'typo' has no marker and no committed chunk"):
        reader(store, root, "typo").require_chunk_set()
    # another set's chunk or marker never vouches for this name
    with pytest.raises(DecisionNotRun, match="'marked2'"):
        reader(store, root, "marked2").require_chunk_set()
    # the pure readers still work for it (the currency check and the export go through them)
    assert reader(store, root, "typo")._chunk_states() == []
    assert reader(store, root, "marked")._chunk_states() == []


def test_s8_the_marker_is_not_in_the_digest(root: Path) -> None:
    """A marker write must not recompute S8: the digest holds the chunk attempt ids only."""
    from curation.vlm.chunk_sets import chunk_marker_shard
    from curation.vlm.stage_tables import STAGE as VLM_STAGE

    store = open_store(root)
    r = reader(store, root, "sc-a")
    assert r._chunk_states() == []
    commit(store, VLM_STAGE, chunk_marker_shard("sc-a"))
    assert r._chunk_states() == []


def test_s8_an_agent_reviews_table_without_content_ids_is_refused_with_the_way_out(root: Path) -> None:
    from curation.decision.inputs import REVIEWS_FILE, REVIEWS_STAGE
    from curation.decision.verdicts import REVIEWS_SCHEMA

    store = open_store(root)
    old = REVIEWS_SCHEMA.remove(REVIEWS_SCHEMA.get_field_index("content_id"))  # the shape of c7b3815
    with store.shard_writer(REVIEWS_STAGE, shard_id_for(REVIEWS_STAGE, "all"), "sha256:s", "sha256:i") as w:
        w.write_parquet(REVIEWS_FILE, pa.Table.from_pylist([], schema=old))
    with pytest.raises(DecisionInputError, match="delete the `agent_reviews` shard"):
        reader(store, root).verdicts()


def test_s8_before_s5_has_committed_the_reader_says_not_run(root: Path) -> None:
    inputs = reader(open_store(root), root)
    with pytest.raises(DecisionNotRun, match="`flags`"):
        inputs.flags()
    with pytest.raises(DecisionNotRun, match="dedup_rep"):
        inputs.clusters()
    with pytest.raises(DecisionNotRun, match="`flags`"):
        inputs.global_digest()
