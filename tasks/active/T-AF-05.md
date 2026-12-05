# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:** Resolved GPU cache children before creation; profile overlap includes writable project directories and both overlap directions; VOC import validates sidecar, temporary sidecar, target children, source and configured protected roots including info roots; scratch validates cache, staging and clock destinations.
- **Result and evidence:** Four original reproductions: 4 passed. Moved reproductions plus scratch suite: 27 passed in 61.50s. QA turn 1 directory chunks: root 23 passed; fit 96 passed, 1 skipped; gpu_pass 42 passed, 5 skipped; ground_truth 60 passed; profile 730 passed; storage 43 passed; vlm 6 passed. Additional audit checks: 46 passed, 732 deselected; destination settings 157 passed; info-root probe 2 passed. Four scratch mutants killed. Ruff check: `All checks passed!`; ruff format --check: `9 files already formatted`.
- **Important changes and reasons:** Reused `curation.fspath.resolve`, `is_under`, and `is_nested`; absolute data/scratch path policy remains as implemented. Classify project directories by write intent rather than marking read-only gold and model input paths writable.
- **Problems, risks and remaining work:** The earlier module-import suite stopped reporting after 93% and was interrupted; no verbose output identifies the test, so its cause is unknown. All replacement chunks completed with no 600-second test traceback; the 626-second profile chunk contains many tests and cannot identify the previous stalled test. The requested original-stall diagnosis therefore remains unresolved. Empty `tests/audit_repro` directories may stay per assignment; test scratch remains for safe cleanup.
- **Commands:** `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/audit_repro/av02/test_f_029.py tests/audit_repro/av02/test_f_032.py tests/audit_repro/av01/test_f_073.py tests/audit_repro/av02/test_f_034.py -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af05` (venv interpreter at both python positions); same limiter and flags on the four moved files and `tests/storage/test_storage_scratch.py`; same limiter with `-n 2` on tests selected by changed-module imports plus `tests/profile/test_config_key_effect.py` and moved scratch reproduction (interrupted). `ruff check` and `ruff format --check` on four source and five test files.
- **Mutants:** 4/4 killed on scratch copies: GPU checks HF_HOME alone; cache path omitted as writable; asymmetric scratch overlap; sidecar protected-root check disabled. Each reproduction failed at its intended assertion.
- **not_run:** config/digest sweep (no keys, configs or hashed records changed); GPU, network, paid calls, downloads and apply execution (prohibited by brief); Linux and Windows CI (not requested); independent review (not assigned). Original-stall reproduction and traceback unavailable because the old run was not verbose.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Resolved paths and nesting | `src/curation/fspath.py`, commit 9e98ce70 | raw | Shared resolution and comparison handles Windows path forms | source-verified |
| Four findings | `tasks/active/T-AUDIT1201.md`, verifier reports av01 and av02 | raw | Confirmed reproductions and scope; code paths agree | experiment |
| Scratch and VOC writes | `storage/{layer,scratch}.py`, `ground_truth/voc_import.py`, commit 9e98ce70 | raw | Scratch children and VOC sidecar/copy destinations can follow links | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| GPU cache location | `paths.cache_dir` | project dir and each derived cache resolve inside project | configs/curation.example.yaml | override `test_another_cache_directory_moves_every_library_cache_and_an_outside_one_is_refused`; refusal `test_escaping_torch_cache` | configurable; variable and folder names protocol-bound |
| Models directory | `paths.models_dir` | `Str(project_dir)` and input disjointness | configs/curation.example.yaml | `test_a_non_default_value_is_accepted_and_reaches_the_config`; `test_an_invalid_value_is_refused_naming_the_key`; `test_writable_profile_path_inside_input_is_refused` | configurable; key name protocol-bound |
| Review workspace | `review.agents.work_dir` | `Str(project_dir)` and input disjointness | configs/curation.example.yaml | `test_a_non_default_value_loads_and_reaches_the_runner_settings`; `test_a_bad_value_is_refused_naming_the_key`; `test_writable_profile_path_inside_input_is_refused` | configurable; key name protocol-bound |
| Input and reference roots | `input.sources[].root`, `input.sources[].info_root` | `Str(location_input)` and source disjointness | configs/curation.example.yaml | `test_siblings_with_a_shared_name_prefix_are_accepted`, `test_input_nested_in_scratch_is_rejected`; info root `test_a_non_default_value_is_accepted_and_reaches_the_config`, `test_an_invalid_value_is_refused_naming_the_key`, `test_voc_protects_configured_info_root` | configurable; key names protocol-bound |
| Scratch location | `storage.scratch.path` | `Str(data_path)`; resolved children and input roots disjoint | configs/curation.example.yaml | `test_a_non_default_value_reaches_the_settings`, `test_a_missing_key_is_refused_never_defaulted`, `test_input_nested_in_scratch_is_rejected`, `test_scratch_child_link_outside_root_is_refused` | configurable; child names protocol-bound |
| VOC input, output and sidecar | `ground_truth.voc_import.source_root`, `target_root`, `labels_file`, `ground_truth.gold_source.root` | project/relative paths; resolved target and sidecar avoid source and protected roots | configs/curation.example.yaml | `test_non_default_values_load_and_reach_their_readers`, `test_a_bad_value_is_refused_with_its_key`, `test_a_target_inside_the_gold_or_an_input_root_is_refused`, `test_sidecar_in_input_is_refused` | configurable; `.part` protocol-bound; containment safety-bound |
| Storage data root | `storage.data_root` | `Str(location_data)` and local input disjointness | configs/curation.example.yaml | `test_a_non_default_value_reaches_the_settings[data_root]`, `test_writable_locations_inside_a_read_only_input_root_are_refused`, `test_a_source_root_overlapping_the_data_root_is_refused_naming_both` | configurable; containment safety-bound |
| Apply destinations | `apply.output_root`, `apply.quarantine_root`, `apply.journal` | `Str(data_path)`, input and destination overlap checks | configs/curation.example.yaml | `test_overrides_take_effect`, `test_refusals_name_the_key`, `test_nested_roots_are_refused` | configurable; containment safety-bound |
| Untagged output component | `export.untagged_folder`, rooted at `apply.output_root` | filename validation plus resolved child must stay under parent and avoid input roots | configs/curation.example.yaml | `test_untagged_component_refuses_unsafe_names`, `test_untagged_component_refuses_resolved_escape` (non-default override and junction refusals), `test_untagged_component_is_compared_to_input_roots` | configurable; containment safety-bound |
| In-place context output | `input.folder_mode.create_context.enabled`, `.output`; per-source `root`, `info_root` | decision 326 explicitly authorizes opt-in writes in the info tree or dataset, without overwrite | configs/curation.example.yaml | `test_context_in_place_is_opt_in`, `test_in_place_writes_never_overwrites_and_keeps_generated_provenance`, `test_in_place_refuses_parent_and_external_junction` | configurable; no-overwrite and containment safety-bound |
| VOC output paths | `ground_truth.voc_import.target_root`, `ground_truth.voc_import.labels_file` | schema write markers, project-relative and input disjointness | configs/curation.example.yaml (commented example) | `test_writable_profile_path_inside_input_is_refused`; `test_non_default_values_load_and_reach_their_readers`; `test_a_bad_value_is_refused_with_its_key` | configurable; containment safety-bound |
| Fit output roots | `fit.report_root`, `fit.evidence_root` | schema write markers, relative-path and input disjointness | configs/curation.example.yaml | `test_writable_profile_path_inside_input_is_refused`; `test_a_non_default_value_is_accepted_and_reaches_the_config`; `test_an_invalid_value_is_refused_naming_the_key` | configurable; containment safety-bound |
| Data-root output | `ground_truth.output.root` | schema data-root write marker, resolved input disjointness | configs/curation.example.yaml | `test_data_rooted_output_junction_inside_input_is_refused` exercises a non-default value before and after redirecting it into an input | configurable; containment safety-bound |
| Data-root artifact and ledger paths | `input.folder_mode.create_context.export_dir`, `concepts.probe.calibrator_artifact`, `router.calibrator.artifact`, `router.reference.artifact`, `fit.vlm_artifact`, `vlm.budget_ledger` | schema data-root write markers, resolved input disjointness | configs/curation.example.yaml; reference block in `test_validation.py` | `test_data_rooted_output_junction_inside_input_is_refused` exercises non-default values and redirected refusals | configurable; containment safety-bound |
| Explicit model directory | `models.<id>.path` | project directory; read-only, downloader refuses missing files in it | configs/curation.example.yaml | `test_explicit_model_path_in_input_is_read_only`; `test_a_non_default_value_is_accepted_and_reaches_the_config`; `test_an_invalid_value_is_refused_naming_the_key` | configurable; read-only classification safety-bound |
| Model artifact path | `models.<id>.files[].path`, relative to the selected model folder | schema marker; lexical and resolved model-folder containment; default-folder writes compared with inputs | configs/curation.example.yaml | `test_model_artifact_component_refuses_invalid_path`, `test_model_artifact_component_refuses_junction_escape` (non-default safe path then junction refusal) | artifact-bound; containment safety-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** REVIEWING, original-stall diagnosis incomplete.
- **What was already done:** Implementation, unchanged red reproductions, all changed-module test chunks (1,000 passed, 6 skipped), 205 additional audit/probe tests, four killed mutants, and lint and format checks.
- **What the next agent must do:** Assess whether the unidentifiable earlier stall needs further investigation and safely clean task scratch; empty audit directories may remain by assignment.
- **What must not be repeated:** Do not report the interrupted suite as passed or retry the hang without diagnosis; do not alter reproduction assertions or inspect protected paths.
## Step 0 — approved by assignment

