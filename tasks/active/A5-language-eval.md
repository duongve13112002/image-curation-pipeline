# A5 language evaluation

## A5 merge fix — Step 0 (approved QA continuation)

- R-004, R-007, R-008 and decisions 722, 734, 735. Must-fix: the fit-mode refusal and the failing pilot test block the merge. Treat the four harness failures as test-placement defects and verify them with an in-worktree basetemp.
- Unknowns: whether the pilot assertion also fails on canonical main, and whether all six A5 keys can be moved to the CLI reader while keeping FIT hashes and CLI refusal intact. Product questions: none.
- Plan: reproduce the pilot test on canonical main; correct reader ownership and test the six-key boundary; repair the pilot expectation if the baseline confirms it; run the PM selection, config sweep and direct importers with the limiter, then Ruff, both mypy platforms and three scratch mutants. The finish line is clean applicable checks and a measured handoff.

### Configuration impact

`PROFILE_SPEC.embedding.bakeoff.language` and the example profile define `model_path`, `model_size`, `model_sha256`, `labels`, `min_probability`, and `probability_evidence`. Their validation stays with the profile loader and `LanguageSettings`. The reader table will assign all six to the offline CLI and keep them out of FIT and pipeline stage identities. The pilot assertion will follow the inherited `embedding.main_model.chosen` value if the same failure is reproduced on main. No provider, device, model artifact, inference, resource, concurrency, timeout, or lifecycle configuration changes.

### Research required before code

Trace the broad bake-off read rule, sentinel refusal, hash filtering, and the A5 CLI settings checks. Verify the pilot's profile parent and reproduce the failure on main. This merge fix uses project-owned reader and loader APIs.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why does `fit` refuse A5 pins? | `src/curation/profile/reads.py`, `src/curation/embedding_eval/language_cli.py`, `.tmp/pm-runs/a5m-run.out` in the canonical checkout | Raw | The broad bake-off rule assigns the six fields to FIT. Hash exclusion is separate from sentinel refusal. The CLI independently validates the exact model pins before inference. | Source-verified |
| Which profile supplies the first pilot's model? | Git history `8173637a`, `70889d81`, worktree diff against `main`, `experiments/aigc_pilot.siglip.example.yaml` | Raw | The unchanged pilot test hardcodes SigLIP 2. Its unchanged dev parent now inherits the Clipstral choice. The A5 profile diff adds only `embedding.bakeoff.language`, outside the pilot assertions. The canonical pytest invocation was blocked by the host guard and waived in QA feedback. | Source-verified |

- Approval: decision 724 and the explicit QA continuation. Use the CLI's existing pin validator and a separate reader ownership row, without introducing a pipeline run mode for offline evaluation.
- Step 1: isolated both must-fix causes. Next, separate A5 ownership from FIT and make the pilot assertion follow its parent.
- Step 2: split the FIT reader patterns from the A5 subtree, added ownership checks for all six keys and a real-profile CLI pin refusal, and switched the pilot expectation to its parent. Next, finish the PM selection, config sweep, importers, static checks, and scratch mutants.
- Step 3: importers plus the 19 top-level config profiles passed (248 total). The shipped Kubernetes overlay is covered by the PM profile suite. Ruff check and format and mypy on both platforms passed. The PM selection is still running; two reader mutants are rerunning after adding the test helper import path to the scratch harness. The stale model mutant was killed on the first run.

### Merge fix configuration audit

All six paths below are under `embedding.bakeoff.language` in `PROFILE_SPEC` and use the example in `configs/curation.example.yaml`. `test_language_evaluation_changes_profile_not_stage_hashes` checks each path's exclusive A5 ownership, including indexed labels, and its whole-profile and stage hash effects. `test_a_non_default_value_is_accepted_and_reaches_the_config`, `test_an_invalid_value_is_refused_naming_the_key`, and `test_every_required_key_is_refused_when_missing` exercise all six schema entries.

| Operational value | Validated configuration path | Validation | Example value | Additional override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Model file | `model_path` | Nonempty path and in-root file in A5. The unpinned example is valid for FIT and refused by A5. | `pin_required` | `test_cli_refuses_the_example_profiles_unresolved_model_pins`, `test_model_path_outside_root_is_refused`, `test_settings_identity_and_labelled_fasttext_double` | Configurable, with artifact-bound pin |
| Artifact byte count | `model_size` | Positive integer and exact size in A5. FIT accepts the unset pin. | `pin_required` | `test_settings_identity_and_labelled_fasttext_double`, `test_every_language_setting_is_required` | Configurable, with artifact-bound pin |
| Model digest | `model_sha256` | Lowercase SHA-256 and exact artifact hash in A5. FIT accepts the unset pin. | `pin_required` | `test_settings_identity_and_labelled_fasttext_double`, `test_every_language_setting_is_required` | Configurable, with artifact-bound pin |
| Accepted labels | `labels` | `model` or a nonempty list of distinct language identifiers in A5. | `model` | `test_settings_identity_and_labelled_fasttext_double`, `test_model_labels_and_no_cutoff_are_explicit` | Configurable |
| Confidence cutoff | `min_probability` | Required nullable finite value strictly inside `(0, 1)` when present. Decision 735 permits a user-set value without evidence. | `null` | `test_model_labels_and_no_cutoff_are_explicit`, `test_invalid_cutoff_is_refused` | Configurable |
| Cutoff evidence | `probability_evidence` | Required nullable profile key. A supplied path must name an in-project file when A5 runs. | `null` | `test_optional_evidence_must_be_an_existing_file_inside_root` | Configurable |

The explicit FIT paths, A5 scope prefix, `**` and `[]` pattern segments, and reader IDs are protocol-bound. The pilot profile paths and assertions are test-only. The existing FIT bake-off fields keep their reader assignments and hash scope.

### Merge fix completion report

