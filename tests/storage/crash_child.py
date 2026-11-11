"""Child process of the real-kill test: commits a shard and is killed (os._exit) at one step of the commit.

Usage: crash_child.py <settings json> <project root> <crash_at> <before|after> <shard id>
Exit code 9 means the kill happened; anything else is a failure of the child itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from curation.storage import Storage
from storage_helpers import CrashingBackend, files_v, settings_of


def main() -> None:
    values = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    root, crash_at, when, shard = Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
    store = Storage.open(settings_of(values), root, "run-child", sleep=lambda s: None)
    store.backend = CrashingBackend(store.backend, crash_at=crash_at, when=when, hard=True)
    with store.shard_writer("s1", shard, "hash-new", "digest-1") as writer:
        for name, data in files_v("new").items():
            writer.write_bytes(name, data)
    sys.exit(0)  # reached only when the crash step lies beyond the commit


if __name__ == "__main__":
    main()
