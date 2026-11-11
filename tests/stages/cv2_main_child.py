"""Child process of the F4 tests: a launching script that may import OpenCV at module top level, then runs a real pool.

Arguments: project root, input folder, `early` (import `cv2` before the pass: spawn re-imports this `__main__` inside every
worker, so the worker finds OpenCV loaded without the pixel guard) or `late` (no early import). Prints one line:
`ok <status>` when a file went through a worker, `refused <PoolError text>` when the workers cannot start.
"""

from __future__ import annotations

import sys
from pathlib import Path

if len(sys.argv) > 3 and sys.argv[3] == "early":
    import cv2  # noqa: F401  # the reviewer's reproduction: this import runs again in every spawned worker

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stage_helpers as h  # noqa: E402
from curation.decode import DecodePool, PoolError  # noqa: E402


def main() -> None:
    root, inp = Path(sys.argv[1]), Path(sys.argv[2])
    settings = h.settings_of(h.profile_values(root, inp))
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
