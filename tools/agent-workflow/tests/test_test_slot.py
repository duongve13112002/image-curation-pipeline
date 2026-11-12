"""test_slot.py (T-TOOL-4 C3): which program a bare command name starts, and the slot lifecycle around it."""

from __future__ import annotations

import importlib.util
import os
import stat
import sys
from pathlib import Path
from types import ModuleType

import pytest

TOOLS = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_slot_t", TOOLS / "test_slot.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ts = load()


def make_tool(folder: Path, name: str, says: str) -> Path:
    """An executable `name` that prints `says` (a .cmd on Windows, a shell script elsewhere): a labelled double."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = folder / f"{name}.cmd"
        path.write_text(f"@echo {says}\r\n", encoding="ascii")
    else:
        path = folder / name
        path.write_text(f"#!/bin/sh\necho {says}\n", encoding="ascii")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Two directories holding a `probe-tool`: the one beside the running interpreter and the one first on PATH."""
    own, other = tmp_path / "venv-bin", tmp_path / "system-bin"
    make_tool(own, "probe-tool", "own")
    make_tool(other, "probe-tool", "other")
    monkeypatch.setattr(ts, "SLOTS", tmp_path / "slots")
    monkeypatch.setattr(sys, "executable", str(own / "python"))
    monkeypatch.setenv("PATH", str(other) + os.pathsep + os.environ.get("PATH", ""))
    return {"own": own, "other": other, "slots": tmp_path / "slots"}


def test_a_bare_name_runs_the_program_beside_the_interpreter_not_the_first_on_path(
    world: dict[str, Path], capfd: pytest.CaptureFixture[str]
) -> None:
    assert ts.main(["--", "probe-tool"]) == 0
    assert capfd.readouterr().out.strip() == "own"


def test_a_name_with_a_directory_is_used_as_given(
    world: dict[str, Path], capfd: pytest.CaptureFixture[str]
) -> None:
    other = next(world["other"].glob("probe-tool*"))
    assert ts.main(["--", str(other)]) == 0
    assert capfd.readouterr().out.strip() == "other"


def test_the_interpreter_directory_leads_the_childs_path(world: dict[str, Path]) -> None:
    command, env = ts._prepare(["probe-tool", "x"])
    assert env["PATH"].split(os.pathsep)[0] == str(world["own"])
    assert Path(command[0]).parent == world["own"] and command[1:] == ["x"]


def test_a_name_found_nowhere_is_left_to_the_system_and_reported(
    world: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert ts.main(["--", "no-such-program-xyz"]) == 127
    assert "cannot run" in capsys.readouterr().err
    assert list(world["slots"].glob("slot-*.lock")) == []  # the slot was given back


def test_the_slot_is_released_after_a_normal_run(world: dict[str, Path]) -> None:
    assert ts.main(["--", "probe-tool"]) == 0
    assert list(world["slots"].glob("slot-*.lock")) == []


def _real_python() -> str:
    """A working interpreter path: the test process was started by one before `sys.executable` was patched."""
    return str(Path(sys.base_prefix) / ("python.exe" if os.name == "nt" else "bin/python3"))


def test_the_exit_code_of_the_command_is_returned(world: dict[str, Path]) -> None:
    assert ts.main(["--", _real_python(), "-c", "import sys; sys.exit(7)"]) == 7


def test_usage_error_without_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert ts.main([]) == 2 and ts.main(["--"]) == 2
