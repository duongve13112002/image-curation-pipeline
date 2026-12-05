import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from curation import cancel
from curation.dedup import search
from curation.dedup.errors import DedupConfigError, DedupError
from dd_helpers import settings_of


def _engine(monkeypatch: pytest.MonkeyPatch, engine: type) -> search.Searcher:
    monkeypatch.setattr(search, "TorchExact", engine)
    monkeypatch.setattr(search, "_cuda_devices", lambda settings: ("a", "b"))
    settings = SimpleNamespace(compute="gpu", block_rows=1, gpu_pass=SimpleNamespace(teardown_timeout_s=0.1))
    return search.make_exact_searcher(cast(Any, object()), np.array([0]), cast(Any, settings))


def test_healthy_search_outlasts_teardown_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: CPU sleep models a healthy, slow device.
    class Slow:
        def __init__(self, *args: object) -> None:
            pass

        def search(self, queries: Any, k: int) -> Any:
            time.sleep(0.3)
            return queries[:, None].astype(np.float32), queries[:, None]

    engine = _engine(monkeypatch, Slow)
    started = time.monotonic()
    scores, nodes = engine.search(np.array([3, 1]), 1)
    assert time.monotonic() - started >= 0.2
    assert scores[:, 0].tolist() == [3, 1] and nodes[:, 0].tolist() == [3, 1]


def test_stopped_search_abandons_block_after_configured_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLE: release the held block after measuring the stop path.
    entered, release, left = (threading.Event() for _ in range(3))
    errors: list[BaseException] = []

    class Blocked:
        def __init__(self, *args: object) -> None:
            pass

        def search(self, queries: Any, k: int) -> Any:
            entered.set()
            try:
                assert release.wait(10)
                return queries[:, None], queries[:, None]
            finally:
                left.set()

    engine = _engine(monkeypatch, Blocked)

    def run() -> None:
        try:
            engine.search(np.array([0, 1]), 1)
        except BaseException as exc:
            errors.append(exc)

    with cancel.scope():
        thread = threading.Thread(target=run)
        thread.start()
        try:
            assert entered.wait(2)
            started = time.monotonic()
            cancel.request("test stop")
            thread.join(1)
            assert not thread.is_alive()
            assert time.monotonic() - started < 1
            assert len(errors) == 1 and isinstance(errors[0], cancel.Cancelled)
        finally:
            release.set()
            thread.join(2)
            assert left.wait(2)


def test_failed_search_bounds_the_other_block(monkeypatch: pytest.MonkeyPatch) -> None:
    entered, release = threading.Event(), threading.Event()
    calls: list[int] = []

    class Mixed:
        def __init__(self, *args: object) -> None:
            pass

        def search(self, queries: Any, k: int) -> Any:
            calls.append(int(queries[0]))
            if queries[0] == 0:
                entered.set()
                assert release.wait(3)
                return queries[:, None], queries[:, None]
            assert entered.wait(2)
            raise ValueError("device failed")

    engine = _engine(monkeypatch, Mixed)
    try:
        started = time.monotonic()
        with pytest.raises(DedupError, match="engine cannot be reused") as failure:
            engine.search(np.array([0, 1]), 1)
        assert isinstance(failure.value.__cause__, ValueError)
        previous_calls = list(calls)
        with pytest.raises(DedupError, match="cannot be reused"):
            engine.search(np.array([0, 1]), 1)
        assert calls == previous_calls
        assert time.monotonic() - started < 1
    finally:
        release.set()


@pytest.mark.parametrize("invalid", [0, -1, None])
def test_teardown_clock_refuses_invalid_values(tmp_path: Path, invalid: object) -> None:
    with pytest.raises(DedupConfigError, match="runtime.teardown_timeout_s"):
        settings_of(tmp_path, **{"runtime.teardown_timeout_s": invalid})
