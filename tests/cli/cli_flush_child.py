"""Child process of tests/cli/test_hard_exit_flush.py (T-GPUSTART K3): the real hard entry `curation.cli.entry` with
LABELLED STAGE DOUBLES and the real `os._exit`, run with stdout and stderr redirected to files (block-buffered
streams). Each case reaches one hard-exit route of `cli/main.py` after the output of the run sits in the buffers.

argv: <case> <project root> <profile>. Cases: `released` (a stage returns while a registered child is unreleased:
`_exit` of the children route), `abandoned` (an abandoned executor worker is recorded), `crash` (the command body
raises), `forced` (three Ctrl-C presses, the body never returns)."""

from __future__ import annotations

import signal
import subprocess
import sys
import threading
import time
from typing import Any

import curation.cli  # noqa: F401  (loads `curation.cli.main`, the module; the package exports the function `main`)
from cli_doubles import Calls, make_runners
from curation import cancel, teardown

SLEEPER = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(600)"
main_mod: Any = sys.modules["curation.cli.main"]


def forced_presses() -> None:
    for count in (1, 2, 3):
        signal.raise_signal(signal.SIGINT)
        deadline = time.monotonic() + 60
        while cancel.presses() < count and time.monotonic() < deadline:
            threading.Event().wait(0.01)
        threading.Event().wait(0.05)
    threading.Event().wait()


def stage(case: str, plain: Any) -> Any:
    def concepts(*a: Any, **k: Any) -> Any:
        if case == "released":
            with cancel.children.starting("worker", "unreleased") as slot:
                slot.adopt(subprocess.Popen([sys.executable, "-c", SLEEPER]))
        elif case == "abandoned":
            teardown._ABANDONED.append(teardown.Abandoned("test", "op", 0, 0.0, 0.0))  # a value-only row
        elif case == "forced":
            sys.stdout.write("BUFFERED-BEFORE-FORCED\n")  # no flush: this sits in the block buffer
            forced_presses()
        return plain.concepts(*a, **k)

    return concepts


if __name__ == "__main__":
    case, root, profile = sys.argv[1:4]
    plain = make_runners(Calls())

    def runners() -> Any:
        if case == "crash":  # an exception that no stage catches: the command body itself ends with an error
            sys.stdout.write("BUFFERED-BEFORE-CRASH\n")  # no flush: this sits in the block buffer
            raise RuntimeError("fixture crash")
        return make_runners(Calls(), concepts=stage(case, plain))

    main_mod.default_runners = runners
    sys.argv = ["curate", "score", "--profile", profile, "--project-root", root, "--run-id", "r1"]
    main_mod.entry()
