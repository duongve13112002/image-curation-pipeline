"""F4 (T-007a round 1): the OpenCV pixel guard is never silently absent. OpenCV reads its limit once, at `import cv2`, so
every case here runs in a FRESH interpreter (the test process has OpenCV loaded by conftest). Platform and Python
independent: the behaviour is Python import order plus `multiprocessing` spawn, which Linux and Windows share (Linux
uses `spawn` here by explicit context, and Python 3.11 re-imports `__main__` in a spawned child the same way)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = str(HERE.parents[1] / "src")


def fresh(code: str, *args: str, timeout: float = 240) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "PYTHONPATH": SRC},
    )


GUARD_CASES = """
import json, os, sys
from curation.decode.opencv_guard import OpenCVLimitError, load_opencv

mode = sys.argv[1]
if mode == "foreign":
    import cv2  # someone else imports OpenCV first, with no limit set
out = {}

def attempt(label, limit, enforce):
    try:
        load_opencv(limit, enforce=enforce)
        out[label] = "ok"
    except OpenCVLimitError as exc:
        out[label] = str(exc)

if mode == "foreign":
    attempt("enforced", 1000, True)
    attempt("not_enforced", 1000, False)
else:
    attempt("first", 1000, True)
    attempt("same", 1000, True)
    attempt("other_limit", 2000, True)
    attempt("other_limit_not_enforced", 2000, False)
    import cv2, numpy as np
    out["env"] = os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"]
    try:
        cv2.imdecode(np.frombuffer(cv2.imencode(".bmp", np.zeros((100, 100, 3), np.uint8))[1].tobytes(), np.uint8), -1)
        out["guard"] = "absent"
    except cv2.error:
        out["guard"] = "in force"
print(json.dumps(out))
"""


def guard_cases(mode: str) -> dict[str, str]:
    done = fresh(GUARD_CASES, mode)
    assert done.returncode == 0, done.stderr[-800:]
    parsed: dict[str, str] = json.loads(done.stdout)
    return parsed


def test_opencv_loaded_earlier_without_the_limit_is_refused_when_the_limit_is_required() -> None:
    out = guard_cases("foreign")
    assert "imported before the decode pass could set the limit" in out["enforced"]
    assert "OPENCV_IO_MAX_IMAGE_PIXELS" in out["enforced"] and "1000" in out["enforced"]
    assert out["not_enforced"] == "ok"  # the parent's availability check and version read are never refused


def test_the_first_import_sets_the_limit_and_a_different_limit_later_is_refused() -> None:
    out = guard_cases("own")
    assert out["first"] == "ok" and out["same"] == "ok"
    assert "was imported with the limit 1000, not 2000" in out["other_limit"]
    assert out["other_limit_not_enforced"] == "ok"
    # the limit really took effect: a 10000-pixel image is refused under the limit 1000
    assert out["env"] == "1000" and out["guard"] == "in force"


def test_configure_process_refuses_when_opencv_was_already_loaded_in_the_process() -> None:
    """The in-process path (the labelled `InlinePool` double): the reviewer's reproduction without a worker."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(HERE)!r})\n"
        "import cv2\n"
        "import stage_helpers as h\n"
        "from pathlib import Path\n"
        "from curation.decode import analyse\n"
        "from curation.decode.opencv_guard import OpenCVLimitError\n"
        "settings = h.settings_of(h.profile_values(Path('r'), Path('i')))\n"
        "try:\n"
        "    analyse.configure_process(settings)\n"
        "    print('no refusal')\n"
        "except OpenCVLimitError as exc:\n"
        "    print('refused')\n"
    )
    done = fresh(code)
    assert done.returncode == 0, done.stderr[-800:]
    assert done.stdout.strip() == "refused"


def run_launcher(root: Path, inp: Path, when: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "faulthandler", str(HERE / "cv2_main_child.py"), str(root), str(inp), when],
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ, "PYTHONPATH": SRC},
    )


def test_a_spawned_worker_whose_launcher_imported_opencv_refuses_and_the_pool_names_the_cause(
    root: Path, inp: Path
) -> None:
    """The reviewer's F4 reproduction: a script that imports `cv2` at module top level. Spawn re-imports that script in
    every worker, so the worker finds OpenCV loaded without the guard. It must not run unguarded: the workers refuse,
    and the `PoolError` the parent raises carries the worker's cause."""
    done = run_launcher(root, inp, "early")
    assert done.returncode == 0, done.stderr[-800:]
    line = done.stdout.strip().splitlines()[-1]
    assert line.startswith("refused decode workers cannot start")
    assert (
        "OpenCVLimitError" in line
        and "OPENCV_IO_MAX_IMAGE_PIXELS" in line
        and "failed while starting" in line
    )


def test_a_spawned_worker_of_a_clean_launcher_still_starts_and_decodes(root: Path, inp: Path) -> None:
    """The control of the test above: no early import, same pool, same file: the worker starts, the guard is set by its
    own import, and the junk bytes reach the OpenCV fallback and come back `non_image`."""
    done = run_launcher(root, inp, "late")
    assert done.returncode == 0, done.stderr[-800:]
    assert done.stdout.strip().splitlines()[-1] == "ok non_image"
