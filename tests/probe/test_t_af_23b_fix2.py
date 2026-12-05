"""Budget regressions for root-only sources and partial resume."""

from contextlib import contextmanager
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.probe import run, stage
from curation.probe.errors import ProbeStale


def test_no_concepts_commits_empty_plan_without_loading_s2(monkeypatch):
    src = stage.SourceInputs("s", (object(),), (), "c", "d", "s2")
    store = SimpleNamespace(resume_check=lambda *_: SimpleNamespace(done=False))
    probe = SimpleNamespace(hard_count=1, population_cache_max_bytes=1, concept_block=1, seed=0)
    monkeypatch.setattr(stage.ProbePopulationCache, "load", lambda *_: pytest.fail("loaded S2"))
    written = []
    monkeypatch.setattr(run, "write_plan", lambda *args: written.append(args))
    counts = {}
    nodes = run._source_nodes(store, probe, src, 0, "hash", {}, 2, None, counts)
    nodes[0].start()
    assert len(written) == 1
    assert written[0][-2].num_rows == written[0][-1].num_rows == 0
    assert counts["plan_written"] == 1


def test_empty_plan_commits_and_resumes(root, monkeypatch):
    from curation.concepts.inputs import read_listed_table
    from curation.probe.tables import FILE_PLAN, STAGE_PLAN, plan_shard_id
    from stage_helpers import open_store

    store = open_store(root)
    src = stage.SourceInputs("s", (object(),), (), "c", "d", "s2")
    probe = SimpleNamespace(hard_count=1, population_cache_max_bytes=1, concept_block=1, seed=0)
    monkeypatch.setattr(stage.ProbePopulationCache, "load", lambda *_: pytest.fail("loaded S2"))
    counts = {}
    nodes = run._source_nodes(store, probe, src, 0, "hash", {}, 2, None, counts)
    nodes[0].start()
    state = store.read_state(STAGE_PLAN, plan_shard_id("s"))
    assert state is not None
    assert read_listed_table(store, state, FILE_PLAN).num_rows == 0
    assert read_listed_table(store, state, stage.FILE_POPULATION).num_rows == 0
    assert nodes[1].start() == []
    nodes[0].start()
    assert counts == {"plan_written": 1, "blocks_queued": 0, "plan_resumed": 1}
    assert store.read_state(STAGE_PLAN, plan_shard_id("s")).attempt_id == state.attempt_id


def test_shared_population_refuses_from_metadata_before_decode(tmp_path, monkeypatch):
    path = tmp_path / "population.parquet"
    vectors = pa.FixedSizeListArray.from_arrays(pa.array([1.0, 0.0] * 100), 2)
    pq.write_table(pa.table({"content_id": [str(i) for i in range(100)], "vector": vectors}), path)
    pf = pq.ParquetFile(path)

    @contextmanager
    def open_parquet(*_):
        class Reader:
            metadata = pf.metadata

            def iter_batches(self, **_kwargs):
                pytest.fail("decoded before checking metadata")

        yield Reader()

    store = SimpleNamespace(open_parquet=open_parquet, read_table=lambda *_: pytest.fail("whole-table read"))
    state = SimpleNamespace(files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s"),
        plan_attempt="p",
        dim=2,
        probe=SimpleNamespace(population_cache_max_bytes=10),
    )
    with pytest.raises(ProbeStale, match="population_cache_max_bytes"):
        stage.ProbePopulationCache().load_shared(store, state, task)


def test_oversized_row_group_refused_before_decode(tmp_path):
    path = tmp_path / "population.parquet"
    vectors = pa.FixedSizeListArray.from_arrays(pa.array([1.0, 0.0]), 2)
    pq.write_table(pa.table({"content_id": ["x" * 2000], "vector": vectors}), path)
    pf = pq.ParquetFile(path)

    @contextmanager
    def open_parquet(*_):
        class Reader:
            metadata = pf.metadata

            def iter_batches(self, **_kwargs):
                pytest.fail("decoded oversized row group")

        yield Reader()

    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s"),
        plan_attempt="p",
        dim=2,
        probe=SimpleNamespace(population_cache_max_bytes=1000),
    )
    state = SimpleNamespace(files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    with pytest.raises(ProbeStale, match="row group"):
        stage.ProbePopulationCache().load_shared(SimpleNamespace(open_parquet=open_parquet), state, task)


def test_shared_population_reads_multiple_row_groups(tmp_path):
    path = tmp_path / "population.parquet"
    vectors = pa.FixedSizeListArray.from_arrays(pa.array([1.0, 0.0, 0.0, 1.0]), 2)
    pq.write_table(pa.table({"content_id": ["a", "b"], "vector": vectors}), path, row_group_size=1)

    @contextmanager
    def open_parquet(*_):
        yield pq.ParquetFile(path)

    store = SimpleNamespace(open_parquet=open_parquet)
    state = SimpleNamespace(files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s"),
        plan_attempt="p",
        dim=2,
        probe=SimpleNamespace(population_cache_max_bytes=100000),
    )
    cache = stage.ProbePopulationCache()
    cache.load_shared(store, state, task)
    assert cache.vectors(["a", "b"])["b"].tolist() == [0.0, 1.0]
    assert len(cache.shared_batches) == 2
    assert cache.retained >= sum(batch.get_total_buffer_size() for batch in cache.shared_batches)
    assert cache.peak_retained <= task.probe.population_cache_max_bytes
    task.probe.population_cache_max_bytes = cache.peak_retained - 1
    with pytest.raises(ProbeStale, match="population_cache_max_bytes"):
        stage.ProbePopulationCache().load_shared(store, state, task)
