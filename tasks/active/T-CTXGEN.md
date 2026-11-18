# T-CTXGEN: VLM-written concept text for folder-mode concepts without one (`create_context`)

## Task brief

- **Task name:** T-CTXGEN (R-011, R-013, R-006, R-001, R-031, R-008; decisions 326, 327, 328)
- **Responsible role:** developer (design and build)
- **Task difficulty and assigned model:** hard (new S3-adjacent stage, VLM role, provenance, resume); Claude Code, Opus 5.5 via `cli_worker.py`
- **Reasoning effort and reason:** high: new feature touching config, the VLM client, concept discovery and the manifest provenance
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Current status:** Step 0 (plan only; stop after it)
- **What was already done:** nothing; decisions 326 and 327 hold the agreed specification.
- **Expected output:** first turn: Step 0 in this file (unknowns, at most 5 questions with proposed answers, plan with a checkable finish line). Later turns: the build, after the PM forwards the approval.
- **Constraints and security cautions:** no `.secrets/`; no GPU, model download, network or paid call; CPU tests with labelled VLM doubles only; input roots are read only except the opt-in in-place mode of decision 326, which never overwrites an existing file.
- **What must not be repeated:** none yet.
- **Ignored evidence paths:** None (no review or audit brief).

### Agreed specification (decisions 326 and 327, user-approved)

1. Config `create_context`, default false. Free-style sources are not affected.
2. When true, a folder-mode concept folder that has neither a concept text file (`input.folder_mode.concept_text_file.names`, in the info tree when `info_root` is set, else in the folder) nor a mapping-CSV row gets a text written by the VLM. The mapping CSV wins over generation.
3. Inputs to the VLM: with a reference folder, the first k reference images (natural order, decodable stills); without one, the first m folder images in natural name order (decodable stills). k and m are two own keys under `create_context`, both default 3; `reference.max_images` is unchanged. The folder name is also sent and may be junk or wrong.
4. Output: the concept text-file format (line 1 keywords split by `keyword_separator`, the rest the description), in the folder name's language when the name is meaningful, else English. No per-language rule in source: the language choice is the model's, driven by the prompt.
5. Where it goes, two options: default writes nothing into input roots, stores the text under the data root and exports a mirrored `infor.txt` tree for the user to copy; opt-in writes the file in place (the info tree when `info_root` is set, else the dataset folder), never overwriting an existing file (skip and report).
6. A generated text is used like a real text file for embedding and scoring, marked `generated` in the concept report and the manifest provenance; reused on rerun unless the images, folder name, model or prompt change (stage idempotency, R-031).
7. The call goes through the existing VLM path (`vlm.backends`, `vlm.roles`) with its own role (for example `context_writer`), its own prompt, thinking off, its own call budget. Every VLM role binds its own backend; a role with no backend falls back to `vlm.backends.main`, an explicit user default reported in the run report (decision 327, applies to every role, also the existing `scorer` and `keyword_scorer`).

### Research required before code

- How S3 currently resolves concept text (text file, CSV, folder name) and where `info_root` is read: `src/curation/concepts/discover.py`, `src/curation/concepts/references.py`, `src/curation/concepts/run.py`, `docs/stages/S3-concept-scores.md`.
- How the VLM client and roles are configured and validated (`vlm.backends`, `vlm.roles`, prompt ids, call budget, structured-answer fallback): `src/curation/profile/model.py`, the VLM client package, `docs/rules/VLM_VERIFIER_RULES.md`, `docs/gpu-execution.md`.
- Where a free-text generation fits a client built for scoring (first-token logprobs versus a text completion); verify request parameters against the providers' documented API in the installed SDK versions and existing `docs/note/` entries.
- Stage state and resume conventions: `docs/execution.md`, contracts in `contracts/README.md`, how the manifest records concept provenance.

### Research evidence (Step 0, read this turn)

| Question | Answer | Source | Class |
| --- | --- | --- | --- |
| How S3 resolves concept text | `discover()` walks `input.folder_mode.precedence` (`text_file`, `csv`, `folder_name`); info tree first for the text file; `keywords_source` is one of `KEYWORD_SOURCES`; `content_digest` hashes folder, source, keywords, description | `src/curation/concepts/discover.py:33,486-609`, `docs/stages/S3-concept-scores.md:7` | source-verified |
| Where discovery runs | in the parent, `prepare_source()` before any S3 stage; no client there | `src/curation/concepts/run.py:174-225` | source-verified |
| `info_root`, reference selection | `input.sources[].info_root` (schema `profile/model.py:508`); references from the decode reference shards, natural order, `status ok` only, info tree's folder wins (`attach_references`) | `profile/model.py:495-551`, `discover.py:435` | source-verified |
| Text generation in the client | already exists: mode `generate` (`MODE_GENERATE`), output `json_schema` with `validate_response` gives `SCHEMA_INVALID` on a bad body; used by `relation_labeler` (S3 tree). No first-token or structured fallback applies to `generate` | `vlm/types.py:26-28`, `vlm/client.py:432-441,830-838`, S3 doc line 25 | source-verified |
| Images per request | ONE: `VlmRequest.image: bytes | None`, `BuildInput.image: PreparedImage | None`; k/m images need a client extension | `vlm/types.py:39-52`, `vlm/adapters/base.py:47-62`, `vlm/client.py:562-569` | source-verified |
| Role backend today | `vlm.roles.<r>.backend` is required (`_text`); roles in schema: `scorer`, `keyword_scorer`, `teacher`, `relation_labeler` | `vlm/settings.py:589-644`, `profile/model.py:1061-1066` | source-verified |
| Call budget | per backend, `vlm.budget_calls.<backend>` (decision 88), shared ledger; no per-role budget exists | `vlm/settings.py:404-415`, `configs/curation.example.yaml:526` | source-verified |
| Manifest provenance | the manifest has no provenance column today (`relative_path`, `remove`, `tags`, `uncertain`, optional extras) | `contracts/README.md:215-225` | source-verified |
| Multi-image request on OpenAI-style chat, Anthropic Messages, Gemini, `llama-server` | All four take several image parts in one user message, in order. Stated counts: Anthropic 600 / 128 MB / 8000x8000 px; OpenAI 1,500 / 512 MB; Gemini 3,600 / 20 MB inline (figures from a page using another request form: assumption for `generateContent`); llama-server `b12329` loops over every `image_url` part, one media marker each, no count limit, needs `--mmproj`. No SDK installed: adapters build JSON over urllib3 and send one image, image first then text. Anthropic advises an `Image N:` text label before each image | [N198](../../docs/note/N198-multi-image-requests.md) | source-verified (Anthropic, adapters), documented (OpenAI, Gemini, llama-server), assumption (Gemini limits) |
| How S8 `decisions.tags` maps a tag back to its concepts | It does not after the fact: `_compose` (`decision/policy.py:365-393`) adds `book.tags_of(concept)` for the own concept, the kept candidate concepts and (with `add_parent_tag`) parents, then `book.distinct` folds them to canonical text; `decisions` stores only `tags` (`decision/tables.py:30`). `TagBook` maps a folded keyword to a spelling, not to the concepts that gave it to one occurrence. S8 reads the S3 concept rows (`decision/inputs.py:321`), so `keywords_source` is at hand there | `src/curation/decision/policy.py`, `tags.py`, `inputs.py`, `tables.py` | source-verified |

**Design changes from build step 1.** (a) `generated_tags` is computed in S8, inside `_compose`, where the giving concepts are known: a tag is generated when every concept that gave it to this occurrence has `keywords_source: generated`; `decisions` gains a `generated_tags` column (S8 contract and digest pins too, not only S9), propagated to cluster members like `tags`, and S9 copies it. (b) The bounding limit of a multi-image request is bytes (and the llama-server context), not image count: the client checks the summed prepared image bytes against a per-backend profile value before sending (new key in Configuration impact, name fixed in the build). (c) The prompt contract places an `Image N:` text part before each image (Anthropic advice), so `BuildInput` carries ordered parts, not one image plus one text.

### User approval (decision 330, 2026-11-19)

Implementation command given; Q1 to Q5 approved as proposed in Step 0 (role backend absent or null -> `main`, reported; S3 refuses while generation is unfinished; always-written `generated_tags`; a file byte-equal to the stored text stays `generated`; `input.folder_mode.create_context` with one multi-image `generate` request). Design changes (a)-(c) above stand.
| Decisions 326-328 | absent from this worktree's `tasks/DECISIONS_INDEX.md` (base `e32b843`); the spec above is the source; `recall.py search` found nothing | grep, recall | source-verified |
| `test_evidence_hash_scopes`, `test_json_depth` | do not exist in this repository (glob `tests/**`); `tests/profile/test_config_key_effect.py` exists | Glob | source-verified |

## Step 0

### Unknowns and failure modes

