"""Child process of the spare-drop race test (AF24-N1): drops `.spare` files in a tight loop, as a peer short of room.

Usage: spare_drop_child.py <scratch dir> <limit bytes> <ready file> <stop file>.
Creates the ready file once it runs, drops spares until the stop file exists (at most 120 s), then prints the
number of spares it dropped.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import scratch_settings

GIB = 2**30


def main() -> None:
    scratch_dir, limit, ready, stop = sys.argv[1:5]
    cache = ScratchCache(Path(scratch_dir), scratch_settings(max_gb=int(limit) / GIB), Counters())
    Path(ready).write_text("ready")
    deadline = time.time() + 120
    while not Path(stop).exists() and time.time() < deadline:
        cache._drop_spare()
    print(cache.counters.snapshot().get("scratch.spare_dropped", 0))


if __name__ == "__main__":
    main()
