# T-PIL: PIL process-global decode settings leak across in-process callers

Status: assigned (PM, 2026-11-12). Kind: code. R-IDs: R-003, R-031. Branch `tpil`.

## Problem (PM, source-verified)

- `src/curation/decode/analyse.py:72-79` `configure_process` sets process globals: `Image.MAX_IMAGE_PIXELS`, `ImageFile.LOAD_TRUNCATED_IMAGES`, a `warnings` filter, the HEIF opener, and the OpenCV guard. Production calls it only inside spawned decode workers (`decode/pool.py:64`).
- The test double `InlinePool` (`decode/pool.py:372-379`) and direct calls in `tests/stages/test_facts.py` and `tests/stages/test_pool.py` run it in the test process and never restore the globals.
- Observed (T-012-3 worker, 2026-11-12): after `tests/flags/test_s5_storage_inputs.py` in one process, three `tests/vlm` tests fail with `DecompressionBombError` at the fixture limit 200000 (`tests/stages/stage_helpers.py:21`): `test_vlm_adapters.py` (file_url transport), `test_vlm_images.py` (max_side_null, override_1024). They pass alone.
- Related (PM lead, unverified): `src/curation/vlm/images.py:56,78` opens images under whatever `Image.MAX_IMAGE_PIXELS` the process holds, which in production is Pillow's library default. Under AGENTS.md section 5 this may be a hidden material default.

## Step 0, work log and report

### Step 0 (worker, 2026-11-12; no source edited yet)

**Root cause: CONFIRMED by reproduction.** `.venv` python, Pillow 13.0.0, `-n 0 -p no:randomly`:
`tests/flags/test_s5_storage_inputs.py tests/vlm` in one process gives `3 failed, 579 passed, 1 skipped` (the three named tests,
`DecompressionBombError` via `ImageError` at `vlm/images.py:61`, Pillow warns "exceeds limit of 200000 pixels"). Mechanism as
hypothesised: `InlinePool.__init__` (`pool.py:377`) calls `configure_process`, nothing restores, `close()` only shuts the executor.
Refinement: pytest already restores `warnings.filters` per test item, so the filter never leaks across tests; the Pillow
attributes and the HEIF registration do.

**Class sweep** (every process-global writer under `src/curation/`; "outside a worker" = a caller that is not a dedicated spawned process):

