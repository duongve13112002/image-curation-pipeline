# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** Fix F-006, F-064, F-067 (R-006, R-030, R-031; decisions 671, 672, 675, 685, 686).
- **Done check:** Three reproductions and branch tests pass; 3–8 mutants killed; both whole-repository mypy platforms, ruff and selected importing tests pass; complete audit and handoff.
- **Scope:** `src/curation/vlm/`, its tests, moved digest pins, this task file. No commit, network, paid calls or GPU.
- **Output:** Under eight lines; detailed evidence here. **Step budget:** about 90 calls. **Run limit:** about three hours. **Trivial:** no.

## Step 0 (before any edit)

Unknowns and failure modes: a calibration format change must remain compatible with the fit producer; old artifacts must not silently be accepted. A stopped reroute can publish mismatched chunk and extent state. Changing a wire fragment can leave a cached capability probe valid. F-006 and F-064 are must-fix for the goal and R-031; F-067 is must-fix for the goal.

Questions: none pending; the approved brief authorizes implementation. Design choice: a new explicit request digest in calibration keys is preferable to overloading existing fields; it requires updating fit producers and artifact schemas, which are outside the stated edit scope. Do not silently break fit or claim the defect fixed.

Plan: (1) inspect audit reproductions, identity sites and consumers; (2) record configuration impact and fix independently scoped branches; (3) test selected importers, static checks and mutants; (4) report results and unresolved scope boundary. Finish only when all done checks hold.

| Site | Identity fields bound | Defect |
|---|---|---|
| `stage.request_identity` / `chunk_parts` | role, backend, model revision, modes, prompt, image preparation | No identified omission; fit checks this identity on source chunks. |
| `stage.ask_key_of` | content, prompt text, role, backend and image preparation | No identified omission in reviewed fields. |
| `stage.calibration_key` / `stage_calibration` | mode, provider, model/revision, prompt ID, image max side/source, kind | F-006: omits other request and image-preparation fields. |
| `fit.pairs.calibration_key_of`, `fit.collect`, `fit.cal_inputs` | fit duplicates old calibration key; source chunks checked against request identity | F-006 persists at fit-produced artifact; producer changes are outside scope. |
| `client._hash_doc` / `_shape` | role/mode, model/revision, image, sampling, reasoning, output, backend | F-067: omits `thinking_off_wire`. |
| `stage.run_adjudication`, `_Run.ask` / `_write` | extent stage/routing and chunk stage/routing/input/rows | F-064: untouched chunks retain old routing after an early stop. |

## Task brief

- **Task name:** T-AF-11. **Responsible role:** assigned implementer. **Assigned model / effort:** not explicitly set.
- **Preloaded skills:** config-audit, handoff-report. **Current status:** IMPLEMENTING.
- **What was already done:** Step 0 approved by the brief. **Expected output:** fixes and evidence above.
- **Constraints and security cautions:** no secrets, live VLM, GPU, network, commit or writes outside scope.
- **What must not be repeated:** do not reuse old calibration across changed identities.
- **Ignored evidence paths:** audit reproduction files in `.tmp/auditv/` as named in brief.

### Research required before code

Audit rows and supplied reproductions, verifier rules, VLM stage/client, fit calibration consumers and S7 digest-pin tests; project-owned code only, no external API claim.

### Configuration impact

The probe identity uses `curation.vlm.settings.BackendSettings.thinking_off_wire`, already configured by `vlm.backends.<name>.thinking_off_wire`; reroute materialization uses existing `vlm.stage.chunk_requests`, provider budgets and chunk/routing identity. Profiles are the existing examples and overlays. No new deployment value, path, device, resource, timeout or lifecycle setting is introduced. Calibration identity requires a coordinated artifact and fit-producer change outside the named scope.

## Steps

1. Research: inspected verifier rules, audit rows, reproductions, S7 identities, fit readers and producer.
   Result: three root causes above; proceed with in-scope independent fixes.
2. Added thinking-off fragment to client request identity and materialized pending chunks on provider/budget stop; copied three reproduction scenarios.
   Selected reproduction, resume and client tests are queued through the slot limiter; initial static checks exposed test typing, now corrected.
3. Linux mypy passed (762 files); default mypy reports 11 errors in four unrelated Windows-specific files. Changed-file ruff check and format passed.
   First slot run: 125 passed, F-006 failed; F-064 and F-067 passed. An asynchronous scope question was blocked by the tool allowlist.
4. Importer run: 1,107 passed, eight failed in 1,024.84 s because the initial change wrote every unreached shard.
   Narrowed the fix to replace an existing shard only; final selected-importer rerun: 1,240 passed, one failed (F-006), 1,128.26 s. Ruff check: `All checks passed!`; format: `5 files already formatted`.