- Unknowns: junctions and symlinks, derived writable children, protected roots and file sidecars must be resolved before mutation; Windows link creation may be unavailable.
- Questions: none; scope and acceptance are specified.
- Plan: (1) document code-level root causes and sibling audit; (2) fix containment using fspath; (3) run unchanged reproductions, move them and run required targeted checks; (4) mutation tests and handoff.
- Finish: all four tests and scoped suites green, lint clean, 3–10 mutants killed, complete audit.
- F-029 must-fix: check_cache_dir checks only HF_HOME; pin_caches creates every library directory. Sibling HF_HUB_CACHE and all other folder variables need independent checks before any creation.
- F-032 must-fix: _paths validates project_dir but does not classify writable cache and models directories or VOC target as writes. Read-only project_dir keys (VOC source, gold source and reference roots) must not be misclassified.
- F-073 must-fix: _paths uses only is_under(write,input); scratch containing input is allowed. Use existing fspath.is_nested for writable directory overlaps.
- F-034 must-fix: import_voc checks target against protected roots but checks labels_file only against target; source, protected roots and temporary sidecar also need resolved containment before mutation.
- Sibling audit: GPU environment folder variables all share F-029. Storage ScratchCache builds cache and staging under resolved scratch without resolving children; child links can escape scratch and require the same pre-create check. VOC derived image, text and part destinations likewise need containment under target; sidecar part must remain alongside sidecar outside protected roots. Existing profile location_data/data_path writes share overlap code; project_dir includes both writable and read-only keys, requiring explicit write-intent classification. Relative schema paths are contextual and not all writable roots; inspect their owning callers. URI checks use separate location semantics and are not filesystem links.
- Research evidence: source-verified at 9e98ce70 in gpu_pass/environment.py, profile/{model,rules,paths}.py, storage/{layer,scratch}.py, ground_truth/voc_import.py, curation/fspath.py and existing tests; four audit reproductions and verifier write-ups are experiment evidence.
- Configuration impact: existing profile keys paths.cache_dir, paths.models_dir, storage.scratch.path, input.sources[].root/info_root, ground_truth.voc_import.{source_root,target_root,labels_file}, ground_truth.gold_source.root and other data_path writes retain schemas and examples; validation strengthens containment only. No new model, provider, device, resource, concurrency, inference, timeout or lifecycle settings.

## Steps

- QA turn 1 Step 0 (approved): previous combined run lacked a summary; the shared slot can wait silently. Unknowns are the stalled test, its cause, mutation kills and missing per-key audit evidence. No questions. Plan: run changed-module tests by directory with verbose traceback diagnostics; investigate any actual stall; run four scratch mutations sequentially; complete the audit and handoff. Finish when every required result has evidence.
- QA turn 1 in progress: the worktree import origin is confirmed; tests are grouped by directory. The requested explicit faulthandler timeout is used for these parent pytest runs.
- QA turn 1 slot PID 36328 is waiting for the single shared slot; no test in this run has started. Existing `test_validation.py` and `test_t013c_profile.py` parameter tables provide candidate per-key audit evidence; run them before citing them as passing.
- QA turn 1 root chunk: slot PID 36328 exited 0; 23 passed in 16.34s. Fit chunk slot PID 65064 started; logs are under `.tmp/af05/chunk_logs/`.
- QA turn 1 fit PID 65064 exited 0: 96 passed, 1 skipped in 187.08s. GPU-pass PID 39640 exited 0: 42 passed, 5 skipped in 10.73s. Ground-truth PID 53668 started.
- QA turn 1 ground-truth PID 53668 exited 0: 60 passed in 6.25s. Profile PID 58824 exited 0: 730 passed in 626.04s, including configuration-key effects. Storage PID 115800 started.
- QA turn 1 storage PID 115800 exited 0: 43 passed in 104.88s; VLM PID 71288 exited 0: 6 passed in 7.81s. Seven chunks total 1,000 passed, 6 skipped; no 600-second test traceback.
- Four scratch mutants killed by their intended tests: GPU HF_HOME-only PID 117464; omitted cache write classification PID 13728; one-way nesting PID 37096; skipped protected sidecar PID 13180. Each exited 1 with its intended assertion failure; mutation runner exited 0.
- Additional configuration evidence: PID 17116 exited 0, 46 passed / 732 deselected; model directory, info root, review work directory and scratch override/refusal cases passed. PID 2820 waits for the shared slot to check apply and storage destination settings.
- Destination settings PID 2820 exited 0, 157 passed in 2.10s. Scratch-only VOC info-root probe PID 36992 is queued for the shared slot.
- Info-root probe PID 36992 exited 0: 2 passed in 1.81s. No replacement chunk stalled or produced a faulthandler traceback; earlier interrupted run did not identify its active test.
- Research: identified shared resolved-path helpers and writable/read-only classification.
- Next: implement validation before writes and verify reproductions.
- Implemented: four original reproductions passed unchanged (4 passed); moved into owner packages and added scratch and source-sidecar checks.
- Verification in progress: moved reproductions plus scratch suite passed (27 passed); module import and configuration-effect suite queued through test slot.
- Verification incomplete: module-import suite stalled at 93% and was interrupted; mutation runner then stalled without output and was interrupted.
- Next: diagnose owned-process cleanup and limiter state; finish mutation checks and audit rows without weakening reproductions.

