# N125 OpenCV pixel guard: `OPENCV_IO_MAX_IMAGE_PIXELS` is read at import

- **Source:** experiment `.tmp/T-006/cvenv.py` (opencv-python-headless 5.0.0.93, Python 3.12.10, Windows); the project test `tests/stages/test_facts.py::test_opencv_fallback_flags_an_image_above_the_pixel_limit`. No OpenCV documentation is quoted.
- **Class:** experiment (this build, Windows); Linux `not_run` locally.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/analyse.py (`configure_process`), docs/stages/S0-integrity.md

## Observed

A 100x100 PNG (10000 pixels) decoded with `cv2.imdecode(..., IMREAD_UNCHANGED)` and a limit of 5000:

| Variable set | Result |
| --- | --- |
| before `import cv2` | `cv2.error` from `imgcodecs/src/loadsave.cpp` (limit applied) |
| after `import cv2`, before the first decode | shape `(100, 100, 3)` (limit ignored) |
| after the first decode | shape `(100, 100, 3)` (limit ignored) |

## Chosen

- `configure_process` sets the variable to `2 * decode.limits.max_image_pixels` before `import cv2`, once per worker process. The factor 2 is Pillow's own hard-error rule ([N050](N050-pillow-limits.md)); below it the pass flags `too_large` on the OpenCV path exactly as on the first-decoder path.
- Over 2x the limit OpenCV raises `cv2.error`; that is caught as a decode exception, so such a file is reported `non_image`, not `too_large` (recorded as open point in the T-006 task file).