5. Mutations: `wire_none`, `wire_empty` killed by `test_thinking_wire_changes_probe_shape`; `untouched` killed by `test_budget_stop_after_reroute`; scratch module origin asserted by `origin_check` in all three runs. 3/3 killed.
   Cleanup of `.tmp/pmb/mutants` was rejected by the command policy; the scratch tree (203,500 bytes) and `.tmp/pmb/make_mutants.py` remain. Basetemp `.tmp/pmb/af11` remains to avoid traversing protected names.

## Completion report

Turn 1 record below is superseded by the Turn 2 completion and handoff.

- **Work completed:** Client probe identity, stopped chunks, three reproductions; three mutants killed with scratch origin asserted.
- **Result and evidence:** First test slot command (three reproductions, `tests/vlm/test_s7s_resume.py`, `tests/vlm/test_vlm_client.py`): 125 passed, 1 failed, 87.25 s. F-006 confirms JPEG quality still reuses old calibration. Importer run before correction: 1,107 passed, eight failed, 1,024.84 s; all failures concerned changed `chunks_not_run` behavior. Final selected-importer run: 1,240 passed, one failed (F-006), 1,128.26 s. Final Linux mypy: `Success: no issues found in 762 source files`; default mypy: `Found 11 errors in 4 files (checked 762 source files)` in unrelated Windows APIs. Changed-file Ruff: `All checks passed!`; format: `5 files already formatted`.
- **Important changes and reasons:** Probe keys include the configured thinking wire; stopped reroutes replace existing stale shards but leave never-reached shards absent.
- **Problems, risks and remaining work:** F-006 requires coordinated fit producer and artifact identity migration outside scope; full Windows mypy fails in unrelated files. Mutation scratch cleanup was rejected by command policy; do not retry the denied action. No commit was made. `not_run`: live VLM, GPU, paid calls, downloads, web, apply execute and PM-only profile/digest sweeps, per brief; full-repository Ruff was not run (changed files were checked).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Request and calibration rules | `docs/rules/VLM_VERIFIER_RULES.md` | Raw | Calibration must bind effective request and image preparation. | documented |
| Root causes and fit producer | `src/curation/vlm/stage.py`, `client.py`, `stage_calibration.py`, `src/curation/fit/pairs.py`, `collect.py`, `cal_inputs.py` | Raw | Findings and producer coupling as in sweep. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Thinking-off request wire and probe identity | `vlm.backends.<name>.thinking_off_wire` (`BackendSettings`) | Existing backend settings validation | `configs/curation.dev.example.yaml` | `test_thinking_wire_changes_probe_shape`, `test_vlm_settings_thinking_off_wire_follows_the_dialect_of_an_openai_compatible_backend` passed | configurable; key name protocol-bound |
| Budget-stop chunk materialization | `vlm.budget_calls`, `vlm.stage.chunk_requests` (`VlmSettings`, `StageSettings`) | Existing budget and chunk validation | `configs/curation.dev.example.yaml` | `test_budget_stop_after_reroute`, existing budget and stage settings tests passed; named refusal coverage not independently established | configurable; retryable status protocol-bound |
| Calibration request identity | Existing key omits image and request fields | Defective: no full request digest | Existing artifact schema | `test_changed_jpeg_quality_refuses_old_map` remains red until coordinated migration | defect |

PM selection of direct importers (not yet run):

`tests/aesthetic/test_aesthetic_fix2.py`, `tests/aesthetic/test_aesthetic_sources_e2e.py`, `tests/apply/test_apply_currency_d.py`, `tests/cli/test_curate_modes.py`, `tests/concepts/test_s3t_cli_stage.py`, `tests/concepts/test_t030p3_lazy_full.py`, `tests/decision/test_s8_s5_store.py`, `tests/fit/test_fit_calibration.py`, `tests/fit/test_fit_cal_fits.py`, `tests/fit/test_fit_collect.py`, `tests/fit/test_fit_keyword_labels.py`, `tests/fit/test_fit_vlm_runs.py`, `tests/fit/test_kwfix_isotonic.py`, `tests/fit/test_kwhold_confirm.py`, `tests/fit/test_vlmcal_fix1_fit.py`, `tests/fit/test_vlmfit2_identity.py`, `tests/profile/test_aesthetic_reads.py`, `tests/router/test_s6_schemas.py`, `tests/stages/test_cutover_consumers.py`.

