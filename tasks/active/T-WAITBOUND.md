# T-WAITBOUND — Agent Task and Configuration Audit

## Implementation Step 0 (approved, decisions 728 and 729)

- R-031. All five remaining inventory defects are must-fix. The open issue is ownership when a router fold or shard outlives its caller.
- Implement one bounded collection and teardown pattern, carry the outer fit deadline into router folds, and retain resources until the last borrower returns. Finish with five stuck-double checks, zero inventory defects, the requested CPU and static checks, and targeted mutants.
- PM decision pending user review: use 3600 seconds as the example decision and fit pool deadlines, matching the example review pool deadline scale. The dev profile and overlays inherit the base settings. This is a reversible operational choice.

## Continuation Step 0 (approved by brief, decision 729)

- QA continuation: environment-origin assertion passed with the authorized scratch script; import resolved to this worktree's `src/curation/__init__.py`. The previous environment blocker is resolved.
- Progress: traced replay's caller (`fit/probe_confirm.py`) closing its store, and the router-fold pool running within an experiment worker. Next: coordinate leases, cancellation and cluster-index custody across both nesting levels.
- Attempted `tests/profile/test_config_key_effect.py tests/test_unbounded_waits.py` through `test_slot.py`; it remained waiting for one of two slots and was interrupted before pytest started. No test result was obtained; the command exited and no process from it remains.
- Unknowns: stage deadline propagation, nested fit cancellation, and custody of storage and the decision cluster index on abandoned workers.
- Plan: trace settings and resource ownership; implement the five must-fix waits with configured deadlines and bounded teardown; run the requested final-byte checks and mutants. Finish when no inventory defects remain and all named checks pass.
- Research: decision workers share a cluster index closed in a finally block; fit router folds run inside an experiment worker. Both resources and nested work require coordinated lifetime handling before editing runtime code.
- Environment gate: the interpreter-origin assertion with the required environment variables was blocked before execution by the `git_guard` PreToolUse hook (two findings). Brief footer rule 2 forbids retrying or rewording a denied command; no test environment was established.
- Continuation result: no runtime edits made. Five inventory rows remain defects; deadline configuration impact and audit for those rows remain incomplete. The requested final-byte tests, five stuck-double tests, mutants, ruff and both mypy targets are `not_run` because the environment gate was denied. Earlier worker results below apply only to earlier bytes and do not establish this continuation's done check.
- **Current status:** IMPLEMENTING; environment gate resolved, five waits still incomplete.
- **What was already done:** read the task, canonical PM design, footer and config-audit/handoff skills; traced the five sites, nested fit work, decision cluster-index closure and storage leases. Existing changes are preserved.
- **What the next agent must do:** complete configuration impact, the five waits, tests, inventory, audits and all requested checks; leave scratch cleanup to the PM.
- **What must not be repeated:** do not close the cluster index or storage while workers still use them; do not count prior checks as final-byte verification.

## Step 0 (approved: decision 728)

- **Unknowns and failure modes:** A blocked thread cannot be forcibly stopped; returning while it continues may compromise output ownership or process exit. Deadline scope, safe cancellation, and profile-key coverage need verification. Eight inventory entries must match the actual AST sites.
- **Questions:** 1. Code-start authorization was supplied verbatim in QA feedback (decision 729). 2. Which existing timeout applies to each stage? Determine from callers and schemas; introduce a required value only when no existing key fits.
- **Plan:** (1) Inspect all sites, callers, profile schemas and supervised teardown patterns. (2) Complete configuration impact, then implement bounded, honest failure with controlled teardown. (3) Update inventory and documentation; run the requested tests, lint, types and targeted mutants. Finish when all eight defects are reclassified and all specified checks pass.

## Brief header

- **Goal:** Bound eight defective waits (R-031, R-040; decisions 693, 728).
- **Done check:** No defect rows in the wait inventory; the brief's timeout, configuration, import, structure, lint, type and mutation checks pass.
- **Scope:** Eight named waits, profile keys, tests, inventory and stage documentation.
- **Out of scope:** Other waits, unrelated refactoring, GPU, network, downloads and paid calls.
- **Output:** Site-by-site report under 12 lines; no commit.
- **Step budget:** About 90 tool calls; target 2026-12-06 17:00.
- **Trivial:** no.

## Task brief

- **Task name:** T-WAITBOUND
- **Responsible role:** Implementer.
- **Task difficulty and assigned model:** Not specified.
- **Reasoning effort and reason:** Not specified.
- **Preloaded skills:** config-audit.
- **Current status:** Research in progress; implementation command given (decision 729).
- **What was already done:** Step 0 approved in brief; eight wait sites identified.
- **Expected output:** Bounded waits and associated configuration, tests, inventory and documentation.
- **Constraints and security cautions:** Project interpreter; no secrets, network, installations, GPU, git writes or PM-owned file edits.
- **What must not be repeated:** Do not treat a timed-out thread as stopped; no silent partial success.
- **Ignored evidence paths:** None; no external evidence required for this task.

### Research required before code

Inspect the eight wait sites and callers, `embedding_eval/aigc_materialize.py`, `await_settled` callers, and profile timeout definitions.

### Configuration impact

