# T-DIGEST: stage input digests bind only the values a stage reads

Kind: code (fix). R-IDs: R-031, R-002. Found by T-E2E-SMOKE (decision 212). Root cause and bug class: `tasks/active/T-E2E-SMOKE.md` section `## Root causes`, finding 1. Severity P3: the digests over-invalidate (needless recompute); no wrong output was found.

## Worker log

Step 0 complete for the narrowed scope below; awaiting PM plan approval and the explicit implementation command.

Build step 1: implemented ordered decode projections with state checks and independent S2/S3/S4 bindings. Smoke verification: three existing S2/S3/S4 tests passed using labelled doubles; next add acceptance tests and document the digest transition.
Build step 2: S2 min-side/mapping, S3 folder and S4 phash/path tests passed; updated stage docs. Core suites passed 1,174 tests (14 skipped), other brief suites passed 2,499 (3 skipped); three scratch mutants killed.
Build step 3: cleanup attempt for scratch was rejected by the command policy; test basetemp `other` also contains reparse points. Follow-up tar-hash, missing-tar, replaced-state and S3/S4 pin tests all passed; cleanup remains for PM follow-up.

## Step 0 — final plan (2026-11-15)

**Scope and decisions (R-031, R-002).** S2 content binding plus independent S3 and S4 decode bindings. S8 and S9 are unchanged: S8 emits the whole-profile `config_hash` and changed output bytes legitimately cause recomputation. Keep all currently hashed resource keys and add none. S6 is unchanged: `RouterSettings.from_values` reads, validates and stores `router.precision_target` (`router/settings.py:89`) when route starts, and the stage hash reads it (`router/run.py:109`); the requested condition that route never reads it is therefore not met. The other source consumers are fit (`fit/cal_settings.py`, `fit/cv.py`, `fit/router.py`); `profile/reads.py:219` lists S6 and FIT. Keep its reader declaration and refusal behavior too.

### Hashed values and stage reads

`yes` means directly read, including validation, identity or layout; `no` means a digest-only identifier or proxy, not a claim that the data behind it is unused. Constants/versions are format or implementation identities and stay bound. Rows describe the present code; proposed changes follow below.

