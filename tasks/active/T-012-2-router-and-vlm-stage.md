# T-012 piece 2: S6 router and the S7 adjudication stage

## Task brief

- **Task name:** piece 2 of [T-012](T-012-flags-router-decisions.md): the S6 router ([docs/stages/S6-router.md](../../docs/stages/S6-router.md)) and the S7 adjudication stage over the merged client ([docs/stages/S7-vlm.md](../../docs/stages/S7-vlm.md), [VLM rules](../../docs/rules/VLM_VERIFIER_RULES.md)), including the handling of a `LedgerError` inside a run. R-IDs: R-001, R-004, R-006, R-020, R-031, R-032.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: calibrated bands, a resumable stage of concurrent VLM requests under a call budget.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke only when the PM authorizes it).
- **Current status:** Step 0 written, waiting for PM answers.
- **What was already done:** see the parent task file; approach note of the scout under `.tmp/T-012/approach.md` (local).
- **Expected output:** stages `router` and the S7 stage, resumable per shard, Parquet tables per [contracts](../../contracts/README.md), CPU tests on tiny synthetic tables and a labelled fake OpenAI-compatible server.
- **Constraints and security cautions:** as the parent; decision 138 confirmed: S6 and S7 refuse at load while their values are sentinels; a request stopped by ledger contention is recorded as unadjudicated with a warning, goes to review in this run and is asked again on resume; no paid call.
- **What must not be repeated:** a 0.5 threshold or any typed value; changing `client.py`, `ledger.py`, `transport.py` (T-012c owns them), T-010 or the other pieces' files.
- **Ignored evidence paths:** None.

### Research required before code

Planned (each becomes a `Research evidence` row; all read from installed source in this worktree, no network):
1. `ShardWriter`/`resume_check` (`src/curation/storage/shards.py`): can one shard key be re-committed by a new attempt after a partial run (retry of unadjudicated rows)? Planned: source-verified plus a test.
2. `VlmClient.run` outcome classes for 400/404/413/422 (`client.py` 593-640), `LedgerError`, `BudgetExhausted` with `attempts_sent`: source-verified (done: 401/402/403 only are `BACKEND_STOP_STATUSES`; 413 is a final per-request `ProviderRejected`).
3. S3 reader (`curation/concepts/reader.py`) columns, null rules (`own_margin` null for the last, `proto_cos_own` null, `z` null) and `ConceptsStale`: source-verified in step 1.
4. `read_thumbnail` (`decode/shard.py:212`) and the `features.thumb_*` columns: source-verified; `PreparedImage` never upscales (done, `images.py`).
5. Profile machinery: `ReadRule`, `MODES["route"]`, `check_mode` refuse `fit_from_*` for S6/S7 keys without `tolerant_in` (done, `reads.py` 185-200); the keys I add need rules and spec entries.
6. Fake OpenAI-compatible server in `tests/vlm/doubles.py`: reuse, check it can return logprobs, no logprobs, 400, 413, refusal, 429.
No external claim is needed (no new note; N146 to N148 reserved for anything the build finds).

### Configuration impact

Draft (final rows in the Configuration audit after approval). New profile keys, each validated, in both example profiles, refused when absent or out of range, overridden in a test:
- `router.calibrator.artifact` (filename under `data_root`), `router.calibrator.keyword_features` (enum subset), `router.absent_proto_cos_max` (`fit_from_gt`; second signal for `absent`, Q2), `router.shard_clusters`, `router.workers`.
- `vlm.stage.chunk_requests` (requests per S7 shard), `vlm.stage.calibration_artifact` (filename under `data_root`), `vlm.stage.workers` for thumbnail reads.
- A role `vlm.roles.keyword_scorer` (prompt `keyword_visibility_abcd_v0`, bound to S7, Q4).
- Read rules for `paths.thumb_*`, `paths.thumb_long_side` (S7), and the new keys; both example profiles.
Existing keys read: `router.*`, `concepts.top_k`, `concepts.health.*`, `vlm.image_max_side`, `vlm.image_resample`, `vlm.max_calls_per_cluster`, `vlm.keyword_verification.*`, `vlm.budget_calls.*`, `vlm.budget_ledger`, `vlm.roles.scorer.*`, `vlm.backends.*`. Stage hashes include every value read plus the artifact sha256 and the thumbnail settings. Device: CPU only.

