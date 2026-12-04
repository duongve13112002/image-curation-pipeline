"""F-057, R-031: mirror cleanup must remove an old primary filename after configuration changes."""

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stages"))
from curation.concepts.context import ExportReport, _sweep_mirror, _sweep_removed_sources
from stage_helpers import open_store


def test_changed_primary_filename_is_removed(tmp_path: Path) -> None:
    store = open_store(tmp_path)
    root = store.local_root()
    assert root is not None
    old = root / "context-export/main/cats/old.txt"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"old generated context")
    kept = root / "context-export/main/dogs/new.txt"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(b"retained generated context")
    other = root / "context-export/main-other/cats/old.txt"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(b"other source")
    report = ExportReport("export")
    settings: Any = SimpleNamespace(export_dir="context-export")
    _sweep_mirror(store, settings, "main", {"context-export/main/dogs/new.txt"}, report)
    assert not old.exists()
    assert kept.exists() and other.exists()
    _sweep_removed_sources(store, settings, {"main"}, report)
    assert kept.exists() and not other.exists()