- **Work completed.** `src/curation/profile/reads.py` assigns the six language fields solely to A5 and declares FIT's existing bake-off inputs explicitly. `tests/profile/test_config_key_effect.py` exercises both static and configured ownership. `tests/embedding_eval/test_a5_language.py` covers CLI rejection of the unresolved shipped example. `tests/embedding_eval/test_aigc_pilot_profiles.py` derives the first pilot's expected model from its dev parent.
- **Important changes and reasons.** Use existing `LanguageSettings` validation for the standalone CLI. The broad FIT rule was a sentinel-read leak even though the stage hash filter already excluded A5. Main commit `70889d81` changed the dev parent from the SigLIP 2 choice to `mistral-multimodal-embed-1b`. The A5 patch changes only the language block in the pilot's profile chain, and changes none of the values asserted by the pilot test. The canonical-main pytest baseline was waived after the host guard blocked it.
- **Unit commands.** For each selection, the canonical project virtualenv interpreter ran `-B tools/agent-workflow/test_slot.py -- <same interpreter> -B -m pytest -q -p no:cacheprovider`, with `TEMP`, `TMP`, and the absolute basetemp under worktree `.tmp/a5-merge`.
  - `-n 2 --basetemp <scratch>/pm-pytest tests/profile tests/embedding_eval tests/fit/test_probe_confirm_pins.py` reported `2915 passed, 3 skipped, 1 warning in 1683.95s (0:28:03)` on final source and test bytes. The three FIT cases, the approval adapter, S8 workers, and both former teardown error cases passed. The digest pins, config effect tests, and all A5 and pilot tests passed.
  - `-n 1 --basetemp <scratch>/direct-pytest tests/cli/test_curate_tree_mode.py tests/cli/test_curate_units.py tests/cli/test_fix3_structure.py tests/fit/test_production_loader_guard.py tests/gpu_pass/test_gpustart_fix1.py tests/router/test_refitfix_sentinel.py tests/stages/test_settings.py tests/vlm/test_vlmcal_binding.py .tmp/a5-merge/test_configs_sweep.py` reported `248 passed in 109.69s`.
  - `--basetemp <scratch>/mutants-pytest .tmp/a5-merge/test_merge_mutants.py` killed the stale pilot literal mutant. Both reader cases initially failed to import `tracked_copy` in the scratch harness. After adding the tests import path, `--basetemp <scratch>/mutants-readers-pytest .tmp/a5-merge/test_merge_mutants.py::test_reader_mutant_is_killed` reported `2 passed in 14.67s`, killing both reader mutants. Their regressions reject putting A5 under FIT and limiting A5's ownership to its model path. Only changed source files were copied into scratch.
- **Static commands and results.** `python -B -m ruff check --no-cache src tests` reported `All checks passed!`. `python -B -m ruff format --check --no-cache src tests` reported `1073 files already formatted`. `python -B -m mypy --platform win32 --cache-dir .tmp/a5-merge/mypy-win` and `python -B -m mypy --platform linux --cache-dir .tmp/a5-merge/mypy-linux` each reported `Success: no issues found in 817 source files`.
- **Limits.** The passing `test_timeout_owns_lock_and_tree_and_restart` emitted one WinError 32 scratch-cleanup warning at `tests/embedding_eval/test_aigc_materialize.py:366`. The A5 patch does not change materialization. `test_evidence_hash_scopes` and `test_json_depth` are absent and `not_run`. Live model, GPU, network, paid calls, downloads and installs are `not_run` per scope. The PM owns the index and commit.

### Merge fix handoff

- **Current status:** REVIEWING. Final verification is complete.
- **What was already done:** Runtime and test fixes, six-key audit, Git baseline proof, 2,915 passing PM cases, 248 passing importer and config cases, both static targets, and three killed mutants. All commands exited. Cleanup removed 1,357,829,998 bytes of scratch and verified both the A5 scratch tree and the empty `T-006` test directory were absent.
- **What the next agent must do:** Review the delta and record the two PM-resolved conflict paths in the index before committing. Both paths still have unmerged index entries despite resolved working files.
- **What must not be repeated:** Keep A5 out of FIT and pipeline stage hashes. Keep the pilot expectation tied to its dev parent. Use an in-worktree basetemp for the merged selection.

## Delta QA fix — Step 0 (approved A5 scope)

- Classification: false coverage is a must-fix for R-007/R-008. The two accepted P3s are limited to one source declaration with its generated schema property and one audit line.
- Unknowns: verify that coverage uses the A4 slot sequence after gold-text validation, and check whether the cutoff validation changes any configured values. Questions: none.
- Plan: reproduce false coverage through the stored-arm fixture, derive coverage from accepted slots, then verify the changes with the named selections, three scratch mutants and static checks.
- Configuration impact: `PROFILE_SPEC.embedding.bakeoff.language.min_probability` stays required and nullable in `configs/curation.example.yaml` and inherited profiles, with an open numeric interval and no sentinels. `probability_evidence` is a required nullable profile key. Coverage is derived from existing inputs. No deployment, model, provider, path, device, resource, inference, concurrency, timeout or lifecycle settings change.
- Research evidence (source-verified): `compare.py` `common_units`, `UnitSet` and `outcomes` use the same image/keyword slot order. `profile/spec.py` `Num` implements open bounds for the loader and exporter. No external API changes.
- Step 1: the regression failed with `unencoded` in the covered set. After the fix, all 25 A5 cases passed. Next: schema parity, configuration sweep and mutation checks.
- Step 2: three scratch mutants reproduced false or missing coverage at the regression assertion. Schema parity, Ruff and both mypy targets passed. The configuration, importer and pin selection is running.

### Delta QA class audit

- `arm_covered` is membership in the set of verbatim gold keywords whose shared image/slot pair passed the gold-to-arm text check.
- Retrieval `n` is the size of the masked outcome array, and `groups` counts distinct split groups under the same scored-pair mask. The language and split rows, rate, and bootstrap interval also follow the scored-pair selection. The uncovered language in the regression produces no metric row.
- The CLI sums the coverage flags for its covered/uncovered headline. Its descriptive keyword distribution counts predictions across eligible gold vocabulary.