VLM importers: `tests/vlm/test_answer_modes.py`, `test_audit_f006_calibration_identity.py`, `test_audit_f064_reroute_stop.py`, `test_audit_f067_probe_identity.py`, `test_ctxgen_client.py`, `test_failconv_unexpected.py`, `test_hang_dispatch.py`, `test_kwhold_request_kinds.py`, `test_logprobs_support.py`, `test_resopt_fix1.py`, `test_resopt_vlm.py`, `test_s7s_answers.py`, `test_s7s_calibration_and_prompts.py`, `test_s7s_chunk_sets.py`, `test_s7s_probes.py`, `test_s7s_queue.py`, `test_s7s_resume.py`, `test_s7s_settings.py`, `test_s7s_stage.py`, `test_t032_d1_bind.py`, `test_vlmcal_binding.py`, `test_vlmcal_fix1.py`, `test_vlmcal_fix2.py`, `test_vlmfitext.py`, `test_vlmgate_stop.py`, `test_vlm_client.py`, `test_vlm_provider_requests.py`, `test_vlm_settings.py` (all under `tests/vlm/`).

## Handoff

- **Current status:** BLOCKED; F-006 remains a reproducible defect.
- **What was already done:** F-064/F-067 reproduction tests passed; final importer set 1,240 passed, one failed; 3/3 mutants killed; Linux mypy and scoped Ruff clean.
- **What the next agent must do:** Obtain scope authorization for fit/schema migration, fix F-006 with full request identity and refusal of stale artifacts; resolve or independently verify Windows mypy; rerun affected checks and finish the configuration audit. Remove owned scratch only if the applicable command policy permits it.
- **What must not be repeated:** Do not treat a partial run as passing evidence, reuse old calibration, or retry the rejected cleanup command.

## Worker completion

- [x] Changes: F-006, F-064 and F-067 fixed; v2 calibration artifacts bind the full request identity and refuse old artifacts.
- [x] Checks: Final importer selection 1,774 passed; turn 2 mutants 3/3 killed with scratch import origins asserted; both mypy platforms and changed-file Ruff passed.
- [x] Cleanup: Mutation scratch deletion was rejected by command policy in turn 1; `.tmp/pmb/mutants`, `.tmp/pmb/make_mutants.py`, `.tmp/af11/turn2-mutants`, `.tmp/af11/make_turn2_mutants.py` and the test basetemp remain. No commit made.
- [x] Remaining: PM review, PM-only test selections and safe cleanup of retained scratch; refit old calibration artifacts before reuse.

## Turn 2

### Step 0 (approved)

F-006 is a must-fix: the v1 key binds mode, provider, model, revision, prompt ID, image side/source and request kind, but omits the request identity digest already checked on collection chunks. Old artifacts cannot supply the missing evidence. A new v2 key will append the full S7 `request_identity`, derived identically in S7 and both fit producer paths; old v0/v1 artifacts fail with a named missing field and refit instruction. This conservatively invalidates calibration even when an unrelated role changes. The alternative of per-role digests is narrower but would require a new collection-evidence binding and risks accepting mismatched collection data.

Unknowns: tuple-shaped keys also occur in fit confirmations, JSON schemas, fixtures and digest pins; all must migrate together. No unresolved questions. Plan: (1) migrate key, fit producers and contract; (2) add identity and refusal regressions; (3) run selected importers, mutation checks and static analysis; (4) complete the audit and handoff.

### Configuration impact

No new deployment choices: the digest binds existing `VlmSettings` roles and backends (provider, model/revision, prompt/mode, sampling, reasoning, output, accepted formats and thinking switch) and image preparation (`image_max_side`, `image_resample`, `max_image_pixels`, role image settings). These are loaded and validated from the existing example/overlay profiles. Calibration artifact schema identity is protocol-bound; older artifacts must be refitted. No device, resource, path, lifecycle, endpoint, concurrency, retry or timeout settings change.

### Research evidence

| Source | Read | Finding | Class |
|---|---|---|---|
| `docs/rules/VLM_VERIFIER_RULES.md` rules 3–7, 10, 13 | Raw | Calibrations bind request and image preparation and cannot cross modes. | documented |
| `src/curation/vlm/stage.py`, `stage_calibration.py`, `src/curation/fit/pairs.py`, `cal_inputs.py`, `collect.py`, `vlm_confirm.py` | Raw | S7 request digest is available but the calibration and fit tuple omit it. | source-verified |
| `contracts/README.md`, `contracts/schemas/vlm_calibration.v1.schema.json` | Raw | The public v1 schema describes the old eight-field key and must be versioned. | source-verified |

### Steps

