# T-012a follow-up: image formats a backend accepts unchanged, as a validated profile value

## Task brief

- **Task name:** T-012a follow-up, backend image formats (kind: feature)
- **Responsible role:** implementer (Claude Code, Sonnet 5.5; effort not set by the brief, not claimed)
- **R-IDs:** R-006 (S7 client), R-040 (dev machine first), R-007 (the gold set stays whole; option C of phase B refused)
- **Goal:** which image formats a backend takes unchanged is a validated per-backend profile value; `prepare_image` sends unchanged only a format in that list within `vlm.image_max_side`, every other decodable format as the role's re-encoded copy.
- **Done check:** the failing-before tests pass (a WebP within the cap is re-encoded when the backend lists no WebP), the named test sets pass through `test_slot.py`, ruff, ruff format, mypy clean, 3 to 8 mutants killed, the pre-mortem table below has a passing test per row.
- **Scope:** see "Files" below. **Out of scope:** any GPU, server or network call (phase B resumes later), `silver_cli` chunk handling, HEIC/AVIF decoding, other stages.
- **Budget:** Step 0 in 20 minutes; build 75 minutes, about 45 tool calls after approval.
- **Authorization:** the PM's message of 2026-11-13 (option A generalised; option C refused). No decision beyond it is claimed.
- **Constraints:** no Git writes; nothing under `.secrets/`; scratch under `.tmp/T-012a-formats/`, removed by explicit path before handoff.

## Step 0 (2026-11-13; every answer is "PM decision pending user review" until the PM replies)

### 1. Findings from the source (read, not yet changed)

- `prepare_image` (`vlm/images.py:70`) sends the original bytes when `within` the cap and `MIME_BY_FORMAT` knows the Pillow format (`JPEG PNG WEBP GIF MPO`); otherwise a copy in the role's format (`_encode`, JPEG gives PNG for alpha with `IMAGE_FORMAT_CHANGED`). Callers: `VlmClient._prepare` (`client.py:501`) and tests (`test_vlm_images.py`, `test_vlm_adapters.py`). `MIME_BY_FORMAT` is used only inside `images.py`; `Adapter.media_types` (anthropic: four types; gemini and openai_compatible: `None`) is a second, static check after preparation (`client.py:509`).
- Backends are declared in `vlm.backends.<name>` (`profile/model.py:~95-150`, parsed by `vlm/settings.py::_backend`, the loader reads every key through the existing owner rule `ReadRule("vlm.backends.*.**", bound=True)`, so no `reads.py` change). Image preparation values today are global (`vlm.image_max_side`, `vlm.image_resample`) or per role (`image.format`, `jpeg_quality`, `transport`).
- The preparation enters four hash scopes: `VlmClient._hash_doc` (request hash, role `image` block plus a `backend` block), `silver.py:232-260` (request fingerprint, same shape), `stage.py::backend_identity` (stage hash and answer ask key) and `stage.py:352` (ask key `image` block). A new value that changes the bytes sent must enter the backend parts of these, or a changed list would reuse stale hashes and answers.
- The request result does not record what was sent: `PreparedImage` (mime, width, height, resized, sha256) is dropped after `adapter.build`.
- Provider facts: Anthropic: "Claude supports JPEG, PNG, GIF, and WebP images (`image/jpeg`, `image/png`, `image/gif`, `image/webp`). Animations are unsupported, and only the first frame is used." (vision guide, read 2026-11-13). Gemini: "PNG `image/png`, JPEG `image/jpeg`, WEBP `image/webp`, HEIC `image/heic`, HEIF `image/heif`", GIF not listed (aistudio.google.com/docs/image-understanding, read 2026-11-13, through a summarising fetch). The local `llama-server` build `b12329`: WebP fails (`mtmd_helper_bitmap_init_from_buf: failed to decode webp buffer`, 10 lines in `.tmp/T-022a-teacher/server-b.err.log`, N171 build); JPEG and PNG decoded in phase A and B (22 of 22 non-WebP requests answered; PNG itself was not in a sent sample, so PNG is "documented by the server README (stb_image formats, N055)", not an experiment).

