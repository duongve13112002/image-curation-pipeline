"""F-014, R-002: an aesthetic stage request for an original file must carry its path for file_url."""

import hashlib
from types import SimpleNamespace

import pytest

from curation.aesthetic.settings import AestheticConfigError
from curation.aesthetic.vlm_stage import Item, _requests, storage_reader
from stage_helpers import open_store


def test_original_path_reaches_request(tmp_path):
    image = tmp_path / "original.jpg"
    image.write_bytes(b"original image")
    # test double: the feeder consumes only these prompt and role metadata fields.
    ref = SimpleNamespace(identity={}, prompt_sha256="abc", role="scorer")
    assets = SimpleNamespace(
        prompt=SimpleNamespace(structured="prompt", first_token="prompt", letters=("A", "B"))
    )

    def read(_source, _relative):
        return image.read_bytes()

    read.image_path = lambda _s, _r: str(image)
    cid = "sha256:" + hashlib.sha256(image.read_bytes()).hexdigest()
    (request,) = _requests([Item(cid, "source", image.name)], ref, assets, read, "structured", [])
    assert request.image_path == str(image)


def test_storage_original_path_and_non_file_reader(tmp_path):
    root = tmp_path / "project"
    source = root / "input"
    source.mkdir(parents=True)
    image = source / "image.jpg"
    image.write_bytes(b"image")
    store = open_store(root)
    try:
        reader = storage_reader(store, {"input.sources": [{"id": "s", "root": "input"}]})
        ref = SimpleNamespace(identity={}, prompt_sha256="abc", role="scorer")
        assets = SimpleNamespace(
            prompt=SimpleNamespace(structured="prompt", first_token="prompt", letters=("A",))
        )
        item = Item("sha256:" + hashlib.sha256(b"image").hexdigest(), "s", image.name)
        original = next(_requests([item], ref, assets, reader, "structured", []))
        thumbnail = next(_requests([item], ref, assets, lambda _s, _r: b"image", "structured", []))
        assert original.image_path == str(image.resolve())
        assert thumbnail.image_path is None
    finally:
        store.close()


def test_image_path_refuses_escape(tmp_path):
    root = tmp_path / "project"
    (root / "input").mkdir(parents=True)
    store = open_store(root)
    try:
        reader = storage_reader(store, {"input.sources": [{"id": "s", "root": "input"}]})
        with pytest.raises(AestheticConfigError, match="escapes its input root"):
            reader.image_path("s", "../outside.jpg")
    finally:
        store.close()
