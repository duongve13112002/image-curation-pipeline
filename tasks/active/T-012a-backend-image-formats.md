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

- Step 0 written; no source change yet; waiting for the PM's approval.