### 2. The key and the design

- **Key:** `vlm.backends.<name>.accepted_image_formats`: a non-empty list of unique names from the closed protocol-bound set `jpeg | png | webp | gif`, derived from `MIME_BY_FORMAT` (`MPO` is Pillow's name for a JPEG with an index segment, sent as `image/jpeg` today; it counts as `jpeg`). The whole value may hold the sentinel `deploy_required` (as `base_urls` does); a run refuses it. Absent, empty, repeated or unknown values are refused at profile load and again in `VlmSettings`.
- **Level, justified:** per backend, not per provider: the provider `openai_compatible` fronts engines with different decoders (`llama-server` takes no WebP here, others may), so a per-provider table would be a hidden default the profile cannot override; a deployment fact belongs to the deployment entry, like `dialect` and `thinking_off_wire`.
- **Behaviour:** `prepare_image(..., accepted: frozenset[str])`: unchanged only when `within` the cap and the source format's name is accepted; every other decodable format goes the existing re-encode path (role format and quality, no downscale below the cap, `IMAGE_FORMAT_CHANGED` note). Orientation, alpha and animation rules stay as they are (animated inputs are R-003 hard reasons earlier).
- **Cross checks (new, at load):** the role's `image.format` must be in the accepted list of its backend (else a role would send a format the backend refuses); every accepted format's media type must be in `adapter.media_types` when the adapter has one (anthropic). The PNG fallback for an alpha image under `image.format: jpeg` when `png` is not accepted raises `ImageError` for that image at run time (a recorded image failure, never a silent JPEG with a background colour).
- **Hash scopes:** add `accepted_image_formats` (sorted list) to `backend_identity`, to the `backend` block of `_hash_doc` and of the silver fingerprint. The prepared bytes change, so every request hash changes for a backend whose list differs; this is intended.
- **Record of what was sent:** a new optional field `image_sent` on `VlmResult` (default `None`: mime, width, height, bytes, resized), so existing constructors and tables are unchanged; the stage and silver tables are not extended (see Q4).
- **Examples:** main example: `main: deploy_required`; `cloud_claude: [jpeg, png, gif, webp]` (documented); `cloud_gemini: [jpeg, png, webp]` (documented; GIF is not listed, so it is re-encoded; HEIC/HEIF are documented but the client does not produce them). Dev example `main` (the local `llama-server`): `[jpeg, png]`, source the phase B log and N171 (class: experiment for WebP failing, documented for JPEG/PNG).
- **Notes (R-008):** N172 Anthropic image formats (documented), N173 Gemini image formats (documented), N174 `llama-server` b12329 image decoding (experiment: WebP fails; JPEG and PNG documented). Numbers assume N172 to N174 are free when I write them; if another worktree took them, I take the next free ones and say so.

### 3. Questions (ranked, each with my proposal; none blocks the build, the proposals are applied unless you answer otherwise)

1. **Key name and level:** `vlm.backends.<name>.accepted_image_formats`, per backend (reason above). *Alternative:* per provider table in code (hidden default, refused by section 5).
2. **Alpha fallback when `png` is not accepted:** runtime `ImageError` for that image, not a load refusal. *Alternative:* require `png` in every list whose role format is `jpeg` (stricter, rejects a valid dev list `[jpeg]` for gray-only sets).
3. **GIF in the Gemini list:** omit (not documented). A single-frame GIF would then be re-encoded for Gemini. *Alternative:* list it (undocumented: refused as an assumption).
4. **Record of what was sent:** the optional `VlmResult.image_sent` only, no new column in `vlm_calls` or the silver tables (those are tables of a later piece; the PM can ask for columns). *Alternative:* also add columns now (changes table schemas and their pins).
5. **Existing answers and calibrations:** the ask key and stage hash change for every backend, so all previous S7 answers (none exist outside smoke runs) are asked again; the calibration key does not contain the list (it keys on `image_max_side` and the source only), so a calibration made with WebP sent unchanged would still match: I add no field there (a calibration is per model, prompt and image size by VLM_VERIFIER_RULES; the sent format is not part of it) and note it. *Alternative:* add the list to the calibration key (changes the calibration file format).

### 4. Files I will change

`src/curation/vlm/images.py`, `settings.py`, `client.py`, `stage.py`, `types.py`; `src/curation/ground_truth/silver.py`; `src/curation/profile/model.py` (key and spec) and `rules.py` (the role-format cross rule), `contracts/schemas/profile.v0.schema.json` (regenerated by the project's generator); `configs/curation.example.yaml`, `configs/curation.dev.example.yaml`; docs: `docs/stages/S7-vlm.md`, `contracts/vlm-request.md`, `docs/rules/VLM_VERIFIER_RULES.md` (one line if it lists image preparation), `docs/implementation-notes.md`, `docs/note/N172` to `N174` and the note index; tests: `tests/vlm/test_vlm_images.py`, `test_vlm_settings.py`, `test_vlm_client.py`, `test_vlm_adapters.py`, `test_s7s_answers.py`, `ledger_child.py` and the fixtures that build a backend, `tests/profile/` rows, `tests/ground_truth/test_silver.py`.

### 5. Pre-mortem of the new code (how it could fail, and the test that must show it holds)

| # | Failure | Test that shows it holds |
|---|---|---|
| 1 | A JPEG (or PNG) source within the cap and listed is re-encoded needlessly | `prepare_image` returns the original bytes (`resized False`, same sha) for JPEG, PNG, MPO and (when listed) WebP, GIF |
| 2 | A listed format not in the list is sent unchanged (the phase B bug) | WebP within the cap with `accepted={jpeg,png}` returns a JPEG copy of the same size; a failing-before test |
| 3 | A PNG with alpha becomes a JPEG with a changed background | alpha PNG under role format jpeg and `png` accepted: PNG copy plus the warning; `png` not accepted: `ImageError`; opaque path unchanged |
| 4 | EXIF orientation lost or applied twice between the paths | an oriented JPEG: unchanged path keeps the EXIF bytes (as today); the re-encoded path (WebP with orientation, not accepted) has the orientation baked in, no EXIF, pixel size swapped |
| 5 | A digest or cache key ignores the new value | `_hash_doc`, silver fingerprint, `backend_identity`, `stage_hash` and ask key differ when only the list differs; equal when the list is the same set in another order |
| 6 | A role format the backend does not accept, or an adapter-rejected media type, loads | settings and profile refusal tests (role format not in list; `gif` for an anthropic backend is fine, a made-up type refused) |
| 7 | An absent, empty, repeated, unknown-name or non-list value loads or defaults silently | profile and `VlmSettings` refusal tests; the main example loads with the sentinel and a run refuses it |
| 8 | The list is accepted and ignored by another caller of `prepare_image` | the two tests that call it get the new argument (no default); a grep shows no other caller |
| 9 | The sent record is wrong or missing | `VlmResult.image_sent` equals the prepared mime, size and byte count for an unchanged and a re-encoded request through the client double |
| 10 | A sentinel value reaches a request | the `deploy_required` backend refuses before any send |

### 6. Unknowns and failure modes

The key-effect test (`test_config_key_effect.py`) may need a row for the new key; the digest-pin suite `test_t020b_pins.py` is about the A4 embedding pins and should not change, but I confirm by running it (the brief says to run the ones touching the changed keys); `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (not applicable, no such file). About 20 test sites build a backend dict and each needs the new required key. The profile schema regeneration command is read from the repository before use.

### 7. Plan and finish line

1. Notes N172 to N174 and index. 2. Profile spec, rule, examples, schema. 3. `VlmSettings` field and load checks. 4. `prepare_image`, client call, `image_sent`. 5. Hash scopes (client, silver, stage). 6. Tests (failing-before first), fixtures. 7. Docs. 8. Test sets once through `test_slot.py` with `-n 2`, lint, format, mypy, 3 to 8 mutants on a scratch copy, Configuration audit, cleanup, handoff. Finish line = the Done check.

## Configuration impact

New key `vlm.backends.<name>.accepted_image_formats` (model.py spec; `VlmSettings.BackendSettings.accepted_image_formats`; owner rule `vlm.backends.*.**`; examples: main example per provider, dev example `[jpeg, png]`; hash scopes above). Read, not changed: `vlm.image_max_side`, `vlm.image_resample`, `vlm.roles.*.image`.

## Steps and progress

- Step 0 written; approved by the PM with two changes (Q2 refused: no new per-image error mode, an unaccepted format takes exactly the existing re-encode path, alpha handling untouched; the smoke profile `configs/curation.dev.smoke.yaml` inherits the dev list, no edit needed).
- **Progress 1 (build, 2026-11-13):** source done: `vlm/images.py` (`IMAGE_FORMAT_NAMES` now in `profile/enums.py`, `FORMAT_NAME_BY_PIL`, `MIME_BY_NAME`; `prepare_image(..., accepted=)` required, unchanged only when listed and within the cap, otherwise the existing re-encode path with no new note), `vlm/settings.py` (`BackendSettings.accepted_image_formats` sorted tuple, `_image_formats` refuses absent/sentinel/empty/non-list/unknown/repeated, `_role_formats_accepted` refuses a role whose `image.format` is not listed: a configuration check, not a per-image error), `vlm/client.py` (passes the list, adapter media-type guard at construction, list in `_hash_doc`, `VlmResult.image_sent` = new `SentImage` in `types.py`), `vlm/stage.py` `backend_identity`, `ground_truth/silver.py` fingerprint, `profile/model.py` spec (Union list-or-`deploy_required`), examples (main: `deploy_required`; cloud_claude `[jpeg, png, gif, webp]`; cloud_gemini `[jpeg, png, webp]`; dev `[jpeg, png]`), schema regenerated with `python -m curation.profile.export --write`. Fixtures fixed: `test_vlm_images.py` helper, `test_vlm_adapters.py`, `ground_truth/test_silver.py` (double backend + a fingerprint row + an order-insensitivity row). New image tests appended (pre-mortem 1, 2, 3, 4, no-default). Baseline before my fixtures: `tests/vlm tests/profile tests/cli` pass; ground_truth first failed only through a long basetemp (Windows 259-char path), fixed by `.tmp/f/` short basetemp. Lessons: edit scripts must write LF (`open(..., newline="\n")`; `Path.write_text` made CRLF once, repaired with `eol_check.py --fix`); shell redirection into tracked files is blocked, so new test text goes through `.tmp/T-012a-formats/append.py`.
- Next: append client tests (`.tmp/T-012a-formats/new_client_tests.txt` after fixing imports `AnthropicAdapter`), settings rows (refusals, missing key, override), key-effect rows (`test_s7s_answers.py` change list, `test_vlm_image_max_side_in_config_hash` sibling), `test_config_key_effect.py` check, notes N172-N174 + index, docs (S7 doc, `contracts/vlm-request.md`, VLM_VERIFIER_RULES line, implementation-notes incl. the stale-calibration statement), run test sets once, ruff/format/mypy, mutants (3 to 8) on a scratch copy, audit, cleanup.

## Build record (2026-11-13)

### Result

`vlm.backends.<name>.accepted_image_formats` is a required, validated per-backend profile value. `prepare_image(..., accepted=)` sends the original bytes only for a listed format within `vlm.image_max_side`; every other decodable format takes the existing re-encode path (role format and quality, its own size, the existing alpha rule, no new note, no new per-image error: Q2 refused by the PM). Two configuration checks, never per-image: the role's `image.format` must be listed, and a listed format the provider adapter rejects is refused at construction. The list is in `_hash_doc` (request hash), `backend_identity` (stage hash and answer key) and the silver fingerprint; `VlmResult.image_sent` (`SentImage`: media type, size, bytes, resized) records what was sent. Examples: main `deploy_required`, `cloud_claude` `[jpeg, png, gif, webp]` (N172), `cloud_gemini` `[jpeg, png, webp]` (N173), dev `[jpeg, png]` (N174: experiment for the WebP refusal, documented for PNG through N055). `configs/curation.dev.smoke.yaml` inherits the dev list (no edit; `tests/cli` green). Calibration statement (PM-requested): a format change alters the model input for the images it re-encodes, so calibration evidence and answers produced before this change are stale for re-encoded images; the calibration key is unchanged (recorded in `docs/implementation-notes.md` and the S7 doc).

### Pre-mortem: how each case holds

| # | Failure | Test | Result |
|---|---|---|---|
| 1 | An accepted-format image is re-encoded needlessly | `test_vlm_image_a_listed_format_is_never_reencoded[jpeg/png/webp/gif]` (also alpha PNG; caps None, 1024, 64), `test_vlm_image_mpo_counts_as_jpeg_for_the_list` | pass |
| 2 | An unlisted format is sent unchanged (the phase B defect) | `test_vlm_image_a_format_the_backend_does_not_list_is_sent_as_the_role_copy[*]` (each format, each role format), `test_vlm_image_webp_within_the_cap_is_reencoded_when_the_backend_lists_no_webp`, client test `test_vlm_client_a_format_the_backend_does_not_list_is_sent_as_the_role_copy_and_recorded` | pass; the behaviour is also pinned by mutants M1 and M2 |
| 3 | A PNG under a `jpeg`-only backend differs from the old larger-image path | `test_vlm_image_png_under_a_jpeg_only_backend_takes_the_old_larger_image_path`: an opaque PNG equals an independent JPEG encode at the role quality, an alpha PNG stays PNG with the old note and keeps its alpha, an oversize alpha PNG follows the same rule, nothing raises | pass |
| 4 | EXIF orientation lost or applied twice | `test_vlm_image_orientation_unchanged_path_keeps_the_exif_and_the_reencoded_path_bakes_it_in` | pass |
| 5 | A digest ignores the list | `test_vlm_client_the_request_hash_holds_the_accepted_formats_as_a_set` (order-insensitive, set-sensitive), `test_vlm_accepted_image_formats_are_in_the_s7_config_hash`, `test_s7s_what_a_request_asks_is_part_of_the_answer_key[accepted_image_formats]`, silver fingerprint rows in `test_silver.py` (changes with the list; the same set in another order does not) | pass |
| 6 | A role format or an adapter-rejected type loads | `test_vlm_settings_refusal_names_the_key` row `["png","webp"]`, `test_vlm_client_a_listed_format_the_provider_api_does_not_take_is_refused_at_construction` | pass |
| 7 | An absent, empty, repeated, unknown, non-list or sentinel value loads or defaults | nine refusal rows and the missing-key row in `test_vlm_settings.py`; the profile spec (list or `deploy_required`) is exercised by every example-profile test | pass |
| 8 | Another caller ignores the list | `prepare_image` has the argument without a default (`test_vlm_image_the_accepted_list_has_no_default`); its callers are `VlmClient._prepare` and two test helpers | pass |
| 9 | The sent record is wrong | the client test asserts `image_sent` for a re-encoded and an unchanged request (media type, size, bytes, resized) | pass |
| 10 | A sentinel reaches a request | `_get` refuses the sentinel at settings load, before a client exists (refusal row) | pass |

### Configuration audit

| Operational value | Validated configuration path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Image formats sent as original bytes | `vlm.backends.<name>.accepted_image_formats` (`profile/model.py`: list or `deploy_required`; `BackendSettings.accepted_image_formats`) | non-empty, unique, names from `IMAGE_FORMAT_NAMES`, role format listed, adapter media types | main example (sentinel, `[jpeg, png, gif, webp]`, `[jpeg, png, webp]`), dev example `[jpeg, png]` | override: `test_vlm_settings` (`["webp","png","jpeg"]` gives the sorted tuple), client tests (WebP listed or not); refusal: nine rows | configurable |
| Format names and media types | `IMAGE_FORMAT_NAMES`, `FORMAT_NAME_BY_PIL`, `MIME_BY_NAME` | one agreement test | n/a | `test_vlm_image_the_format_name_tables_agree_with_the_profile_enum` | protocol-bound |
| Re-encode format, quality, cap, resample | unchanged: `vlm.roles.*.image`, `vlm.image_max_side`, `vlm.image_resample` | unchanged | unchanged | unchanged | configurable |

### Tests (each set run once on the same source; the final re-run covers the last edits)

- `tests/profile tests/cli tests/export/test_s9_settings.py tests/fit tests/ground_truth tests/router/test_s6_settings.py tests/vlm/test_vlm_ledger.py tests/vlm/test_vlm_secret.py tests/stages tests/concepts` (includes `test_config_key_effect.py`, `tests/ground_truth/test_t020b_pins.py`, the configs sweep, the smoke profile in `tests/cli`): 3163 passed, 5 skipped.
- `tests/apply tests/decision tests/dedup tests/embedding_eval tests/export tests/flags tests/review tests/router tests/storage`: 1658 passed, 4 skipped, 2 teardown errors of `tests/storage` (`moto_endpoint` thread check under `-n 2`); the four `range_reader` tests pass alone (4 passed): a timing flake of the storage fixture, unrelated.
- Final re-run after the last edit (imports moved to `profile/enums`, ruff format, docs): `tests/vlm tests/ground_truth/test_silver.py tests/profile tests/cli`: 2446 passed, 3 skipped in 516.75 s. After it, one test was strengthened (see M8) and run alone on the real tree: 1 passed; ruff, ruff format and `eol_check` clean on that file.
- **Mutants** (scratch copy `.tmp/m`, never in place; the 7 selected targets = `test_vlm_images.py`, `test_vlm_settings.py`, `test_silver.py`, three new client tests, the S7 answer-key test; baseline of the unmodified copy: 226 passed): M1 images unchanged only when NOT listed: KILLED; M2 images list ignored: KILLED; M3 repeated format accepted: KILLED; M4 role format need not be listed: KILLED; M5 client `_hash_doc` without the list: KILLED. M6 (`backend_identity` without the list), M7 (silver fingerprint without the list), M8 (adapter media-type guard inverted): the first script run stopped at M6 because ruff format had split that line; the pattern was fixed and M6 to M8 re-run: M6 `backend_identity` without the list: KILLED (1 failed, 225 passed); M7 silver fingerprint without the list: KILLED (1 failed, 180 passed); M8 adapter media-type guard inverted: first SURVIVED (226 passed): the refusal test only checked that construction raises, and the inverted guard raises too (for the wrong format). Fix: the test now matches `does not take image/gif` (the first listed format the patched adapter lacks) and also asserts a list inside the adapter's media types constructs; re-run of M8 on the scratch copy: KILLED (1 failed); real tree: 1 passed. Total 8 mutants, 8 killed (one after a test fix).
- `ruff check src tests`: All checks passed. `ruff format --check src tests`: 469 files already formatted. `mypy` on `src/curation/vlm`, `src/curation/profile`, `silver.py` and two test files: Success, no issues found in 41 source files. `eol_check.py`: clean. `python -m curation.profile.export --check`: no output, exit 0.
- Not applicable: `test_evidence_hash_scopes`, `test_json_depth` (absent in this tree).
- not_run: `tests/gpu_pass` (needs the GPU and models; no GPU in this task; it only reads the configs), any server, GPU or network call.
- Lessons: a script that rewrites a source file must write LF (`Path.write_text` on Windows made CRLF once; repaired with `eol_check.py --fix`); a long `--basetemp` breaks the ground-truth tests on Windows (259-character path limit), so `.tmp/f/` is used; a mutant tree under `.tmp/` needs the fixtures' `git ls-files` replaced by a walk (done in the scratch copy only).

## Handoff

- **Current status:** code, tests, examples, schema, docs and notes N172 to N174 are done; phase B (the silver rerun) is the PM's next message.
- **What was already done:** see Result and the pre-mortem table.
- **What the next agent must do:** rerun the same silver command and profile (`.tmp/T-022a-teacher/silver.yaml`); the dev list `[jpeg, png]` makes WebP gold images go out as JPEG copies. The scenario need not be rebuilt. The earlier 32 counted calls stay in the ledger (1928 left of 1960). Calibration evidence made before this change is stale for re-encoded images.
- **What must not be repeated:** sending a WebP as the original bytes to a backend that lists no WebP; adding a per-image refusal for unaccepted formats.
