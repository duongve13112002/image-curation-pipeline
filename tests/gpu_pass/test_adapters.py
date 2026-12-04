"""The real adapters without any model or GPU library: importing them is free of torch, the factory chooses the class by the
registry's kind, a kind without an adapter is refused, and the directory rule of the Hugging Face loaders.

Platform note (Linux and Python 3.11): the import check runs a child interpreter with an argument list; it asserts that
`torch`, `transformers` and `timm` are absent from `sys.modules` after the imports, which holds on every machine whether
the libraries are installed or not."""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from pathlib import Path

import pytest

from curation.gpu_pass import ModelLoadError
from curation.gpu_pass.adapters import ADAPTER_CLASSES, default_adapter_factory
from curation.gpu_pass.adapters._torch import model_directory
from gp_helpers import settings_of

SRC = Path(__file__).resolve().parents[2] / "src"


def test_importing_every_adapter_module_imports_no_gpu_library() -> None:
    modules = [
        f"curation.gpu_pass.adapters.{name}"
        for name in ("siglip2", "sscd", "hf_classifier", "pyiqa_metric", "mistral_embedding", "_torch")
    ]
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import importlib; "
        "[importlib.import_module(m) for m in sys.argv[2:]]; "
        "bad = [n for n in ('torch', 'transformers', 'timm', 'pyiqa', 'facexlib') if n in sys.modules]; "
        "sys.exit('imported: ' + ', '.join(bad) if bad else 0)"
    )
    done = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, "-I", "-c", code, str(SRC), *modules], capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr


def test_the_factory_builds_the_class_of_the_registry_kind_without_loading_anything(root: Path) -> None:
    settings = settings_of(root)
    names = {m.model_id: type(default_adapter_factory(m)).__name__ for m in settings.models()}
    assert names == {
        "siglip2-so400m": "Siglip2VisionAdapter",
        "sscd-disc-mixup": "SscdAdapter",
        "topiq-nr": "PyiqaMetricAdapter",
        "freepik-nsfw": "HfImageClassifierAdapter",
        "watermark-siglip2": "HfImageClassifierAdapter",
    }
    assert set(ADAPTER_CLASSES) == {
        "siglip2_vision",
        "torchscript_descriptor",
        "hf_image_classifier",
        "pyiqa_metric",
        "onnx_detector",  # T-008c: the NudeNet detector, run by onnxruntime
        "onnx_text_detector",  # T-008b: the PP-OCRv6 text detector, run by onnxruntime
        "siglip2_text",  # S3's text tower of the main embedding checkpoint
        "qwen3vl_embedding_vision",  # T-020a: the A4 candidate's two sides
        "qwen3vl_embedding_text",
        "mistral_embedding_vision",
        "mistral_embedding_text",
    }


def test_a_kind_whose_adapter_module_does_not_exist_is_refused_not_guessed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = next(m for m in settings_of(root).models() if m.adapter == "pyiqa_metric")
    monkeypatch.setitem(ADAPTER_CLASSES, "pyiqa_metric", ("no_such_module", "NoSuchAdapter"))
    with pytest.raises(ModelLoadError, match="not implemented yet"):
        default_adapter_factory(spec)


def test_a_kind_without_an_entry_in_the_adapter_table_is_refused(root: Path) -> None:
    spec = dataclasses.replace(
        next(m for m in settings_of(root).models() if m.adapter == "pyiqa_metric"), adapter="guess"
    )
    with pytest.raises(ModelLoadError, match="has no adapter class"):
        default_adapter_factory(spec)


def test_a_huggingface_model_must_keep_all_its_files_in_one_directory(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    ok = {
        "m/config.json": tmp_path / "a" / "config.json",
        "m/model.safetensors": tmp_path / "a" / "model.safetensors",
    }
    assert model_directory(ok) == tmp_path / "a"
    with pytest.raises(ModelLoadError, match="share one directory"):
        model_directory({**ok, "m/extra.json": tmp_path / "b" / "extra.json"})
