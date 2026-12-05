"""Run-specific teardown evidence stays under its own parent."""

import os
import subprocess
from pathlib import Path

import pytest

from curation.exit_record import ExitRecord


def test_teardown_non_default_run_stays_under_parent(tmp_path: Path) -> None:
    record = ExitRecord(tmp_path, "another-run")
    try:
        assert record.folder.parent == tmp_path / ".tmp" / "teardown" / "another-run"
    finally:
        record.header.close()
        record.pending.close()


@pytest.mark.parametrize("run", ["..", "a/b", "a\\b"])
def test_teardown_rejects_non_component_run(tmp_path: Path, run: str) -> None:
    with pytest.raises(ValueError):
        ExitRecord(tmp_path, run)


def test_teardown_run_junction_cannot_redirect_to_project_sibling(tmp_path: Path) -> None:
    parent = tmp_path / ".tmp" / "teardown"
    parent.mkdir(parents=True)
    sibling = tmp_path / "other"
    sibling.mkdir()
    link = parent / "run-x"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(sibling)], check=True, capture_output=True
        )
    else:
        link.symlink_to(sibling, target_is_directory=True)
    with pytest.raises(ValueError):
        ExitRecord(tmp_path, "run-x")
    assert not list(sibling.iterdir())
