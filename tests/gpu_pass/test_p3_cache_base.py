from pathlib import Path

import pytest

from curation.gpu_pass.environment import assert_inside, cache_environment, pin_caches
from curation.gpu_pass.errors import GpuPassError


def test_cache_variables_must_stay_in_configured_gpu_pass_folder(tmp_path: Path) -> None:
    env = cache_environment(tmp_path, "alternative-cache")
    assert_inside(tmp_path, env, cache_dir="alternative-cache")
    env["TORCH_HOME"] = str(tmp_path / "other")
    with pytest.raises(RuntimeError, match="TORCH_HOME"):
        assert_inside(tmp_path, env, cache_dir="alternative-cache")


def test_module_override_refuses_other_project_paths(tmp_path: Path) -> None:
    outside = tmp_path / "other"
    outside.mkdir()
    with pytest.raises(GpuPassError, match="gpu_pass"):
        pin_caches(tmp_path, "cache", {}, modules=outside)
    inside = tmp_path / "cache/gpu_pass/runs/modules"
    inside.mkdir(parents=True)
    assert pin_caches(tmp_path, "cache", {}, modules=inside)["HF_MODULES_CACHE"] == str(inside)
