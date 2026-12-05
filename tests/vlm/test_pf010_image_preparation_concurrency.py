"""PF-010: encoding does not hold the process-wide image-open lock."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

from curation.vlm import images


def test_resize_encoding_does_not_hold_decode_lock(tmp_path: Path, monkeypatch: Any) -> None:
    path = tmp_path / "image.png"
    Image.new("RGB", (16, 16), "red").save(path)
    original = images._encode
    lock_available = []

    def observed(*args: Any, **kwargs: Any) -> images.PreparedImage:
        def probe() -> None:
            got = images._LIMIT_LOCK.acquire(blocking=False)
            lock_available.append(got)
            if got:
                images._LIMIT_LOCK.release()

        thread = threading.Thread(target=probe)
        thread.start()
        thread.join()
        return original(*args, **kwargs)

    monkeypatch.setattr(images, "_encode", observed)
    result = images.prepare_image(
        path.read_bytes(),
        max_side=8,
        resample="LANCZOS",
        max_image_pixels=1000,
        fmt="jpeg",
        jpeg_quality=80,
        accepted=frozenset({"png"}),
    )
    assert result.width == 8
    assert lock_available == [True]


def test_concurrent_preparation_equals_serial() -> None:
    data = []
    for color in ("red", "blue", "green"):
        out = io.BytesIO()
        Image.new("RGB", (16, 12), color).save(out, format="PNG")
        data.append(out.getvalue())

    def prepare(blob: bytes) -> images.PreparedImage:
        return images.prepare_image(
            blob,
            max_side=8,
            resample="LANCZOS",
            max_image_pixels=1000,
            fmt="jpeg",
            jpeg_quality=80,
            accepted=frozenset({"png"}),
        )

    serial = [prepare(blob) for blob in data]
    with ThreadPoolExecutor(max_workers=3) as pool:
        concurrent = list(pool.map(prepare, data))
    assert concurrent == serial