- Provider behaviour for several images in one request (count limit, ordering, `file_url` with N paths, `llama-server` mtmd support): unresearched; a backend that drops or rejects extra images must fail visibly, never silently describe one image.
- Junk or wrong folder names: the prompt tells the model the name may be junk and to trust the images; the language choice is the model's (no detector in source). A wrong-language or off-topic text is a model error only a live gold check can measure (`not_run` until the user authorizes a dev-machine run).
- Malformed answer: non-JSON, schema mismatch, empty keyword after trim/NFC/case-fold dedup, a keyword holding `keyword_separator` or a line break (would not round-trip to the text-file format). All structural checks, no content rule; recorded per folder with a status, never repaired.
- Refusal, 4xx, budget stop, outage: per-folder audit row; budget/outage leaves the block uncommitted and the stage reports `stopped` (tree-stage pattern).
- Folder with 0 usable images (all corrupt or animated): no call, problem `generated:no_usable_image`, folder name applies.
- Race in in-place mode: a text file appears between plan and write; a link or junction in the target path; object-store input (no exclusive create): each is a skip-and-report or a refusal, never an overwrite.
- Provenance loss: after an in-place write or a user copy of the export, the folder has a real file; without a rule it reads as `text_file`.

### Questions (ranked, each with a proposed answer)

1. **Decision 327 form.** Proposal: `vlm.roles.<r>.backend` may be absent or `null`; both mean `vlm.backends.main`; every run report that builds a client (S7, tree, context) lists each defaulted role; refused naming both keys when `vlm.backends.main` does not exist. The schema keeps refusing an unknown backend name.
2. **S3 with generation unfinished** (budget stop, pending folders). Proposal: S3 refuses, naming the pending count and `run concept_context`; never a silent fall-back to the folder name. A folder whose answer failed for good (`schema_invalid`, `refused`, re-asks spent) takes the folder name with problem `generated:<status>` and a counted warning.
3. **Manifest provenance shape.** Proposal: a new always-written column `generated_tags` (`list<string>`, subset of `tags` that no non-generated concept gave to that occurrence; `[]` otherwise) plus counts in `export_report`; contract and digest-pin change. Alternative dropped: an optional `export.extra_columns` entry (easy to miss).
4. **A real file equal to a generated text.** Proposal: when a folder's text file has exactly the bytes the stage stored for that folder (sha256), the concept stays `keywords_source: generated` (so copying the export in or an in-place write recomputes nothing and keeps provenance); a user-edited file becomes `text_file`.
5. **Key location and request shape.** Proposal: `input.folder_mode.create_context` (folder mode only), and k/m images in ONE multi-image `generate` request (client gains `images`), after provider notes. Dropped: a contact-sheet mosaic in one image (smaller pixels per image, a layout the model was not asked about).

### Design proposed (and the narrower one dropped)

**Proposed: own resumable stage `concept_context` before S3, multi-image JSON-schema generation, discovery reads its table.**
- **Stage.** Entry `curation.concepts.context.run_concept_context(store, settings, client, run_id=...)`, run after S0/S2-independent decode (needs only the decode index and reference shards) and before S3. Targets = folders `discover()` would give `folder_name` with no CSV row and no text file present (reuses `discover`, so the CSV-wins rule has one implementation). Shards: per source, blocks of `create_context.block_folders` targets in natural folder order; state per (stage, shard, stage hash, input digest). **Per-folder key** = sha256(folder path, folder name, image origin, ordered `content_id`s of the chosen images); **stage hash** = role values (prompt id and template hash, schema hash, max_tokens, sampling, reasoning, image settings), `vlm.image_max_side/resample`, k, m, backend `model_id` + `model_revision` (never base URL), code version. A rerun reuses any committed row with the same key and stage hash, so adding a folder never repays others (R-031).
- **Request.** Role `context_writer`: mode `generate`, reasoning `off` (refused otherwise), output `json_schema` schema `concept_context.v0`: `{"keywords": [string, minItems 1], "description": string, "language": string}` (`language` is evidence for the report only). Prompt `prompts/concept_context_v0.md`: folder name verbatim, "may be junk or wrong", write in the folder name's language when it is a meaningful name, else English. Client: `VlmRequest.images: tuple[bytes, ...]` (and `image_paths`), adapters emit N image parts in order, request hash covers every image digest, one ledger call per request. Without logprobs nothing changes: `generate` uses no first-token score and no structured fallback; a backend that drops `output.format` (PARAM_UNSUPPORTED warning) still has its text parsed and schema-checked.
- **Parse and refusal.** JSON schema, then `split_keywords`-style trim/NFC/fold dedup; a keyword with the separator or a line break, or none left: status `unserializable`/`no_keyword`, re-asked up to `create_context.failed_reasks`, then folder name with the problem. Serialized text = keywords joined by `keyword_separator`, newline, description: the concept text-file format, stored as bytes with its sha256.
- **Discovery.** `discover(..., generated=Mapping[folder, GeneratedText])`: at the `folder_name` slot of `precedence` a generated text applies first; `KEYWORD_SOURCES` gains `generated`; text-file bytes equal to the stored text keep `generated` (Q4). Concept report lists `generated` concepts with images used, language field, model and prompt id.
- **Export and in-place (separate idempotent step `export_concept_context`).** Default `export`: `<data_root>/<create_context.export_dir>/<source_id>/<concept folder>/<concept_text_file.names[0]>` plus `context_export.json` (folder, file, sha256); byte-equal files skipped; only files listed in its own JSON are ever removed. `in_place`: target folder = info tree folder when `info_root` is set, else the dataset folder; resolved path contained in that root (existing `paths.py` containment), refused when any segment is a link or junction; any `names` file present -> skip and report; write a temp file in the same folder, `os.link` it to the final name (fails if it exists, never overwrites), unlink temp; object-store input refused for `in_place`.
- **Manifest.** S9 writes `generated_tags` (Q3); `export_report` counts generated concepts and tags.

**Dropped (narrow):** generation inside S3 `prepare_source` with one contact-sheet image per folder and a line-format free-text answer parsed by line splitting: no resume per folder, mixes an HTTP client into the GPU scheduler, and a weaker parse.

### Plan (build turns, after approval)

1. Research notes: multi-image requests for the three adapters and `llama-server` (installed versions, primary docs), S8 tag-to-concept mapping; record in `docs/note/`.
2. Decision 327: optional role backend -> `main`, `RoleSettings.backend_defaulted`, report lines in S7, tree and context reports; tests for every role.
3. Client multi-image (`images`, adapters, hash, memo) with doubles; S7 single-image path unchanged byte for byte (digest-pin suites).
4. Schema, example profile, dev profile: `create_context` block, `context_writer` role, prompt and schema files.
5. `concept_context` stage + discovery `generated` source + concept report; S3 refusal when unfinished.
6. Export / in-place step; S9 `generated_tags`; docs (S3, contracts, execution, implementation-notes).

**Finish line (checkable):** with `create_context.enabled: false` every existing digest-pin test passes unchanged; with it true, a labelled VLM double run on a tiny fixture produces a `generated` concept, a mirrored `infor.txt` export, an in-place write that refuses an existing file and a link, a rerun with zero calls, a recompute after one image or the prompt id changes, `generated_tags` in the manifest, the decision-327 report line for each of the 5 roles; every Configuration-impact row has an override and a refusal test; ruff and the test sets below are green.

**Test sets for the build:** every test importing a changed module (`tests/vlm/`, `tests/concepts/`, `tests/profile/`, `tests/export/`, `tests/decision/` as touched); the configs sweep; `tests/profile/test_config_key_effect.py`; the digest-pin suites (contract and manifest change). `test_evidence_hash_scopes` and `test_json_depth` do not exist here (confirmed).

### Configuration impact

| Key | Type, default | Classification | Example and dev profile | Override test | Refusal test |
| --- | --- | --- | --- | --- | --- |
| `input.folder_mode.create_context.enabled` | bool, `false` | configurable | both | true generates | missing key, non-bool |
| `...create_context.reference_images` (k) | int >= 1, 3 | configurable | both | k=1 sends 1 reference | 0, missing |
| `...create_context.folder_images` (m) | int >= 1, 3 | configurable | both | m=2 sends 2 images | 0, missing |
| `...create_context.output` | `export` or `in_place`, `export` | configurable | both | `in_place` writes, never overwrites | other value; `in_place` on object store |
| `...create_context.export_dir` | filename under data root, `context-export` | configurable | both | other name used | path, `..`, link outside |
| `...create_context.block_folders` | int >= 1, example value | configurable (resume grain) | both | 1 vs 4 same rows | 0 |
| `...create_context.max_calls` | int >= 0 or `ask_user` | configurable (own budget, besides `vlm.budget_calls`) | both (`ask_user` in example) | cap 1 stops cleanly | sentinel refuses every call |
| `...create_context.failed_reasks` | int >= 0, example value | configurable | both | 0 never re-asks; 1 re-asks once | negative |
| `vlm.roles.context_writer.*` (full role block; mode `generate`, reasoning `off`, output `json_schema`, schema `concept_context.v0`, prompt `concept_context_v0`, `max_tokens` and sampling `design_required`) | RoleSpec | configurable | both | non-default sampling and prompt id change the stage hash | reasoning on, mode not `generate`, image null, unknown prompt or schema id |
| `vlm.roles.<every role>.backend` absent or null -> `vlm.backends.main` (decision 327) | optional str | configurable (user default) | example shows one defaulted role | absent uses `main`, reported | no `main` backend; unknown name |
| `vlm.backends.<n>.max_request_image_bytes` (name provisional, build step 1 change b) | int >= 1, per backend | configurable | both (example values from N198, labelled) | a smaller cap refuses a 3-image request before any call | 0, missing |
| `decisions.generated_tags` / manifest `generated_tags` | `list<string>`, always written | protocol-bound (contract) | | `generated` concept gives a listed tag; a tag also given by a `text_file` concept is not listed | null row refused by the reader |
| `vlm.budget_calls.<backend>` | existing | configurable | unchanged | shared ledger counts context calls | sentinel refuses |
| `input.folder_mode.concept_text_file.names[0]`, `keyword_separator` | existing, read | configurable | unchanged | other name/separator in export and serialization | (existing) |
| Retained literals | `generated` (keywords source), stage names, role name `context_writer`, schema id `concept_context.v0` | protocol-bound / artifact-bound | | | |
| `main` as fallback backend name | decision 327 | protocol-bound (user decision) | | | |

