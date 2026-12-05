"""F-019, R-033: exact GPU search must use every selected GPU or refuse the topology."""

import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from curation.dedup import search
from curation.dedup.errors import DedupConfigError
from curation.dedup.search import make_searcher
from curation.gpu_pass import devices as gpu_devices

_real_verify = getattr(search, "_verify_cuda_uuids", None)


def _cuda_devices(settings: Any) -> tuple[str, ...]:
    return search._cuda_devices(settings)


@pytest.fixture(autouse=True)
def synthetic_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: dispatch tests supply no real CUDA or nvidia-smi devices.
    monkeypatch.setattr(
        search, "_verify_cuda_uuids", lambda settings, physical, ordinals: None, raising=False
    )


def test_uuid_mismatch_is_refused_after_foreign_driver_init(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLES: simulate a driver initialized before PyTorch's initialized flag is set.
    cuda = SimpleNamespace(
        is_initialized=lambda: False, get_device_properties=lambda i: SimpleNamespace(uuid="GPU-2")
    )
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    monkeypatch.setattr(shutil, "which", lambda name: "fake-nvidia-smi")
    calls: list[tuple[float, float]] = []

    def query(argv: list[str], timeout_s: float, *, teardown_s: float) -> str:
        calls.append((timeout_s, teardown_s))
        return "0, GPU-0\n2, GPU-2\n"

    monkeypatch.setattr(gpu_devices, "_run", query)
    settings = SimpleNamespace(
        gpu_pass=SimpleNamespace(vram_check=SimpleNamespace(query_timeout_s=2.5), teardown_timeout_s=0.75)
    )
    assert _real_verify is not None
    with pytest.raises(DedupConfigError, match="UUID does not match"):
        _real_verify(cast(Any, settings), [0], [0])
    _real_verify(cast(Any, settings), [2], [0])
    assert calls == [(2.5, 0.75), (2.5, 0.75)]


def test_matching_visibility_maps_physical_ids_to_visible_ordinals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2,0")
    cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 2)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    observed: list[tuple[list[int], list[int]]] = []
    monkeypatch.setattr(
        search,
        "_verify_cuda_uuids",
        lambda settings, physical, ordinals: observed.append((physical, ordinals)),
    )
    assert _cuda_devices(cast(Any, SimpleNamespace(gpus=[2, 0]))) == ("cuda:0", "cuda:1")
    assert observed == [([2, 0], [0, 1])]


@pytest.mark.parametrize("mask,expected", [("0,2", ("cuda:0", "cuda:1")), ("2,0", ("cuda:1", "cuda:0"))])
def test_exact_mask_order(monkeypatch: pytest.MonkeyPatch, mask: str, expected: tuple[str, ...]) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", mask)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 2)),
    )
    assert _cuda_devices(cast(Any, SimpleNamespace(gpus=[0, 2]))) == expected


@pytest.mark.parametrize("mask", ["0", "0,2,3", "0,0", "GPU-abcdef", "MIG-abcdef"])
def test_exact_invalid_mask(monkeypatch: pytest.MonkeyPatch, mask: str) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", mask)
    with pytest.raises(DedupConfigError, match="CUDA_VISIBLE_DEVICES"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[0, 2])))


@pytest.mark.parametrize("actual", ["abcdef", "gPu-AbCdEf"])
def test_uuid_prefix_and_blank_lines(monkeypatch: pytest.MonkeyPatch, actual: str) -> None:
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(get_device_properties=lambda i: SimpleNamespace(uuid=actual))),
    )
    monkeypatch.setattr(shutil, "which", lambda name: "nvidia-smi")
    monkeypatch.setattr(gpu_devices, "_run", lambda *a, **k: "\n0, GPU-ABCDEF\n\n")
    settings = SimpleNamespace(
        gpu_pass=SimpleNamespace(vram_check=SimpleNamespace(query_timeout_s=1), teardown_timeout_s=1)
    )
    assert _real_verify is not None
    _real_verify(cast(Any, settings), [0], [0])


@pytest.mark.parametrize(
    "row,actual,match",
    [("0, GPU-abc", "MIG-abc", "MIG"), ("0, MIG-abc", "abc", "MIG"), ("0, GPU-abc, extra", "abc", "fields")],
)
def test_uuid_refuses_mig_and_malformed_rows(
    monkeypatch: pytest.MonkeyPatch, row: str, actual: str, match: str
) -> None:
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(get_device_properties=lambda i: SimpleNamespace(uuid=actual))),
    )
    monkeypatch.setattr(shutil, "which", lambda name: "nvidia-smi")
    monkeypatch.setattr(gpu_devices, "_run", lambda *a, **k: row)
    settings = SimpleNamespace(
        gpu_pass=SimpleNamespace(vram_check=SimpleNamespace(query_timeout_s=1), teardown_timeout_s=1)
    )
    assert _real_verify is not None
    with pytest.raises(DedupConfigError, match=match):
        _real_verify(cast(Any, settings), [0], [0])


