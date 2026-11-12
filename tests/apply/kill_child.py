"""TEST-ONLY child process of `test_apply_kill.py`: runs one `run_apply(execute=True)` whose operations are slowed by a
labelled wrapper (each records its op id in a progress file, then sleeps), so the parent can kill this process by PID
in the middle of the plan, between an operation and its journal segment.

Usage: python -X faulthandler -B kill_child.py <project root> <progress file> <values json>
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _sub in ("stages", "decision", "export", "apply"):
    sys.path.insert(0, str(_HERE.parent / _sub))

from curation.apply import ApplySettings, run_apply  # noqa: E402
from curation.apply import execute as ex  # noqa: E402
from stage_helpers import open_store  # noqa: E402

PAUSE_S = 0.3  # test-only: long enough for the parent to kill between operations


def main() -> None:
    root, progress, values_file = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    settings = ApplySettings.from_values(json.loads(values_file.read_text("utf-8")), project_root=root)
    real = ex._do_op

    def slowed(op, attempt, s):  # type: ignore[no-untyped-def]  # TEST DOUBLE wrapper around the real operation
        rec = real(op, attempt, s)
        with open(progress, "a", encoding="utf-8") as fh:
            fh.write(op.op_id + "\n")
        time.sleep(PAUSE_S)
        return rec

    ex._do_op = slowed  # type: ignore[assignment]
    run_apply(open_store(root), settings, execute=True)


if __name__ == "__main__":
    main()
