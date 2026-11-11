"""`pyiqa_metric`: a no-reference image-quality metric of the installed `pyiqa` (0.1.16), run from a local checkpoint.

Why not `pyiqa.create_metric`: for the TOPIQ family it imports every `*_arch.py` of the package and builds the
backbone with `pretrained=True`, which asks the network for a second weight file even though the checkpoint overwrites
it ([N132](../../../../docs/note/N132-pyiqa-0-1-16-topiq-nr-path.md)). This adapter reads the metric's own options from
`pyiqa.default_model_configs.DEFAULT_CONFIGS[models.<id>.metric]`, builds `CFANet` with `pretrained=False` and
`backbone_pretrain=False` (nothing is downloaded and no cache is written), and loads the registry's checkpoint itself:

- the file's size and SHA-256 are checked here again (it is the one pickle-format file of the pass), then it is read
  with `torch.load(..., map_location="cpu", weights_only=True)`, so the pickle cannot run code; the weights are under
  the key `params` (and a `module.` prefix from parallel training is removed, as pyiqa's `clean_state_dict` does) and
  are loaded with `strict=True`;
- the metric must be a no-reference `CFANet` whose higher score means better quality; anything else is refused,
  because a score of the opposite direction would be stored under the same contract;
- input: float32 RGB in [0, 1] at native resolution (the profile's `input` has `resize: none` and no mean or std: the
  network normalises with its own ImageNet mean and std, `CFANet.preprocess`); images of different sizes run in groups
  of equal size; output: one raw score per image (the network answers `(n, 1)`), no threshold (R-004). The forward
  runs under the same cuDNN flags as pyiqa's `InferenceModel.forward` (deterministic, no benchmark)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.artifacts import inspect_file
from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch

SUPPORTED_ARCH = "CFANet"  # artifact-bound: the architecture class this adapter can build offline
RANGE_SLACK = 1e-6  # protocol-bound: pyiqa's own input range check allows this much outside [0, 1]


def build_network(metric: str) -> Any:
    """The untrained network of `metric`, built with every download switched off. A module-level function so a test
    can replace it with a tiny labelled double."""
    from pyiqa.archs.topiq_arch import CFANet
    from pyiqa.default_model_configs import DEFAULT_CONFIGS

    config = DEFAULT_CONFIGS.get(metric)
    if config is None:
        raise ModelLoadError(f"the installed pyiqa has no metric {metric!r}")
    options = dict(config["metric_opts"])
    kind = options.pop("type", None)
    if kind != SUPPORTED_ARCH or options.get("use_ref", True) is not False:
        raise ModelLoadError(
            f"pyiqa metric {metric!r} is {kind!r} (use_ref {options.get('use_ref')!r}): only no-reference {SUPPORTED_ARCH} metrics are served"
        )
    if config.get("metric_mode") != "NR" or config.get("lower_better", False):
        raise ModelLoadError(
            f"pyiqa metric {metric!r} is not a no-reference metric where a higher score is better: refused"
        )
    return CFANet(**options, pretrained=False, backbone_pretrain=False)


def _state_dict(torch: Any, path: Path, metric: str) -> Mapping[str, Any]:
    try:
        checkpoint = torch.load(str(path), map_location="cpu", weights_only=True)
    except Exception as exc:  # noqa: BLE001 - an unpickling error of any kind means: not a plain tensor file
        raise ModelLoadError(
            f"{path.name}: not readable with torch.load(weights_only=True) ({exc.__class__.__name__}): refused"
        ) from exc
    params = checkpoint.get("params") if isinstance(checkpoint, Mapping) else None
    if not isinstance(params, Mapping) or not params:
        raise ModelLoadError(f"{path.name}: the checkpoint of {metric!r} has no 'params' state dict")
    return {(k[7:] if isinstance(k, str) and k.startswith("module.") else k): v for k, v in params.items()}


class PyiqaMetricAdapter:
    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self._model: Any = None
        self._device = "cpu"
        self._dtype: Any = None

    def load(self, files: Mapping[str, Path], device: str) -> None:
        import torch

        metric = self._spec.metric
        if metric is None or len(files) != 1:
            raise ModelLoadError(
                f"models.{self._spec.model_id}: a pyiqa metric needs its `metric` name and exactly one checkpoint file"
            )
        (path,) = files.values()
        entry = self._spec.files[0]
        problem = inspect_file(self._spec.model_id, entry, path, deep=True)
        if problem is not None:  # the host checked already; a pickle-format file is checked where it is read
            raise ModelLoadError(problem.line())
        self._dtype = _torch.torch_dtype(self._spec.precision)
        network = build_network(metric)
        network.load_state_dict(_state_dict(torch, path, metric), strict=True)
        self._model = _torch.to_device(network, device, self._dtype)
        self._device = device

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        scores = np.empty(len(batch), dtype=np.float32)
        by_shape: dict[tuple[int, ...], list[int]] = {}
        for index, array in enumerate(batch):
            if array.size and (float(array.min()) < -RANGE_SLACK or float(array.max()) > 1 + RANGE_SLACK):
                raise ModelContractError(
                    f"models.{self._spec.model_id}: the metric's input must lie in [0, 1], got [{array.min():.3f}, {array.max():.3f}]"
                )
            by_shape.setdefault(array.shape, []).append(index)
        for indices in by_shape.values():
            pixels = _torch.batch_tensor([batch[i] for i in indices], self._device, self._dtype)
            with (
                torch.inference_mode(),
                torch.backends.cudnn.flags(enabled=True, benchmark=False, deterministic=True),
            ):
                answer = self._model(pixels)
            values = answer.float().reshape(-1).cpu().numpy()
            if values.shape[0] != len(indices):
                raise ModelContractError(
                    f"models.{self._spec.model_id}: {values.shape[0]} scores for {len(indices)} images"
                )
            scores[indices] = values
        return scores

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        _torch.release(self._device)
