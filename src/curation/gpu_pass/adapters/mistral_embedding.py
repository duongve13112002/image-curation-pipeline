"""Local, pinned Mistral contrastive model adapters for the A4 candidate."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch

_LOAD_LOCK = threading.Lock()
# Protocol-bound: huggingface_hub writes its local-dir download metadata (`trees/<sha>.json`,
# `download/*.metadata`) under `<local_dir>/.cache/huggingface/` (docs/note/N233). Only JSON data there,
# at the model root, is exempt from the remote-code closure; a `.py` or a link is still refused.
_HUB_LOCAL_DIR_METADATA = (".cache", "huggingface")


def _verified_import_files(directory: Path, source: Path, files: Mapping[str, Path]) -> list[Path]:
    from transformers.dynamic_module_utils import get_relative_imports

    pending = [source]
    seen: set[Path] = set()
    while pending:
        current = pending.pop()
        for name in get_relative_imports(current):
            path = source.parent / f"{name}.py"
            try:
                relative = path.relative_to(directory).as_posix()
            except ValueError as exc:
                raise ModelLoadError("remote-code import escapes the verified model") from exc
            if ".." in path.parts or relative not in files or path.resolve() != files[relative].resolve():
                raise ModelLoadError(f"unverified relative import: {relative}")
            if path not in seen:
                seen.add(path)
                pending.append(path)
    return list(seen)


def populate_module_cache(modules: Path, directory: Path, files: Mapping[str, Path]) -> None:
    """Populate all loader source closures before any worker can access the cache."""
    from transformers.dynamic_module_utils import (
        _compute_local_source_files_hash,
        _sanitize_module_name,
    )

    _verify_remote_modules(directory, files)
    package = modules / "transformers_modules"
    model = package / _sanitize_module_name(directory.name)
    for folder in (modules, package, model):
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch()
    for name, source in files.items():
        if not name.endswith(".py"):
            continue
        dependencies = _verified_import_files(directory, source, files)
        folder = model / _compute_local_source_files_hash(directory, source)
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch()
        for path in (source, *dependencies):
            try:
                relative = path.relative_to(directory).as_posix()
                if relative not in files:
                    raise ModelLoadError(f"unverified relative import: {relative}")
                target = folder / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(files[relative].read_bytes())
            except (OSError, ValueError) as exc:
                raise ModelLoadError("cannot populate remote-code cache") from exc
    _verify_populated_cache(modules, directory, files)


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError as exc:
        raise ModelLoadError(f"cannot inspect remote-code path: {path.name}") from exc
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _verify_remote_modules(directory: Path, files: Mapping[str, Path]) -> None:
    """Close the set of locally executable modules over verified artifacts."""
    configs = ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json")
    for name in configs:
        if name not in files or files[name].resolve() != (directory / name).resolve():
            raise ModelLoadError(f"remote-code configuration is not verified: {name}")
    for root, dirs, names in os.walk(directory, followlinks=False):
        # os.walk(followlinks=False) still descends into Windows junctions (Python 3.12), so reparse points count.
        if any(_is_link(Path(root) / name) for name in dirs):
            raise ModelLoadError("remote-code directory contains a symbolic-link directory")
        for name in names:
            if name.lower().endswith((".py", ".json")):
                path = Path(root) / name
                relative = path.relative_to(directory).as_posix()
                if (
                    name.lower().endswith(".json")
                    and Path(relative).parts[:2] == _HUB_LOCAL_DIR_METADATA
                    and not _is_link(path)
                ):
                    continue
                if relative not in files or path.is_symlink() or path.resolve() != files[relative].resolve():
                    raise ModelLoadError(f"remote-code module is not verified: {relative}")
    for name in (name for name in files if name.lower().endswith(".json")):
        try:
            config = json.loads(files[name].read_text(encoding="utf-8"))
            stack = [config]
            while stack:
                node = stack.pop()
                if isinstance(node, list):
                    stack.extend(node)
                elif isinstance(node, dict):
                    for key, value in node.items():
                        if key != "auto_map":
                            stack.append(value)
                            continue
                        if not isinstance(value, dict):
                            raise ValueError("auto_map must be an object")
                        targets = list(value.values())
                        while targets:
                            target = targets.pop()
                            if isinstance(target, list):
                                targets.extend(target)
                            elif isinstance(target, dict):
                                targets.extend(target.values())
                            elif target is not None:
                                if not isinstance(target, str) or target.count(".") != 1:
                                    raise ValueError(f"invalid auto_map target: {target}")
                                module, cls = target.split(".")
                                if (
                                    not module.isidentifier()
                                    or not cls.isidentifier()
                                    or f"{module}.py" not in files
                                ):
                                    raise ValueError(f"unverified auto_map target: {target}")
        except (OSError, ValueError, AttributeError) as exc:
            raise ModelLoadError(f"invalid remote-code configuration {name}: {exc}") from exc


def _clear_module_cache(modules: Path, directory: Path, files: Mapping[str, Path] | None = None) -> None:
    from transformers.dynamic_module_utils import _sanitize_module_name

    root = modules / "transformers_modules"
    subtree = root / _sanitize_module_name(directory.name)
    try:
        for path in (modules.parent, modules, root, subtree):
            if path.is_symlink() or (
                path.exists()
                and getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ModelLoadError(f"linked remote-code cache path: {path}")
        init = root / "__init__.py"
        if init.is_symlink() or (init.exists() and init.read_bytes()):
            raise ModelLoadError("remote-code cache package initializer is not empty")
        if subtree.exists():
            valid = files is not None
            for parent, dirs, names in os.walk(subtree, followlinks=False):
                for name in (*dirs, *names):
                    item = Path(parent) / name
                    if (
                        item.is_symlink()
                        or getattr(item.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        raise ModelLoadError(f"linked remote-code cache entry: {item}")
                    if name.lower().endswith(".py"):
                        if name == "__init__.py":
                            valid = valid and not item.read_bytes()
                        elif (
                            files is None
                            or name not in files
                            or item.read_bytes() != files[name].read_bytes()
                        ):
                            valid = False
                    elif item.is_file():
                        valid = False
            if not valid:
                raise ModelLoadError("remote-code cache differs from verified files")
    except OSError as exc:
        raise ModelLoadError(f"cannot verify remote-code cache: {exc}") from exc


def _verify_populated_cache(modules: Path, directory: Path, files: Mapping[str, Path]) -> None:
    from transformers.dynamic_module_utils import (
        _compute_local_source_files_hash,
        _sanitize_module_name,
    )

    for name, source in files.items():
        if not name.endswith(".py"):
            continue
        dependencies = _verified_import_files(directory, source, files)
        folder = modules / "transformers_modules" / _sanitize_module_name(directory.name)
        folder /= _compute_local_source_files_hash(directory, source)
        for path in (source, *dependencies):
            try:
                relative = path.relative_to(directory).as_posix()
                if relative not in files or (folder / relative).read_bytes() != files[relative].read_bytes():
                    raise ModelLoadError(f"remote-code cache is not prepopulated: {relative}")
            except (OSError, ValueError) as exc:
                raise ModelLoadError("remote-code cache is not prepopulated") from exc


def _verify_imported_modules(modules: Path, directory: Path, files: Mapping[str, Path]) -> None:
    from transformers.dynamic_module_utils import _sanitize_module_name

    model_name = _sanitize_module_name(directory.name)
    prefix = f"transformers_modules.{model_name}"
    package_root = (modules / "transformers_modules").resolve()
    subtree = (package_root / model_name).resolve()
    parent = sys.modules.get("transformers_modules")
    if parent is not None:
        file = getattr(parent, "__file__", None)
        paths = getattr(parent, "__path__", None)
        if not isinstance(file, str) or paths is None:
            raise ModelLoadError("unverified transformers_modules parent package")
        try:
            if (
                Path(file).resolve() != package_root / "__init__.py"
                or [Path(p).resolve() for p in paths] != [package_root]
                or Path(file).read_bytes()
            ):
                raise ModelLoadError("unverified transformers_modules parent package")
        except OSError as exc:
            raise ModelLoadError("cannot verify transformers_modules parent package") from exc
    for name, module in tuple(sys.modules.items()):
        if name != prefix and not name.startswith(prefix + "."):
            continue
        path_text = getattr(module, "__file__", None)
        if not isinstance(path_text, str):
            raise ModelLoadError(f"unverified imported module: {name}")
        path = Path(path_text)
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(subtree):
                raise ModelLoadError(f"unverified imported module: {name}")
            content = path.read_bytes()
            if path.name == "__init__.py":
                if content:
                    raise ModelLoadError(f"unverified imported module: {name}")
            elif path.name not in files or content != files[path.name].read_bytes():
                raise ModelLoadError(f"unverified imported module: {name}")
        except OSError as exc:
            raise ModelLoadError(f"cannot verify imported module: {name}") from exc


class MistralEmbeddingCore:
    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self._model: Any = None
        self._processor: Any = None
        self._tokenizer: Any = None
        self._device = "cpu"

    def load(self, files: Mapping[str, Path], device: str) -> None:
        with _LOAD_LOCK:
            self._load_locked(files, device)

    def _load_locked(self, files: Mapping[str, Path], device: str) -> None:
        home, modules = os.environ.get("HF_HOME"), os.environ.get("HF_MODULES_CACHE")
        if (
            os.environ.get("HF_HUB_OFFLINE") != "1"
            or os.environ.get("TRANSFORMERS_OFFLINE") != "1"
            or not home
            or not modules
            or os.environ.get("CURATION_MODULE_CACHE") != modules
        ):
            raise ModelLoadError("Mistral requires offline mode and a pinned project-local modules cache")
        from huggingface_hub.constants import HF_HUB_OFFLINE
        from transformers import AutoImageProcessor, AutoModel, AutoTokenizer
        from transformers.utils.hub import HF_MODULES_CACHE

        if (
            not HF_HUB_OFFLINE
            or Path(HF_MODULES_CACHE).resolve() != Path(os.environ["HF_MODULES_CACHE"]).resolve()
        ):
            raise ModelLoadError("transformers was imported before its offline module cache was pinned")

        directory = _torch.model_directory(files)
        _verify_remote_modules(directory, files)
        _verify_imported_modules(Path(modules), directory, files)
        _clear_module_cache(Path(modules), directory, files)
        _verify_populated_cache(Path(modules), directory, files)
        if not self._spec.platform or sys.platform not in self._spec.platform:
            raise ModelLoadError(f"models.{self._spec.model_id}.platform does not include {sys.platform}")
        import yaml

        card = files["README.md"].read_text(encoding="utf-8").split("---", 2)
        metadata = yaml.safe_load(card[1]) if len(card) == 3 and not card[0].strip() else None
        if (
            not isinstance(metadata, dict)
            or str(metadata.get("license", "")).lower() != str(self._spec.licence).lower()
        ):
            raise ModelLoadError(
                f"models.{self._spec.model_id}.licence does not match the verified model card"
            )
        processor: Any = None
        if self._spec.adapter == "mistral_embedding_vision":
            config = json.loads(files["config.json"].read_text(encoding="utf-8"))
            grid = int(config["patch_size"]) * int(config["spatial_merge_size"])
            size = self._spec.input.mistral_size
            if self._spec.input.mistral_transform != "keep_ratio" and (size is None or size % grid):
                raise ModelLoadError(
                    f"models.{self._spec.model_id}.input.mistral_size must be a multiple of {grid}"
                )
            auto_processor: Any = AutoImageProcessor
            processor = auto_processor.from_pretrained(
                directory,
                trust_remote_code=True,
                local_files_only=True,
                transform=self._spec.input.mistral_transform,
                size=self._spec.input.mistral_size,
                use_cv2_resize=self._spec.input.resample == "CV2_AREA",
            )
        tokenizer: Any = AutoTokenizer.from_pretrained(
            directory, local_files_only=True, trust_remote_code=True
        )
        model, info = AutoModel.from_pretrained(
            directory,
            trust_remote_code=True,
            local_files_only=True,
            dtype=_torch.torch_dtype(self._spec.precision),
            output_loading_info=True,
        )
        _verify_imported_modules(Path(modules), directory, files)
        if any(info.get(key) for key in ("missing_keys", "mismatched_keys", "error_msgs")):
            raise ModelLoadError(f"models.{self._spec.model_id}: checkpoint loading errors: {info}")
        if int(model.config.projection_dim) != self._spec.output_dim:
            raise ModelLoadError(f"models.{self._spec.model_id}: projection dimension differs from profile")
        if tokenizer.eos_token_id != model.config.eos_token_id:
            raise ModelLoadError("tokenizer EOS differs from model configuration")
        self._processor, self._tokenizer = processor, tokenizer
        self._model = _torch.to_device(model, device, _torch.torch_dtype(self._spec.precision))
        self._device = device

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = self._processor = self._tokenizer = None
        _torch.release(self._device)


def checked_images(images: Sequence[Any]) -> list[Any]:
    """Only safe image types reach the model's image processor."""
    import torch
    from PIL import Image

    out: list[Any] = []
    for image in images:
        if isinstance(image, Image.Image):
            out.append(image)
        elif (
            isinstance(image, torch.Tensor)
            and image.dtype == torch.uint8
            and image.ndim == 3
            and image.shape[0] == 3
        ):
            out.append(image)
        else:
            raise ModelContractError("images must be PIL images or uint8 RGB tensors")
    return out


