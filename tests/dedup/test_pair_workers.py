"""T-P3SRC P3-03: the pair blocks of S4 run on one thread on `compute: gpu` and on `runtime.cpu_workers` threads on `cpu`.
The single GPU worker is a library invariant (faiss GPU indices are not thread-safe even for reads, docs/note/N156 row 11),
not a deployment choice; the GPU run itself is `not_run` here (no GPU), the tests pin the worker count and the call site."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from curation.dedup import run as dedup_run
from curation.dedup import run_dedup
from curation.dedup.corpus import Corpus
from curation.dedup.run import pair_workers
from curation.dedup.search import NumpyExact
from dd_helpers import MemoryInputs, corpus_with_groups, fresh_store, make_raw, settings_of

GPU = {
    "dedup.candidate_search.compute": "gpu",
    "runtime.vram_check.before": False,  # no nvidia-smi in a CPU test
    "runtime.vram_check.after_must_match_baseline": False,
}


@pytest.mark.parametrize(
    ("compute", "cpu_workers", "blocks", "expected"),
    [
        ("cpu", 4, 10, 4),  # the profile's count
        ("cpu", 4, 2, 2),  # never more threads than blocks
        ("cpu", 1, 10, 1),
        ("cpu", 4, 0, 1),  # at least one
        ("gpu", 1, 10, 1),
        ("gpu", 4, 10, 1),  # a bigger cpu_workers never raises the GPU worker count
        ("gpu", 64, 3, 1),
    ],
)
def test_pair_workers_follow_cpu_workers_on_cpu_and_are_one_on_gpu(
    root: Path, compute: str, cpu_workers: int, blocks: int, expected: int
) -> None:
    s = settings_of(
        root,
        **{
            "dedup.candidate_search.compute": compute,
            "runtime.cpu_workers": cpu_workers,
        },
    )
    assert s.workers == cpu_workers  # the override reaches the settings
    assert pair_workers(s, blocks) == expected


def _run(root: Path, monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> tuple[list[int], set[int]]:
    """Run S4 on a corpus of several blocks with a labelled exact-search double; returns the pool sizes the stage asked for
    and the ids of the threads that searched."""
    sizes: list[int] = []
    threads: set[int] = set()

    class Spy(ThreadPoolExecutor):
        def __init__(self, max_workers: int | None = None, *a: Any, **k: Any) -> None:
            sizes.append(int(max_workers or 0))
            super().__init__(max_workers, *a, **k)

    class Recording(NumpyExact):  # TEST DOUBLE of the engine: same results, records the calling thread
        def search(self, queries: Any, k: int) -> Any:
            threads.add(threading.get_ident())
            return super().search(queries, k)

    def factory(corpus: Corpus, space: Any, settings: Any) -> Any:
        return Recording(corpus, space, settings.block_rows)

    monkeypatch.setattr(dedup_run, "ThreadPoolExecutor", Spy)
    items, _ = corpus_with_groups()
    run_dedup(
        fresh_store(root),
        settings_of(root, **overrides),
        provider=MemoryInputs(make_raw(items)),
        searcher_factory=factory,
    )
    return sizes, threads


def test_the_stage_runs_its_gpu_pair_blocks_on_one_thread_whatever_cpu_workers_says(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sizes, threads = _run(root, monkeypatch, **GPU, **{"runtime.cpu_workers": 3})
    assert sizes == [1]
    assert len(threads) == 1


def test_the_stage_runs_its_cpu_pair_blocks_on_cpu_workers_threads(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sizes, _ = _run(root, monkeypatch, **{"runtime.cpu_workers": 3})
    assert sizes == [3]
