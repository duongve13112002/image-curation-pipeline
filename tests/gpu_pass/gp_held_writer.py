"""Fault fixture shared by the public S2/S3 tests. The parent retains a reader on the actual job pipe."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable
from typing import IO, Any

import pytest

from curation import cancel
from curation.gpu_pass import stdio
from curation.gpu_pass.launch import ProcessLauncher


def hold_input(args: Any, jobs: Any, results: Any) -> None:
    results.put(("ready", args.worker_id))
    threading.Event().wait()  # the test child consumes no job frames


def check_held_job_writer(monkeypatch: pytest.MonkeyPatch, run: Callable[[ProcessLauncher], Any]) -> None:
    entered, returned, unwound = (threading.Event() for _ in range(3))
    readers: list[IO[bytes]] = []
    processes: list[subprocess.Popen[bytes]] = []
    failures: list[Any] = []
    popen = subprocess.Popen

    def spawn(argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        if stdio.__file__ not in argv:
            return popen(argv, **kwargs)
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, "rb", buffering=0)
        writer = os.fdopen(write_fd, "wb")
        try:
            proc = popen(argv, **(kwargs | {"stdin": reader}))
        except BaseException:
            reader.close()
            writer.close()
            raise
        readers.append(reader)
        proc.stdin = writer
        processes.append(proc)
        return proc

    class FullPipe(stdio.Channel):
        def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
            if self.writer is not None and item[0] == "job":
                entered.set()
                try:
                    super().put((*item, bytes(8 * 1024 * 1024)), block, timeout)
                finally:
                    unwound.set()
            else:
                super().put(item, block, timeout)

    class Launcher(ProcessLauncher):
        def new_queue(self) -> FullPipe:
            return FullPipe()

    def stage() -> None:
        try:
            run(Launcher(entry=hold_input))
        except BaseException as exc:
            failures.append(exc)
        finally:
            returned.set()

    monkeypatch.setattr(subprocess, "Popen", spawn)
    with cancel.scope():
        thread = threading.Thread(target=stage, daemon=True)
        thread.start()
        try:
            assert entered.wait(45), failures
            began = time.monotonic()
            cancel.request("held native job writer")
            assert returned.wait(10), "the public stage waited for the held reader"
            assert failures and not unwound.is_set()
            (row,) = failures[0].report.unsettled
            (proc,) = processes
            assert row.phase == "job feeder/writer" and row.pid == proc.pid
            assert row.thread_id and row.issued is not None and row.signal_entered is not None
            assert proc.poll() is not None and row.exit_code is not None
            assert proc.stdin is not None and not proc.stdin.closed
            assert began <= row.deadline <= row.observed_at
            print(
                f"{row.stage} stop-to-return {time.monotonic() - began:.6f}s, cutoff lag {row.observed_at - row.deadline:.6f}s"
            )
        finally:
            for reader in readers:
                reader.close()
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(10)
            thread.join(10)
            assert not thread.is_alive()
        assert unwound.wait(5) and failures[0].report.unsettled == (row,)
