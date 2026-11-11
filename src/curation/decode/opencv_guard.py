"""The one place the decode pass imports OpenCV, so its pixel guard is never silently absent.

OpenCV reads `OPENCV_IO_MAX_IMAGE_PIXELS` once, when `cv2` is first imported, and has no setter (docs/note/N125). If
the library was imported earlier in the same process, with no limit or another one, setting the variable later does
nothing and the profile value `integrity.max_image_pixels` would silently not apply to OpenCV. That happens, for
instance, in a spawned worker whose parent script imports `cv2` at module top level (spawn re-imports `__main__`).

`load_opencv` records which limit its own import used. A caller that must have the limit (`enforce=True`: a worker,
the in-process test double) is refused with a clear error when `cv2` was loaded by someone else or with another limit.
A caller that only needs the module (`enforce=False`: the parent's availability check and version read, which never
decode) is not refused, and when it is the importer it still sets the limit, so a later in-process use keeps working.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable
from typing import Any

# artifact-bound: the variable name OpenCV 5.0.0 reads at import (imgcodecs, CV_IO_MAX_IMAGE_PIXELS); docs/note/N125
ENV_VAR = "OPENCV_IO_MAX_IMAGE_PIXELS"

# the limit this module's own `import cv2` used; None: `cv2` was not imported by this module
_limit_in_force: int | None = None


class OpenCVLimitError(RuntimeError):
    """OpenCV is already loaded without the wanted pixel limit in force, so the profile value cannot be applied."""


def opencv_pixel_limit(max_image_pixels: int) -> int:
    """OpenCV's pixel guard from the profile value: twice `integrity.max_image_pixels`, the same hard rule as Pillow's
    decompression-bomb error (protocol-bound: docs/note/N050, N125)."""
    return max_image_pixels * 2


def load_opencv(
    limit: int, *, enforce: bool, importer: Callable[[str], Any] = importlib.import_module
) -> Any:
    """Import `cv2` with `OPENCV_IO_MAX_IMAGE_PIXELS` set to `limit` when this call is the first import.

    `enforce=True` raises `OpenCVLimitError` when `cv2` was loaded earlier by other code, or by this function with a
    different limit. `importer` exists for the availability check's test double; it must behave like
    `importlib.import_module` (return the loaded module, raise `ImportError`)."""
    global _limit_in_force
    first = "cv2" not in sys.modules
    if first:
        os.environ[ENV_VAR] = str(limit)
    module = importer("cv2")
    if first and "cv2" in sys.modules:
        _limit_in_force = limit
    elif enforce and _limit_in_force != limit:
        who = (
            "was imported before the decode pass could set the limit"
            if _limit_in_force is None
            else f"was imported with the limit {_limit_in_force}, not {limit}"
        )
        raise OpenCVLimitError(
            f"OpenCV {who}: it reads {ENV_VAR} once at import, so integrity.max_image_pixels (x2 = {limit}) would not "
            "apply to it. Import cv2 only after the decode pass configures the process, or keep the import of cv2 out "
            "of the launching script's module level (guard it with `if __name__ == '__main__':`)"
        )
    return module