## Worker completion — previous continuation

- [x] **Changes**: Implemented the four containment fixes and sibling checks; moved the reproduction tests into owning packages.
- [x] **Checks**: QA chunks 1,000 passed and 6 skipped; audit runs 205 passed; 4/4 mutants killed. Original reproductions and lint passed. The earlier interrupted combined run did not identify its active test.
- [x] **Cleanup**: All QA slot PIDs and wrappers exited; task scratch and small cited logs remain. Empty audit-reproduction directories may remain per assignment; previous process inspection was denied.
- [x] **Remaining**: Assess the earlier unidentifiable stall and safely clean task scratch; do not treat its missing traceback as a completed diagnosis.

## Fix round 1

Step 0 approved; implementation authority confirmed by decisions 674 and 675, with decision 672 requiring all findings fixed. R-030 and R-031 apply.

Configuration impact: existing profile paths only; `input.sources[].root` and `info_root` are protected, while writable project and project-relative paths are classified in the profile schema. `storage.data_root`, `storage.scratch.path`, apply destinations and `fit.vlm_runs[].data_root` retain their existing kinds. No model, provider, resource, inference, lifecycle, or profile values are added or changed. Example: `configs/curation.example.yaml`.

Plan: (1) sweep schema and writers, (2) classify write paths and add containment regressions, (3) run scratch mutants and slot-limited suites, (4) audit and handoff. Review P2 and P3 findings are must-fix by this brief.

Progress: schema marks write intent for project paths and project-relative paths, and handles the ground-truth output relative to the data root; junction regressions added for all cache children, VOC child paths and `.clock`. Next: run targeted checks and complete the writer sweep.

### Write-path sweep (source-verified; before / after)

| Profile key | Writer | Classified as write before / after |
|---|---|---|
| `paths.cache_dir` | `src/curation/gpu_pass/environment.py:75` | yes / yes, schema marker |
| `paths.models_dir` | `src/curation/gpu_pass/fetch.py:483`, `modelstore.py:121` | yes / yes, schema marker |
| `models.<id>.path` | none: `gpu_pass/modelstore.py:76` refuses download into explicit path | no / no, read-only |
| `models.<id>.files[].path` | `gpu_pass/fetch.py:483` only for the default model folder; `gpu_pass/artifacts.py:68` contains it in that folder | indirect through `paths.models_dir` / indirect |
| `review.agents.work_dir` | `src/curation/review/run.py:576` | yes / yes, schema marker |
| `storage.data_root` | `src/curation/storage/layer.py:324` | yes / yes |
| `storage.scratch.path` | `src/curation/storage/scratch.py:213` | yes / yes |
| `apply.output_root`, `apply.quarantine_root`, `apply.journal` | `src/curation/apply/fsops.py:170`, `src/curation/apply/journal.py:97` | yes / yes (`data_path`) |
| `export.untagged_folder` (a name below `apply.output_root`) | `src/curation/apply/plan.py:249`; `apply/fsops.py:112` refuses links below the output root | indirect through `apply.output_root` / indirect; not independently classified at profile validation |
| `ground_truth.voc_import.target_root` | `src/curation/ground_truth/voc_import.py:442` | no / yes, schema marker |
| `ground_truth.voc_import.labels_file` | `src/curation/ground_truth/voc_import.py:569` | no / yes, schema marker |
| `fit.report_root`, `fit.evidence_root` | `src/curation/fit/evidence.py:368` | no / yes, schema marker |
| `ground_truth.output.root` | `src/curation/ground_truth/build.py:423` | no / yes, resolved under data root |
| `input.folder_mode.create_context.export_dir` | `src/curation/concepts/context.py:880` | no / yes, resolved under data root |
| `concepts.probe.calibrator_artifact` | `src/curation/fit/probe.py:434` | no / yes, resolved under data root |
| `router.calibrator.artifact`, `router.reference.artifact`, `fit.vlm_artifact` | `src/curation/fit/artifacts.py:134` | no / yes, resolved under data root |
| `vlm.budget_ledger` | `src/curation/vlm/ledger.py:5` (ledger folder under data root) | no / yes, resolved under data root |

`ground_truth.split.pinned` is read-only; `ground_truth/__main__.py:405` writes the CLI `--out` instead. Benchmark and aesthetic relative paths are inputs. `fit.vlm_runs[].data_root` is a read location already conservatively classified as writable. Decision 326 authorizes the separate opt-in in-place context export into the source or info tree (`concepts/context.py:895`), without overwriting existing files.

Checks in progress: targeted containment chunk 26 passed, 19 deselected; limiter printed no PID. The profile importer/config-key-effect chunk is running through the shared limiter. Ruff found one import-order issue and six formatting differences, to correct after the active test command exits.

Progress: explicit model folders are source-verified read-only (`gpu_pass/modelstore.py:76-81`), so they remain valid inside an input. The class sweep includes project-relative fit and VOC writes and data-root-relative artifact names; decision 326 resolves the earlier in-place policy concern.

Profile chunk reached 93% with no reported failures and remains active; the limiter emitted no PID. The earlier run's unlocated stall was also near 93%, so its cause remains unconfirmed while this run continues.

Profile importer and `test_config_key_effect.py` chunk completed: 1,310 passed in 649.23 seconds. The pause cleared without traceback; this does not diagnose the earlier interruption. Limiter printed no PID.

Progress: the five-mutant scratch runner is waiting for the shared slot; no mutant has started. `ruff check` on the seven scoped files: `All checks passed!`; `ruff format --check` on six files: `6 files already formatted`. Rules-file formatting is deferred until the runner has copied the last mutation target. Added per-key data-root output probes after the 1,310-test run; those new cases still need execution.

Mutation evidence: 5/5 killed, each through `test_slot.py`, with the scratch file printed as the compiled mutant origin: VOC child check (Haiku M3 and Sonnet M2), GPU variable checks (Sonnet M1), scratch `.clock` check (Sonnet M3), project-write classification (own), and data-rooted-write classification (own). Each produced the intended missing-refusal assertion. No limiter PID was printed. Scratch runner: `.tmp/af05f1/mutate.py`.

Importer chunks: root PID 47204: 23 passed; fit PID 36772: 73 passed; GPU package PID 88656: 48 passed, 1 skipped. Ground-truth PID 101492: 62 passed, 1 failed because its temporary path exceeded the Windows 259-character bound (266 characters); rerun PID 111604 uses shorter project-local `.tmp/f/g`. Final lint: `All checks passed!`; format: `7 files already formatted`.

Ground-truth rerun PID 111604 exited 3 before tests: pytest could not create `.tmp/f/g` because its parent was absent. Created the parent; next rerun uses the same short path. The failure is recorded in `.tmp/af05f1/chunks2.log`.

Ground-truth rerun PID 114808 is queued for the shared slot. Audit also cites `tests/profile/test_paths.py`, which must be run after the queued directory chunks; the final relative-write mutant is prepared separately.

