"""The three phases of S4 on a synthetic corpus with known duplicate groups, fed by the labelled in-memory provider
(`dd_helpers.MemoryInputs`). The real readers are tested in `test_storage_inputs.py`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.dedup import DedupConfigError, DedupError, run_dedup
from curation.dedup.corpus import Corpus
from curation.dedup.search import NO_NODE, NumpyExact
from curation.dedup.tables import CENTER_STAGE, CLUSTERS_STAGE, PAIRS_STAGE
from dd_helpers import (
    DIM,
    MemoryInputs,
    code,
    committed,
    corpus_with_groups,
    fresh_store,
    make_raw,
    settings_of,
    unit,
)


def clusters_by_name(store: Any, names: dict[str, str]) -> dict[str, dict[str, Any]]:
    return {names[r["content_id"]]: r for r in committed(store, CLUSTERS_STAGE, "all", "clusters.parquet")}


def edges(store: Any, names: dict[str, str]) -> dict[tuple[str, str], dict[str, Any]]:
    rows = committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")
    return {tuple(sorted((names[r["a"]], names[r["b"]]))): r for r in rows}  # type: ignore[misc]


def test_near_needs_both_signals_and_one_signal_is_a_stored_possible_pair(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    summary = run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    assert [p.status for p in summary.phases] == ["done", "done", "done"]
    got = edges(store, names)
    assert got[("g0a", "g0b")]["kind"] == "near" and got[("g0a", "g0b")]["in_cluster"] is True
    assert (
        got[("g1a", "g1b")]["kind"] == "possible" and got[("g1a", "g1b")]["in_cluster"] is False
    )  # hash only
    assert (
        got[("g2a", "g2b")]["kind"] == "possible" and got[("g2a", "g2b")]["in_cluster"] is False
    )  # embedding only
    assert set(got) == {("g0a", "g0b"), ("g1a", "g1b"), ("g2a", "g2b")}  # no other pair is an edge
    c = clusters_by_name(store, names)
    assert c["g0a"]["cluster_id"] == c["g0b"]["cluster_id"] and c["g0a"]["cluster_size"] == 2
    for lone in ("g1a", "g1b", "g2a", "g2b", "g3", "g5"):
        assert c[lone]["cluster_size"] == 1 and c[lone]["guard"] == "none"
    assert c["g4"]["embedding_status"] == "no_descriptor" and c["g4"]["cluster_size"] == 1  # never dropped
    assert len(c) == len(items)


def test_every_occurrence_of_a_content_id_is_in_its_cluster(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    c = clusters_by_name(store, names)
    assert c["g0a"]["n_occurrences"] == 2  # two files, one content id, one row, one cluster
    assert sum(r["n_occurrences"] for r in c.values()) == sum(i[3] for i in items)


def test_pair_values_are_the_stored_scores_of_both_signals(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    got = edges(store, names)
    assert got[("g1a", "g1b")]["phash_dist"] == 0 and got[("g1a", "g1b")]["sscd_cos"] < 0.5
    assert got[("g0a", "g0b")]["phash_dist"] == 2 and got[("g0a", "g0b")]["sscd_cos"] > 0.99
    assert got[("g2a", "g2b")]["phash_dist"] > 4 and got[("g2a", "g2b")]["sscd_cos"] > 0.99
    assert got[("g0a", "g0b")]["via"] == 3  # found by both channels


def test_unfitted_thresholds_run_the_pairs_and_report_the_clusters_as_not_run(root: Path) -> None:
    from curation.profile.sentinels import Sentinel

    items, _ = corpus_with_groups()
    values_key = "dedup.near_dup.sscd_cosine_min"
    from curation.dedup import DedupSettings
    from dd_helpers import dd_values

    values = dd_values(root)
    values["dedup"]["near_dup"]["sscd_cosine_min"] = Sentinel("fit_from_audit")
    values["dedup"]["medoid_cosine_min"] = Sentinel("fit_from_audit")
    settings = DedupSettings.from_values(values)
    assert settings.unfitted() == [values_key, "dedup.medoid_cosine_min"]
    store = fresh_store(root)
    summary = run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    assert [p.status for p in summary.phases] == ["done", "done", "not_run"]
    assert "thresholds unfitted: dedup.near_dup.sscd_cosine_min, dedup.medoid_cosine_min" in summary.text()
    assert committed(store, PAIRS_STAGE, "0", "pairs.parquet") is not None  # the audit export exists
    assert (
        store.read_state(
            CLUSTERS_STAGE,
            __import__("curation.storage.keys", fromlist=["x"]).shard_id_for(CLUSTERS_STAGE, "all"),
        )
        is None
    )


def test_a_second_run_resumes_everything_and_reads_no_table(root: Path) -> None:
    items, names = corpus_with_groups()
    provider = MemoryInputs(make_raw(items))
    run_dedup(fresh_store(root), settings_of(root), provider=provider)
    assert provider.loads == 1
    again = run_dedup(fresh_store(root, resume=True), settings_of(root), provider=provider)
    assert [p.status for p in again.phases] == ["resumed", "resumed", "resumed"]
    assert provider.loads == 1  # a finished corpus is never loaded again
    assert again.phases[1].counts["resumed"] == again.phases[1].counts["blocks"]
    assert clusters_by_name(fresh_store(root), names)["g0a"]["cluster_size"] == 2


def test_resume_false_redoes_every_phase(root: Path) -> None:
    items, _ = corpus_with_groups()
    provider = MemoryInputs(make_raw(items))
    run_dedup(fresh_store(root), settings_of(root), provider=provider)
    again = run_dedup(fresh_store(root, resume=False), settings_of(root), provider=provider)
    assert [p.status for p in again.phases] == ["done", "done", "done"]


def test_a_changed_input_set_recomputes_the_mean_and_every_later_phase(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    before = committed(store, CENTER_STAGE, "corpus", "centering.parquet")[0]["mean"]
    extra = items + [("sha256:g6", code(200), unit(np.eye(DIM, dtype=np.float32)[6] + 0.3), 1)]
    names["sha256:g6"] = "g6"
    changed = MemoryInputs(make_raw(extra), digest="sha256:test-corpus-2")
    summary = run_dedup(fresh_store(root), settings_of(root), provider=changed)
    assert [p.status for p in summary.phases] == ["done", "done", "done"]
    after = committed(store, CENTER_STAGE, "corpus", "centering.parquet")[0]["mean"]
    assert not np.allclose(before, after)  # the new corpus has its own mean; the old one is not reused
    assert len(clusters_by_name(store, names)) == len(extra)


def test_a_failed_block_is_redone_alone_after_a_kill(root: Path) -> None:
    """Blocks of 4 nodes over 9 nodes = 3 blocks; the engine of the second block fails, the first stays committed, the
    rerun computes blocks 1 and 2 only."""
    items, names = corpus_with_groups()
    provider = MemoryInputs(make_raw(items))
    calls: list[int] = []

    class Failing(NumpyExact):
        def search(self, queries: Any, k: int) -> Any:
            calls.append(int(queries[0]))
            if len(calls) == 2:
                raise RuntimeError("injected failure")  # TEST DOUBLE of an interrupted run
            return super().search(queries, k)

    def factory(corpus: Corpus, space: Any, settings: Any) -> Any:
        return Failing(corpus, space, settings.block_rows)

    settings = settings_of(root, **{"runtime.retry_limit": 0, "runtime.cpu_workers": 1})
    with pytest.raises(DedupError, match="failed after 1 tries"):
        run_dedup(fresh_store(root), settings, provider=provider, searcher_factory=factory)
    summary = run_dedup(fresh_store(root), settings, provider=provider)
    pairs = summary.phases[1]
    # block 0 stayed committed; block 1 failed; block 2 may or may not have started before the cancel (a race)
    assert pairs.status == "done" and pairs.counts["resumed"] >= 1 and pairs.counts["computed"] >= 1
    assert pairs.counts["computed"] + pairs.counts["resumed"] == 3
    assert clusters_by_name(fresh_store(root), names)["g0a"]["cluster_size"] == 2


def test_a_corpus_above_the_memory_budget_is_refused(root: Path) -> None:
    from curation.dedup import DedupInputError

    items, _ = corpus_with_groups()
    tiny = settings_of(root, **{"dedup.candidate_search.max_resident_gb": 1e-9})
    with pytest.raises(DedupInputError, match="max_resident_gb"):
        run_dedup(fresh_store(root), tiny, provider=MemoryInputs(make_raw(items)))


def test_above_the_exact_limit_without_faiss_the_stage_refuses_instead_of_comparing_all_pairs(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    items, _ = corpus_with_groups()
    monkeypatch.setitem(sys.modules, "faiss", None)  # `import faiss` raises ImportError
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 3})
    with pytest.raises(DedupConfigError, match="not installed.*refuses instead of comparing all pairs"):
        run_dedup(fresh_store(root), settings, provider=MemoryInputs(make_raw(items)))


def test_a_corpus_with_no_descriptor_still_clusters_by_nothing_and_loses_no_image(root: Path) -> None:
    items = [(f"sha256:n{i}", code(300 + i), None, 1) for i in range(5)]
    names = {i[0]: i[0][7:] for i in items}
    store = fresh_store(root)
    summary = run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    assert summary.phases[0].counts["searchable"] == 0
    assert {r["cluster_size"] for r in clusters_by_name(store, names).values()} == {1}


def test_a_lone_descriptor_equals_the_mean_and_is_degenerate_not_nan(root: Path) -> None:
    items = [("sha256:only", code(1), unit(np.ones(DIM)), 1), ("sha256:none", code(2), None, 1)]
    store = fresh_store(root)
    summary = run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    assert summary.phases[0].counts["degenerate"] == 1 and summary.phases[0].counts["searchable"] == 0
    statuses = {
        r["content_id"]: r["embedding_status"]
        for r in committed(store, CENTER_STAGE, "corpus", "nodes.parquet")
    }
    assert statuses == {"sha256:only": "degenerate", "sha256:none": "no_descriptor"}


def test_the_nodes_table_names_the_first_occurrence_and_the_thumbnail(root: Path) -> None:
    items, names = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    rows = committed(store, CENTER_STAGE, "corpus", "nodes.parquet")
    first = rows[0]
    assert first["node"] == 0 and first["n_occurrences"] == 2 and first["thumb_shard"] == "shard/0.tar"
    assert first["first_relative_path"].endswith("g0a.jpg") and len(first["phash144"]) == 18


def test_the_exact_engine_returns_the_true_neighbours_best_first(root: Path) -> None:
    items, _ = corpus_with_groups()
    settings = settings_of(root)
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 4)
    space = corpus.ok_nodes
    scores, nodes = NumpyExact(corpus, space, 3).search(np.array([0, 1]), 3)
    assert nodes[0, 0] == 0 and nodes[1, 0] == 1  # each query finds itself first
    assert nodes[0, 1] == 1 and nodes[1, 1] == 0  # and its near copy second
    assert (np.diff(scores, axis=1) <= 0).all()
    assert settings.k == 4
    pad_s, pad_n = NumpyExact(corpus, space[:2], 3).search(np.array([0]), 5)  # fewer than k candidates
    assert pad_n[0, 2:].tolist() == [NO_NODE] * 3 and np.isneginf(pad_s[0, 2:]).all()
