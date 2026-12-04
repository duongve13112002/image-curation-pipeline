"""F-086 / decision 653: a dry-run accepts a new destination without network access."""

from pathlib import Path

import pytest

from curation.embedding_eval.aigc_fetch import fetch_files
from curation.embedding_eval.aigc_offline import FilePlan


def test_dry_run_new_directory(tmp_path: Path) -> None:
    (tmp_path / "data" / "datasets").mkdir(parents=True)
    item = FilePlan("https://example.org/a", "a" * 40, "test", "a.bin", 1, "b" * 64)
    fetch_files(tmp_path, "data/datasets/new", [item], 1, timeout=1, chunk_bytes=1, dry_run=True)


def test_dry_run_rejects_escaping_destination(tmp_path: Path) -> None:
    (tmp_path / "data" / "datasets").mkdir(parents=True)
    item = FilePlan("https://example.org/a", "a" * 40, "test", "a.bin", 1, "b" * 64)
    with pytest.raises(ValueError, match="destination"):
        fetch_files(
            tmp_path, "data/datasets/../../outside", [item], 1, timeout=1, chunk_bytes=1, dry_run=True
        )
