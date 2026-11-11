"""Worker entry points for the pool tests: real worker processes that hang, crash or never start on cue (labelled test
seams; production uses `curation.decode.pool.worker_main`). Importable by a spawned child because the parent's
`sys.path` is passed on."""

from __future__ import annotations

import os
import time
from multiprocessing.connection import Connection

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
