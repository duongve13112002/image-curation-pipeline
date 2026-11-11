"""Helpers shared by the torch-based adapters. torch is imported inside the functions, never at import time, so the
package imports on a machine without it (CI)."""

from __future__ import annotations

import gc
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelLoadError

# protocol-bound: the registry's `precision` names and the torch attribute that implements each
_DTYPE_NAMES = {"fp16": "float16", "bf16": "bfloat16", "fp32": "float32"}


def torch_dtype(precision: str) -> Any:
    import torch

    try:
        return getattr(torch, _DTYPE_NAMES[precision])
    except KeyError:
        raise ModelLoadError(f"precision {precision!r} has no torch dtype") from None


def model_directory(files: Mapping[str, Path]) -> Path:
    """The one directory that holds every verified file of a Hugging Face style model. Several directories would mean
    that the loader could read files the registry did not list, so it is refused."""
    parents = {p.parent for p in files.values()}
    if len(parents) != 1:
        raise ModelLoadError(f"the model files must share one directory, got {sorted(map(str, parents))}")
    return next(iter(parents))


def to_device(model: Any, device: str, dtype: Any) -> Any:
    """Move to the requested device and refuse a model that did not arrive there (never a silent CPU run)."""
    import torch

    wanted = torch.device(device)
    if wanted.type == "cuda":
        if not torch.cuda.is_available():
            raise ModelLoadError(f"device {device!r} requested but CUDA is not available in this process")
        torch.cuda.reset_peak_memory_stats(wanted)
    model = model.to(device=wanted, dtype=dtype).eval()
    seen = {p.device.type for p in model.parameters()}
    if seen != {wanted.type}:
        raise ModelLoadError(f"model parameters are on {sorted(seen)}, not on {wanted.type}")
    return model


def batch_tensor(batch: Sequence[np.ndarray], device: str, dtype: Any) -> Any:
    import torch

    return torch.from_numpy(np.stack(batch)).to(device=torch.device(device), dtype=dtype)


def peak_reserved_mb(device: str) -> float | None:
    """Peak memory the allocator reserved on a CUDA device since the load (what the process holds, without the CUDA
    context itself); None on the CPU."""
    import torch

    wanted = torch.device(device)
    if wanted.type != "cuda":
        return None
    return float(torch.cuda.max_memory_reserved(wanted)) / (1024 * 1024)


def release(device: str) -> None:
    """Drop Python references first (the caller did), then give the cached blocks back to the driver."""
    import torch

    gc.collect()
    if torch.device(device).type == "cuda" and torch.cuda.is_available():
        torch.cuda.empty_cache()
