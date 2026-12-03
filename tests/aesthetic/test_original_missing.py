"""F-070, R-031: a missing POSIX source image becomes unreadable, not a failed aesthetic stage."""

from curation.aesthetic.vlm_stage import Item, _requests, storage_reader
from stage_helpers import open_store


def test_missing_image_is_unreadable(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "input").mkdir()
    store = open_store(root)
    try:
        config = {"input.sources": [{"id": "s", "root": "input"}]}
        read = storage_reader(store, config)
        unreadable = []
        requests = list(
            _requests([Item("id", "s", "missing.jpg")], None, None, read, "structured", unreadable)
        )
        assert requests == [] and unreadable == ["id"]
    finally:
        store.close()
