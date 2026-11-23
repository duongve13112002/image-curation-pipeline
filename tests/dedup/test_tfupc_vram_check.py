"""S4's GPU search follows `runtime.vram_check` like S2 and S3 (T-011b review, T-FUP-C): baseline before the searcher is
built, a wait for a busy device, a comparison after the searcher is released.

No GPU, no `nvidia-smi`, no faiss: the probe is the scripted double of `gp_helpers.FixedProbe` and the engine is the exact
numpy one standing in for the GPU engine (`searcher_factory`); both are labelled doubles. What a real device does (the
CUDA context that stays resident after the searcher is gone, the real faiss memory) is `not_run` here.

Platform note (Linux and Python 3.11): nothing here depends on the OS."""

from __future__ import annotations

import weakref
from pathlib import Path
from typing import Any

import pytest

from curation.dedup import DedupError, run_dedup
from curation.dedup import vram as vram_module
from curation.dedup.corpus import Corpus
from curation.dedup.search import NumpyExact
from dd_helpers import MemoryInputs, corpus_with_groups, fresh_store, make_raw, settings_of
from gp_helpers import IDLE_GPU, FixedProbe

GPU = {"dedup.candidate_search.compute": "gpu"}
BUSY = {0: (4000.0, 8192.0)}  # 4192 MiB free: below the 8 GiB budget of the helper profile
LEAKED = {
    0: (3000.0, 8192.0)
}  # 3000 MiB used after the search: above the 16 MiB tolerance of the helper profile


class Engine:
    """TEST DOUBLE standing in for the GPU engine: the exact numpy search, with a record of when it was built."""

    def __init__(self, probe: FixedProbe | None = None) -> None:
        self.probe = probe
        self.built_after_reads: int | None = None
        self.ref: weakref.ref[Any] | None = None

    def __call__(self, corpus: Corpus, space: Any, settings: Any) -> Any:
        self.built_after_reads = None if self.probe is None else self.probe.calls
        engine = NumpyExact(corpus, space, settings.block_rows)
        self.ref = weakref.ref(engine)
        return engine


def _run(root: Path, probe: Any, engine: Engine | None = None, **overrides: Any) -> Any:
    items, _ = corpus_with_groups()
    sleeps: list[float] = []
    clock = iter(range(10_000))
    summary = run_dedup(
        fresh_store(root),
        settings_of(root, **{**GPU, **overrides}),
        provider=MemoryInputs(make_raw(items)),
        searcher_factory=engine or Engine(),
        vram_probe=probe,
        sleep=sleeps.append,
        clock=lambda: float(next(clock)),
    )
    summary.sleeps = sleeps  # type: ignore[attr-defined]
    return summary


def test_the_baseline_is_read_before_the_searcher_is_built_and_compared_after(root: Path) -> None:
    probe = FixedProbe(IDLE_GPU)
    engine = Engine(probe)
    summary = _run(root, probe, engine)
    assert engine.built_after_reads == 2  # device list, then the baseline: both before the engine exists
    assert probe.calls == 3  # and the comparison after
    assert summary.phases[1].counts["vram"] == {
        "baseline_used_mb": {"0": 0.0},
        "after_used_mb": {"0": 0.0},
    }


def test_the_searcher_is_released_before_the_comparison(root: Path) -> None:
    engine = Engine()
    alive_at_each_read: list[bool] = []

    class Probe(FixedProbe):
        def read(self) -> Any:
            alive_at_each_read.append(engine.ref is not None and engine.ref() is not None)
            return super().read()

    _run(root, Probe(IDLE_GPU), engine)
    assert engine.ref is not None  # it was built
    assert alive_at_each_read == [False, False, False]  # and gone at the last read, the comparison


def test_a_busy_device_is_waited_for_with_the_profile_poll_and_the_search_starts_after_it_frees(
    root: Path,
) -> None:
    probe = FixedProbe(IDLE_GPU, BUSY, BUSY, IDLE_GPU)
    engine = Engine(probe)
    summary = _run(
        root, probe, engine, **{"runtime.vram_check.poll_s": 0.25, "runtime.vram_check.wait_timeout_s": 60}
    )
    assert (
        summary.sleeps == [0.25, 0.25] and engine.built_after_reads == 4
    )  # non-default poll reaches the wait