| Stage / builder | Value currently hashed | Read by stage? |
|---|---|---|
| S2 `plan.input_digest_of` | domain `gpu_pass.input.v1`, shard id | No domain (protocol); yes shard id for lookup and ownership. |
| S2 | decode attempt id; decode input digest | Attempt yes for current-state guard, no as inference data; input digest no, upstream identity proxy. Replace both in input digest, keep guard. |
| S2 `stagehash` / `settings.hash_view` | stage, code version, library versions | Stage yes for storage; versions no as data, identity guards. |
| S2 | each slot name, model id and full identity (revision, artifact, preprocessing and precision), positive label; detector class levels, run mode, min level | Yes, model loading, interpretation and postprocessing; keep all. |
| S3 text/concepts/stats/scores/health | stage, code and library versions | Stage yes for storage; versions no as data, compatibility identities. |
| S3 stage views | text model identity; main model identity; query templates, pooling, keyword/description joins, lowercase; discovery rules: text enable/names/encoding, CSV name/encoding/header/columns/name enabled, separator, comparison, precedence, CSV matching and root-level policy | Yes in corresponding conditional text/discovery/compute paths; retain. |
| S3 stage views | top_k, mad_scale, coherence_rank_fraction, min_coherence | Yes in score and health paths; retain. |
| S3 input plans | query concept ordinal, kind, text hash | Ordinal and kind yes; hash is proxy for text actually read. |
| S3 input plans | S2 shard id, input digest, GPU attempt id | Shard and attempt yes for lookup/current check; digest no as inference data, proxy. Keep S2 identity checks and bind decode rows independently. |
| S3 input plans | discovery file digest, folder counts digest, text attempt, concept attempt, stats attempts, score attempts | Counts and underlying files/tables yes; digests and attempt IDs are proxies, attempt IDs also used to select and guard current tables. Retain. |
| S3 input plans | stats space, lo, hi, n_images; tree concept ordinal, keywords, description; tree text/pairs attempts and block bounds; health score attempts | Yes for layout and actual content; attempts guard and proxy upstream tables. Retain. |
| S3 tree views | text identity, neighbor count, engine, role name/prompt/mode/tokens/sampling/logprobs/reasoning/output, provider/dialect/model/revision/extra body/thinking wire, schema and template hashes, relations, versions | Yes when corresponding tree phase runs; hashes/versions are identity proxies. Retain; no provider call in this task. |
| S4 center | domain, descriptor model reference, source IDs, S2 shard id/input digest/attempt/stage hash | Model/source/shard yes for read; domain no; digest and stage hash are proxies and validation; attempt yes for guard, proxy for data. |
| S4 stage views | descriptor identity, phash_bits; start hamming/cosine, k, hash_k; approximate engine method/factory/nprobe/train_rows or `exact`; recall queries/seed; cluster hamming/cosine/max size/medoid; code/library versions | Yes in selected phases or model validation; version strings no as data, compatibility identities. Retain all. |
| S4 phase inputs | center attempt, block index, block_rows, node count; recall center attempt and node count; clusters center and ordered pairs attempts | Bounds/count yes, attempts yes for state lookup and proxy for data; retain, including resource-derived block layout. |
| S6 stage hash | kind, features, keyword_features, artifact, present/absent/absent_proto/candidate/keyword thresholds, top_k, source IDs/modes | Yes for validation, calibration and routing; retain. |
| S6 stage hash | precision_target | Yes during settings parsing/validation and stage hashing; fit also uses it. Keep under the user's literal condition. |
| S6 stage hash | calibrator sha256/model_id, stage/code/library versions | Calibrator/model identity yes for lookup and validation; hash/version values are identity proxies, retain. |
| S6 input digest | source ID, concept/health/score/representative attempts; relation-present marker and sorted ordinal pairs; S3 shard, free/orphan marker, sorted orphan cluster IDs | Source, relation pairs, shard and cluster IDs yes; attempts are lookup/current guards and proxies, markers protocol. Retain. |
| S6 index digest | stage hash and ordered routing attempt IDs; routing reader index stage hash and attempt | IDs are read for current index/lookup and proxy outputs; retain. |

**Direct decode dependencies to bind independently:** S2 ordered `features` rows `(content_id, thumb_shard, thumb_offset)` and each referenced tar's logical name and state-listed SHA-256, with row/tar ordering and nulls encoded unambiguously. S3 reads `files` `(content_id, folder, status)` for folder counts and own ordinals; bind their ordered values in the concepts and scores plans as needed. S4 reads `features` `(content_id, phash144, thumb_shard, thumb_offset)` and `files` `(content_id, relative_path)` in source/shard/row order, plus S2 descriptor rows; bind decode fields independently in the center corpus digest. Current index and attempt checks must run while planning and when reading; a changed state during planning must refuse, not create a mixed digest.

### Configuration impact

No new user value, schema field, profile default or resource-key change. The existing profile schema is `src/curation/profile/model.py:build_profile_spec`; example sources are `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` and inherited dev overlays. `integrity.min_side_px` remains validated and affects decode, but not S2 thumbnail data; `features.phash_bits`, thumbnail geometry/encoding/color under `paths.thumb_*`, source roots and IDs, model artifact identity/revision/preprocessing and S3/S4 settings retain their existing validation and effect. `router.precision_target` remains validated and hashed. The digest domain/version and canonical representation are protocol-bound implementation identities, not new user choices. No provider, model, device, worker, batch, timeout, lifecycle or storage configuration changes. At implementation handoff audit the changed digest behavior, existing config paths, example profiles, non-default and invalid/missing tests row by row; no profiles need new values.

### Design and exact planned files

