"""Held CPU fixtures at the public pass boundary (T-030PP)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from gp_held_writer import check_held_job_writer

from curation import cancel
from curation.gpu_pass import modelstore, run_gpu_pass
from curation.gpu_pass.artifacts import resolve_files
from gp_helpers import ThreadLauncher, build_decoded, settings_of


@pytest.mark.parametrize("operation", ["plan", "fetch"])
def test_stop_during_preflight_returns_before_release(
    root: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    store, _, _ = build_decoded(root, 1)
    settings = settings_of(root, **{"gpu_pass.compute": "cpu", "runtime.teardown_timeout_s": 0.1})
    entered, release, left, returned = (threading.Event() for _ in range(4))
    errors: list[BaseException] = []

    def held(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        try:
            assert release.wait(10)
            raise RuntimeError("fixture released")
        finally:
            left.set()

    if operation == "plan":
        monkeypatch.setattr(store, "read_state", held)
    else:
        model = settings.models()[0]
        files = resolve_files(root, settings.models_dir, model)
        next(iter(files.values())).unlink()
        monkeypatch.setattr(modelstore, "source_url", lambda *_: ("offline-fixture", None))
        monkeypatch.setattr(modelstore, "fetch_file", held)

    def run() -> None:
        try:
            run_gpu_pass(store, settings, run_id="preflight", launcher=ThreadLauncher())
        except BaseException as exc:
            errors.append(exc)
        finally:
            returned.set()

    with cancel.scope():
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            assert entered.wait(4), errors
            start = time.monotonic()
            cancel.request("preflight control")
            assert returned.wait(1), operation
            elapsed = time.monotonic() - start
            assert isinstance(errors[0], cancel.Cancelled)
            assert operation in str(errors[0])
            print(f"{operation} stop-to-return {elapsed:.6f} s")
        finally:
            release.set()
            thread.join(10)
            assert left.wait(5) and not thread.is_alive()
            store.close("preflight")


def test_s2_returns_with_the_native_job_writer_still_blocked(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, _ = build_decoded(root, 1)
    settings = settings_of(
        root, **{"gpu_pass.compute": "cpu", "gpu_pass.worker_stop_s": 0.1, "runtime.teardown_timeout_s": 5}
    )
    try:
        check_held_job_writer(
            monkeypatch,
            lambda launcher: run_gpu_pass(store, settings, run_id="held-writer", launcher=launcher),
        )
    finally:
        store.close("held-writer")


def test_start_failure_releases_job_queue(root: Path) -> None:
    class RefusingLauncher(ThreadLauncher):
        def __init__(self) -> None:
            super().__init__()
            self.created: list[Any] = []
            self.closed: list[Any] = []

        def new_queue(self) -> Any:
            q = super().new_queue()
            self.created.append(q)
            return q

        def start(self, *args: Any) -> Any:
            raise OSError("before PID")

        def close_queue(self, q: Any) -> None:
            self.closed.append(q)

    store, _, _ = build_decoded(root, 1)
    launcher = RefusingLauncher()
    try:
        with pytest.raises(OSError, match="before PID"):
            run_gpu_pass(
                store, settings_of(root, **{"gpu_pass.compute": "cpu"}), run_id="start", launcher=launcher
            )
        assert len(launcher.created) == 2
        assert launcher.closed.count(launcher.created[1]) == 1
    finally:
        store.close("start")
