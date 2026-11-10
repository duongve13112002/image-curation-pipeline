# N050 Pillow image-decoding behaviour

- **Source:** https://pillow.readthedocs.io/en/stable/reference/Image.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (read from Pillow source)
- **Checked:** 2026-11-09
- **Used in:** S0, S1

## What this project relies on

`MAX_IMAGE_PIXELS` default 89,478,485 (warning above, `DecompressionBombError` above twice that); `LOAD_TRUNCATED_IMAGES` defaults to False; `Image.open` is lazy so call `load()`; `Image.draft` shrinks JPEG on load by 1/2, 1/4 or 1/8; `ImageOps.exif_transpose` applies orientation.

## Caveats

Behaviour must be re-checked on the pinned Pillow version (AGENTS.md section 3).
