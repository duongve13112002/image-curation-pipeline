"""Run one test command inside a machine-wide test slot (user decision 197).

Usage: python -B test_slot.py -- <command> [args...]
At most N test commands run at once, N read from .tmp/pm-state/test-slots/max
(4 normally, 2 while a GPU job runs). The command waits for a free slot, runs,
and its exit code is returned. A slot whose owner process is gone is reclaimed.

A bare command name (`python`, `pytest`, `ruff`) is looked up first in the directory of the interpreter that runs
this script (a virtual environment's `Scripts`/`bin`, never resolved through its link), then on PATH, and that
directory leads PATH for the child too: `<venv python> test_slot.py -- python -m pytest` runs the venv, not the
first `python` on PATH (T-TOOL-4 C3). A command that names a path is used as given.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLOTS = ROOT / ".tmp" / "pm-state" / "test-slots"
POLL_SECONDS = 15.0
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")


def _limit() -> int:
    try:
        value = int((SLOTS / "max").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 2  # Unknown state: assume the stricter GPU-time limit.
    return value if 1 <= value <= 8 else 2


def _alive(pid: int) -> bool:
    if NATIVE_WINDOWS:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _acquire() -> Path:
    SLOTS.mkdir(parents=True, exist_ok=True)
    announced = False
    while True:
        for index in range(_limit()):
            slot = SLOTS / f"slot-{index}.lock"
            try:
                fd = os.open(slot, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    owner = int(slot.read_text(encoding="ascii").split()[0])
                except (OSError, ValueError, IndexError):
                    continue
                if not _alive(owner):
                    slot.unlink(missing_ok=True)
                continue
            with os.fdopen(fd, "w", encoding="ascii") as handle:
                handle.write(f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')} {os.getcwd()}\n")
            return slot
        if not announced:
            print(f"test_slot: waiting for one of {_limit()} test slots", flush=True)
            announced = True
        time.sleep(POLL_SECONDS)


def _prepare(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """The command with a bare first name resolved against this interpreter's directory, and the child's environment."""
    own = os.path.dirname(sys.executable)
    path = own + os.pathsep + os.environ.get("PATH", "")
    env = {**os.environ, "PATH": path}
    first = command[0]
    if os.sep in first or (os.altsep is not None and os.altsep in first):
        return command, env
    found = shutil.which(first, path=path)
    return ([found, *command[1:]] if found else command), env


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") == len(argv) - 1:
        print("usage: test_slot.py -- <command> [args...]", file=sys.stderr)
        return 2
    command, env = _prepare(argv[argv.index("--") + 1 :])
    slot = _acquire()
    try:
        return subprocess.call(command, env=env)
    except OSError as exc:  # no such program: say so and give the slot back (shell convention 127)
        print(f"test_slot: cannot run {command[0]!r}: {exc}", file=sys.stderr)
        return 127
    finally:
        slot.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
