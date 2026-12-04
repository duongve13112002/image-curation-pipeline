"""The stage hash of the GPU pass: `hash(values of the keys the stage reads, model identities, library versions, code
version)` (docs/execution.md#stage-hash). A changed model revision, file hash, precision or preprocessing changes it, so
no shard written under the old values is ever mixed with new ones."""

from __future__ import annotations

import hashlib
import json
from importlib import metadata
from typing import Any

from .settings import GpuPassSettings

CODE_VERSION = (
    "gpu_pass.v2"  # bump when a table layout, a score formula or a row rule changes: it enters the stage hash
)
# protocol-bound: the distributions whose version can change a result, per adapter kind
ADAPTER_LIBRARIES: dict[str, tuple[str, ...]] = {
    "siglip2_vision": ("torch", "transformers", "safetensors"),
    "siglip2_text": ("torch", "transformers", "safetensors", "tokenizers"),
    "qwen3vl_embedding_vision": ("torch", "transformers", "safetensors", "torchvision"),
    "qwen3vl_embedding_text": ("torch", "transformers", "safetensors", "tokenizers", "torchvision"),
    "mistral_embedding_vision": (
        "torch",
        "transformers",
        "safetensors",
        "tokenizers",
        "torchvision",
        "opencv-python-headless",
    ),
    "mistral_embedding_text": ("torch", "transformers", "safetensors", "tokenizers", "torchvision"),
    "torchscript_descriptor": ("torch",),
    "hf_image_classifier": ("torch", "transformers", "safetensors"),
    "pyiqa_metric": ("torch", "pyiqa", "timm"),
    # the CPU and the GPU build are one import name: whichever is installed is hashed, the other reads `absent`
    "onnx_detector": ("onnxruntime", "onnxruntime-gpu"),
    # T-008b: the post-processing runs on OpenCV (contours, rectangles, polygon fill), so its version changes a result
    "onnx_text_detector": ("onnxruntime", "onnxruntime-gpu", "opencv-python-headless"),
}
COMMON_LIBRARIES = ("numpy", "pyarrow", "Pillow")


def library_versions(settings: GpuPassSettings) -> dict[str, str]:
    """Installed version of each library the used adapters rely on; `absent` when it is not installed (a CPU-only
    environment running test doubles hashes deterministically)."""
    names = set(COMMON_LIBRARIES)
    for spec in settings.models():
        names.update(ADAPTER_LIBRARIES.get(spec.adapter, ()))
    out: dict[str, str] = {}
    for name in sorted(names):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "absent"
    return out


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def stage_hash_of(settings: GpuPassSettings, versions: dict[str, str] | None = None) -> str:
    body = canonical(
        {
            "stage": "gpu_pass",
            "keys": settings.hash_view(),
            "libraries": versions if versions is not None else library_versions(settings),
            "code_version": CODE_VERSION,
        }
    )
    return "sha256:" + hashlib.sha256(body).hexdigest()
