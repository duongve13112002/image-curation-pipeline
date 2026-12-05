"""Regression probes for T-AF-23b review findings."""

import multiprocessing as mp
import os
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from test_probe_t032x import _values

import curation.router.run  # noqa: F401 - initialize router before its calibrator dependency
from curation.concepts.errors import ConceptsConfigError
from curation.probe.calibrator import build_doc, parse_doc
from curation.probe.errors import ProbeCalibratorError
from curation.probe.settings import ProbeSettings, RouterProbe
from curation.probe.stage import ProbePopulationCache, nearest_concepts
from curation.profile.config import hashed_values
from curation.profile.load import production_fit_profile_hash


def _settings():
    return ProbeSettings.from_values(_values(hard={"count": 1, "neighbors": 1}))


def test_two_worker_caches_do_not_repeat_s2_reads(monkeypatch, tmp_path):
    import pyarrow.parquet as pq

    from curation.probe import stage

    ref = SimpleNamespace(job=SimpleNamespace(shard_id="one"), gpu_attempt_id="attempt")
    src = SimpleNamespace(source_id="source", s2_digest="digest", refs=[ref])
    task = SimpleNamespace(
        src=src, dim=2, probe=SimpleNamespace(population_cache_max_bytes=100000), plan_attempt="p"
    )
    state_reads, data_reads = [], []
    store = SimpleNamespace(
        read_state=lambda *_: state_reads.append(1) or SimpleNamespace(attempt_id="attempt")
    )

    def read_embeddings(*_):
        store.read_state("s2", "one")
        data_reads.append(1)
        return ["a"], np.ones((1, 2))

    monkeypatch.setattr(stage, "read_embeddings", read_embeddings)
    parent = ProbePopulationCache()
    parent.load(store, task)
    shared = parent.shared_table(100000, 2)
    path = tmp_path / "population.parquet"
    pq.write_table(shared, path)
    store.open_parquet = lambda *_: _open_parquet(path)
    state = SimpleNamespace(attempt_id="p", files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    workers = [ProbePopulationCache(), ProbePopulationCache()]
    for worker in workers:
        worker.load_shared(store, state, task)
        worker.load_shared(store, state, task)
    assert len(data_reads) == 1
    assert len(state_reads) == 1


@contextmanager
def _open_parquet(path):
    import pyarrow.parquet as pq

    yield pq.ParquetFile(path)


def _shared_worker(path, output):
    from curation.probe import stage

    stage.read_embeddings = lambda *_: (_ for _ in ()).throw(AssertionError("worker read S2"))
    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s"),
        plan_attempt="attempt",
        dim=2,
        probe=SimpleNamespace(population_cache_max_bytes=100000),
    )
    worker = ProbePopulationCache()
    store = SimpleNamespace(open_parquet=lambda *_: _open_parquet(path))
    state = SimpleNamespace(files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    worker.load_shared(store, state, task)
    output.put((os.getpid(), worker.vectors(["a"])["a"].tolist()))


def test_shared_index_is_read_by_two_spawned_workers(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path / "population.parquet"
    vector = pa.FixedSizeListArray.from_arrays(pa.array([1.0, 0.0], type=pa.float32()), 2)
    pq.write_table(pa.table({"content_id": ["a"], "vector": vector}), path)
    context = mp.get_context("spawn")
    output = context.Queue()
    workers = [context.Process(target=_shared_worker, args=(str(path), output)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        results = [output.get(timeout=30) for _ in workers]
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
        assert len({pid for pid, _ in results}) == 2
        assert all(vector == [1.0, 0.0] for _, vector in results)
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join()
        output.close()


@pytest.mark.parametrize(("factory", "nprobe"), [("Flat", 1), ("IVF1,Flat", 1)])
def test_exhaustive_indexes_refused(factory, nprobe):
    settings = _settings()
    settings = replace(
        settings, hard_search=replace(settings.hard_search, index_factory=factory, nprobe=nprobe)
    )
    cents = {0: np.array([1.0, 0.0]), 1: np.array([0.0, 1.0])}
    with pytest.raises(ConceptsConfigError, match="concepts.tree.search.index"):
        nearest_concepts(cents, settings)


def test_calibrator_refuses_changed_query_blocks():
    old = _settings()
    new = replace(old, hard_search=replace(old.hard_search, block_rows=old.hard_search.block_rows + 1))
    doc = build_doc(1, 0, model_id="model", probe=old, evidence={})
    with pytest.raises(ProbeCalibratorError, match="settings"):
        parse_doc(doc, new, model_id="model")


def test_router_identity_tracks_changed_query_blocks():
    from curation.router.errors import RouterInputError
    from curation.router.run import ARTIFACT_ABSENT, RoutingReader, routing_probe

    values = _values(hard={"count": 1, "neighbors": 1})
    old = RouterProbe.from_values(values)
    values["concepts"]["tree"]["search"]["block_rows"] += 1
    new = RouterProbe.from_values(values)
    assert old is not None and new is not None
    assert old.view() != new.view()
    recorded, current = routing_probe(old, False), routing_probe(new, False)
    assert recorded is not None and current is not None
    state = SimpleNamespace(parts=lambda: recorded.recorded(ARTIFACT_ABSENT))
    store = SimpleNamespace(read_state=lambda *_: state)
    reader = RoutingReader(store, [], SimpleNamespace(parts=lambda _: current.recorded(ARTIFACT_ABSENT)))
    with pytest.raises(RouterInputError, match="other concepts.probe"):
        reader()


def _budget_profiles():
    values = _values(hard={"count": 1, "neighbors": 1})
    values["decision"]["run"] = {"cluster_index_max_bytes": 1000}
    other = deepcopy(values)
    other["concepts"]["probe"]["population_cache_max_bytes"] += 1
    other["decision"]["run"]["cluster_index_max_bytes"] += 1
    return values, other


def test_operational_budgets_do_not_change_fit_identity():
    values, other = _budget_profiles()
    assert production_fit_profile_hash(values) == production_fit_profile_hash(other)


def test_operational_budgets_do_not_change_profile_identity():
    values, other = _budget_profiles()
    assert hashed_values(values) == hashed_values(other)


def test_cutoff_does_not_change_probe_identity():
    old = _settings()
    new = replace(old, hard_search=replace(old.hard_search, exact_below_concepts=77))
    assert old.view() == new.view()
    assert old.stage_view() == new.stage_view()
