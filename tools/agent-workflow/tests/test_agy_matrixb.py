"""T-AGYMATRIX Matrix B fix (tasks/active/T-AGYMATRIX.md "Matrix B fix"): the containment verdict after a normal
child exit waits CHILD_EXIT_GRACE_SECONDS for the Job to empty (measured: a console host left the Job 10.5-21.4 ms
after the child, runs/matrix/basis/B-startup-probe-20261128T114043Z.json), and the Codex startup check reports a
contained runner's state instead of a read-grant guess. Stub Jobs are labelled test doubles; the run_contained case
starts one real tiny child.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


L1 = _load("t_agy_live1_mxb", HERE / "test_agy_live1.py")
TB = L1.TB
ab = TB.ab


def emptying_after(seconds: float, then: Any = None) -> Any:
    """TEST DOUBLE of `_win_active`: one member until `seconds` after the first query, then `then` (the real
    query) or 0."""
    start: list[float] = []

    def active(k32: Any, job: Any) -> int:
        start.append(time.monotonic()) if not start else None
        if time.monotonic() - start[0] < seconds:
            return 1
        return int(then(k32, job)) if then is not None else 0

    return active


def test_a_job_that_empties_after_20_ms_is_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ab, "_win_active", emptying_after(0.02))
    assert ab._win_settled(None, None) is True


def test_a_job_that_never_empties_is_not_settled_after_the_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ab, "_win_active", lambda *_a: 1)
    began = time.monotonic()
    assert ab._win_settled(None, None) is False
    assert time.monotonic() - began >= ab.CHILD_EXIT_GRACE_SECONDS


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Objects")
def test_a_member_leaving_20_ms_after_the_child_is_job_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The measured race through the real `run_contained`: the first queries after the child's exit see one
    member for 20 ms, then the real Job (empty)."""
    real = ab._win_active
    calls: list[int] = []

    def racing(k32: Any, job: Any) -> int:
        calls.append(1)
        return int(stub(k32, job))

    stub = emptying_after(0.02, then=real)
    monkeypatch.setattr(ab, "_win_active", racing)
    rc, timed_out, state = ab.run_contained(
        [sys.executable, "-B", "-I", "-c", ""], L1.child_env(), tmp_path, 60,
        subprocess.DEVNULL, subprocess.DEVNULL,
    )  # fmt: skip
    assert (rc, timed_out, state) == (0, False, "job_empty") and len(calls) > 1


def test_the_startup_check_reports_the_contained_state_not_a_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)

    def probe(argv: list[str], **_: Any) -> Any:
        """TEST DOUBLE of the contained startup probe: its Job kept a member after the grace."""
        raise ab.contained_error("startup probe containment survivors_killed", "survivors_killed")

    monkeypatch.setattr(ab, "SANDBOX_RUNNER", probe)
    assert b.turn() != 0
    assert "containment survivors_killed" in b.problems()
    assert "read-only grant" not in b.problems()
