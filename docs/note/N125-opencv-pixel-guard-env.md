# N125 OpenCV pixel guard: `OPENCV_IO_MAX_IMAGE_PIXELS` is read at import

- **Source:** experiment `.tmp/T-006/cvenv.py` (opencv-python-headless 5.0.0.93, Python 3.12.10, Windows); the project test `tests/stages/test_facts.py::test_opencv_fallback_flags_an_image_above_the_pixel_limit`. No OpenCV documentation is quoted.
- **Class:** experiment (this build, Windows 11, Python 3.12.10); Linux `not_run` locally. What is **assumption** until a CI run on Linux: the Linux spelling of `cv2.error.func` and that the `err` text is the same there (below).
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/analyse.py (`configure_process`), src/curation/decode/opencv_guard.py, docs/stages/S0-integrity.md

## Observed

A 100x100 PNG (10000 pixels) decoded with `cv2.imdecode(..., IMREAD_UNCHANGED)` and a limit of 5000:

| Variable set | Result |
| --- | --- |
| before `import cv2` | `cv2.error` from `imgcodecs/src/loadsave.cpp` (limit applied) |
| after `import cv2`, before the first decode | shape `(100, 100, 3)` (limit ignored) |
| after the first decode | shape `(100, 100, 3)` (limit ignored) |

## Chosen

- `configure_process` sets the variable to `2 * integrity.max_image_pixels` before `import cv2`, once per worker process, through `src/curation/decode/opencv_guard.py`, the only place the pass imports OpenCV (see "A process that already loaded OpenCV", below). The factor 2 is Pillow's own hard-error rule ([N050](N050-pillow-limits.md)); below it the pass flags `too_large` on the OpenCV path exactly as on the first-decoder path.
- Over 2x the limit OpenCV raises `cv2.error`, as it does for two other checks of the same function (below). Until T-007a that was caught as "cannot decode" and reported `non_image`; since T-007a the pixel refusal is told apart.

## The refusal, as the installed build reports it (T-007a)

Experiment in the project `.venv`: `cv2` 5.0.0 (`opencv-python-headless==5.0.0.93`), Windows 11, Python 3.12.10, `OPENCV_IO_MAX_IMAGE_PIXELS=1000`, 100x100 images encoded as `.pfm .hdr .png .bmp .webp .jp2 .tiff`: every `cv2.imdecode(..., IMREAD_UNCHANGED)` raised `cv2.error` with `code=-215`, `err='pixels <= CV_IO_MAX_IMAGE_PIXELS'`, `func='cv::validateInputImageSize'`, `file=...imgcodecs/src/loadsave.cpp`, `line=79`. The message holds **no width or height**, and `IMREAD_REDUCED_*` refuses the same way (the size is validated before any reduced decode); no Python call of this build reads a header only. Pillow cannot read the header of a format it does not know (`UnidentifiedImageError` on `.pfm` and `.hdr`). A size is therefore not learnable without decoding for a format only OpenCV reads.

**One function, three checks (round 1 of T-007a; experiment, same build, limit 400000).** `validateInputImageSize` raised `code=-215` with `func='cv::validateInputImageSize'` for all three, and only `err` and `line` differ:

| Input | `err` | `line` |
| --- | --- | --- |
| 700x700 BMP (490000 px, the pixel rule) | `pixels <= CV_IO_MAX_IMAGE_PIXELS` | 79 |
| PFM header with width 0 | `size.width > 0` | 74 |
| Radiance header `-Y 1 +X 2000000` (above OpenCV's own width cap) | `static_cast<size_t>(size.width) <= CV_IO_MAX_IMAGE_WIDTH` | 75 |
| plain text | `cv2.imdecode` returned `None`, nothing raised | |

- The analysis answers `too_large` (`decoder` `opencv`, no format, width or height, no features), the status the Pillow path gives above twice the limit, **only** when the unqualified function name is `validateInputImageSize` (the part after the last `::`) **and** `err` is `pixels <= CV_IO_MAX_IMAGE_PIXELS` (`analyse.CV_SIZE_REFUSAL_FUNC`, `CV_SIZE_REFUSAL_EXPR`: structured fields, no message matching). The other two checks, any other `cv2.error`, and an error missing either field are `unprocessed` / `decoder_exception` (an exception is not an answer about the file). Only OpenCV's `None` return stays `non_image`; that also covers a file OpenCV recognises but cannot read (for example a truncated `.hdr`), which is a limit of "OpenCV says no" and not a proof that no decoder recognises the bytes.
- **Spelling of `func` (class by claim).** Measured: `cv::validateInputImageSize` on Windows (MSVC). **Assumption, not measured:** the `cv::` prefix is the compiler's spelling of `__FUNCTION__` (MSVC) versus `__func__` (gcc/clang, unqualified), so a Linux wheel is expected to report `validateInputImageSize`; a reviewer's recollection said the same and the OpenCV source was not re-read. Both spellings are accepted by comparing the unqualified name, and a build that spells either field otherwise makes the refusal `unprocessed`, never `non_image` and never `too_large`. The `err` text is the same text in the source on every platform (assumption until CI, same reason).
- Pinned by `tests/stages/test_facts.py::test_the_size_refusal_fields_are_what_the_installed_opencv_reports` in a fresh process against the installed OpenCV (the unqualified tail, `err`, `code -215`, and that the other two checks differ in `err`); it fails for any other function. The first Linux CI run settles the spelling and turns the assumption into an experiment.

## A process that already loaded OpenCV (F4, round 1 of T-007a)

The variable only counts when it is set before the first `import cv2` of the process, and `multiprocessing` `spawn` (used on every platform here) re-imports the launching script as `__mp_main__` inside each worker: a script with `import cv2` at its top level loads OpenCV in the worker with its default limit before `worker_main` runs (the reviewer's reproduction; reproduced here by `tests/stages/test_opencv_guard.py`, Windows). There is no setter and no header read to prove the limit another way, so the pass refuses instead of running unguarded: `opencv_guard.load_opencv(limit, enforce=True)` raises `OpenCVLimitError` when `cv2` was imported earlier by other code or with another limit. Per path: a **spawned worker** of a clean launcher imports with the limit as before; one of a launcher that imported `cv2` first reports the error through its pipe, exits, and the pool's `PoolError` names it; the **parent** of a real pool uses `enforce=False` (it never decodes, and if it is the importer the limit is still set, so a later inline use stays valid); an **inline run** (`InlinePool`, a labelled test double) works when its process has not loaded OpenCV or loaded it through the guard with the same limit; the **test suite** preloads OpenCV through the guard in `tests/stages/conftest.py`, and a test that needs another limit runs a real worker. Class: experiment (Windows); that Linux `spawn` re-imports the launcher the same way is documented Python behaviour for every platform and is `not_run` locally.
