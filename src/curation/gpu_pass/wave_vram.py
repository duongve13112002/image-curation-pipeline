"""Lazy shared VRAM baseline and return check for a composed GPU wave."""

from __future__ import annotations

import gc
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from curation.gpu_pass import devices
from curation.gpu_pass.settings import GpuPassConfigError, measured

_local = threading.local()


def current() -> WaveVram | None:
    return getattr(_local, "owner", None)


@contextmanager
def bind(owner: WaveVram | None) -> Iterator[None]:
    previous = current()
    _local.owner = owner
    try:
        yield
    finally:
        _local.owner = previous


class WaveVram:
    """Own one baseline from first actual GPU use through the whole wave."""

    def __init__(self, participants: int, windows: tuple[float, ...] = ()) -> None:
        self.lock = threading.Lock()
        self.remaining = participants
        self.result: Any = None
        self.gpu: Any = None
        self.probe: Any = None
        self.windows = list(windows)

    def add_window(self, window: float) -> None:
        with self.lock:
            self.windows.append(window)

    def baseline(self, gpu: Any, probe: Any, *, sleep: Any, clock: Any) -> Any:
        with self.lock:
            if self.result is None:
                result = devices.device_baseline(gpu, probe, sleep=sleep, clock=clock)
                self.gpu, self.probe, self.result = gpu, probe, result
            return self.result

    def release(self) -> None:
        with self.lock:
            self.remaining -= 1
            last = self.remaining == 0
        if last:
            self.finish()

    def finish(self) -> None:
        if self.result is None or not self.result[1] or not self.gpu.vram_check.after_must_match_baseline:
            return
        gpu, probe = self.gpu, self.probe
        check = gpu.vram_check
        gc.collect()
        window = (
            max(self.windows)
            if self.windows
            else measured(gpu.worker_exit_timeout_s, "gpu_pass.worker_exit_timeout_s", GpuPassConfigError)
        )
        deadline = time.monotonic() + window
        devices.observe_probe(
            "GPU wave",
            "VRAM return query",
            gpu.teardown_timeout_s,
            lambda: devices.check_returned(
                probe, self.result[1], check.tolerance_mb, deadline=deadline, poll_s=check.poll_s
            ),
            close_deadline=deadline + devices.read_allowance(probe),
        )