Remaining chunks: ground-truth PID 114808: 63 passed; profile delta PID 16388: 103 passed; storage PID 15560: 172 passed; apply PID 6600: 29 passed; VLM PID 78864: 6 passed. The audit-cited profile paths suite is queued as PID 110180, followed by the third own mutant. All pytest commands used the shared limiter and `-o faulthandler_timeout=600`; no GPU or real-model tests were selected.

Profile paths PID 110180: 47 passed, 2 skipped. Relative-write mutant PID 83032: killed by three missing-refusal assertions; total 6/6 mutants killed (three distinct reviewer mutations and three own). Baseline totals: ten chunks, 1,874 passed and 3 skipped; the earlier separate targeted run added 26 passes with overlap. All test processes exited. `cleanup.py` removed owned temporary trees and mutant copies without traversing reparse points; small scripts and logs remain in `.tmp/af05f1/`.

### Fix round 1 completion and handoff

- **Changes:** `profile/spec.py`, `model.py`, and `rules.py` derive write classification from schema markers and compare resolved locations to source and info roots. Added profile, VOC, GPU-cache and scratch junction tests. Explicit model paths remain read-only (`gpu_pass/modelstore.py:76-81`). Updated the audit citations and sweep.
- **Checks:** Unit tests ran under `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2 -o faulthandler_timeout=600 --basetemp=<project scratch> <directory chunk>`; commands and exact files are in `.tmp/af05f1/chunks.py`, `chunks.log`, and `chunks3.log`. Ten baseline chunks: 1,874 passed, 3 skipped; 6/6 scratch mutants killed. `ruff check`: `All checks passed!`; `ruff format --check`: `7 files already formatted`; scoped `git diff --check` passed.
- **Research evidence:** source-verified: model explicit path is never downloaded into (`gpu_pass/modelstore.py:76-81`); data-root output is relative to storage (`ground_truth/build.py:84-105`); fit roots write project-relative (`fit/evidence.py:40,368`); VOC destinations write (`ground_truth/voc_import.py:442,569`). The review mutants are experiments; no external API claims were introduced.
- **Configuration audit:** rows above include the newly classified settings and existing function names; changed schema markers are safety-bound, strings naming kinds are protocol-bound, and user paths remain configurable. Override and refusal tests are named in the rows. `test_data_rooted_output_junction_inside_input_is_refused` covers the optional reference branch in the 103-test profile delta.
- **Remaining limitation:** superseded by the continuation below: the untagged child is now checked at profile load, and decision 326 confirms the in-place exception. Other dynamic component checks identified in the continuation still require assessment.
- **not_run:** GPU/model inference, paid calls, downloads, network, `apply --execute` (prohibited); Linux/CI and independent delta review (not assigned); config/digest sweep (no profile keys, config files, or hashed records changed); individual file-symlink case on this Windows account (privilege unavailable; directory junction tests ran). Original 93% interruption remains undiagnosed despite this round's passing 649-second chunk.
- **Current status:** TESTING the continuation; see the updated handoff below.
- **What was already done:** target and sidecar profile refusal, audit citation corrections, directory-junction tests, 6/6 mutants and the listed test chunks.
- **What the next agent must do:** review the continuation's checks and remaining dynamic-component assessment below.
- **What must not be repeated:** do not treat the earlier failed long-path run or the unlocated old stall as passes; do not use a long Windows basetemp, open protected paths, or rerun the completed 1,310-test profile chunk without a new change that warrants it.
- **Noticed, not done:** see the continuation's dynamic-component sweep below.

## Worker completion — fix round 1

- [x] **Changes**: Added schema-derived write-path classification, VOC and path-containment regression tests, and corrected the configuration audit citations.
- [x] **Checks**: Ten baseline chunks passed 1,874 tests with 3 skipped; 6/6 scratch mutants were killed; lint and format checks passed. The initial long-path test failure and setup failure are recorded above.
- [x] **Cleanup**: Removed owned test trees and mutated source copies without traversing junctions; small cited scripts and logs remain under `.tmp/af05f1/`. All started test commands exited.
- [x] **Remaining**: Superseded by the continuation below; review its tests and dynamic-component assessment.

### Fix round 1 continuation — approved Step 0

R-030/R-031; decisions 326, 671, 672, 674, 675. Unknowns: all root-relative path components, resolved junctions, and in-place no-overwrite behavior. No questions: decision 326 explicitly authorizes in-place output as an opt-in exception. Must-fix: a configured write component escaping its configured parent or overlapping an input. Plan: sweep schema and component writers; validate configured children; exercise in-place and mutation cases; run importer chunks and audit. Finish: the brief's checks (a)-(e) pass.

Configuration impact: existing filename/path components and their configured roots in `curation.profile.model.PROFILE_SPEC`, including `export.untagged_folder` / `apply.output_root`, data-root components and VOC/model relative children. No new profile key, resource, model, provider, concurrency, lifecycle, or deployment value; example `configs/curation.example.yaml`.

Progress: `export.untagged_folder` already used `Str(filename)`, so lexical invalid names were already refused; its schema now carries its parent key and the profile checks the resolved child against that parent and input roots. Added non-default, invalid-name, external-junction and same-parent-junction tests. Decision 326 is verified from `tasks/DECISIONS_INDEX.md:480`; added in-place parent traversal and external-junction tests for both source and info roots. Targeted tests are waiting for the shared slot; limiter prints no PID.

Component sweep (source-verified; schema source `profile/model.py`):

| Profile component(s) | Joined use | Profile resolved-child validation |
|---|---|---|
| `export.untagged_folder` | `apply/plan.py:249`, below `apply.output_root` | yes, added in this continuation |
| `ground_truth.output.root`, `input.folder_mode.create_context.export_dir`, `concepts.probe.calibrator_artifact`, `router.calibrator.artifact`, `router.reference.artifact`, `fit.vlm_artifact`, `vlm.budget_ledger` | below `storage.data_root`; e.g. `concepts/context.py:880`, `fit/artifacts.py:134` | partial: marker compares resolved child to inputs, but `profile/rules.py` does not refuse a child outside `data_root` when it resolves elsewhere |
| `models.<id>.files[].path` | `gpu_pass/artifacts.py:68-81`, below model folder | yes, added model-file schema marker and resolved parent check; explicitly configured model folders remain read-only |
| `input.sources[].id` | `concepts/context.py:880`, under export directory and other storage keys | filename at profile load; final generated keys are resolved and contained at runtime |
| `input.folder_mode.concept_text_file.names[]` | `concepts/context.py:860,999`, under each discovered folder or info folder | filename at profile load; dynamic destination resolved at runtime, in-place exception decision 326 |
| `input.folder_mode.concept_csv.auto_name`, `reference_folder.name`, `input.sources[].concept_csv` | `decode/listing.py:43`, discovery inputs below source/info roots | filename/relative at profile load; discovered children checked at runtime; read-only |
| `ground_truth.voc_import.images_dir`, `annotations_dir`, `image_sets_dir`, `image_set`, `image_suffix` | `ground_truth/voc_import.py:110-136,378,492,516`, input paths and generated target names | relative/component checks and resolved per-item containment at runtime; profile uses text |
| `review.*.prompt_id`, `vlm.roles.*.prompt_id`, `review.verdict_schema`, `review.user_path.folder` | prompt or review paths, e.g. `review/run.py:250,576` | filename at profile load; resolved dynamic child not individually checked there |
| `fit.user_verdicts.file`, `fit.vlm_label_exclusions.file`, `fit.external_validation.calibrator`, `vlm.stage.calibration_artifact` | `fit/cal_inputs.py:453-474`, `fit/collect.py:1-10` | filename at profile load; read-only configured artifacts (collection writer uses CLI `--name`) |
| benchmark roots/manifests/files, fitted evidence/overlay, aesthetic paths and `ground_truth.gold_labels.file` | `profile/model.py:392-426,1449-1461,1484-1507` | relative project path at profile load; read-only |
| `apply.unsafe_char_replacement` | `apply/settings.py:123`, used in generated tag folder names | filename at profile load; generated children checked at use (`apply/fsops.py:113`) |