## Step 0

**Unknowns and failure modes.**
- Missing evidence (no `concept_scores` row, `embedding_status` not ok): band `uncertain`, null p, never `absent` (R-001).
- Null features (`z` with MAD 0, last `own_margin`, `proto_cos_own` of a one-image folder, no `proto_cos` for candidates, no `margin`/`proto_cos` in `keyword_scores`): the artifact must carry a fitted fill value per feature or the stage refuses; no typed imputation.
- Global order versus shards: the budget must go to the highest priority first, so S7 shards are consecutive chunks of the globally sorted queue, not S6 shards.
- Retry of unadjudicated rows on resume needs a re-commit of a shard (research 1); a deterministic rejection or a refusal is final and not re-asked.
- Tail latency at chunk boundaries (a chunk waits for its slowest request); measured, not claimed.
- Thumbnail pixels: a thumbnail is capped by `paths.thumb_long_side`, so a larger `vlm.image_max_side` changes nothing; calibration depends on pixels sent.
- Another worker's files (flags, representative table, T-010 `concept_relations`) are not in this worktree: I read them only through contract-shaped synthetic tables; their real file names are unknown.
- Hazard map of the scout (items 2, 3, 5, 6, 7, 8) applies; item 4 (rep changing on resume) is handled by binding `input_digest` to the representative table's attempt.

**Questions (ranked).**
1. Pixel source. Proposal: the S1 thumbnail of the representative content (S7 doc says "representative thumbnail"), `vlm.image_max_side` applied by the client to it (never upscaled), `paths.thumb_long_side` and thumbnail quality in the S7 stage hash and in the calibration identity (`image_source: thumbnail`). Dropped: reading the original file (re-decode, remote roots, input-root coupling). With `null`, the thumbnail is what is sent; I document that "original" means the thumbnail here.
2. The second signal for `absent`. The doc says "the prototype signal agrees" but gives no limit. Proposal: new fitted key `router.absent_proto_cos_max` (`fit_from_gt`; own `proto_cos_own` at or below it); null `proto_cos_own` means the signal is unavailable, so the cluster is `uncertain`, never `absent`.
3. Calibrator artifact contract (decision 138.1) and the VLM calibration (138.4). Proposal: JSON, no pickle, `router_calibrator.v0`: `kind` (`logistic` or `gbm` as plain tree arrays, a numpy evaluator), identity (`embedding model_id`, S3 `stage_hash` it was fitted on, `fit_id`, evidence report path, `sha256` of the body), two heads (`concept`, `keyword`) each with ordered `features`, weights or trees, per-feature `fill` values; refused when the file is missing, the `features` differ from the profile, the model or S3 identity differs, a fill is missing, or `kind` differs from the profile. VLM side: `vlm_calibration.v0` JSON, entries keyed by (`scoring_mode`, `provider`, `model_id`, `prompt_id`, `image_max_side`, `image_source`) mapping the raw `p_C+p_D` to a calibrated probability (isotonic knots or Platt); the stage writes raw letters plus `p_present` (calibrated). A mode the probe selects that has no entry gives null `p_present`, warning `CALIBRATION_MISSING`, status unadjudicated (modes never mix). Tests use a labelled fitted double.
4. Keyword prompt and `client.py`. `prompt_id` is a role property in the client hash, so per-keyword requests cannot carry `keyword_visibility_abcd_v0` through the `scorer` role without a wrong `request_hash`. Proposal: a fourth profile role `keyword_scorer` (own prompt id, bound to S7, same backend by default), no client change. Alternative for T-012c: a per-request `prompt_id`. Also: `subset_call` has no prompt or schema contract, so the stage refuses `vlm.keyword_verification.form: subset_call` at load until A16 provides one (`per_keyword_calls` is built).
5. Inputs from other pieces. Proposal: (a) S6 does not gate on `flags` (stages write scores, S8 combines; a flagged image can be a correct member) and reads the representative from piece 1's table (name and columns to be confirmed by the PM); (b) `concept_relations` absent at run time: run unfiltered, warning `RELATIONS_ABSENT`, calls bounded by `vlm.max_calls_per_cluster` (recall-safe); (c) `priority` is a pure function of `p_present` and the band edges, ties by `content_id`, no new constant.

