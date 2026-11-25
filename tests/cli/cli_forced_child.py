"""Child process of tests/cli/test_curate_cancel.py (T-030 extra round 2): the real hard entry `curation.cli.entry`
with LABELLED STAGE DOUBLES. The S3 double delivers three handled SIGINTs (the first two acknowledged) and never
returns, so the process can only end through the forced exit.

argv: <case> <project root> <profile>. Cases: `before` (a shard writer is open, its state not published), `after`
(the shard committed), `held` (a registered sibling child and a child start that never reaches its adoption)."""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import curation.cli  # noqa: F401  (loads `curation.cli.main`, the module; the package exports the function `main`)
from cli_doubles import Calls, make_runners
from curation import cancel
from curation.gpu_pass.channel import ResultChannel
from curation.storage import Storage, shard_id_for

STAGE, FILE, DATA = "t030_forced", "payload.bin", b"forced exit evidence\n"
STAGE_HASH, DIGEST = hashlib.sha256(b"stage").hexdigest(), hashlib.sha256(b"input").hexdigest()
SLEEPER = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(600)"
main_mod: Any = sys.modules["curation.cli.main"]


def say(text: str) -> None:
    print(text, flush=True)


def until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 60
    while not done():
        if time.monotonic() > deadline:
            say("TIMEOUT")
            os._exit(9)
        threading.Event().wait(0.01)


def press_three_times_and_never_return() -> None:
    for count in (1, 2):
        signal.raise_signal(signal.SIGINT)
        until(lambda n=count: cancel.presses() >= n and cancel.acted() >= n)  # type: ignore[misc]
    say("THIRD")
    signal.raise_signal(signal.SIGINT)
    threading.Event().wait()


def sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", SLEEPER])


def received_exit(index: int) -> None:
    class Integer(int):
        pass

    class Hostile:
        def __str__(self) -> str:
            raise AssertionError("foreign payload formatting")

    class RawExit:
        def get_nowait(self) -> Any:
            payloads = [None, 0, 7, False, True, Integer(7), "fixture exit diagnostic", Hostile()]
            raise SystemExit(payloads[index])

    from curation.gpu_pass.bounds import WorkerBounds

    channel = ResultChannel(RawExit(), WorkerBounds(5, 5, 5, 5))  # test-only bounds
    try:
        channel.drain(time.monotonic() + 5)
    finally:
        channel.retire()


def held_in_the_gpu_settle_window() -> None:
    """T-GPUSTART test 6b: two presses, then the body waits in the window a GPU worker settle has after a recorded
    stop (stop + teardown, then `worker_exit_timeout_s` of 30 s, test-only bounds); the third press must force the
    exit at `cancel.forced_deadline()`, never after the GPU window. `SETTLE ENDED` is never printed."""
    from curation.gpu_pass.bounds import WorkerBounds

    for count in (1, 2):
        signal.raise_signal(signal.SIGINT)
        until(lambda n=count: cancel.presses() >= n and cancel.acted() >= n)  # type: ignore[misc]
    bounds = WorkerBounds(30, 30, 30, cancel.forced_deadline() - (cancel.first_stop() or time.monotonic()))
    deadline = bounds.graceful_cutoff(time.monotonic()) + bounds.exit_s
    say(f"SETTLE WINDOW {deadline - time.monotonic():.1f}")
    signal.raise_signal(signal.SIGINT)
    with cancel.publications:
        while cancel.wait_due(cancel.publications, deadline):
            pass
    say("SETTLE ENDED")


def stage(case: str, plain: Any) -> Callable[..., Any]:
    def concepts(*a: Any, **k: Any) -> Any:
        store = next(x for x in (*a, *k.values()) if isinstance(x, Storage))
        shard = shard_id_for(STAGE, "all")
        if case == "gpu-settle":
            held_in_the_gpu_settle_window()
        if case.startswith("status-"):
            received_exit(int(case.removeprefix("status-")))
        if case == "held-stderr":

            class BlockedStderr:
                def write(self, text: str) -> int:
                    say("STDERR BLOCKED")
                    threading.Event().wait()
                    return len(text)

                def flush(self) -> None:
                    pass

            sys.stderr = BlockedStderr()
            with cancel.children.starting("worker", "unpublished"):
                press_three_times_and_never_return()
        if case == "before":
            writer = store.shard_writer(STAGE, shard, STAGE_HASH, DIGEST)
            writer.__enter__()
            writer.write_bytes(FILE, DATA)  # written, the state key not published: invisible to a resume
        elif case == "after":
            with store.shard_writer(STAGE, shard, STAGE_HASH, DIGEST) as done:
                done.write_bytes(FILE, DATA)
        else:
            with cancel.children.starting("worker", "sibling") as slot:
                sibling = sleeper()
                slot.adopt(sibling)
            say(f"PID sibling {sibling.pid}")
            with cancel.children.starting("worker", "held"):
                held = sleeper()  # the start created a child; the caller never reaches its adoption
                say(f"PID held {held.pid}")
                press_three_times_and_never_return()
        press_three_times_and_never_return()
        return plain.concepts(*a, **k)

    return concepts


def exit_after_a_late_press(code: int) -> None:
    """J1, the final forced boundary: one more delivery just before `os._exit`. The recorder must still be the
    installed handler, so nothing is raised and the promised exit code stands."""
    signal.raise_signal(signal.SIGINT)
    handler = getattr(signal.getsignal(signal.SIGINT), "__name__", "?")
    say(f"LATE handler={handler} presses={cancel.presses()} late={cancel.late_presses()}")
    os._exit(code)


if __name__ == "__main__":
    case, root, profile = sys.argv[1:4]
    plain = make_runners(Calls())
    runners = make_runners(Calls(), concepts=stage(case, plain))
    main_mod.default_runners = lambda: runners
    main_mod._exit = exit_after_a_late_press
    sys.argv = ["curate", "score", "--profile", profile, "--project-root", root, "--run-id", "r1"]
    main_mod.entry()
