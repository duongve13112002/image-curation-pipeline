# T-013a: `curate` command, runnable dev profile and run guide

Stub written by the PM 2026-11-13; filled by the worker from `.agents/policy/AGENT_TASK_TEMPLATE.md`.

## Task brief

- **Task name:** T-013a, command-line entry points (`curate <mode>`) and a run guide for the user's server.
- **Responsible role:** developer (Claude Code worker).
- **Task difficulty and assigned model:** medium feature; Claude Code, Sonnet 5.5, profile `dev-large`.
- **Reasoning effort and reason:** high (a build, S17).
- **Preloaded skills:** config-audit, handoff-report.
- **Current status:** built 2026-11-13, ready for review (see Completion report). Step 0 approved by the PM (PM_POLICY section 4).
- **What was already done:** every stage has an importable run function (S0/S1 to S9, review export and import, fit, ground truth); T-DEMO-1 drove S0 to S4 through a driver script because no entry point existed (`tasks/active/T-DEMO-1-s0-s4-demo-run.md`, gaps listed there).
- **Expected output:** see the assignment message (goal, done check, scope).
- **Constraints and security cautions:** see the assignment message.
- **What must not be repeated:** typing a threshold to make a mode run; a mode that silently skips a stage or falls back when a key is missing.
- **Ignored evidence paths:** None (no Git-ignored evidence is needed for this build).

## Step 0 (2026-11-13)

### 1. Unknowns and failure modes

