"""Verify pinned local tower artifacts and load only from their directory."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import torch

from .laion_head import LaionHead
from .v25_head import V25Head


def verify_local_files(directory: Path, entries: list[dict[str, Any]], *, chunk_bytes: int) -> None:
    """Refuse unknown, missing, linked, or byte-mismatched files in a flat model directory."""
    if (
        directory.is_symlink()
        or not directory.is_dir()
        or not entries
        or type(chunk_bytes) is not int
        or chunk_bytes <= 0
    ):
        raise ValueError("model directory and pinned artifacts are required")
    expected: dict[str, dict[str, Any]] = {}
    for entry in entries:
        path = entry.get("path")
        if not isinstance(path, Path) or path.parent != directory or path.name in expected:
            raise ValueError("model manifest paths must be unique and in the model directory")
        expected[path.name] = entry
    actual = list(directory.iterdir())
    if {item.name for item in actual} != set(expected):
        raise ValueError("model directory does not match pinned file list")
    for path in actual:
        if path.is_symlink() or not path.is_file():
            raise ValueError("model artifacts must be regular, non-link files")
        entry = expected[path.name]
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(chunk_bytes), b""):
                digest.update(block)
        if path.stat().st_size != entry.get("size") or digest.hexdigest() != entry.get("sha256"):
            raise ValueError(f"model artifact mismatch: {path.name}")


def load_local_tower(
    directory: Path,
    entries: list[dict[str, Any]],
    *,
    kind: str,
    device: str,
    precision: str,
    cache_dir: Path,
    chunk_bytes: int,
) -> tuple[Any, Any]:
    """Load verified CLIP or SigLIP artifacts without network access or remote code."""
    from transformers import CLIPImageProcessor, CLIPModel, SiglipImageProcessor, SiglipVisionModel

    dtypes = {"float32": torch.float32, "float16": torch.float16, "bfloat16": torch.bfloat16}
    if kind not in {"clip", "siglip"} or precision not in dtypes or not device:
        raise ValueError("unsupported tower kind, precision or device")
    verify_local_files(directory, entries, chunk_bytes=chunk_bytes)
    model_class: Any = CLIPModel if kind == "clip" else SiglipVisionModel
    processor_class: Any = CLIPImageProcessor if kind == "clip" else SiglipImageProcessor
    model = model_class.from_pretrained(
        directory,
        cache_dir=cache_dir,
        local_files_only=True,
        trust_remote_code=False,
        dtype=dtypes[precision],
    )
    processor = processor_class.from_pretrained(
        directory, cache_dir=cache_dir, local_files_only=True, trust_remote_code=False
    )
    return model.to(device).eval(), processor


def load_laion_head(
    directory: Path,
    entries: list[dict[str, Any]],
    *,
    filename: str,
    input_size: int,
    device: str,
    chunk_bytes: int,
) -> LaionHead:
    """Load an exact pinned state dict using PyTorch's restricted weights loader."""
    verify_local_files(directory, entries, chunk_bytes=chunk_bytes)
    if not device or filename not in {entry["path"].name for entry in entries}:
        raise ValueError("head file and device are required")
    state = torch.load(directory / filename, map_location="cpu", weights_only=True)
    if not isinstance(state, dict):
        raise ValueError("LAION checkpoint is not a state dictionary")
    head = LaionHead(input_size)
    head.load_state_dict(state, strict=True)
    head.to(device).eval()
    return head


def load_v25_head(
    directory: Path,
    entries: list[dict[str, Any]],
    *,
    filename: str,
    device: str,
    chunk_bytes: int,
) -> V25Head:
    """Verify the pinned file and load its original state dictionary strictly."""
    verify_local_files(directory, entries, chunk_bytes=chunk_bytes)
    if not device or filename not in {entry["path"].name for entry in entries}:
        raise ValueError("head file and device are required")
    state = torch.load(directory / filename, map_location="cpu", weights_only=True)
    if not isinstance(state, dict) or any(
        not isinstance(value, torch.Tensor) or value.dtype != torch.bfloat16 for value in state.values()
    ):
        raise ValueError("v2.5 checkpoint must contain bfloat16 tensors")
    head = V25Head()
    head.load_state_dict(state, strict=True)
    return head.to(device).eval()
