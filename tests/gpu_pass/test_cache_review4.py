"""Review 4 cache security and lifecycle probes, using tiny local fixtures."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from curation.gpu_pass import environment, worker
from curation.gpu_pass.adapters.mistral_embedding import _verify_imported_modules
from curation.gpu_pass.errors import GpuPassError, ModelLoadError


def _link_or_junction(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except OSError:
        if sys.platform != "win32":
            pytest.skip("account cannot create a directory symlink")
    done = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        timeout=10,
        check=False,
    )  # noqa: S603,S607 - fixed local junction command
    if done.returncode:
        pytest.skip("account cannot create a directory symlink or junction")


def test_linked_modules_ancestor_refused_before_any_mkdir(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    home = root / "cache/gpu_pass/huggingface"
    home.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    _link_or_junction(home / "modules", outside)
    with pytest.raises(GpuPassError):
        environment.pin_caches(root, "cache")
    assert not list(outside.iterdir())
    assert not (root / "cache/gpu_pass/torch").exists()


def test_parent_traversal_refused_before_any_mkdir(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    _link_or_junction(root / "link", outside)
    with pytest.raises(GpuPassError, match="parent traversal"):
        environment.pin_caches(root, "link/../escape")
    assert not (tmp_path / "escape").exists()
    assert not (root / "escape").exists()
    assert not list(outside.iterdir())


def test_linked_run_cache_refused_before_other_cache_mkdir(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    base = tmp_path / "cache/gpu_pass"
    base.mkdir(parents=True)
    _link_or_junction(base / "run", outside)
    with pytest.raises(GpuPassError):
        environment.pin_caches(tmp_path, "cache", modules=tmp_path / "cache/gpu_pass/run/modules")
    assert not list(outside.iterdir())
    assert not (base / "torch").exists()


def test_worker_refuses_missing_parent_cache(tmp_path: Path) -> None:
    with pytest.raises(GpuPassError, match="does not exist"):
        environment.pin_caches(tmp_path, "cache", modules=tmp_path / "cache/gpu_pass/run/modules")
    assert not (tmp_path / "run").exists()


def test_worker_keeps_parent_cache_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*environment._FOLDER_VARS, *environment._FLAG_VARS, "CURATION_MODULE_CACHE"):
        monkeypatch.setitem(os.environ, name, os.environ.get(name, ""))
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    monkeypatch.setattr(worker, "worker_main", lambda *args: (_ for _ in ()).throw(RuntimeError("test")))
    modules = tmp_path / "cache/gpu_pass/run/modules"
    modules.mkdir(parents=True)
    marker = modules / "verified.py"
    marker.write_text("safe", encoding="utf-8")
    args = SimpleNamespace(
        project_root=str(tmp_path),
        settings=SimpleNamespace(cache_dir="cache"),
        compute="cpu",
        device_index=None,
        module_cache=str(modules),
    )
    with pytest.raises(RuntimeError, match="test"):
        worker.process_entry(args, None, None)  # type: ignore[arg-type]
    assert marker.read_text(encoding="utf-8") == "safe"


def test_foreign_transformers_parent_package_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("transformers")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    init = foreign / "__init__.py"
    init.write_text("", encoding="utf-8")
    monkeypatch.setitem(
        sys.modules, "transformers_modules", SimpleNamespace(__file__=str(init), __path__=[str(foreign)])
    )
    with pytest.raises(ModelLoadError, match="parent package"):
        _verify_imported_modules(tmp_path / "modules", tmp_path / "model", {})
