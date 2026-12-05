"""Regressions for shared population admission accounting."""

from contextlib import contextmanager
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq

from curation.probe import stage


def _population(tmp_path, budget):
    path = tmp_path / "population.parquet"
    vectors = pa.FixedSizeListArray.from_arrays(pa.array([1.0] * 768, type=pa.float32()), 768)
    pq.write_table(pa.table({"content_id": ["a"], "vector": vectors}), path)
    pf = pq.ParquetFile(path)

    @contextmanager
    def open_parquet(*_):
        yield pf

    task = SimpleNamespace(
        src=SimpleNamespace(source_id="s"),
        plan_attempt="p",
        dim=768,
        probe=SimpleNamespace(population_cache_max_bytes=budget(pf)),
    )
    cache = stage.ProbePopulationCache()
    state = SimpleNamespace(files=[SimpleNamespace(key=stage.FILE_POPULATION)])
    cache.load_shared(SimpleNamespace(open_parquet=open_parquet), state, task)
    assert cache.vectors(["a"])["a"].tolist() == [1.0] * 768
    return cache


def test_population_payload_charged_once(tmp_path):
    cache = _population(tmp_path, lambda pf: pf.metadata.row_group(0).total_byte_size + 8192)
    batch = cache.shared_batches[0]
    assert cache.retained >= batch.get_total_buffer_size()
    assert cache.retained < batch.get_total_buffer_size() + batch.nbytes


def test_population_huge_budget_uses_row_group_size(tmp_path):
    _population(tmp_path, lambda _: 2**80)
