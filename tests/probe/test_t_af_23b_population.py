"""PF-002: worker population reuse, bounded admission and first-shard equality."""

from contextlib import contextmanager
from queue import SimpleQueue
from types import SimpleNamespace

import numpy as np
import pytest

from curation.probe.errors import ProbeStale
from curation.probe.stage import ProbePopulationCache


def test_probe_blocks_share_population_read(monkeypatch, tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from curation.probe import stage

    ref = SimpleNamespace(job=SimpleNamespace(shard_id="s2"), gpu_attempt_id="s2")
    store = SimpleNamespace(
        resume_check=lambda *args: SimpleNamespace(done=False),
        read_state=lambda _, shard: SimpleNamespace(
            attempt_id=shard, files=[SimpleNamespace(key=stage.FILE_POPULATION)]
        ),
    )
    table = pa.table(
        {"concept_ordinal": [0, 1], "content_id": ["a", "b"], "positive": [True, True], "fold": [0, 0]}
    )
    reads = []
    plan_reads = []
    index_reads = []
    vector = pa.FixedSizeListArray.from_arrays(pa.array([1.0, 0.0, 0.0, 1.0]), 2)
    path = tmp_path / "population.parquet"
    pq.write_table(pa.table({"content_id": ["a", "b"], "vector": vector}), path)

    @contextmanager
    def open_parquet(*_args):
        index_reads.append(1)
        yield pq.ParquetFile(path)

    store.open_parquet = open_parquet

    def read_plan(*args):
        plan_reads.append(1)
        return table

    monkeypatch.setattr(stage, "read_listed_table", read_plan)

    def embeddings(*args):
        reads.append(1)
        return ["a", "b"], np.array([[1.0, 0.0], [0.0, 1.0]])

    monkeypatch.setattr(stage, "read_embeddings", embeddings)
    monkeypatch.setattr(stage, "block_models", lambda *args: [])
    commits = []

    def commit(*args):
        commits.append(args[-1])
        return "attempt", None

    monkeypatch.setattr(stage, "commit_shard", commit)
    src = stage.SourceInputs("s", (ref,), (("a", 0), ("b", 1)), "c", "c", "d")
    probe = SimpleNamespace(population_cache_max_bytes=100000)
    cache = ProbePopulationCache()
    for i in range(2):
        task = stage.ProbeTask(src, "p", "p", str(i), "d", "h", i, i + 1, probe, 2, None)
        stage.run_block(store, task, "numpy", "cpu", cache)
    assert len(reads) == 0
    assert len(index_reads) == 1
    assert len(plan_reads) == 1
    for i in range(2):
        task = stage.ProbeTask(src, "p", "p", str(i), "d", "h", i, i + 1, probe, 2, None)
        stage.run_block(store, task, "numpy", "cpu")
    assert len(reads) == 0
    assert len(index_reads) == 3
    assert len(plan_reads) == 3
    for shared, serial in zip(commits[:2], commits[2:], strict=True):
        assert shared.keys() == serial.keys()
        assert all(shared[name].equals(serial[name]) for name in shared)
    cache.close()
    assert not cache.plan_rows and cache.plan_attempt is None


@pytest.mark.parametrize("fail", [False, True])
def test_worker_releases_cache_on_stop_and_failure(monkeypatch, tmp_path, fail):
    from curation.concepts import worker

    closed = []
    cache = SimpleNamespace(close=lambda: closed.append(True))
    store = SimpleNamespace(close=lambda *_: None)
    host = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker.Storage, "open", lambda *args, **kwargs: store)
    monkeypatch.setattr(worker, "ModelHost", lambda *args: host)
    monkeypatch.setattr(worker, "make_backend", lambda *args: None)

    def handle(task, args, store, backend, host, state):
        state.probe = cache
        if fail:
            raise KeyboardInterrupt("synthetic failure")
        return SimpleNamespace(worker_id=-1)

    monkeypatch.setattr(worker, "_handle", handle)
    jobs, results = SimpleQueue(), SimpleQueue()
    jobs.put(("task", SimpleNamespace(shard_id="one")))
    jobs.put(("stop",))
    args = SimpleNamespace(
        worker_id=0,
        project_root=str(tmp_path),
        storage_settings=None,
        run_id="r",
        writer_session=None,
        writer_fence=None,
        settings=SimpleNamespace(gpu=SimpleNamespace(models_dir="m")),
        adapter_factory=None,
        compute="cpu",
        backend_name="numpy",
    )
    worker.worker_main(args, jobs, results)
    assert closed == [True]


def test_population_once_first_shard_and_release(monkeypatch):
    from curation.probe import stage

    refs = [SimpleNamespace(job=SimpleNamespace(shard_id=str(i)), gpu_attempt_id=str(i)) for i in range(2)]
    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s", s2_digest="d", refs=refs),
        dim=2,
        probe=SimpleNamespace(population_cache_max_bytes=100000),
    )
    store = SimpleNamespace(read_state=lambda _, shard: SimpleNamespace(attempt_id=shard))
    calls = []

    def read(_store, ref, _dim):
        calls.append(ref.job.shard_id)
        return (
            (["a", "b"], np.array([[1, 0], [0, 1]], dtype=np.float32))
            if len(calls) == 1
            else (["a", "c"], np.array([[9, 9], [1, 1]], dtype=np.float32))
        )

    monkeypatch.setattr(stage, "read_embeddings", read)
    cache = ProbePopulationCache()
    cache.load(store, task)
    cache.load(store, task)
    assert calls == ["0", "1"]
    vectors = cache.vectors(["a", "c"])
    np.testing.assert_array_equal(vectors["a"], [1, 0])
    np.testing.assert_array_equal(vectors["c"], [1, 1])
    store.read_state = lambda *_: SimpleNamespace(attempt_id="changed")
    with pytest.raises(ProbeStale, match="changed while the probe ran"):
        cache.load(store, task)
    assert cache.key is None and not cache.rows and not cache.arrays
    store.read_state = lambda _, shard: SimpleNamespace(attempt_id=shard)
    cache.close()
    assert cache.key is None and not cache.rows and not cache.arrays
    task.probe.population_cache_max_bytes = 1
    with pytest.raises(ProbeStale, match="population_cache_max_bytes"):
        cache.load(store, task)
    assert cache.key is None and not cache.rows and not cache.arrays
