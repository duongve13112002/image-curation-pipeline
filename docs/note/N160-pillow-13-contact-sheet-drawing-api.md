# N160 Pillow 13.0.0: the drawing calls of the review contact sheet (`ImageFont.load_default(size=)`, `ImageDraw.textbbox`, `Image.thumbnail`)

- **Source:** the installed `.venv` Pillow 13.0.0 (`PIL.__version__`), Windows, read with `inspect.signature` on 2026-11-12 (probe script under `.tmp/t0123/`, not committed) and exercised by `tests/review/test_rvw_export.py`.
- **Class:** **source-verified** (signatures of the installed package) and **experiment** (the sheet tests run on it). Nothing here is documentation of other versions.
- **Checked:** 2026-11-12
- **Used in:** src/curation/review/export.py (`contact_sheet`), docs/execution.md (agent review hand-off).

## Facts

| Call | Installed signature or result |
| --- | --- |
| `ImageFont.load_default(size)` | `(size: float \| None = None) -> FreeTypeFont \| ImageFont`; with `size=14` the result is a `FreeTypeFont` (the bundled font, scalable), so `review.contact_sheet.label_px` is a real pixel height. A Pillow built without FreeType would return the fixed bitmap font and ignore `size`; the sheet then still works, the label size does not change |
| `ImageDraw.ImageDraw.textbbox(xy, text, font=None, ...)` | returns `(left, top, right, bottom)` of the text drawn at `xy`; used to size the white box behind the number |
| `ImageDraw.ImageDraw.text(xy, text, fill=None, font=None, ...)` and `.rectangle` | draw the number and its box |
| `Image.thumbnail((w, h))` | shrinks in place, keeps the aspect ratio, never enlarges; a thumbnail smaller than the cell stays small and is centred |

## Consequence in this repository

The sheet is a pure function of the thumbnails and `review.contact_sheet.*` (PNG or JPEG, grid, cell size, background, label height, JPEG quality); the same inputs give the same bytes on one machine (tested twice per input). Bytes may differ between Pillow versions and between a FreeType and a bitmap-font build, so the sheet is an evidence artifact of a run, never an input of a digest.
