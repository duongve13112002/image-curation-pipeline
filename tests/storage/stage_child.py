"""Child process of the shared-quota test: stages bytes in a shared scratch folder and holds them.

Usage: stage_child.py <scratch dir> <limit bytes> <chunks> <chunk bytes> <release file>.
Prints `OK` once all chunks are staged and the release file exists (the staged bytes were held until then), or
`QUOTA` when the limit stopped it. The staged file is discarded on exit either way.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from curation.storage import QuotaError
from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import scratch_settings

GIB = 2**30


def main() -> None:
    scratch_dir, limit, chunks, size, release = sys.argv[1:6]
    cache = ScratchCache(
        Path(scratch_dir),
        scratch_settings(max_gb=int(limit) / GIB, claim_stale_s=30, claim_poll_s=1),
        Counters(),
    )
    staged = cache.staging_file()
    try:
        for _ in range(int(chunks)):
            staged.write(memoryview(b"x" * int(size)))
            time.sleep(0.05)
        deadline = time.time() + 60
        while not Path(release).exists() and time.time() < deadline:
            time.sleep(0.05)
        print("OK")
    except QuotaError:
        print("QUOTA")
    finally:
        staged.discard()


if __name__ == "__main__":
    main()
