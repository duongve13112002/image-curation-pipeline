# T-EMBDEFAULT

## Step 0 (approved by user)

- Unknowns: inherited fitted settings, profile hash pins and loader model binding may break; no model runs are authorized.
- Questions: none outstanding; decision 722 selects Clipstral and retains selectable alternatives.
- Plan: inspect profile rules and examples; switch defaults and preserve SigLIP-fitted selections; update tests, pins and relevant documentation; run the requested CPU checks. Finish when profiles and binding tests pass.

## Task brief

- **Task name:** T-EMBDEFAULT (R-004, R-006, R-030; decisions 306, 698, 722).
- **Responsible role:** assigned developer; model and effort not explicitly specified.
- **Preloaded skills:** config-audit, handoff-report.
- **Current status:** IMPLEMENTING.
- **What was already done:** Step 0 approved by user; A4 bake-off recorded in evidence/clipstral-bakeoff-2026-12-06/report.md.
- **Expected output:** Clipstral defaults, selectable SigLIP and Qwen, SigLIP fitted profiles preserved; requested profile and dependent tests pass.
- **Constraints and security cautions:** CPU only; no installs, network, models, GPU, secrets or commit.
- **What must not be repeated:** refitting thresholds is T-CLIPFIT.
- **Ignored evidence paths:** None required for this configuration change.

### Research required before code

Inspect main_text_pair and fitted_origin rules, Clipstral example, profile loading and pins in tests.

### Configuration impact

`curation.profile.model` validates `embedding.main_model.chosen`, `embedding.concept_queries`, `embedding.query_pooling`, `embedding.query_instruction`, `concepts.text_model`, and `concepts.query_text.lowercase`; `rules.py` validates model pairing and fitted origins. Sources are the base, dev and server examples, model-specific examples, and three fitted profiles. No provider, paths, devices, resources, concurrency, timeout or lifecycle values change.

Fix round 1: the production SigLIP parent declares these same six validated settings; the production fit overlay inherits them without writer-owned header sections. Qwen 8B explicitly retains its previous query forms and pooling. F1 and F2 are must-fix; F3 and F4 are explicitly requested review fixes. No runtime code or other deployment settings change.

## Steps

- Fix round 1: review found a fit-header refusal, stale parent expectations, changed Qwen query inheritance and two stale documentation statements. Next: fix together and verify.
- Fix round 1 implementation: moved production SigLIP keys into a parent, fixed both stale header expectations, pinned Qwen 8B query form, and corrected the two docs. Config sweep 19 passed and three scratch mutants were killed; fit and profile checks queued.
- Fix round 1 checks: full `tests/fit` passed 1655, skipped 1 after a shorter basetemp; profile, hash pins and `test_config_key_effect` passed 201; configs sweep passed 19; three mutants killed. The first fit run exposed a stale SigLIP provenance fixture; a second exceeded the Windows path limit (274/259 characters) and was rerun with `.tmp/e/b`.

- Research: profile rules bind text twins and fitted values to the embedding model. Next: update inherited selections and tests.
- Implemented defaults and SigLIP overlays; retained the explicit Clipstral example for callers and recorded decision 722 in comments. Next: verify profile hashes, regression and dependent tests.
- The first broad run exposed shared fixture pairing assumptions and was interrupted after that fixture was corrected; the focused run exposed stale profile pins, now updated. Historical hashes are preserved by restoring prior selections in the legacy comparison.

## Completion report

