"""Child process of the replace-race test: replaces one shard's state file again and again.

Usage: race_child.py <root dir> <seconds> <replace retries> <backoff seconds>. Commits a shard once (so a valid state file exists),
then rewrites the same state bytes through the layer's atomic writer (a real `os.replace` each time) for
<seconds>, prints the number of replaces and exits 0; any failure prints the error and exits 1.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from curation.storage import Storage, shard_id_for
from curation.storage.base import write_bytes
from curation.storage.state import state_key
from storage_helpers import override, settings_of, storage_values

STAGE, SHARD = "race", shard_id_for("race", "shard")


def main() -> int:
    root, seconds, retries, backoff = (
        Path(sys.argv[1]),
        float(sys.argv[2]),
        int(sys.argv[3]),
        float(sys.argv[4]),
    )
    values = override(storage_values(root), "posix.replace_retries.max", retries)
    values = override(values, "posix.replace_retries.backoff_s", backoff)
    try:
        store = Storage.open(settings_of(values), root, "race-child")
        with store.shard_writer(STAGE, SHARD, "h", "d") as writer:
            writer.write_bytes("a.bin", b"payload")
        key = state_key(STAGE, SHARD)
        data = store.backend.read(key)
        count, end = 0, time.monotonic() + seconds
        while time.monotonic() < end:
            write_bytes(store.backend, key, data)
            count += 1
        store.close()
        print(count)
        return 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
