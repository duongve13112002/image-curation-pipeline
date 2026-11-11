"""The four real adapters against the real downloaded files, on the CPU. OPT-IN: runs only with `-m real_models`.

Run it from the project root that holds `models/` (the main checkout after the merge; a worktree has no model files and
the tests skip with that reason):

    <venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest tests/gpu_pass/test_real_models.py -m real_models -q

What it proves: each loader accepts its checkpoint with `local_files_only=True` and `trust_remote_code=False`, the
answers have the shapes the profile declares, the labels come from the checkpoint, and a config that asks for remote code
is refused. What it does not prove: anything about the GPU (see `test_gpu_smoke.py`) or about model quality.

Platform note (Linux and Python 3.11): the libraries are the ones of `requirements-gpu.txt`; the test is skipped where
they are not installed (CI installs the CPU profile only) and where the files are absent; no OS call."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.adapters import default_adapter_factory
from curation.gpu_pass.adapters.hf_classifier import HfImageClassifierAdapter
from curation.gpu_pass.artifacts import inspect_files, resolve_files
from curation.gpu_pass.host import ModelHost
from curation.gpu_pass.preprocess import prepare
from curation.profile import load_profile, thaw
from gp_helpers import gp_values

pytestmark = pytest.mark.real_models

REPO = (
    Path(__file__).resolve().parents[2]
)  # the project root: its `models/` holds the files, its `configs/` the registry
CONFIGS = REPO / "configs"
FOUR = ("siglip2-so400m", "sscd-disc-mixup", "freepik-nsfw", "watermark-siglip2")


def _needs_libraries() -> None:
    for name in ("torch", "transformers", "timm"):
        if importlib.util.find_spec(name) is None:
            pytest.skip(f"{name} is not installed (GPU profile, requirements-gpu.txt)")


def _registry() -> dict[str, Any]:
    # the dev profile: the base registry plus the provisional batch sizes and declared VRAM (the base holds fit_from_bench)
    cfg = load_profile(CONFIGS / "curation.dev.example.yaml", project_root=CONFIGS.parent)
    registry: dict[str, Any] = thaw(cfg.values)["models"]
    return registry


def _settings() -> GpuPassSettings:
    registry = {
        name: dict(_registry()[name], precision="fp32") for name in FOUR
    }  # fp32: the CPU has no fast fp16
    values = gp_values(
        REPO,
        models=registry,
        **{
            "gpu_pass.compute": "cpu",
            "gpu_pass.heads.iqa.enabled": False,
            "gpu_pass.heads.watermark_p.positive_label": "Watermark",
        },
    )
    return GpuPassSettings.from_values(values)


def test_the_four_models_load_on_the_cpu_and_answer_with_the_declared_shapes() -> None:
    _needs_libraries()
    settings = _settings()
    missing = [
        p.line()
        for m in settings.models()
        for p in inspect_files(m, resolve_files(REPO, settings.models_dir, m), deep=False)
    ]
    if missing:
        pytest.skip(f"model files not found under {REPO / settings.models_dir}: {missing[:2]} ...")
    host = ModelHost(
        default_adapter_factory, REPO, settings.models_dir, "cpu"
    )  # size and SHA-256 verified on load
    try:
        adapters = host.use(settings.models())
        rng = np.random.default_rng(0)
        image = Image.fromarray(rng.integers(0, 255, (60, 80, 3), dtype=np.uint8))
        other = Image.fromarray(np.zeros((60, 80, 3), dtype=np.uint8))
        for spec in settings.models():
            batch = [prepare(image, spec.input), prepare(other, spec.input)]
            out = adapters[spec.model_id].run(batch)
            assert out.dtype == np.float32 and out.shape[0] == 2 and np.isfinite(out).all(), spec.model_id
            if spec.adapter in ("siglip2_vision", "torchscript_descriptor"):
                assert out.shape == (2, spec.output_dim)
                assert not np.allclose(out[0], out[1])  # different images, different vectors
            else:
                labels = adapters[spec.model_id].labels
                assert labels is not None and out.shape == (2, len(labels))
                assert np.allclose(out.sum(axis=1), 1.0, atol=1e-4)  # probabilities
            assert adapters[spec.model_id].peak_vram_mb() is None  # CPU
        assert adapters["sscd-disc-mixup"].run([prepare(image, settings.models()[1].input)]).shape == (1, 512)
        # labels come from the checkpoints, in their own order (facts of the downloaded files)
        assert adapters["freepik-nsfw"].labels == ("neutral", "low", "medium", "high")
        assert adapters["watermark-siglip2"].labels == ("No Watermark", "Watermark")
        norms = np.linalg.norm(
            adapters["sscd-disc-mixup"].run([prepare(image, settings.models()[1].input)]), axis=1
        )
        assert (
            abs(float(norms[0]) - 1.0) < 1e-3
        )  # the file's descriptors have unit norm (the pass normalises anyway)
    finally:
        host.close()
    assert host.loaded_ids == ()


def test_a_checkpoint_that_asks_for_remote_code_is_refused(tmp_path: Path) -> None:
    _needs_libraries()
    spec = _settings().models()[2]  # freepik-nsfw: any hf_image_classifier entry
    assert spec.adapter == "hf_image_classifier"
    directory = tmp_path / "evil"
    directory.mkdir()
    (directory / "config.json").write_text(
        json.dumps(
            {
                "model_type": "evil_model",  # unknown to transformers: only the repository's own code could serve it
                "auto_map": {
                    "AutoConfig": "evil_module.EvilConfig",
                    "AutoModelForImageClassification": "evil_module.Evil",
                },
            }
        ),
        encoding="utf-8",
    )
    marker = tmp_path / "executed.txt"
    (directory / "evil_module.py").write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    adapter = HfImageClassifierAdapter(spec)
    with pytest.raises(Exception, match="trust_remote_code"):
        adapter.load({"evil/config.json": directory / "config.json"}, "cpu")
    assert not marker.exists()  # the repository's code was never run
    assert adapter.labels is None


def test_topiq_nr_equals_pyiqas_own_pipeline_built_with_downloads_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `pyiqa_metric` adapter on the real checkpoint against `pyiqa.create_metric` (its own pipeline, built with
    `pretrained=False, backbone_pretrain=False` and the same local file), on three synthetic images of different sizes,
    with the network blocked and every cache pinned inside the project. Also: the adapter's preprocessing equals pyiqa's
    own reading of a PIL image, and nothing was written to a cache or the network asked."""
    _needs_libraries()
    for name in ("pyiqa", "facexlib"):
        if importlib.util.find_spec(name) is None:
            pytest.skip(f"{name} is not installed (pip install --no-deps, requirements-gpu.txt)")
    import socket

    from curation.gpu_pass.environment import cache_environment

    registry = {name: dict(_registry()[name], precision="fp32") for name in (*FOUR, "topiq-nr")}
    settings = GpuPassSettings.from_values(
        gp_values(
            REPO,
            models=registry,
            **{"gpu_pass.compute": "cpu", "gpu_pass.heads.watermark_p.positive_label": "Watermark"},
        )
    )
    spec = next(m for m in settings.models() if m.model_id == "topiq-nr")
    files = resolve_files(REPO, settings.models_dir, spec)
    missing = [p.line() for p in inspect_files(spec, files, deep=False)]
    if missing:
        pytest.skip(f"model files not found under {REPO / settings.models_dir}: {missing[:2]}")
    caches = tmp_path / "caches"
    for name, value in cache_environment(tmp_path, "caches").items():
        monkeypatch.setenv(name, value)
        if not value.isdigit():
            Path(value).mkdir(parents=True, exist_ok=True)

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"network use: {args[:2]!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    import pyiqa
    from pyiqa.utils.img_util import imread2tensor

    rng = np.random.default_rng(7)
    images = []
    for height, width in ((60, 80), (100, 70), (48, 48)):
        ramp = np.linspace(0, 255, width, dtype=np.float32)[None, :, None] * np.ones(
            (height, 1, 3), np.float32
        )
        noise = rng.normal(0, 25, (height, width, 3))
        images.append(Image.fromarray(np.clip(ramp + noise, 0, 255).astype(np.uint8)))
    arrays = [prepare(img, spec.input) for img in images]
    for img, array in zip(
        images, arrays, strict=True
    ):  # the profile's preprocessing is pyiqa's reading of the image
        assert np.array_equal(imread2tensor(img, rgb=True).numpy(), array)
    host = ModelHost(default_adapter_factory, REPO, settings.models_dir, "cpu")  # size and SHA-256 first
    try:
        ours = host.use([spec])["topiq-nr"].run(arrays)
    finally:
        host.close()
    metric = pyiqa.create_metric("topiq_nr", device="cpu", pretrained=False, backbone_pretrain=False)
    metric.load_weights(
        str(files[spec.files[0].path])
    )  # pyiqa's own loader (the host verified the bytes above)
    theirs = np.asarray([float(metric(img)) for img in images], dtype=np.float32)
    assert ours.shape == (3,) and np.isfinite(ours).all()
    assert np.allclose(ours, theirs, atol=1e-5), (ours, theirs)
    assert metric.lower_better is False  # a higher score is better, as the contract stores it
    assert [p for p in caches.rglob("*") if p.is_file()] == []  # nothing was downloaded or cached


def test_the_files_of_the_registry_resolve_inside_the_models_directory() -> None:
    settings = _settings()
    for spec in settings.models():
        resolved = resolve_files(REPO, settings.models_dir, spec)
        folder = (
            REPO / settings.models_dir / spec.model_id
        ).resolve()  # the default folder (no `path` given)
        assert all(folder in p.parents for p in resolved.values())