1. `src/curation/gpu_pass/plan.py`: versioned ordered digest of mapping and tar identities from the currently indexed committed decode state; preserve `gpu_pass/shard.py` and `gpu_pass/reader.py` current-state checks (adjust their comments or call interfaces only if necessary). One-time recompute from the versioned digest transition is expected; a subsequent unchanged rerun resumes. No compatibility promise that a changed digest equals the pre-change digest.
2. `src/curation/concepts/inputs.py`, `src/curation/concepts/plan.py`, `src/curation/concepts/run.py`: bind the ordered projected decode rows to the affected S3 plans; update `src/curation/concepts/tree/reader.py` and `src/curation/concepts/loader.py` only if a changed planning interface requires it, to preserve consistent reader checks.
3. `src/curation/dedup/corpus.py`: bind ordered direct decode projections independently of S2; keep phase attempts, stage hashes and all current checks. `src/curation/dedup/audit.py` only if its shared digest interface must change.
4. Tests: `tests/gpu_pass/test_gpu_pass.py`, `tests/gpu_pass/test_shard_units.py`, `tests/concepts/test_s3_stage.py`, `tests/dedup/test_storage_inputs.py`, `tests/dedup/test_stage.py`; update other importing test modules only where the signature or pin necessarily changes. Docs: `docs/execution.md`, `docs/stages/S2-gpu-pass.md`, `docs/stages/S3-concept-scores.md`, `docs/stages/S4-dedup.md`; this task file for evidence, audit and handoff. S6, S8 and S9 runtime and docs unchanged.

### Acceptance tests and evidence

- Tiny synthetic CPU fixtures and labelled doubles: change only `integrity.min_side_px`, assert decode recomputes, thumbnail mapping/tars match and S2 reports `resumed`; assert no model, provider or GPU run.
- Change a referenced tar or ordered content-to-offset mapping independently and assert S2 recomputes; wrong ownership, missing tar, stale index, changed attempt during read and changed model identity must refuse or invalidate as appropriate.
- Change phash with the same S2 inputs, then a path independently: S4 center recomputes and updated corpus values appear. Change S3 folder/status/content association with S2 held fixed and assert relevant S3 output is recomputed and correct.
- Pin the post-change default digests for fixed synthetic S2/S3/S4 inputs and assert unchanged reruns resume; preserve the pre-existing fit pin `tests/fit/test_fit_cv.py::test_a_default_run_keeps_its_stage_hash_view_and_digest_rows`. The versioned S2 transition intentionally changes old digest values once; do not conflate this with unchanged-run stability.
- Real evidence-hash coverage identified: `tests/fit/test_fit_calibration.py::test_finalize_fills_the_current_runs_identity_and_the_hash_covers_it`, `tests/fit/test_fit_cv_evidence.py::test_a_folds_result_binds_into_the_overlay_and_the_loader_checks_it_against_the_record`; profile scope sweep `tests/profile/test_config_key_effect.py::test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage`. JSON depth: `tests/fit/test_fit_cv_evidence.py::test_the_record_stays_shallow_small_and_survives_the_resume_round_trip`. The supplied `test_evidence_hash_scopes` and `test_json_depth` names do not exist.
- Run every test importing changed modules, every stage resume suite, `tests/stages`, `tests/decision`, `tests/router`, `tests/gpu_pass`, `tests/decode`, `tests/profile`, `tests/concepts`, `tests/dedup`, the fit pin and evidence/depth tests above. Use this worktree's test slot, main checkout `.venv`, task-local `TEMP`, `TMP`, `--basetemp`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, import-origin assertion, pytest `-n` at most 2. Report Windows sandbox process/path failures for PM rerun; do not run the full repository suite.
- Mutate 3–10 changed lines on scratch copies: drop a mapping field, tar hash, S3 direct-row binding and S4 phash/path binding, and current guard; each applicable test must kill its mutant. Run lint/format checks and configuration audit at implementation handoff.