### Delta QA configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Keyword coverage | Derived evaluation output | A4 shared image/slot sequence and gold-to-encoded text check | A5 stored-arm fixture | `test_language_metrics_use_gold_keywords_and_split_groups` checks encoded, unencoded, absent-image and case-variant gold keywords | `arm_covered` is protocol-bound |
| Language confidence cutoff | `embedding.bakeoff.language.min_probability` | Required nullable value; finite numeric values strictly inside `(0, 1)`; no sentinel | `configs/curation.example.yaml`: null | `test_a_non_default_value_is_accepted_and_reaches_the_config`, `test_an_invalid_value_is_refused_naming_the_key`, `test_invalid_cutoff_is_refused`, `test_every_required_key_is_refused_when_missing` and schema parity | Configurable; probability bounds are protocol-bound |
| Language evidence path | `embedding.bakeoff.language.probability_evidence` | Profile requires the key. Null means no evidence; a supplied path must name an in-project file. | `configs/curation.example.yaml`: null | `test_a_non_default_value_is_accepted_and_reaches_the_config`, `test_every_required_key_is_refused_when_missing`, `test_optional_evidence_must_be_an_existing_file_inside_root` | Configurable |

### Delta QA completion report and handoff

- **Work completed.** `language.py` derives coverage from validated scored pairs. The original set took every tag on a shared image and falsely counted its unencoded tags (S31). `test_a5_language.py` exercises the extra slot and the preserved case of gold text. `model.py` and `profile.v0.schema.json` align the cutoff bounds with the consumer. `test_validation.py` adds three cutoff refusals. The Decision 735 audit line clarifies the nullable evidence key.
- **Test commands and results (unit).** The canonical project `.venv` ran `python -B tools/agent-workflow/test_slot.py -- python -B -m pytest -q -p no:cacheprovider -n 1 --basetemp <worktree>/.tmp/A5-delta-qa/<case>` with these selections:
  - `red` with `tests/embedding_eval/test_a5_language.py::test_language_metrics_use_gold_keywords_and_split_groups` failed at the coverage assertion on the extra keyword, 1 failed in 2.84s.
  - `a5` with `tests/embedding_eval/test_a5_language.py` passed, 25 passed in 5.78s.
  - `mutants` with `--tb=short .tmp/A5-delta-qa/test_coverage_mutants.py` killed 3/3 in 3.72s. The verified scratch module replaced `covered.add(text)` with `covered.update(tags[path])`, `covered.add(encoded)` or `covered.discard(text)`. Each failed the coverage assertion.
  - `profile-suite` with `--tb=short tests/profile/test_obj_builder.py tests/profile/test_validation.py tests/profile/test_config_key_effect.py tests/profile/test_examples_and_modes.py tests/profile/test_schema_export.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py .tmp/A5-delta-qa/test_configs_sweep.py` passed, 1,419 passed in 1602.97s. The scratch sweep loaded tracked `configs/*.yaml` in inspect mode and checked the language cutoff and evidence key. The profile and stage identity pins passed.
- **Static checks.** `python -B -m curation.profile.export --dir contracts/schemas --check` exited 0. `python -B -m ruff check src tests` reported `All checks passed!` and `python -B -m ruff format --check src tests` reported `1073 files already formatted`. `python -B -m mypy --platform win32 --cache-dir <scratch>/mypy-win` and `--platform linux --cache-dir <scratch>/mypy-linux` each reported `Success: no issues found in 817 source files`.
- **Problems and limits.** `test_evidence_hash_scopes` and `test_json_depth` are `not_run` because the files are absent. Live evaluation, GPU, paid calls, downloads and installs are `not_run` for this fix round. All commands exited and cleanup removed 903,025,274 bytes of round-owned scratch. Git changes remain uncommitted. The initial Git status reported the pre-existing inaccessible `.secrets/README.md` deletion.
- **Current status.** REVIEWING.
- **What was already done.** P2, both one-declaration P3s, configuration audit, regression, test selections and mutation checks.
- **What the next agent must do.** Review the QA delta and the class audit.
- **What must not be repeated.** Inferring scored coverage from image membership or substituting arm spelling for verbatim gold text.

## Decision 735 — Step 0 (approved QA continuation)

