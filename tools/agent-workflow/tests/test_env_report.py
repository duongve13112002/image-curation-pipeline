"""tools/env_report.py (T-TOOL-4 C7): the read-only environment report runs, is bounded and refuses outside paths.

The CI workflow runs the same command as a smoke step (`--skip-gpu`: no GPU query, so it works on runners without
one). The script reads the real machine, so the tests assert shape and refusals, never machine values."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aw_helpers import load_scratch_dirs

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
SCRIPT = REPO / "tools" / "env_report.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("env_report_t", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["env_report_t"] = module
    spec.loader.exec_module(module)
    return module


er = load()


@pytest.fixture(scope="module")
def area() -> Iterator[Path]:
    """A scratch directory inside the repository (the script refuses `--out` outside it)."""
    parent = REPO / ".tmp" / "env-report-tests"
    parent.mkdir(parents=True, exist_ok=True)
    path = load_scratch_dirs().make_scratch_dir(parent, project_root=REPO)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="module")
def smoke(area: Path) -> dict[str, Any]:
    """One real `--skip-gpu` run (the CI smoke command), with every external command it started recorded."""
    started: list[list[str]] = []
    real_run = er.run

    def recording(argv: list[str]) -> Any:
        started.append(list(argv))
        return real_run(argv)

    er.run = recording
    try:
        out = area / "report.md"
        code = er.main(["--skip-gpu", "--out", str(out)])
    finally:
        er.run = real_run
    return {"code": code, "out": out, "started": started}


def test_the_skip_gpu_smoke_run_exits_zero_and_writes_a_report(smoke: dict[str, Any]) -> None:
    assert smoke["code"] == 0
    text = smoke["out"].read_text(encoding="utf-8")
    assert text.startswith("# Environment report")
    assert "Counts: value " in text and "nvidia-smi skipped" in text


def test_skip_gpu_starts_no_gpu_query_and_marks_gpu_items_not_run(smoke: dict[str, Any]) -> None:
    assert not any("nvidia-smi" in " ".join(argv) for argv in smoke["started"])
    assert "`not_run`" in smoke["out"].read_text(encoding="utf-8")


def test_every_item_has_a_status_and_a_reason_or_value(smoke: dict[str, Any]) -> None:
    """An `unknown` or `not_run` item always says why (the script's contract: never an invented value)."""
    text = smoke["out"].read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| ") and "| unknown |" in line]
    assert all("reason:" in row for row in rows)


@pytest.fixture
def small_repo(area: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in repository root (so "outside" is a sibling folder, wherever the test base temp lies) and an empty
    collection (a labelled double: the refusal does not depend on what the machine reports)."""
    root = area / "small-repo"
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(er, "REPO_ROOT", root)
    monkeypatch.setattr(er, "collect", lambda data_root, skip_gpu: [])
    return root


def test_an_out_path_outside_the_repository_is_refused_and_nothing_is_written(
    small_repo: Path, area: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = area / "outside.md"
    assert er.main(["--skip-gpu", "--out", str(outside)]) == 2
    assert "inside the repository" in capsys.readouterr().err
    assert not outside.exists()


def test_a_parent_step_out_of_the_repository_is_refused(
    small_repo: Path, area: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert er.main(["--skip-gpu", "--out", "../escaped.md"]) == 2
    assert not (area / "escaped.md").exists()


def test_an_out_path_inside_the_repository_is_written(small_repo: Path) -> None:
    assert er.main(["--skip-gpu", "--out", "sub/report.md"]) == 0
    assert (small_repo / "sub" / "report.md").is_file()