- Final implementation: `profile.model` requires positive `decision.run.timeout_s` and `fit.timeout_s`; `profile.waits` validates their platform wait bounds. `DecisionSettings`, `FitSettings` and fold-mode `CvSettings` validate the applicable deadline and `runtime.teardown_timeout_s` again. `configs/curation.example.yaml` declares the keys for its inheriting profiles. Stage views, completed fit experiment identities and production fit evidence identities exclude the clocks. Whole-profile provenance continues to include them.
- S8 worker count and cluster-index budget and `fit.folds.k` remain configured as before. The only affected lifecycle settings are pool deadline and teardown; no paths, artifacts, providers, resource limits or inference settings change. Router folds inherit the outer cancellation event and clamp their absolute deadline to its limit. S8 cleanup retains the index and store lease until every submitted task settles; fit keeps experiment and nested-fold leases through their own work.
- Continuation: add required positive finite `decision.run.timeout_s` and `fit.timeout_s` in `profile.model`, stage settings, examples and wait registry; validate `runtime.teardown_timeout_s` at both settings boundaries. These deadlines control execution only and must be excluded from stage and experiment result hashes. Existing worker counts and storage paths are unchanged. Decision worker leases retain storage; cluster index ownership must transfer until all workers settle. Fit experiment and nested fold cancellation must prevent further publication after timeout.
- VOC: add required finite positive `ground_truth.voc_import.timeout_s` to `profile.model` and `VocImportSettings`; use existing required `runtime.teardown_timeout_s` for supervised child termination, validated at both profile and VOC settings boundaries. Add the deadline to the commented example VOC profile and the profile wait-limit registry. `ground_truth.voc_import.workers` remains the existing concurrency value; input and output paths retain their existing validation. Child scratch stays under project `.tmp`.
- Review: add `review.run.timeout_s` (required finite positive wait) to `profile.model`, `ReviewSettings`, wait registry, generated schema and example profiles; it bounds the whole thumbnail-reader pool. Reuse required `runtime.teardown_timeout_s` for settling and hold a `Storage.lease()` for each reader so the backend remains in custody after a close. Existing `review.run.workers` and `read_ahead_batches` remain concurrency controls. Both clocks are excluded from stage-result hashes because they do not alter a completed result. Decision and fit impacts remain under investigation; do not edit their runtime paths yet. No model, provider, device or inference choices are changed.

## Steps

- Implementation: the shared bounded runner, both S8 pools and both fit layers now use absolute deadlines. Next are profile and fixture verification, timeout probes and final checks.
- Entry-point review: the fitted-mode launchers need to preserve the abandonment error while starting deferred storage closure. Their process entry bypasses CPython's executor exit join after an abandoned worker. Other closes continue to use `runtime.teardown_timeout_s`.
- Pin probe through `test_slot.py`: measured four shipped profile identities and the three probe provenance digests; the probe stage-input digest stayed `12ba4aabe4ac3aea6dcb8fd60bf71850251b47c02c8b9be06002ecb567dd5edc`. Historical profile pins and the calibrator retain their prior expected values.
- Verification: the schema generator agrees with the checked-in schema. The explicitly named `test_evidence_hash_scopes` and `test_json_depth` are absent from the worktree and its index. The selection includes all available profile and provenance hash tests and the new clock hash-scope test.
- Verification: the current candidate passed the 17 focused tests. `ruff check` returned `All checks passed!` and `ruff format --check` returned `37 files already formatted`. Sequential `mypy --platform win32` and `mypy --platform linux` both returned `Success: no issues found in 819 source files`.
- Mutation check: `tools/agent-workflow/test_slot.py -- python -B .tmp/T-WAITBOUND/mutate.py` killed 6/6 source mutants. The mutations relaxed the primary wait, removed cancellation, released custody early, removed the parent deadline cap, relaxed teardown and extended only the replay deadline. Only individual changed modules were copied into `.tmp/T-WAITBOUND/mutants/`.
- Sweep infrastructure correction: the long xdist basetemp produced 266–267-character storage paths in `test_gt_config.py`, above its enforced Windows maximum of 259. Stopped that attempt at 21% and shortened the basetemp to the single component `v` under the task scratch directory. Runtime and test source bytes are unchanged.
- The short-path sweep found a silver disagreement-export fixture that constructed review settings without the new clocks. Added explicit test clocks to `tests/ground_truth/test_silver.py`. The remaining 260-character paths will be retried serially to remove xdist's worker directory.
- The sweep found two inline VOC fixtures that omitted the required import deadline. Added test deadlines to `tests/profile/test_cache_input_containment.py` and `tests/profile/test_t_candext_profile.py` so their cases reach the intended containment and profile propagation checks.
- Research: located the eight executor/future wait sites and the supervised materialization pattern. Next: trace settings and authorization.
- Research: decision and fit workers can write stage artifacts; VOC workers can write destination files; review readers hold storage. Returning before workers settle can race resource closure and later runs. Next: establish bounded ownership for each path.
- Design: VOC uses a supervised child because only process-tree termination can stop a blocked copy; the child owns all writes and the labels sidecar remains the completion marker. Decision, fit and review need bounded pool settling with retained store custody; design not yet complete.
- Review design: store leases retain the backend across a timed-out reader; cancel pending reads, allow the configured teardown interval for started reads, and report any still-running reads without a success-shaped result.
- Review implementation: added `review.run.timeout_s`, unhashable clock classification and bounded thumbnail collection/teardown; first targeted batch 44 passed, 1 retained-thumbnail failure fixed; broader batch 247 passed and 1 read-rule failure fixed. Decision and fit sites remain.
- Review verification: config-key checks passed after the read-rule fix; four shipped full-profile hashes were measured and updated, while historical pins remain. Pin rerun: 43 passed.

## Prior completion snapshot

