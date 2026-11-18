"""The `pyiqa_metric` adapter (T-008 fix round 1, decisions 124, 129, 130): TOPIQ-NR from a local checkpoint.

Two kinds of test, both CPU-only, both skipped where torch is not installed (CI installs the CPU profile only):

- the adapter path against a TINY LABELLED NETWORK DOUBLE (`_TinyQuality`, installed in place of `build_network`): the
  checkpoint is a real `torch.save` file of that double, so the file checks, `torch.load(weights_only=True)`, the
  `params` key, the `module.` prefix, `strict=True`, grouping by image size, input range and answer-count checks all run
  for real. The double is never evidence about TOPIQ itself;
- the real architecture without weights (`build_network("topiq_nr")` needs pyiqa and facexlib; skipped without them):
  refusals of other metrics, and the proof that building it touches no network and writes no cache outside the project.
  The comparison with pyiqa's own pipeline on the real file is `test_real_models.py` (opt-in).

Platform note (Linux and Python 3.11): files are written with `pathlib` under the temporary project root; the network is
blocked by patching `socket` in-process (no firewall, no OS call); nothing selects a device other than `cpu`."""

from __future__ import annotations

import hashlib
import socket
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("torch")

import torch  # noqa: E402  (after the skip above; a real module so that the double below has a typed base)

from curation.gpu_pass import GpuPassSettings, ModelContractError, ModelLoadError  # noqa: E402
from curation.gpu_pass.adapters import pyiqa_metric  # noqa: E402
from curation.gpu_pass.adapters.pyiqa_metric import PyiqaMetricAdapter  # noqa: E402
from curation.gpu_pass.environment import cache_environment  # noqa: E402
from curation.gpu_pass.host import ModelHost  # noqa: E402
from curation.gpu_pass.settings import ModelSpec  # noqa: E402
from gp_helpers import MODELS_DIR, gp_values, write_model_files  # noqa: E402


class _TinyQuality(torch.nn.Module):  # type: ignore[misc,unused-ignore]  # Any base where torch is not installed (CI)
    """TEST DOUBLE of the network that pyiqa builds: one score per image from its mean colour, any image size, answer
    shape `(n, 1)` like CFANet's."""

    def __init__(self) -> None:
        super().__init__()
        self.linear = torch.nn.Linear(3, 1)

    def forward(self, x: Any) -> Any:
        return torch.sigmoid(self.linear(x.mean(dim=(2, 3))))


class _Boom:
    """A pickle that would run code if it were unpickled without `weights_only`: it creates the file `marker`."""

    marker = ""

    def __reduce__(self) -> tuple[Any, ...]:
        return (open, (_Boom.marker, "w"))


