"""PF-015, R-033: FAISS admission must reserve GPU scratch in addition to index bytes."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.dedup.errors import DedupConfigError
from curation.dedup.search import GIB, FaissIndex
from dd_helpers import settings_of


def test_gpu_index_budget_reserves_scratch(monkeypatch: pytest.MonkeyPatch) -> None:
    # test double: expose two hypothetical GPUs and code size; admission is the real production function.
    faiss = SimpleNamespace(
        index_cpu_to_gpus_list=lambda *a, **k: None,
        index_cpu_to_gpu_multiple_py=lambda *a, **k: None,
        StandardGpuResources=object,
        GpuMultipleClonerOptions=object,
        get_num_gpus=lambda: 2,
        extract_index_ivf=lambda index: SimpleNamespace(code_size=512),
    )
    monkeypatch.setattr("curation.dedup.search._ensure_cuda_order", lambda settings: None)
    monkeypatch.setattr("curation.dedup.search._verify_cuda_uuids", lambda *args: None)
    settings: Any = SimpleNamespace(
        gpus=[0, 1], gpu_layout="replicate", vram_reservation_gb=1, gpu_scratch_gb=0.1
    )
    with pytest.raises(DedupConfigError, match="budget"):
        FaissIndex._gpu_plan(faiss, object(), GIB // 520, settings)


def test_scratch_override_and_invalid_values(root: Path) -> None:
    settings = settings_of(root, **{"dedup.candidate_search.index.gpu_scratch_gb": 0.125})
    assert settings.gpu_scratch_gb == 0.125
    for value in (0, -1, float("inf"), 1.0, 1e-12):
        with pytest.raises(DedupConfigError, match="gpu_scratch_gb"):
            settings_of(root, **{"dedup.candidate_search.index.gpu_scratch_gb": value})