Progress: extended the schema sweep fix to registry model artifact paths: the profile now checks each configured file below its actual model folder, and checks writable default-folder files against input roots. The model-file marker preserves the no-download rule for explicit model folders. Added invalid-path and junction tests and a third scratch mutant.

Current checks: targeted profile and in-place tests are still waiting for the shared limiter. Prepared three isolated mutant runs and four importer/configuration chunks to run sequentially after the slot opens. Latest scoped lint: `All checks passed!`; format: `5 files already formatted`. No test or mutant result is claimed yet for this continuation.

Extended slot wait: the targeted limiter continues to report waiting and prints no PID; no later test command has been started. A clock tool call was denied by the role allowlist and was not retried.

Targeted profile, opt-in, in-place overwrite and junction/parent tests: 34 passed in 20.39s through the shared slot. The three-mutant runner is now queued; first limiter PID 48240. The target run included both info-root and dataset-root variants of `test_in_place_refuses_parent_and_external_junction` and the existing no-overwrite test.

Mutation results: parent containment PID 48240 killed; component/input comparison PID 59420 killed. Model-folder containment PID 10848 survived: its test's input overlap was caught by another guard. Added an outside-parent sibling case to isolate the guard; model mutant rerun PID 106876 is waiting for the slot. The new test bytes still need a passing baseline.

Model-folder mutant rerun PID 106876: killed by `test_model_artifact_component_refuses_junction_escape[elsewhere]`; continuation total 3/3 killed (the first model run survived and is not counted as a kill). Four sequential importer chunks started, first profile/configuration limiter PID 45556. Lint/format before the last test-only parameter change were clean; rerun after all edits.

Latest lint after all edits: `All checks passed!`; `5 files already formatted`. The profile/config-key-effect importer chunk passed 94% and continues; no failure reported. Its final cases were similarly slow in the previous round.

### Continuation completion and handoff

- **Changes:** `profile/spec.py`, `model.py`, `rules.py` validate the untagged child and model-file components at profile load. Tests cover valid non-default names, invalid components and junctions; `tests/concepts/test_ctxgen_fixes.py` adds `..` and external-junction probes for both decision-326 in-place roots.
- **Checks:** targeted unit/mock-contract run: 34 passed. Importer chunks through `test_slot.py`, short project-local basetemps: profile PID 45556, 1,374 passed in 822.35s; fit PID 30416, 73 passed; VLM PID 78192, 6 passed; concepts PID 5632, 44 passed. Four chunks total 1,497 passed, plus 34 targeted passes with overlap. Commands are in `.tmp/f2/suites.py`; output is in `.tmp/f2/suites.log`. Parent, input-overlap and model-file mutants killed 3/3; the first model mutant survived until the test isolated the parent check, as recorded above. Lint: `All checks passed!`; format: `5 files already formatted`; scoped `git diff --check` passed.
- **Configuration audit:** rows above identify the two added markers, overrides and refusal tests. Decision 326 explicitly authorizes in-place export, and `test_context_in_place_is_opt_in`, `test_in_place_writes_never_overwrites_and_keeps_generated_provenance`, and `test_in_place_refuses_parent_and_external_junction` passed. Retained marker strings are protocol-bound; containment comparisons safety-bound; configured values retain their schema validation.
- **Open must-fix:** `data_relative_write` at `profile/rules.py:1840` checks a resolved data-root child against input roots but does not check that the child remains below `storage.data_root`; a junction to a non-input sibling is not refused by that branch at profile load. Dynamic generated components in the sweep are also checked at runtime rather than independently at profile load. These leave the broad requested all-components goal incomplete; no unrun probe is claimed as evidence.
- **Cleanup:** owned test trees and scratch mutant copies removed without traversing junctions; `.tmp/f2/suites.log` and small runner scripts retained. All started test processes exited.
- **not_run:** live GPU/model runs, network, downloads, paid calls and `apply --execute` (prohibited); Linux/CI and independent delta review (not assigned); config/digest sweeps (no config or hashed record changed); explicit test of the remaining data-root sibling junction (step budget exhausted). A clock tool request was denied by the role allowlist and not retried.
- **Current status:** REVIEWING with the all-components goal incomplete.
- **What was already done:** untagged and model-file profile checks, decision-326 test coverage, three killed mutants and the four passing importer chunks.
- **What the next agent must do:** close and test data-root parent containment and assess every dynamic component against the requested profile-load guarantee, then delta-review.
- **What must not be repeated:** do not treat the first surviving model mutant as killed; do not repeat the long slot wait by running tests outside the limiter or touch other workers' processes or locks.
- **Noticed, not done:** dynamic runtime-only component checks are listed in the sweep; no unrelated changes made.

## Worker completion — fix round 1 continuation

- [x] **Changes**: Added untagged and model-file profile containment plus decision-326 tests; updated the component sweep and audit.
- [x] **Checks**: 1,497 importer tests and 34 overlapping targeted tests passed; 3/3 final mutants killed; lint and formatting passed.
- [x] **Cleanup**: Removed owned test trees and scratch mutant copies without following junctions; retained small runner scripts and the cited suite log.
- [x] **Remaining**: Fix the data-root parent-containment gap and assess runtime-only dynamic components before claiming the full goal complete.

## Worker completion

- [x] **Changes**: Added profile containment for untagged output and model-file components, and decision-326 in-place regression tests.
- [x] **Checks**: Four importer chunks passed 1,497 tests; 34 overlapping targeted tests passed; 3/3 final mutants were killed; lint and formatting passed.
- [x] **Cleanup**: Removed owned test trees and mutant copies without following junctions; small cited logs and scripts remain under `.tmp/f2/`. All started processes exited.
- [x] **Remaining**: Close data-root parent containment and assess dynamic components still checked only at runtime; the broad all-components goal remains incomplete.

## Fix round 2

Step 0 (approved in assignment): Unsafe CLI and record components and junctions may escape configured roots; data-relative validation may reject valid data-root paths. No unresolved product questions. Plan: inventory component joins and validators; fix escapes and data-root validation; run targeted and importer tests and scratch mutations; report audit and gaps. Finish requires the assignment's sweep, tests and evidence.

### Configuration impact — round 2

`fit.report_root`, `review.agents.work_dir` and `storage.data_root` are existing validated profile paths in `curation.profile` and `configs/curation.example.yaml`; run IDs select children of the former two and data-relative settings select children of the latter. No model, provider, device, resource, timeout or lifecycle settings change. Containment is a safety invariant; no new operational default is introduced.

Research evidence: project source `curation.fspath`, `curation.storage.keys`, `curation.profile.paths`, `curation.fit.evidence`, `curation.review.run` and the two fit CLI implementations; source-verified project-owned behavior, no external API changes.

Progress: prior rounds and delta findings inspected. The evidence report helper and review workspace join also needed resolved parent checks. Targeted tests are waiting for the shared slot.