## Steps

- Step 0 written (research table, questions, design, plan, Configuration impact). Next: stop for PM approval.
- Build step 1 (research): N198 written and indexed (6 public pages, llama.cpp source at tag `b12329`); S8 tag composition read. Both open rows answered; design changes a-c recorded; no source, config or test edit.
- Next: wait for `BẮT ĐẦU IMPLEMENTATION T-CTXGEN`, then plan step 2 (decision 327). `not_run`: live multi-image smoke on llama-server (no GPU authorized); line-by-line re-read of the llama.cpp source and the Gemini limits for `generateContent`.

### Build turn 1 (plan steps 2-4)

**Pre-mortem (high-risk: architecture, request hashing).**
1. A new `RoleSettings` field leaks into the S7 stage hash and answer key (`stage._plain(role)` walks every dataclass field; `fit/run.py` `asdict(role)`), so every stored answer is re-asked: the defaulted flag lives on `VlmSettings`, never on `RoleSettings`.
2. The multi-image branch changes the single-image wire body or the request hash of S7: the one-image path keeps its own code and the hash doc gains a key only for the `images` form.
3. `request_hash` is a calibration binding (contracts/vlm-request.md rule 5); per-image digests in it would make every scoring request unique: the `images` form is refused outside mode `generate`, so no calibrated request ever carries digests.
4. The byte cap is checked after the ledger draw, so a refused request still spends a call: it is checked right after image preparation, before any build or draw.
5. A role with no backend silently binds `main` where `main` does not exist, or a report hides the default: both the loader rule and `VlmSettings` refuse naming `vlm.roles.<r>.backend` and `vlm.backends.main`; `VlmSettings.role_backends()` gives the report lines.

**Research evidence (turn 1, re-read in this worktree).**

