"""Child process of the F4 tests: a launching script that may import OpenCV at module top level, then runs a real pool.

Arguments are project root, input folder and import mode. 'early' contaminates the parent, 'worker-early'
contaminates the worker before its pixel guard, and 'late' starts both clean. The launcher prints one line:
`ok <status>` when a file went through a worker, `refused <PoolError text>` when the workers cannot start.
"""

from __future__ import annotations

import sys
from multiprocessing.connection import Connection
from pathlib import Path

if len(sys.argv) > 3 and sys.argv[3] == "early":
    import cv2  # noqa: F401  # deliberate import in the launcher only

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stage_helpers as h  # noqa: E402
from curation.decode import DecodePool, DecodeSettings, PoolError  # noqa: E402
from curation.decode.pool import worker_main  # noqa: E402


def import_before_guard(conn: Connection, settings: DecodeSettings) -> None:
    import cv2  # noqa: F401  # deliberate import in the actual worker

    worker_main(conn, settings)


def main() -> None:
    root, inp = Path(sys.argv[1]), Path(sys.argv[2])
    settings = h.settings_of(h.profile_values(root, inp))
    if sys.argv[3] == "worker-early":
        from cv2_main_child import import_before_guard as target  # importable by the fresh worker

        pool = DecodePool(settings, workers=1, worker_target=target)
    else:
        pool = DecodePool(settings, workers=1)
    try:
        # junk reaches the OpenCV fallback: the guard is configured in the worker before it says `ready`
        print("ok", pool.submit(b"junk" * 40).result(timeout=240).facts.status)
    except PoolError as exc:
        print("refused", exc)
    finally:
        pool.close()


if __name__ == "__main__":
    main()