1. Research completed; scope extension authorizes fit and artifact contract edits. Next: implement versioned request-digest binding.
2. Implemented v2 request identity in S7, fit collection/rows and confirmation, plus v2 schema and migrated fixtures. The kind remains the last tuple field to preserve existing group indexing; this refines the initial proposed append order.
   Initial focused run: 289 passed, two historical-freeze tests failed; the old freeze is now explicitly refused and the independent question-coverage test uses a labelled v2 test double.
3. Included backend `sampling_fields` in request and probe identity because they determine which configured sampling fields reach the wire. Added tests for changed request fields and old schema refusal.
   Windows and Linux mypy each passed separately (762 files). First importer selection: 1,767 passed, seven failed (two ask-key pins, two stage pins, one report digest pin, one synthetic backend and one historical-key fixture). Updated the two stage pins to observed values, corrected the doubles and queued verbose pin measurement.
4. Measured and updated only moved pins: answer and stage hashes changed because supported sampling fields enter request identity; five fit-report files changed because v2 keys carry the digest. Fast importer selection: 1,774 passed in 911.52 s on final bytes.
5. Three isolated mutations killed: stage key omission by `test_changed_jpeg_quality_refuses_old_map`, retired-v1 refusal removal by `test_old_artifact_is_refused_with_refit_instruction`, and fit key omission by `test_collection_producer_uses_the_stage_request_identity`; scratch import origin asserted in each run.
   No network, GPU or paid calls; no commit. The previous cleanup command was rejected by policy, so scratch is retained rather than retrying a denied action.

### Turn 2 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Literal class |
|---|---|---|---|---|---|
| Provider, model/revision, prompt, mode and request settings | `vlm.backends`, `vlm.roles` (`VlmSettings`) | Existing profile and VLM settings validators | `configs/curation.dev.example.yaml` | `test_request_fields_invalidate_calibration`, `test_vlm_settings_refusal_names_the_key`, `test_vlm_settings_missing_keys_are_refused_not_defaulted` passed | configurable |
| Image preparation and accepted formats | `vlm.image_max_side`, `vlm.image_resample`, `integrity.max_image_pixels`, role image and backend format settings | Existing profile and VLM settings validators | `configs/curation.dev.example.yaml` | `test_changed_jpeg_quality_refuses_old_map`, `test_request_fields_invalidate_calibration`, `test_vlm_settings_refusal_names_the_key` passed | configurable |
| Calibration artifact key/version | `vlm.stage.calibration_artifact`, `vlm.stage.calibration_sha256` and v2 key `request_identity` | Digest pattern, exact key fields and file body digest checked; v0/v1 refused | `contracts/schemas/vlm_calibration.v2.schema.json` | `test_collection_producer_uses_the_stage_request_identity`, `test_old_artifact_is_refused_with_refit_instruction` passed | protocol-bound |

No new user-controlled setting, resource, path or lifecycle default was added. The `sha256:` digest form and `vlm_calibration.v2` identifier are protocol-bound.

### Turn 2 handoff

- **Current status:** REVIEWING; implementation and requested CPU checks complete, with the cleanup limitation below.
- **What was already done:** F-006, F-064 and F-067 reproductions passed; 1,774 selected tests passed, 3/3 new mutants killed with import origin asserted. Both whole-repository mypy platforms passed. Changed-file Ruff check: `All checks passed!`; format: `26 files already formatted`.
- **What the next agent must do:** Review the full change and run the PM-only slow-importer, profile key-effect, config and digest-pin suites. Retire or refit old v0/v1 artifacts and historical freezes; safely remove retained task scratch if policy permits.
- **What must not be repeated:** Never reuse or silently re-key a legacy calibration; do not retry the rejected cleanup action or run live VLM, GPU, paid, download or web calls under this brief.
- **Not run:** Live VLM, GPU, paid calls, downloads, web and `apply --execute` (prohibited); PM-only slow-importer, profile key-effect, config sweep and digest-pin suites (reserved to PM). No commit or push.
- **Cleanup:** Turn 1 removal of `.tmp/pmb/mutants` was rejected by command policy. Its scratch, `.tmp/af11/turn2-mutants`, both helper scripts and `.tmp/pmb/af11` remain; no recursive deletion was retried. Source changes and untracked task/tests/schema are listed by scoped `git status`.

### Earlier Windows mypy errors versus HEAD

All four files named below are identical to HEAD (`git diff HEAD --` returned empty); the default mypy rerun now reports `Success: no issues found in 762 source files`. Thus none of the eleven errors is reproduced on the HEAD-identical sources; the earlier simultaneous platform runs are not reliable evidence of HEAD failure.

