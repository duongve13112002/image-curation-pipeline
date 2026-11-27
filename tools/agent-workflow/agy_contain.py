"""Command-scoped containment for an agy builder's `run_command` (T-AGYBUILD2 F2 option (1), decision 559).

Usage (rendered by the host as the head of every file-editing role's prefix; agy's terminal starts it):
    <venv python> -B -I <root>/tools/agent-workflow/agy_contain.py -- <command> [args...]

The command runs through `agy_backend.run_contained`: on Windows it is created suspended inside its own
KILL_ON_JOB_CLOSE Job Object (nested in the turn's Job), and the Job is terminated and its drain verified when the
command returns, so no child it started (detached, new process group) outlives the command and races agy's file
tools (the F2 race: a child swapping a checked folder for a junction before `write_file`). POSIX: a new session whose
group is killed at command end; state `unverified` (a `setsid` escapee is unseen). One stderr line reports the state.
A drain that cannot be verified, or a Job that cannot be set up, exits CONTAIN_FAILED_RC; the member left is still in
the turn's Job, so the host fails the turn on its containment state. The wrapper writes no file: its output is the
command's own, passed through on the inherited standard handles. Its time bound is the turn's (agy's command timeout
and the turn Job), so it sets none itself.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
# protocol-bound: this wrapper's own failure code (a drain or setup it cannot verify); usage errors exit 2
CONTAIN_FAILED_RC = 97
# protocol-bound: the stderr line the live case G-detached-child reads
REPORT = "agy_contain: containment={state}"


def backend() -> Any:
    """`agy_backend` beside this script (`-I` drops the script folder from `sys.path`)."""
    module = sys.modules.get("agy_backend")
    if module is None:
        spec = importlib.util.spec_from_file_location("agy_backend", HERE / "agy_backend.py")
        if spec is None or spec.loader is None:
            raise OSError("cannot load agy_backend.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["agy_backend"] = module
        spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "--" or len(argv) < 2:
        print("usage: agy_contain.py -- <command> [args...]", file=sys.stderr)
        return 2
    try:
        ab = backend()
        # stdout and stderr are the inherited descriptors (agy's pipes), never a file of this wrapper
        rc, _timed_out, state = ab.run_contained(
            argv[1:], dict(os.environ), Path.cwd(), None, 1, 2, subprocess.DEVNULL
        )
    except (OSError, ValueError) as exc:  # no Job, no process: the command did not run contained
        print(REPORT.format(state="setup_failed") + f" ({type(exc).__name__})", file=sys.stderr)
        return CONTAIN_FAILED_RC
    print(REPORT.format(state=state), file=sys.stderr, flush=True)
    if state == ab.DRAIN_STATE:
        return CONTAIN_FAILED_RC
    return int(rc)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
