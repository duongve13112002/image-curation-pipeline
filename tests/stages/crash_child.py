"""Child process of the killed-shard test: runs the decode pass and dies (no cleanup, like a killed worker) when it reaches
the named file. Arguments: project root, input folder, relative path to die at. Uses `InlinePool`, a test double, so the
death happens in this process; one shard at a time (prefetch_shards 1) makes the earlier shards finish first."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stage_helpers as h  # noqa: E402
from curation.decode import InlinePool, run_decode_pass, shard  # noqa: E402
from curation.decode.reading import read_and_hash  # noqa: E402
from curation.storage import Storage, StorageSettings  # noqa: E402


def main() -> None:
    root, inp, die_at = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    block = h.storage_block(root)
    block["read"]["prefetch_shards"] = 1
    store = Storage.open(
        StorageSettings.from_values(block, teardown_timeout_s=5, resume=True),
        root,
        "child",
        sleep=lambda s: None,
    )
    settings = h.settings_of(h.profile_values(root, inp))
    real = read_and_hash

    def dying(view: object, entry: object, *args: object) -> object:
        if getattr(entry, "relative_path", "") == die_at:
            os._exit(9)
        return real(view, entry, *args)  # type: ignore[arg-type]

    setattr(shard, "read_and_hash", dying)  # noqa: B010
    pool = InlinePool(settings)
    run_decode_pass(store, settings, pool=pool)


if __name__ == "__main__":
    main()