- Unknowns: profile and consumer validation must agree on accepted cutoff values; reporting must distinguish user-set from no cutoff. Questions: none.
- Plan: allow finite numeric values strictly between zero and one without evidence; report cutoff provenance; test null, numeric and invalid cases, then run named checks. Finish with the audit and measured results.
- Must-fix: the evidence requirement contradicts user decision 735 and blocks its goal (R-004/R-008).
- Configuration impact: `PROFILE_SPEC.embedding.bakeoff.language.min_probability` remains required and nullable; example remains null. `probability_evidence` remains an optional declared path checked only when supplied; it is not required to set the cutoff and does not establish fit provenance. No model, provider, device, resources, concurrency, timeout or lifecycle changes.
- Configuration audit (supersedes the earlier numeric-evidence row): `embedding.bakeoff.language.min_probability` is configurable, required, nullable, and valid only when finite and strictly between 0 and 1; `configs/curation.example.yaml` is null. `test_model_labels_and_no_cutoff_are_explicit` and `test_cli_accepts_contained_key_and_arm_paths` cover null and user-set overrides; `test_invalid_cutoff_is_refused` and `test_every_language_setting_is_required` cover invalid and missing values. The profile requires `probability_evidence`; `null` means no evidence, and a supplied path must name an in-project file (`test_optional_evidence_must_be_an_existing_file_inside_root`). Report wording is protocol-bound user-facing provenance.
- Progress: consumer accepts numeric values without evidence and refuses invalid bounds, non-finite values and sentinel; CLI report labels both states. Example remains null and its comment no longer claims a fitted threshold. Ruff and both mypy targets passed; test selections are running under the limiter.
- Result: `test_slot.py -- python -B -m pytest -q -p no:cacheprovider --basetemp <worktree>/.tmp/A5/d735 tests/embedding_eval/test_a5_language.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_validation.py tests/profile/test_config_key_effect.py tests/profile/test_examples_and_modes.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py`: 800 passed in 942.15s; focused A5 test file: 25 passed in 2.86s (`.tmp/A5/d735.log`, `.tmp/A5/d735-focus.log`). Both commands used the project `.venv` interpreter through the test limiter. `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `1073 files already formatted`; sequential mypy win32 and linux: `Success: no issues found in 817 source files` each. Missing tests `test_evidence_hash_scopes`, `test_json_depth`: not_run, files absent. Model, GPU, network, paid calls, installs: not_run, not authorized.
- **Current status:** REVIEWING. **What was already done:** decision 735 implemented, audit updated, named tests and static checks passed. **What the next agent must do:** review the delta. **What must not be repeated:** do not restore the numeric cutoff's fit-evidence requirement or call a user-set cutoff fitted.

## QA feedback finish — Step 0 (approved continuation)

- Unknowns: whether the two pin failures predate A5, and which stage views contain its evaluation-only settings. Questions: none.
- Plan: compare base and A5 identities; fix any A5-caused scope leak and only the expected whole-profile pins; add positive CLI input coverage; run the named tests and audit. Finish when the named tests are green or a proven pre-existing failure is documented.
- Classification: stage identity changes from evaluation-only settings break resume (R-031) and are must-fix; missing positive CLI acceptance coverage blocks the requested audit and is must-fix.
- Configuration impact: `embedding.bakeoff.language.*` is declared in `PROFILE_SPEC` and example profile; scope may change for stage hashes, while the whole-profile identity remains sensitive. No provider, device, model, resource, path, timeout or lifecycle setting changes. CLI `--key-dir` and `--arm` require positive and refusal tests.
- Root cause (S31), measured with `.tmp/A5/qa_base_compare.py` through the test limiter: removing the only example-profile diff, `embedding.bakeoff.language`, restores the exact pinned base profile `821ac957...`, stage inputs `12ba4aab...`, fit `4469e168...` and overlay `b859ea9c...`. All six new keys appear in FIT only, changing its stage input to `43032071...`; the whole profile becomes `3391b3a1...` and that identity is embedded in fit and overlay. Exclude A5 language leaves from every stage view; re-pin only the whole-profile-dependent probe config/fit/overlay values, not the stage input or calibrator.
- Progress: `_hash_leaves` excludes the A5 prefix from both stage-view APIs; new six-setting hash regression and positive CLI-reader test added. Probe whole-profile, fit and overlay pins now match the measured A5 profile; stage and calibrator pins remain unchanged. Named test selection running.
- Broad selection: 791 passed, 1 failed in 1437.63s; both former probe-pin failures passed. The new hash regression incorrectly looked up the `labels` list as an unindexed leaf, causing `KeyError`; fixed the test to read the configured field directly. Focused final-byte rerun and direct-importer selection are queued.
- QA completion: corrected six-case regression passed (6 passed, 40.91s); the `reads.py` direct-importer selection passed (295 passed, 182.05s). The focused A5/probe selection had 25 passes and the same now-fixed test failure; its passing cases include the positive CLI test and all probe pins. The unaffected 791 passes from the broad run plus the corrected six-case rerun cover the final behavior; tests were not all rerun as one command after the test-only fix.
- Commands: `test_slot.py -- python -B -m pytest -q -p no:cacheprovider --basetemp <worktree>/.tmp/A5/qa-final tests/embedding_eval/test_a5_language.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_validation.py tests/profile/test_config_key_effect.py tests/profile/test_examples_and_modes.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py` (791 passed, 1 failed before test fix); the same limiter with `--basetemp <worktree>/.tmp/A5/qa-hash-final tests/profile/test_config_key_effect.py::test_language_evaluation_changes_profile_not_stage_hashes` (6 passed); and with `--basetemp <worktree>/.tmp/A5/qa-importers tests/cli/test_curate_tree_mode.py tests/fit/test_production_loader_guard.py tests/gpu_pass/test_gpustart_fix1.py tests/profile/test_aesthetic_reads.py tests/profile/test_context_mode_ownership.py tests/profile/test_gpustart_profile.py tests/profile/test_review_truth_profile.py tests/profile/test_t_candkeys_profile.py tests/router/test_refitfix_sentinel.py tests/stages/test_settings.py tests/vlm/test_vlmcal_binding.py` (295 passed). Interpreter was the project `.venv/Scripts/python.exe` for both invocations. Logs: `.tmp/A5/qa-final.log`, `.tmp/A5/qa-focused.log`, `.tmp/A5/qa-hash-final.log`, `.tmp/A5/qa-importers.log`.
- Static on final bytes: `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `1073 files already formatted`; sequential `mypy --platform win32` and `--platform linux`: `Success: no issues found in 817 source files` each. `test_evidence_hash_scopes` and `test_json_depth`: not_run, files absent; GPU, web, paid calls and installs: not_run, not authorized.
- **Current status:** REVIEWING. **What was already done:** both QA items fixed, pin cause reproduced on base, regression and importer checks passed as above. **What the next agent must do:** review the delta and the recorded split test results. **What must not be repeated:** do not re-pin the historical stage or calibrator hashes or rerun all 791 unaffected passing cases merely to combine summaries.

## A5 fix round 1 — Step 0 (approved)

