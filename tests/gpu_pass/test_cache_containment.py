"""F-029, AGENTS section 6: reject cache subdirectories resolving outside the project before mutation."""

import os
import subprocess
from pathlib import Path

import pytest

from curation.gpu_pass.environment import pin_caches
from curation.gpu_pass.errors import GpuPassError


@pytest.mark.parametrize(
    "child", ["torch", "huggingface", "huggingface/hub", "xdg", "triton", "inductor", "matplotlib"]
)
def test_escaping_torch_cache(tmp_path: Path, child: str) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    base = root / "cache" / "gpu_pass"
    link = base / child
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"directory symlink unavailable: {exc}")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    env: dict[str, str] = {}
    with pytest.raises(GpuPassError):
        pin_caches(root, "cache", env)
    assert env == {}
    assert list(outside.iterdir()) == []
