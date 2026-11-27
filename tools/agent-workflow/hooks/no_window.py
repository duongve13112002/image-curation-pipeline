"""Shared `creationflags` for every process the agent tooling starts (decision 562).

On Windows a console child of a process that has no console gets a new, visible console window; tool launches run
from console-less parents (worker CLIs, hooks, the supervisor), so each one passes `CREATE_NO_WINDOW`: the child gets
a hidden console that its own console children (cmd, node, hooks, git) inherit. Elsewhere the value is 0, because a
POSIX `Popen` refuses any non-zero `creationflags` with `ValueError`.

Loaded by file path (callers run as `python -B -I`, without the script directory on `sys.path`). Standard library only.
"""

from __future__ import annotations

import sys

# protocol-bound: Win32 process-creation flag values (equal to subprocess.CREATE_NO_WINDOW and friends on Windows,
# which POSIX builds do not define).
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_CONSOLE = 0x00000010
# safety-bound: either flag shows or breaks a console (README: a detached child fails with 0xc0000142 in the sandboxed
# job and shows a popup); CREATE_NO_WINDOW is ignored when either is set.
FORBIDDEN = DETACHED_PROCESS | CREATE_NEW_CONSOLE


def creationflags(extra: int = 0, platform: str | None = None) -> int:
    """`creationflags` for a console child without a visible window: `extra | CREATE_NO_WINDOW` on win32, `extra`
    elsewhere. `extra` keeps a launch's own flags (for example a new process group); `platform` defaults to
    `sys.platform`. A forbidden or negative flag is refused with `ValueError`."""
    if not isinstance(extra, int) or isinstance(extra, bool) or extra < 0:
        raise ValueError(f"creationflags extra must be a non-negative int, got {extra!r}")
    if extra & FORBIDDEN:
        raise ValueError(
            f"creationflags extra {extra:#x} sets DETACHED_PROCESS or CREATE_NEW_CONSOLE (forbidden)"
        )
    target = sys.platform if platform is None else platform
    return extra | CREATE_NO_WINDOW if target == "win32" else extra
