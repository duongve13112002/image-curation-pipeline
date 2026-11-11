# N122 Fallback decoders: OpenCV works on all four platform pairs, libvips does not

- **Source:** `pip install --dry-run --only-binary :all:` reports for `win_amd64` and `manylinux` x86_64 on CPython 3.11 and 3.12, written to `.tmp/T-006/rep/{win,linux}-{3.11,3.12}.json` (script `.tmp/T-006/dryrun.py`, pip 25.0.1, constraint `Pillow==13.0.0`); an install of `pyvips` into the project `.venv` and an import attempt (Windows, Python 3.12.10), since removed; OpenCV probes in `.tmp/T-006/exp3.py`
- **Class:** experiment for the wheel resolution and the import failure; **assumption** for the statement that `pyvips-binary` needs `pyvips` 3.x (not re-read from a primary source)
- **Checked:** 2026-11-11
- **Used in:** requirements-cpu.txt, src/curation/decode/settings.py (`ensure_decoders_available`), docs/stages/S0-integrity.md

## Observed

- Resolved on all four pairs with Pillow kept at 13.0.0: `numpy 2.4.6` (`cp311`/`cp312` wheels, `manylinux_2_27`/`2_28` and `win_amd64`), `pillow_heif 1.8.1` (same tags), `opencv-python-headless 5.0.0.93` (`cp37-abi3`, `manylinux2014`/`manylinux_2_17` and `win_amd64`), `pyvips-binary 8.18.7` (`cp37-abi3`, `manylinux_2_28` and `win_amd64`). The resolver never replaced Pillow.
- `pyvips` 2.1.0 installed beside `pyvips-binary` fails on import: `ffi.error: undefined type name VipsCallbackFn`. No usable Python binding for the binary wheel was found, so libvips cannot be a working fallback in this environment. Both packages were uninstalled and are not in `requirements-cpu.txt`.
- OpenCV 5.0.0 `imdecode` returns `None` for a truncated JPEG, a truncated PNG, a JPEG cut inside its header and for text (a warning is printed for the PNG), and raises `cv2.error` for an empty array. The pass guards the empty case and treats `None` as "cannot decode".

## Consequence

`integrity.decode_fallbacks` accepts `opencv`; `vips` is refused at start with an explicit message rather than silently skipped. A fallback is tried only when Pillow identified no format, so it cannot turn damage into `ok` (R-003).

## Not verified

Whether a future `pyvips` release works with the binary wheel; OpenCV behaviour on Linux (same wheel family, `not_run` locally).