**Plan** (finish line: new tests green once each after the last edit, `tests/router` prefix `test_s6_`, `tests/vlm` prefix `test_s7s_`, `tests/profile`; ruff check and format clean; audit table complete).
1. Profile: spec, read rules, both example profiles, `keyword_scorer` role, tests (override and refusal per key).
2. `src/curation/router/`: settings (sentinel refusal at load), calibrator artifact loader and evaluators, features, bands, priority, candidates, tables, stage hash, resumable run per shard (one writer per shard), synthetic-table tests of every band including the multi-keyword `partial` rules and the unhealthy-folder route.
3. `src/curation/vlm/stage.py` (plus small helper modules): global queue by priority, chunked shards, prompt builders (verbatim keywords and description), thumbnail reads, `client.run` per chunk, outcome mapping (`ok`, `refused`/`PROVIDER_REFUSED`, per-request rejection, `LedgerError` and budget exhaustion to unadjudicated with reasons, stage stop on 401/402/403/backend down), calibration, `vlm_calls` per chunk, resume that re-asks only retryable unadjudicated rows.
4. Tests against a labelled fake OpenAI server: logprobs, fallback warning, 400/413/422 per request, refusal, 429 and budget exhaustion, ledger contention double, image size cases, resume, `image_max_side` override; 3 to 10 targeted mutants on a scratch copy.
5. `contracts/README.md` rows of `routing` and `vlm_calls` (columns, new warning codes), `docs/stages/S6` and `S7` notes; hand-off. Dev-GPU smoke with `llama-server`: `not_run` unless the PM authorizes it.

**Needs outside my scope.** `client.py`, `ledger.py`, `transport.py`: nothing now (a per-request `prompt_id` would simplify Q4 later). Piece 1: the representative table's name and columns. T-010: the `concept_relations` reader or file name.

## Steps

- Step 0 written; stopped for PM answers.