### Questions and pre-mortem

No open product questions: the user resolved S8 provenance and resource keys in this turn. If a planned interface requires a broader contract change, stop and ask PM before that change.

The highest risk is false resume: equal tar hashes with remapped offsets, changed S3 folder ownership, or S4 phash/path changes must all invalidate the respective consumer. A second risk is mixed snapshots if a decode state changes between reading its index, mapping and tar hashes: verify the current state before and after capture and retain read-time guards. A third risk is accidentally making file paths or random attempt IDs part of a content digest; use logical tar names and ordered, framed values, not attempt-specific storage keys. Preserve fit and routing provenance and all existing hashed resource keys.

### Checkable finish line

**This turn:** this scoped table, configuration impact, file list, named tests, pre-mortem and plan are present; stop for PM approval. **Implementation later:** all acceptance tests and required scoped suites pass, every changed-line mutant is killed or explicitly reported, documentation matches, every applicable audit row has override/refusal evidence, no owned processes or scratch remain, and the PM arranges required independent review. Report any not_run separately.

## Task brief

- **Task name:** T-DIGEST (R-031, R-002).
- **Responsible role:** assigned developer; model and effort not explicitly set.
- **Preloaded skills:** config-audit.
- **Current status:** narrowed Step 0 complete; awaiting PM approval and implementation command.
- **What was already done:** source reads and dependency map above.
- **Expected output:** complete per-stage read/no-read inventory, configuration impact, pre-mortem, questions and a checkable plan; stop for PM approval.
- **Constraints and security cautions:** no GPU, model, provider, network, data changes or Git writes; tests through this worktree's limiter and task-local temp, main checkout interpreter.
- **What must not be repeated:** do not assume an upstream attempt is interchangeable with output contents; do not remove resource inputs without byte-identical evidence.
- **Ignored evidence paths:** `.tmp/T-E2E-SMOKE-root-causes.md`, finding 1, supplied approach note.

### Research required before code

Read `docs/execution.md`, `docs/stages/*`, all stage digest builders and callers, resume/state code and digest-pin tests; verify every removal against actual readers, output bytes and provenance. No external API change is planned; verify any external behavior introduced by implementation against installed sources.

### Previous configuration-impact draft (superseded by final plan above)

`integrity.min_side_px` is validated in the profile and used by decode; `router.precision_target` is in the S6 hash although the approach note identifies fit as its consumer. S8 hashes its declared profile view, including `decision.run.workers`, retry and storage write resources. The schema, profile sources, all affected keys and override/refusal tests still require a complete row-by-row inventory. S2 model identities, preprocessing, slots, runtime devices and batches and decode thumbnail settings also require the byte-dependence audit. No setting removal is approved by this note.

## Earlier Step 0 draft (superseded by final plan above; do not implement yet)

### Unknowns and failure modes

- **Source-verified hazard:** `dedup/corpus.py` hashes S2 job digest and state metadata but loads decode `features` (including phash and thumbnail coordinates) and `files` (including relative paths and counts). Narrowing S2 without separately binding those decode inputs can let S4 resume stale data.
- **Source-verified hazard:** `decision/settings.py` passes the whole-profile `config_hash` through as a value written to each decision. Whether worker changes can yield byte-identical S8 outputs and what provenance S9 must report need proof; do not drop S8 keys on the assumption that worker scheduling alone is irrelevant.
- Attempt IDs and file keys can encode attempt identity even when file hashes match; file hashes alone may miss ordering, logical identity, or projected columns. Retain guards against stale indexes, mixed attempts and changes during reads.
- Existing S2 omits GPU resource values; cross-device or batch determinism is not established by source inspection. Existing omission needs explicit proof or conservative correction under the brief.

### Partial digest map (source-verified builders; not a complete per-value read audit)