### Component sweep in progress

| Component and location | Validation / disposition |
|---|---|
| Fit run id: `fit/probe.py:359,392`, `fit/probe_confirm.py:263,280`; `fit/evidence.py:44` | Shared `run_id_problem`, then `local_path` resolves against the configured report/evidence root; changed this round. |
| Review run id: `review/export.py:103`, `review/run.py:238,561` | `review_prefix` calls `run_id_problem`; workspace join now calls `local_path` against `review.agents.work_dir`. |
| Storage run id and keys: `storage/layer.py:216`, `storage/keys.py:46,215`, `storage/posix.py:189` | `validate_component` / `validate_key`, and resolved `local_path` for local storage. |
| Apply record paths: `apply/plan.py:140,228,233,274`, `apply/execute.py:105-107,167-171` | Segment checks in planning and no-link containment at execution (`fsops.check_under`). |
| Scenario ids: `ground_truth/build.py:136-138,362,379,437` | Both writer and sweep use the internally hash-derived ID; destination keys are validated at `build.py:380-382` and by the backend. |
| Resumed fit result names and table keys: `fit/result.py:128`, `fit/evidence.py:430,438` | Previously unchecked record fields; now use `validate_component` and `local_path` before Parquet output. |
| Materialized cached-record paths: `embedding_eval/aigc_materialize.py:206` | Resolved target is checked below materialization root before reads. |
| Writer-fence record gate: `storage/authority.py:157` | Resolved gate must be a direct child of the fence directory. |
| CLI `--run-id` and record-derived paths | `cli/main.py:63-75,458` calls `run_id_problem`; teardown evidence run child now uses `exit_record.py:65-75` `validate_component` and `local_path`, with project containment retained. `fit/__main__.py:155-188,272`, `embedding_eval/__main__.py:27,51`, `ground_truth/__main__.py:44-181,257,286,335` reach `Storage.open`, whose run ID uses `storage/layer.py:216` and resolved backend keys. `fit/probe.py:359,392` and `probe_confirm.py:263,280` use `report_dir`; `ground_truth/keyword_review.py:230-236` uses `review_prefix`; silver IDs used for shard paths are hashed in `ground_truth/silver.py:616-630`. |
| CLI `--gold-run`, `--external-run`, `--name`, `--run-id-prefix`, `--source-id` | `fit/__main__.py:243-245` reads both fit IDs via `fit/combine.py:97-102` and `report_dir`; `fit/collect.py:49-69,92-109` refuses separators and uses validated storage keys; `embedding_eval/aigc_driver.py:334,343-345,388-392` checks prefix characters and opens storage with the combined ID; `ground_truth/__main__.py:180-182,286-287,323-335` validates run and source components and the complete destination key. `--snapshot-id` is provenance data (`production_ingestion.py:155-156`), not a path component. |
| CLI `--scenario`, scenario record and benchmark occurrence path | `ground_truth/__main__.py:73-75,101-103,127-130,139-158` and `fit/__main__.py:49,237` select scenario rows; scenario state lookup hashes IDs (`ground_truth/build.py:496-497`). Built scenario IDs are generated hashes (`build.py:136-138,362`); benchmark `source_id` and record `occurrence_id.relative_path` enter storage operations at `ground_truth/benchmarks.py:388-391,426` and `benchmark_nsfw.py:317-321,334-338`, where backend `validate_key` and `local_path` enforce root containment (`storage/keys.py:54-65,199-220`). |
| Storage state record `stage`, `shard`, `attempt_id`, `files[].key`; review `scratch`, `scratch_token`, attempt numbers | `storage/state.py:68-72,138-143,204-208` validates components, attempt format, keys and attempt membership; `storage/shards.py:255-267` binds state identity. `review/run.py:390-413,561-562` validates recorded scratch location and ownership, then bounds the new run child by `local_path`. |
| Storage POSIX capability probes: `storage/probe.py:115,125` | Direct append and random writes now use resolved `local_path`; `tests/storage/test_storage_probe.py::test_posix_probe_refuses_run_junction` passes in the 70-test chunk. |

Progress: targeted tests passed 40/40 before the final test-only refinement; broader fit tests running through the shared slot. Scratch mutant runner prepared but not yet run. Lint `All checks passed!`; format `7 files already formatted` before the final test-only refinement.

Progress: fit importer suite finished 1,580 passed, 1 skipped, 1 failed (existing test expected `run id`, validator returned `run_id`); changed the error text and reran that test successfully in the 69-pass profile/targeted chunk. Added resumed-record filename checks after the fit suite, so the new lines need their own regression and importer verification. Final targeted chunk is queued.

### Round 2 handoff (incomplete)

- **Work completed:** `fit/probe.py` and `fit/probe_confirm.py` use `fit/evidence.py:report_dir`; that helper validates run IDs and resolved children against their configured parent. `fit/evidence.py` now validates resumed result/table filename components and their resolved targets. `profile/rules.py` checks local data-relative writes against `storage.data_root`. `review/run.py` resolves the workspace run child under its configured parent. Regression tests were added in `tests/fit/test_report_component_containment.py`, `tests/profile/test_cache_input_containment.py` and `tests/review/test_workspace_containment.py`.
- **Evidence (unit):** 40 passed in the initial targeted run; fit importer suite 1,580 passed, 1 skipped, 1 failed (error wording); 69 passed in the follow-up including the formerly failing test, `tests/profile/test_config_key_effect.py`, data-root and workspace tests. These counts overlap. The newly added resumed-record tests were edited after the follow-up was launched and are not confirmed by that result. Commands: project venv Python `-B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider`, respectively `tests/fit/test_report_component_containment.py tests/profile/test_cache_input_containment.py`, `tests/fit tests/decision/test_s8_replay.py tests/probe/test_probe_fix2.py`, and `tests/fit/test_fit_run.py::test_the_report_directory_stays_below_the_project_root tests/fit/test_report_component_containment.py tests/profile/test_cache_input_containment.py tests/profile/test_config_key_effect.py tests/review/test_workspace_containment.py`; each used a distinct short `.tmp/r2/` basetemp. Final targeted run was queued and interrupted on reaching the brief's step budget; no result is claimed.
- **Lint:** `All checks passed!`; `ruff format --check`: `8 files already formatted` on the five changed runtime files and three test files.
- **Mutants:** 0 executed; `.tmp/r2/mutations.py` and plugin prepared, unverified. **not_run:** final resumed-record tests, remaining importer chunks including review, mutations, complete class sweep, config/digest sweep (configs and hashed records unchanged), GPU, network, downloads, paid calls, apply execute, Linux/CI and independent review. No agent subprocess remains running; test scratch remains and may contain junctions, so do not recurse through it.

### Configuration audit — round 2 (incomplete)

