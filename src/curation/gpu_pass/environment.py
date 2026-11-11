"""Keep every model library from writing a global cache or reaching the network (AGENTS.md section 6).

`cache_environment` maps the variables the libraries read to folders under `<paths.cache_dir>/gpu_pass/`; a worker
applies it BEFORE it imports a library, and `assert_inside` is the check a test or a worker can run afterwards. The
variable list is the set named in the libraries' documentation (docs/note, Research evidence of T-008); a library that
reads another variable would show up in the smoke run's cache scan."""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

from curation import fspath

from .errors import GpuPassError

SUBDIR = "gpu_pass"  # protocol-bound: this stage's folder below `paths.cache_dir`
# variable -> sub folder of SUBDIR (folders) or "1" style values (flags)
_FOLDER_VARS = {
    "HF_HOME": "huggingface",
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
    base = Path(cache_environment(project_root, cache_dir)["HF_HOME"])
    if not fspath.is_under(fspath.resolve(base), fspath.resolve(project_root)):
        raise GpuPassError(f"paths.cache_dir {cache_dir!r} resolves outside the project root: refused")


def pin_caches(
    project_root: Path, cache_dir: str, env: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """Set the variables (creating the folders) and return what was set. `env` defaults to `os.environ`."""
    check_cache_dir(project_root, cache_dir)
    target = os.environ if env is None else env
    wanted = cache_environment(project_root, cache_dir)
    for name, value in wanted.items():
        if name in _FOLDER_VARS:
            Path(value).mkdir(parents=True, exist_ok=True)
        target[name] = value
    return wanted


def assert_inside(project_root: Path, env: MutableMapping[str, str] | None = None) -> None:
    """Raise `RuntimeError` unless every cache variable is set and points inside the project root."""
    source = os.environ if env is None else env
    root = fspath.resolve(project_root)
    for name in _FOLDER_VARS:
        value = source.get(name)
        if not value or not fspath.is_under(fspath.resolve(Path(value)), root):
            raise RuntimeError(f"{name} does not point inside the project root ({value!r})")
    for name, flag in _FLAG_VARS.items():
        if source.get(name) != flag:
            raise RuntimeError(f"{name} is not {flag!r}")
