"""Model adapters: the one interface between the pass and a model library.

An adapter loads from verified local files onto the device it is given, runs batches of preprocessed arrays and
unloads. Libraries (torch and the rest) are imported inside the adapter's `load`, after the worker pinned the caches,
so importing this package needs no GPU library. The pass chooses the adapter by the registry's `adapter` kind, never
from a file name."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np

from curation.gpu_pass.errors import ModelLoadError
from curation.gpu_pass.settings import ModelSpec


class ModelAdapter(Protocol):
    """What the pass needs from a model.

    `run` takes float32 arrays (channels first, preprocessed by `preprocess.prepare`) and returns float32 rows: a
    vector per image for the vector adapters, class probabilities for `hf_image_classifier` (then `labels` names the
    columns, in the model's own order), one number per image (shape `(n,)`) for `pyiqa_metric`, the highest confidence
    per class (shape `(n, len(labels))`, in [0, 1]) for `onnx_detector`, the text-area fraction (shape `(n, 1)`, in
    [0, 1], NaN for a non-finite map) for `onnx_text_detector`, whose input arrays may differ in height and width."""

    labels: tuple[str, ...] | None

    def load(self, files: Mapping[str, Path], device: str) -> None: ...

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray: ...

    def peak_vram_mb(self) -> float | None:
        """Peak device memory since `load`, or None when the adapter runs on the CPU."""
        ...

    def unload(self) -> None: ...


AdapterFactory = Callable[[ModelSpec], ModelAdapter]

# protocol-bound: registry `adapter` kind -> (module of this package, class name). Each module imports its library
# lazily; a kind whose module is missing raises a clear error instead of guessing another loader.
ADAPTER_CLASSES: dict[str, tuple[str, str]] = {
    "siglip2_vision": ("siglip2", "Siglip2VisionAdapter"),
    "siglip2_text": ("siglip2_text", "Siglip2TextAdapter"),
    "qwen3vl_embedding_vision": ("qwen3vl_embedding", "Qwen3VLEmbeddingVisionAdapter"),
    "qwen3vl_embedding_text": ("qwen3vl_embedding_text", "Qwen3VLEmbeddingTextAdapter"),
    "mistral_embedding_vision": ("mistral_embedding", "MistralEmbeddingVisionAdapter"),
    "mistral_embedding_text": ("mistral_embedding", "MistralEmbeddingTextAdapter"),
    "torchscript_descriptor": ("sscd", "SscdAdapter"),
    "hf_image_classifier": ("hf_classifier", "HfImageClassifierAdapter"),
    "pyiqa_metric": ("pyiqa_metric", "PyiqaMetricAdapter"),
    "onnx_detector": ("onnx_detector", "OnnxDetectorAdapter"),
    "onnx_text_detector": ("onnx_text_detector", "OnnxTextDetectorAdapter"),
}


def default_adapter_factory(spec: ModelSpec) -> ModelAdapter:
    """The real adapter for the spec's kind. A factory is a module-level callable so a spawned worker can import it."""
    try:
        module_name, class_name = ADAPTER_CLASSES[spec.adapter]
    except KeyError:
        raise ModelLoadError(
            f"models.{spec.model_id}.adapter {spec.adapter!r} has no adapter class"
        ) from None
    full_name = f"{__name__}.{module_name}"
    try:
        module = importlib.import_module(full_name)
    except ModuleNotFoundError as exc:
        if exc.name == full_name:  # the adapter module itself does not exist in this version of the code
            raise ModelLoadError(
                f"models.{spec.model_id}: the adapter kind {spec.adapter!r} is not implemented yet"
            ) from exc
        raise ModelLoadError(
            f"models.{spec.model_id}: the adapter {spec.adapter} needs a library that is not installed ({exc})"
        ) from exc
    except ImportError as exc:
        raise ModelLoadError(
            f"models.{spec.model_id}: the adapter {spec.adapter} needs a library that is not installed ({exc})"
        ) from exc
    adapter: ModelAdapter = getattr(module, class_name)(spec)
    return adapter