class MistralEmbeddingVisionAdapter(MistralEmbeddingCore):
    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        images = []
        for array in batch:
            if not isinstance(array, np.ndarray) or array.ndim != 3 or array.shape[0] != 3:
                raise ModelContractError("prepared image must be a channels-first RGB array")
            if not np.isfinite(array).all() or np.any(array < 0) or np.any(array > 1):
                raise ModelContractError("prepared image values must be finite and in [0, 1]")
            images.append(torch.from_numpy(np.rint(array * 255).astype(np.uint8)))
        pixels = self._processor(images=checked_images(images))["pixel_values"]
        dtype = _torch.torch_dtype(self._spec.precision)
        if isinstance(pixels, (list, tuple)):
            pixels = [pixel.to(device=torch.device(self._device), dtype=dtype) for pixel in pixels]
        else:
            pixels = pixels.to(device=torch.device(self._device), dtype=dtype)
        with torch.inference_mode():
            vectors = self._model.get_image_features(pixels)
        return np.asarray(vectors.float().cpu().numpy(), dtype=np.float32)


class MistralEmbeddingTextAdapter(MistralEmbeddingCore):
    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        raise ModelContractError("text adapter requires encode")

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
        import torch

        if not texts:
            return np.zeros((0, int(self._spec.output_dim or 0)), np.float32), np.zeros(0, bool)
        tokenized = self._tokenizer(list(texts), padding=False, truncation=False, add_special_tokens=True)
        eos = self._tokenizer.eos_token_id
        rows = [list(ids) if eos in ids else [*ids, eos] for ids in tokenized["input_ids"]]
        inputs = self._tokenizer.pad({"input_ids": rows}, padding=True, return_tensors="pt")
        with torch.inference_mode():
            vectors = self._model.get_text_features(
                input_ids=inputs["input_ids"].to(self._device),
                attention_mask=inputs["attention_mask"].to(self._device),
            )
        return np.asarray(vectors.float().cpu().numpy(), dtype=np.float32), np.zeros(len(texts), bool)
