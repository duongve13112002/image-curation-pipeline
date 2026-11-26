"""TEST DOUBLES of T-GPUSTART (decisions 520, 521), shared by the S2 and S3 tests: an `nvidia-smi` probe whose VRAM
comes back a moment after the worker exit, and a worker handle whose exit and reap take that long. Timings are
scaled: the doubles take `SLOW_S`, longer than the CPU teardown clock of the tests and shorter than the GPU bounds."""

from __future__ import annotations

import threading
import time

from curation.gpu_pass.devices import VramReading

SLOW_S = 0.3  # test-only: what a double takes (start, exit after stop, reap after kill, VRAM release)
IDLE = (0.0, 8192.0)  # test-only reading: one idle 8 GiB GPU
BUSY = (4096.0, 8192.0)  # test-only reading: memory a just-exited worker still holds


class ReleaseProbe:
    """TEST DOUBLE of `nvidia-smi`: idle, except during `SLOW_S` after `release()` (the driver still frees VRAM)."""

    # test-only: how long one read may run once started (`NvidiaSmiProbe.allowance_s`, T-GPUSTART fix round 1 D2-2);
    # the read at the poll deadline needs it like the real probe's query timeout
    allowance_s = 1.0

    def __init__(self) -> None:
        self.busy_until = 0.0
        self.reads = 0

    def release(self) -> None:
        self.busy_until = time.monotonic() + SLOW_S

    def read(self) -> dict[int, VramReading]:
        self.reads += 1
        used, total = BUSY if time.monotonic() < self.busy_until else IDLE
        return {0: VramReading(0, used, total)}


class SlowHandle:
    """TEST DOUBLE of a worker process handle: the thread worker's exit is observed `SLOW_S` after it returned
    (CUDA context teardown); a kill ends a thread that ignores it `SLOW_S` later (the reap). `calls` records kills."""

    def __init__(self, thread: threading.Thread | None, probe: ReleaseProbe | None) -> None:
        self.thread, self.probe = thread, probe
        self.pid = 4242
        self.calls: list[str] = []
        self.killed = threading.Event()

    def wait(self) -> int:
        if self.thread is not None:
            while self.thread.is_alive() and not self.killed.is_set():
                self.thread.join(0.01)
        else:
            self.killed.wait()
        time.sleep(SLOW_S)
        if self.probe is not None:
            self.probe.release()
        return -9 if self.killed.is_set() else 0

    def is_alive(self) -> bool:
        return True

    def join(self, timeout: float | None = None) -> None:
        return

    def terminate(self) -> None:
        self.kill()

    def kill(self) -> None:
        self.calls.append("kill")
        self.killed.set()
