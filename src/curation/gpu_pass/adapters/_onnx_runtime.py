"""The onnxruntime session both ONNX adapters (`onnx_detector`, `onnx_text_detector`) open.

The execution provider is a profile value (`models.<id>.onnx.provider`). A requested provider that did not load is a
load error, never a silent run on another one. onnxruntime keeps its own device memory, which torch's counters do not
see, so the adapters report `peak_vram_mb` None and the pass-level `nvidia-smi` baseline check is the evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curation.gpu_pass.errors import ModelLoadError
from curation.gpu_pass.settings import ModelSpec

# protocol-bound: the registry's provider names and the onnxruntime execution provider that implements each
PROVIDER_NAMES = {"cpu": "CPUExecutionProvider", "cuda": "CUDAExecutionProvider"}


def open_session(spec: ModelSpec, path: Path, device: str) -> Any:
    """An `InferenceSession` of `path` on the provider the registry asks for; `ModelLoadError` when onnxruntime is
    missing, does not offer the provider, or the session runs on another one."""
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ModelLoadError(
            f"models.{spec.model_id}: the adapter {spec.adapter} needs onnxruntime ({exc})"
        ) from exc
    onnx = spec.onnx
    assert onnx is not None
    where = f"models.{spec.model_id}"
    wanted = PROVIDER_NAMES[onnx.provider]
    if wanted not in ort.get_available_providers():
        raise ModelLoadError(
            f"{where}.onnx.provider {onnx.provider!r} needs {wanted}, which this onnxruntime build does not "
            f"offer (it offers {ort.get_available_providers()}); install the build for that provider"
        )
    options = ort.SessionOptions()
    options.intra_op_num_threads = onnx.intra_op_threads
    options.inter_op_num_threads = onnx.inter_op_threads
    provider: Any = wanted
    if onnx.provider == "cuda":
        provider = (wanted, {"device_id": cuda_index(device, where)})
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
    return session


def cuda_index(device: str, where: str) -> int:
    name, _, index = device.partition(":")
    if name != "cuda" or not index.isdigit():
        raise ModelLoadError(f"{where}.onnx.provider is cuda but the pass device is {device!r}")
    return int(index)