def _checkpoint(root: Path, payload: Any, name: str = "tiny.pth") -> tuple[Path, dict[str, Any]]:
    """Save `payload` as the topiq-nr file of the registry and return (path, registry with its size and SHA-256)."""
    registry = write_model_files(root)
    path = root / MODELS_DIR / "topiq-nr" / name
    torch.save(payload, path)
    data = path.read_bytes()
    registry["topiq-nr"]["precision"] = (
        "fp32"  # the CPU runs the double in single precision (the real entry says fp32 too)
    )
    registry["topiq-nr"]["files"] = [
        {"path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    ]
    return path, registry


def _spec(root: Path, registry: dict[str, Any]) -> ModelSpec:
    settings = GpuPassSettings.from_values(gp_values(root, models=registry, **{"gpu_pass.compute": "cpu"}))
    return next(m for m in settings.models() if m.model_id == "topiq-nr")


@pytest.fixture
def tiny(root: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """(spec, path, reference network) with `build_network` replaced by the double."""
    reference = _TinyQuality()
    path, registry = _checkpoint(root, {"params": reference.state_dict()})
    asked: list[str] = []

    def build(metric: str) -> Any:
        asked.append(metric)
        return _TinyQuality()

    monkeypatch.setattr(pyiqa_metric, "build_network", build)
    spec = _spec(root, registry)
    return spec, path, reference.eval(), asked


def _load(spec: ModelSpec, path: Path) -> PyiqaMetricAdapter:
    adapter = PyiqaMetricAdapter(spec)
    adapter.load({spec.files[0].path: path}, "cpu")
    return adapter


def test_the_adapter_scores_images_of_different_sizes_in_input_order(tiny: Any) -> None:
    spec, path, reference, asked = tiny
    adapter = _load(spec, path)
    assert asked == [spec.metric]  # the metric name of the registry reaches the builder
    rng = np.random.default_rng(3)
    pictures = [
        rng.random(shape, dtype=np.float32) for shape in ((3, 8, 8), (3, 10, 6), (3, 8, 8), (3, 5, 9))
    ]
    scores = adapter.run(pictures)
    assert scores.shape == (4,) and scores.dtype == np.float32 and np.isfinite(scores).all()
    with torch.inference_mode():
        want = [float(reference(torch.from_numpy(p)[None])[0, 0]) for p in pictures]
    assert np.allclose(scores, want, atol=1e-6)  # image by image, in the order given
    assert len(set(np.round(scores, 6))) > 1
    assert adapter.peak_vram_mb() is None and adapter.labels is None
    adapter.unload()


def test_an_unnormalised_input_outside_zero_one_is_refused(tiny: Any) -> None:
    spec, path, _, _ = tiny
    adapter = _load(spec, path)
    with pytest.raises(ModelContractError, match=r"\[0, 1\]"):
        adapter.run([np.full((3, 4, 4), 1.5, dtype=np.float32)])


def test_a_network_that_answers_with_the_wrong_count_is_refused(
    tiny: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec, path, _, _ = tiny
    adapter = _load(spec, path)
    adapter._model = lambda x: torch.zeros(x.shape[0] + 1, 1)  # TEST DOUBLE of a broken network
    with pytest.raises(ModelContractError, match="scores for 1 images"):
        adapter.run([np.zeros((3, 4, 4), dtype=np.float32)])


def test_the_prefix_of_parallel_training_is_removed_like_pyiqa_does(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reference = _TinyQuality()
    prefixed = {f"module.{k}": v for k, v in reference.state_dict().items()}
    path, registry = _checkpoint(root, {"params": prefixed})
    monkeypatch.setattr(pyiqa_metric, "build_network", lambda metric: _TinyQuality())
    spec = _spec(root, registry)
    scores = _load(spec, path).run([np.full((3, 4, 4), 0.5, dtype=np.float32)])
    with torch.inference_mode():
        assert np.allclose(scores, [float(reference.eval()(torch.full((1, 3, 4, 4), 0.5))[0, 0])], atol=1e-6)


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"state": {"linear.weight": 0}}, "no 'params'"),
        ({"params": {}}, "no 'params'"),
        ([1, 2, 3], "no 'params'"),
    ],
)
def test_a_checkpoint_without_a_params_state_dict_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch, payload: Any, match: str
) -> None:
    path, registry = _checkpoint(root, payload)
    monkeypatch.setattr(pyiqa_metric, "build_network", lambda metric: _TinyQuality())
    with pytest.raises(ModelLoadError, match=match):
        _load(_spec(root, registry), path)


