"""Search engines, the approximate path, the recall probe and the audit export.

The torch and faiss tests skip with a reason when the package is absent (CI installs faiss-cpu; torch only on the GPU
profile). The approximate engine of the stage tests is a labelled double of the same interface (`DroppingSearcher`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.dedup import AUDIT_COLUMNS, DedupConfigError, DedupStale, read_audit, run_dedup
from curation.dedup.corpus import Corpus
from curation.dedup.run import key_of
from curation.dedup.search import NumpyExact, make_exact_searcher, make_searcher
from curation.dedup.tables import CLUSTERS_STAGE
from curation.storage.keys import shard_id_for
from dd_helpers import DIM, MemoryInputs, committed, corpus_with_groups, fresh_store, make_raw, settings_of


def random_corpus(n: int, seed: int = 0) -> Corpus:
    rng = np.random.default_rng(seed)
    items = []
    for i in range(n):
        v = rng.standard_normal(DIM).astype(np.float32)
        items.append((f"sha256:{i:03d}", np.zeros(18, dtype=np.uint8) + i % 251, v / np.linalg.norm(v), 1))
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 8)
    return corpus


def report_of(store: Any) -> dict[str, Any]:
    state = store.read_state(CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, "all"))
    return dict(json.loads(store.read_listed(state, key_of(state, "dedup_report.json"))))


class DroppingSearcher(NumpyExact):
    """TEST DOUBLE of an approximate engine: exact search that loses the best non-self neighbour of every query."""

    name = "double_dropping"

    def search(self, queries: Any, k: int) -> Any:
        scores, nodes = super().search(queries, k)
        scores[:, 1] = -np.inf
        nodes[:, 1] = -1
        return scores, nodes


def dropping_factory(corpus: Corpus, space: Any, settings: Any) -> Any:
    return DroppingSearcher(corpus, space, settings.block_rows)


def test_the_torch_engine_agrees_with_the_numpy_engine() -> None:
    torch = pytest.importorskip("torch", reason="torch is installed only in the GPU profile")
    del torch
    from curation.dedup.search import TorchExact

    corpus = random_corpus(40)
    space = corpus.ok_nodes
    queries = np.arange(0, 40, 3, dtype=np.int64)
    s_np, n_np = NumpyExact(corpus, space, 7).search(queries, 5)
    s_t, n_t = TorchExact(corpus, space, 7, "cpu").search(queries, 5)
    np.testing.assert_allclose(s_np, s_t, atol=1e-6)
    assert (n_np == n_t).all()


def test_a_gpu_compute_without_a_usable_cuda_device_is_refused_not_run_on_the_cpu(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch", reason="torch is installed only in the GPU profile")
    # TEST DOUBLE of the device query `_cuda_device` makes: the condition is created here, so the result does not depend on
    # the machine's hardware (a GPU developer machine, CI and a GPU server all see "no CUDA device")
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    corpus = random_corpus(10)
    settings = settings_of(root, **{"dedup.candidate_search.compute": "gpu"})
    with pytest.raises(DedupConfigError, match="no CUDA device"):
        make_exact_searcher(corpus, corpus.ok_nodes, settings)


def test_a_gpu_compute_with_multiple_devices_builds_a_distributed_exact_engine(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch", reason="torch is installed only in the GPU profile")
    from curation.dedup import search

    monkeypatch.setattr(search, "_verify_cuda_uuids", lambda settings, physical, ordinals: None)
    # the device query is doubled the other way, so the id mapping is proven without a GPU: construction allocates nothing
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 2)
    corpus = random_corpus(10)
    settings = settings_of(root, **{"dedup.candidate_search.compute": "gpu", "runtime.gpus": [1, 0]})
    searcher = make_exact_searcher(corpus, corpus.ok_nodes, settings)
    assert searcher.name == "exact_torch_cuda" and searcher.devices == ("cuda:1", "cuda:0")  # type: ignore[attr-defined]


def test_the_faiss_index_returns_the_exact_neighbours_when_every_list_is_probed(root: Path) -> None:
    pytest.importorskip("faiss", reason="faiss-cpu is not installed")
    corpus = random_corpus(80)
    space = corpus.ok_nodes
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    index = make_searcher(corpus, space, settings)
    assert index.name == "faiss:IVF4,Flat"
    queries = np.arange(0, 80, 5, dtype=np.int64)
    s_ex, n_ex = NumpyExact(corpus, space, 16).search(queries, 5)
    s_ix, n_ix = index.search(queries, 5)
    np.testing.assert_allclose(s_ex, s_ix, atol=1e-5)
    # Not `n_ex == n_ix`: two neighbours with the same score may swap ranks (or one of them fall outside the top 5)
    # under another BLAS or SIMD width. Every neighbour scored clearly above the 5th one must be returned by both.
    for row in range(len(queries)):
        cutoff = float(s_ex[row, -1])
        clear = {int(n) for n, s in zip(n_ex[row], s_ex[row], strict=True) if s > cutoff + 1e-5}
        assert clear <= {int(n) for n in n_ix[row]}
        got = corpus.centered(n_ix[row]) @ corpus.centered(queries[row : row + 1])[0]
        np.testing.assert_allclose(
            np.sort(got)[::-1], s_ex[row], atol=1e-5
        )  # the ids it returned score as claimed


def test_a_factory_without_nprobe_is_refused_because_the_setting_would_be_ignored(root: Path) -> None:
    pytest.importorskip("faiss", reason="faiss-cpu is not installed")
    corpus = random_corpus(20)
    settings = settings_of(
        root,
        **{
            "dedup.candidate_search.exact_below_occurrences": 0,
            "dedup.candidate_search.index.factory": "Flat",
        },
    )
    with pytest.raises(DedupConfigError, match="no nprobe parameter"):
        make_searcher(corpus, corpus.ok_nodes, settings)


def test_a_gpu_index_on_a_cpu_only_faiss_is_refused(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    faiss = pytest.importorskip("faiss", reason="faiss-cpu is not installed")
    # the real faiss module with its device count doubled to 0: the test also holds on a machine with the GPU build
    monkeypatch.setattr(faiss, "get_num_gpus", lambda: 0)
    corpus = random_corpus(20)
    settings = settings_of(
        root, **{"dedup.candidate_search.exact_below_occurrences": 0, "dedup.candidate_search.compute": "gpu"}
    )
    with pytest.raises(DedupConfigError, match="no GPU support"):
        make_searcher(corpus, corpus.ok_nodes, settings)


def test_the_stage_runs_end_to_end_on_the_faiss_index_and_reports_the_recall(root: Path) -> None:
    pytest.importorskip("faiss", reason="faiss-cpu is not installed")
    items, names = corpus_with_groups()
    store = fresh_store(root)
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    summary = run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    assert summary.phases[1].counts["approximate"] is True
    rows = {names[r["content_id"]]: r for r in committed(store, CLUSTERS_STAGE, "all", "clusters.parquet")}
    assert rows["g0a"]["cluster_id"] == rows["g0b"]["cluster_id"]
    report = report_of(store)
    assert report["search"]["engines"] == ["faiss:IVF4,Flat"]
    assert report["search"]["recall_probe"]["recall"] == 1.0  # nprobe 4 of nlist 4: every list is probed


def test_the_recall_probe_measures_what_an_approximate_engine_misses(root: Path) -> None:
    items, _ = corpus_with_groups()
    store = fresh_store(root)
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)), searcher_factory=dropping_factory)
    probe = report_of(store)["search"]["recall_probe"]
    assert probe["queries"] == 5 and probe["true_neighbours"] > 0
    assert (
        probe["found"] < probe["true_neighbours"] and 0 <= probe["recall"] < 1
    )  # the double drops real neighbours


def test_the_probe_is_off_with_zero_queries_and_never_runs_on_an_exact_engine(root: Path) -> None:
    items, _ = corpus_with_groups()
    for overrides in (
        {
            "dedup.candidate_search.exact_below_occurrences": 0,
            "dedup.candidate_search.recall_probe.queries": 0,
        },
        {},  # exact engine: nothing approximate to measure
    ):
        sub = root / ("a" if overrides else "b")
        sub.mkdir()
        store = fresh_store(sub)
        run_dedup(
            store,
            settings_of(sub, **overrides),
            provider=MemoryInputs(make_raw(items)),
            searcher_factory=dropping_factory,
        )
        assert report_of(store)["search"]["recall_probe"] is None


def test_a_hash_that_the_embedding_channel_missed_is_still_found_and_a_missed_embedding_pair_is_flagged(
    root: Path,
) -> None:
    """The dropping engine loses embedding neighbours; the hash channel still finds g0 and g1, so a pair stays visible."""
    items, names = corpus_with_groups()
    store = fresh_store(root)
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)), searcher_factory=dropping_factory)
    kinds = {
        tuple(sorted((names[r["a"]], names[r["b"]]))): r["via"]
        for r in committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")
    }
    assert kinds[("g1a", "g1b")] == 1  # hash only
    assert (
        "g2a",
        "g2b",
    ) not in kinds  # the embedding-only pair was lost with the dropped neighbour (recall < 1)


def test_the_audit_export_lists_every_pair_with_both_signals_and_no_threshold(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    settings = settings_of(root)
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    table = read_audit(store, settings)
    rows = table.to_pylist()
    assert {tuple(sorted((names[r["a_content_id"]], names[r["b_content_id"]]))) for r in rows} == {
        ("g0a", "g0b"),
        ("g1a", "g1b"),
        ("g2a", "g2b"),
    }
    g0 = next(r for r in rows if names[r["a_content_id"]] == "g0a")
    assert g0["a_n_occurrences"] == 2 and g0["a_first_relative_path"].endswith("g0a.jpg") and g0["via"] == 3
    assert g0["a_thumb_shard"] == "shard/0.tar" and g0["a_thumb_offset"] == 0
    assert tuple(table.column_names) == AUDIT_COLUMNS


def test_the_audit_export_is_available_while_the_thresholds_are_unfitted(root: Path) -> None:
    from curation.dedup import DedupSettings
    from curation.profile.sentinels import Sentinel
    from dd_helpers import dd_values

    values = dd_values(root)
    values["dedup"]["max_cluster_size"] = Sentinel("fit_from_audit")
    settings = DedupSettings.from_values(values)
    items, _ = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    assert read_audit(store, settings).num_rows == 3  # A7 can fit the thresholds from this table


def test_the_audit_export_refuses_pairs_of_another_centering(root: Path) -> None:
    items, _ = corpus_with_groups()
    store = fresh_store(root)
    settings = settings_of(root)
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    # only the centering is recomputed (another corpus): the committed pair files still name the old centering
    from curation.dedup.run import _Run

    other = MemoryInputs(make_raw(items[:-1]), digest="sha256:other")
    _Run(fresh_store(root), settings, other, make_searcher).center()
    with pytest.raises(DedupStale, match="belongs to another centering"):
        read_audit(fresh_store(root), settings)


@pytest.mark.parametrize(
    "override",
    [
        {"dedup.near_dup.start.sscd_cosine_min": 0.7},
        {"dedup.near_dup.start.phash_hamming_max": 10},
        {"dedup.candidate_search.k": 9},
        {"dedup.candidate_search.hash_k": 9},
        {
            "dedup.candidate_search.exact_below_occurrences": 0
        },  # another engine (the index) than the stored pairs
    ],
    ids=lambda o: next(iter(o)),
)
def test_the_audit_export_refuses_pairs_searched_under_other_settings(
    root: Path, override: dict[str, Any]
) -> None:
    items, _ = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    assert read_audit(fresh_store(root), settings_of(root)).num_rows == 3  # the same settings read it
    with pytest.raises(DedupStale, match="searched under other dedup settings"):
        read_audit(fresh_store(root), settings_of(root, **override))


def test_the_audit_export_refuses_a_store_with_no_stage_run(root: Path) -> None:
    with pytest.raises(DedupStale, match="no committed dedup_center"):
        read_audit(fresh_store(root), settings_of(root))
