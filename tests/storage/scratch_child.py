"""Child process of the shared-scratch test: leases one entry; the fill callback logs its call to a file.

Usage: scratch_child.py <scratch dir> <log file> <payload file> [fill seconds [claim_stale_s [claim_poll_s]]].
Prints the byte count it read.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache, mark_progress
from storage_helpers import scratch_settings


def main() -> None:
    scratch_dir, log, payload = (Path(a) for a in sys.argv[1:4])
    data = payload.read_bytes()
    fill_seconds = float(sys.argv[4]) if len(sys.argv) > 4 else 0.4
    stale = float(sys.argv[5]) if len(sys.argv) > 5 else 5
    poll = float(sys.argv[6]) if len(sys.argv) > 6 else 1
    cache = ScratchCache(scratch_dir, scratch_settings(claim_stale_s=stale, claim_poll_s=poll), Counters())

    def fill(part: Path) -> None:
        with open(log, "a", encoding="utf-8") as f:
            f.write("fill\n")
        end = time.time() + fill_seconds  # long enough for the other processes to queue behind the claim
        while time.time() < end:
            time.sleep(0.05)
            mark_progress(part)  # a slow fill that progresses keeps its claim
        part.write_bytes(data)

    with cache.lease("shared-entry", len(data), fill) as lease:
        print(len(lease.file.read()))


if __name__ == "__main__":
    main()