| Stage | Hashed values found | Read by stage? |
|---|---|---|
| S0/S1 | entry relative path, size, modification time, entry count; `decode/settings.py` hash view: image pixel/file/time limits, fallbacks, animation policy, min side, phash and working geometry, thumbnail size/quality/resample/subsampling/color | Paths and inputs yes; metadata/count are listing/resume proxies. Individual settings still require caller-by-caller verification. |
| S2 | shard id, decode attempt id, decode input digest; model slot identities, labels, detector settings, library/code versions | Thumbnail rows and bytes yes; upstream attempt and input digest are metadata proxies, not thumbnail contents. Verify output provenance and current-reader guards. |
| S3 | query ordinal/kind/text hash; S2 shard/input/attempt; concept and statistics attempts, space, block bounds, image count; tree phases also bind upstream attempts | Query data and embeddings yes; attempt IDs are proxies; decode `content_id`, `folder`, `status` are independently read and must remain bound. Complete all phase callers. |
| S4 | source, descriptor model, S2 shard/input/attempt/stage hash; center attempt, block index/rows/node count; pairs/cluster phase hashes | Source/model and data yes; attempt IDs proxy data; decode feature and file rows are directly read but not independently bound in the current corpus digest. Inspect recall/cluster inputs fully. |
| S5 | source, decode index digest, S2 shard/input/attempt/hash, clusters attempt; representative digest uses clusters and flags attempts; filter/band/action settings | Reads feature/file/score/cluster tables; attempt IDs are proxies. Complete individual setting audit. |
| S6 | source and concept/health/score/representative attempts; relation digests; router kind, features, artifact, thresholds, top-k, source modes, calibrator identity, library/code versions, `precision_target` | Data and routing settings yes; attempts proxy tables; `precision_target` appears fit-only (approach note; verify all callers). |
| S7 | routing digest, chunk index, call IDs, ask keys and concept folder; chunk/call limits, keyword and image settings, roles, backend identities, calibration hash, version | Queue, image, prompt and calibration inputs yes; routing digest is a proxy; verify each field and answer store semantics. |
| S8 | source/index digest, flags/representative/routing/VLM/concept/relation/review identities, per-shard decode attempt; all declared S8 profile keys | Reads corresponding tables; IDs are proxies; resources are used operationally, and whole-profile config hash is written to output. Individual key and output-byte audit outstanding. |
| S9 | source, shard, S8 attempt, stage hash, input digest and every state file key/size/hash | Reads decision bytes and metadata for publication; attempt and state fields may be provenance or proxies; audit report, manifest and apply currency before narrowing. |

### Ranked questions (provisional recommendations)

1. When profile-only changes alter S8's output `config_hash`, should resumed decisions retain the original provenance? **Recommendation:** preserve current provenance contract and keep relevant binding until PM resolves any semantic change.
2. Should existing resource-key omissions be corrected if byte identity across resources cannot be proven? **Recommendation:** keep or add the key, per brief, and record any compatibility effect.

### Preliminary design and files

Use versioned, canonical, ordered digests of all data actually read, including projected feature rows and thumbnail tar contents for S2; retain attempt/current-index checks at read time. Independently bind decode inputs read by S3/S4 before narrowing S2. Inspect `src/curation/{gpu_pass,concepts,dedup,flags,router,vlm,decision,export,storage,profile}`, stage docs and tests to determine exact changes; update `docs/execution.md` and affected stage docs. Do not adopt the approach note's tar-only proposal: S2 also reads row mappings. No final file list until caller sweep is complete.

### Pre-mortem

An unchanged S2 digest after a phash or occurrence-path change lets S4 reuse its old corpus: bind all S4 decode fields independently and test such changes. An identical tar with changed content-to-offset mapping could reuse wrong S2 scores: hash the ordered projected mappings too. A resumption guard removed alongside an attempt ID could allow mixed attempts: retain explicit current-state validation and exercise interrupted and changed-input cases. An S8 resource change can alter embedded profile provenance: compare all output bytes and keep keys if identity fails.

### Plan (finish line not yet met)

