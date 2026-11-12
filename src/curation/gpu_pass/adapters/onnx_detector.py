"""`onnx_detector`: a YOLO-style detector exported to ONNX (NudeNet v3), run with `onnxruntime`.

The artifact is read, never assumed (T-008c, docs/note/N157): the class names come from the file's own `names` metadata,
the trained input size from its `imgsz` metadata, and the graph's input and output shapes are checked at load; a file
that does not say, or says something this adapter cannot use, is refused. The adapter answers with one number per class
and image, the highest confidence of that class over all candidate boxes (no non-maximum suppression and none of the
reference implementation's confidence literals: the per-level scores are maxima, so suppression cannot change them
except by hiding a lower box behind a higher one of another class). `labels` names the columns in the file's own order.

The execution provider is a profile value (`models.<id>.onnx.provider`). A requested provider that did not load is a
load error, never a silent run on another one. onnxruntime keeps its own device memory, which torch's counters do not
see: `peak_vram_mb` is None and the pass-level `nvidia-smi` baseline check is the evidence. For the same reason the
CUDA provider's memory arena is outside the VRAM budget check: `models.<id>.vram_gb` of this adapter is a declaration that
`pack_groups` packs by, never a measured or enforced cap, and no `gpu_mem_limit` is passed (T-FUP-B, decision of the PM:
an enforced cap cannot be tested without a GPU; recorded as a GPU follow-up)."""

from __future__ import annotations

import ast
import gc
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec

# protocol-bound: the registry's provider names and the onnxruntime execution provider that implements each
_PROVIDER_NAMES = {"cpu": "CPUExecutionProvider", "cuda": "CUDAExecutionProvider"}
# protocol-bound: an Ultralytics detect head answers (batch, 4 box values + one score per class, candidates)
_BOX_VALUES = 4
_INPUT_RANK = 4  # (batch, 3, height, width)
_CHANNELS = 3
_OUTPUT_RANK = 3