- Unknowns: fit-report format, canonical input paths and CPU runtime; malformed evidence and paths must fail closed. Questions: none.
- Plan: classify and sweep the three defects, repair and test each, regenerate CPU artifacts, run the requested checks and audit. Finish only when the named checks pass.
- Must-fix: F1 blocks all-gold coverage (R-007/R-011); F2 admits an unfitted threshold (R-004/R-008); F3 permits paths outside the project (R-011 and brief).
- Root causes: F1 derives labels from shared arm image paths rather than all eligible gold rows; F2 tests file existence without binding fit key/value/model; F3 passes CLI key and arm paths directly to readers.
- Class sweep before edits: `Select-String` over `language.py` and `language_cli.py` for `keyword|expected_tags|evidence|resolve|is_relative_to|add_argument|load_arm|load_profile`: the gold filter and shared-unit keyword set are in `evaluate`; evidence acceptance is solely `verify_evidence`; CLI paths are project root, profile, key-dir, arm and out. Profile uses `load_profile`, output is checked, key/arm are unchecked. Model and evidence paths resolve under root.
- Configuration impact: existing `embedding.bakeoff.language.min_probability`, `probability_evidence`, model SHA-256 and CLI `--key-dir`, `--arm`, `--profile`, `--out` are affected; example remains null. CPU, model artifact, bootstrap and lifecycle unchanged; no provider, network, GPU or resource settings added. Numeric evidence must bind the exact key, value and model identity; CLI paths resolve under the project root.
- Progress: implemented coverage tagging, fit-report key/value/model checks and input containment; added regression cases. Next: run targeted tests, identify pinned arms and regenerate the CPU output.
- CPU live: reran `python -B -m curation.embedding_eval.language_cli` against the pinned key and qwen-cased-2026-12-06, siglip-2026-12-06 and clipstral arms; `runs/a5/2026-12-06/` now reports 47 covered and 0 uncovered keywords and writes `arm_covered` to Parquet. An initial invocation used a profile path relative to the wrong root and failed before loading; the absolute path succeeded.
- Static: `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `1073 files already formatted`. `mypy --platform win32 --cache-dir .tmp/A5/mypy-win` and `--platform linux --cache-dir .tmp/A5/mypy-linux`: `Success: no issues found in 817 source files` each. The suite and scratch mutant jobs are waiting for test slots.

### Fix-round configuration audit

| Operational value or behavior | Validated path | Validation | Example | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Numeric minimum and fit evidence | `embedding.bakeoff.language.min_probability`, `probability_evidence`, `model_sha256` | Numeric threshold requires in-root JSON report with `kind: fit`, exact key, numeric value and model SHA-256; null remains allowed | example null/null | `test_settings_identity_and_labelled_fasttext_double`; `test_numeric_evidence_must_be_an_existing_file_inside_root`; `test_every_language_setting_is_required` | configurable; report keys protocol-bound, digest artifact-bound |
| Eligible gold keyword and shared-arm coverage | A4 scenario / gold rows and shared arms | Labels all eligible keywords; `arm_covered` marks metric availability | pinned CPU report | `test_language_metrics_use_gold_keywords_and_split_groups`; invalid scenario refused by A4 `load_key` | protocol-bound |
| Key directory | CLI `--key-dir` | resolved against cwd; project containment checked after links | CPU command above | `test_cli_accepts_contained_key_and_arm_paths`; `test_cli_rejects_inputs_outside_root` | configurable |
| Arms | CLI `--arm` | each resolved against cwd; project containment checked after links | CPU command above | `test_cli_accepts_contained_key_and_arm_paths`; `test_cli_rejects_inputs_outside_root` | configurable |
| Evaluation language hash scope | `embedding.bakeoff.language.*` | full profile identity changes; all stage views exclude language keys | `configs/curation.example.yaml` | `test_language_evaluation_changes_profile_not_stage_hashes`; required/invalid language settings in `test_every_language_setting_is_required` and `test_model_labels_and_no_cutoff_are_explicit` | configurable; prefix is protocol-bound |
| Profile and output | CLI `--profile`, `--out` | existing profile loader and resolved output containment | CPU command above | existing profile and path tests; no changed semantics | configurable |

Fit-report schema is a local acceptance contract, not evidence that a fit has actually been performed. No numeric cutoff was used in the CPU run; the repository has no fitted report for this key.

### Fix-round completion and handoff

- **Work completed:** changed `language.py`, `language_cli.py`, and `test_a5_language.py`; regenerated `runs/a5/2026-12-06/report.md` and `languages.parquet`. F1-F3 are implemented; the class sweep and audit are above.
- **Result and evidence:** unit selection via `test_slot.py -- python -B -m pytest -q -p no:cacheprovider --basetemp <worktree>/.tmp/A5/fix-suite tests/embedding_eval/test_a5_language.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_validation.py tests/profile/test_config_key_effect.py tests/profile/test_examples_and_modes.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py`: 783 passed, 2 failed in 1509.00s (`.tmp/A5/fix-suite.log`). Three scratch changed-line mutants detected: `test_slot.py -- python -B -m pytest -q -p no:cacheprovider --basetemp <worktree>/.tmp/A5/fix-mutants .tmp/A5/fix_mutations.py`, 3 passed in 1.83s. CPU live: 47 covered, 0 uncovered. Ruff and sequential mypy results above; no GPU, web, paid calls or installs. `test_evidence_hash_scopes` and `test_json_depth`: not_run, files absent.
- **Problems and limits:** two additional digest-pin tests fail: `test_legacy_precision_fit_bytes_are_pinned` (fit and overlay digests differ; calibrator matches) and `test_probe_on_profile_identity_is_pinned` (profile and stage-input digest mismatch). The cause was not isolated, and changing pins without establishing the expected identity would conceal evidence; the named selection is not green. CLI path override is demonstrated by the CPU run but lacks a dedicated automated positive override test, so that audit row is incomplete.
- **Current status:** BLOCKED on the two digest-pin failures and incomplete positive CLI path audit coverage.
- **What was already done:** three requested fixes, CPU replay, class sweep, static checks and three scratch mutants; all started processes exited; no commit. `.tmp/A5` retained for PM.
- **What the next agent must do:** establish why the probe fit/profile/stage digests changed, resolve the two failures without rewriting historical evidence blindly, add automated positive key/arm path coverage, and rerun the affected checks; review the fix delta.
- **What must not be repeated:** do not rerun the passed 783 cases merely to erase the two failures; do not treat the two digest failures or the current audit as passing; do not invent a fitted threshold.

## Step 0 (approved by the user)

- **Unknowns and failure modes:** fastText wheel availability, installed API and model provenance must be verified; the pinned key and arms must align; small language groups have wide intervals; the canonical environment and model directory are outside this session's writable roots.
- **Questions:** None pending about product semantics. Proposed resolution of the environment restriction: the PM installs the authorized wheel and verified model in the canonical project environment, or supplies an authorized workspace with access.
- **Plan:** (1) Research A4, model provenance and the installed fastText API; (2) implement profile-validated language labelling and grouped A4 metrics; (3) run the pinned CPU evaluation and write its report; (4) run requested tests, mutation checks and configuration audit. Finish when all brief checks pass and the report contains language counts and per-model dev/test intervals.

## Task brief

- **Task name:** A5 per-language A4 metrics (R-006, R-007, R-008, R-011; decisions 724 and 650).
- **Responsible role:** implementer.
- **Task difficulty and assigned model:** feature; host/model not explicitly specified.
- **Reasoning effort and reason:** not explicitly specified.
- **Preloaded skills:** configuration audit and handoff report.
- **Current status:** BLOCKED before implementation.
- **What was already done:** user approved Step 0 and implementation; A4 comparison and model storage examined.
- **Expected output:** language labels and probabilities in Parquet, language counts and per-language keyword@1/@5 dev/test group-bootstrap metrics for three pinned arms, tests, note and CPU report.
- **Constraints and security cautions:** CPU only; no calls other than the authorized pinned model download and package install; project environment only; no secrets; no commit.
- **What must not be repeated:** no unverified claims, GPU jobs, or pipeline language rules.
- **Ignored evidence paths:** canonical pinned key, profile and A4 arms named in the brief; requested output `runs/a5/`.

### Research required before code

- Verify installed fastText version, `load_model` and `predict` return types, newline handling, k and threshold in installed source or a probe.
- Read A4 compare/export, A4 task, and model storage; verify model source, licence, size and SHA-256 from primary evidence.

### Configuration impact

- QA continuation: `PROFILE_SPEC.embedding.bakeoff.language.labels` accepts `model` or an explicit distinct list; `min_probability` accepts null or a fitted numeric probability, with `probability_evidence` required as a profile key and nonempty for numeric values. The example uses `model`, null and null; the CPU overlay pins artifact path, size and digest. Model labels come from the verified loaded artifact. Existing A4 settings, paths and CPU lifecycle stay as recorded below. No new external service or device setting.
- Continuation: evaluation-only settings need a validated language model path, expected byte length and SHA-256, allowed label set and minimum probability. The A4 `BakeoffSettings` already supplies scenario, top-k values, group-bootstrap resamples and seed, interval confidence and split selection. The canonical model and pinned inputs are read only; report and scratch are worktree-local. CPU only, single in-process model load; no provider, network, GPU, retries, deadline, worker pool or persistent service is involved. The model path must resolve beneath the canonical project root, and output beneath this worktree.
- Planned schema: `PROFILE_SPEC.embedding.bakeoff.language` contains `model_path`, `model_size`, `model_sha256`, `labels`, `min_probability`; the `LanguageSettings` consumer validates all fields, rejects unresolved `fit_from_gt` and checks resolved model containment and identity at load. `configs/curation.example.yaml` declares the block; the dev profile inherits it and the pinned live overlay must supply fitted labels and confidence. These evaluation-only settings belong to the existing FIT read scope, and move the full profile hash. A4 paths and output are CLI inputs, with containment checked. Existing A4 values retain their established validation. The confidence threshold and permitted label set are not specified in the brief or decision 650; do not invent them under R-004.
- Intended new evaluation-only profile values: language label set and minimum confidence; model artifact location and verified identity; schema class and exact paths remain to be determined from profile research. Refuse missing/fit sentinels and invalid values; add example profile, override and refusal tests.
- Existing A4 profile supplies scenario, bootstrap resamples, seed, confidence, k values, and arm and key paths. CPU operation; no provider, GPU, timeout, retry, concurrency, batch, or persistent service changes are planned. Output and scratch paths must remain under the authorized project workspace.
- This inventory is preliminary, not a completed gate: schema and profile changes cannot be determined safely until required research is complete. No runtime edits made.

## Steps

- QA continuation: PM decision pending user review: `labels: model` uses all artifact labels; null confidence means no cutoff, numeric values require evidence. CPU run wrote `runs/a5/2026-12-06/{languages.parquet,report.md}` in this worktree. Probe on 47 keywords found 3 raw scores above one (maximum 1.000068187713623); retained verbatim and documented in N234.
- The report records 47 unique keywords: 42 predicted `vi` and one each `ca`, `en`, `no`, `pt`, `tr`; 12 fall below the overall lower quartile. Full mypy win32 and linux: 817 source files passed each; schema check passed; `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `1073 files already formatted`. Config, digest, importer and targeted mutant jobs are running; current profile hashes require updating after the changed example values.
- QA checks: `test_config_key_effect.py` 28 passed; language-filtered profile validation 12 passed, 622 deselected; final language test selection initially 14 passed (later evidence-path test added). Three changed-line scratch mutants killed with baseline passing. Broad selection: 965 passed, 1 skipped, 8 failed in 1279.52s: six stale profile hashes, one production fixture carrying an unfitted numeric language cutoff (pins and fixture corrected; rerun pending), and `test_timeout_owns_lock_and_tree_and_restart` did not create its marker within 7 seconds and emitted a WinError 32 cleanup warning. The latter is an unrelated accepted limit under decision 613, not retried. `test_evidence_hash_scopes.py` and `test_json_depth.py` do not exist.
- Continuation implementation: added evaluation-only language settings and schema, label parser, verified artifact loader, A4 grouped language metrics and CLI; added provenance note and tests. Profile leaves a fitted confidence and label list unresolved. Next: finish checks and obtain these run inputs.
- Checks so far: initial embedding-eval run 222 passed, 1 skipped (subsequent edits make it preliminary); targeted Ruff and schema export check passed; full Windows mypy passed 817 source files. Full Linux mypy and embedding/profile test selection are in progress.
- Full Linux mypy also passed 817 source files before later test-fixture edits. A proposed inline model probe was refused by the PreToolUse hook (`inline_interp`); it was not retried. The PM's earlier model probe remains supplied evidence.
- Added explicit zero-unit split reporting and a synthetic group-bootstrap check; final full mypy passes both platforms (817 source files each), and `ruff check src tests` / `ruff format --check src tests` report `All checks passed!` / `1073 files already formatted`. Broader tests and three scratch mutation probes are still queued or running.
- Three scratch mutation probes through the test limiter: baseline exit 0, label membership / confidence comparison / model digest each exit 1 as expected. These use small dedicated scratch assertions, not the entire project test suite.
- The combined embedding-eval, profile key-effect and schema selection reported `860 passed, 1 skipped in 929.12s`; edits occurred while it was running, so this is preliminary rather than evidence on the final bytes. The second selection remains running.
- Remaining run inputs: a fitted `min_probability` and the permitted label set are not specified by the brief or decision 650. R-004 prohibits inventing a cutoff; until supplied, no real evaluation or low-confidence share can be reported. The output is not yet accepted, and the configuration audit remains incomplete.
- The final validation selection reported 749 passed and 6 failed in 1839.70s; all six failures were stale shipped-profile hashes after adding the example settings. Updated the four measured current pins and excluded the A5 block from the historical pin reconstruction; targeted rerun pending.
- Continuation 2026-12-06, QA feedback: the PM supplied `.tmp/lid176-source.md`, a saved quotation of the primary model page, which states CC BY-SA 3.0 and 176 languages. The former licence blocker is cleared; documenting this evidence.
- Continuation 2026-12-06: the canonical model now exists; its size is 131266198 bytes and `Get-FileHash -Algorithm SHA256` returned `7E69EC5451BC261CC7844E49E4792A85D7F09C06789EC800FC4A44AEC362764E`. The installed wheel metadata identifies `fasttext-wheel` 0.9.2, and its Python source confirms low-level probability/label pairs and `np.array(probs, copy=False)` in the high-level wrapper.
- Remaining before runtime code: obtain the model licence from an accessible primary source (the wheel's MIT licence is for the package, not evidence for the model). This continuation prohibits web calls; the model directory contains only the binary. Complete the configuration impact and the other research rows before implementation.

- Step 1: read A4 compare/export and model storage; confirmed canonical pinned inputs exist and fastText package/model directories are absent.
- Step 1 next: obtain access to the authorized environment and verify primary model metadata and the installed package API before implementation.

## Completion report

- **Work completed:** task record and preliminary research only; no runtime changes.
- **Result and evidence:** `Test-Path` found the canonical interpreter and pinned inputs; directory listings found no `fasttext*` package or model in the stated canonical locations. `compare.py` exposes keyword outcome arrays and grouped bootstrap intervals; `docs/model-storage.md` requires pinned source, size and SHA-256 verification.
- **Important changes and reasons:** none; the task file records the blocker.
- **Problems, risks and remaining work:** canonical `.venv` and `models/` are outside writable roots, and the brief explicitly says to report permission denials without retrying or rewording. The required installed-version research gate prevents runtime code before the package is available. No language metrics or model metadata have been verified.
- **Tests, lint, mypy, mutation, CPU live run:** `not_run`; no implementation and no fastText installation or model. Git status initially showed a pre-existing inaccessible `.secrets/README.md` deletion; it was not touched.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| A4 calculation | `src/curation/embedding_eval/compare.py`, current worktree | raw | Keyword hit arrays and group-bootstrap intervals are available. | source-verified |
| Model acquisition | `docs/model-storage.md`, current worktree | raw | Pinned source, file size and SHA-256 are required before installation. | documented |
| Installed fastText API and model identity | unavailable | not read | Required package and model were not found. | experiment (directory listing) |

### Configuration audit

QA continuation audit (PM decision pending user review; test results recorded in the final check log):

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal | Class |
|---|---|---|---|---|---|
| Artifact location | `embedding.bakeoff.language.model_path` | consumer requires a path resolved inside root | `pin_required`; run overlay names local file | `test_settings_identity_and_labelled_fasttext_double`, `test_model_path_outside_root_is_refused`, `test_every_language_setting_is_required` | configurable |
| Artifact identity | `embedding.bakeoff.language.model_size`, `model_sha256` | positive size, lowercase digest, exact file verification | `pin_required`; run overlay pins both | `test_settings_identity_and_labelled_fasttext_double`, `test_every_language_setting_is_required` | configurable / artifact-bound |
| Allowed languages | `embedding.bakeoff.language.labels` | explicit `model` or nonempty distinct list; model labels verified on load | `model` | `test_model_labels_and_no_cutoff_are_explicit`, `test_label_refuses_missing_prefix_and_unconfigured_language`, `test_every_language_setting_is_required` | configurable; prefix protocol-bound |
| Minimum and evidence | `embedding.bakeoff.language.min_probability`, `probability_evidence` | null or probability; numeric requires evidence file in project; absent or sentinel refused | both null | `test_model_labels_and_no_cutoff_are_explicit`, `test_numeric_evidence_must_be_an_existing_file_inside_root`, `test_settings_identity_and_labelled_fasttext_double`, `test_every_language_setting_is_required` | configurable |
| Scenario, k, bootstrap, seed, confidence | existing A4 `embedding.bakeoff.*`, `ground_truth.intervals.*` | existing `BakeoffSettings` | pinned A4 profile | `test_the_settings_expose_every_value_and_accept_non_default_ones`, `test_an_invalid_value_is_refused_naming_its_key` | configurable |
| top-1 predictor arguments and quartiles | fastText single-line protocol and requested reporting | raw output finite and nonnegative; empirical values above one retained | not applicable | `test_settings_identity_and_labelled_fasttext_double`, `test_no_cutoff_keeps_raw_model_score_above_one` | protocol-bound |

Continuation, work in progress (not a completed audit):

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Model path | `embedding.bakeoff.language.model_path` | nonempty, resolved inside project | `configs/curation.example.yaml`: `pin_required` | profile override/refusal added; consumer coverage incomplete | configurable |
| File size | `embedding.bakeoff.language.model_size` | positive integer and exact file size | `pin_required` | profile override/refusal added; consumer coverage incomplete | configurable |
| File digest | `embedding.bakeoff.language.model_sha256` | lowercase SHA-256 and exact file digest | `pin_required` | profile override/refusal and double mismatch test added; not yet fully verified | configurable |
| Language labels | `embedding.bakeoff.language.labels` | distinct nonempty configured labels, model result must belong | `[pin_required]` | profile override/refusal and parser property test added; not yet fully verified | configurable; `__label__` is protocol-bound |
| Low-confidence minimum | `embedding.bakeoff.language.min_probability` | finite probability; unresolved sentinel refused by consumer | `fit_from_gt` | profile override/refusal and double threshold test added; not yet fully verified | configurable |
| Scenario, k, bootstrap and confidence | existing `embedding.bakeoff` and `ground_truth.intervals` | existing `BakeoffSettings` | inherited A4 profile | existing A4 tests; per-language integration needs final verification | configurable |
| Prediction request format | fastText single-line top-label protocol | append newline, one result, zero model-side filter, strict Unicode | installed source | double exercises request; live evaluation not run | protocol-bound |

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime values changed | n/a | n/a | n/a | n/a | n/a |

## Handoff

- **Current status:** BLOCKED before runtime changes.
- **What was already done:** approved plan recorded; A4 comparison and acquisition rules inspected.
- **What the next agent must do:** make the authorized canonical environment and verified model available; finish primary-source and installed-API research; complete configuration impact, implementation, tests and report.
- **What must not be repeated:** do not treat this task as completed or report unmeasured language metrics; do not access secrets or write outside authorized roots.

### Continuation handoff (2026-12-06)

- **Current status:** BLOCKED on the required primary-source model licence; the earlier missing-install blocker is cleared.
- **What was already done:** verified the model's size and SHA-256 locally; inspected fastText 0.9.2 `FastText.py` (`load_model`, `predict`, newline check, low-level call and tuple unpacking), A4 `compare.py`, `snapshot.py`, `export.py`, `stats.py`, A4 task and model storage rules. The PM's low-level live probe is supplied evidence, not independently rerun.
- **What the next agent must do:** obtain the primary model licence evidence without violating the no-web restriction, complete research evidence and configuration impact, implement, test and run A5. No language table or report exists yet.
- **What must not be repeated:** do not mistake wheel metadata's MIT licence for the model licence; do not claim the package probe or the language evaluation was run here.
- **Checks:** model hash and size verified; tests, lint, typing, mutation and CPU evaluation `not_run` (no implementation). No background processes started; no commit.

## Delta QA worker completion

- [x] Changes: A5 coverage uses validated scored pairs. The cutoff schema and required nullable evidence audit match decision 735. Changes are uncommitted.
- [x] Checks: The regression failed before the fix, then all 25 A5 tests and 1,419 profile-selection tests passed. Three mutants were killed. Schema export, Ruff and mypy on win32 and linux passed.
- [x] Cleanup: All round commands exited. The round-owned scratch directory was deleted and its absence verified.
- [x] Remaining: PM delta review. The two absent test files and live evaluation are recorded as `not_run` in the delta QA handoff.

### Current continuation handoff

- **QA continuation status (supersedes older handoff below):** CPU report and table exist; targeted A5/profile rerun passed 58. Broad tests remain red on the unrelated materialization timeout and cleanup warning. No-cutoff/model-label choice is a PM decision pending user review; raw model scores above one are disclosed in N234 and the report.
- **What the next agent must do:** investigate the timed-out materialization test and its unrecorded descendants/locked scratch, then complete acceptance review; preserve the PM-directed `.tmp/A5` tree. Do not rerun the timed-out test merely to erase the failure.
- **Current status:** BLOCKED for live run; implementation and audit are incomplete.
- **What was already done:** PM-saved primary model licence evidence recorded in N234; canonical artifact size and digest verified; implementation and synthetic tests described above; corrected hash pins passed their targeted rerun.
- **What the next agent must do:** obtain a fitted `min_probability` and its evidence, and determine the permitted model labels; finish per-setting override/refusal audit and verify final changes; use the pinned profile, key and three specified arms for the CPU run; write the requested Parquet and report.
- **What must not be repeated:** do not invent the confidence threshold or report predicted languages as gold; do not retry the denied process inspection or scratch cleanup; do not use the obsolete earlier licence blocker. No web, GPU, install, commit or secret access.
- **Open implementation limits:** label evaluation is currently sequential; the required dynamic concurrency policy has not been demonstrated. The CLI/live integration and fastText outputs are unverified against the actual pinned key. These are not accepted as complete.

### Continuation research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Model licence, language coverage, download | https://fasttext.cc/docs/en/language-identification.html | PM-saved primary-source quotations, `.tmp/lid176-source.md` | CC BY-SA 3.0; 176 languages; binary URL and documented size, N234 | documented (not independently fetched) |
| Model identity | canonical `models/fasttext-lid176/lid.176.bin` | file size and SHA-256 | 131266198 bytes, `7e69ec5451bc261cc7844e49e4792a85d7f09c06789ec800fc4a44aec362764e` | experiment |
| Installed API | `.venv/Lib/site-packages/fasttext/FastText.py`, fasttext-wheel 0.9.2 | raw source | `load_model` constructs a model; wrapper checks and appends newline, low-level output is unpacked into probabilities and labels; high-level conversion uses `copy=False` | source-verified |
| A4 metrics | `src/curation/embedding_eval/compare.py`, `snapshot.py`, `export.py`, `stats.py` | raw source | common image/keyword units, score arrays and split-group bootstrap define the comparison | source-verified |

---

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

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

## Worker completion

- [x] Changes: Fixed A5 reader ownership and the stale pilot expectation, added regressions, and recorded the six-key configuration audit. Changes remain uncommitted.
- [x] Checks: PM selection 2,915 passed, 3 skipped, 1 warning. Direct importers plus config sweep 248 passed. Ruff check and format, both mypy targets, and 3/3 mutants passed. Canonical-main pytest was waived and Git history established the stale pilot expectation.
- [x] Cleanup: All commands exited. Removed 1,357,829,998 bytes of task scratch and the empty test-owned directory, and verified both paths were absent.
- [x] Remaining: PM delta review and index resolution of `tests/pins/profile_hashes.json` and `tests/profile/test_t030p3_schedule_profile.py`. The `a5mg` launch registry has no task-file binding, so its Stop hook cannot read this checklist. The unrelated passing-test warning and excluded checks are recorded under Limits.
