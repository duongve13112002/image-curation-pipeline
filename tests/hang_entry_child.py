"""T-HANG G1 child: the hard supervisor with a command that raises a non-`SystemExit` `BaseException` while a
non-daemon thread is blocked forever (a TEST DOUBLE of a stuck stage worker). Before the fix the interpreter's exit
joined that thread without a timeout and the process never ended."""

from __future__ import annotations

import sys
import threading

import curation.cli  # noqa: F401 - loads `curation.cli.main`; the attribute of that name is the function
from curation import cancel

main_mod = sys.modules["curation.cli.main"]


class Boom(BaseException):
    """TEST DOUBLE of a terminal exception from the command body."""


def command() -> int:
    # non-default runtime.teardown_timeout_s, published as the CLI does
    cancel.bind_teardown(float(sys.argv[1]))
    threading.Thread(target=threading.Event().wait, name="stuck-worker", daemon=False).start()
    raise Boom("received")


if __name__ == "__main__":
    main_mod._supervise(command, hard=True)