class OnnxDetectorAdapter:
    def __init__(self, spec: ModelSpec) -> None:
        if spec.onnx is None:  # the settings refuse this; a hand-built spec is refused too
            raise ModelLoadError(f"models.{spec.model_id}.onnx is missing")
        self._spec = spec
        self.labels: tuple[str, ...] | None = None
        self._session: Any = None
        self._input_name = ""
        self._fixed_batch = False

    def load(self, files: Mapping[str, Path], device: str) -> None:
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise ModelLoadError(
                f"models.{self._spec.model_id}: the adapter onnx_detector needs onnxruntime ({exc})"
            ) from exc
        spec, onnx = self._spec, self._spec.onnx
        assert onnx is not None
        where = f"models.{spec.model_id}"
        (path,) = files.values()  # the settings allow one file
        wanted = _PROVIDER_NAMES[onnx.provider]
        if wanted not in ort.get_available_providers():
            raise ModelLoadError(
                f"{where}.onnx.provider {onnx.provider!r} needs {wanted}, which this onnxruntime build does not "
                f"offer (it offers {ort.get_available_providers()}); install the build for that provider"
            )
        options = ort.SessionOptions()
        options.intra_op_num_threads = onnx.intra_op_threads
        provider: Any = wanted
        if onnx.provider == "cuda":
            provider = (wanted, {"device_id": _cuda_index(device, where)})
            # Windows: the provider DLL needs the CUDA 13 and cuDNN 9 DLLs, which a CUDA torch ships in its `lib`
            # folder; preload_dlls (documented, N158) searches there. Without it the provider failed to load in the
            # T-008c smoke and the session fell back to the CPU, which the check below refuses. Its search order
            # (installed 1.31.1 source, read in T-FUP-B): torch `lib` (Windows), the nvidia site-packages, then the
            # default DLL path (`PATH`, a system CUDA), i.e. the loader ORT itself would use without the call; it also
            # prints to stdout. A wrong or missing DLL still ends in the provider check below, never in a silent CPU run.
            getattr(ort, "preload_dlls", lambda: None)()
        session = ort.InferenceSession(str(path), sess_options=options, providers=[provider])
        running = list(session.get_providers())
        if running[:1] != [wanted]:  # a provider that failed to load is replaced by the CPU's: refuse that
            raise ModelLoadError(f"{where}: {wanted} was requested but the session runs on {running}")
        try:
            self.labels = self._read_labels(session, where)
            self._check_graph(session, where, len(self.labels))
        except BaseException:
            del session
            raise
        self._session = session

    # ---- what the file says about itself ---------------------------------------------------------------
    def _read_labels(self, session: Any, where: str) -> tuple[str, ...]:
        meta = session.get_modelmeta().custom_metadata_map
        names = _literal(meta, "names", where)
        if not isinstance(names, dict) or sorted(names) != list(range(len(names))) or not names:
            raise ModelLoadError(f"{where}: the metadata `names` is not a class index to name map: {names!r}")
        labels = tuple(names[i] for i in range(len(names)))
        if not all(isinstance(n, str) and n for n in labels) or len(set(labels)) != len(labels):
            raise ModelLoadError(
                f"{where}: the metadata `names` holds a class name that is empty or repeated"
            )
        size = _literal(meta, "imgsz", where)
        if size != [self._spec.input.size, self._spec.input.size]:
            raise ModelLoadError(
                f"{where}: the file was trained at imgsz {size} but models.{self._spec.model_id}.input.size is "
                f"{self._spec.input.size}"
            )
        return labels

    def _check_graph(self, session: Any, where: str, classes: int) -> None:
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise ModelLoadError(
                f"{where}: expected one input and one output, got {len(inputs)} and {len(outputs)}"
            )
        shape = list(inputs[0].shape)
        if len(shape) != _INPUT_RANK or shape[1] != _CHANNELS or inputs[0].type != "tensor(float)":
            raise ModelLoadError(
                f"{where}: the input must be a float (batch, 3, height, width), got {inputs[0].type} {shape}"
            )
        out_shape = list(outputs[0].shape)
        if len(out_shape) != _OUTPUT_RANK or out_shape[1] != _BOX_VALUES + classes:
            raise ModelLoadError(
                f"{where}: the output must be (batch, {_BOX_VALUES} + {classes} classes, candidates), got {out_shape}"
            )
        self._input_name = inputs[0].name
        self._fixed_batch = isinstance(shape[0], int)  # a fixed batch (1) is fed one image at a time

    # ---- inference --------------------------------------------------------------------------------------
    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        assert self._session is not None and self.labels is not None
        x = np.stack([np.asarray(a, dtype=np.float32) for a in batch])
        parts = [x[i : i + 1] for i in range(len(x))] if self._fixed_batch else [x]
        rows = []
        for part in parts:
            out = np.asarray(self._session.run(None, {self._input_name: part})[0], dtype=np.float32)
            rows.append(class_maxima(out, len(self.labels), self._spec.model_id))
        return np.concatenate(rows, axis=0)

    def peak_vram_mb(self) -> float | None:
        return None  # onnxruntime's device memory is invisible to torch; see the module docstring

    def unload(self) -> None:
        self._session = None
        gc.collect()


def class_maxima(out: np.ndarray, classes: int, model_id: str) -> np.ndarray:
    """(batch, 4 + classes, candidates) to (batch, classes): per class the highest score over the candidates. A finite
    score outside [0, 1] is a contract error (the head applies a sigmoid); non-finite values pass through, the pass
    drops that image as `bad_output`."""
    if out.ndim != _OUTPUT_RANK or out.shape[1] != _BOX_VALUES + classes or out.shape[2] < 1:
        raise ModelContractError(
            f"models.{model_id}: output shape {out.shape} is not (batch, {_BOX_VALUES + classes}, candidates >= 1)"
        )
    scores = out[:, _BOX_VALUES:, :]
    finite = scores[np.isfinite(scores)]
    if finite.size and (finite.min() < 0.0 or finite.max() > 1.0):
        raise ModelContractError(
            f"models.{model_id}: class scores lie in [{finite.min():.4g}, {finite.max():.4g}], not in [0, 1]"
        )
    return np.asarray(scores.max(axis=2), dtype=np.float32)


def _literal(meta: Mapping[str, str], key: str, where: str) -> Any:
    if key not in meta:
        raise ModelLoadError(f"{where}: the file's metadata has no `{key}` (it has {sorted(meta)})")
    try:
        return ast.literal_eval(meta[key])  # a Python literal as Ultralytics writes it; nothing is executed
    except (ValueError, SyntaxError, MemoryError, RecursionError) as exc:
        raise ModelLoadError(f"{where}: the metadata `{key}` is not a literal: {exc}") from exc


def _cuda_index(device: str, where: str) -> int:
    name, _, index = device.partition(":")
    if name != "cuda" or not index.isdigit():
        raise ModelLoadError(f"{where}.onnx.provider is cuda but the pass device is {device!r}")
    return int(index)
