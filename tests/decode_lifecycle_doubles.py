"""CPU doubles for native start, exit observation, and kill; the decode coordinator and signal tickets are real."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation import cancel
from curation.decode.generation import Generation
from curation.decode.pool import DecodePool
from curation.decode.settings import DecodeSettings


class Handle:
    def __init__(self, pid: int, *, failure: BaseException | None = None, unknown: bool = False) -> None:
        self.pid, self.failure, self.unknown = pid, failure, unknown
        self.code: int | None = None
        self.done = threading.Event()
        self.entered = threading.Event()
        self.hold: threading.Event | None = None
        self.kills = 0
        self.reads: list[int] = []

    def kill(self) -> None:
        self.kills += 1
        self.entered.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        if self.failure is not None:
            raise self.failure
        self.exit(-9)

    def exit(self, code: int) -> None:
        self.code = code
        self.done.set()

    def wait(self) -> None:
        self.done.wait(10)

    def poll(self) -> int | None:
        self.reads.append(threading.get_ident())
        if self.unknown:
            raise OSError("fixture status unavailable")
        return self.code


def open_pool(
    monkeypatch: pytest.MonkeyPatch,
    handles: list[Handle],
    root: Path,
    *,
    interval: float = 0.2,
    workers: int | None = None,
    late: threading.Event | None = None,
) -> DecodePool:
    def start(g: Generation, folder: Path, target: Any, settings: DecodeSettings, clock: Any) -> None:
        def serve() -> None:
            with cancel.children.starting("decode double", str(g.number), standalone=True) as slot:
                g.end = slot.record
                assert g.end is not None
                if late is not None and g.number == 2:
                    assert late.wait(10)
                handle = handles[g.number - 1]
                slot.adopt(handle)
                with cancel.publications:
                    g.ready, g.started = True, clock()
                    cancel.publications.notify_all()
                assert g.end.observed.wait(15)
                with cancel.publications:
                    g.released = g.end.code is not None
                    cancel.publications.notify_all()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        g.thread_id = thread.ident or 0

    monkeypatch.setattr(Generation, "start", start)
    config = SimpleNamespace(
        cpu_workers=len(handles),
        teardown_timeout_s=interval,
        worker_start_timeout_s=30,
        decode_time_limit_s=30,
        retry_limit=1,
    )
    return DecodePool(cast(DecodeSettings, config), workers=workers, scratch=root)
