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
