"""A real process killed at every step of a commit (posix backend; the object backend is covered in-process).

The child calls `os._exit(9)` at the chosen step, so no `finally`, no `atexit` and no cleanup runs, exactly like
a killed pod. The parent then reads the shard with a fresh `Storage`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from curation.storage import Storage, shard_id_for
from storage_helpers import files_v, settings_of


def contents(store: Storage, state: Any) -> dict[str, bytes]:
    prefix = f"{state.attempt_id}/"
    return {e.key.split(prefix, 1)[1]: store.read_listed(state, e.key) for e in state.files}


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_killed_process_leaves_the_whole_previous_or_the_whole_new_result(
    root: Path, posix_values: dict[str, Any], when: str
) -> None:
    values_file = root / "settings.json"
    values_file.write_text(json.dumps(posix_values), encoding="utf-8")
    child = Path(__file__).with_name("crash_child.py")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parents[2] / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    shard = shard_id_for("process-kill", when)
    steps = len(files_v("new")) + 1  # data files, then the state file
    for step in range(steps):
        store = Storage.open(settings_of(posix_values), root, "run-parent", sleep=lambda s: None)
        try:
            with store.shard_writer("s1", shard, "hash-old", "digest-1") as old:
                for name, data in files_v("old").items():
                    old.write_bytes(name, data)
            done = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "faulthandler",
                    "-B",
                    str(child),
                    str(values_file),
                    str(root),
                    str(step),
                    when,
                    shard,
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            assert done.returncode == 9, (step, when, done.stdout, done.stderr)
            state = store.read_state("s1", shard)
            assert state is not None
            seen = contents(store, state)
            assert seen in (files_v("old"), files_v("new")), (
                f"mixed result after a kill at step {step} ({when})"
            )
            assert store.verify_shard(state).ok
            expected_new = when == "after" and step == steps - 1
            assert (seen == files_v("new")) is expected_new
            verdict = store.resume_check("s1", shard, "hash-new", "digest-1")
            assert verdict.done is expected_new
        finally:
            store.close()
