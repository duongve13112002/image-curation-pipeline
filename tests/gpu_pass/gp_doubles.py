"""TEST-ONLY labelled doubles of the model interface (never live evidence of a model).

`DoubleAdapter` answers with deterministic functions of the preprocessed array, so a test can recompute every value.
`FaultPlan` injects failures (load, run, crash, hang, NaN) and writes an event log, per process, that the parent test
reads back. The factory is a module-level callable wrapped in `functools.partial`, so it pickles into a spawned worker
(Windows and Linux both spawn; the child imports this module from the parent's `sys.path`)."""

from __future__ import annotations

import functools
import os
import threading
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from curation.gpu_pass.adapters import AdapterFactory, ModelAdapter
from curation.gpu_pass.settings import ModelSpec

NSFW_LABELS = ("neutral", "low", "medium", "high")
WATERMARK_LABELS = ("clean", "watermark")
# test-only class names of the detector double (T-008c): neutral words, the double never sees a real image
DETECTOR_LABELS = ("COVER_A", "COVER_B", "EXPOSED_A", "EXPOSED_B", "FACE")

# how long an injected hang blocks; a test that ends a hang asserts that it ended in well under this
HANG_S = 600.0
_RUNS: Counter[str] = Counter()  # per process: model id -> number of `run` calls
_LOCK = threading.Lock()


@dataclass(frozen=True)
class FaultPlan:
    log_dir: str
    fail_load: tuple[str, ...] = ()  # model ids whose `load` raises
    raise_on_run: tuple[int, ...] = ()  # run numbers (per process and model) that raise a plain error
    crash_on_run: int | None = None  # this run number kills the process (os._exit): a hard crash
    hang_on_run: int | None = None  # this run number blocks for a long time
    nan_on_run: int | None = None  # this run number returns NaN in the first row
    fail_model: str = "siglip2-so400m"  # the model whose run count the three injections above follow
    fail_unload: bool = False


def log_event(plan: FaultPlan, text: str) -> None:
    path = Path(plan.log_dir) / f"events-{os.getpid()}.log"
    # Thread workers of one process append to one file: on Windows two separate append handles can interleave a line
    # (a flaky 1-in-12 IndexError was seen), so the write is serialised. One writer per file in a spawned process.
    with _LOCK, open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{threading.get_ident()} {text}\n")


def read_events(log_dir: Path) -> list[str]:
    lines: list[str] = []
    for path in sorted(log_dir.glob("events-*.log")):
        lines += [line.split(" ", 1)[1] for line in path.read_text(encoding="utf-8").splitlines()]
    return lines


def event_files(log_dir: Path) -> list[Path]:
    return sorted(log_dir.glob("events-*.log"))


def sample(arr: np.ndarray, n: int) -> np.ndarray:
    """`n` values of the array spread over it: the double's whole "model"."""
    flat = np.asarray(arr, dtype=np.float32).reshape(-1)
    idx = np.linspace(0, flat.size - 1, n).astype(int)
    return np.asarray(flat[idx] + 1.0, dtype=np.float32)


def vector_of(arr: np.ndarray, dim: int) -> np.ndarray:
    return sample(arr, dim)


def probs_of(arr: np.ndarray, k: int) -> np.ndarray:
    z = sample(arr, k)
    e = np.exp(z - z.max())
    return np.asarray(e / e.sum(), dtype=np.float32)


def detector_scores_of(arr: np.ndarray, k: int) -> np.ndarray:
    """The detector double's per-class maximum: the sampled pixel values of the array, which lie in [0, 1]."""
    return np.asarray(np.clip(sample(arr, k) - 1.0, 0.0, 1.0), dtype=np.float32)


def labels_of(model_id: str) -> tuple[str, ...]:
    return WATERMARK_LABELS if "watermark" in model_id else NSFW_LABELS


class DoubleAdapter:
    def __init__(self, spec: ModelSpec, plan: FaultPlan) -> None:
        self._spec = spec
        self._plan = plan
        self.labels: tuple[str, ...] | None = (
            labels_of(spec.model_id) if spec.adapter == "hf_image_classifier" else None
        )
        if spec.adapter == "onnx_detector":
            self.labels = DETECTOR_LABELS
        if spec.adapter == "onnx_text_detector":
            self.labels = ("text_area_ratio",)
        self._loaded = False

    def load(self, files: Mapping[str, Path], device: str) -> None:
        if self._spec.model_id in self._plan.fail_load:
            raise RuntimeError("injected load failure")
        missing = [p for p in files.values() if not p.is_file()]
        assert not missing, missing
        self._loaded = True
        log_event(
            self._plan,
            f"load {self._spec.model_id} device={device} HF_HOME={os.environ.get('HF_HOME', '')} "
            f"CUDA_VISIBLE_DEVICES={os.environ.get('CUDA_VISIBLE_DEVICES', '')}",
        )

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        assert self._loaded
        plan = self._plan
        with _LOCK:
            _RUNS[self._spec.model_id] += 1
            number = _RUNS[self._spec.model_id]
        log_event(plan, f"run {self._spec.model_id} {number} n={len(batch)}")
        if self._spec.model_id == plan.fail_model:
            if number in plan.raise_on_run:
                raise RuntimeError(f"injected run failure {number}")
            if plan.crash_on_run == number:
                os._exit(3)
            if plan.hang_on_run == number:
                time.sleep(HANG_S)
        if self._spec.adapter in ("siglip2_vision", "torchscript_descriptor"):
            assert self._spec.output_dim is not None
            out = np.stack([vector_of(a, self._spec.output_dim) for a in batch])
        elif self._spec.adapter == "hf_image_classifier":
            assert self.labels is not None
            out = np.stack([probs_of(a, len(self.labels)) for a in batch])
        elif self._spec.adapter == "onnx_detector":
            out = np.stack([detector_scores_of(a, len(DETECTOR_LABELS)) for a in batch])
        elif (
            self._spec.adapter == "onnx_text_detector"
        ):  # TEST DOUBLE: a fraction in [0, 1] from the pixel mean
            out = np.asarray([[float(np.clip(np.mean(a), 0.0, 1.0))] for a in batch], dtype=np.float32)
        else:
            out = np.asarray([float(np.mean(a)) for a in batch], dtype=np.float32)
        if self._spec.model_id == plan.fail_model and plan.nan_on_run == number:
            out = out.copy()
            out[0] = np.nan
        return np.asarray(out, dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return None

    def unload(self) -> None:
        log_event(self._plan, f"unload {self._spec.model_id}")
        self._loaded = False
        if self._plan.fail_unload:
            raise RuntimeError("injected unload failure")


def make_adapter(plan: FaultPlan, spec: ModelSpec) -> ModelAdapter:
    return DoubleAdapter(spec, plan)


def factory_for(plan: FaultPlan) -> AdapterFactory:
    """A picklable factory: `functools.partial` of a module-level function with the (frozen, picklable) plan."""
    return functools.partial(make_adapter, plan)


def reset_counters() -> None:
    with _LOCK:
        _RUNS.clear()