- **Work completed:** VOC supervised-child implementation accepted by PM; review-export waits now use configured deadline, bounded teardown and storage leases. Five decision/fit inventory defects remain.
- **Result and evidence:** VOC: 77 passed, accepted by PM. Review/profile/structure batch: 247 passed and 1 read-rule failure, fixed; subsequent config-key checks passed. Profile pins: 43 passed. Ruff: `All checks passed!`; ruff format: `8 files already formatted`. Full mypy sequentially on win32 and linux: `Success: no issues found in 815 source files` each. Schema export `--check` passed.
- **Important changes and reasons:** VOC child owns writes; parent publishes the completion sidecar after successful child exit and uses the profile deadline and teardown budget. The inventory classifies the child pool under those keys.
- **Problems, risks and remaining work:** Five decision/fit sites remain defective. Full requested module-import sweep, config sweep and mutation testing not_run: continuation step budget exhausted. PM takes scratch cleanup.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Wait sites | `src/curation/{decision/run,fit/cv,fit/run,ground_truth/voc_import,review/export}.py` | Source search | Eight waits located as specified. | source-verified |
| Supervised materialization | `src/curation/embedding_eval/aigc_materialize.py` | Source search | Uses `run_child` with configured deadline and termination budget. | source-verified |
| Executor ownership | `src/curation/decision/run.py`, `fit/run.py`, `ground_truth/voc_import.py`, `review/export.py` | Read raw | Workers capture shared inputs and storage, and some write output; an abandoned thread cannot safely be treated as stopped. | source-verified |
| T-HANG abandonment | `src/curation/teardown.py` | Read raw | `await_settled` records abandonment; Python executor threads may prevent interpreter exit. | source-verified |
| Storage custody | `src/curation/storage/layer.py` | Read raw | `lease()` prevents backend release until its borrower returns; `close()` fences new borrowers and has a bounded wait. | source-verified |
| Executor cancellation and collection | Installed CPython 3.12 `Lib/concurrent/futures/{_base,thread}.py`; repository notes `N137` and `N210` | Read raw | A bounded `wait` returns pending futures. `shutdown(wait=False, cancel_futures=True)` cancels queued work without joining running threads. Done callbacks can run immediately if their future already settled. | source-verified |
| Nested fold custody | `src/curation/fit/{run,router,cv}.py`, `src/curation/fit/probe_confirm.py` | Read raw | Experiment workers may invoke the router fold pool; replay has a separate read-only store owner. Both use leases through the last worker and the fit entry reports abandonment before ending its process. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| VOC import deadline | `ground_truth.voc_import.timeout_s` | positive finite number, wait-limits process check | commented `configs/curation.example.yaml` | `test_voc_timeout_override_and_missing_refused`; `test_voc_supervised_child_timeout_leaves_no_completion_marker`, passed | configurable |
| VOC process teardown | `runtime.teardown_timeout_s` | positive finite number, wait-limits validation | both main examples | `test_voc_teardown_timeout_override_and_missing_refused`, passed | configurable |
| Child capture ceiling | n/a | fixed response protocol maximum | n/a | tests pending | protocol-bound |
| Review export reader deadline | `review.run.timeout_s` | required positive bounded wait | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` | `test_review_deadline_override_and_missing_refused`, `test_review_timeout_waits_for_reader_to_settle` passed | configurable |
| Review reader teardown | `runtime.teardown_timeout_s` | required positive bounded wait | both main examples | `test_review_timeout_reports_running_read_and_retains_storage`, `test_review_timeout_waits_for_reader_to_settle` passed; refusal covered by profile validation | configurable |
| Decision and replay pool deadline | `decision.run.timeout_s` | Required, positive finite platform wait. `profile.model`, `WAIT_KEYS`, `DecisionSettings`. | `configs/curation.example.yaml`, inherited by dev and overlays | `test_pool_clock_override_and_refusal`, `test_stuck_shard_times_out_with_index_and_store_in_custody` in both modes | configurable |
| Experiment and router fold deadlines | `fit.timeout_s` | Required, positive finite platform wait. `profile.model`, `WAIT_KEYS`, `FitSettings` and fold-mode `CvSettings`. | Base example, inherited by dev and overlays | `test_pool_clock_override_and_refusal`, `test_stuck_experiment_returns_within_budget_without_committing` for first/later jobs and nested folds, `test_stuck_router_folds_name_unfinished_items_and_settle` | configurable |
| Decision, experiment and router fold teardown | `runtime.teardown_timeout_s` | Existing required positive finite platform wait, revalidated at both stage settings boundaries and by fold-mode `CvSettings`. | Base and dev examples | `test_pool_clock_override_and_refusal`, both decision timeout variants, all experiment timeout variants, direct fold settle test | configurable |
| Nested clock cap, queued cancellation, worker checkpoints, deferred cluster/backend custody | n/a | Child limit cannot exceed its parent. Check cancellation before starting another item or publishing a new attempt, and transfer custody through worker completion. | n/a | Decision custody variants, fit cases `router` and `health`, direct fold settle test | safety-bound |
| Pool diagnostic names, zero-wait done-result read, minimum executor capacity, failure exit code | n/a | Stage and item identifiers are diagnostic labels. The done-future result read never waits, an executor requires positive capacity, and the fit hard entry uses stage failure status 3. | n/a | Structural wait inventory and `test_pool_hard_entry_reports_abandonment_without_interpreter_join` | protocol-bound |

The configuration and timeout audit ran with project Python through `tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider -q --tb=short --basetemp .tmp/T-WAITBOUND/pytest-focused tests/decision/test_s8_waitbound.py tests/fit/test_fit_waitbound.py tests/profile/test_waitbound_config.py tests/test_unbounded_waits.py`. Unit and labelled double results: 17 passed in 14.93 s. The schema export check also passed. The original waits are absent from the AST inventory, so the five stale rows were removed.

## Prior handoff

- **Current status:** Incomplete; VOC accepted, review export changed, five decision/fit sites remain.
- **What was already done:** Located eight waits and the supervised-child timeout mechanism.
- **What the next agent must do:** Complete configuration impact and implement the five decision/fit waits; run the remaining sweeps and mutants. Command authorization was given in decision 729.
- **What must not be repeated:** Do not claim timeout or tests succeeded without evidence.

## Prior worker completion

- [x] Changes: QA continuation updated configuration-impact planning and the task handoff only; the earlier VOC and review changes remain, and the five decision/fit sites are unchanged.
- [x] Checks: Interpreter-origin assertion passed; the limiter waited for a slot and was interrupted before pytest started. All final-byte tests, mutants, ruff and mypy remain not_run. Earlier worker checks are recorded above and are not final-byte evidence.
- [x] Cleanup: PM owns scratch cleanup; this continuation created `.tmp/T-WAITBOUND/`. No commit made.
- [x] Remaining: Implement the five waits, complete configuration impact and audit, reclassify the inventory and run all requested checks. The earlier environment gate is resolved.

## Completion report

- **Work completed (R-031)**. `bounded_pool.py` supplies ordered deadline-bound collection and cooperative cancellation. `decision/{run,inputs,settings}.py` keeps the decision/replay store and cluster index leased. `fit/{run,cv,cv_settings,router,settings}.py` clamps nested folds to the experiment deadline and keeps both leases through worker settlement. `storage/layer.py`, the fit launchers and `cli/main.py` preserve an abandonment diagnosis while starting deferred closure and allow a hard fit entry to exit past CPython's executor join.
- **Profile, docs and tests**. Validated the two clocks in `profile/{model,reads,waits}.py`, the schema and the base example. Updated `docs/execution.md`, the stale inventory rows, timeout/configuration tests, the affected synthetic fixtures and measured profile/provenance pins. `decision.run.timeout_s` and `fit.timeout_s` both use the reversible 3600-second example. Stage and production fit evidence hash scopes exclude the clocks.
- **Static evidence**. Scoped `ruff check` gave `All checks passed!`, `ruff format --check` gave `40 files already formatted`, and `python -B -m mypy --platform win32` followed by `--platform linux` gave `Success: no issues found in 819 source files` on each target. `python -B -m curation.profile.export --dir contracts/schemas --check` and `git diff --check` passed. The footer digest matched the brief.
- **Sweep evidence (CPU unit/mock/replay)**. `tools/agent-workflow/test_slot.py -- python -B .tmp/T-WAITBOUND/final_tests.py v` selected 370 files with `-n 2`, covering the configs sweep, the digest pins, `test_config_key_effect`, stage fixtures and direct importers of edited runtime modules. It reported 9056 passed, 30 skipped, 80 failed and 44 errors in 4325.16 s. `tools/agent-workflow/test_slot.py -- python -B .tmp/T-WAITBOUND/retry_path_cases.py` passed 115 in 330.68 s, using serial execution and shorter temporary directory names. Its six explicit case arguments were the disagreement-export test in `test_silver.py`, both VOC parameter cases in `test_cache_input_containment.py`, `test_non_default_values_load_and_reach_their_readers` in `test_t_candext_profile.py`, the import command in `test_kwrefit_exclusions.py`, and the manifest-to-overlay test in `test_production_ingestion_cli.py`. The remaining 109 targets were the path failures selected from the original log. Combined unique outcomes: 9171 passed, 30 skipped, five failed. Selection and original traces are in `.tmp/T-WAITBOUND/final-test-files.txt` and `.tmp/T-WAITBOUND/v-failures.log`.
- **Open verification**. Five Windows native process checks failed in the existing `review.process` stop path. Two in `test_rvw_run.py` reported that the recorded child could not be verified as stopped (`test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid`, `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`). Three in `test_rvw_process.py` timed out or returned `still_running` (`test_a_kill_needs_the_creation_time_that_was_recorded`, `test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger`, `test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`). No changes were made to either native process module. The affected test slots were released.
- **Limits and `not_run`**. The named `test_evidence_hash_scopes` and `test_json_depth` are absent from this checkout. Available hash/provenance tests and the new clock-scope checks cover the change. Native Linux execution and live GPU or network tests are `not_run`. No commit. The PM owns scratch cleanup.

## Handoff

- **Current status** TESTING. The five waits are implemented and the inventory has zero defects. Five existing Windows process checks remain red.
- **What was already done** Configuration audit, timeout and custody tests, profile pins, scoped sweep with serial recovery, schema, Ruff, both mypy targets and six killed mutants.
- **What the next agent must do** Review the worktree and verify the five named process cases in the PM's native Windows test environment before integration.
- **What must not be repeated** Keep the recorded focused and mutation evidence for these bytes. Use a short serial basetemp for the affected Windows path cases.

## Worker completion

- [x] **Changes** Implemented all five bounded waits, validated the deadline settings, and cleared the defect inventory.
- [x] **Checks** Recorded 9171 passed and 30 skipped across the sweep and serial rerun. Ruff, both mypy targets, schema validation, and six mutation checks passed.
- [x] **Cleanup** Released the task's test slots. Left scratch for PM cleanup as instructed. The worktree changes are uncommitted.
- [x] **Remaining** Five Windows process-recovery tests failed. `test_evidence_hash_scopes` and `test_json_depth` were absent from the checkout.

## Review findings (read-only reviewer, 2026-12-06)

- **Step 0 (read-only, continued):** unknowns were custody after timeout, how a timeout is classified, refusal of clocks, and whether the 5 process tests fail on main. Plan: read the diff for `bounded_pool`, decision, fit, review, storage and waits; run 1 probe; run the 5 tests on main and on the worktree with `-n 1`.
- **Verdict: PASS.** No P0-P2 defect proven.
- **5-test check:** main checkout (`PYTHONPATH=<main>/src`, import origin asserted): `5 passed in 50.63s`. Worktree bytes (origin asserted): `5 passed in 9.63s`. These tests are not broken by this diff. The diff does not touch `review.process` or `review.run`, so the failures in the `-n 2` 4325 s sweep look like load or timing flakes. That cause is an assumption; it was not reproduced. Logs: `.tmp/T-WAITBOUND-review/{main5,wt5}.log`.
- **Probe** `.tmp/T-WAITBOUND-review/probe_pool.py` (through `test_slot.py`):
  - A, a stuck worker past teardown: `PoolStillRunning` after 0.50 s (timeout 0.2 + teardown 0.3). The message names `stuck`. No resource close happened before the worker returned; exactly 1 close happened after it returned; 0 extra threads.
  - B, a worker that settles within teardown: `TimeoutError` naming `slow, queued`. The queued job never ran; the caller closed resources exactly once; 0 extra threads.
  - C, nested deadline: child due <= parent due, teardown is the minimum of the two, and the stop event is shared.
- **Shards and refusal (read, not executed):** `clock.check` runs inside `shard_writer` before commit. An exception aborts the writer (`storage/shards.py:244-251`), so no shard is half-committed. A shard committed before a late check stays valid and resumes. Clocks are excluded from stage hashes (`test_pool_clock_override_and_refusal`). `local_interval` (`profile/waits.py:205`) refuses bool, 0, negative, NaN and inf. A missing key is refused at the settings and profile levels.
- **P3 (accepted limit):** `fit/__main__.py:217`: `TimeoutError` is a subclass of `OSError` (CPython 3.12.10 MRO checked). A pool timeout that settles within teardown therefore prints `refused: fit experiments timed out ...` and exits 2, which the unified CLI maps to `EXIT_REFUSED`=1. The `PoolStillRunning` case maps to `EXIT_FAILED`=3. Both report non-success with a reason and the stage stays resumable, but they are classified inconsistently. Minimal fix: add `except TimeoutError: print("failed: ..."); return 3` before the `OSError` clause.
- **P3 (accepted limit):** `bounded_pool.py:62-67`: if a deferred `owned.close()` raises inside a done-callback, `concurrent.futures` only logs the error. Pool-held resources are released, but the close failure is not reported to the caller.
- **not_run:** native Linux; full sweep (excluded by the brief). Scratch left: the 2 logs and the probe script (small, cited). Every process the reviewer started has exited.

## QA fix round — Step 0 (R-031, R-001, decision 734)

- Two must-fix findings. Review export admits late reads and accepts completed futures at a zero wait. Its batch publication has no clock check after contact-sheet rendering. The settled fit timeout takes the `OSError` refusal path because CPython makes `TimeoutError` its subclass. Both reproduce through normal entry points in `.tmp/wbr-life/REVIEW.md`.
- The admission audit covered all five waits before code edits. S8 decisions and replay, fit experiments and router folds all use `bounded_pool.run_pool`, which checks before submission and again in the worker before invoking each job. Replay also checks each variant. Nested folds clamp their deadline to the outer fit clock and share its stop event. Review's ordinary and read-ahead, audit and representative thumbnails share the unchecked producer and worker. Both use the same `emit` publication path. The separate VOC wait uses child process supervision.
- The CLI audit also preceded code edits. Unified S8 and review export go through stage-failure handling. Their `OSError` refusal covers storage open. Fit's setup and external/combine/collect catches sit outside these pools. Probe-confirm replay propagates the timeout with no `OSError` refusal catch. The main fit execution catch shadows the timeout. Preserve its `PoolStillRunning` custody path by ordering that handler first.
- No open product questions. First make regressions fail on current bytes. Then enforce per-read admission and the batch publication boundary, route the settled fit timeout to exit 3, and run importer tests, configuration probes, changed-line mutants and static checks. A clock check placed between the sheet and table could strand a sheet. Gate the pair before it starts and finish a pair once admitted. Track each submitted future immediately so a mid-batch refusal still drains it.

### Configuration impact

- `review.run.timeout_s` and `runtime.teardown_timeout_s` remain required positive platform-bounded values in `profile.model`, `profile.waits` and `ReviewSettings.from_values`, declared by the base/dev examples and inherited by overlays. The same review deadline governs the newly checked admission and publication boundaries. Reader workers, read-ahead, batch geometry and teardown are consumed as before.
- `fit.timeout_s` and `runtime.teardown_timeout_s` continue through `profile.model`, `profile.waits`, `FitSettings` and `CvSettings` from the existing example profiles. The change only classifies the settled timeout at the CLI. No profiles, hashes, models, providers, paths, devices, inference or resource settings need edits.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why does completed late work pass a zero wait? | `.tmp/wbr-life/REVIEW.md` F2 and installed CPython 3.12.10 `Lib/concurrent/futures/_base.py:263-301` | Review reproduction and raw source | An already completed future leaves no pending entries. | source-verified, experiment |
| How does a timeout reach the fit refusal catch? | CPython 3.12.10 `TimeoutError.__mro__`, `.tmp/wbr-life/REVIEW.md` F3 and `cli/main.py` | MRO and dispatch path | `TimeoutError` derives from `OSError`. Fit exit 2 maps to unified refusal 1. | source-verified |

### Limits

- **accepted limit, PM decision pending user review** (Codex F1). From the worktree, run `.tmp/wbr-life/run_checks.py .tmp/wbr-life/test_lifecycle.py::test_s8_timeout_returns_with_worker_and_handle` with project Python. Its held-file double ran through a 0.50 s execution deadline and 0.10 s teardown. At return it observed `PoolStillRunning`, a live worker, an open file, one store lease, zero index closes and no S8 state. After release the worker exited, the file and lease closed, the index closed exactly once and no state appeared. A Python thread cannot be stopped by its caller. Deferred custody remains the accepted behavior.

### Steps

- Six regression cases failed through the limiter on original runtime bytes. Five emitted late or accepted late reads. The fit case returned `(1, refused)` with the unfinished-job reason.
- Review checks each read at submission and worker admission, bounds rendering and publication, and retains complete batches on timeout. Fit classifies settled timeouts before generic I/O refusal.
- The importer run passed 849 and skipped 8 in 35 files. Two tests stopped in S8 setup at a 262-character path and passed with a shorter pytest fixture directory. Five previously documented native Windows process recovery checks failed again.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Reader submission, worker admission, render and batch publication deadline | `review.run.timeout_s` | Required, positive and within platform wait bounds. `profile.model`, `profile.waits`, `ReviewSettings`. Equality expires the deadline. | Base and dev examples, inherited by overlays | `test_review_deadline_override_and_missing_refused`, `test_export_checks_deadline_at_reader_admission`, `test_export_refuses_late_publication_and_resumes` | configurable |
| Settle submitted readers and fit workers after a timeout | `runtime.teardown_timeout_s` | Required positive platform wait through the profile and review/fit settings. Futures submitted before a mid-batch deadline remain tracked. | Base and dev examples | `test_pool_clock_override_and_refusal[runtime.teardown_timeout_s]`, `test_review_timeout_waits_for_reader_to_settle`, `test_fit_cli_reports_a_settled_pool_timeout_as_stage_failure` | configurable |
| Fit experiment and nested fold deadlines behind the failure result | `fit.timeout_s` | Required positive platform wait through the profile, `FitSettings` and `CvSettings`. | Base example, inherited by dev and overlays | `test_pool_clock_override_and_refusal[fit.timeout_s]`, `test_stuck_router_folds_name_unfinished_items_and_settle` | configurable |
| Checkpoint reasons and fit `failed:` status 3 | Existing review exception and `cli.outcome.EXIT_FAILED` contract | Exception keeps the unfinished-work diagnostic. The fit-specific handler precedes generic `OSError` and follows `PoolStillRunning`. | CLI protocol and stage diagnostic text | `test_export_refuses_late_publication_and_resumes`, `test_fit_cli_reports_a_settled_pool_timeout_as_stage_failure` | protocol-bound |

### Completion report

- `src/curation/review/export.py` gates read submission, worker admission, rendering and batch publication with the existing clock. A sheet and table admitted before expiry finish together, then a late completion raises. `src/curation/fit/__main__.py` sends a settled timeout to exit 3 and preserves its diagnostic. The focused regressions are in `tests/review/test_rvw_export.py` and `tests/fit/test_fit_waitbound.py`. `docs/execution.md` records the publication boundary and resume behavior.
- CPU unit and contract tests used the canonical `.venv` interpreter with the worktree import origin asserted and `test_slot.py -- python -m pytest -p no:cacheprovider -n 1 -q --tb=short --basetemp <absolute task scratch>`. Failing first selected `test_export_refuses_late_publication_and_resumes`, `test_export_checks_deadline_at_reader_admission` and `test_fit_cli_reports_a_settled_pool_timeout_as_stage_failure`. The focused run selected the entire two changed test files plus `tests/fit/test_fit_run.py`, `tests/decision/test_s8_waitbound.py`, `tests/profile/test_waitbound_config.py`, and `tests/test_unbounded_waits.py`. All 93 passed in 85.74 s.
- The importer run selected all other `tests/review/test_*.py` files importing `curation.review`, `tests/fit/test_production_loader_guard.py` and direct entry-point and export callers in `tests/cli`, `tests/decision` and `tests/ground_truth`. It finished with 849 passed, 8 skipped and 7 failed in 510.12 s. `test_second_judge_batches_remain_runnable` and `test_new_audit_prompt_resets_retry_not_budget` passed in 6.62 s when rerun through the limiter with a short `tmp_path` fixture. The five native process-stop failures are the same nodes listed under **Open verification** above. Those nodes passed in the earlier comparable reviewer runs. The current sandbox run leaves them red. Combined distinct outcomes are 944 passed, 8 skipped and 5 failed.
- Five single-module scratch mutants removed the submit, worker, render and publication checks and the fit timeout handler. All five printed the mutated import origin and failed their intended assertions under `-n 1` through the limiter. Pytest omitted a trailing space after the failing node IDs, so the harness summary flagged them as unverified. The five raw logs verified the kills.
- Scoped `python -m ruff check --no-cache` reported `All checks passed!` and `python -m ruff format --check --no-cache` reported `4 files already formatted`. `python -m mypy --platform win32` and `--platform linux` each reported `Success: no issues found in 819 source files`. Scoped `git diff --check` passed.
- `not_run` full suite, config sweep, digest-pin suites and `test_config_key_effect`. Profile values, schema and hash inputs were outside this fix. Both named configuration probes ran in the focused selection. Native Linux, live providers and GPU checks were also `not_run`. The task scratch was removed after all commands exited, reclaiming about 0.36 GB. The worktree changes are uncommitted.

### Handoff

- **Current status** REVIEWING. Both corrections and the focused checks passed. Five known Windows process-recovery checks failed in this sandbox.
- **What was already done** Reproduced both defects before fixing, audited all five waits and CLI handlers, verified resume and normal fault reporting, and recorded the S8 limit.
- **What the next agent must do** Review the two corrective changes and account for the five known Windows results using the existing native comparison.
- **What must not be repeated** The full sweep, the long Windows fixture paths and the already measured S8 custody reproduction.

## Worker completion

- [x] **Changes** Enforced the review deadline at read admission and batch publication, corrected the fit timeout exit status and recorded the accepted S8 custody limit.
- [x] **Checks** Verified all six failing-first cases and five mutant kills. Ruff and both mypy targets passed. The scoped test runs ended with 944 passed, 8 skipped and 5 known Windows process-recovery failures.
- [x] **Cleanup** All commands exited and the task scratch was removed, reclaiming about 0.36 GB.
- [x] **Remaining** The PM can review the fix and account for the five known native Windows failures using the earlier comparison. The changes are uncommitted.

## Part 2 (decision 739)

### Step 0 (R-031, R-001, R-040)

1. **Unknowns and failure modes:** a spawned process cannot borrow the parent's storage object or closure. A child killed during publication could strand custody, and a child with its own pool could outlive the call. Check how the existing decoder spawns, tracks and reaps workers, how S8 and review reopen reads, and how fit separates computation from publication.
2. **Questions:** none open. The canonical decision 739 selects stoppable process workers, decision 740 retains the 3600 s examples, and decision 734 calls for the simplest implementation.
3. **Plan:** reuse the existing fresh-interpreter launcher and recorded child handles. Keep publication and its lease in the parent, with only read and calculation work in children. Keep router fold workers under parent custody. Prove PID exit and handle release, compare serial and pool output bytes, then run the selected importers, config and pin checks, mutants and static checks.

### Research required before code

- Verify the existing spawn launcher and PID observer, read-only storage admission, fit fold composition, and the shard commit boundary from installed and repository source.

### Configuration impact

- `decision.run.workers`, `decision.run.cluster_index_max_bytes`, `decision.run.timeout_s`, `review.run.workers`, `review.run.read_ahead_batches`, `review.run.timeout_s`, `fit.timeout_s`, `fit.folds.k`, and `runtime.teardown_timeout_s` remain validated in `profile.model` and their stage settings. The base and dev examples declare or inherit the values, with fit folds conditional on the selected confirmation scope. The clocks and geometry preserve existing hash scopes.
- Use the existing `runtime.cpu_workers` budget for the independent fit experiments and cap the worker count by admitted jobs. Fit folds keep their configured fold-count cap. Child reads use the same validated `StorageSettings` and path resolution, backend configuration, read cache, retry and I/O limits as the parent. The process IPC needs no extra path, cache or dependency configuration.
- Spawn, trusted internal IPC, PID identity and parent-only publication are lifecycle invariants. No new material defaults, clock values, model settings, provider settings or profile fields.

### Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| How are worker identities bound? | `src/curation/gpu_pass/stdio.py`, `src/curation/cancel.py`, `src/curation/decode/generation.py` | Decode launches a fresh interpreter with private pipes, adopts the actual child before sending its entry point, and confirms its exit through the recorded process handle. Windows starts the base executable with the venv binding to avoid tracking a redirector. | source-verified |
| Who can safely publish? | `src/curation/storage/shards.py`, `src/curation/storage/layer.py`, `src/curation/storage/authority.py` | The shard state appears at atomic commit. The parent's lease remains in scope. A read-only child has no writer authority or durable worker claim. | source-verified |
| What broke in Part 1? | `.tmp/wbr-life/REVIEW.md` F1 | A blocked S8 read and calculation lane still held an OS handle and a store lease on return. This is a must-fix under decision 739. | experiment |

### Steps

- Located the launcher and all four shared-pool callers plus review export. Design keeps all stage publication and durable custody in the calling process.
- Replaced the stage threads with the shared spawned-worker transport. The first Windows limiter run passed five cases covering S8 timeout custody, S8 serial byte parity, fit experiment ordering and router fold evidence.
- The initial cross-stage run passed 111 checks and exposed five failures in fold test seams, export buffer cleanup and the wait inventory. Corrected those paths. Ruff and both mypy targets passed on the subsequent bytes. Configuration, importer and mutation checks are in progress.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation and use | Example/profile | Non-default override and refusal checks | Retained-literal class |
|---|---|---|---|---|---|
| S8 and replay process count | `decision.run.workers` | Required positive integer in `DecisionSettings` and `profile.model`. Starts at most the admitted shard count. | Base example and inherited overlays | `test_stuck_shard_releases_pid_handle_lease_and_index_at_return` checks one recorded child. `test_t012p3_profile.py` checks override, invalid and missing values. | configurable |
| S8 cluster index memory | `decision.run.cluster_index_max_bytes` | Required positive bytes in `DecisionSettings`. Validated when building the index and copied into each worker's run context. | Base example and inherited overlays | `test_cluster_budget_required_and_validated`, `test_index_once_equals_serial_filter_and_releases` | configurable |
| Experiment process count | `runtime.cpu_workers` | `FitSettings` resolves the existing `auto` CPU quota mode and requires a positive integer otherwise. Admission caps count by jobs. | Base example and inherited overlays | `test_fit_uses_the_validated_runtime_cpu_worker_budget`, `test_fit_process_results_equal_serial_bytes` | configurable |
| Fold process count | `fit.folds.k` | `CvSettings` requires an integer of at least two in folds mode. The same pool runs the pooled refit. | Router-fold example overlays | `test_the_folds_run_concurrently_one_worker_per_fold`, `test_fit_cv.py` and `test_t_fitcv_profile.py` validation cases | configurable |
| Review process count and read-ahead | `review.run.workers`, `review.run.read_ahead_batches` | `ReviewSettings` requires positive workers and non-negative read-ahead. Submission retains the configured batch window. | Base and dev examples | `test_review_timeout_reaps_reader_and_releases_storage`, `test_read_ahead_overlaps_the_render`, `test_review_read_ahead_refuses_missing_and_invalid_values`, `test_t012p3_profile.py` | configurable |
| S8 execution clock | `decision.run.timeout_s` | `DecisionSettings` and the profile require a positive finite platform-bounded wait. The pool checks admission and acceptance, and the caller checks publication. | 3600 s in base, inherited by dev | `test_pool_clock_override_and_refusal`, `test_stuck_shard_releases_pid_handle_lease_and_index_at_return` | configurable |
| Fit execution clock | `fit.timeout_s` | Same bound via `FitSettings` and `CvSettings`. The fold supervisor clamps to the outer experiment clock. | 3600 s in base, inherited by dev | `test_pool_clock_override_and_refusal`, `test_stuck_fit_leaves_no_worker_or_partial_shard` | configurable |
| Review execution clock | `review.run.timeout_s` | Same bound via `ReviewSettings`. Applies at submission, collection, rendering and batch publication. | Base 3600 s, dev 300 s | `test_review_deadline_override_and_missing_refused`, `test_review_timeout_reaps_reader_and_releases_storage`, `test_export_refuses_late_publication_and_resumes` | configurable |
| Teardown observation budget | `runtime.teardown_timeout_s` | Required positive finite platform-bounded wait in each settings loader. On failure the owner kills immediately. Graceful close escalates to kill at the budget, with OS exit required to release custody. | Base deployment setting and dev example | `test_pool_clock_override_and_refusal`, `test_pool_uses_configured_teardown_budget_before_forcing_child_exit` | configurable |
| Spawned storage reads | Existing validated `StorageSettings`, including backend, paths, cache, I/O limits and retries | Read-only workers use the parent's settings and resolved project root. Durable publication remains under the parent's writer authority. | Existing base, dev and backend overlays | `test_review_process_reader_reads_committed_tar_and_matches_serial_bytes`, `test_the_read_cache_setting_chooses_scratch_or_direct_reads`, `test_a_scratch_copy_that_does_not_match_its_checksum_is_refused` | configurable |
| IPC packets, diagnostics and shard format | Existing launcher, PID records, stage names, CLI status and shard contract | A result/error flag, EOF and idle queue sentinel are private protocol values. A zero wait reads a completed future. A missing child exit status prevents releasing custody. | Process and artifact contracts | `test_pool_reaps_owned_pids_on_every_exit`, `test_pool_reaps_child_even_when_adoption_fails`, `test_fit_cli_reports_pool_timeout_as_stage_failure`, serial byte comparisons | protocol-bound, safety-bound, artifact-bound |

### Limits

- Every spawned reader has its own storage connection and may exercise the configured range-read concurrency. S8 supplies one copy of its run context per reader. The byte comparison covers synthetic CPU inputs. Production throughput, peak memory and object-store execution were not measured.
- A terminated scratch fill can leave a recoverable partial cache entry until the configured stale-claim window. The OS releases its handles, and the parent owns commit and release. If the operating system takes longer than the observation budget to attest worker exit, the call retains custody and records a budget overrun when it can return.

### Completion report

- **Work completed (R-031, R-001, R-040)** The decision writer, replay, experiments, folds and review readers use the existing decoder subprocess launcher through `bounded_pool.py`. The parent verifies exit using the launcher’s recorded process handles, then releases its store lease and S8 index. Only the parent publishes durable results. The fit coordinator owns the experiment and fold workers, so a timed-out experiment cannot leave fold grandchildren. The experiment pool reads `runtime.cpu_workers`. The existing 3600 s decision and fit example deadlines implement decision 740.
- **Files** Runtime changes are in `src/curation/bounded_pool.py`, `cli/main.py`, `decision/{inputs,run}.py`, `fit/{__main__,cv,probe_confirm,run,settings}.py`, `gpu_pass/stdio.py`, `review/export.py` and `storage/layer.py`. Updated `docs/execution.md`, the wait inventories, and the scoped CLI, decision, fit, launcher, profile and review tests. The adoption rollback also reaps an unregistered child when startup fails.
- **Windows lifecycle and byte parity** The S8 held-file reproduction recorded the actual worker PID after it opened the file. At return from the 6 s deadline with 0.5 s teardown, the exact child had exited, the file was removable, the lease count was zero, the index had closed once, and neither test shard had state. The decision, replay, fit experiment, pooled fold refit and review tests compared serial and process output bytes. Targeted checks also covered success, worker error, failed adoption, KeyboardInterrupt and a positive teardown interval below monotonic clock precision.
- **Commands and evidence** Project CPython 3.12.10 ran with the worktree package origin asserted, no user-site or bytecode, and scratch under the worktree. The sweep command was `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q --tb=short -n 2 --dist loadfile -m "not real_models and not gpu_smoke" --basetemp <worktree>/.tmp/w2/<c|i|e> --junitxml <report> @<selection>`. The entry-point group also ran `tests/apply/test_spool_retry.py`. The three selected file lists and their recorded outcomes are linked below. [Configs] (worktree scratch `.tmp/w2/configs.txt`, not committed) · [Importers] (worktree scratch `.tmp/w2/importers.txt`, not committed) · [Entry points] (worktree scratch `.tmp/w2/entrypoints.txt`, not committed) · [Verification] (worktree scratch `.tmp/w2/verification.txt`, not committed)
- **Scoped sweep results** Configs, digest pins and `test_config_key_effect` passed with 3367 passed and 11 skipped. The importer run had 4766 passed, 11 skipped and nine failures. The extra entry points and apply spool pin had 483 passed, seven skipped and three known Windows recovery failures. The serial retest recovered seven distinct importer failures, including two fixtures whose xdist paths were 261 characters against the 259-character limit. Across the three non-overlapping sweeps after retests, 8623 passed, 29 skipped and five known recovery cases failed.
- **Final delta** The same limiter and pytest options with `-n 2 --dist loadfile --basetemp <worktree>/.tmp/w2/d` ran the full `test_s8_waitbound.py`, `test_fit_waitbound.py`, both structural gates, and the review process timeout, read-ahead validation and real tar byte comparison. All 32 passed in 45.88 s. The serial delta used `-n 0 --basetemp <worktree>/.tmp/w2/z` for the two absent-cut spies, old NSFW revision, stuck fit and fit pool exit cases, both bootstrap cleanup cases, and the two long-path review fixtures. All 12 passed in 68.96 s. The fit timeout fixture uses a 20 s deadline to allow spawned dependencies to start under Windows test load.
- **Mutation evidence** `<venv python> -B .tmp/w2/mutants.py` ran five single-module scratch mutations through the limiter at `-n 1`, asserting the mutated import origin. All five failed their intended checks for worker kill, index closure, review publish admission, failed-adoption reaping and fit payload publication. The held-file check exceeded its 10 s assertion at 31.765 s with the kill removed. [Verification] (worktree scratch `.tmp/w2/verification.txt`, not committed)
- **Static evidence** Scoped `python -B -m ruff check --no-cache` printed `All checks passed!`. `python -B -m ruff format --check --no-cache` printed `31 files already formatted`. `python -B -m mypy --platform win32` and `--platform linux` each printed `Success: no issues found in 819 source files`. Scoped `git diff --check` passed. The brief footer digest matched.
- **Open checks and limits** The five known Windows recovery failures are named in the verification record and match Part 1. The scope did not change `review.process` or `review.run`. Native Linux, live object storage, GPU, provider calls and the full suite are `not_run`. The two named suites `test_evidence_hash_scopes` and `test_json_depth` are absent. The worktree branch is `waitbound` and the changes are uncommitted. [Verification] (worktree scratch `.tmp/w2/verification.txt`, not committed)

### Handoff

- **Current status** REVIEWING. The scoped implementation, configuration audit, Windows worker checks, serial byte comparisons and final delta are complete. Five known Windows recovery failures remain in the wider test selection.
- **What was already done** Reused the verified subprocess launcher, kept publication in the caller, checked the stuck-file reproduction at return, and ran all three sweeps, the lifecycle delta, five scratch mutants and both static targets.
- **What the next agent must do** Review the changed ownership paths and account for the five recorded legacy Windows cases at integration.
- **What must not be repeated** Reuse the captured scoped test results and use the short serial fixture path for the two Windows path cases.

## Worker completion

- [x] **Changes** Implemented process ownership through normal S8, fit and review entry points. Reviewed the scoped diff on `waitbound`. The changes are uncommitted.
- [x] **Checks** Verified serial byte parity, Windows PID and file-handle release, lease and index release, interruption, startup errors and five targeted mutants. Ruff and both mypy targets passed.
- [x] **Cleanup** All test sessions exited. Reclaimed over 1 GB of task scratch and retained 15,405 bytes of selection lists and verification notes.
- [x] **Remaining** Five known Windows review recovery checks failed. Native Linux and live object-store execution remain unverified.