1. **In progress:** finish each builder, caller and stage-doc read/no-read inventory, the full configuration impact and real evidence-hash test names.
2. Finalize conservative design, exact files, ranked questions and acceptance tests, then stop for PM approval; no runtime edit before the explicit implementation command.
3. After authorization, implement and run only the brief's test sets, all importers, digest pins, refusal/override and byte-identity probes; mutate 3–10 changed lines on scratch copies.
4. Finish only when all named checks pass or are reported `not_run`, configuration audit is complete, and independent review is arranged by PM.

## Completion report

- **Work completed:** S2 thumbnail-content digest, independent S3/S4 decode bindings, tests and stage documentation.
- **Result and evidence:** scoped suites passed, three mutants killed; details below.
- **Important changes and reasons:** versioned S2 input identity causes a one-time recompute; current-attempt checks remain.
- **Problems, risks and remaining work:** scratch cleanup command rejected by policy; PM cleanup and independent review remain. Results are CPU synthetic evidence only.

### Research evidence

| Question | Source (version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Resume and state contract | `docs/execution.md:31-47`, current worktree | Raw | Resume binds stage hash and input digest and verifies output sizes; same-size corruption requires explicit verification. | documented |
| Can S2 narrowing affect S4? | `src/curation/dedup/corpus.py`, current worktree | Raw | Corpus digest indirectly binds S2 but loader independently reads decode features and files. | source-verified |
| Does S8 emit profile identity? | `src/curation/decision/settings.py`, current worktree | Raw | `config_hash` field is documented as written to every decision. | source-verified |
| Parquet projection iteration | Installed PyArrow 26.0.1, `pyarrow.parquet.ParquetFile.iter_batches.__doc__` | Raw | Supports streaming batches; implementation projects columns and preserves yielded row order. | documented |
| Snapshot validity | `src/curation/decode/index.py`, `src/curation/storage/state.py`, current worktree | Raw | Index identifies decode attempts; state contains committed file SHA-256 entries. | source-verified |
| Consumer columns | `src/curation/gpu_pass/shard.py`, `src/curation/concepts/compute.py`, `src/curation/dedup/corpus.py`, current worktree | Raw | S2 reads three thumbnail columns and tar contents; S3 reads files association; S4 reads phash, locations and occurrence paths. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Decode min-side | `integrity.min_side_px`; `profile/model.py:build_profile_spec`, `decode/settings.py` | Positive integer or fitting sentinel | `configs/curation.example.yaml`, dev profile | `tests/stages/test_settings.py::test_non_default_value_is_used`, `::test_bad_value_is_refused_naming_its_key`; `test_min_side_change_redoes_decode_but_resumes_s2` (passed) | configurable |
| Thumbnail geometry, format and color | `paths.thumb_*`; profile schema and `DecodeSettings` | Per-key bounds and enums | Example and dev profiles | `tests/stages/test_settings.py::test_non_default_value_is_used`, `::test_bad_value_is_refused_naming_its_key`, `test_thumbnail_digest_binds_tar_hash_and_refuses_missing_tar` (passed) | configurable |
| Decode phash and occurrence paths | `features.phash_bits`, `input.sources`; profile schema and `DecodeSettings` | phash width is current artifact constraint; input paths validated | Example and dev profiles | `test_decode_columns_invalidate_center_without_s2_recompute` (two cases passed); `tests/stages/test_settings.py::test_bad_value_is_refused_naming_its_key`; non-default phash width not supported by current contract | artifact-bound / configurable |
| Model identity and processing | `models.*`, embedding and GPU-pass slot profile settings; `GpuPassSettings` | Existing model and setting validation | Example and dev profiles | `tests/gpu_pass/test_gpu_settings.py::test_a_non_default_value_is_accepted_and_reaches_the_settings`, `::test_an_invalid_value_is_refused_naming_the_key`, `test_a_changed_model_revision_redoes_every_shard_and_stale_tables_are_refused` (passed) | configurable |
| Decode projections and digest framing | Committed files, ordered rows and state; no new profile field | State/index checked; missing tar refused | No profile value | Mapping, folder, phash and path invalidation tests passed; `test_thumbnail_digest_binds_tar_hash_and_refuses_missing_tar`, `test_projection_refuses_decode_state_replaced_during_read` passed | protocol-bound |
| Resource settings, S6/S8/S9 | Existing validated profile paths, unchanged | Existing validation unchanged | Example and dev profiles | Existing scoped suites passed; no resource hash changes | configurable |

### Checks and open items for this build

- `test_slot.py -- python -m pytest -q tests/gpu_pass tests/concepts tests/dedup tests/fit/test_fit_cv.py::test_a_default_run_keeps_its_stage_hash_view_and_digest_rows tests/fit/test_fit_calibration.py::test_finalize_fills_the_current_runs_identity_and_the_hash_covers_it tests/fit/test_fit_cv_evidence.py --basetemp <task>/core`: **1,174 passed, 14 skipped**, 7 warnings, 722.52s. Includes tiny synthetic TorchScript adapter tests on CPU; real model/GPU opt-in tests skipped.
- `test_slot.py -- python -m pytest -q -n 2 tests/stages tests/decision tests/router tests/profile --basetemp <task>/other`: **2,499 passed, 3 skipped**, 631.01s. `tests/decode` does not exist. Earlier combined suite was interrupted at roughly 35%, no result; an earlier malformed basetemp and a nonexistent `tests/decode` invocation collected no tests.
- Additional focused S2/S3/S4 acceptance probes: 3 passed, 4 passed, 2 passed; added S3 score-input regression: 1 passed. `ruff check` output: `All checks passed!`; `ruff format --check`: `10 files already formatted`; after S3 test addition, `All checks passed!`, `1 file already formatted`.
- Follow-up missing-tar/tar-hash/state-race regressions: 2 passed. S3/S4 synthetic digest pins: 2 passed. Follow-up lint: `All checks passed!`; format: `1 file already formatted`, then `2 files already formatted`. The tar-hash change is a synthetic state double, not a live storage corruption test.
- Scratch mutations: removing S2 offset, S4 phash, S4 path each produced the intended failing regression (3 killed). All pytest and mutant calls used this worktree's `test_slot.py`, main checkout interpreter, and task-local `TEMP`, `TMP`, basetemp.
- Cleanup: `Remove-Item -LiteralPath .tmp/T-DIGEST/mutation,.tmp/T-DIGEST/m1,.tmp/T-DIGEST/m2,.tmp/T-DIGEST/m3,.tmp/T-DIGEST/s3pin -Recurse -Force -ErrorAction Stop` was **rejected by command policy**; not retried. `other` contains reparse points; no link traversal or cleanup attempted there. Scratch and pytest basetemps remain under `.tmp/T-DIGEST/` for PM cleanup.
- Not complete: scratch cleanup and independent review. No GPU or provider run; the user forbade them. No real downloaded model run; tiny synthetic CPU adapter fixtures ran as part of the requested test tree. The config audit records the existing artifact-bound phash-width limitation rather than claiming a non-default override.

## Handoff

- **Current status:** REVIEWING; scoped tests and audit recorded, scratch cleanup blocked by policy.
- **What was already done:** narrowed digest code, documentation, named acceptance checks, scoped suites and three killed mutants.
- **What the next agent must do:** arrange independent review and clean task scratch using an authorized method; do not recurse through reparse points.
- **What must not be repeated:** no implementation and no claims of byte identity without tests.

## Worker completion

- [x] Changes: S2/S3/S4 digest implementation, focused tests and docs.
- [x] Checks: 1,174 and 2,499 passed in scoped suites; three mutants killed; lint and format passed.
- [x] Cleanup: scratch cleanup was rejected by command policy; scratch remains for PM.
- [x] Remaining: policy-blocked scratch cleanup and independent review.