def test_exact_not_visible_names_physical_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2,0")
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 1)),
    )
    with pytest.raises(DedupConfigError, match=r"\[0, 2\]"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[0, 2])))


def test_multi_gpu_exact_is_distributed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # test double: CUDA availability only; no GPU library or device is touched.
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True, device_count=lambda: 2)),
    )
    monkeypatch.setattr(search, "TorchExact", lambda corpus, space, block_rows, device: object())
    settings = SimpleNamespace(
        compute="gpu",
        gpus=[1, 0],
        block_rows=2,
        exact_below_occurrences=10,
        gpu_pass=SimpleNamespace(teardown_timeout_s=1),
    )
    engine = make_searcher(cast(Any, object()), np.array([0, 1]), cast(Any, settings))
    assert set(getattr(engine, "devices", (getattr(engine, "device", None),))) == {"cuda:1", "cuda:0"}


def test_inherited_cuda_visibility_is_refused_before_device_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # TEST DOUBLE: the inherited mask would map CUDA ordinal zero to physical GPU two.
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2")
    calls: list[str] = []

    def available() -> bool:
        calls.append("available")
        return True

    cuda = SimpleNamespace(is_available=available, device_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    with pytest.raises(DedupConfigError, match="CUDA_VISIBLE_DEVICES"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[0])))
    assert calls == []


def test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: no CUDA runtime is called.
    cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 3)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    assert _cuda_devices(cast(Any, SimpleNamespace(gpus=[2]))) == ("cuda:2",)
    with pytest.raises(DedupConfigError, match="visible"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[3])))


def test_auto_discovery_uses_all_visible_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: no CUDA runtime is called.
    cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 2)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    assert _cuda_devices(cast(Any, SimpleNamespace(gpus=None))) == ("cuda:0", "cuda:1")


def test_query_rows_are_dispatched_to_each_device_and_ordered(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: search records device assignments without a GPU.
    calls: list[tuple[str, list[int]]] = []

    class Engine:
        def __init__(self, corpus: object, space: object, block_rows: int, device: str) -> None:
            self.device = device

        def search(self, queries: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
            calls.append((self.device, queries.tolist()))
            return queries[:, None].astype(np.float32), queries[:, None]

    monkeypatch.setattr(search, "TorchExact", Engine)
    engine = search.MultiTorchExact(cast(Any, object()), np.array([0]), 2, ("cuda:2", "cuda:1"), 1)
    scores, nodes = engine.search(np.array([4, 3, 2, 1]), 1)
    assert sorted(calls) == [("cuda:1", [2, 1]), ("cuda:2", [4, 3])]
    assert scores[:, 0].tolist() == [4, 3, 2, 1]
    assert nodes[:, 0].tolist() == [4, 3, 2, 1]


def test_cuda_order_is_pinned_before_exact_device_enumeration(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: records the environment at each CUDA query, without touching CUDA.
    monkeypatch.delenv("CUDA_DEVICE_ORDER", raising=False)
    monkeypatch.delitem(sys.modules, "faiss", raising=False)
    seen: list[str | None] = []

    def available() -> bool:
        seen.append(os.environ.get("CUDA_DEVICE_ORDER"))
        return True

    cuda = SimpleNamespace(is_initialized=lambda: False, is_available=available, device_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    assert _cuda_devices(cast(Any, SimpleNamespace(gpus=[0]))) == ("cuda:0",)
    assert seen == ["PCI_BUS_ID"]


def test_initialized_cuda_with_wrong_order_is_refused_before_enumeration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # TEST DOUBLE: an earlier CUDA initialization under the wrong order.
    monkeypatch.setenv("CUDA_DEVICE_ORDER", "FASTEST_FIRST")
    calls: list[str] = []
    cuda = SimpleNamespace(is_initialized=lambda: True, is_available=lambda: calls.append("available"))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    with pytest.raises(DedupConfigError, match="CUDA_DEVICE_ORDER.*restart"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[0])))
    assert calls == []
    assert os.environ["CUDA_DEVICE_ORDER"] == "FASTEST_FIRST"


def test_faiss_order_is_set_before_import(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: the fake import observes the ordering before any FAISS work.
    monkeypatch.delenv("CUDA_DEVICE_ORDER", raising=False)
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.delitem(sys.modules, "faiss", raising=False)

    def fake_import() -> None:
        assert os.environ.get("CUDA_DEVICE_ORDER") == "PCI_BUS_ID"
        raise LookupError("observed")

    monkeypatch.setattr(search, "_import_faiss", fake_import)
    with pytest.raises(LookupError, match="observed"):
        search.FaissIndex(cast(Any, object()), np.array([0]), cast(Any, SimpleNamespace(compute="gpu")))


def test_preloaded_gpu_faiss_with_unknown_order_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CUDA_DEVICE_ORDER", raising=False)
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.setitem(sys.modules, "faiss", SimpleNamespace(StandardGpuResources=object()))
    with pytest.raises(DedupConfigError, match="CUDA_DEVICE_ORDER.*restart"):
        _cuda_devices(cast(Any, SimpleNamespace(gpus=[0])))