| HEAD-identical file and line | Earlier error(s), individually | HEAD conclusion |
|---|---|---|
| `experiments/aesthetic/locking.py:60` | `locking` missing; `LK_NBLCK` missing | Neither reproduced on the unchanged source. |
| `experiments/aesthetic/locking.py:82` | `locking` missing; `LK_UNLCK` missing | Neither reproduced on the unchanged source. |
| `src/curation/apply/lock.py:51` | `locking` missing; `LK_NBLCK` missing | Neither reproduced on the unchanged source. |
| `src/curation/apply/lock.py:55` | `locking` missing; `LK_UNLCK` missing | Neither reproduced on the unchanged source. |
| `src/curation/review/winjob.py:296` | `get_osfhandle` missing | Not reproduced on the unchanged source. |
| `src/curation/storage/posix.py:47` | returns `Any`; `open_osfhandle` missing | Neither reproduced on the unchanged source. |

### Turn 2 PM test selection

Fast direct importers and changed test files: `tests/aesthetic/test_aesthetic_fix2.py`, `tests/apply/test_apply_currency_d.py`, `tests/decision/test_s8_s5_store.py`, `tests/fit/test_abspop_fit.py`, `tests/fit/test_af19_confirmation_reservation.py`, `tests/fit/test_calibration_read_only.py`, `tests/fit/test_candkeys_fit.py`, `tests/fit/test_external_cut.py`, `tests/fit/test_fit_calibration.py`, `tests/fit/test_fit_calibration_only.py`, `tests/fit/test_fit_cal_fits.py`, `tests/fit/test_fit_collect.py`, `tests/fit/test_fit_cv.py`, `tests/fit/test_fit_folds.py`, `tests/fit/test_fit_keyword_labels.py`, `tests/fit/test_fit_refann.py`, `tests/fit/test_fit_round1.py`, `tests/fit/test_fit_vlmheld.py`, `tests/fit/test_fit_vlm_kind_identity.py`, `tests/fit/test_fit_vlm_overlay.py`, `tests/fit/test_fit_vlm_runs.py`, `tests/fit/test_kwfix_isotonic.py`, `tests/fit/test_kwhold_confirm.py`, `tests/fit/test_kwleak_fit.py`, `tests/fit/test_kwrefit_exclusions.py`, `tests/fit/test_labelfix_verdicts.py`, `tests/fit/test_noise_concept_pairs.py`, `tests/fit/test_noise_other_pins.py`, `tests/fit/test_production_loader_guard.py`, `tests/fit/test_refitfix_keyword.py`, `tests/fit/test_vlmcal_fix1_fit.py`, `tests/fit/test_vlmfit2_identity.py`, `tests/fit/test_vlmmaptie.py`, `tests/ground_truth/test_noise_pair_contract.py`, `tests/profile/test_aesthetic_reads.py`, `tests/review/test_noise_pair_review.py`, `tests/router/test_ref292.py`, `tests/router/test_s6_refann.py`, `tests/router/test_s6_schemas.py`, `tests/stages/test_cutover_consumers.py`, `tests/vlm/test_answer_modes.py`, `tests/vlm/test_audit_f006_calibration_identity.py`, `tests/vlm/test_audit_f064_reroute_stop.py`, `tests/vlm/test_audit_f067_probe_identity.py`, `tests/vlm/test_ctxgen_client.py`, `tests/vlm/test_failconv_unexpected.py`, `tests/vlm/test_kwhold_request_kinds.py`, `tests/vlm/test_logprobs_support.py`, `tests/vlm/test_resopt_fix1.py`, `tests/vlm/test_resopt_vlm.py`, `tests/vlm/test_s7s_answers.py`, `tests/vlm/test_s7s_calibration_and_prompts.py`, `tests/vlm/test_s7s_chunk_sets.py`, `tests/vlm/test_s7s_probes.py`, `tests/vlm/test_s7s_queue.py`, `tests/vlm/test_s7s_resume.py`, `tests/vlm/test_s7s_settings.py`, `tests/vlm/test_s7s_stage.py`, `tests/vlm/test_t032_d1_bind.py`, `tests/vlm/test_vlmcal_binding.py`, `tests/vlm/test_vlmcal_fix1.py`, `tests/vlm/test_vlmcal_fix2.py`, `tests/vlm/test_vlmfitext.py`, `tests/vlm/test_vlmgate_stop.py`, `tests/vlm/test_vlm_client.py`, `tests/vlm/test_vlm_provider_requests.py`, `tests/vlm/test_vlm_settings.py`.

PM-only later run also includes the slow direct importers, profile key-effect/config sweep and digest-pin suites named in the brief.
