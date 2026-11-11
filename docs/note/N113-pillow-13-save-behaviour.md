# N113 Pillow 13.0.0: header sniff, metadata on save, modes, determinism, wheels

- **Source:** the installed package (version, licence and dependency metadata via `importlib.metadata`; `PIL.features`; a scratch probe of `Image.open` and `Image.save` on synthetic images, 2026-11-11) and the pip dry-run reports for `Pillow==13.0.0` (`--only-binary :all:`; win_amd64 cp311, manylinux x86_64 cp311 and cp312).
- **Class:** **experiment** for save behaviour, modes and determinism (probe on Windows, Pillow 13.0.0; Linux `not_run` locally, CI covers it); **source-verified** for version, licence field and codec versions (package metadata); **documented** is not claimed for any behaviour here: the Pillow handbook was not re-read for this note.
- **Checked:** 2026-11-11
- **Used in:** src/curation/ground_truth/transforms.py, gold.py (`sniff_image`), requirements-cpu.txt

## What this project relies on

- **Header sniff:** `Image.open(path)` identifies the format from the header and does not decode pixels until `load()`; the builder uses it to tell an image from a side file (no extension list).
- **Metadata on `save` (probe, source: JPEG with EXIF and an sRGB ICC profile):** with no metadata arguments EXIF is dropped for JPEG, PNG and WebP; the ICC profile is dropped for JPEG and WebP and kept for PNG. Passing `exif=` and `icc_profile=` explicitly keeps both in all three. The transforms therefore pass both explicitly.
- **Modes (probe, default `save`):** JPEG refuses `RGBA`, `P`, `LA` and `I;16` (`OSError`); PNG refuses `CMYK`; WebP accepted every probed mode. The builder converts to RGB when the target format raises and records the fallback in `steps`.
- **Animated or multi-frame input:** `n_frames > 1` is detected after `open`; the builder skips such sources for transforms (`TransformSkip`) and picks another image.
- **Determinism:** two PNG saves of the same resized image with `compress_level=6` gave equal bytes on this machine. Across platforms or versions the bytes may differ (the wheel bundles the JPEG codec reported as 8.0 by `PIL.features`, libwebp 1.6.0, zlib-ng 1.3.1, libtiff 4.7.2 here), so every transform step records the library, its version and the encoder parameters, and the claim is "identical per platform and library version".
- **Registered writers:** 30 formats are registered for saving in this build; the profile's `reencode.format` is free text and is refused at build start when no writer or extension exists.
- **Licence field:** package metadata `License-Expression: MIT-CMU`; the licence text itself was not re-read, so a legal confirmation is open.
- **Wheels:** the dry runs resolve binary wheels for win_amd64 and manylinux x86_64 on Python 3.11 and 3.12; no other package changes. Pillow's own runtime dependencies: none.

## Not verified

Linux output bytes; WebP and AVIF save paths beyond the probed metadata keys; the Pillow handbook statements (only the installed behaviour was probed); the licence text.
