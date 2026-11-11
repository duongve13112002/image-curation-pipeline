"""Worker entry points for the pool tests: real worker processes that hang, crash or never start on cue (labelled test
seams; production uses `curation.decode.pool.worker_main`). Importable by a spawned child because the parent's
`sys.path` is passed on."""

from __future__ import annotations

import os
import time
from multiprocessing.connection import Connection
from pathlib import Path

from curation.decode import pool
from curation.decode.settings import DecodeSettings


def cue_main(conn: Connection, settings: DecodeSettings) -> None:
    """Behaves like `worker_main`, except a payload that starts with `HANG` never returns and one that starts with
    `CRASH` kills the process without an answer."""
    real = getattr(pool, "analyse")  # noqa: B009

    def cued(data: bytes, s: DecodeSettings) -> object:
        if data.startswith(b"HANG"):
            time.sleep(3600)
        if data.startswith(b"CRASH"):
            os._exit(9)
        return real(data, s)

    setattr(pool, "analyse", cued)  # noqa: B010
    pool.worker_main(conn, settings)


def never_ready_main(conn: Connection, settings: DecodeSettings) -> None:
    os._exit(5)


def hang_before_ready_main(conn: Connection, settings: DecodeSettings) -> None:
    """Alive but silent: never reports ready (a hung import or a stuck spawn)."""
    time.sleep(3600)


def hang_first_start_main(conn: Connection, settings: DecodeSettings) -> None:
    """The first worker of the run hangs before ready, every later one starts normally. The marker file (a path in the
    environment variable `STAGES_HANG_ONCE_MARKER`, inherited by spawned children) tells which worker is first."""
    marker = Path(os.environ["STAGES_HANG_ONCE_MARKER"])
    if not marker.exists():
        marker.write_text("first", encoding="utf-8")
        time.sleep(3600)
    pool.worker_main(conn, settings)
