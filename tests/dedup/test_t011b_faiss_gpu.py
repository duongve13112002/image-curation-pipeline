"""T-011b: the faiss GPU path of S4, chosen by the profile (`dedup.candidate_search.compute: gpu`, `runtime.gpus`,
`index.gpu_layout`, `runtime.vram_budget_gb`).

No GPU and no GPU build exist where these tests run. `FakeFaiss` below is a LABELLED TEST DOUBLE of the faiss module: it
records the order of the calls `FaissIndex` makes and mimics the signatures read from the v1.16.0 sources (N156); it is
not evidence that a real GPU index works (`not_run`: needs a Linux GPU, docs/dependencies-and-environments.md)."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.dedup import DedupConfigError, DedupSettings
from curation.dedup.corpus import Corpus
from curation.dedup.search import FaissIndex, estimate_gpu_index_bytes, make_searcher
from curation.gpu_pass.environment import CUDA_ORDER
from dd_helpers import DIM, dd_values, make_raw, minus, settings_of

# bytes per stored vector the fake index reports: 128 MiB, so that 20 test vectors stand for a corpus that fills a GPU
# (the model working sets of the helper profile need a budget of at least 1 GiB, so a tiny budget is not an option)
CODE_SIZE = 1 << 27


class FakeIndex:
    def __init__(self, log: list[str]) -> None:
        self.log, self.is_trained = log, False
        self.nprobe: int | None = None
        self.rows = 0

    def train(self, x: Any) -> None:
        self.log.append("train")
        self.is_trained = True

    def add(self, x: Any) -> None:
        self.log.append("add")
        self.rows += len(x)


class FakeIvf:
    code_size = CODE_SIZE


class FakeOptions:
    shard = False


class FakeFaiss:
    """TEST DOUBLE of the faiss module (calls recorded in `log`)."""

    METRIC_INNER_PRODUCT = 0

    def __init__(self, gpus: int, *, factory_has_nprobe: bool = True) -> None:
        self.log: list[str] = []
        self.gpus, self.has_nprobe = gpus, factory_has_nprobe
        self.cloned: dict[str, Any] = {}
        self.GpuMultipleClonerOptions = FakeOptions

        class Resource:
            def setTempMemory(self, size: int) -> None:
                self.size = size

        self.StandardGpuResources = Resource
        fake = self

        class ParameterSpace:
            def set_index_parameter(self, index: FakeIndex, name: str, value: int) -> None:
                if not fake.has_nprobe:
                    raise RuntimeError("no such parameter")
                fake.log.append(f"{name}={value}")
                index.nprobe = value

        self.ParameterSpace = ParameterSpace

    def get_num_gpus(self) -> int:
        return self.gpus

    def index_factory(self, dim: int, spec: str, metric: int) -> FakeIndex:
        self.log.append(f"factory:{spec}")
        return FakeIndex(self.log)

    def extract_index_ivf(self, index: FakeIndex) -> FakeIvf:
        return FakeIvf()

    def index_cpu_to_gpus_list(
        self, index: FakeIndex, co: Any = None, gpus: Any = None, ngpu: int = -1
    ) -> str:
        self.log.append("clone")
        self.cloned = {"index": index, "shard": co.shard, "gpus": gpus, "nprobe_at_clone": index.nprobe}
        return "gpu-index"

    def index_cpu_to_gpu_multiple_py(self, resources: Any, index: FakeIndex, co: Any, gpus: Any) -> str:
        self.resources = resources
        return self.index_cpu_to_gpus_list(index, co=co, gpus=gpus)


class FakeCpuBuild(FakeFaiss):
    """What `faiss-cpu` 1.16.0 looks like here (N135 row 2): the GPU function names exist, no device is counted."""

    def __init__(self) -> None:
        super().__init__(gpus=0)

    def index_cpu_to_gpus_list(self, *a: Any, **k: Any) -> Any:  # pragma: no cover - must never be reached
        raise AssertionError("a CPU build must be refused before the clone")


def corpus_of(n: int) -> Corpus:
    rng = np.random.default_rng(0)
    items = []
    for i in range(n):
        v = rng.standard_normal(DIM).astype(np.float32)
        items.append((f"sha256:{i:03d}", np.zeros(18, dtype=np.uint8) + i % 251, v / np.linalg.norm(v), 1))
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 8)
    return corpus


def gpu_settings(root: Path, **extra: Any) -> DedupSettings:
    if "dedup.candidate_search.vram_reservation_gb" not in extra:
        extra["dedup.candidate_search.vram_reservation_gb"] = extra.get(
            "runtime.vram_budget_gb", dd_values(root)["runtime"]["vram_budget_gb"]
        )
    return settings_of(
        root,
        **{
            "dedup.candidate_search.exact_below_occurrences": 0,
            "dedup.candidate_search.compute": "gpu",
            **extra,
        },
    )


@pytest.fixture
def use_faiss(monkeypatch: pytest.MonkeyPatch) -> Any:
    from curation.dedup import search

    # TEST DOUBLE: FAISS tests simulate GPUs and do not access nvidia-smi or CUDA.
    monkeypatch.setattr(
        search, "_verify_cuda_uuids", lambda settings, physical, ordinals: None, raising=False
    )
    # The fake stands for a GPU build already imported, which `set_cuda_device_order` accepts only in a process that
    # pinned the order before the import (as the GPU worker does at start); establish that precondition here instead of
    # inheriting it from the runner or an earlier test (T-CIFIX-1205B).
    monkeypatch.setenv("CUDA_DEVICE_ORDER", CUDA_ORDER)

    def install(fake: FakeFaiss) -> FakeFaiss:
        monkeypatch.setitem(sys.modules, "faiss", fake)
        return fake

    return install


def test_matching_mask_dispatches_faiss_visible_ordinals(
    root: Path, use_faiss: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.dedup import search

    # TEST DOUBLES: record physical-to-visible identity pairs without a CUDA device.
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2,0")
    checked: list[tuple[list[int], list[int]]] = []
    fake = use_faiss(FakeFaiss(gpus=2))
    monkeypatch.setattr(
        search,
        "_verify_cuda_uuids",
        lambda settings, physical, ordinals: checked.append((physical, ordinals)),
    )
    corpus = corpus_of(20)
    make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": [2, 0]}))
    assert fake.cloned["gpus"] == [0, 1]
    assert checked == [([2, 0], [0, 1])]


@pytest.mark.parametrize("mask,expected", [("0,2", [0, 1]), ("2,0", [1, 0])])
def test_faiss_mask_order(
    root: Path, use_faiss: Any, monkeypatch: pytest.MonkeyPatch, mask: str, expected: list[int]
) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", mask)
    fake = use_faiss(FakeFaiss(gpus=2))
    corpus = corpus_of(20)
    make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": [0, 2]}))
    assert fake.cloned["gpus"] == expected


@pytest.mark.parametrize("mask", ["0", "0,2,3", "0,0", "GPU-abcdef", "MIG-abcdef"])
def test_faiss_invalid_mask(root: Path, use_faiss: Any, monkeypatch: pytest.MonkeyPatch, mask: str) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", mask)
    use_faiss(FakeFaiss(gpus=2))
    corpus = corpus_of(20)
    with pytest.raises(DedupConfigError, match="CUDA_VISIBLE_DEVICES"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": [0, 2]}))


def test_faiss_not_visible_names_physical_id(
    root: Path, use_faiss: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2,0")
    use_faiss(FakeFaiss(gpus=1))
    corpus = corpus_of(20)
    with pytest.raises(DedupConfigError, match=r"runtime.gpus \[0\] are not visible"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": [0, 2]}))


# --- the refusal comes first -------------------------------------------------------------------------------------------


def test_t011b_a_gpu_request_on_a_cpu_build_is_refused_before_any_training_or_add(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeCpuBuild())
    corpus = corpus_of(20)
    with pytest.raises(DedupConfigError, match="no GPU support"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root))
    assert "train" not in fake.log and "add" not in fake.log and "clone" not in fake.log


def test_t011b_a_cpu_request_never_touches_the_gpu_functions(root: Path, use_faiss: Any) -> None:
    fake = use_faiss(FakeCpuBuild())
    corpus = corpus_of(20)
    index = make_searcher(
        corpus,
        corpus.ok_nodes,
        settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0}),  # compute cpu
    )
    assert isinstance(index, FaissIndex) and fake.log[-1] == "add" and "clone" not in fake.log


def test_t011b_a_device_id_faiss_does_not_see_is_refused_before_any_training(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=1))
    corpus = corpus_of(20)
    with pytest.raises(DedupConfigError, match=r"runtime.gpus \[1\] are not visible"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": [0, 1]}))
    assert "train" not in fake.log


def test_t011b_a_factory_without_nprobe_is_refused_before_any_training(root: Path, use_faiss: Any) -> None:
    fake = use_faiss(FakeFaiss(gpus=1, factory_has_nprobe=False))
    corpus = corpus_of(20)
    with pytest.raises(DedupConfigError, match="no nprobe parameter"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root))
    assert "train" not in fake.log


class FakeNoGpuClone(FakeFaiss):
    """TEST DOUBLE of a factory the library can build on the CPU but not copy to a GPU (review F4: `IVF4,PQ2x4fs` sets
    `nprobe` and reports a `code_size`, so every check that needs no data passes)."""

    def index_cpu_to_gpus_list(self, *a: Any, **k: Any) -> Any:
        self.log.append("clone")
        raise RuntimeError("labelled double: this index type is not implemented on the GPU")


def test_t011b_a_factory_with_no_gpu_clone_is_refused_after_train_and_add_naming_the_factory(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeNoGpuClone(gpus=1))
    corpus = corpus_of(20)
    with pytest.raises(
        DedupConfigError, match=r"'IVF4,Flat' failed after the corpus was trained and added"
    ) as caught:
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root))
    assert "not implemented on the GPU" in str(caught.value)  # the library's own words are kept
    # the limit the message states: the clone runs last, after the training and every add
    assert fake.log[-1] == "clone" and "train" in fake.log and fake.log.count("add") >= 1


# --- the GPU path: ids, layout, nprobe order ---------------------------------------------------------------------------


def test_t011b_the_profile_gpu_ids_and_layout_reach_the_clone_and_nprobe_is_set_before_it(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=3))
    corpus = corpus_of(20)
    searcher = make_searcher(
        corpus,
        corpus.ok_nodes,
        gpu_settings(
            root,
            **{
                "runtime.gpus": [2, 0],
                "dedup.candidate_search.index.gpu_layout": "shard",
                "dedup.candidate_search.index.nprobe": 3,
            },
        ),
    )
    assert searcher.index == "gpu-index"  # type: ignore[attr-defined]
    assert fake.cloned["gpus"] == [2, 0] and fake.cloned["shard"] is True
    assert [resource.size for resource in fake.resources] == [int(0.01 * (1 << 30))] * 2
    assert searcher.gpu_resources == fake.resources  # type: ignore[attr-defined]
    assert fake.cloned["nprobe_at_clone"] == 3
    assert (
        fake.log.index("nprobe=3") < fake.log.index("train") < fake.log.index("add") < fake.log.index("clone")
    )


def test_t011b_replicate_is_the_layout_the_profile_names_not_a_library_default(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=2))
    corpus = corpus_of(20)
    make_searcher(corpus, corpus.ok_nodes, gpu_settings(root))  # the helper profile says replicate
    assert fake.cloned["shard"] is False


def test_t011b_without_gpu_ids_in_the_profile_every_visible_device_is_used(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=3))
    corpus = corpus_of(20)
    make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.gpus": "auto"}))
    assert fake.cloned["gpus"] == [0, 1, 2]


def test_t011b_a_hand_built_gpu_settings_object_without_a_layout_is_refused(
    root: Path, use_faiss: Any
) -> None:
    use_faiss(FakeFaiss(gpus=1))
    corpus = corpus_of(20)
    broken = dataclasses.replace(gpu_settings(root), gpu_layout=None)
    with pytest.raises(DedupConfigError, match="gpu_layout is required"):
        FaissIndex(corpus, corpus.ok_nodes, broken)


# --- the VRAM estimate -------------------------------------------------------------------------------------------------


def test_t011b_the_estimate_is_codes_plus_ids_per_device_and_shard_divides_by_the_device_count() -> None:
    assert estimate_gpu_index_bytes(1000, 2048, 4, "replicate") == 1000 * (2048 + 8)
    assert estimate_gpu_index_bytes(1000, 2048, 4, "shard") == 250 * (2048 + 8)
    assert estimate_gpu_index_bytes(1001, 2048, 4, "shard") == 251 * (2048 + 8)  # rounded up
    assert estimate_gpu_index_bytes(1000, 2048, 1, "shard") == 1000 * (
        2048 + 8
    )  # one device holds everything


def test_t011b_an_index_above_the_vram_budget_is_refused_before_any_training(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=2))
    corpus = corpus_of(20)  # 20 x (128 MiB + 8) is about 2.5 GiB on each device when replicated
    with pytest.raises(DedupConfigError, match=r"estimated GPU index .*vram_reservation_gb"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.vram_budget_gb": 2.0}))
    assert "train" not in fake.log


def test_t011b_the_same_index_fits_when_sharded_over_two_devices_and_at_the_exact_budget(
    root: Path, use_faiss: Any
) -> None:
    fake = use_faiss(FakeFaiss(gpus=2))
    corpus = corpus_of(20)
    budget = 2.0  # GiB: below a full replica (about 2.5), above one shard of two (about 1.25)
    make_searcher(
        corpus,
        corpus.ok_nodes,
        gpu_settings(
            root,
            **{
                "runtime.gpus": [0, 1],
                "runtime.vram_budget_gb": budget,
                "dedup.candidate_search.index.gpu_layout": "shard",
            },
        ),
    )
    assert fake.cloned["shard"] is True
    exact = 0.01 + estimate_gpu_index_bytes(20, CODE_SIZE, 1, "replicate") / (
        1 << 30
    )  # the boundary (exact in binary)
    use_faiss(FakeFaiss(gpus=1))
    make_searcher(
        corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.vram_budget_gb": exact})
    )  # equal: allowed
    with pytest.raises(DedupConfigError, match="vram_reservation_gb"):
        make_searcher(corpus, corpus.ok_nodes, gpu_settings(root, **{"runtime.vram_budget_gb": exact * 0.99}))


# --- the settings ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["replicate", "shard"])
def test_t011b_the_layout_override_reaches_the_settings(root: Path, layout: str) -> None:
    assert gpu_settings(root, **{"dedup.candidate_search.index.gpu_layout": layout}).gpu_layout == layout


def test_t011b_a_missing_layout_is_refused_on_gpu_and_unused_on_cpu(root: Path) -> None:
    values = minus(dd_values(root), "dedup.candidate_search.index.gpu_layout")
    assert DedupSettings.from_values(values).gpu_layout is None  # compute cpu
    values["dedup"]["candidate_search"]["compute"] = "gpu"
    with pytest.raises(DedupConfigError, match="index.gpu_layout is missing"):
        DedupSettings.from_values(values)


@pytest.mark.parametrize("compute", ["cpu", "gpu"])
@pytest.mark.parametrize("bad", ["mirror", "", None, 1, True])
def test_t011b_an_invalid_layout_is_refused_whatever_the_compute(root: Path, compute: str, bad: Any) -> None:
    with pytest.raises(DedupConfigError, match="gpu_layout"):
        settings_of(
            root,
            **{
                "dedup.candidate_search.compute": compute,
                "dedup.candidate_search.index.gpu_layout": bad,
            },
        )


def test_t011b_the_vram_budget_is_read_from_the_runtime_block(root: Path) -> None:
    assert settings_of(root, **{"runtime.vram_budget_gb": 3.5}).vram_budget_gb == 3.5
