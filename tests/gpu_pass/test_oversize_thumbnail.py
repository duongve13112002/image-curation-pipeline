"""F-053, R-031: a thumbnail rejected by Pillow's pixel limit must be an unreadable row, not a shard crash."""

import io
import threading
from pathlib import Path

import pytest
from PIL import Image

from curation.gpu_pass import shard
from curation.gpu_pass.preprocess import decode_thumbnail
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings
from curation.gpu_pass.shard import Prefetcher, prepared_buffer_bytes
from gp_helpers import gp_values


def _thumbnail_too_large(data: bytes, limit: int) -> bool:
    return shard._thumbnail_too_large(data, limit)


def test_bomb_thumbnail_is_unreadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="PNG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    item = ("tiny", buf.getvalue())
    assert prepared_buffer_bytes([item], [], 1, 1) == 0
    assert Prefetcher([item], [], 1, 1, 1, teardown_s=1, max_pixels=1)._prep_one(item) is None


def test_limit_restored_after_pillow_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="PNG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    assert _thumbnail_too_large(buf.getvalue(), 1)
    assert Image.MAX_IMAGE_PIXELS == 100


@pytest.mark.parametrize("site", ["header", "buffer", "decode"])
def test_profile_limit_at_each_pillow_open(site: str, monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="PNG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    data = buf.getvalue()
    if site == "header":
        assert not _thumbnail_too_large(data, 16)
    elif site == "buffer":
        seen: list[int | None] = []
        original = Image.open

        def opening(*args: object, **kwargs: object) -> Image.Image:
            seen.append(Image.MAX_IMAGE_PIXELS)
            return original(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(Image, "open", opening)
        prepared_buffer_bytes([("id", data)], [], 1, 16)
        assert seen == [16]
    else:
        assert Prefetcher([], [], 1, 1, 1, teardown_s=1, max_pixels=16)._prep_one(("id", data)) == {}
    assert Image.MAX_IMAGE_PIXELS == 1


def test_thumbnail_pixel_limit_is_respected() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="PNG")
    assert _thumbnail_too_large(buf.getvalue(), 15)
    assert not _thumbnail_too_large(buf.getvalue(), 16)


def test_thumbnail_decode_does_not_hold_pixel_limit_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, format="PNG")
    original = decode_thumbnail
    observations: list[bool] = []

    def decode(data: Image.Image) -> Image.Image:
        def probe() -> None:
            acquired = shard._PILLOW_LIMIT_LOCK.acquire(blocking=False)
            observations.append(acquired)
            if acquired:
                shard._PILLOW_LIMIT_LOCK.release()

        thread = threading.Thread(target=probe)
        thread.start()
        thread.join()
        return original(data)

    monkeypatch.setattr(shard, "decode_thumbnail", decode)
    assert Prefetcher([], [], 1, 1, 1, teardown_s=1, max_pixels=16)._prep_one(("id", buf.getvalue())) == {}
    assert observations == [True]


def test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused(tmp_path: Path) -> None:
    first = gp_values(tmp_path, **{"integrity.max_image_pixels": 15})
    second = gp_values(tmp_path, **{"integrity.max_image_pixels": 16})
    assert GpuPassSettings.from_values(first).hash_view() != GpuPassSettings.from_values(second).hash_view()
    del first["integrity"]["max_image_pixels"]
    with pytest.raises(GpuPassConfigError, match="integrity.max_image_pixels"):
        GpuPassSettings.from_values(first)
