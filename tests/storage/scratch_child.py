"""Child process of the shared-scratch test: leases one entry; the fill callback logs its call to a file.

Usage: scratch_child.py <scratch dir> <log file> <payload file>. Prints the byte count it read.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import scratch_settings


def main() -> None:
    scratch_dir, log, payload = (Path(a) for a in sys.argv[1:4])
    data = payload.read_bytes()
    cache = ScratchCache(scratch_dir, scratch_settings(), Counters())

    def fill(part: Path) -> None:
        with open(log, "a", encoding="utf-8") as f:
            f.write("fill\n")
        time.sleep(0.4)  # long enough for the other processes to queue behind the claim
        part.write_bytes(data)

    with cache.lease("shared-entry", len(data), fill) as lease:
        print(len(lease.file.read()))


if __name__ == "__main__":
    main()