- **Work completed:** changed base/dev/server example selections, added SigLIP example, preserved fitted profile selections, corrected Qwen and default documentation, updated profile pins and test fixtures, added Clipstral fit-binding and profile selection tests. Kept the explicit Clipstral example for existing callers.
- **Result and evidence:** unit: dependent set (test_slot, pytest `tests/fit/test_fit_profile.py tests/fit/test_fit_run.py tests/fit/test_devprov_profile.py tests/fit/test_fit_merge.py tests/fit/test_external_cut.py tests/fit/test_fit_cv_evidence.py tests/embedding_eval/test_a4_compare.py tests/gpu_pass/test_t030p3_late_plan.py tests/gpu_pass/test_t030p3_partition.py tests/ground_truth/test_gt_profile.py tests/router/test_s6_settings.py tests/concepts/test_a4_s3_pair.py tests/concepts/test_s3_settings.py -q -n 2 --basetemp .tmp/T-EMBDEFAULT/q1`): 391 passed, 1 skipped. Full `tests/profile -q -n 2 --basetemp .tmp/T-EMBDEFAULT/q2`: 2630 passed, 2 skipped, 1 failed (old parent string in `test_e2elarge_profiles.py`); fixture corrected, targeted test rerun: 1 passed. Scratch mutants (test_slot, `.tmp/T-EMBDEFAULT/test_mutations.py -q --basetemp .tmp/T-EMBDEFAULT/q3`): 4 killed, 0 survived (dev fitted parent, server fitted pin, production fitted pin, base text twin). Earlier focused profile/binding: 52 passed; selection/digest pins: 26 passed. Ruff check: `All checks passed!`; format: `7 files already formatted`; mypy win32 and linux: `Success: no issues found in 7 source files`. Every pytest used project Python, test_slot, no cacheprovider and absolute task-local basetemp.
- **Important changes and reasons:** dev fitted extends the SigLIP example so the fit writer owns its generated sections unchanged; server fitted profiles pin the old selection and query form.
- **Problems, risks and remaining work:** The full profile result includes one fixture failure on pre-fix bytes; the affected test passed after the fix and the full suite was not repeated. T-CLIPFIT must refit on Clipstral. Task scratch contains test-created links and was not deleted. No GPU, model, network, downloads, paid calls or installs (not_run: unauthorized).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Pair and fit binding | src/curation/profile/rules.py, enums.py | raw | main_text_pair checks adapters; fitted_origin checks embedding-bound values | source-verified |
| Clipstral settings | configs/curation.dev.clipstral.example.yaml | raw | name_and_description, max, null instruction, cased text | source-verified |
| Fitted overlay writer | src/curation/fit/overlay.py and configs/curation.dev.fitted.yaml | raw | generated sections cannot be duplicated in header; extend the SigLIP example | source-verified |
| Production writer and Qwen inheritance | src/curation/fit/overlay.py; configs/curation.production.fitted.example.yaml; configs/curation.server.qwen8b.example.yaml; .tmp/T-EMBDEFAULT-review-embrv.md | raw | production header must avoid fit-written sections; Qwen retains its previous forms and pooling | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Main model | embedding.main_model.chosen | model registry and fitted_origin rules | dev, server, SigLIP, Qwen and fitted profiles | test_example_embedding_selections; test_clipstral_refuses_siglip_fitted_values | configurable |
| Text twin | concepts.text_model | main_text_pair and registry validation | base, SigLIP, Qwen and fitted profiles | test_example_embedding_selections; test_a_switch_that_forgets_the_text_side_is_refused_at_load | configurable |
| Query forms | embedding.concept_queries | profile schema | base; production SigLIP parent; Qwen 8B | test_the_server_profile_adds_the_entries_and_switches_the_four_keys; test_every_required_key_is_refused_when_missing | configurable |
| Query pooling | embedding.query_pooling | profile schema enum | base; production SigLIP parent; Qwen 8B | test_the_server_profile_adds_the_entries_and_switches_the_four_keys; test_an_invalid_value_is_refused_naming_the_key | configurable |
| Query instruction | embedding.query_instruction | profile schema and model rules | base and examples | test_a_set_instruction_replaces_the_text_prompt_and_changes_the_hashed_view; test_an_invalid_instruction_is_refused_with_its_key | configurable |
| Query case | concepts.query_text.lowercase | profile schema boolean | base; SigLIP overlay | test_nested_non_default_values_reach_their_groups; test_a_bad_value_is_refused_with_its_dotted_key | configurable |

## Handoff

- **Fix round 1 evidence:** `test_slot.py -- python -m pytest -p no:cacheprovider tests/fit -q -x -n 2 --basetemp <worktree>/.tmp/e/b`: 1655 passed, 1 skipped. Profile Qwen/selection/schedule/config-key-effect/identity/examples and probe-pin tests: 201 passed; tracked curation config sweep: 19 passed; scratch mutants: 3 killed, 0 survived (production SigLIP model, Qwen query forms, Qwen pooling). Ruff `All checks passed!`; format `4 files already formatted`; mypy win32 and linux each `Success: no issues found in 4 source files`; `git diff --check` passed. `test_evidence_hash_scopes` and `test_json_depth` not_run: files do not exist. Tests used project venv, test_slot, task-local TEMP/TMP and absolute basetemp. GPU, model, network and paid calls not_run: out of scope.
- **Fix round 1 limits:** full fit run initially failed on a SigLIP-generated probe overlay reloaded under Clipstral; fixture fixed. The next run failed at Windows path length 274 > 259 before assertions; the final run with a shorter basetemp passed. Scratch cleanup belongs to the PM per brief. No commit.

- **Current status:** REVIEWING; requested tests completed, one fixture fixed and targeted retest passed.
- **What was already done:** defaults and fitted-profile selection updated; dependent tests, targeted fixture retest, static checks and four mutants passed.
- **What the next agent must do:** review the change and the full-suite failure plus fix; safely purge task scratch without following links; refit on Clipstral in T-CLIPFIT.
- **What must not be repeated:** do not refit or run a model as part of this task; do not re-pin historical hashes.

## Worker completion

- [x] Changes: fixed all four round-one review findings, including production SigLIP parent, fit fixtures, Qwen query settings and documentation.
- [x] Checks: fit 1655 passed, 1 skipped; profile and pins 201 passed; config sweep 19 passed; 3 mutants killed; ruff and both mypy targets clean.
- [x] Cleanup: no test command remains running; scratch cleanup is assigned to the PM by the brief.
- [x] Remaining: review fix round 1 and refit Clipstral in T-CLIPFIT. No commit was made.
