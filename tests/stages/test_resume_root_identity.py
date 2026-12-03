"""F-004, R-031: changing a source root must not resume another root's decode content ID."""

import os
import sys
from pathlib import Path

from PIL import Image

from curation.decode.listing import IMAGE_ENTRY, INFO_REFERENCE_ENTRY, REFERENCE_ENTRY, Entry, plan_shards

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stages"))
import stage_helpers as h


def test_changed_source_root_invalidates_decode(tmp_path: Path) -> None:
    root = tmp_path / "p"
    a, b = root / "a", root / "b"
    a.mkdir(parents=True)
    b.mkdir()
    for directory, color in ((a, "red"), (b, "blue")):
        Image.new("RGB", (30, 30), color).save(directory / "image.bmp")
        os.utime(directory / "image.bmp", (1700000000, 1700000000))
    assert (a / "image.bmp").stat().st_size == (b / "image.bmp").stat().st_size
    store = h.open_store(root)
    # test double: InlinePool only replaces worker scheduling; decoding and storage are real.
    first = h.run_inline(store, h.settings_of(h.profile_values(root, a)))
    old = h.read_all(store, first)[0][0]["content_id"]
    second = h.run_inline(store, h.settings_of(h.profile_values(root, b)))
    new = h.read_all(store, second)[0][0]["content_id"]
    assert new != old


def test_all_listing_places_bind_root_identity() -> None:
    entry = [Entry("a.png", 10, 100.0)]
    for place in (IMAGE_ENTRY, REFERENCE_ENTRY, INFO_REFERENCE_ENTRY):
        old = next(plan_shards("source", entry, 1, place, "old-root"))
        same = next(plan_shards("source", entry, 1, place, "old-root"))
        new = next(plan_shards("source", entry, 1, place, "new-root"))
        assert old.digest == same.digest
        assert old.shard_id == new.shard_id and old.digest != new.digest