| Writer | Where | Outside a worker? | Restorable? | Plan |
|---|---|---|---|---|
| `Image.MAX_IMAGE_PIXELS` | `analyse.py:74` (`configure_process`) | `InlinePool.__init__`; tests `test_facts.py` (10 calls), `test_pool.py:87`, `crash_child.py` (child process) | yes | snapshot/restore |
| `ImageFile.LOAD_TRUNCATED_IMAGES` | `analyse.py:75` | same | yes | snapshot/restore |
| `warnings.simplefilter` | `analyse.py:76` | same (pytest masks it per item) | yes (`warnings.filters`) | snapshot/restore |
| HEIF opener (`Image.OPEN/ID/MIME/SAVE/SAVE_ALL/EXTENSION`, `pillow_heif/as_plugin.py:246-252`) | `analyse.py:77-79` | same | yes, only the `HEIF` entries added by us (never a whole-dict replace: Pillow's lazy `init()` adds other plugins and `_initialized` would go stale) | remove only what `configure_process` added |
| `cv2.setNumThreads(1)` | `analyse.py:85` | same, when `decode_fallbacks` has `opencv` | yes (`cv2.getNumThreads()`) | snapshot/restore |
| `import cv2` + `os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"]`, `_limit_in_force` | `opencv_guard.py:50-53`; also parent callers `settings.py:274`, `run.py:74` (`enforce=False`) | yes (parent, tests; `tests/stages/conftest.py:34` and `tests/flags/conftest.py:38` preload it on purpose) | **no**: OpenCV reads the variable once at import and an import cannot be undone (N125) | exempt, documented: the guard already refuses a mismatched limit (`OpenCVLimitError`) |
| temporary swap of `Image.MAX_IMAGE_PIXELS=None` / `LOAD_TRUNCATED_IMAGES=True` | `analyse.py:101-122` | `InlinePool` threads | restored in `finally` | not a leak; **thread race** under `InlinePool` (two threads swapping), test-double only, noted not fixed |
| `os.environ` CUDA / cache pins | `concepts/worker.py:97`, `gpu_pass/worker.py:54`, `gpu_pass/environment.py:58` (`pin_caches`) | only in `process_entry` of spawned workers (`pin_caches` also takes an `env` argument) | n/a | out of scope: dedicated worker processes |
| `torch.set_float32_matmul_precision` | `concepts/kernels.py:101` | called from a kernel; caller not audited here | n/a | **Noticed, not done** (GPU path, out of scope) |
| `torch.backends.cudnn.flags(...)` | `gpu_pass/adapters/pyiqa_metric.py:116` | context manager: scoped | yes | none |
| `Image.init()` | `ground_truth/transforms.py:41` | idempotent lazy plugin load | n/a | none |
| none found: `logging.basicConfig`, `signal.signal`, `random.seed`, `sys.path`, `setrecursionlimit`, `os.chdir`, `set_start_method`, `faulthandler` under `src/` | | | | |

Readers that rely on a global instead of an explicit value: only `vlm/images.py:56` (`probe` open) and `:78` (resize open) via
`Image.open` (`Image._decompression_bomb_check` reads `Image.MAX_IMAGE_PIXELS`, `Image.py:3577-3594`; Pillow default 89478485,
the same number as the example profile). Their callers: `vlm/client.py:501`. No other `Image.open` outside `decode/` needs the
limit (`ground_truth`, `gpu_pass`, `concepts` not changed; not audited beyond the grep above).

**Unknowns / failure modes.** (a) A restore must not disturb a value that was set before (nesting, pytest's own warning state).
(b) Pillow's `Image.init()` is lazy: restoring the HEIF registry wholesale would break later opens. (c) A scoped limit around
`Image.open` in VLM threads mutates a process global, so concurrent callers need a lock. (d) Production workers must keep today's
exact settings (`test_facts.py:504-507`): `configure_process` stays a one-way call.

**Plan** (design):
1. `decode/analyse.py`: add `ProcessState` + `capture_process_state()` / `restore_process_state(state)` (the five restorable rows
   above, HEIF entries only if absent before) and a context manager `scoped_process(settings)` (capture, `configure_process`, restore).
   `configure_process` body and the worker call at `pool.py:64` unchanged.
2. `decode/pool.py`: `InlinePool` captures before `configure_process` and restores in `close()` (idempotent).
3. `vlm/images.py`: `prepare_image(..., max_image_pixels: int)` (required keyword, no default); both opens run inside a module-level
   `_pixel_limit(limit)` context manager (a `threading.RLock`, sets `Image.MAX_IMAGE_PIXELS`, restores the previous value in `finally`).
   `ImageError` text unchanged. `client.py` passes `self.settings.max_image_pixels`.
4. Tests (regression first, must fail before the fix): `tests/stages/test_process_state.py` (InlinePool open/close, `scoped_process`,
   restore keeps pre-set values, HEIF added only when absent) and the leaking sequence as a subprocess test (`flags/test_s5_storage_inputs.py`
   then the three `tests/vlm` node ids, `-n 0 -p no:randomly`, asserts exit 0, own timeout); `tests/vlm/test_vlm_images.py`: the limit
   comes from the argument and is restored, also on error, and a process holding `None`/another value does not change the outcome; refusal
   when the argument is absent. A root autouse fixture in `tests/conftest.py` fails any test that leaves the Pillow attributes or the HEIF
   entries changed (turns a future leak into a named failure) and restores them.
5. Checks: affected test sets from the brief, 3 to 6 mutants on a scratch copy, ruff and mypy on changed files, docs `S1-decode.md`, `S7-vlm.md`.

**Configuration impact.** Key reused, not new: `integrity.max_image_pixels` (int >= 1, example `89478485`, protocol-bound default
equal to Pillow's; present in `configs/curation.example.yaml:71`, `profile/model.py:403`, `decode/settings.py:163`). New read: S7
through `VlmSettings.max_image_pixels` (non-bool int >= 1, `VlmConfigError` when absent or invalid, same style as `image_max_side`).
Audit row (to fill at handoff): override test with a non-default value (e.g. 200000 refuses a 333000-pixel image and 89478485 admits it),
refusal tests (absent, 0, bool, string). Retained literals: none added.

**Questions for the PM (ranked, each with my proposal; implementation waits for your answer to 1):**
1. **Key (the STOP condition).** A suitable key exists, so I do not propose a new one. But using `integrity.max_image_pixels` in S7
   widens a profile read scope: `profile/reads.py:149` becomes `("S0", "S7")` and, if the S7 hash must cover every key S7 reads, the S7
   config hash (`vlm/stage_settings.py:292`) gains the value, which changes S7 digests and every S7 resume fingerprint (digest-pin and
   `test_config_key_effect` / `test_evidence_hash_scopes` suites touched). This also takes me outside the listed scope into `vlm/settings.py`,
   `vlm/client.py`, `vlm/stage_settings.py`, `profile/reads.py`. Proposal: **reuse it** (one hard "too many pixels" rule for decode and
   VLM; production behaviour is identical while the profile keeps Pillow's default). Narrow alternative dropped: a second key
   `vlm.image_max_pixels` (int >= 1, same example value, refused when absent) which duplicates the rule and forces a second value to keep in sync.
2. Treat the OpenCV import and its environment variable as **not restorable** (import-once, N125) and exempt them from "globals equal
   what they were": proposal yes, documented in `S1-decode.md`; `cv2.setNumThreads` is restored.
3. Hold the module lock for the whole `open` + `load` of an image in `prepare_image` (Pillow also checks size at `load` for some
   formats, e.g. ICO, TIFF tiles), which serialises image preparation between VLM threads of one process; the HTTP call stays outside.
   Proposal yes (correctness over a small CPU cost; speed-up not claimed).
4. The root `tests/conftest.py` leak guard (fails on a leak, then restores) is a new test-wide rule. Proposal yes; narrower: put it in
   `tests/stages/` and `tests/flags/` only (does not catch a leak from another tree).

**Finish line** (maps to the done check): (1) the leaking sequence test passes and the same test fails on `main`; (2) `test_facts.py`
lines 504-507 still pass; (3) the VLM override/refusal tests pass; ruff, mypy clean; mutants killed.

**Steps / progress:** reproduction done (3 failed, 579 passed, 342 s). PM approved all four answers 2026-11-12; built below.

### Build report (after approval)

**Steps.**
1. Regression tests first (`tests/stages/test_process_state.py`): on main `test_inline_pool_close_puts_the_process_settings_back` and the leaking-sequence subprocess test failed (inner run: exactly the 3 victims failed, 8 passed).
2. Decode: `scoped_process` is a shared, reference-counted scope (baseline taken by the first scope to open, put back by the last to close, any order); `InlinePool.close()` leaves it. `configure_process` is unchanged for workers (`test_a_configured_worker_keeps_the_process_settings` and `test_facts.py` 504-507 pass). The full run found two `InlinePool`s alive at once (`test_pass.py::test_two_writers_of_one_shard...`) closing out of order, which a last-in-first-out snapshot leaks; hence the shared scope and its tests.
3. VLM: `prepare_image(..., max_image_pixels)` is required; `_pixel_limit` (RLock) sets it per call and restores it in `finally`. `VlmSettings.max_image_pixels` reads `integrity.max_image_pixels`; `client.py` passes it. `profile/reads.py`: one line, `("S0", "S7")`. S7 `stage_hash` gains `max_image_pixels` (not the answer key or request hash: it only decides refusal).
4. Tests moved with it: `configure_process` fixture in `tests/stages/conftest.py` (test_facts x10, test_pool x1), root `tests/conftest.py` leak guard, vlm tests pass the limit.
5. Docs: `S0-integrity.md` (the brief's `S1-decode.md` does not exist), `S7-vlm.md`, `implementation-notes.md` (PM decision pending user review).

**Evidence.** Before: 3 failed, 579 passed. After (`-n 2`): `tests/stages tests/flags tests/vlm tests/dedup tests/concepts tests/gpu_pass` 2078 passed, 9 skipped; the earlier run that also held `tests/profile tests/fit` had 3825 passed, 1 error (the out-of-order scope, since fixed; `test_config_key_effect`, `test_evidence_hash_scopes` were in it and green). ruff check, ruff format --check, mypy clean on all changed files; eol_check clean.

**Mutants (scratch copy, 9 on changed lines, all KILLED):** M1 scope keeps the Pillow limit; M2 HEIF kept; M3 OpenCV threads restored to 1; M4 `InlinePool.close` skips the scope; M9 first scope to close restores; M5 `_pixel_limit` does not restore; M6 resize open ignores the call's limit (survived first, killed after adding `prep(big, 100, pixels=PIXELS).resized`); M7 hash omits the limit; M8 accepts 0.

**Research evidence.**

| Question | Source | Finding | Class |
|---|---|---|---|
| Where Pillow reads the limit | `PIL/Image.py:3577-3594`, installed 13.0.0 | `_decompression_bomb_check` reads the global: warn above N, error above 2N; called from `Image.open` and some plugins' load and seek paths | source-verified |
| What HEIF registration writes | `pillow_heif/as_plugin.py:240-253` | `register_open/save/save_all/mime/extensions` for `HEIF` | source-verified |
| Filter restore | stdlib `warnings.catch_warnings` | restores `filters` on exit | documented |
| OpenCV import-once | `docs/note/N125` | read at import, no setter | experiment (existing note) |

**Configuration audit** (`integrity.max_image_pixels`, now also read by S7).

| Value | Validated path | Validation | Example | Override and refusal tests | Class |
|---|---|---|---|---|---|
| VLM image pixel limit | `integrity.max_image_pixels` -> `VlmSettings.max_image_pixels` | int >= 1, not bool, absent refused (`VlmConfigError`); `prepare_image` refuses a non-int argument | `configs/curation.example.yaml:71` (89478485) | override: `test_vlm_settings_non_default_values_reach_the_settings` (333000), `test_s7s_..._settings` (333000), `test_vlm_image_pixel_limit_is_the_argument_and_a_wide_process_value_does_not_matter` (200000 refuses, 89478485 admits); refusal: 0, "many", True, 1.5, absent (`test_vlm_settings`), 0, True (`test_s7s_settings`), `test_vlm_image_pixel_limit_must_be_a_positive_integer` | configurable |
| S7 hash scope | `reads.py` `("S0","S7")`, `stage_hash` | `test_s7s_the_calibration_and_the_image_size_enter_the_stage_hash` | n/a | | protocol-bound |
| `_HEIF = "HEIF"` (analyse.py, tests/conftest.py) | | | | | artifact-bound (pillow_heif format name) |

**not_run:** `tests/router`, `tests/ground_truth`, `tests/storage`, `tests/embedding_eval` (no changed module; the root guard applies to them but was not exercised). The profile and fit trees were not re-run after the last `analyse.py` edit (no dependency).
**Noticed, not done:** `_header_size` and `_retry_truncated` swap Pillow globals and race between `InlinePool` threads (test double only); `concepts/kernels.py:101` sets `torch.set_float32_matmul_precision` process-wide; `prepare_image` now serialises concurrent preparation per process (lock across open, load, resize, encode; no speed-up claimed); the leaking-sequence test nests a pytest run (about 10 s).
**Merge note:** `profile/reads.py` change is the single `integrity.max_image_pixels` line, local to `t0123`'s `decision.*` edits.
