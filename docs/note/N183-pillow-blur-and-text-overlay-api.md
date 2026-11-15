# N183: Pillow 13.0.0 blur, convolution kernel and text overlay API (T-SYNTH)

Date: 2026-11-15. Decision 221. Class: **source-verified** (installed `.venv` Pillow 13.0.0, signatures read with `inspect`; freetype2 reported by `PIL.features.check("freetype2")`).

| Question | Finding | Class |
| --- | --- | --- |
| Gaussian blur | `ImageFilter.GaussianBlur(radius: float \| Sequence[float] = 2)`; `Image.filter` returns a new image (the metadata dict is copied by the builder explicitly) | source-verified |
| Motion blur as a kernel | `ImageFilter.Kernel(size, kernel, scale, offset)`; its docstring: "This only supports 3x3 and 5x5 integer and floating point kernels". A line longer than 5 px cannot be a Pillow kernel, so the builder averages `length_px` integer-shifted copies with numpy (edge-replicated); construction in `ground_truth/transforms.py::motion_blur`, pinned by `test_gt_motion_blur_kernel_is_a_line_of_shifted_copies` | source-verified |
| Text overlay | `ImageDraw.ImageDraw.text(xy, text, fill, font, anchor, spacing, align, direction, features, language, stroke_width, stroke_fill, embedded_color, ...)`, `textbbox(xy, text, font, ...)`; `ImageFont.load_default(size: float \| None = None)` returns a `FreeTypeFont` when FreeType is built in | source-verified |
| Font file | No file ships: the bundled default font at a profile-set size (`font_size_fraction` of the short side). One typeface only, so positives have no font diversity (stated in the fit evidence). A missing FreeType is refused before the build (`validate_watermark_font`) | source-verified |
| Alpha | `Image.alpha_composite(im, dest=(x, y))` on RGBA; `Image.putalpha` and `point(lut)` scale the text layer's alpha by `opacity` | source-verified |

Not read: Pillow's changelog for other versions; the numbers hold for 13.0.0 only (`requirements-base.txt` pins it).
