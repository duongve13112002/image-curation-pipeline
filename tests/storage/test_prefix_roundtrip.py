"""F-075, storage listing contract: shallow prefixes must be valid inputs to the next listing."""

import sys
from pathlib import Path

from curation.storage import Storage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
from storage_helpers import settings_of, storage_values


def test_shallow_prefix_round_trip(tmp_path: Path) -> None:
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "audit")
    try:
        folder = tmp_path / "data" / "cat"
        folder.mkdir()
        (folder / "image").write_bytes(b"x")
        prefixes = [p for page in store.list_pages("", shallow=True) for p in page.prefixes]
        assert "cat/" in prefixes
        items = [i.key for page in store.list_pages("cat/") for i in page.items]
        assert items == ["cat/image"]
    finally:
        store.close("audit")
