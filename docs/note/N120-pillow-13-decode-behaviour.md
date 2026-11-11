# N120 Pillow 13.0.0 decode behaviour the decode pass relies on

- **Source:** installed Pillow 13.0.0 (jpeg 8.0, webp 1.6.0, zlib-ng 1.3.1, lcms2 2.19) in the project `.venv`, Windows 11, Python 3.12.10; experiment script `.tmp/T-006/exp1.py` and `exp2.py` (generated files only); general API background in [N050](N050-pillow-limits.md)
- **Class:** experiment (this installed version, Windows); no claim here is quoted from documentation. Linux and Python 3.11 are `not_run` locally; the tests in `tests/stages/test_facts.py` assert every statement below and the CI run on `ubuntu-latest` is the proof for Linux.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/analyse.py, docs/stages/S0-integrity.md

## Observed (generated 96 x 64 files)

- `Image.open` is lazy: a truncated JPEG opens, `verify()` passes, and only `load()` raises `OSError: image file is truncated`. A truncated PNG opens, `verify()` raises `OSError: Truncated File Read` and `load()` raises `OSError: image file is truncated`. A JPEG cut before its header ends fails at `open` with `OSError`. So `load()` is the only decode that proves the pixels.
- A JPEG with damage in the middle of the entropy-coded data **loads without error** (the decoder conceals it). The pass therefore reports it `ok`; this is a known limit of "decode proves integrity", not a case the pass can detect.
- Bytes no plugin identifies (text, empty, a PNG with a bad chunk CRC at open) raise `UnidentifiedImageError`.
- Truncation rule: setting `ImageFile.LOAD_TRUNCATED_IMAGES = True` for one retry loads a truncated JPEG, a truncated PNG and a PNG with damaged `IDAT`; it does not load a JPEG cut inside its header or a PNG with a damaged `IHDR`. The pass maps "retry loads" to `truncated` and "retry fails" to `corrupt` and restores the flag to False in a `finally`.
- Frame counts: GIF, APNG, WebP, TIFF and MPO with 3 frames report `n_frames` 3; single-frame GIF and WebP report 1. A PNG saved with `save_all` and two frames reports 2 and carries an `acTL` chunk, so the APNG test is the chunk, not the extension.
- Decompression bomb (limit set to 1000 pixels for the test): 900 pixels opens silently, 1089 pixels opens with `DecompressionBombWarning`, 2500 pixels raises `DecompressionBombError` at `open` ("exceeds limit of 2000 pixels"): warning above the limit, error above twice the limit, both decided from the header.
- EXIF orientation 6 turns a 96 x 64 image into 64 x 96 under `ImageOps.exif_transpose`. The JPEG `quantization` attribute is a dict `{0: 64 values, 1: 64 values}`.
- `getdata` is deprecated in Pillow 13 (removal in Pillow 14, per the runtime warning); the pass does not use it.
- HEIC through `pillow-heif` 1.8.1 (libheif 1.23.6): a single image opens as format `HEIF`, 1 frame; a file with 2 images reports `n_frames` 2 and `is_animated` True; a truncated HEIC raises `ValueError` at open ("Unexpected end of file"), so the pass catches `ValueError` as well as `OSError`.

## Not verified

Behaviour on Linux wheels (different libjpeg-turbo build is possible); AVIF; JPEG 2000; very large images (memory).
