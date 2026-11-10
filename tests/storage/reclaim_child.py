"""Child process of the reclaim tests: another process of the node that looks for dead scratch files.

Usage: reclaim_child.py <scratch dir> <claim_stale_s> <clock ahead seconds>.
Its folder clock says it is `ahead` seconds later than the real time (a TEST DOUBLE of an old file: every
file looks that much older to it). Prints `reclaimed=<True|False> staged_left=<count>`.
"""

import sys
import time
from pathlib import Path

from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import scratch_settings

scratch, stale, ahead = Path(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
cache = ScratchCache(
    scratch, scratch_settings(claim_stale_s=stale), Counters(), clock=lambda: time.time() + ahead
)
reclaimed = cache._reclaim_dead()
print(f"reclaimed={reclaimed} staged_left={len(list(cache.staging_dir.iterdir()))}")
