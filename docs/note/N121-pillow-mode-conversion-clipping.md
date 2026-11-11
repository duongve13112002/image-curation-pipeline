# N121 Pillow mode conversions: 16-bit clipping, hidden colour under alpha

- **Source:** installed Pillow 13.0.0, Windows 11, Python 3.12.10; experiment script `.tmp/T-006/exp2.py` (a few generated pixels per mode)
- **Class:** experiment; no documentation quoted. Linux `not_run` locally; asserted by `tests/stages/test_facts.py` (16-bit grey) and `test_features.py`.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/features.py (`high_depth_to_l`, `to_rgb`), docs/stages/S1-features.md

## Observed

| Input | `convert` result | Meaning |
| --- | --- | --- |
| `I;16` values 0, 256, 65535, 30000 | `L`: 0, 255, 255, 255 | clips at 255, no scaling: a 16-bit image becomes white |
| `I` values 0, 255, 70000 | `L`: 0, 255, 255 | same clipping |
| `F` values 0.0, 0.5, 1.0 | `L`: 0, 0, 1 | truncation of the raw value, no scaling |
| `RGBA` (10, 20, 30, a=0) | `RGB`: (10, 20, 30) | the colour hidden under full transparency is kept, so dropping alpha shows it |
| `CMYK` (0, 0, 0, 255) | `RGB`: (0, 0, 0) | black stays black |
| `P` with transparency index | `RGBA` (5, 6, 7, 0) | the transparent entry keeps alpha 0 |

## Consequence

The pass scales 16-bit grey with rounding (`(v * 255 + 32767) // 65535`) before conversion, normalises `I` and `F` to the image's own minimum and maximum (a flat image becomes 0; those modes have no fixed full scale), and composites alpha onto the configured background (`paths.thumb_color`) instead of dropping it. The thumbnail colour policy is a representation choice for experiment A8.
