"""Entry shared by every test tree: the checkout guard (T-012e). `tests/` goes on `sys.path` by pytest itself (rootdir
conftest, no package), so the helpers of every tree import `checkout_guard` by bare name like their own helpers.

Platform note (Linux and Python 3.11): nothing here depends on the OS."""

from __future__ import annotations

from collections.abc import Iterator

import owned_stores
import pool_threads
import process_env
import protected_names
import pytest
from PIL import Image, ImageFile

import checkout_guard


@pytest.fixture(scope="session", autouse=True)
def _base_temp_holds_no_protected_name(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """At the end of the session remove the directories `purge_tmp.py` protects (`.secrets`, `runs`, `models`, ...) from
    this session's own base temp, so the finished base temp can be purged (T-PURGEMODELS). Refuses, deleting nothing,
    when the base temp is not below the project's `.tmp/` (`protected_names.SweepRefused`)."""
    base = tmp_path_factory.getbasetemp()
    yield
    protected_names.sweep_protected(base, checkout_guard.REPO)


@pytest.fixture(scope="session", autouse=True)
def _checkout_is_left_untouched() -> Iterator[None]:
    """Fail the session when a test added, removed or changed a file under `models/`, `.cache/` or `data/` of the
    checkout. Under `-n`, every worker checks its own run; a download another session makes into the same checkout while
    the tests run is reported too (run the suite where nothing else writes to those trees)."""
    before = checkout_guard.snapshot()
    yield
    checkout_guard.assert_unchanged(before)


@pytest.fixture(autouse=True)
def _each_test_starts_with_empty_process_registries() -> Iterator[None]:
    """`timing.unsettled()` and `devices.unsettled()` list sampler and probe records for as long as their private owners
    hold a resource. A test that leaves a child unsettled on purpose (a double that never exits) would otherwise show
    its row to every later test of the same process, and a test that expects exactly one row failed in a session that
    mixed the trees (T-TESTHYG H3). Both registries are emptied before and after each test. The rows are not a product
    defect: a record outliving the test that made it is the contract of an unsettled stop."""
    from curation import cancel, timing
    from curation.gpu_pass import devices

    def empty() -> None:
        with cancel.publications:
            timing._abandoned.clear()
            devices._owned.clear()

    empty()
    yield
    empty()


@pytest.fixture(autouse=True)
def _a_test_leaves_no_pool_thread_alive() -> Iterator[None]:
    """Fail the test that leaves a `Storage` (or any `BoundedPool`) open: a pool worker thread that did not exist when
    the test began and is still alive when its function-scoped fixtures are gone. Module and session fixtures are set up
    before this one, so the pools they own are part of the baseline. Until T-TESTHYG2 only the session fixture of
    `tests/storage` looked, once, at the end of the session, so a leak failed the last test of a worker, not its cause.
    The check costs two `threading.enumerate()` calls per test (logic and its tests: `pool_threads.py`)."""
    before = pool_threads.snapshot()
    position = owned_stores.mark()
    yield
    try:
        owned_stores.close_since(
            position
        )  # the stores a helper opened for this test, closed on every outcome
    finally:
        message = pool_threads.leaked_since(before)
        if message is not None:
            pytest.fail(message, pytrace=False)


# protocol-bound: the CUDA runtime variable `gpu_pass.environment.set_cuda_device_order` writes into `os.environ`
_CUDA_ORDER_VAR = "CUDA_DEVICE_ORDER"


@pytest.fixture(autouse=True)
def _a_test_leaves_cuda_device_order_as_it_found_it() -> Iterator[None]:
    """Put `CUDA_DEVICE_ORDER` back after each test (T-CIFIX-1205B). The production code sets it process-wide on purpose
    (`set_cuda_device_order`, `concepts.worker`), so a test that runs that code without `monkeypatch` handed the value to
    every later test of its process: the FAISS tests passed only when such a test happened to run first on the same
    xdist worker, and failed when a new module shifted the distribution (CI run 47498144931). Rewound, not failed: the
    write is the intended product effect, its leak into the next test is the defect (logic and tests: `process_env.py`)."""
    with process_env.rewound(_CUDA_ORDER_VAR):
        yield


# artifact-bound: the format name pillow_heif registers in Pillow's tables (`HeifImageFile.format`)
_HEIF = "HEIF"


def _pillow_state() -> dict[str, object]:
    """The process-global Pillow settings a decode pass writes and a later test would silently inherit (T-PIL)."""
    return {
        "Image.MAX_IMAGE_PIXELS": Image.MAX_IMAGE_PIXELS,
        "ImageFile.LOAD_TRUNCATED_IMAGES": ImageFile.LOAD_TRUNCATED_IMAGES,
        "HEIF in Image.ID": _HEIF in Image.ID,
        "HEIF in Image.OPEN": _HEIF in Image.OPEN,
        "HEIF in Image.MIME": _HEIF in Image.MIME,
        "HEIF in Image.SAVE": _HEIF in Image.SAVE,
        "HEIF in Image.SAVE_ALL": _HEIF in Image.SAVE_ALL,
        "HEIF extensions": frozenset(e for e, n in Image.EXTENSION.items() if n == _HEIF),
    }


@pytest.fixture(autouse=True)
def _a_test_leaves_pillow_settings_as_it_found_them() -> Iterator[None]:
    """Fail a test that leaves Pillow's pixel limit, truncation switch or HEIF opener changed, then put the two attributes
    back so one leak names one test instead of breaking later, unrelated ones (the T-012-3 leak: a decode double left a
    200000-pixel limit that failed three VLM tests). The HEIF entries are compared, not rewound; the tables Pillow's lazy
    `init()` fills on its own are not compared."""
    before = _pillow_state()
    yield
    after = _pillow_state()
    changed = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    if changed:
        Image.MAX_IMAGE_PIXELS = before["Image.MAX_IMAGE_PIXELS"]  # type: ignore[assignment]
        ImageFile.LOAD_TRUNCATED_IMAGES = bool(before["ImageFile.LOAD_TRUNCATED_IMAGES"])
        pytest.fail(f"the test left process-global Pillow state changed (was, now): {changed}", pytrace=False)