def test_a_state_dict_that_does_not_fit_the_network_is_refused_by_the_host_not_loaded_partly(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = dict(_TinyQuality().state_dict())
    state["extra.weight"] = torch.zeros(1)  # strict=True: an unexpected key is an error, never ignored
    path, registry = _checkpoint(root, {"params": state})
    monkeypatch.setattr(pyiqa_metric, "build_network", lambda metric: _TinyQuality())
    spec = _spec(root, registry)
    host = ModelHost(
        lambda s: PyiqaMetricAdapter(s), root, MODELS_DIR, "cpu"
    )  # the real host: size and SHA-256 first, load errors wrapped
    with pytest.raises(ModelLoadError, match="load failed"):
        host.use([spec])
    assert host.loaded_ids == ()


def test_a_checkpoint_that_would_run_code_is_refused_and_nothing_runs(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the file is a valid pickle whose unpickling would create `marker`; with weights_only=True it is refused first
    marker = root / "executed.txt"
    _Boom.marker = str(marker)
    path, registry = _checkpoint(root, {"params": _TinyQuality().state_dict(), "boom": _Boom()})
    monkeypatch.setattr(pyiqa_metric, "build_network", lambda metric: _TinyQuality())
    with pytest.raises(ModelLoadError, match="weights_only=True"):
        _load(_spec(root, registry), path)
    assert not marker.exists()


def test_a_changed_checkpoint_is_refused_by_its_hash_before_it_is_read(
    tiny: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec, path, _, _ = tiny
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF  # same size, other bytes
    path.write_bytes(bytes(data))

    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("torch.load was reached with an unverified file")

    monkeypatch.setattr(torch, "load", never)
    with pytest.raises(ModelLoadError, match="SHA-256"):
        _load(spec, path)


def test_the_off_switch_removes_the_model_from_what_a_worker_loads(root: Path) -> None:
    # `gpu_pass.heads.iqa.enabled: false` drops the slot, so the registry entry is never handed to an adapter
    loaded: list[str] = []

    def recording(spec: ModelSpec) -> Any:
        loaded.append(spec.model_id)
        raise ModelLoadError("stop here: only the list of requested models matters")

    for enabled in (True, False):
        settings = GpuPassSettings.from_values(
            gp_values(root, **{"gpu_pass.compute": "cpu", "gpu_pass.heads.iqa.enabled": enabled})
        )
        loaded.clear()
        for spec in settings.models():
            with pytest.raises(ModelLoadError):
                ModelHost(recording, root, settings.models_dir, "cpu").use([spec])
        assert ("topiq-nr" in loaded) is enabled


# ---- the real architecture, no weights ----------------------------------------------------------------------------------


def _real_libraries() -> None:
    for name in ("pyiqa", "facexlib", "timm"):
        pytest.importorskip(name)


@pytest.mark.parametrize(
    ("metric", "match"),
    [
        ("no_such_metric", "has no metric"),
        ("topiq_fr", "only no-reference"),  # a full-reference CFANet
        ("lpips", "only no-reference"),  # another architecture
    ],
)
def test_a_metric_that_is_not_a_no_reference_cfanet_is_refused_before_anything_is_built(
    metric: str, match: str
) -> None:
    _real_libraries()
    with pytest.raises(ModelLoadError, match=match):
        pyiqa_metric.build_network(metric)


def test_building_the_network_touches_no_network_and_writes_no_cache_outside_the_project(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _real_libraries()
    from pyiqa.utils.download_util import DEFAULT_CACHE_DIR

    # the caches as the worker pins them, inside the temporary project
    pinned = cache_environment(root, ".cache")
    for name, value in pinned.items():
        monkeypatch.setenv(name, value)
        if not value.isdigit():
            Path(value).mkdir(parents=True, exist_ok=True)

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"network use while the network is built: {args[:2]!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)

    def listing(folder: Path) -> list[str]:
        return sorted(str(p) for p in folder.rglob("*") if p.is_file()) if folder.exists() else []

    outside = [Path(DEFAULT_CACHE_DIR), Path(torch.hub.get_dir())]
    before = {str(f): listing(f) for f in outside}
    network = pyiqa_metric.build_network("topiq_nr")
    assert type(network).__name__ == "CFANet" and network.use_ref is False
    assert {str(f): listing(f) for f in outside} == before  # nothing new in the hub or pyiqa cache folders
    assert Path(torch.hub.get_dir()).is_relative_to(root)  # the pinned TORCH_HOME is what the library sees
    written = [p for p in (root / ".cache").rglob("*") if p.is_file()]
    assert written == []  # and the pinned caches are still empty: no weight file was fetched
    assert (
        sum(p.numel() for p in network.parameters()) > 1_000_000
    )  # a real ResNet-50 CFANet, randomly initialised