- **cv2 and spawned decode workers.** `python -m curation` re-imports `curation.__main__` in every spawned decode worker (T-DEMO-1 driver docstring; N125). `__main__.py` must be import-light and guarded, and every stage module is imported lazily inside the mode function, never at module top.
- **A hand-listed key set that can drift.** The per-mode key set already exists: `curation.profile.reads.MODES` plus `READ_RULES`, enforced by `load_profile(..., mode=)` and covered by `test_config_key_effect`. The CLI reuses it and keeps no key list. Two gaps in it (question 1).
- **Stage code reads more keys than `MODES` lists for the review modes.** `DecisionSettings.from_config` (needed by `export_review` and `import_verdicts`) refuses sentinels in S8 keys (`decision.vlm_*`), while `MODES["review-export"]` is `CORE + RX` only, and `review-import` is not in `MODES` at all.
- **`runtime.parallel_stages` has no consumer.** It is in the profile model and example but no source file reads it. The CLI is the first consumer (question 3).
- **Composition roots do not exist.** `route` and `decide` need `StorageInputs`, `StorageStageInputs` and `StorageDecisionInputs`, built by hand today only in tests. The concept tree has no run function wired to a mode, so `relations=None` (the router then carries `RELATIONS_ABSENT`; recall-first, never a lost concept).
- **Exit codes versus docs.** The brief wants `not_run` to have its own exit code. `docs/execution.md` line 36 (S4 phases) says the clusters phase is `not_run` "(exit code 0)", and `fit` exits 0 for a `not_run` experiment. Both are stale or need a reading for the new entry.
- **Placeholders in the dev profile.** T-DEMO-1 filled `vlm.backends.main.model.revision` with `rev-test` (an artifact identity) only so the profile loads (S3 reads the bound relation-labeler backend). Not a measured value.
- **Input root of the shipped dev profile.** `dataset/` must never be a default of a mode I run; I have not yet confirmed whether the loader refuses a root that does not exist (the demo's did).
- **Shared `Storage` between two concurrent stages.** The layer has bounded pools and per-call state files, and stages already run threads against one store, but I found no statement that two stages may share one object (assumption, tested with doubles only).
- **Windows.** No shell syntax in the guide's commands; paths in the guide use forward slashes or the OS-neutral form `python -m curation ...`.

### 2. Questions (ranked; each with my proposed answer, I proceed on it unless told otherwise)

1. **`review-export` / `review-import` and the key set.** Proposed: no change to `reads.py` (out of scope, and `test_config_key_effect` guards it). The CLI maps each command mode to a tuple of profile modes taken from `MODES` and checks them all on the loaded `Config` (`config.check_mode` per profile mode, problems merged into one refusal): `review-export` checks `review-export` and `decide` (what `DecisionSettings` and the `decisions` freshness check read); `review-import` checks `decide`; `route` checks `route`; `score`, `decide` check themselves. The table is 6 lines, tested against `MODES` (every value must be a key of `MODES`), and the PM can later make `review-import` a real mode.
2. **Exit codes.** Proposed: `0` every stage done or resumed; `1` refused (profile or a stage's settings, before any work); `2` bad command line (argparse); `3` a stage failed (a later stage that needs it is shown `skipped`); `4` no failure but at least one `not_run` (stage or filter level). Failure beats `not_run`. `fit` is a pass-through to `python -m curation.fit`: its `0` stays `0` (its per-experiment `not_run` lines are its own output and it exits 0 by its contract), its `2` (refusal) becomes `1`. I will correct the stale "(exit code 0)" text in `docs/execution.md` S4 phases.
3. **Concurrency in `score`.** Proposed: S0/S1 → S2 sequential (S2 needs the decode index), then S3 and S4 concurrently when `runtime.parallel_stages: true` (both only read S2 outputs, write different stages), then S5. `false` runs them in order. Each stage thread returns its outcome; a failure in one lets the other finish its own work, no cancellation. Everything else (S6 → S7, S8 → S9) is a chain with no independent pair.
4. **Placeholders in the dev profile.** Proposed: keep T-DEMO-1's `rev-test`, loopback URL and VLM timeouts, each line labelled "load-only, the user's server profile replaces it; `route` refuses until `fit`"; the VLM is never called by `score`. Alternative (leave them sentinels) would make `score` refuse on the relation labeler's backend, i.e. no runnable dev profile.
5. **Input root and run id.** Proposed: the dev profile's `input.sources[0].root` is a documented placeholder `data/curate-input` (never `dataset/`; the guide says to set it to a scenario crawl folder built by `python -m curation.ground_truth`), and every mode takes `--project-root` and `--run-id` as required arguments, the same style as `curation.fit` (no hidden current-directory default).

### 3. Plan

**Exists:** all stage run functions, `load_profile` with per-mode refusal, `Config.check_mode`, `python -m curation.fit`, `export_review`, `import_verdicts`, `Storage.open`, `READ_RULES`/`MODES`. **Missing:** the entry, the composition of stage inputs for S6 to S9 and the review modes, the exit-code contract, a runnable dev profile, `docs/run-guide.md`, a `[project.scripts]` block.

**Files (new unless noted):**
- `src/curation/__main__.py` (guard only) and the `src/curation/cli/` package: `main.py` (argparse, load, dispatch), `outcome.py` (`Outcome`, exit-code rule), `compose.py` (per-mode stage chains, one function per mode, a `Runners` dataclass whose fields default to the real run functions, imported lazily; tests replace them with labelled doubles).
- `configs/curation.dev.smoke.yaml`: child profile (`extends: curation.dev.example.yaml`, because an `overlay_of` profile may not carry `features`, `dedup`, `vlm`, `input`), `status: ready`, `purpose: smoke`; fills only resource, path and runtime keys, every value labelled and cited (T-DEMO-1 profile and decision 147: `dedup.candidate_search.compute: cpu`, `features.working_size_long_side: 512`); scratch `.tmp/curate-scratch` (outside `data_root`, which is `data`, so the containment rule `storage.scratch.path and storage.data_root must not contain one another` holds and is not loosened). Every outcome threshold stays a sentinel.
- `pyproject.toml`: `[project.scripts] curate = "curation.cli:main"` (no dependency).
- `tests/cli/` (new) and one line in `pyproject.toml` `mypy_path` for it if the helpers need a bare import.
- `docs/run-guide.md` (new) and its row in `docs/README.md`; `docs/execution.md` "Run modes" (flags, exit codes, link), "Agent review hand-off" step 3 sentence "no command-line entry", S4 phases "(exit code 0)". `tools/agent-workflow/doc_budgets.json` only if live documents are listed there (I checked the header; will check the list before adding).
- Task file: this file.

**Mode behaviour:** `score` = decode pass → GPU pass → (concepts ∥ dedup) → `run_s5`; `route` = `run_router` (`StorageInputs`, `relations=None`) → `run_adjudication` (`StorageStageInputs` over `read_routing` and the S3 `concepts` table; the VLM client built by the stage itself, so a missing budget or key refuses there); `decide` = `run_decisions` → `run_export`; `review-export` = `export_review`; `review-import` = `import_verdicts`; `fit` = `curation.fit.__main__.main(rest)`. `apply` is not a mode (argparse refuses it with a pointer to the apply script). Output: one line per stage `<stage>: done|resumed|not_run|failed|skipped: <detail>`; `not_run` always carries the stage's reason; a rerun shows `resumed` from the stage's own counters.

**Steps and finish checks (each maps to the done check):**
1. Task file complete (this Step 0, Configuration impact, Research evidence). *Check: file read by PM.*
2. `outcome.py` + `main.py` + `__main__.py`: parse, load, per-mode refusal with key paths, exit codes, `fit` pass-through. *Check: tests for unknown mode, missing profile, `apply`, refusal naming keys, no refusal for sentinels of other modes' keys.*
3. `compose.py` with the six chains and the S3 ∥ S4 rule. *Check: happy path per mode on a fixture with doubles; `not_run` (dedup clusters, flags filters, dedup_rep) reported with reason and exit 4; failure exit 3 with dependants `skipped`; resume (second run, every stage `resumed`, runners report skipped shards).*
4. Dev profile + `[project.scripts]`. *Check: `python -m curation.profile configs/curation.dev.smoke.yaml --mode score` accepted; `--mode route` and `--mode decide` refused with the sentinel key paths; a test asserts both on the shipped file; the console-script target imports.*
5. Docs (run guide with every section the brief lists, execution.md lines). *Check: link and index lines checked; commands in the guide are executed in a test on the shipped profile where they need no model (`--help`, refusal output).*
6. Tests, targeted mutants (about 3 to 10, scratch copy), `ruff check src tests`, `ruff format --check src tests`, `python -m mypy`, `python -B -m curation.profile.export --dir contracts/schemas --check`, test sets via `test_slot.py` with `-n 2` (cli, profile sweep, config-key-effect, evidence-hash-scopes, json-depth, digest pins). *Check: outputs quoted in the report.*
7. Configuration audit, `Noticed, not done`, scratch removed by explicit path (`.tmp/T-013a/`).

**Not run by me (by rule):** a real `score` on the dev GPU, any VLM call, any model load, network; the PM runs `score` after review with the VRAM check.

## Research required before code

Answered in `Research evidence` below (read at the worktree's main 9b3456c, installed `.venv`).

### Configuration impact

The CLI adds no deployment value of its own; every operational value stays a profile key read by the stage that owns it. What the change touches:

- **New CLI arguments (run selection, not deployment):** `<mode>` (closed set of the documented modes), `--profile` (path, loader-validated, resolved against the project root), `--project-root` (required, no default), `--run-id` (one path component, validated by `Storage.open`; names this run in the registry). Argument-parser defaults: none that choose a model, device, worker count, threshold or path.
- **Concurrency of S3 and S4:** `runtime.parallel_stages` (existing key, bool, schema `profile.v0`; read by no stage today, now by the CLI). Workers inside stages stay `runtime.cpu_workers`, `runtime.gpus`, `runtime.vram_budget_gb`, `gpu_pass.*`, `concepts.run.*`, `decision.run.workers`, `review.run.workers`.
- **Resume:** `runtime.resume`, `runtime.retry_limit` (existing; stages own them; the CLI passes through).
- **Dev profile (new file, values only):** resource, path and runtime keys listed under the plan, each with a profile-load test that the shipped file is accepted by `score` and refused by `route` and `decide`; `storage.scratch.*`, `storage.read/write.*`, `paths.thumb_*`, `features.working_size_long_side`, `dedup.candidate_search.*`, `concepts.tree.neighbors`, `vlm.backends.main.*` and `vlm.roles.relation_labeler.*` load-only values, `input.sources[0].root`.
- **Mode to profile-mode table** (`curate` mode → tuple of `MODES` keys) is a protocol-bound mapping of this command, not a user value; tested against `MODES`.
- **Exit codes** are protocol-bound (documented in `docs/run-guide.md` and `docs/execution.md`).
- **Not touched:** models, providers, endpoints, VLM call budgets, thresholds, seeds, timeouts, retries, directories (all stage-owned profile keys); no stage default is added.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which keys does a mode refuse, and how | `src/curation/profile/reads.py` (MODES, READ_RULES, `refusals`), `profile/config.py` `check_mode`, `profile/load.py` | raw | `load_profile(path, project_root=, mode=)` refuses status `template` and sentinels in keys read by the mode's stages, `fit_from_*` tolerated only where a rule says (`tolerant_in=("score",)`); `MODES` has `score`, `fit`, `route`, `review-export`, `decide`, `apply`; no `review-import` | source-verified |
| Existing entries' argument style | `src/curation/profile/__main__.py`, `fit/__main__.py`, `ground_truth/__main__.py` | raw (first two) | `--profile`, `--project-root` required, `--run-id`; profile exit 0/1/2, fit exit 0 (`not_run` is a result) and 2 (refusal) | source-verified |
| S0/S1 run function | `decode/run.py` `run_decode_pass(store, settings, *, pool=None)` returns `PassReport` (`shards`, `skipped`, `statuses`) | raw | shards skipped on resume are counted; pool is a test double seam | source-verified |
| S2 | `gpu_pass/run.py` `run_gpu_pass(store, settings, *, run_id, adapter_factory, launcher, probe, sleep, clock)` returns `PassReport` (`shards`, `already_done`, `failed`, `unfinished`) | raw | no pending shard means no GPU read and no model load; failures stay in the report, not raised | source-verified |
| S3 | `concepts/run.py` `run_concepts(store, settings, *, run_id, ...)` returns `ConceptsReport` (`sources[...].ran`, `.done_before`); raises `ConceptsError` with `.report` when tasks failed | raw | folder-mode sources only; no tree run here | source-verified |
| S4 | `dedup/run.py` `run_dedup(store, settings, *, provider, searcher_factory, vram_probe, ...)` returns `DedupSummary.phases` of `PhaseResult(name, status done/resumed/not_run, detail, counts)`; `.not_run` | raw | clusters phase `not_run` with unfitted thresholds | source-verified |
| S5 | `flags/run.py` `run_s5(store, settings, *, provider)` returns `S5Summary` of `PhaseResult`s; `run_dedup_rep` is `not_run` with reason when the S4 clusters phase has not committed; filters report `not_run` per filter inside the flags report (`counts.not_run`, `lines`) | raw | filter-level `not_run` is inside a `done` phase | source-verified |
| S6 | `router/run.py` `run_router(store, settings, inputs, *, relations=None)` returns `RouterSummary` (`shards`, `warnings`); `router.StorageInputs(store, ConceptsSettings)`; `read_routing(store)` | raw | `relations=None` adds `RELATIONS_ABSENT` | source-verified |
| S7 | `vlm/stage.py` `run_adjudication(store, StageSettings, inputs, *, client=None)` returns `StageSummary` (`chunks`, `stopped`, `chunks_not_run`); `StageSettings.from_config(config, project_root)` refuses a sentinel call budget; `StorageStageInputs(store, settings, routing, concepts, siblings)` | raw | builds its own `VlmClient` when none is passed; a stop (budget, key, backend) ends cleanly with `stopped` set | source-verified |
| S8, S9 | `decision/run.py` `run_decisions(store, settings, inputs, *, run_id)` returns `DecideSummary(status done/not_run, detail)`; `export/run.py` `run_export(store, settings, dsettings, inputs, *, run_id)` returns `ExportSummary(status done/resumed/republished/not_run)`; `DecisionSettings.from_config` refuses `decision.vlm_*` sentinels; `StorageDecisionInputs(store, source_ids, ConceptsSettings, relations=None)` | raw | S8 `not_run` when an input is missing; per-shard resume | source-verified |
| Review | `review/export.py` `export_review(store, dsettings, rs, inputs, run_id, *, labels_gt=None)` and `review/import_.py` `import_verdicts(store, dsettings, rs, inputs, run_id)` | raw | both need `DecisionSettings`, `ReviewSettings`, `StorageDecisionInputs`; export reads only current committed `decisions` (raises `DecisionNotRun`) | source-verified |
| `[project.scripts]` | `pyproject.toml` | raw | no `scripts` table today; setuptools declares one without a dependency | source-verified |
| Storage open and scratch containment | `storage/layer.py` `Storage.open` | raw | `storage.scratch.path` and `storage.data_root` must not contain one another; `close(run_id)` stores the final record | source-verified |
| Demo profile values | `runs/demo-1/demo.profile.yaml` (main checkout), `tasks/archive/status-2026-11-12-third-wave.md` line 32 | raw | the values T-DEMO-1 used and decision 147 confirmed (cpu dedup, working size 512); `rev-test` is load-only | documented |
| `runtime.parallel_stages` consumer | grep in `src`, `docs`, `configs` | raw | only `profile/model.py`, `reads.py`, `configs/curation.example.yaml` and the schema | source-verified |

### Configuration audit

All tests are in `tests/cli/` (`modes` = `test_curate_modes.py`, `units` = `test_curate_units.py`, `fail` = `test_curate_failure_paths.py`, `resume` = `test_curate_resume.py`).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Mode, `--profile`, `--project-root`, `--run-id` | CLI arguments (argparse); profile by `curation.profile.load_profile`; run id by `Storage.open` (`validate_component`) | closed mode set, required arguments, loader checks, run id one component | `configs/curation.dev.smoke.yaml`, commands in `docs/run-guide.md` | override: `modes::test_score_passes_each_stage_its_own_settings_and_the_run_id` (own run id, own profile); refusal: `modes::test_command_line_refusals` (unknown mode, missing run id, `apply`, missing profile, missing root, `../escape`) | protocol-bound (command interface) |
| Per-mode sentinel refusal | `curation.profile.MODES` / `READ_RULES` (no list of my own); `PROFILE_MODES` maps a command to `MODES` keys | `Config.check_mode` per profile mode, problems merged and deduplicated | smoke profile: accepted by `score`, refused by `route`, `decide`, `review-*` | override: `modes::test_a_mode_does_not_refuse_sentinels_of_keys_it_does_not_read`; refusal: `modes::test_score_refuses_its_own_sentinel_and_names_the_key`, `modes::test_later_modes_refuse_the_smoke_profile_naming_their_sentinel_keys` (4 modes, key paths asserted), `units::test_every_profile_mode_named_by_a_command_mode_exists_in_the_profile_table` | protocol-bound (mapping table, tested against `MODES`) |
| S3 and S4 concurrency | `runtime.parallel_stages` (existing key, bool) | schema `profile.v0`; read by the command (new consumer) | `configs/curation.example.yaml:44` (`true`) | override: `modes::test_s3_and_s4_run_one_after_the_other_when_parallel_stages_is_false` (false) and `..._together_when_..._true`; refusal: the loader's type check of the key (`tests/profile`, non-bool refused) | configurable |
| Stage settings, inputs, workers, devices, VRAM, thresholds, budgets, timeouts, retries, directories | each stage's own `from_config` (unchanged) | stage validation, unchanged | dev smoke profile, `configs/curation.example.yaml` | `modes::test_score_passes_each_stage_its_own_settings_and_the_run_id` (the stage receives the profile's `shard_size`); refusals: `modes::test_a_settings_refusal_before_any_data_names_the_key` (call budget), `fail::test_a_scratch_path_inside_the_data_root_is_refused_before_a_stage_runs` | configurable (none added by this task) |
| Dev smoke profile values (storage, scratch, paths, features, dedup, VLM load-only, input root placeholder) | existing keys of `profile.v0` | loader | `configs/curation.dev.smoke.yaml`, each line cited to T-DEMO-1 and decision 147 | override: every `write_child` test loads a child that overrides keys; refusal: `modes::test_later_modes_refuse_the_smoke_profile_...` (outcome thresholds stay sentinels, R-004) | configurable |
| Exit codes 0 to 4 | none (documented interface) | `units::test_exit_code_rule`, `units::test_exit_codes_are_distinct` | `docs/run-guide.md#exit-codes` | n/a (no user value) | protocol-bound |
| Status words `done`, `resumed`, `not_run`, `failed`, `skipped` | none (mirror the stages' own words) | converters tested in `units`, `modes` | run guide | n/a | protocol-bound |
| Console error handling `backslashreplace` | none | `fail::test_a_name_the_console_cannot_encode_does_not_crash_the_report` | n/a | n/a | safety-bound (a report must not die on a name) |
| `[project.scripts] curate` | `pyproject.toml` | `units::test_the_console_script_target_exists` | `pyproject.toml` | n/a | protocol-bound |

Retained literals in the changed path: the mode names and the `PROFILE_MODES` table (protocol-bound), exit codes 0 to 4 and the status words (protocol-bound), `latest.json`/stage folder names appear only in the run guide as documentation of the stages' own constants. No literal is a `defect`.

## Steps (two lines each)

1. Task file: Step 0, Configuration impact, Research evidence (done before approval). PM decisions pending user review, recorded here: the five answers of Step 0 (key tuples per command mode with `reads.py` unchanged; exit codes 0 to 4 with the fit pass-through and S4 line corrected; S3 and S4 concurrent under `runtime.parallel_stages`; load-only VLM values in the smoke profile; required `--project-root` and `--run-id`, placeholder input root `data/curate-input`).
2. `src/curation/cli/` (`outcome.py`, `compose.py`, `main.py`), `src/curation/__main__.py`, `[project.scripts]`: the profile is loaded at the inspect level, every profile mode of the command is checked, settings are built before the storage opens, steps run in dependency waves.
3. `configs/curation.dev.smoke.yaml`: accepted by `score`, refused by `route` (14 problems), `decide` (22), `review-export` (5 plus decide's), each naming key paths (checked with `python -m curation.profile`).
4. `tests/cli/` (50 tests); real decode pass for the resume test; helpers `cli_doubles.py` (labelled doubles returning the stages' real summary types), `cli_helpers.py`.
5. Docs: `docs/run-guide.md`, `docs/README.md` row, `docs/execution.md` (Run modes, S4 phases "(exit code 0)", review hand-off sentence). `doc_budgets.json` lists only the PM live documents, so the guide is not added there.
6. Checks: ruff, format, mypy, schema drift, `tests/cli`, `tests/profile`; 10 targeted mutants; pre-mortem below.

## Pre-mortem of the code added

| What can raise between two steps | What is left behind | Handling and test |
|---|---|---|
| A settings class refuses (`from_config`) | nothing: settings are built before the storage opens | `Refused`, exit 1: `modes::test_a_settings_refusal_before_any_data_names_the_key` (no `data/` created) |
| `Storage.open` fails (scratch inside `data_root`, bad run id) | the layer's own cleanup of a failed open | `Refused`, exit 1: `fail::test_a_scratch_path_...`, `modes::test_command_line_refusals` |
| Inputs cannot be built after the storage opened | the storage's run record under `registry/storage/<run id>/` | store closed in `finally`, `Refused` exit 1: `fail::test_a_refusal_after_the_storage_opened_still_closes_it` |
| A stage raises | committed shards stay (the stage's own protocol) | outcome `failed` (first line of the message), dependants `skipped`, independent steps still run, store closed, exit 3: `modes::test_a_failed_stage_...`, `test_s3_failure_does_not_stop_...`, `test_the_store_is_closed_after_a_failure_...` |
| `Storage.close` raises (final record cannot be written) | the run's outcomes would be lost | reported as a `failed` outcome `storage close`, exit 3: same test |
| A stage returns an object the converter cannot read | the stage's committed data | `failed: AttributeError`, exit 3, not a crash: `fail::test_a_stage_that_returns_something_unexpected_...` |
| A stage module cannot be imported (missing library) | nothing | exit 1 with the cause, not a traceback: `fail::test_a_missing_stage_library_...` |
| Output with a name the console cannot encode (R-011 folder names) | the finished run, whose exit code would be lost | `backslashreplace` on stdout and stderr: `fail::test_a_name_the_console_cannot_encode_...` |
| Skipping a step must skip what needs it, also in one pass | an S5 run on a failed S4 | fixpoint loop in `execute`; the mutant without it is killed (M2); bug found and fixed while writing the test |
| Ctrl-C during concurrent S3 and S4 | the executor waits for the running stages to end (they have no cancellation); the store is closed afterwards | not tested (needs a live interrupt); listed under risks |
| Two stages sharing one `Storage` object | none known | assumption (the layer is built for threads; stages already use pools on it); tested with doubles only; the first real `score` with `parallel_stages: true` is the evidence |

## Completion report

- **Work completed:** `python -m curation <score|route|review-export|review-import|decide|fit>` with the exit codes 0 to 4; `curate` console script entry; `configs/curation.dev.smoke.yaml`; `docs/run-guide.md`; stale lines of `docs/execution.md` corrected; `tests/cli` (50 tests); mypy and isort config extended for `tests/cli`.
- **Result and evidence:** commands and output quoted in the reply. `python -m curation.profile configs/curation.dev.smoke.yaml --project-root . --mode score` accepted; `--mode route` refused (14 problems naming `router.*`, `concepts.health.*`, `vlm.*` keys), `--mode decide` refused (22, naming `filters.*`, `integrity.min_side_px`), `--mode review-export` refused (5). `tests/cli`: 50 passed; `tests/profile`: 1702 passed, 2 skipped; ruff, format, mypy and schema drift clean; 10 of 10 targeted mutants killed (3 survived the first set of tests and led to 3 new tests: review-export key set, filter-level `not_run`, sequential S3/S4).
- **Important changes and reasons:** no stage changed. `execute` blocks dependants to a fixpoint (found by a test). `review-export` and `review-import` check `decide`'s keys because `DecisionSettings` refuses those sentinels for them (reads.py says `RX` only: a gap reported below).
- **Problems, risks and remaining work:** a real `score` run (GPU) and a real parallel S3/S4 run are the PM's; the shared-storage assumption is open until then.

### Noticed, not done

- `reads.MODES` has no `review-import`, and `review-export` lists `CORE + RX` although `DecisionSettings` (needed by `export_review`) refuses S8 sentinels: either add the stage rows or accept the command-side table (docs/execution.md line for the mode table).
- `curation.dev.fitted.yaml` extends the dev example, not the smoke profile: after `fit`, `route` and `decide` need a local profile that extends it and repeats the smoke values (one `extends` only); extending the smoke profile from the fitted overlay would remove the copy (T-022a file).
- `runtime.parallel_stages` was read by no stage; the command is its only consumer, so S0/S1 to S2 and S3 inside S3 do not use it.
- The concept tree has no mode: `route` and `decide` pass `relations=None` (the router warns `relations_absent`).
- `docs/stages/S4-dedup.md` and `fit` docstring still say `not_run` is exit 0 for their own entries (fit keeps that); only `docs/execution.md` was corrected.
- `tests/profile/profile_helpers.READY_VALUES` hold values (`router.calibrator.kind: isotonic`, `vlm.keyword_verification.form: subset_call`) that S6 and S7's own settings refuse; the CLI tests override them.
- `curation.cli.main` as an attribute is the function (the package re-exports it); the module is reached through `sys.modules`.
- The requested sets `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (only `tools/agent-workflow/brief_lint.py` mentions them); `tests/profile` (the sweep and `test_config_key_effect` included) ran instead.
- `tests/ground_truth/test_t020b_pins.py` (digest pins) not run: no pinned digest or example key changed.

## Fix round 1 (QA finding P2-1, review `.tmp/r013a/review.md`)

**Root cause (S31).** Two places decided what the mode is: the `fit`/`apply` shortcuts tested `args_in[:1]` (a mode written first), while the argparse parser took the mode as a positional anywhere and offered `fit` as a choice; `PROFILE_MODES` has no `fit` entry, so a `fit` found by the parser (after the options) reached `PROFILE_MODES["fit"]` and raised `KeyError`.

**Audit of the class (every reader of the mode or of the raw argument list).** `args_in[:1]` for `apply` and for `fit`: first position only. Parser positional `mode` (choices `MODES`): any position, including `fit` (the defect) and `apply` (already exit 2 by invalid choice). Help: argparse. Unknown mode: parser choice error. Mode twice: the parser gave "unrecognized arguments". Mode word as an option value (`--run-id fit`): the parser took the value for the option, so no defect, but only by luck of position. `fit`'s own arguments: passed `args_in[1:]` verbatim. No other reader (`main` is the only one; `compose` receives the mode already checked).

**Fix (the simplest that keeps the documented behaviour).** The command refuses any ordering but mode-first, with exit 2 and a message, never a traceback: `main()` takes `mode = args_in[0]` once and nothing else decides it. `apply` first: pointer, exit 2; `fit` first: pass-through of `args_in[1:]` unchanged; `-h/--help` first: help; anything else not in `PROFILE_MODES`: `parser.error` (exit 2, "the first argument must be a mode (...); the mode is written before the options"). The parser no longer has the positional, it parses `args_in[1:]` (options only), and `PROFILE_MODES[mode]` is reached only with a checked mode. Rejected alternative: finding the mode token anywhere (`parse_known_args`), because it must guess which token is a mode when a mode word is an option value (`--run-id fit`) and would make `fit`'s pass-through reorder its arguments. `docs/run-guide.md` says the mode is the first argument.

**Pre-mortem of the new code.**

| How it could fail | Test that shows it does not |
|---|---|
| `fit`'s own options swallowed, reordered or reinterpreted on pass-through | `test_fit_passes_its_arguments_through_verbatim_including_a_mode_word_value` (list equal to the input, with `--run-id fit` and `--scenario apply`) |
| `--run-id fit` or `apply` or `score` misread as the mode | `test_a_mode_word_as_an_option_value_is_data_not_the_mode` (stage receives that run id) |
| mode after the options reaches a stage or a traceback | `test_a_mode_after_the_options_is_a_usage_error_not_a_traceback[fit, score, route, apply, frobnicate]` (exit 2, no stage call, no `Traceback`) |
| a second mode word runs something | `test_a_mode_written_twice_is_refused[score, fit, apply]` |
| a second `fit` word accepted by the pass-through | `test_a_second_fit_word_reaches_the_real_fit_parser_and_is_refused_there` (real `curation.fit` parser, exit 2) |
| empty line crashes, `--help` lost its mode list, `<mode> --help` broken | `test_empty_command_line_and_help` |
| the help of the removed positional makes the usage unreadable | explicit `usage=` and `epilog=` listing the modes; checked by the same test |

**Tests and mutants.** `tests/cli`: 64 passed (14 new in `test_curate_mode_position.py`, which failed before the fix: 6 of them on the old code). Mutants on the changed lines, all killed: no up-front mode check (2 failed), `fit_main(args_in)` instead of `args_in[1:]` (verbatim test), `apply` pointer dropped (`test_command_line_refusals`). ruff check, `ruff format --check` and mypy clean; schema drift exit 0. Reproduction after the fix: `python -m curation --profile ... --run-id r fit` prints the usage error, exit 2.

**Not fixed (follow-up list, as ordered).** The six P3 of the review file. `not_run`: the full `tests/profile` suite (nothing under `configs/` or a pinned file changed), a real `score` run.

## Handoff

- **Current status:** built and checked on CPU with doubles; waiting for review; a real `score` on the dev GPU not run (PM, with the VRAM check).
- **What was already done:** the entry point, the dev smoke profile, the run guide, the stale doc lines, 50 tests, 10 mutants, the pre-mortem and the Configuration audit above.
- **What the next agent must do:** review the delta (new `src/curation/cli/`, `src/curation/__main__.py`, `configs/curation.dev.smoke.yaml`, `docs/run-guide.md`, `tests/cli/`, edits in `pyproject.toml`, `docs/execution.md`, `docs/README.md`); the PM adds the `tests/cli` CI step; T-013b links the apply script from the guide.
- **What must not be repeated:** typing a threshold to make a mode run; a hand-written per-mode key list; `mode` blocking skipped dependants only one level deep.
