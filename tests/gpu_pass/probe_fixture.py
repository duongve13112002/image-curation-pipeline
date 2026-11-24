"""Launch the real CPU probe fixture as the recorded process in the project venv."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

import pytest


@pytest.fixture
def direct_probe_interpreter(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform != "win32":
        return
    initialize = subprocess.Popen.__init__

    def start(proc: subprocess.Popen[Any], argv: Any, *args: Any, **kwargs: Any) -> None:
        if isinstance(argv, list) and argv[0] == sys.executable:
            argv = [getattr(sys, "_base_executable", sys.executable), *argv[1:]]
            kwargs["env"] = {**os.environ, **kwargs.get("env", {}), "__PYVENV_LAUNCHER__": sys.executable}
        initialize(proc, argv, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", start)


def refuse_custody_kill(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    """TEST FAULT INJECTION on the Linux arm of the custody kill. `cancel.Child._signal` kills a captured
    `Popen` with `signal.pidfd_send_signal` on Linux and with `handle.kill()` elsewhere (T-CIFIX6 F1-F3), so a
    fault on `Popen.kill` alone never reaches Linux. A test that refuses the kill pairs its `kill` fault with this
    call. The stdlib POSIX `Popen.kill` uses `os.kill`, so a test's own cleanup kill is unaffected. Only CI proves
    this arm: there is no pidfd on win32, where the call does nothing."""
    if sys.platform != "linux":
        return
    import signal

    def refused(*args: Any, **kwargs: Any) -> None:
        raise error

    monkeypatch.setattr(signal, "pidfd_send_signal", refused)
