"""A move-mode apply killed midway (by PID, from the parent) resumes without duplicating or losing a file (T-013b done
check). The child is `kill_child.py`; it runs the real apply with slowed operations."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from apply_helpers import apply_values, make_world, snapshot
from test_apply_run import _expected_out, _expected_quarantine

from curation.apply import ApplySettings, run_apply
from curation.apply.journal import SEGMENTS

_HERE = Path(__file__).resolve().parent
_SRC = _HERE.parents[1] / "src"
WAIT_S = 120  # test-only bound on the child reaching the kill point


def _progress(path: Path) -> int:
    return len(path.read_text("utf-8").split()) if path.exists() else 0


def test_a_run_killed_midway_resumes_without_duplicating_or_losing_a_file(root: Path) -> None:
    w = make_world(root)
    values = apply_values(root, **{"apply.mode": "move", "apply.chunk_ops": 1, "apply.workers": 1})
    cfg, progress = root / "values.json", root / "progress.txt"
    cfg.write_text(json.dumps(values), "utf-8")
    env = dict(os.environ, PYTHONPATH=str(_SRC), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    cmd = [
        sys.executable,
        "-X",
        "faulthandler",
        "-B",
        str(_HERE / "kill_child.py"),
        str(root),
        str(progress),
        str(cfg),
    ]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + WAIT_S
        while _progress(progress) < 4 and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        alive = proc.poll() is None
        proc.kill()  # by the PID of the process this test started
    finally:
        if proc.poll() is None:
            proc.kill()
        _, err = proc.communicate(timeout=60)
    assert alive, err.decode("utf-8", "replace")[-2000:]
    killed_after = _progress(progress)
    assert 4 <= killed_after < 9
    settings = ApplySettings.from_values(values, project_root=root)
    result = run_apply(w.store, settings, execute=True)
    segments = len(list((result.directory / SEGMENTS).iterdir()))
    assert result.counts["done_earlier"] >= killed_after - 1  # the operation in its pause had no segment yet
    assert result.counts["done_earlier"] + result.counts["done"] == 9 and not result.problems, result.text()
    assert segments >= 9 - result.counts["done_earlier"]
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)
    assert {p.name for p in (root / "in").rglob("*") if p.is_file()} == {"info.txt"}
    assert not list(root.rglob("*.part"))
