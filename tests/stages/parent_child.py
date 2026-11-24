"""Child of the killed-parent test: starts a real `DecodePool`, prints its worker pids on one line, then waits to be
killed. The workers must end by themselves when this process disappears."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stage_helpers as h  # noqa: E402
from curation.decode import DecodePool  # noqa: E402

if __name__ == "__main__":
    root = Path(sys.argv[1])
    settings = h.settings_of(h.profile_values(root, root / "in"))
    pool = DecodePool(
        settings, workers=2, scratch=Path(sys.argv[2])
    )  # a per-test folder, never the checkout's `.tmp`
    print(json.dumps(pool.started_pids()), flush=True)
    time.sleep(600)
