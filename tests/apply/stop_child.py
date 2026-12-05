"""TEST-ONLY child process of `test_apply_stop.py` (T-APPLYSTOP): runs `run_apply(execute=True)` or
`run_undo(execute=True)` inside a stop scope with a labelled slow fake copier. The fake writes half of the bytes into
the attempt's temporary file, records a progress line, requests a stop and then hangs, so the teardown budget expires
with a chunk mid-copy and the process must end itself (the driver's hard exit) while the journal lock is still held.

Fix round 1 modes: `run-report-raises` / `run-report-hangs` make the cutoff's stop report raise (ENOSPC) or stall
(R1-1); should `run_apply` ever return or raise while the copier still writes, the child probes the real journal lock
and exits 98 (lock acquired: released with a live writer) or 97 (still held). `drive <workers>` runs the pool driver
directly with a first chunk that hangs and a chunk reader that requests a stop and then blocks in `next()` (R1-2).

Usage: python -X faulthandler -B stop_child.py <project root> <values json> <progress file> <mode> [plan id|workers]
"""

from __future__ import annotations

import errno
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _sub in ("stages", "decision", "export", "apply"):
    sys.path.insert(0, str(_HERE.parent / _sub))

from curation import cancel  # noqa: E402
from curation.apply import ApplySettings, fsops, run_apply, run_undo  # noqa: E402
from curation.apply import execute as ex  # noqa: E402
from curation.apply.drive import TEARDOWN_CUTOFF, run_chunks  # noqa: E402
from curation.apply.errors import ApplyLocked  # noqa: E402
from curation.apply.lock import journal_lock  # noqa: E402
from stage_helpers import open_store  # noqa: E402

HANG_S = 120  # test-only: far beyond the child's teardown budget; the parent's own timeout bounds a failure
LOCK_RELEASED_EXIT, LOCK_HELD_EXIT = 98, 97  # test-only: what the lock probe saw after an escaped exception


def _drive(progress: Path, workers: int) -> None:
    """R1-2: chunk 0 hangs in flight; the reader requests a stop when asked for chunk 1 and then blocks. With one
    worker the stop comes from chunk 0 instead (the reader must not even be entered while the pool is full)."""

    def chunks() -> Iterator[int]:
        yield 0
        cancel.request("test: stop while the reader is entered")
        time.sleep(HANG_S)  # TEST DOUBLE: a reader that never yields
        yield 1

    def work(chunk: int) -> int:
        if workers == 1:
            cancel.request("test: stop while chunk 0 is in flight")
        time.sleep(HANG_S)  # TEST DOUBLE: a chunk that never settles
        return chunk

    def on_cutoff(unsettled: list[int], failure: Any) -> None:
        progress.write_text(json.dumps({"unsettled": unsettled}), "utf-8")

    with cancel.scope():
        run_chunks(
            "probe", chunks(), work, lambda i, r: None, workers=workers, teardown_s=0.5, on_cutoff=on_cutoff
        )
    sys.exit(99)


def main() -> None:
    root, values_file, progress = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    command = sys.argv[4]
    if command == "drive":
        _drive(progress, int(sys.argv[5]))
    settings = ApplySettings.from_values(json.loads(values_file.read_text("utf-8")), project_root=root)

    def slow_copy(src: Path, part: Path) -> tuple[str, int]:  # TEST DOUBLE: a copier stuck mid-file
        data = Path(src).read_bytes()
        Path(part).write_bytes(data[: max(1, len(data) // 2)])
        progress.write_text(str(part), "utf-8")
        cancel.request("test: stop during a copy")
        time.sleep(HANG_S)
        raise AssertionError("the teardown cutoff should have ended the process")

    fsops.copy_to_part = slow_copy  # type: ignore[assignment]
    if command == "undo":
        fsops.hard_link = lambda src, dst: "unsupported"  # type: ignore[assignment]  # TEST DOUBLE: force the copy
    if command.startswith("run-report-"):
        real_report = ex._stop_report

        def failing_report(directory: Path, name: str, reason: str, *rest: Any) -> None:
            if reason == TEARDOWN_CUTOFF:  # TEST DOUBLE: the cutoff report cannot be written
                if command == "run-report-hangs":
                    time.sleep(HANG_S)
                raise OSError(errno.ENOSPC, "test: no space left for the stop report")
            real_report(directory, name, reason, *rest)

        ex._stop_report = failing_report  # type: ignore[assignment]
    with cancel.scope():
        try:
            if command == "undo":
                run_undo(settings, sys.argv[5], execute=True)
            else:
                run_apply(open_store(root), settings, execute=True)
        except BaseException:  # the driver let go while the copier still writes: who holds the journal lock?
            try:
                with journal_lock(settings.journal):
                    os._exit(LOCK_RELEASED_EXIT)
            except ApplyLocked:
                os._exit(LOCK_HELD_EXIT)
    sys.exit(99)  # the cutoff must end the process before this line


if __name__ == "__main__":
    main()
