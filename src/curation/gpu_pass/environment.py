"""Keep every model library from writing a global cache or reaching the network (AGENTS.md section 6).

`cache_environment` maps the variables the libraries read to folders under `<paths.cache_dir>/gpu_pass/`; a worker
applies it BEFORE it imports a library, and `assert_inside` is the check a test or a worker can run afterwards. The
variable list is the set named in the libraries' documentation (docs/note, Research evidence of T-008); a library that
reads another variable would show up in the smoke run's cache scan."""

from __future__ import annotations

import os
import shutil
import stat
import sys
from collections.abc import MutableMapping
from pathlib import Path

from curation import fspath

from .errors import GpuPassError

SUBDIR = "gpu_pass"  # protocol-bound: this stage's folder below `paths.cache_dir`
CUDA_ORDER = "PCI_BUS_ID"  # protocol-bound: runtime.gpus uses nvidia-smi's PCI ordering


def set_cuda_device_order() -> None:
    """Establish the nvidia-smi ordinal convention before a CUDA library initializes."""
    if os.environ.get("CUDA_DEVICE_ORDER") != CUDA_ORDER:
        torch = sys.modules.get("torch")
        cuda = getattr(torch, "cuda", None)
        initialized = getattr(cuda, "is_initialized", None)
        faiss = sys.modules.get("faiss")
        if (callable(initialized) and initialized()) or hasattr(faiss, "StandardGpuResources"):
            raise RuntimeError(
                "CUDA_DEVICE_ORDER must be PCI_BUS_ID before CUDA initializes; restart the process with that order"
            )
        os.environ["CUDA_DEVICE_ORDER"] = CUDA_ORDER


# variable -> sub folder of SUBDIR (folders) or "1" style values (flags)
_FOLDER_VARS = {
    "HF_HOME": "huggingface",
    "HF_MODULES_CACHE": "huggingface/modules",
    "HF_HUB_CACHE": "huggingface/hub",
    "TORCH_HOME": "torch",
    "XDG_CACHE_HOME": "xdg",
    "TRITON_CACHE_DIR": "triton",
    "TORCHINDUCTOR_CACHE_DIR": "inductor",
    "MPLCONFIGDIR": "matplotlib",
}
_FLAG_VARS = {  # protocol-bound: the libraries' own switches for "never go online, never phone home"
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
}


def cache_environment(project_root: Path, cache_dir: str) -> dict[str, str]:
    """`cache_dir` is `paths.cache_dir` (checked by the profile to lie inside the project); the folders are
    `<cache_dir>/gpu_pass/<library>`."""
    root = Path(cache_dir)
    base = (root if root.is_absolute() else project_root / root) / SUBDIR
    env = {name: str(base / Path(*sub.split("/"))) for name, sub in _FOLDER_VARS.items()}
    env.update(_FLAG_VARS)
    return env


def check_cache_dir(project_root: Path, cache_dir: str) -> None:
    """Refuse a cache folder that resolves (links followed) outside the project root, before a library can write there.
    The profile checks `paths.cache_dir` too; this is the run-time check for settings built any other way."""
    wanted = cache_environment(project_root, cache_dir)
    for name in _FOLDER_VARS:
        _check_path(project_root, Path(wanted[name]))


def _check_path(project_root: Path, path: Path) -> None:
    if ".." in path.parts:
        raise GpuPassError(f"cache path outside the project root or contains a parent traversal: {path}")
    root = Path(os.path.abspath(project_root))
    target = Path(os.path.abspath(path))
    if not fspath.is_under(target, root) or not fspath.is_under(fspath.resolve(target), fspath.resolve(root)):
        raise GpuPassError(f"cache path resolves outside the project root: {path}")
    current = root
    for part in target.relative_to(root).parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise GpuPassError(f"cache path contains a link or reparse point: {current}")


def _remove_cache(project_root: Path, path: Path) -> None:
    _check_path(project_root, path)
    if not path.exists():
        return
    for parent, dirs, names in os.walk(path, followlinks=False):
        for name in (*dirs, *names):
            _check_path(project_root, Path(parent) / name)
    shutil.rmtree(path)


def pin_caches(
    project_root: Path,
    cache_dir: str,
    env: MutableMapping[str, str] | None = None,
    *,
    modules: Path | None = None,
) -> dict[str, str]:
    """Set the variables (creating the folders) and return what was set. `env` defaults to `os.environ`."""
    check_cache_dir(project_root, cache_dir)
    target = os.environ if env is None else env
    wanted = cache_environment(project_root, cache_dir)
    if modules is not None:
        _check_path(project_root, modules)
        base = fspath.resolve(Path(wanted["HF_HOME"]).parent)
        if not fspath.is_under(fspath.resolve(modules), base):
            raise GpuPassError("run module cache must be inside the configured gpu_pass cache")
        if not modules.is_dir():
            raise GpuPassError("run module cache does not exist")
        wanted["HF_MODULES_CACHE"] = str(modules)
    for name in _FOLDER_VARS:
        _check_path(project_root, Path(wanted[name]))
    for name, value in wanted.items():
        if name in _FOLDER_VARS:
            if name != "HF_MODULES_CACHE" or modules is None:
                Path(value).mkdir(parents=True, exist_ok=True)
        target[name] = value
    return wanted


def assert_inside(project_root: Path, env: MutableMapping[str, str] | None = None, *, cache_dir: str) -> None:
    """Raise unless every cache variable resolves inside the configured GPU-pass cache."""
    source = os.environ if env is None else env
    check_cache_dir(project_root, cache_dir)
    root = fspath.resolve(Path(cache_environment(project_root, cache_dir)["HF_HOME"]).parent)
    for name in _FOLDER_VARS:
        value = source.get(name)
        if not value or not fspath.is_under(fspath.resolve(Path(value)), root):
            raise RuntimeError(f"{name} does not point inside the configured gpu_pass cache ({value!r})")
    for name, flag in _FLAG_VARS.items():
        if source.get(name) != flag:
            raise RuntimeError(f"{name} is not {flag!r}")