def test_a_device_that_stays_busy_ends_at_the_wait_timeout_and_nothing_is_searched(root: Path) -> None:
    probe = FixedProbe(BUSY)
    engine = Engine(probe)
    with pytest.raises(DedupError, match=r"before the GPU search: GPU 0: 4192 MiB free"):
        _run(root, probe, engine, **{"runtime.vram_check.wait_timeout_s": 3})
    assert engine.built_after_reads is None  # the factory was never called


def test_a_device_that_did_not_return_to_the_baseline_is_raised(root: Path) -> None:
    with pytest.raises(
        DedupError, match=r"after the GPU search: VRAM is above the baseline .*GPU 0: \+3000 MiB"
    ):
        _run(root, FixedProbe(IDLE_GPU, IDLE_GPU, LEAKED))


def test_a_tolerance_at_the_growth_accepts_it(root: Path) -> None:
    summary = _run(root, FixedProbe(IDLE_GPU, IDLE_GPU, LEAKED), **{"runtime.vram_check.tolerance_mb": 3000})
    assert summary.phases[1].counts["vram"]["after_used_mb"] == {"0": 3000.0}


def test_a_tolerance_below_the_growth_refuses_it(root: Path) -> None:
    with pytest.raises(DedupError, match="tolerance 2999"):
        _run(root, FixedProbe(IDLE_GPU, IDLE_GPU, LEAKED), **{"runtime.vram_check.tolerance_mb": 2999})


def test_without_the_after_check_the_devices_are_not_read_again(root: Path) -> None:
    probe = FixedProbe(IDLE_GPU, IDLE_GPU, LEAKED)
    summary = _run(root, probe, **{"runtime.vram_check.after_must_match_baseline": False})
    assert probe.calls == 2 and "after_used_mb" not in summary.phases[1].counts["vram"]


def test_without_the_before_check_nothing_is_read_at_all(root: Path) -> None:
    probe = FixedProbe(IDLE_GPU)
    overrides = {"runtime.vram_check.before": False, "runtime.vram_check.after_must_match_baseline": False}
    summary = _run(root, probe, **overrides)
    assert probe.calls == 0 and "vram" not in summary.phases[1].counts


def test_a_cpu_search_never_reads_the_devices(root: Path) -> None:
    probe = FixedProbe(IDLE_GPU)
    summary = _run(root, probe, **{"dedup.candidate_search.compute": "cpu"})
    assert probe.calls == 0 and "vram" not in summary.phases[1].counts


def test_a_failing_search_keeps_its_own_error_even_when_the_memory_also_did_not_return(root: Path) -> None:
    def broken(corpus: Corpus, space: Any, settings: Any) -> Any:
        raise RuntimeError("labelled double: the engine failed")

    items, _ = corpus_with_groups()
    with pytest.raises(RuntimeError, match="the engine failed"):
        run_dedup(
            fresh_store(root),
            settings_of(root, **GPU),
            provider=MemoryInputs(make_raw(items)),
            searcher_factory=broken,
            vram_probe=FixedProbe(IDLE_GPU, IDLE_GPU, LEAKED),
        )


def test_only_the_configured_devices_are_checked(root: Path) -> None:
    two = {0: (0.0, 8192.0), 1: (10.0, 16384.0)}
    summary = _run(root, FixedProbe(two), **{"runtime.gpus": [1]})
    assert summary.phases[1].counts["vram"]["baseline_used_mb"] == {"1": 10.0}


def test_a_configured_device_the_probe_does_not_list_is_refused(root: Path) -> None:
    with pytest.raises(DedupError, match=r"runtime.gpus names \[3\]"):
        _run(root, FixedProbe(IDLE_GPU), **{"runtime.gpus": [3]})


def test_the_default_probe_is_nvidia_smi_with_the_profile_query_timeout(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[float] = []

    class FakeSmi(FixedProbe):
        def __init__(self, timeout_s: float, *, teardown_s: float) -> None:
            super().__init__(IDLE_GPU)
            made.extend((timeout_s, teardown_s))

    monkeypatch.setattr(vram_module.devices, "NvidiaSmiProbe", FakeSmi)  # labelled double of the real probe
    _run(root, None, **{"runtime.vram_check.query_timeout_s": 7, "runtime.teardown_timeout_s": 1.25})
    assert made == [7.0, 1.25]
