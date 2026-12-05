import os
import subprocess
from types import SimpleNamespace

import pytest

from curation.review.run import _Runner
from curation.storage.errors import StorageKeyError


def test_review_attempt_refuses_workspace_run_junction(tmp_path):
    work = tmp_path / "work"
    outside = tmp_path / "outside"
    work.mkdir()
    outside.mkdir()
    link = work / "run-x"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    runner = SimpleNamespace(ags=SimpleNamespace(work_dir=work), run_id="run-x")
    with pytest.raises(StorageKeyError):
        _Runner._attempt(runner, SimpleNamespace(), SimpleNamespace(number=1), 1)
    assert not list(outside.iterdir())
