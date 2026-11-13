"""The call log of the CLI double (T-CIFIX-39). CI run 43332658057: two calls that started together appended to one file and one
line was lost on Windows (the append seeks to the end and writes in two steps), so a concurrency test saw one provider only."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from cli_double import record, recorded

HERE = Path(__file__).parent
# a writer that waits for a shared start time (so several begin within microseconds), then records one line
WRITER = (
    "import sys, time\n"
    f"sys.path.insert(0, {str(HERE)!r})\n"
    "from pathlib import Path\n"
    "from cli_double import record\n"
    "while time.time() < float(sys.argv[2]):\n"
    "    pass\n"
    "record(Path(sys.argv[1]), sys.argv[3])\n"
)


def test_lines_recorded_by_calls_that_start_together_are_all_kept(tmp_path: Path) -> None:
    for round_number in range(8):
        log = tmp_path / f"r{round_number}.log"
        start = time.time() + 1.0
        names = ["A 1", "B 2", "C 3"]
        procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(log), str(start), n]) for n in names]
        assert [p.wait(timeout=60) for p in procs] == [0, 0, 0]
        assert sorted(recorded(log)) == names  # none overwritten


def test_a_log_that_was_never_written_is_empty_and_lines_keep_their_order(tmp_path: Path) -> None:
    log = tmp_path / "c.log"
    assert recorded(log) == []
    for line in ("A 1", "B 2", "A 3"):
        record(log, line)
    assert recorded(log) == ["A 1", "B 2", "A 3"]
