"""T-PIL: an in-process caller of `configure_process` leaves the process's library settings as it found them.

The decode pass writes process globals (Pillow's pixel limit and truncation switch, the warning filters, the HEIF opener,
OpenCV's thread count). A spawned worker owns its process and keeps them; the `InlinePool` double and a test share the
process, so they must put them back (`scoped_process`). The OpenCV import and its environment variable are import-once
and are not restored (docs/note/N125)."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
from PIL import Image, ImageFile

import stage_helpers as h
from curation.decode import InlinePool, analyse
from curation.decode.settings import DecodeSettings

ROOT = Path(__file__).resolve().parents[2]
# the failing combination of T-012-3: the flags test that runs the decode double, then the three VLM tests that
# open a 333000-pixel image under whatever limit the process holds (test-only node ids)
LEAK_FIRST = "tests/flags/test_s5_storage_inputs.py"
LEAK_VICTIMS = (
    "tests/vlm/test_vlm_adapters.py::test_vlm_adapter_file_url_transport_only_for_an_unchanged_absolute_path",
    "tests/vlm/test_vlm_images.py::test_vlm_image_max_side_null_sends_original",
    "tests/vlm/test_vlm_images.py::test_vlm_image_max_side_override_1024",
)
HEIF = "HEIF"


@pytest.fixture
def settings(root: Path, inp: Path) -> DecodeSettings:
    return h.settings_of(h.profile_values(root, inp))


def other_limit(settings: DecodeSettings) -> int:
    return settings.max_image_pixels + 12345  # a value that is neither the profile's nor Pillow's default


def drop_heif() -> None:
    """Test setup: a process where nothing registered HEIF yet (undone by the caller's restore)."""
    if HEIF in Image.ID:
        Image.ID.remove(HEIF)
    for table in (Image.OPEN, Image.MIME, Image.SAVE, Image.SAVE_ALL):
        table.pop(HEIF, None)
    for ext in [e for e, n in Image.EXTENSION.items() if n == HEIF]:
        del Image.EXTENSION[ext]


def has_heif() -> bool:
    return HEIF in Image.OPEN and HEIF in Image.ID and ".heic" in Image.EXTENSION


def test_inline_pool_close_puts_the_process_settings_back(settings: DecodeSettings) -> None:
    before = (Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES, list(warnings.filters))
    pool = InlinePool(settings)
    try:
        assert Image.MAX_IMAGE_PIXELS == settings.max_image_pixels  # configured while the pool lives
        assert pool.submit(h.png(1)).result(timeout=60).facts.status == "ok"
    finally:
        pool.close()
    assert (Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES, list(warnings.filters)) == before
    pool.close()  # idempotent
    assert Image.MAX_IMAGE_PIXELS == before[0]


def test_scoped_process_restores_values_that_were_set_before(
    settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = other_limit(settings)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", mine)
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    with analyse.scoped_process(settings):
        assert Image.MAX_IMAGE_PIXELS == settings.max_image_pixels
        assert ImageFile.LOAD_TRUNCATED_IMAGES is False
    assert (Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES) == (mine, True)


def test_scoped_process_restores_after_an_error_and_a_none_limit(
    settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", None)
    with pytest.raises(RuntimeError, match="boom"), analyse.scoped_process(settings):
        raise RuntimeError("boom")
    assert Image.MAX_IMAGE_PIXELS is None


def test_scopes_close_in_any_order_and_the_last_one_restores_the_baseline(
    root: Path, inp: Path, settings: DecodeSettings
) -> None:
    """Two `InlinePool`s alive at once (test_pass runs two writers in threads) close in the order they please."""
    values = h.override(h.profile_values(root, inp), "integrity.max_image_pixels", 777000)
    # no OpenCV fallback: its import-once guard (x2 the limit) is a different limit than the one the test process loaded
    other = h.settings_of(h.override(values, "integrity.decode_fallbacks", []))
    base = (Image.MAX_IMAGE_PIXELS, list(warnings.filters))
    first, second = analyse.scoped_process(settings), analyse.scoped_process(other)
    first.__enter__()
    second.__enter__()
    assert Image.MAX_IMAGE_PIXELS == 777000  # the latest scope to open applies
    first.__exit__(None, None, None)  # not last in, first out
    assert Image.MAX_IMAGE_PIXELS != base[0]  # one scope is still open: nothing is put back yet
    second.__exit__(None, None, None)
    assert (Image.MAX_IMAGE_PIXELS, list(warnings.filters)) == base


def test_two_inline_pools_alive_at_once_leave_the_process_as_it_was(settings: DecodeSettings) -> None:
    before = (Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES, list(warnings.filters))
    one, two = InlinePool(settings), InlinePool(settings)
    one.close()
    two.close()
    assert (Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES, list(warnings.filters)) == before


def test_the_filter_added_by_the_scope_is_removed(settings: DecodeSettings) -> None:
    before = list(warnings.filters)
    with analyse.scoped_process(settings):
        assert warnings.filters != before
    assert warnings.filters == before


def test_heif_survives_a_scope_that_did_not_add_it(settings: DecodeSettings) -> None:
    if not has_heif():  # test_facts registers it at import; without it this process has nothing to keep
        pytest.skip("HEIF was not registered by anything before this test")
    with analyse.scoped_process(settings):
        pass
    assert has_heif()


def test_heif_is_removed_when_the_scope_added_it(
    settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "ID",
        "OPEN",
        "MIME",
        "SAVE",
        "SAVE_ALL",
        "EXTENSION",
    ):  # copies: monkeypatch puts the originals back
        monkeypatch.setattr(Image, name, copy.copy(getattr(Image, name)))
    drop_heif()
    with analyse.scoped_process(settings):
        assert has_heif()
    assert HEIF not in Image.ID and HEIF not in Image.OPEN and HEIF not in Image.MIME
    assert HEIF not in Image.SAVE and HEIF not in Image.SAVE_ALL
    assert HEIF not in Image.EXTENSION.values()
    assert "JPEG" in Image.OPEN  # other plugins are untouched


def test_opencv_thread_count_is_restored(settings: DecodeSettings) -> None:
    import cv2

    cv2.setNumThreads(3)
    try:
        with analyse.scoped_process(settings):
            assert cv2.getNumThreads() == 1
        assert cv2.getNumThreads() == 3
    finally:
        cv2.setNumThreads(0)  # 0 = OpenCV's default


def test_a_configured_worker_keeps_the_process_settings(settings: DecodeSettings) -> None:
    """Production keeps today's behaviour: `configure_process` is one way (checked in a fresh process)."""
    code = (
        "import sys\n"
        "sys.path.insert(0, 'tests/stages')\n"
        "import stage_helpers as h\n"
        "from pathlib import Path\n"
        "from PIL import Image, ImageFile\n"
        "from curation.decode import analyse\n"
        "s = h.settings_of(h.profile_values(Path('.'), Path('.')))\n"
        "analyse.configure_process(s)\n"
        "print(Image.MAX_IMAGE_PIXELS == s.max_image_pixels, ImageFile.LOAD_TRUNCATED_IMAGES)\n"
    )
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},  # the child does not inherit conftest's sys.path
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.stdout.split() == ["True", "False"], done.stderr[-500:]


def test_the_leaking_sequence_no_longer_breaks_the_three_vlm_tests(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The failing combination of T-012-3 in one fresh process: the flags test first, the three victims after it."""
    inner = tmp_path_factory.mktemp("i")  # short: Windows refuses keys whose full path passes 259 characters
    env = {**os.environ, "TEMP": str(inner), "TMP": str(inner), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [
            sys.executable,
            "-X",
            "faulthandler",
            "-m",
            "pytest",
            "-q",
            "-n",
            "0",
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            f"--basetemp={inner / 'b'}",
            LEAK_FIRST,
            *LEAK_VICTIMS,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-1500:]
