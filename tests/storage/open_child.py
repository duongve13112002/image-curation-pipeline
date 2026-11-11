"""Child process of the shared-run-id test: opens the layer with a run id shared with its siblings.

Usage: open_child.py <root dir> <run id> <ready dir> <start file>.
Writes a ready marker, waits for the start file (so every sibling opens at the same moment), opens the posix
layer, prints the capability statuses as JSON, closes with the run id and exits 0; any failure prints the error
and exits 1.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from curation.storage import Storage
from storage_helpers import settings_of, storage_values


def main() -> int:
    root, run_id, ready_dir, start = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    (ready_dir / f"ready-{os.getpid()}").write_text("ready")
    deadline = time.time() + 120
    while not start.exists() and time.time() < deadline:
        time.sleep(0.01)
    try:
        store = Storage.open(settings_of(storage_values(root)), root, run_id)
        caps = {name: cap.status for name, cap in store.capabilities.capabilities.items()}
        store.require(store.commit_capability)
        store.close(run_id)
        print(json.dumps(caps, sort_keys=True))
        return 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
