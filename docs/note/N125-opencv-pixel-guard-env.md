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
- Over 2x the limit OpenCV raises `cv2.error`. Until T-007a that was caught as "cannot decode" and reported `non_image`; since T-007a it is told apart (below).

## The refusal, as the installed build reports it (T-007a)

Experiment in the project `.venv`: `cv2` 5.0.0 (`opencv-python-headless==5.0.0.93`), Windows 11, Python 3.12.10, `OPENCV_IO_MAX_IMAGE_PIXELS=1000`, 100x100 images encoded as `.pfm .hdr .png .bmp .webp .jp2 .tiff`: every `cv2.imdecode(..., IMREAD_UNCHANGED)` raised `cv2.error` with `code=-215`, `err='pixels <= CV_IO_MAX_IMAGE_PIXELS'`, `func='cv::validateInputImageSize'`, `file=...imgcodecs/src/loadsave.cpp`, `line=79`. The message holds **no width or height**, and `IMREAD_REDUCED_*` refuses the same way (the size is validated before any reduced decode); no Python call of this build reads a header only. Pillow cannot read the header of a format it does not know (`UnidentifiedImageError` on `.pfm` and `.hdr`). A size is therefore not learnable without decoding for a format only OpenCV reads.

- The analysis answers `too_large` (`decoder` `opencv`, no format, width or height, no features), the status the Pillow path gives above twice the limit, when `cv2.error.func == "cv::validateInputImageSize"` (`analyse.CV_SIZE_REFUSAL_FUNC`: a structured field, no message matching). Any other `cv2.error` is `unprocessed` / `decoder_exception` (an exception is not an answer about the file); only OpenCV's `None` return ("no decoder recognises it", nothing raised) stays `non_image`. A build that names the function otherwise makes the refusal `unprocessed`, never `non_image` and never `too_large`.
- Pinned by `tests/stages/test_facts.py::test_the_size_refusal_function_name_is_what_the_installed_opencv_reports` in a fresh process against the installed OpenCV. Class: **experiment**, this build only; Linux `not_run` locally (the wheel is built from the same sources; the next CI run executes the pin).