| Question | Answer | Source | Class |
| --- | --- | --- | --- |
| Request hash content | `_hash_doc` (role, prompt id, mode, max_tokens, image settings, sampling, logprobs, reasoning, output, backend identity, extra_body, header names, dropped); no image bytes and no prompt text; computed in `_result` | `vlm/client.py:516-559,842-844` | source-verified |
| Image preparation and memo | `_prepare` runs `prepare_image` through `PreparedMemo.get(data, key, ...)` per request, before the build loop and before the ledger draw (`_draw` at line 660) | `vlm/client.py:562-595,605,660` | source-verified |
| Image part builders | openai_compatible `_message`: one `image_url` part (data URI or `file_url` path) then one text part; anthropic: one `image` block (base64) then text; gemini: one `inlineData` part then text | `adapters/openai_compatible.py:121-136`, `adapters/anthropic.py:76-88`, `adapters/gemini.py:67-77` | source-verified |
| Role and backend settings | `RoleSettings.backend` from `_text(vlm.roles.<r>.backend)` (required); backends built only for the roles asked; every runtime reader uses `RoleSettings.backend` (`stage.py`, `tree/plan.py`, `fit/collect.py`, `fit/cal_inputs.py`, `silver.py`) | `vlm/settings.py:138-168,589-644`, grep | source-verified |
| What S7 hashes of a role | `stage_hash` `_plain(dict(v.roles))` and `ask_key_of` `_plain(role)` walk every `RoleSettings` field; `backend_identity` lists backend fields explicitly | `vlm/stage.py:387-434,489-497` | source-verified |
| Profile schema of a role | `contracts/schemas/vlm_role.v0.schema.json` requires `backend` (string, minLength 1); `RoleSpec` validates against it; `profile.v0` is generated from it (`curation.profile.export`, drift test) | schema file lines 8-23, `profile/roles.py:173-221`, `tests/profile/test_schema_export.py:57` | source-verified |
| Cross rules reading a role's backend | `roles_bound_to_backends`, `role_sampling_allowed`, `generate_role_logprobs` (`role.get("backend")`); `reads.py:359` (key-effect read rules) | `profile/rules.py:89-251`, `profile/reads.py:359` | source-verified |
| Backend schema | `_backend()` obj in `profile/model.py:145-220`; settings `_backend()` in `vlm/settings.py:344-449` | source | source-verified |
| Roles in schema | `scorer`, `keyword_scorer`, `teacher`, `relation_labeler` | `profile/model.py:1061-1066` | source-verified |
| S7 summary and its CLI line | `StageSummary` built at the end of `run_adjudication`; rendered by `cli/outcome.py` `from_adjudication` (`Outcome.lines`) | `vlm/stage.py:724-858`, `cli/outcome.py:175-208` | source-verified |
| Tree report | `concepts/tree/run.py` `TreeReport` (out of this turn's scope: `src/curation/concepts/**`) | `tree/run.py:102-178` | source-verified |

**Steps (turn 1).**
- Step 2 (decision 327): `vlm/settings.py` `_role_backend` (absent or null -> `DEFAULT_BACKEND` = `profile.reads.DEFAULT_ROLE_BACKEND` `main`), `VlmSettings.defaulted_roles` + `role_backends()` (not a `RoleSettings` field: pre-mortem 1); refusal names `vlm.roles.<r>.backend` and `vlm.backends.main`. Profile: `vlm_role.v0` `backend` optional and nullable, `profile.v0` regenerated (`python -m curation.profile.export --dir contracts/schemas --write`); rules `roles_bound_to_backends`, `role_sampling_allowed`, `generate_role_logprobs` and `reads._bound_stages` resolve through `role_backend_name`. S7: `StageSummary.role_backends`, `cli/outcome.py` `role_backend_lines` on every S7 outcome. Tree and context reports: turn 2 (concepts scope).
- Step 3 (multi-image): `VlmRequest.images`/`image_paths`/`image_labels`, `BuildInput.images` of `LabelledImage`; each adapter emits label text part then image part per image, prompt last; the one-image code path is unchanged. `_check_images` refuses the form outside mode `generate`, with `image`, with a missing or blank label, or a wrong `image_paths` length. `_check_size` (every request, before build and ledger draw) raises `RequestTooLarge`. Request hash: `images: [{label, sha256}]` added only for the ordered form. `VlmResult.images_sent`. Final key name: **`vlm.backends.<n>.max_request_image_bytes`** (sum of prepared bytes before base64).
- Step 4 (schema and profiles): `input.folder_mode.create_context` {enabled, reference_images, folder_images, output, export_dir, block_folders, max_calls, failed_reasks} with an upgrade hint; role `context_writer` (`ROLE_STAGE` S3); rules `context_writer_role` and `context_in_place_on_paths` (only while enabled); `CONTEXT_PROMPT_ID`, `CONTEXT_SCHEMA_ID`, `CONTEXT_OUTPUTS` in `profile/enums.py`; `contracts/schemas/concept_context.v0.schema.json`; `prompts/concept_context_v0.md` + README entry (label `Image <n>:`, placeholder `folder_json`). Example: block with `enabled: false`, `context_writer` with `backend: null` (the one defaulted role shown), cap `deploy_required` on main and EXAMPLE values on the cloud backends; dev: cap 16 MiB EXAMPLE, `max_calls: 20` EXAMPLE, role sampling and `max_tokens`.
- Lint, format, mypy (Windows and `--platform linux`): clean. Next: suite counts, mutants.

**Checks (turn 1).** All pytest through `tools/agent-workflow/test_slot.py`, `-n 2`, basetemp `.tmp/cg1/bt`.

| Command (test paths) | Result |
| --- | --- |
| `tests/vlm tests/profile` (run 1) | 2 failed, 3092 passed, 3 skipped (869 s): `test_roles.py::...missing_is_refused[backend]` (backend is optional now, decision 327) and `test_schema_export.py::...one_derived_role_definition` (count 4 -> 5 roles); both tests updated |
| the two fixed files + `test_ctxgen_profile.py`, `test_ctxgen_client.py`, `test_config_key_effect.py` | 732 passed |
| `tests/cli tests/decision tests/fit tests/ground_truth tests/concepts`, router `test_refitfix_sentinel.py` `test_s6_schemas.py`, `tests/export/test_s9_stage.py`, dedup/fit/embedding_eval/gpu_pass pin suites (run 2) | 2910 passed, 1 skipped: digest pins unchanged |
| client and adapter tests after the last `client.py` edit (a comment moved above `if many:`) | 271 passed |
| `ruff check src tests tools` / `ruff format --check src tests tools` | `All checks passed!` / `788 files already formatted` (`experiments/` does not exist) |
| `mypy` / `mypy --platform linux` | `Success: no issues found in 582 source files` (both) |

Runs 1 and 2 ran on bytes that differ from the final ones only by that comment move.

**Mutants** (`.tmp/cg1/mutrun.py`: the mutated module is loaded from scratch by an import hook, no tree copy; in-process, no xdist):

| # | Mutation | Killed by |
| --- | --- | --- |
| m1 | cap `>` -> `>=` | `byte_cap_refuses_before_any_count_and_admits_the_exact_limit` |
| m2 | label dropped from the hash entries | `request_hash_follows_every_image_its_order_and_its_label` |
| m3 | `if many:` -> `if False:` (no image digests) | same hash test |
| m4 | openai label part removed | `images_go_in_one_request_as_label_then_image_in_order` |
| m5 | null backend no longer defaulted | `role_without_a_backend_binds_main_and_is_reported[null-scorer]` |
| m6 | rule reads `role.get("backend")` | `role_backend_absent_or_null_needs_vlm_backends_main[scorer-null]` |
| m7 | context rule runs while disabled | `context_writer_shape_is_refused_while_enabled[reasoning.mode-on]` |
| m8 | cap ignores the one-image form | `byte_cap_...` |

8/8 killed (m3 first errored on a fragment ruff had rewrapped; re-run on the new fragment, killed). `not_run`: live multi-image request on llama-server or a cloud API (no GPU or paid call authorized); effect tests of the `create_context` values (turn 2, the step does not exist yet).

**Configuration audit (turn 1 keys; tests in `tests/profile/test_ctxgen_profile.py` = P, `tests/vlm/test_ctxgen_client.py` = V).** Override tests here prove the value loads and reaches settings; the effect of each `create_context` value on the step is turn 2 (marked).

| Key | Validated config | Example / dev | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| `input.folder_mode.create_context.enabled` | `Bool` | `false` / inherited | P `overrides_load[enabled]`; rule tests enable it | P `bad_values[enabled]` ("yes"), `missing_key[enabled]` | configurable |
| `...reference_images` | `integer(min=1)` | 3 / inherited | P `overrides_load[reference_images]` (1); effect: turn 2 | P 0, missing | configurable |
| `...folder_images` | `integer(min=1)` | 3 / inherited | P (2); effect: turn 2 | P 0, missing | configurable |
| `...output` | `enum(export, in_place)` | `export` / inherited | P (`in_place`); effect: turn 2 | P `overwrite`, missing; P `in_place_is_refused_on_an_object_store_input` | configurable |
| `...export_dir` | `Str(kind=filename)` | `context-export` / inherited | P (`my-context`); effect: turn 2 | P `a/b`, `..` | configurable |
| `...block_folders` | `integer(min=1)` | 8 EXAMPLE / inherited | P (1); effect: turn 2 | P 0 | configurable (resume grain) |
| `...max_calls` | `integer(ASK, min=0)` | `ask_user` / 20 EXAMPLE | P (0), `ask_user` accepted in a template; effect: turn 2 | P -1, missing | configurable |
| `...failed_reasks` | `integer(min=0)` | 1 EXAMPLE / inherited | P (0); effect: turn 2 | P -1 | configurable |
| `create_context` block | `obj` with `_added` hint | both | n/a | P `missing_create_context_block_names_the_upgrade` | configurable |
| `vlm.roles.context_writer` | `RoleSpec` + rule `context_writer_role` while enabled | full role, `backend: null` / `max_tokens` 256, sampling | P `shipped_context_writer_loads_enabled`; V adapter and client tests run the role | P reasoning on, other prompt id, other schema id, `json_object`, image null, `structured_answer`; off: not refused | configurable |
| `vlm.roles.<r>.backend` absent or null (decision 327) | schema optional+nullable; `_role_backend`; rule `roles_bound_to_backends` | example `context_writer: null` | V `binds_main_and_is_reported` x5 roles x2 forms; P `absent_or_null_needs_main` first half | V `without_a_main_backend_is_refused` x5; P same x5 x2; V/P unknown name and `""` | configurable (user default) |
| `vlm.backends.<n>.max_request_image_bytes` | `integer(DEP, min=1)` + `_int(..., 1)`, upgrade hint | main `deploy_required`, Claude 90000000, Gemini 14000000 EXAMPLE / main 16777216 EXAMPLE | P loads 1234; V cap = total admits, one-image form capped | P 0, missing (hint); V over cap: `RequestTooLarge`, 0 sent, 0 counted | configurable |
| `DEFAULT_ROLE_BACKEND = "main"` | `profile/reads.py`, used by `vlm/settings.py` | | | | protocol-bound (decision 327) |
| `CONTEXT_PROMPT_ID`, `CONTEXT_SCHEMA_ID`, `CONTEXT_OUTPUTS`, `ROLE_STAGE["context_writer"]` | `profile/enums.py`, `reads.py` | | | | artifact-bound / protocol-bound |
| Label `Image <n>:` | the prompt contract (`prompts/README.md`), passed by the caller; the client holds no label text | | | | protocol-bound (prompt contract) |

### Build turn 2 (plan step 5, export half of step 6)

**Pre-mortem (write into input roots, contract).** 1. In-place write overwrites a user file in a race: temp file then `os.link` (fails on an existing name), any `names` file present is a skip. 2. A link or junction redirects the write: the folder's `realpath` must equal root realpath + folder, and no segment may be a symlink. 3. Enabling changes S3 digests while disabled: `create_context` is never in an S3 stage hash; a generated text reaches S3 only through the content digest. 4. A changed k or m repays every folder: k, m are not in the stage hash; the per-folder key holds the chosen images. 5. S3 silently uses the folder name while generation is unfinished: `generated_texts` refuses with the pending count.

**Research evidence (turn 2, re-read).**

| Question | Answer | Source | Class |
| --- | --- | --- | --- |
| Discovery loop, text-file reader | `discover` precedence loop, `_read_text_of` returned (keywords, description) only; now also the winning raw bytes | `concepts/discover.py:486-700` | source-verified |
| S3 entry | `prepare_source` calls `discover` once, before any model work | `concepts/run.py:174-249` | source-verified |
| Block resume pattern | `store.resume_check(stage, shard, hash, digest)`, `commit_shard`, `_Stop` leaves the block uncommitted | `concepts/tree/run.py:181-260`, `compute.py:66` | source-verified |
| Decodable stills | decode `files.parquet` `relative_path, content_id, folder, status` (`ok`) | `decode/tables.py:23`, `concepts/inputs.py:122` | source-verified |
| References | `ConceptReferences.images` natural order, `origin` dataset/info tree | `discover.py:199,435-483` | source-verified |
| Input view and links | the view refuses a key resolving outside its root (links included) | `storage/keys.py:205` (seen in a test run) | experiment |
| S8 tag composition | `_compose` (7 callers), `TagBook`, `DECISIONS_SCHEMA`; not changed this turn | `decision/policy.py:365-473`, `tables.py` | source-verified |

**Steps (turn 2).**
- New `src/curation/concepts/context.py`: `ContextSettings` (strict; `hash_view` from raw profile values so S3 computes the same stage hash without a client), `check_role`, `plan_source` (targets from `discover`: `folder_name`, no description, no `text_file:`/`csv:` problem), per-folder key, `committed_rows` pool (block indices form a prefix), `run_concept_context` (blocks of `block_folders`, `max_calls` own cap, `failed_reasks` in-run re-asks, statuses `schema_invalid`/`refused`/`provider_rejected`/`unserializable`/`no_keyword`/`no_usable_image`), `ContextReport.lines()` (decision 327 line per role, per generated folder: images used, origin, language, model, prompt id), `generated_texts` (S3 refusal), `export_concept_context` (`export` mirror + `context_export.json`, `in_place` temp + hard link).
- `discover(..., generated=)`: `GENERATED` in `KEYWORD_SOURCES`; at the `folder_name` slot an `ok` text applies, a failed one gives the folder name with `generated:<status>`; a text file byte-equal to the stored text stays `generated`. `ConceptsSettings.create_context` (None when the mapping has no block). `prepare_source` reads `generated_texts` when enabled.
- Design change (d): k and m left the stage hash (the per-folder key holds the chosen images), so a changed k or m recomputes only the folders whose images change.

### Build turn 3 (S8/S9 `generated_tags`, CLI, docs, mutants)

**Steps (turn 3).**
- S8: `TagBook(generated=)` + `is_generated`, `_compose` returns the generated subset (a giver with real text makes a tag real), `Decision.generated_tags`, `_flagged` carries it, `apply_verdict` keeps a held tag's mark and never marks an added one; `DECISIONS_SCHEMA` last column; `DecisionInputs.generated_concepts()`; salt `decisions.policy.v8`. S9: required manifest column after `uncertain`, builder and reader subset/null/type checks, report counts, `export.v4`. Tests added in `test_s8_policy.py`, `test_s9_manifest.py`, `test_s9_stage.py`. Next: CLI wiring.

**Checks (turn 2).** `tests/concepts/test_ctxgen_stage.py` 23 passed; `tests/concepts tests/profile/test_config_key_effect.py tests/cli/test_decide_population.py` on the final bytes: **542 passed** (393 s). `ruff check src tests tools`: clean after `--fix` on the two new files (3 fixes: import order, 2 x UP012); `ruff format`: 3 files reformatted, then clean. `mypy` / `mypy --platform linux`: `Success: no issues found in 583 source files`. Mutants: `not_run` (step budget spent).

### Finish turn (turn 4, worker finish)

**Progress (turn 4).** (1) The 5 failures fixed: S8 pin moved on purpose (policy salt v7 -> v8, `sha256:ed72a29c...` -> `sha256:d68d957a...`, nothing else changed it), 2 help tests and the profile-mode test (`context-export` has an empty profile-mode tuple, allowed by name), the disabled-mode CLI test was wrong (exit 4, the labelled S4/S5 doubles report unfitted phases `not_run`, as in the sibling test; no code change). (2) ruff, format, mypy (both platforms) clean. (3) End-to-end CLI test `tests/concepts/test_ctxgen_cli_e2e.py`: real S0/S1 decode, real S2 with the labelled adapter doubles (tiny local model files), real `concept_context` and `context-export`, loopback VLM double. Code change found by it: the step is listed after S2 in `cli/compose.py` (report order = run order). (4) N189 -> N198 done in the 11 files that cite the multi-image note (`gemini.py` and `adapters/openai_compatible.py` too); the three N189 mentions left in this file describe the rename; the TAD66K N189 is untouched. (8) Docs: S3 doc, `contracts/README.md` (3 rows), `docs/execution.md`, `docs/implementation-notes.md`.

**Plan (3 lines).** (1) Fix the 5 known failures (S8 hash pin moved on purpose by salt v7 -> v8, two help tests, profile-mode test, disabled-mode CLI test), then ruff/format/mypy. (2) End-to-end CLI test with the labelled S2 factory and a labelled VLM double; N189 -> N198 renumber in the listed files only. (3) Remaining test sets one command at a time, Configuration audit, 5-10 mutants on a scratch copy, docs at acceptance, Handoff.

**Checks (turn 4, final bytes; pytest through `test_slot.py`, `-n 2`, basetemp `.tmp/cg4/bt`).**

| Command (test paths) | Result |
| --- | --- |
| `tests/decision tests/export tests/apply tests/cli tests/concepts tests/review tests/router tests/flags tests/fit tests/ground_truth` | 4049 passed, 5 skipped |
| `tests/vlm` | 918 passed, 1 skipped |
| `tests/profile` (includes `test_config_key_effect.py`, the configs sweep, `test_ctxgen_profile.py`) | 2247 passed, 2 skipped |
| `tests/dedup tests/embedding_eval tests/gpu_pass tests/stages tests/storage tests/flags` (digest-pin suites) | 2222 passed, 19 skipped |
| `ruff check src tests tools` / `ruff format --check src tests tools` | `All checks passed!` / `792 files already formatted` |
| `mypy` / `mypy --platform linux` | `Success: no issues found in 583 source files` (both) |

The new end-to-end test `tests/concepts/test_ctxgen_cli_e2e.py` ran inside the concepts set (also alone: 1 passed). Not run: the full suite (PM group run), live multi-image smoke, a manifest built from a CLI run (the S8/S9 `generated_tags` tests are unit tests on labelled tables: `test_s8_policy.py` x4, `test_s9_manifest.py`, `test_s9_stage.py`).

**Mutants** (`.tmp/cg4/mut.py`: scratch copy of `src`, `-o pythonpath=<scratch>`; the first run, before the pythonpath fix, loaded the worktree source and survived everything, so it was discarded):

| # | Mutation | Result |
| --- | --- | --- |
| m1 | `_compose`: a generated giver marks the tag real (inverted) | killed: `test_a_tag_is_generated_only_when_every_concept_that_gave_it_here_is_generated` |
| m2 | `apply_verdict`: keep the mark of the tags NOT held | killed: `test_a_keep_verdict_keeps_the_generated_mark_of_a_held_tag_and_never_marks_an_added_one` |
| m3 | `max_calls`: `room < len(ask)` -> `<=` | killed: `test_max_calls_stops_cleanly_and_ask_user_refuses_every_call` |
| m4 | in-place realpath-equals check inverted | killed: `test_in_place_writes_never_overwrites_and_keeps_generated_provenance` |
| m5 | manifest subset check off | killed: `test_generated_tags_are_copied_from_the_decisions_and_must_be_a_subset_of_tags` |
| m6 | `_check_generated` null-row check off | survived, equivalent: every path reaches `check_manifest`'s own null-row check (`manifest.py:198,214,297`) first; the redundant guard is defence in depth |
| m7 | byte-equal text file becomes `text_file` | killed: same in-place test |
| m8 | `failed_reasks`: `<` -> `<=` | killed: `test_an_unserializable_answer_is_reasked...[1-4]` |
| m9 | `_flagged` drops `generated_tags` | killed: `test_a_doubt_kept_flagged_carries_the_generated_tags_of_the_later_rules` |

8 killed, 1 equivalent survivor.

**Configuration audit (turn 4).** Every Configuration-impact row has its override and refusal tests as listed in the turn 1 audit table (profile keys, role, backend default, byte cap) and in turn 2 (effect tests in `test_ctxgen_stage.py`: k/m `test_image_counts_k_and_m...`, `output`/`export_dir` `test_export_mirrors...` and `test_in_place...`, `block_folders` and sampling `test_a_changed_prompt_id_or_sampling...`, `max_calls` `test_max_calls_stops_cleanly...`, `failed_reasks` `test_an_unserializable_answer...`, `enabled` `test_s3_refuses_while_a_target_waits_and_disabled_changes_nothing`; refusals `test_bad_create_context_values_are_refused`, `test_a_missing_create_context_key_is_refused`, `test_in_place_refuses_an_object_store_root`). New rows:

| Key or constant | Validated config | Example / dev | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| manifest and S8 `generated_tags` | `DECISIONS_SCHEMA` last column; `manifest_schema`; reader `_check_generated` | n/a (not a user value) | `test_generated_tags_are_copied_from_the_decisions...`, `test_s9_stage` report counts, `test_a_tag_is_generated_only_when...` | null row, missing column, non-subset: `test_generated_tags_are_copied...`; unknown generated concept: `test_a_generated_concept_the_run_does_not_have_is_refused` | protocol-bound (contract) |
| mode `context-export` | `PROFILE_MODES` `()`; gate `create_context.enabled` | n/a | `test_ctxgen_cli_e2e.py` (export mirror, `in_place`, rerun), `test_ctxgen_cli.py` | disabled: both files (`create_context.enabled is false`, exit 1) | protocol-bound |
| step `S3 concept_context` (label), `decisions.policy.v8`, `export.v4` | code constants | n/a | pin `test_numeric_stage_hash_matches_94a11e0`, `test_s9_stage` code-version test | n/a | artifact-bound |
| `.ctxgen.tmp` temp-file suffix, `context_export.json`, `concept_context.parquet` | file names | n/a | in-place and export tests | n/a | protocol-bound |

No retained literal in the changed path is a `defect`. The `NAME`, tiny-model sizes and vector widths in the e2e test are `test-only`.

### Fix round 1 (review snapshot `63fb767`, findings F1-F6, G2, G3, doc note 5; fresh worker)

**Plan (Step 0, approved scope).** (1) RCA and class audit below, then the code fixes F1 (export set = what S3 reads as `generated`), F2 (settled-row rule: paid answers committed, unsettled rows re-asked on the next run; client-side size/image errors are per-folder statuses), F3 (`TagBook.only_generated`), F4 (temp handling), F5 (profile rule), S7 size-cap row retryable. (2) Probes P1-P4 reversed into `tests/concepts/test_ctxgen_fixes.py`, F3/F5/S7 tests, docs (F6, G2, G3, notes 5 and 6). (3) Test sets one at a time, lint, mypy, 3-10 mutants, audit rows, Handoff.

**RCA (one root cause per finding).**
- F1: the export step selected rows by "committed and key current" (`generated_texts`), a set built for the Q4 byte-equal lookup, not by "what S3 reads as `generated`"; nothing re-applied CSV precedence before writing. Fix: export exactly the folders whose discovery with the generated texts gives `keywords_source: generated` (current targets, plus byte-equal files at the `text_file` slot), so precedence has one implementation (`discover`). A CSV row added later wins at discovery, so the folder is neither written nor indexed.
- F2: the block was the only commit unit and every error path inside it was `_Stop` (no commit), so answers paid in the block before a stop were lost; `RequestTooLarge`/`ImageError` come from one folder's own images but were classed as stage-wide. Fix: a row is *settled* when `ok`, `no_usable_image`, or a paid failure with `reasks >= failed_reasks`; when `max_calls` cannot cover a re-ask round after something was paid, the block is committed with its current rows and the stage reports `stopped`; on the next run a committed block holding unsettled rows is run again, reusing the settled rows and re-asking only the rest (stored `reasks` and `attempts` carried on). `RequestTooLarge` and `ImageError` become per-folder statuses `request_too_large` / `image_error`, committed; they cost no paid request (the cap is checked before the ledger draw), so a stage run re-checks them (a raised cap gets an answer), while S3 treats them as failed for good (folder name with `generated:<status>`). `max_calls` counts requests that reached the provider. This also makes `failed_reasks` effective without a stage-hash entry: raising it turns exhausted failures unsettled, S3 refuses until the stage re-asks.
- F3: the turn-3 worker could not decide where a verdict tag "came from" and chose the narrow "held tags only" rule (PM-pending); the approved Q3 definition was not applied to added tags. Fix: `TagBook.only_generated(fold)`; a verdict tag is generated when held and marked, or not held and every book concept holding its fold is generated. The PM-pending verdict rule is removed.
- F4: the temp open/write sat outside the `try/finally`, the temp name was pid-only, and only `FileExistsError` of `os.link` was handled. Fix: write inside the `try`, `unlink(missing_ok=True)` in `finally`, pid + random token, other `OSError` of `os.link` -> `refused` with the reason.
- F5: the profile schema checks `precedence` values, not order; `is_target` assumes `folder_name` is last. Fix: a profile rule refusing `create_context.enabled: true` unless `folder_name` is last (any other order would make a folder with a text file or CSV row a target).
- F6/G2/G3/note 5: documentation not aligned with the code (wording, column order, slot of `generated`).

**Class audit.**
1. Per-item failure paths in this task's changes: `_block_rows` budget stop before the first round (nothing paid: no commit, correct); budget stop before a re-ask round (paid: was discarded -> now committed, F2a); `_classify` `RequestTooLarge`/`ImageError` (was stage stop, re-paid every run -> per-folder status, F2b); shared-ledger `BudgetExhausted`, outage, provider stop status mid-block (stage-wide, block not committed, bounded by `block_folders`: kept, tree-stage pattern, documented as a design choice in implementation-notes); `MalformedResponse`/4xx (per-folder, committed). Config changes that should re-ask: `failed_reasks` (now re-asks via the settled rule, verified by test), `max_request_image_bytes` (context: re-checked each run; **S7: verified** `classify` mapped `RequestTooLarge` to `ST_FAILED/CLIENT_ERROR` (final, stored, `vlm/stage.py:550`), and the cap is in no S7 hash (`backend_identity`, `stage.py:397-413`); this task introduced the cap for S7 (turn-1 deviation 2), so it is fixed: retryable `ST_UNADJUDICATED/CLIENT_CONFIG`, never stored, no stage stop; a resume re-checks it for free).
2. Writers of generated text: the stage writes only under the data root (no precedence concern); `export` and `in_place` both go through the F1 selection; the in-place writer also skips any existing text-file name. Discovery's Q4 branch only reads.
3. Setters of `generated_tags`: `_compose` (every giver generated: matches Q3), `_flagged` (carries the later rule's set), cluster propagation (same `decide`), `apply_verdict` (F3, now Q3), `_review`/reject (`()`, no tags). S9 copies.

**Progress.** (1) Code fixes done: F1-F5, S7 retryable cap, G2 (`VlmSettings.role_backend_line`, one wording), stage-wide stop after a paid answer also commits (closes the reviewer's "not a finding" risk). Deviation from the minimal F1 fix: a stored text that S3 no longer reads as `generated` is listed in a new `ExportReport.superseded` (and the CLI lines) instead of vanishing silently; the in-place test's `zz` (user file) moved from `skipped` to `superseded`. (2) Tests `tests/concepts/test_ctxgen_fixes.py` (P1-P4 reversed + stop-after-paid, client-side statuses, stale temp, no-hard-link), F3/F5/S7 rows; first run 188 passed + S7 52 passed; ruff, format, mypy both platforms clean; `profile.v0.schema.json` regenerated in scratch and applied (byte-equal). Docs: S3, contracts (column order, statuses, Q3 wording), notes 2, 4, 5, 6, both example profiles. Next: test sets, mutants, audit, Handoff.

**Configuration audit (fix round 1, rows touched).**

| Key or rule | Validated config | Example / dev | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| `create_context.failed_reasks` (now also decides which committed failures are settled) | unchanged schema | both, comment unchanged | `test_a_reask_round_out_of_max_calls...` (1 -> 2 re-asks a spent failure, S3 waits meanwhile) | existing negative refusal | configurable |
| `create_context.max_calls` (counts requests that reached the provider) | unchanged | both, comments say "requests" | same test (cap 2 commits the paid block; cap 3 asks only the rest), `test_max_calls_stops_cleanly...` | existing (`ask_user`, -1) | configurable |
| `vlm.backends.<n>.max_request_image_bytes` (context: per-folder `request_too_large`; S7: retryable) | unchanged | unchanged | `test_one_oversized_folder_gets_its_own_status...` (cap raised -> answered), S7 `classify` row | existing (0, missing) | configurable |
| rule `context_precedence_folder_name_last` | `profile/rules.py`, listed in `profile.v0.schema.json` | shipped `precedence` ends with `folder_name` | `test_ctxgen_folder_name_must_be_last_in_precedence_while_enabled` (other order with name last loads) | same test (`folder_name` first refused while enabled) | safety-bound (spec item 2) |
| statuses `request_too_large`, `image_error`, `not_asked`; `ExportReport.superseded`, `reasons`; temp suffix `.<pid>.<uuid4 hex>.ctxgen.tmp` | code constants | n/a | `test_ctxgen_fixes.py` | n/a | protocol-bound |

No retained literal in the changed path is a `defect`; the sizes and handler states in `test_ctxgen_fixes.py` are `test-only`.

**Checks (fix round 1; `test_slot.py`, `-n 2`, basetemp `.tmp/cf1/bt`; import origin asserted: worktree `src`).**

| Command (test paths) | Result |
| --- | --- |
| `tests/concepts tests/decision tests/export tests/cli tests/review tests/apply tests/router tests/fit tests/ground_truth tests/flags` | 4058 passed, 5 skipped, **1 failed** (`test_ctxgen_cli_e2e.py`: expected `skipped` for a user file, now `superseded` by F1, an intended change); test updated, rerun 1 passed |
| `tests/vlm` | 919 passed, 1 skipped |
| `tests/profile` (`test_config_key_effect.py`, configs sweep, schema export) | 2248 passed, 2 skipped |
| `tests/dedup tests/embedding_eval tests/gpu_pass tests/stages tests/storage` | 1970 passed, 19 skipped |
| final bytes (after a comment-only move in `context.py`): `test_ctxgen_fixes.py test_ctxgen_stage.py test_ctxgen_cli.py test_ctxgen_cli_e2e.py` | 36 passed |
| `ruff check src tests tools` / `ruff format --check src tests tools` | `All checks passed!` / `793 files already formatted` |
| `mypy` / `mypy --platform linux` | `Success: no issues found in 583 source files` (both) |

No hash, salt or code version moved (S8 stays `decisions.policy.v8`, unmerged), so the digest pins did not need to change; they ran inside the sets above. `not_run`: the full suite (PM group run), and anything live (no GPU or provider call allowed).

**Mutants** (`.tmp/cf1/mut.py`, scratch copy of `src` (about 5 MB), `-o pythonpath=<scratch src>`): 10/10 killed; control (no mutation) 30 passed.

| # | Mutation | Killed by |
| --- | --- | --- |
| m1 | export ignores the S3 reading (`if False`) | `test_a_csv_row_added_later_is_never_overridden_by_the_export_step` |
| m2 | a stop after a paid answer raises (no commit) | `test_a_reask_round_out_of_max_calls_commits_the_paid_answers...` |
| m3 | a paid failure is always settled | same |
| m4 | `RequestTooLarge`/`ImageError` stop the stage | `test_one_oversized_folder_gets_its_own_status...` |
| m5 | S3 waits for a client-side refusal | same |
| m6 | an unheld verdict tag is never generated | `test_a_keep_verdict_marks_a_tag_generated_by_the_q3_definition` |
| m7 | temp file not removed | `test_an_in_place_write_failure_leaves_no_file_in_the_input_root` |
| m8 | link `OSError` not caught | `test_a_filesystem_without_hard_links_is_reported_as_refused` |
| m9 | precedence rule inverted | `test_ctxgen_folder_name_must_be_last_in_precedence_while_enabled` |
| m10 | S7 too-large stored as `CLIENT_ERROR` | `test_s7s_every_error_class_has_one_recorded_verdict` |

### Fix round 2 (delta re-review of `f600a28`, findings RR1-RR3, all P3; approved scope, decision 330)

**Plan (Step 0, 3 lines).** (1) RR1 remove a superseded folder's mirror file in `export` mode (contained, link-refusing), RR2 waves of at most the remaining room, RR3 real errno reasons and `open` failure as `refused`. (2) Regression tests in `test_ctxgen_fixes.py`, notes, 3+ mutants. (3) Test sets one at a time, lint, mypy, Handoff.

**RCA (S31).**
- RR1: the F1 fix made the export step decide by "what S3 reads as `generated`" for what it writes and indexes, but only for new writes; nothing reconciled files an earlier run had already written. Other writers with the same gap: the in-place writer (never removes, by design: it wrote into an input root, the user owns the file; a superseded folder is never written, so no new file appears); **the same gap remains for a mirror file whose stored text is no longer `ok` or no longer current (stage hash change)**: the index drops it, the file stays. Not fixed (the brief names superseded folders only; it needs a mirror-tree sweep): `Noticed, not done`.
- RR2: `max_calls` was reserved per planned request, not per request that reaches the provider; the F6 counting change fixed `budget.sent` but the room check still used `len(ask)` and no test fixed either. Fix without a second image preparation: send at most `room` requests per wave, so a free refusal leaves its slot to the next wave. Other counters: the `rep.calls_sent` report counter counts attempts by design (documented); the S7 ledger draws only after the client-side checks (read in round 1); no other counter in this task's changes.
- RR3: one handler per exception class was written for the case the test double covered (`os.link` without hard links), not for the set of `OSError` the two calls can raise. Same gap elsewhere: the export-mode `open_writer` path uses the storage layer's own errors (raised, under the data root, not a user-share case); the `mkdir` of the info tree in `_write_in_place` (a read-only info root) still raises raw: `Noticed, not done`.

**Checks (fix round 2; `.tmp/cf2/run.sh`: `test_slot.py`, `-n 2`, `-rs`, basetemp `.tmp/cf2/bt`; import origin: worktree `src`).**

| Command (test paths) | Result |
| --- | --- |
| `tests/concepts tests/cli` (import `context.py` / `outcome.py`) | 637 passed |
| `tests/fit tests/router tests/stages tests/vlm tests/decision tests/export` | 3203 passed, 2 skipped (`test_pass.py:666` Windows file-name characters; `test_vlm_secret.py:79` no symlink privilege): both `not_run` |
| final bytes (after `ruff format` and the notes edit): the four ctxgen files | 43 passed, 0 skipped |
| `ruff check` / `ruff format --check` (3 changed py files) | `All checks passed!` / `3 files already formatted` |
| `mypy` / `mypy --platform linux` | `Success: no issues found in 583 source files` (both) |

No profile key, comment, hash input or digest moved: `test_config_key_effect.py`, the configs sweep and the digest pins were not rerun (`not_run`, not needed). The link test uses a junction on Windows (no privilege), a symlink elsewhere; the POSIX branch is `not_run` here.

**Mutants** (`.tmp/cf2/mut.py`, scratch copy of `src`, `-o pythonpath=<scratch src>`): 4/4 killed.

| # | Mutation | Killed by |
| --- | --- | --- |
| M1 | no removal of the superseded mirror file (`if False`) | `test_a_superseded_folders_mirror_file_from_an_earlier_export_is_removed_never_an_input`, `test_a_superseded_mirror_file_that_is_a_link_is_refused_and_its_target_kept` |
| M2 | `budget.sent += len(order)` (RR2 counting reverted) | `test_max_calls_counts_only_requests_that_reached_the_provider_across_blocks` (+ the room test) |
| M3 | `open` failure not caught | `test_a_temporary_file_that_cannot_be_created_is_refused_with_its_reason_and_leaves_no_file` |
| M4 | no wave limit (`order = order`) | `test_the_room_check_reserves_no_slot_for_a_refusal_the_client_makes_for_free`, `test_a_block_with_more_requests_than_room_sends_the_room_and_keeps_the_rest_for_the_next_run` |

**Configuration audit (fix round 2, rows touched).** `create_context.max_calls`: validated and example rows unchanged; override test now also `test_max_calls_counts_only_requests_that_reached_the_provider_across_blocks` (cap 1 covers one paid request next to a free refusal); refusal tests unchanged (`ask_user`, -1); class `configurable`. `create_context.export_dir` (removal path): same key, override test `test_a_superseded_folders_mirror_file...` (default dir; the existing export test covers an override). New `ExportReport.removed` and the `refused` reasons: protocol-bound. No retained literal is a `defect`.

## Handoff

**Fix round 2 (re-review findings RR1-RR3, all P3). Uncommitted.** RR1: `_remove_stale_mirror` (export mode, contained, link-refusing, listed `removed`); RR2: waves of at most the room left (new tests kill the `len(order)` mutant); RR3: `_refuse` with errno name and message, `open` failure is `refused`. Tests in `tests/concepts/test_ctxgen_fixes.py`; notes 4 and 5 updated; counts and mutants in `Fix round 2` above.

- **Current status:** all three fixed with regression tests; 0 failures; lint, format, mypy clean; 4/4 mutants killed.
- **What was already done:** see `Fix round 2` RCA, checks and mutants.
- **What the next agent must do:** commit with the round 1 changes; run the PM group suite and one CI run; STATUS notes of round 1 still stand.
- **What must not be repeated:** do not delete files in an input root; do not remove a mirror file without the contained-path and link check; do not reserve `max_calls` room for a request the client refuses for free.
- **Noticed, not done:** a mirror file whose stored text is no longer `ok` or current stays in the tree (index drops it); `_write_in_place` `mkdir` of a read-only info root raises raw; `from_context_export` detail line does not count `superseded`/`removed`.

**Fix round 1 (fresh worker; findings of review snapshot `63fb767`). Uncommitted.**

| Finding | Fix | Regression test (fails with the fix reverted: mutant) |
| --- | --- | --- |
| F1 | export/in-place write and index only folders S3's discovery (with stored texts) reads as `generated`; others listed `superseded` | `test_ctxgen_fixes.py::test_a_csv_row_added_later_is_never_overridden_by_the_export_step[in_place/export]` (m1) |
| F2a | settled-row rule; a stop after a paid answer commits the block, next run asks only unsettled rows; `failed_reasks` raise re-asks | `::test_a_reask_round_out_of_max_calls_commits_the_paid_answers...` (m2, m3), `::test_a_stage_wide_stop_after_a_paid_answer_commits_it` |
| F2b | `RequestTooLarge`/`ImageError` -> per-folder `request_too_large`/`image_error`, re-checked free each run, S3 reads failed for good | `::test_one_oversized_folder_gets_its_own_status...` (m4, m5), `::test_a_client_side_refusal_is_a_per_folder_status...` |
| F3 | `TagBook.only_generated`; Q3 rule in `apply_verdict` (PM-pending verdict rule removed) | `test_s8_policy.py::test_a_keep_verdict_marks_a_tag_generated_by_the_q3_definition` (m6) |
| F4 | write inside `try`, unlink own temp in `finally`, pid + uuid token, other `os.link` `OSError` -> `refused` with reason (CLI line) | `::test_an_in_place_write_failure_leaves_no_file...` (m7), `::test_a_stale_temporary_file...`, `::test_a_filesystem_without_hard_links...` (m8) |
| F5 | profile rule `context_precedence_folder_name_last` | `test_ctxgen_profile.py::test_ctxgen_folder_name_must_be_last_in_precedence_while_enabled` (m9) |
| F6 | "requests, not transport attempts" in both profiles, model comment, S3 doc, notes | docs |
| G2 | one wording `VlmSettings.role_backend_line` (S7, context) | `test_ctxgen_client.py` line updated, context tests |
| G3, note 5, note 6 | contracts column order and Q3 wording; notes 2, 4, 5, 6 | docs |
| Class audit lead (S7 cap) | S7 `classify`: `RequestTooLarge` -> retryable `unadjudicated/CLIENT_CONFIG`, no stop | `test_s7s_stage.py::test_s7s_every_error_class_has_one_recorded_verdict` (m10) |

- **Current status:** every finding fixed with a regression test; RCA and class audit above; test sets, lint, mypy and mutants below (`Checks (fix round 1)`).
- **What was already done:** see `Fix round 1` RCA, class audit and Progress; deviation: `superseded` list (reason in Progress); the reviewer's "not a finding" (stage-wide stop mid-block discards paid answers) is fixed too by the same settled-row rule.
- **What the next agent must do:** re-review the delta only (`context.py`, `discover` untouched, `policy.py`/`tags.py`, `rules.py`, `vlm/stage.py`, `vlm/settings.py`, `cli/outcome.py`, tests, docs); log in STATUS that the turn-3 PM-pending verdict rule is replaced by decision 330 Q3 (F3) and that S7 too-large rows are now retryable; commit.
- **What must not be repeated:** do not commit a block on a stop when nothing in it was paid; do not hash `failed_reasks` or the byte cap into the stage hash (the settled rule covers them without repaying); do not delete a temp file the writer did not create; everything in the turn 1-4 lists.

**Turn 4 (finish turn), worker build 4. Uncommitted; everything the brief listed is done.**

- **Current status:** all five known failures fixed; lint, format, mypy (both platforms) clean; end-to-end CLI test passes; every test set above has 0 failures; mutants 8 killed + 1 equivalent; docs updated (S3, contracts, execution, implementation-notes); N198 renumber done.
- **What was already done (turn 4):** see `Progress (turn 4)`. One code change besides tests and docs: `cli/compose.py` lists the `S3 concept_context` step after S2 (report order only; `needs` unchanged).
- **What the next agent (PM / reviewer) must do:** review once (high-risk: architecture and request hashing: two reviewers, pre-mortem above); log in STATUS "PM decision pending user review": (a) a verdict keeps a held tag's generated mark and never marks a tag it adds, (b) k and m out of the stage hash, (c) the byte cap applies to the one-image S7 form; commit; run the PM group suite.
- **What must not be repeated:** do not run mutants without `-o pythonpath=<scratch src>` (pytest's `pythonpath = ["src"]` loads the worktree source otherwise); do not build the e2e on the S2 double of `cli_doubles.py`; everything in the turn 1-3 lists.

**Noticed, not done:** two wordings of the decision 327 line (`ContextReport.lines` vs `outcome.role_backend_lines`); a `score` run with `create_context.enabled: true` on the smoke profile is refused only deep in the VLM client for `vlm.image_resample: design_required` (a correct refusal, not named upfront by `check_mode`); `contracts/README.md` `decisions` row lists `generated_tags[]` next to `tags[]` though it is the last column.

**Turn 3 (S8/S9 `generated_tags`, CLI wiring), worker build 3. Stopped at the step budget; uncommitted.**

- **Current status:** S8 and S9 `generated_tags` and the CLI wiring are built. Not finished: 5 failing tests, ruff, the end-to-end CLI finish line, the N198 renumber, docs, the audit and the mutants.
- **What was already done (turn 3):** see `Build turn 3` Steps. Also: `cli/compose.py`: `Runners.concept_context`/`context_export`, `run_context_stage` (owns the client and closes it after any outcome), step `S3 concept_context` (needs `S2 gpu_pass`; S3 needs it) only while enabled, with `VlmSettings` built at plan time so a refusal comes before any write; mode `context-export` (`PROFILE_MODES` `()`, refused while disabled). `cli/outcome.py` `from_context` (stopped -> `not_run`) and `from_context_export` (a refused link counts as `sub_not_run`). `TreeReport.role_backends` (the turn-1 decision 327 item). Tests: `tests/concepts/test_ctxgen_cli.py` (wiring through doubles), `cli_doubles.py` doubles. Verdict rule (PM decision pending user review, still to log in STATUS by the PM): a verdict keeps a held tag's generated mark and never marks a tag it adds.
- **Checks on the bytes before the last two edits:** `tests/decision tests/export tests/cli` + both ctxgen concept files: **5 failed, 526 passed**. `ruff check src tests tools`: 1 error (fixable, line 24 of a new test file); `ruff format --check`: 6 files would be reformatted. mypy: `not_run`.
- **What the next agent must do:** (1) Fix the 5 failures: `test_s8_settings.py::test_numeric_stage_hash_matches_94a11e0` (deliberate pin move: salt `decisions.policy.v7` -> `v8` for the new column; update the pinned hash and say so); `test_curate_mode_position.py::test_empty_command_line_and_help` and `test_curate_units.py::...help...` (new mode `context-export` in the help text); `test_curate_units.py::test_every_profile_mode_named_by_a_command_mode_exists_in_the_profile_table` (`()` for `context-export`; either allow an empty tuple in the test or map it to a profile mode); `test_ctxgen_cli.py::test_disabled_...` (read the failure). (2) `ruff check --fix` and `ruff format` on the changed files, then mypy both platforms. (3) Run the remaining test sets (`tests/apply` imports `export.manifest`: the required column changes `manifest_schema`; `tests/concepts`, `tests/vlm`, `tests/profile`, configs sweep, `test_config_key_effect.py`, `review` tests that build `TagBook`). (4) End-to-end CLI finish line: the real `concept_context` refuses without a current S2 (`ConceptsInputError: S2 is not current`), so the CLI test needs the labelled S2 factory of `tests/concepts/c_helpers.py` (`run_pass(..., factory=factory_for(plan))`) as the `gpu_pass` runner, then real `concept_context` + real `context-export`; S8/S9 `generated_tags` through the manifest. (5) N189 -> N198 for the multi-image note in `configs/curation.example.yaml` (lines 478, 501, 523), `configs/curation.dev.example.yaml:175`, `src/curation/vlm/**`, `profile/model.py`, `prompts/README.md`, this file; never the TAD66K N189. (6) Docs: S3 doc, `contracts/README.md` (`decisions.generated_tags`, manifest column, report counts, `concept_context` table, `keywords_source: generated`, `context-export` mode), `docs/execution.md`, `docs/implementation-notes.md` (deviations of turns 1-3). (7) Configuration audit rows for `generated_tags` and `context-export`; mutants for turns 2-3 (none run yet).
- **What must not be repeated:** do not make `concept_context` need only S0/S1 (it reads the S2 reference shards); do not build the real CLI e2e with the S2 double of `cli_doubles.py` (it commits nothing); everything in the turn 1-2 lists.

**Pre-mortem additions (S8/S9 mislabel a tag).** 1. A tag given by a real and a generated concept marked generated: `_compose` records every giver with real text (`real` set by fold), tested. 2. `max_tags` cuts a tag but its generated mark stays: the subset is taken from the cut list, tested. 3. A kept doubt (`_flagged`) drops the mark: it carries `rest.generated_tags`, tested. 4. A verdict invents a mark: only held tags keep it, tested. 5. An old S8 shard without the column read by S9: salt v8 and `export.v4` force recompute; the builder refuses a missing column. 6. A hand-edited manifest whose `generated_tags` is not a subset of `tags`: builder and reader refuse, tested. 7. Different spellings of one keyword: comparison by `TagBook.fold`.

**Noticed, not done:** two wordings of the decision 327 line (`ContextReport.lines` vs `outcome.role_backend_lines`); a `score` run with the smoke profile and `create_context.enabled: true` is refused for `vlm.image_resample: design_required` (a correct refusal, but `check_mode("score")` does not name it upfront).

**Turn 2 (plan step 5, export half of step 6), worker build 2.**

- **Current status:** step 5 built and tested; step 6 export/in-place built and tested; S8/S9 `generated_tags`, contracts, docs, note renumber, mutants NOT done (step budget). Uncommitted.
- **What was already done:** see Build turn 2 above; tests in `tests/concepts/test_ctxgen_stage.py` cover: generated concept read by S3, rerun zero calls, S3 refusal, disabled path unchanged, k/m effect per folder, sampling and template bytes recompute, `block_folders` 1 vs 8 reuse, `max_calls` cap stop and `ask_user` refusal, `failed_reasks` 0/1, export mirror idempotent with `export_dir` override, in-place no-overwrite + Q4 provenance, junction refusal, object-store refusal, bad and missing values.
- **What the next agent must do:** (1) S8: `TagBook` learns generated concepts (`keywords_source == "generated"` from `inputs._concept_rows`), `_compose` returns the generated subset (a tag is generated only when every concept that gave it is generated), `Decision.generated_tags`, `DECISIONS_SCHEMA` column, `run.py` writer; verdict tags (`apply_verdict`) need a rule (proposal: generated when every book concept with that fold is generated). (2) S9 manifest `generated_tags` + reader check + `export_report` counts; digest pins updated deliberately. (3) CLI wiring of `concept_context` / `export_concept_context` if the PM wants it (the tree stage has none either). (4) Docs: S3 doc, `contracts/README.md` (`concept_context` table, `keywords_source` `generated`), `docs/execution.md`, `docs/implementation-notes.md` (deviations below), profiles comment; `vlm-request.md` rule 5 note. (5) Rename `docs/note/N189-multi-image-requests.md` to N197 after T-AESTHETIC merges, fix links and the index row. (6) 3-10 mutants on `context.py` and the `discover` edits. (7) Tree report `role_backends` line (turn-1 item, still open).
- **What must not be repeated:** do not put k or m back into the stage hash; do not test the link refusal with a link leaving the root (the input view refuses it earlier); no flag on `RoleSettings`.

**Deviations (turn 2, PM review).** (a) k, m out of the stage hash (design said in). (b) `ConceptsSettings.create_context` is None when a library mapping lacks the block (the profile schema refuses it at load). (c) No proof-before-trust probe like the tree: a 4xx or malformed body counts as the folder's own failure. (d) `generated` applies only at the `folder_name` slot of `precedence`.

**Noticed, not done:** the tree report line (turn 1); CLI wiring.

**Turn 1 (plan steps 2-4), worker build 1.**

- **Current status:** steps 2-4 built in the worktree, uncommitted; counts and mutants below. Steps 5-6 not started.
- **What was already done:** decision 327 (settings, schema, rules, S7 report lines); ordered multi-image `generate` requests in the client and all three adapters, request hash over every image (label and sha256) for that form only, per-backend byte cap `max_request_image_bytes` checked before the ledger draw; `create_context` block, `context_writer` role, rules, prompt and schema files, example and dev profiles.
- **What the next agent must do (turn 2 starts from here):** plan step 5, the `concept_context` stage (`src/curation/concepts/`): build `VlmRequest(images=..., image_labels=("Image 1:", ...))` from the prompt contract, render `folder_json`, read `create_context.*` (effect tests for each key, listed as "turn 2" in the audit), use `VlmSettings.role_backends()` in the context report AND add it to the tree report (`concepts/tree/run.py` `TreeReport`, out of turn-1 scope); discovery source `generated`; S3 refusal while unfinished; step 6 export/in-place, S8 and S9 `generated_tags`; docs at acceptance (S3, S7 report line, contracts `vlm-request.md` rule 5 note on the images form, execution, implementation-notes).
- **What must not be repeated:** do not put a flag on `RoleSettings` (it enters the S7 stage hash and answer key, pre-mortem 1); do not add image digests to the one-image request hash; the byte-cap name is final.

**Deviations from the Step 0 plan (PM review).** (1) `RoleSettings.backend_defaulted` became `VlmSettings.defaulted_roles` (digest reason above). (2) The byte cap applies to every request, the one-image S7 form too (a provider's size limit is per request); an S7 image above it is a `RequestTooLarge` row (`client_error`, not retried) instead of a provider 4xx. (3) `request_hash` gains per-image digests only for the ordered form, and that form is refused outside mode `generate`, so contracts/vlm-request.md rule 5 (calibration bound to the hash) holds. (4) The tree report line is turn 2 (scope). (5) `cli/outcome.py` changed (S7 lines), outside the listed scope but the only place the S7 report is rendered.

**Noticed, not done:** none beyond the tree report line above.