| Operational behavior | Configuration | Validation | Example | Override / refusal tests | Class |
|---|---|---|---|---|---|
| Fit report/evidence run child | `fit.report_root`, `fit.evidence_root`; CLI run id | `run_id_problem`, `local_path` | `configs/curation.example.yaml` | `test_report_component_non_default`, `test_report_component_refused`, `test_report_component_refuses_junction` pass (70-test chunk) | configurable; containment safety-bound |
| Resumed record output names | report root; result name and table keys | `validate_component`, `local_path` | existing profile above | `test_report_refuses_record_filename_components`, `test_report_accepts_record_table_and_refuses_its_junction` pass (70-test chunk) | safety-bound; `.parquet` protocol-bound |
| Data-relative writes | `storage.data_root`, data-relative output keys | resolved `check_relative` at data root | `configs/curation.example.yaml` | `test_data_relative_write_uses_data_root` (relative and absolute, junction refusal) passes (70-test chunk) | configurable; containment safety-bound |
| Review workspace run child | `review.agents.work_dir`, run id | `review_prefix`, `local_path` | `configs/curation.example.yaml` | `test_review_attempt_refuses_workspace_run_junction` passes; `test_the_loop_export_run_import_decide_resolves_the_queue` passes using `work` and `run-a`; two other review importer tests failed | configurable; containment safety-bound |
| POSIX capability probe paths | `storage.data_root`; probe run and process ids | `join_key`, then resolved `local_path` | `configs/curation.example.yaml` | `test_posix_probe_refuses_run_junction`, `test_the_posix_probe_names_each_capability_once` pass (70-test chunk); fixture uses non-default root | configurable; containment safety-bound; key suffixes protocol-bound |
| Teardown evidence run child | CLI `--run-id`; project `.tmp/teardown` | `validate_component`, `local_path`, and resolved project containment | CLI argument; no profile setting | `test_teardown_non_default_run_stays_under_parent`, `test_teardown_rejects_non_component_run`, `test_teardown_run_junction_cannot_redirect_to_project_sibling`: pass (5 cases); junction refusal failed on previous bytes | run ID configurable; containment safety-bound; `.tmp/teardown` protocol-bound |

- **Current status:** IMPLEMENTING; done check and audit incomplete.
- **What was already done:** identified and patched direct fit run joins, data-root base, review workspace junction, resumed-record report names; evidence above records passing and failed checks without treating older bytes as final.
- **What the next agent must do:** finish the component and argparse sweep, run final targeted and all importing tests in chunks and the scratch mutants through the slot, update audit rows with passing evidence, remove owned scratch safely, and obtain the requested delta review.
- **What must not be repeated:** do not claim the interrupted run or unrun mutants passed; do not repeat successful tests on unchanged bytes; do not traverse junctions or touch another worker's slot, process or worktree.

## Worker completion — fix round 2

- [x] **Changes:** Added shared containment checks for fit report run IDs, resumed report filenames, data-root-relative writes, and review workspace run directories; added regression tests and an incomplete component sweep.
- [x] **Checks:** Initial targeted run passed 40 tests; fit importer run reported 1,580 passed, 1 skipped and 1 failed; its error-message failure passed in the 69-test follow-up. Final lint passed and format check reported 8 files already formatted. Final record-filename tests and mutations remain unrun.
- [x] **Cleanup:** Stopped the owned queued test command; no owned test process remains running. Scratch under `.tmp/r2/` remains and may contain junctions; cleanup is outstanding and must not recurse through them.
- [x] **Remaining:** Complete the component sweep, final targeted and importer tests, scratch mutants, configuration audit and safe scratch cleanup before accepting the task.

### Round 2 verification continuation

Step 0 remains approved. Plan: finish source sweep and correct any escapes; run final regression and importer chunks; kill 3–5 scratch mutants; finish audit and cleanup. In progress: source sweep and queued targeted tests.

Configuration impact addition: `storage.data_root` / POSIX backend root also contains capability-probe paths under `registry/probes`; the existing `StorageSettings` profile controls it. Probe output containment is safety-bound, with no changed backend, resource, lifecycle or other deployment setting.

Research evidence: `storage/probe.py:80-125`, `storage/keys.py:202-226`, and `storage/posix.py:189` source-verified: direct POSIX append and random-write probes bypass the backend's resolved containment despite their keys being lexically checked by `join_key`.

Continuation progress: inspected probe fix and its new junction regression, traced builder scenario IDs to `scenario_id_for` (`build.py:136-138,362`), and queued the scoped regression chunk through the shared limiter. Scenario IDs are hash-derived and the backend validates keys. Ruff: `All checks passed!`; format: `10 files already formatted`. The test slot is busy; no test result is claimed yet.

Continuation progress: full win32 mypy reported 40 errors in six files, including inherited untyped tests and five non-exported `P.fspath` references; switched those references to the same directly imported `fspath` and typed the new probe double. Other inherited test files are outside the brief's edit scope. Four scratch mutants are prepared and waiting for the limiter; no result claimed.

Continuation progress: scoped regression chunk passed 70 tests in 36.41s through `test_slot.py` (the three requested regression files and `tests/storage/test_storage_probe.py`). Win32 then linux mypy each reported `Found 34 errors in 4 files (checked 752 source files)` in inherited test files. Ruff: `All checks passed!`; format: `10 files already formatted`. Importers and mutants are queued.

Continuation progress: four scratch mutants killed through the limiter: fit report junction (missing refusal), data-root base (both relative and absolute overrides fail), and independently unchecked append and random-write probe paths (both create outside). The plugin reports the original module and the separate scratch source executed into it. Profile/storage and review importer chunks are queued.

Continuation clarification: the 34 mypy errors include the in-scope `tests/profile/test_cache_input_containment.py` plus three inherited test files outside the brief's scope; both platform runs failed. Profile/storage importer chunk has started; review importer remains queued. The POSIX non-default data-root success is `test_the_posix_probe_names_each_capability_once` with `storage_helpers.py:32` and `storage_fixtures.py:98-99`.

Continuation progress: profile/storage importer is past 69% with no failure reported yet; review importer is still waiting for a shared slot. A scratch cleanup script is prepared to remove reparse points themselves without traversing them, after both commands exit.

Continuation progress: interrupted profile/storage importer after output stopped beyond 88% for approximately two minutes; quiet output does not identify the active test and no pass or diagnosis is claimed. The review importer subsequently acquired a slot and started. Do not rerun the interrupted chunk without diagnosing the stall.

### Continuation completion report and handoff