### PM answers (decision 138 plus the 2026-11-12 reply; PM decisions pending user review unless marked)
1. Pixel source (user decision 89, verbatim: "null sends the original image, a number N downsizes an image whose longest side exceeds N so that it equals N with the aspect ratio kept; applies to every VLM provider"). Applied: S7 reads the representative's ORIGINAL file from its input root, read only (`Storage.input_view`, root resolved against the project root like S0), and hands the bytes to the client, whose `prepare_image` applies `vlm.image_max_side` (null: bytes untouched; N: downscale to longest side N, ratio kept, never upscaled; no thumbnail is involved). `image_source: original` and `image_max_side` are in the stage hash and in the calibration key.
2. `router.absent_proto_cos_max` (`fit_from_gt`) added; a null `proto_cos_own` gives `uncertain`.
3. `router_calibrator.v0` and `vlm_calibration.v0` as JSON with plain arrays (schemas in `contracts/schemas/`, documented); refused on any mismatch; a probed mode with no entry gives null `p_present`, `CALIBRATION_MISSING`, unadjudicated.
4. Fourth role `keyword_scorer` (own prompt id), no client change; `subset_call` refused at load until A16.
5. `clusters_rep` (stage `dedup_rep`, shard `all`, `occurrence_id` a struct `{source_id, relative_path}`, as piece 1's draft); `concept_relations` read only through an injected provider (`run_router(..., relations=...)`); absent: unfiltered plus `RELATIONS_ABSENT`.
6. S7 shards are chunks of the globally sorted queue. **ShardWriter re-commit finding (source-verified, `storage/shards.py` 55-160, 205-233):** a new `ShardWriter` for the same (stage, shard) gets a new random attempt directory and replaces the state file atomically; the old attempt's files are orphans (swept later, never read). So re-committing a chunk after re-asking its retryable rows is safe: one writer, state file last. A test proves it.

### Progress log
- Done: profile spec (`router.calibrator.artifact`, `.keyword_features`, `router.absent_proto_cos_max`, `vlm.stage.chunk_requests`, `vlm.stage.calibration_artifact`, role `keyword_scorer`), read rules, both examples, schema regenerated, test cases added to tests/profile (OVERRIDES/REFUSALS, roles set). `src/curation/router/` (settings, artifact, calibrator, bands, tables, inputs, run, `read_routing` index) and `src/curation/vlm/stage*.py` (settings, prompts, calibration, tables, stage) written; ruff clean.
- Decisions of mine: S6 shard = S3 score shard, a cluster is routed in the shard that holds its representative occurrence; priority = 1 - |p - mid| / max(mid, 1 - mid), mid from the two profile edges, null p gives 1.0; partial band asks keywords only (no composite call); queue = own (uncertain) or keywords (partial) then candidates, cut at `vlm.max_calls_per_cluster`; retryable rows = LEDGER_CONTENTION, BUDGET_EXHAUSTED, QUOTA_EXHAUSTED, PROVIDER_STOPPED, PROVIDER_UNAVAILABLE, BUDGET_NOT_SET; stop (budget, 401/402/403, final 429, whole chunk failed on connection) ends the run after recording the current chunk, later chunks not run; `vlm.keyword_verification.p_min` marks `verified` on keyword rows.
- Done after that: tests, schema files, docs, mutants, audit (see the Completion report).

## Completion report

- **Work completed:** S6 router (`src/curation/router/`: settings, artifact and calibrator loaders, bands, priority, candidates, tables, resumable `run_router`, `read_routing`) and S7 stage (`src/curation/vlm/stage*.py`: settings, prompts, calibration, tables, `run_adjudication`) over the unchanged client; profile keys, read rules, role `keyword_scorer`, both example profiles, schema regeneration; schemas `router_calibrator.v0` and `vlm_calibration.v0`; docs (`contracts/README.md` rows and warnings, S6 and S7 stage docs, `prompts/README.md` structured form); `pyproject.toml` mypy lists extended to `tests/router` and the new S7 test files.
- **Result and evidence (each run once after the last edit, CPU only, `CUDA_VISIBLE_DEVICES=-1`, through `test_slot.py`):** `tests/router` plus `tests/vlm -k s7s` plus `tests/profile/test_schema_export.py`: 642 passed (255 s). `tests/profile` full: 1241 passed, 2 skipped, 1 failed (`test_the_profile_schema_refers_to_the_one_derived_role_definition` expected 3 role refs; fixed to 4, re-run alone and with the schema-drift tests: 5 passed; the rest of the suite did not change after that run except through the S7 test and format edits that `tests/profile` does not read). `ruff check` and `ruff format --check` on `src`, `tests/router`, `tests/vlm`, `tests/profile`: clean (180 files). `mypy` (project config): no issues in 252 files. `eol_check`: clean. A first S7 run hung for more than 10 minutes: cause was my test creating an unstarted `Double()` and calling `stop()` (`shutdown()` blocks); removed.
- **Mutants (10, scratch copy `.tmp/mut/w`, unmutated copy passes):** M1 absent without the second signal, M2 multi-keyword threshold, M3 priority around a typed 0.5, M4 present edge `>=` to `>`, M5 403 not a provider stop, M6 queue order reversed, M7 spent budget not retryable, M8 Platt sign, M9 image size out of the stage hash, M10 `general_only` queued: all killed. M9 and M10 first survived (the hash test used a different calibration per profile, and the `general_only` row had no concept); both tests were strengthened and the mutants killed on re-run.
- **Important changes and reasons:** decision 89 pixel source (original through the storage layer, `image_max_side` in the stage hash and calibration key); every error row names its reason in `warnings` and the stage report counts every row warning (found by the unreadable-image test); `QueueItem`/call ids are stable so a resume asks only retryable and missing requests; the S7 shard is a chunk of the globally sorted queue and re-commit uses a new attempt (source-verified, test).
- **Problems, risks and remaining work:** thresholds, calibrator and VLM calibration are `fit_from_*` or absent until T-022b, so both stages refuse a real profile today (by design). `StorageStageInputs` and `StorageInputs` (the real S3 and `dedup_rep` readers) are not exercised against a real S3 run: `not_run`. Real `concept_relations` wiring (T-010) and piece 1's real `clusters_rep` file are not available in this worktree (synthetic tables of the contract shape). Dev-GPU `llama-server` smoke: `not_run` (not authorised). Chunk tail latency is not measured.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can a shard be re-committed by a new attempt (resume of retryable rows)? | `src/curation/storage/shards.py` 55-160, 205-233 | raw | a new `ShardWriter` gets a new random attempt directory and replaces the state file atomically; old files are orphans. `test_s7s_a_spent_budget_leaves_the_rest_unadjudicated...` asserts `attempt_id` changes and the stage hash stays | source-verified plus test |
| Which outcomes stop the client? | `src/curation/vlm/client.py` (`BACKEND_STOP_STATUSES`), `ledger.py` | raw | 401, 402, 403, `BudgetExhausted`, `QuotaExhausted` stop; 400/404/413/422 are per-request `ProviderRejected`; `LedgerError` has `attempts_sent` 0. `test_s7s_every_error_class_has_one_recorded_verdict` and the 400/413/422 and 401/402/403 loopback tests | source-verified plus test |
| S3 columns and null rules | `curation/concepts/reader.py` | raw | `z`, `own_margin`, `proto_cos_own` can be null; `ConceptsStale` exists; handled by per-feature fills and the `uncertain` rule | source-verified |
| Pixel source | user decision 89, `curation/vlm/images.py` | raw | `prepare_image`: null sends bytes untouched, N downsizes keeping the ratio, never upscales; `test_s7s_the_original_image_is_prepared_by_vlm_image_max_side` (null, 16, 1024) | source-verified plus test |
| Profile machinery | `profile/reads.py`, `model.py` | raw | a `fit_from_*` value read by S6/S7 is refused unless `tolerant_in`; new keys have read rules | source-verified plus test |
| Loopback double shape | `tests/vlm/doubles.py` | raw | logprobs, no logprobs, refusal, 4xx, early close available; an unstarted `Double()` hangs on `stop()` (found and avoided) | source-verified |
| External claims | none | n/a | no new external API or number; notes N146-N148 not used | n/a |

### Configuration audit

Tests: S6 `tests/router/test_s6_settings.py` (override `test_s6_a_non_default_value_reaches_the_settings`, absent `..._missing_key_is_refused...`, range `..._out_of_range_value_is_refused`, sentinel `..._fit_sentinel_is_refused...`); S7 `tests/vlm/test_s7s_settings.py` (same four); profile `tests/profile/test_validation.py` (OVERRIDES and REFUSALS cases).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Calibrator kind | `router.calibrator.kind` | text in {logistic, gbm}, sentinel refused at load | both examples (`fit_from_gt`) | override in `test_s6_both_calibrator_kinds_route`; sentinel refusal `test_s6_a_sentinel_profile_never_reaches_the_stage` | configurable |
| Calibrator features (concept head) | `router.calibrator.features` | enum subset, must equal the artifact's list | both | calibrator feature-mismatch refusal in `test_s6_calibrator.py` plus profile OVERRIDES/REFUSALS | configurable |
| Keyword head features | `router.calibrator.keyword_features` | enum subset of {rank_fraction, z, is_own}, non-empty | both | override `["z"]` (profile), `[]` refused | configurable |
| Calibrator file | `router.calibrator.artifact` | plain filename under data root | both (`router_calibrator.json`) | `other_calibrator.json`; `a/b.json` and empty refused; missing file `test_s6_a_missing_or_mismatched_calibrator_refuses_the_run` | configurable |
| Present / absent / candidate / keyword edges, precision target | `router.present_p_min`, `absent_p_max`, `candidate_p_min`, `keyword_present_p_min`, `precision_target` | fraction; `absent_p_max < present_p_min`; sentinel refused | both (`fit_from_gt`) | `test_s6_other_edges_change_the_band`; range and sentinel refusals | configurable |
| Second signal limit | `router.absent_proto_cos_max` | number in [-1, 1], sentinel refused | both (`fit_from_gt`) | profile override -0.5, refused 1.5 and text; `test_s6_band_rule` | configurable |
| Candidate depth | `concepts.top_k` (read) | existing validation | both | `test_s6_the_candidate_limit_and_top_k_come_from_the_profile` | configurable |
| Folder health | `concepts.health.*` (read), null `healthy` | existing validation; null refused | both | `test_s6_a_null_health_value_is_refused_not_guessed` | configurable |
| Sources and modes | `input.sources[].id/root/mode` | known mode, unique id | both | `test_s6_a_source_with_an_unknown_mode_or_a_repeated_id_is_refused`; S7 `input.sources` override and refusals | configurable |
| S6 workers | `runtime.cpu_workers` | integer or auto | both | `test_s6_auto_workers_resolve_to_a_positive_count` | configurable |
| S7 chunk size | `vlm.stage.chunk_requests` | integer >= 1 | both (64) | 9 override; 0, 2.5, true, sentinel refused | configurable |
| Calibration file | `vlm.stage.calibration_artifact` | plain filename | both | `other.json`; `a/b.json`, empty refused; missing file `test_s7s_a_configuration_without_a_calibration_entry_is_refused_before_any_request` | configurable |
| Calls per cluster | `vlm.max_calls_per_cluster` | integer >= 1, sentinel refused | both | `test_s7s_the_cap_per_cluster_comes_from_the_profile...` | configurable |
| Keyword form and verified limit | `vlm.keyword_verification.form/p_min` | enum; `subset_call` refused at load; fraction | both | 0.9 / 0.3 overrides; `both`, 1.5 refused; `test_s7s_subset_call_is_refused_until_experiment_a16...` | configurable |
| Image size sent | `vlm.image_max_side` | null or integer >= 1 | both | `test_s7s_the_original_image_is_prepared...` (null, 16, 1024); 0 and 1.5 refused; stage hash test | configurable |
| Call budget | `vlm.budget_calls.<backend>` | integer, `ask_user` refused | both | `test_s7s_a_spent_budget_...`; `test_s7s_an_unset_call_budget_refuses_the_stage` | configurable |
| Roles scorer, keyword_scorer, backends, endpoints, concurrency, retries | `vlm.roles.*`, `vlm.backends.*` | existing client validation | both (dev overrides keyword_scorer) | existing client tests plus `test_s7s_the_keyword_role_is_required`, prompt id refusal | configurable |
| Reads of the stages | `storage.read.**` rules | read rules for S6 and S7 | n/a | profile read-rule tests | configurable |
| Band names, status and reason codes, table columns, `router.v1` code version | source constants | fixed vocabulary of the tables | contracts/README.md | table tests | protocol-bound |
| Artifact format ids `router_calibrator.v0`, `vlm_calibration.v0`, methods platt and isotonic, image source `original` | source constants | exact match or refusal | `contracts/schemas/` | `test_s6_schemas.py`, calibrator and calibration refusal tests | protocol-bound / artifact-bound |
| Retryable reason set, stop statuses | source constants (`BACKEND_STOP_STATUSES` from the client) | decision 138 | docs/stages/S7-vlm.md | `test_s7s_every_error_class_has_one_recorded_verdict` | safety-bound (R-001: a doubt is never absent) |
| Priority of a null probability (1.0) and the `mid` formula | derived from the profile edges | pure function | n/a | `test_s6_priority_peaks_in_the_middle_and_missing_evidence_is_first` | derived, no typed edge |
| Loopback URLs, identity calibration maps | tests only | n/a | n/a | n/a | test-only |

No row is a `defect`: no model, endpoint, device, threshold, budget, timeout, retry or directory is typed in the new source.

## Handoff

- **Current status:** built and green on the checks above; ready for review. Not committed (workers never commit).
- **What was already done:** profile keys and read rules; `src/curation/router/`; `src/curation/vlm/stage*.py`; tests `tests/router/test_s6_*`, `tests/vlm/test_s7s_*`; two artifact schemas; docs and contract rows; 10 mutants killed; Configuration audit above.
- **What the next agent must do:** (1) T-022b: write the fit mode that produces `router_calibrator.v0` and `vlm_calibration.v0` and the `fit_from_*` values, with an evidence report; (2) wire the real inputs at the merge: piece 1's `clusters_rep` file, T-010's `concept_relations` provider (`run_router(..., relations=...)`) and the S3 readers, then run an S3-chain integration test of `StorageInputs` and `StorageStageInputs` (reuse `tests/concepts/c_helpers.py`); (3) a dev-GPU `llama-server` smoke only when the PM authorises it; (4) A16 may later give `subset_call` a contract.
- **What must not be repeated:** a 0.5 threshold or any typed edge; changing `client.py`, `ledger.py`, `transport.py`; an unstarted `Double()` with `stop()` in a test (it hangs); copying the whole suite to mutate (the scratch copy needs `tests/router`, `tests/vlm`, `tests/storage`, `tests/stages`, `src`, `configs`, `contracts`, `prompts` and `pyproject.toml`, and an absolute basetemp).

### Noticed, not done

- `docs/stages/S6-router.md` still lists thresholds as `fit_from_gt`; correct, no change needed.
- The `flags` table is not read by S6 (S8 combines); confirm with the PM.
- PM decisions pending user review: answers 2 to 6 above, including the `RELATIONS_ABSENT` unfiltered run and the retryable-reason set.


## AUTO PROGRESS 2026-11-12T07:18:20+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67):
  - `## t012-s67`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M src/curation/profile/model.py`
  - `M src/curation/profile/reads.py`
  - `M tasks/active/T-012-2-router-and-vlm-stage.md`
  - `M tests/profile/profile_helpers.py`
  - `M tests/profile/test_roles.py`
  - `M tests/profile/test_validation.py`
  - `?? src/curation/router/`
  - `?? src/curation/vlm/stage.py`
  - `?? src/curation/vlm/stage_calibration.py`
  - `?? src/curation/vlm/stage_prompts.py`
  - `?? src/curation/vlm/stage_settings.py`
  - `... 7 more lines`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\vlm\test_s7s_stage.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\vlm\test_s7s_queue.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\vlm\test_s7s_calibration_and_prompts.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\vlm\test_s7s_settings.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\vlm\s7s_helpers.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\router\test_s6_router.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\router\test_s6_bands.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\router\test_s6_calibrator.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\router\test_s6_settings.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s67\tests\router\s6_helpers.py`
- last assistant text: Now the S7 helpers.