- **Work completed:** retained prior round 2 containment fixes and probe checks; corrected five equivalent direct `fspath` references in `profile/rules.py` for mypy, and typed/formatted the storage probe regression. Traced scenario ID construction and recorded partial CLI/record sweep above. R-029, R-031.
- **Unit evidence:** limiter command with `python -m pytest -p no:cacheprovider -q --tb=short` on `tests/fit/test_report_component_containment.py`, `tests/profile/test_cache_input_containment.py`, `tests/review/test_workspace_containment.py`, `tests/storage/test_storage_probe.py`: **70 passed in 36.41s**. Four scratch mutants killed (fit junction, data-root base, probe append, probe random-write). Review importer command on `tests/review/test_noise_cli_settings.py`, `test_rvw_audit.py`, `test_rvw_keyword_judge.py`, `test_rvw_p3batch9.py`, `test_rvw_run.py`, `test_rvw_silver_judge.py`, `tests/vlm/test_hang_dispatch.py`, `test_vlmcal_fix1.py`: **268 passed, 2 failed in 229.73s**. `test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid` and `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it` failed with `ReviewRunError` that recorded PIDs 29080 and 7044 could not be stopped; neither PID existed on subsequent `Get-Process -Id 29080,7044`. No diagnosis claimed.
- **Incomplete unit evidence:** profile/storage importers and `tests/profile/test_config_key_effect.py` were interrupted after no output beyond 88% for about two minutes; no final count, no diagnosis. Previously the configuration-effect suite passed on earlier bytes (69-test round 2 chunk). Four original reproductions passed on earlier bytes (see first completion report).
- **Static checks:** ten scoped files, `ruff check`: `All checks passed!`; `ruff format --check`: `10 files already formatted`. Full `python -m mypy --platform win32` then `--platform linux`: each `Found 34 errors in 4 files (checked 752 source files)`; errors are in `tests/gpu_pass/test_cache_containment.py`, `tests/profile/test_scratch_input_containment.py`, `tests/profile/test_cache_input_containment.py`, and `tests/ground_truth/test_voc_sidecar_containment.py`. Three files lie outside this brief's edit scope. Configuration rows above record passing direct tests but audit acceptance remains incomplete due to the sweep and failed checks.
- **Cleanup:** `.tmp/r2/` removed by a scratch script using `lstat` and treating Windows reparse points as leaves; no recursion through links. No command session remains. GPU, network, downloads, paid calls, apply execution and independent review: `not_run` (brief forbids or does not assign them).
- **Current status:** IMPLEMENTING, acceptance incomplete.
- **What was already done:** regression and four mutants passed; scenario ID trace, partial sweep, probe override/refusal and lint evidence above; original four reproductions passed previously.
- **What the next agent must do:** finish remaining CLI/record sweep with precise dispositions, diagnose the interrupted importer and two review recovery failures without retrying the hang blindly, resolve mypy errors within authorized scope, finish previous-bytes coverage and audit acceptance, then obtain delta review.
- **What must not be repeated:** do not claim interrupted tests or failed review/mypy passed; do not rerun previously passing tests on unchanged bytes; do not follow junctions during cleanup or touch protected paths. No commit.

## Worker completion

- [x] **Changes:** Continued the round 2 containment sweep, corrected direct `fspath` references, and typed and formatted the storage probe regression; prior containment fixes remain in the workspace.
- [x] **Checks:** 70 scoped tests passed; four scratch mutants killed; ruff and format checks passed. Review importers had 268 passes and two failures; both platform mypy checks reported 34 errors in four files. The profile/storage importer run was interrupted beyond 88%.
- [x] **Cleanup:** Removed `.tmp/r2/` without traversing junctions; recorded review child PIDs were absent afterward. No command session remains.
- [x] **Remaining:** Finish the component sweep, diagnose the interrupted importer and review failures, resolve authorized mypy errors, complete prior-bytes evidence and audit acceptance, and obtain delta review. No commit was made.

### QA continuation — R-029, R-031

- Step 0 approved by assignment. Plan: finish component trace; fix task-owned test annotations; run scoped file tests and win32 then linux mypy plus lint; update audit and clean scratch. In progress: component trace and typing fixes.
- Configuration impact: no configuration changes for test annotations; existing round 2 path audit remains applicable. A newly found runtime escape would be a must-fix and use the existing validation helpers.
- Progress: added annotations to the four task-owned files and renamed exception captures that conflicted with Python's exception target cleanup. `.tmp/pm-briefs/af05c.md` is absent in this worktree; prior task handoff and the current brief supply the scope.
- Progress: win32 mypy `Success: no issues found in 752 source files`; linux mypy and the four changed test files are running. Ruff `All checks passed!`; format `4 files already formatted`. Traced fit combine's `--gold-run` / `--external-run` to `combine.py:97-102` and `report_dir`.
- Must-fix / configuration impact: `exit_record.py:67-69` accepts a run-directory junction redirecting teardown evidence to a sibling under the project; `.tmp/teardown` and CLI run ID are existing safety-bound output paths, no profile/resource setting changes. Test the sibling junction before changing runtime code; reuse `local_path` and preserve project-root containment and `ValueError` behavior.
- Progress: the new teardown regression failed on the previous bytes (`DID NOT RAISE ValueError`); initial fix blocked the junction but allowed slash-separated IDs, so `validate_component` was added and the corrected regression is queued. Four annotation-only test files: 46 passed in 16.72s. Both mypy targets were clean before the final small runtime adjustment.
- Progress: mypy win32 then linux each `Success: no issues found in 753 source files` after the final source change; ruff `All checks passed!`, format `6 files already formatted`. Teardown regression and two additional scratch mutants wait for the shared limiter.
- Progress: component dispositions now enumerate CLI run, fit-reference, source, name, scenario and record-derived state/review paths; the final regression and mutants remain queued. The PM owns both importer chunks at merge, including the earlier interrupted chunk and review recovery failures.

### QA continuation handoff

- **Work completed:** Traced the component sweep above; fixed teardown run-directory junction escapes and invalid multi-component run IDs in `src/curation/exit_record.py` using existing `validate_component` and `local_path` while retaining `ValueError` handling. Added `tests/cli/test_exit_record_containment.py`. Typed the four task-owned earlier regression files; assertion behavior is unchanged.
- **Result and evidence:** The new junction test failed on previous bytes (`DID NOT RAISE ValueError`); the final file passed **5 tests in 0.90s**. The four annotation-only test files passed **46 in 16.72s**. Both commands ran through `tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q --tb=short`, each with an isolated `.tmp/af05qa` basetemp. Two scratch mutants were killed: deleting component validation and bypassing resolved containment; the plugin printed the scratch source and module origin. Win32 then linux mypy: each `Success: no issues found in 753 source files`. Six changed files: ruff `All checks passed!`; `ruff format --check`: `6 files already formatted`.
- **Configuration audit:** The row-by-row round 2 table above includes teardown run ID / path with non-default success, invalid and junction refusal tests. Existing profile values and retained literals are unchanged; the teardown location and messages are protocol-bound and containment is safety-bound. No new profile key, resource, lifecycle or model setting.
- **not_run (PM at merge):** profile/storage importer and review importer chunks, per QA instruction. Earlier observed output: profile/storage was interrupted after output stopped beyond 88%; review was 268 passed, 2 failed with recorded child processes reportedly not stopped (PIDs 29080 and 7044 were absent afterward). PM reports a known Codex sandbox process-control limit and will classify outside the sandbox; no independent diagnosis is claimed. Config and digest sweeps, GPU, network, downloads, paid calls and apply execution: not run (unaffected or forbidden). Delta review: not run (PM routing).
- **Cleanup:** Removed `.tmp/af05qa/` without traversing reparse points; no command session remains. No commit.
- **Current status:** REVIEWING; direct acceptance checks passed, importer checks and review owned by PM.
- **What was already done:** Component trace and row dispositions, teardown red/green regression, six killed mutants across this round, test annotations, full mypy on both targets and scoped lint.
- **What the next agent must do:** PM runs importer chunks once on main outside the sandbox, classifies prior failures and arranges delta review.
- **What must not be repeated:** Do not treat the previous interrupted importer as passed, rerun it here, repeat successful checks on unchanged bytes, or follow junctions during cleanup.

## Worker completion

- [x] Changes: Finished the component dispositions, fixed teardown run containment, and typed the four task-owned test files.
- [x] Checks: New regression 5 passed after a red reproduction; changed-file tests 46 passed; two new scratch mutants killed; full win32 and linux mypy and scoped ruff and format checks clean.
- [x] Cleanup: Removed owned `.tmp/af05qa/` without traversing reparse points; no command session remains.
- [x] Remaining: PM runs importers and classifies earlier sandbox-related failures at merge and arranges delta review; no commit was made.

