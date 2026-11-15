# T-NOISE-CODE: concept labels from agent verdicts for the router concept head

Kind: feature. R-IDs: R-004, R-007, R-034, R-001. Implementation command: decision 204 (2026-11-15, the user's `BẮT ĐẦU IMPLEMENTATION T-NOISE`). Verdict rule: decision 205. Design and file:line facts: `tasks/active/T-NOISE-router-label-check.md`, Step 0 answer (3), items (a) to (d), and its pre-mortem.

## Worker log

## Step 0 (2026-11-15; R-004, R-007, R-034, R-001)

**Goal and done check:** implement the sealed cross-pair path in the brief; a synthetic end-to-end test demonstrates both-judge concept resolution, negative flips and exclusions on every dev/test replay, while the default fit output and digest remain byte-identical. This turn writes the plan only and stops for PM approval. No live judging, GPU, provider, data changes or Git writes.

### Unknowns and failure modes

- The exact enumerated Parquet table contract and how image identities are validated against the build must be established before implementation; reject malformed, duplicate, conflicting, stale or unmatched pair identities rather than guess. `concept_key_of` includes keyword order, keyword index and occurrence (`pairs.py:215-222`), not just a folder name; equal-keyword occurrences remain distinct. Cross-source content identity and shared keywords need explicit tests.
- Sheet questions can collapse duplicate keywords or concepts; the sealed mapping must preserve each pair and keyword position, and bind the pair membership as well as the actual sheet and ordered questions. Fail closed on substitution, missing seals, incomplete answers and incompatible run types; retain the existing keyword batch contract unchanged.
- A missing map key must mean unjudged construction negative remains unchanged; a present key with `None` must mean exclusion. Own gold positives and existing partial/unknown rows must remain untouched. Record exclusions by reason and both unique pairs and replay rows without conflating them.
- Controls and score selection belong to the separate enumeration/run task; this feature consumes its supplied table. The note's controls are a PM decision pending user review, not an approved user threshold. No sampling control is introduced unless the export actually needs one; use the profile seed for any ordering/sampling.
- Before code, read the complete cited paths and callers, table contract, profile and test fixtures, verify external APIs against installed sources, and record research evidence. The scoped source inspection so far confirms the facts below; it is not a complete API review.

### Questions (ranked; recommendations)

1. **Pair-table contract and transport:** recommend a strictly validated Parquet input with explicit content/source identity, `concept_key` and ordered keywords, validating key consistency and membership against the active build; settle exact columns against the enumerator before code, without inventing its existing schema.
2. **Repeated keywords/shared questions:** recommend preserve positional membership in the sealed pair mapping even when a sheet asks identical text once; reject ambiguous or conflicting mappings. Confirm feasibility against the current judge answer schema before implementation.
3. **Controls:** recommend the separate run supplies already-selected control pairs; the code does not invent a sample size or change own-folder gold. If selection is required here, introduce validated profile keys with examples, override and refusal tests.

### Design and source evidence

- `keyword_review.py:39-45,164-187,230-279` defines the existing batch and selects own-folder multi-keyword gold; `keyword_judge.py:134,245-265,340-353` binds ordered questions and sheet, and `keyword_agent_labels.py:173-194,272-331` checks sheet and seal. Add a distinct pair batch/file and domain-separated binding, plus pair export, judge/import/read and CLI wiring in the ground-truth modules and CLI entry point; reuse the v1 prompt and preserve existing keyword artifacts. Validate table and batch fully before publication; handle partial writes with existing storage ownership conventions.
- `keyword_agent_labels.py:161-170` resolves individual keywords, and `:433-458` enforces persisted judge-family provenance. Add a concept resolver requiring both judges for every keyword: all visible = True, all not-visible = False, otherwise None with reason (`not_judged`, `unsure`, `judges_disagree`, or mixed). Preserve identity and provenance through import and apply the same R-007 refusal to accepted and excluded evidence.
- `pairs.py:66-73,225-236,262-279` derives concept labels without concept verdicts; `concept_key_of` includes occurrence. Add an optional map keyed by `(content_id, concept_key)` only for construction negatives, distinguishing missing from excluded, before emitting each replay row. Existing keyword join at `pairs.py:178-181` validates own gold and is not suitable for cross pairs. `cal_inputs.py:181-228` currently joins keyword labels only; add concept loading and counters independently for both splits. `cv.py:105-176` consumes pair rows, so test both split and folds replay behavior.
- `fit/__main__.py:75`, `run.py:274-309`, `run.py:170-177` and `evidence.py:171` show optional keyword CLI, loading, digest and report integration. Add `--concept-labels RUN`, router-only refusal, guarded loading, provenance and digest binding only when supplied. No new key or changed serialization on the absent path. Verify exact output bytes as well as hashes, including resume.

### Configuration impact

| Value or behavior | Schema / source and action | Validation and planned evidence |
|---|---|---|
| Concept labels run ID and pair-table path | CLI runtime inputs, like existing keyword run; storage/project containment rules | Validate run ID, path, table and build association; refusal and non-default input tests. No implicit join. |
| Judge count, judge families, batch size, prompt, seed | Existing `review` / `ground_truth` profile schema (`src/curation/profile/model.py`), example profile and overlays; use existing values | Require at least two distinct eligible judges and persisted family guard; use `ground_truth.seed`; verify actual settings and refusal/override tests before code. Prompt v1 unchanged. |
| Pair sample/control sizes or question cap | No new selection planned; if implementation needs a user choice, add a required validated profile field to schema, example profiles/overlays and schema export | Non-default effect and missing/invalid refusal tests; no source default. |
| Mixed resolution | Decision 205, fixed protocol rule, not an operational profile choice | Test all outcomes and precedence; classify protocol-bound. |
| Model/provider, device, hardware, inference settings, timeouts, lifecycle, cache and resource budgets | No changes planned; existing judge settings apply when a later authorized run invokes them | No live invocation in this task; inspect changed paths for accidental new defaults. |
| Evidence/report locations | Existing profile and storage validation; provenance added only when labels are requested | Test override/refusal of affected paths and digest scope; no new location default. |

### Pre-mortem for new code

1. Export fails after writing a sheet but before its table: a retry may mistake partial output for a sealed batch. Test interrupted publication and retry/refusal using owned scratch artifacts.
2. A table or answer is swapped between pair runs with identical visible keywords: bind run, schema, ordered pair membership, sheet and questions; test cross-run and membership tampering and missing seal.
3. Deduplication merges two occurrence keys or loses a shared keyword; property-test key round trips, ordering, duplicates and replay invariance; reject inconsistent table rows.
4. `None` is confused with absent key or a gold positive is flipped: test each case on dev/test and repeated scenarios, with explicit unique and row counts.
5. Provenance omitted from the router input digest causes stale resume or changes unrelated jobs: test changed run/digest recomputes router, unrelated scopes stay stable, and omitted argument preserves default bytes.
6. A missing judge, malformed output or same-family judge is mistaken for a valid consensus: fail closed or exclude with the specified reason, with import and family-guard tests.

### Plan and finish checks

1. **In progress:** complete primary-source and caller review before code, verify enumerator contract and installed APIs, and record research evidence; resolve outstanding contract questions with PM if not determinable.
2. Implement separate sealed pair export/import and resolver, then optional fit join, evidence and digest; leave old batch schema and filename untouched. Add only required validated configuration, example profiles and documentation.
3. Run the brief's ground-truth, fit and profile suites, changed-module importers, CI-profile Hypothesis properties, and 3–10 targeted scratch-copy mutants through this worktree's test slot. Extend `tests/fit/test_fit_keyword_labels.py::test_the_router_job_digest_binds_the_keyword_labels_so_another_run_recomputes` for evidence hash scope and `tests/fit/test_fit_cv_evidence.py::test_the_record_stays_shallow_small_and_survives_the_resume_round_trip` for JSON depth; retain `tests/fit/test_fit_cv.py::test_a_default_run_keeps_its_stage_hash_view_and_digest_rows` and add byte pins. Record exact tests and mutants.
4. Complete row-by-row Configuration audit, research evidence and handoff; inspect diff and report failures and `not_run`. Finish only when the synthetic end-to-end, all required tests, default byte pins and audit pass. PM approval is required before implementation under the task brief and template Step 0.

### Status

Step 0 prepared; runtime code, tests, mutants, lint and live runs **not_run** (planning-only turn). No data or Git writes. Next: PM reads and approves this plan. Noticed, not done: the separate label-noise enumeration and control selection.

## Worker completion

- [x] **Changes:** Fix round 2 resolves mypy errors by annotating Arrow rows and separating tuple, path, keyword-list and sheet variables; no intended behavior change.
- [x] **Checks:** `mypy src`: `Success: no issues found in 277 source files`; six specified test files: 100 passed; ruff `All checks passed!` and `2 files already formatted`.
- [x] **Cleanup:** Scratch copies and pytest basetemp remain; prior recursive cleanup was blocked by policy and PM owns cleanup. No live judge or GPU started.
- [x] **Remaining:** Independently verify guard-removal coverage beyond the two tested mutants, perform delta re-review and PM rerun of larger sets outside sandbox; cross-platform byte stability and full CLI-to-storage fit remain unverified.

## Build progress (2026-11-15)

- Step 1: PM approved Step 0 and specified a versioned pair table, blind seeded controls and candidate-only fit join. Source inspection confirms `keyword_judge.py:154-184` indexes each answer by sheet and keyword position; `:292-310` exposes only sheet index and keywords in the prompt.
- Step 1: `questions_of` binds image identity and ordered keywords (`keyword_judge.py:134-138`) but not concept membership; the new protocol must bind that membership separately. Complete the remaining source/API and active-build contract research before runtime edits.

### Research evidence (partial; source-verified)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Answer identity and blind prompt | `src/curation/ground_truth/keyword_judge.py:134-138,154-184,292-310` (worktree source) | Raw excerpts | Answers refer to sheet and keyword positions; prompt body omits role, split and folder; existing binding omits pair membership. | source-verified |
| Gold and construction labels | `src/curation/fit/pairs.py:56-73,82-123,215-222,254-264` (worktree source) | Raw excerpts | Truth joins by decoded content; construction negatives are false; concept keys include ordered words and occurrence. | source-verified |
| Current fit integration | `src/curation/fit/cal_inputs.py:144-228` (worktree source) | Raw | Keyword labels alone are family-guarded and joined per scenario; concept labels need a separate join. | source-verified |

Build incomplete: no runtime changes, tests, mutants, lint or full audit performed. The answer schema file name initially guessed during research was absent; locate the actual schema before continuing. No process or scratch artifact was created.

- Step 1: located `contracts/schemas/keyword_visibility_answer.v0.schema.json`; answer positions match the runner. Pair membership must be included in the separately bound questions without exposing it in the prompt.
- Step 2: added optional construction-negative map to `router_pairs`; six synthetic replay/dev/test cases passed via `test_slot.py` (`tests/fit/test_noise_concept_pairs.py`). Export/import and fit CLI remain to implement.
- Step 2: added an initial versioned Arrow pair schema, writer, validation primitive and contract description; 13 synthetic tests passed through the slot before the resolver was added.
- Step 2: added the positional concept consensus primitive and property test; next wire active-build validation, blind export, seal, import and optional fit path, then run the expanded tests.
- Step 2: added seeded grouping with positional membership for shared/repeated keyword text. Focused unit/property tests now report 16 passed; no end-to-end path exists yet.
- Step 2: active-build-backed validation, seal/import and CLI are still unfinished. The table validator currently accepts an externally constructed active mapping, not evidence of a current build.
- Step 2: added active scenario/S0/S3 validation and a separate concept batch, blind sheet writer and domain-separated runner binding; these additions are not yet tested or wired to CLI.
- Step 2: existing keyword verdict filename is now produced by an overridable method with the same default; next implement sealed import and fit integration, then verify default bytes.
- Step 2 (continue 2): added draft pair import, pair CLI and fit provenance/digest wiring. These paths are incomplete and must not be used: fit does not yet revalidate pair identity against the active build, import does not fully validate positional membership, export refuses resume, and judge plan omits per-provider calls.
- Step 3: the initial focused check passed 45 tests (`test_noise_pair_contract.py`, `test_noise_concept_pairs.py`, `test_fit_cv.py`) before later edits. The combined `tests/ground_truth tests/fit tests/profile -n 2` run produced many failures and was interrupted at about 20%; files also changed during the run, so it is not valid evidence and failure causes were not captured.

### Continue 2 handoff (incomplete)

The task is not complete and the new production paths are drafts, not safe for a run. Besides the defects above, test the family guard on excluded-only evidence, missing judges, seal tampering, partial publication and all requested CLI paths; ensure exception handling and interruption teardown, exact table contract and default-output byte pins. Do not use the new `pair-*` commands or `--concept-labels` until these are corrected and reviewed. No mutants, complete audit or end-to-end test were run. The most recent ruff check found two import-order errors; they were edited, but not rerun. Earlier focused tests are stale after subsequent edits. No GPU, provider, judge, data or Git writes were performed. Pytest basetemp remains under `.tmp/T-NOISE-CODE/bt`.

- Continue 3 step 1: added fit-time active-build pair revalidation, positional membership validation and identical-batch export resume; focused tests: 46 passed.
- Continue 3 step 2: `pytest -x -q tests/ground_truth tests/fit tests/profile --basetemp .tmp/T-NOISE-CODE/bt -n 2` through the slot: 662 passed, 1 failed, stopped. Root cause of the reported failure `test_gt_materialise_manifests_writes_no_images`: Windows storage path length is 260 with reserve, above 259 (`storage/keys.py:187`), owing to this worktree/pytest fixture path; failure is in unchanged ground-truth storage code, not the concept path. No other failure class was reported before `-x` stopped.
- Continue 3 step 2: a serial run of the same sets passed the prior path-length failure and reached 45% without a reported failure, then produced no output for about 60 seconds and was interrupted; the test active at that point and hang cause are unknown. The slot process PID recorded in its lock (29896) is no longer present. No file changed during either test command.
- Continue 3 step 3: synthetic sealed export/import plus router relabel passed; a separate interrupted-second-batch test passed. These are labelled test doubles, not live judging; complete fit CLI and active-build end-to-end remain unverified.
- Continue 3 checks: ruff check returned `All checks passed!`; `ruff format --check` returned `13 files already formatted`. Formatting changed files after earlier tests; re-run affected tests before relying on them.
- Continue 3 step 3: the slot run of `tests/review/test_noise_pair_review.py tests/ground_truth/test_noise_pair_contract.py tests/fit/test_noise_concept_pairs.py tests/fit/test_fit_cv.py` passed 48 tests after formatting, before the later byte-pin/test additions. Baseline `HEAD:src/curation/fit/pairs.py` synthetic router row digest: `b3a02396af3beb91d8a1557dbe88ec1c8c2e48ed649f0c8db0ab8a2b6d491a76`; the new pin covers that pair serialization only, not every fit output.
- Continue 3 step 4: scratch mutants, each through the slot on `.tmp/T-NOISE-CODE/mutant-src`: invert visible result killed by `test_concept_consensus_requires_every_keyword_to_agree`; allow one judge killed by `test_missing_and_disagreeing_judges_are_excluded`; invert candidate-negative validation killed by `test_active_pair_and_writer`. Each command exited 1 with its named assertion/refusal; no seal or fit mutations run.
- Resume after host outage: baseline `HEAD` evidence writer with a real synthetic router fit produced seven pinned Markdown, JSON and Parquet hashes; `test_default_router_report_bytes_match_prechange_evidence` passed. This covers router report artifacts in this environment, not every fit mode or cross-platform serializer.
- Resume: two more scratch mutants killed through `test_slot.py`: remove membership from seal questions -> `test_binding_changes_when_hidden_membership_changes`; apply concept verdicts to positive instead of negative rows -> `test_concept_verdict_applies_to_replays_only_for_negatives`. Each pytest exited 1 for the named assertion.
- Resume: targeted `tests/fit/test_fit_keyword_labels.py tests/fit/test_fit_cv.py tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_concept_pairs.py tests/ground_truth/test_noise_pair_contract.py tests/review/test_noise_pair_review.py` through the slot: 86 passed in 9.70s. After CLI refusal handling changed, the two pair test modules: 15 passed in 1.40s. Latest ruff check: `All checks passed!`; latest format check: `16 files already formatted` before the final import reorder.
- Resume cleanup: `Remove-Item -LiteralPath .tmp/T-NOISE-CODE/mutant-src -Recurse -Force` was rejected `blocked by policy`; no retry or rewording. The checked resolved target was inside this worktree and no reparse point was found. Scratch remains.
- Resume profile check: `test_slot.py -- <main-checkout>/.venv/Scripts/python.exe -m pytest -q tests/profile/test_config_key_effect.py --basetemp <worktree>/.tmp/T-NOISE-CODE/bt` produced 12 passing dots, then no output for about 60 seconds; interrupted, no final count or active test identity captured. Slot PID 21112 no longer exists. Cause not established; do not count as passed or retry the hang away.
- QA feedback: `test_slot.py -- <main-checkout>/.venv/Scripts/python.exe -m pytest -q tests/ground_truth/test_noise_pair_contract.py tests/ground_truth/test_noise_cli_audit.py tests/review/test_noise_cli_settings.py tests/review/test_noise_pair_review.py tests/fit/test_noise_other_pins.py --basetemp <worktree>/.tmp/T-NOISE-CODE/bt`: 37 passed in 2.57s, with `HYPOTHESIS_PROFILE=ci`. After expanding CLI settings coverage, that changed file: 9 passed, then 10 passed; the last changed provider-override test: 1 passed in 1.24s. No larger suite or `test_config_key_effect.py` was rerun.
- QA feedback: `test_import_refuses_malformed_seal` rejects all five requested faults; `test_pair_runner_stops_owned_subprocess_on_interrupt` observed the owned dummy child reported gone. Remainder fit modes: `test_default_other_fit_report_matches_prechange_bytes` pins eight synthetic technical/health/dedup artifacts; `test_soft_and_vlm_fit_report_match_prechange_bytes` pins ten synthetic soft/VLM artifacts. Their baseline report writer is `HEAD:src/curation/fit/evidence.py`; `.tmp/T-NOISE-CODE/pin_other_fit.py` and `pin_soft_vlm.py` are local probes. Installed-environment evidence only; cross-platform byte equality and real-data fit output not_run.
- QA feedback: final `ruff check` on the five changed/new test files: `All checks passed!`; `ruff format --check` on those files: `5 files already formatted`. The PM will remove retained scratch; no attempt was made to delete it in this turn.

### Research evidence (resume)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Keyword answer and seal membership | `contracts/schemas/keyword_visibility_answer.v0.schema.json`; `src/curation/ground_truth/judgment_seal.py` | Raw | Answers use sheet and keyword indexes; binding covers supplied question structure, so pair membership is included in a separate domain. | source-verified |
| Active build identity | `src/curation/fit/inputs.py`, `src/curation/fit/cal_inputs.py`, `src/curation/fit/pairs.py` | Raw excerpts | S0 occurrence, S3 concept key and gold truth are required for pair validation; construction negatives are distinguished from gold positives. | source-verified |
| Arrow list/null semantics | `docs/note/N159-pyarrow-list-string-columns-in-parquet-and-arrow.md`; `contracts/README.md` | Existing documented note and contract | Explicit `list<string>` schema does not by itself prove non-null values; validator checks values. | documented |
| Default report baseline | `git show HEAD:src/curation/fit/evidence.py`; `.tmp/T-NOISE-CODE/pin_fit.py` | Raw and local synthetic probe | Seven report artifacts compared by SHA-256 under this installed environment; no cross-platform claim. | experiment |

### Configuration audit (QA feedback; R-007, R-004, R-001)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Literal class / status |
|---|---|---|---|---|---|
| Pair-table and scenario selection, run id | Runtime CLI `--pairs`, `--scenario`, `--run-id`; project path containment and pair validator | Table schema, identity, roles, duplicate checks | Contract paragraph in `contracts/README.md` | `test_pair_cli_passes_overrides_and_requires_each_argument`; `test_pair_cli_refuses_invalid_run_id`; `test_pair_cli_refuses_outside_pair_path_and_missing_scenario`; `test_invalid_pairs_are_refused` | configurable; tested |
| Concept label run | Runtime CLI `--concept-labels`; join only for router | Router flag refusal; active-build checks | CLI help | `test_concept_labels_requires_router_and_cli_passes_override`; `test_concept_join_refuses_stale_identity_and_same_family` | configurable; tested with labelled doubles |
| Ordering seed | `ground_truth.seed`, profile schema `profile/model.py` | Nonnegative integer | `configs/curation.example.yaml` | `test_seed_override_changes_pair_order`; `test_pair_export_uses_profile_overrides`; invalid seed in `test_shared_and_repeated_keywords_keep_pair_positions_without_order_leak` | configurable; tested |
| Sheet batch size/format | Existing `review.batch_size`, `review.contact_sheet.format`, `ReviewSettings` | Existing profile and settings validation | Example profile | `test_pair_export_uses_profile_overrides`; `test_pair_export_refuses_invalid_sheet_settings` | configurable; tested with labelled doubles |
| Judge count and families | `review.keyword_judge.min_judges`, `ground_truth.silver.families` | At least two independent families; same-family refusal | Existing example profile | `test_pair_judge_uses_provider_resource_overrides_and_refuses_invalid` uses two; `test_pair_judge_refuses_fewer_than_two_families`; `test_concept_join_refuses_stale_identity_and_same_family` | configurable; tested with labelled doubles |
| Paths, retries, budgets, timeout, concurrency and lifecycle | Existing review/storage settings and provider configuration | Existing validators; pair runner uses existing runner | Existing example profiles | `test_pair_judge_uses_provider_resource_overrides_and_refuses_invalid`; `test_pair_runner_stops_owned_subprocess_on_interrupt`; `test_pair_runner_joins_owned_worker_on_interrupt` | configurable; tested with labelled doubles and owned dummy process |
| Pair schema, roles, seal domain, answer values, mixed rule | `PAIR_VERSION`, `ROLES`, sealed question domain, decision 205 | Schema, membership and resolver | `contracts/README.md` | Pair contract/property tests; `test_import_refuses_malformed_seal` covers missing, truncated, wrong-run, wrong-membership and wrong-question seals | protocol-bound; tested |
| Model, provider, device, dtype and GPU | Existing profile values; no new choice | Existing validation | Existing profiles | No live run authorized or performed | configurable, unchanged |

## Completion report (incomplete)

**Work completed:** Draft pair-table validation and contract, sealed pair export/judge/import, optional fit join and evidence, with synthetic tests and byte pins. The implementation is connected but not accepted; see the resume audit and outstanding review above.

**Checks:** See the resume entries above for exact targeted sets, 86 and 15 passing tests, baseline pins, five killed mutants, lint, format and the incomplete larger suite. Full requested suites, independent review and live work remain not_run or incomplete.

### Configuration audit (incomplete; not acceptance evidence)

| Value | Configuration / validation | Example / tests | Classification / status |
|---|---|---|---|
| Grouping seed | `ground_truth.seed`; primitive refuses negative/non-integer | `test_shared_and_repeated_keywords_keep_pair_positions_without_order_leak` checks invalid seed; profile integration and override not yet tested | configurable; incomplete |
| Pair version and roles | `PAIR_VERSION`, `ROLES`; table validator | `test_invalid_pairs_are_refused`; full role and build checks pending | protocol-bound; incomplete |
| Consensus | decision 205, `resolve_concept` | property and missing/disagreement tests; distinct families enforced only by future import | protocol-bound; incomplete |
| Optional verdict map | argument to `router_pairs` | `test_concept_verdict_applies_to_replays_only_for_negatives`; CLI and provenance pending | runtime input; incomplete |

## Fix round 1 (R-007, R-001, R-004)

- Step 1: guarded relabeling to candidate rows, refused any batch without a judgment file, retained partial-batch `not_judged` and recorded its count; changed the duplicate role set to `ROLES` and updated the contract paragraph.
- Step 1: added same-family, no-judgment, partial-batch, wrong-split, own-gold-false and guard-class tests. No new profile key, deployment value or model setting.
- Step 2: through this worktree's `test_slot.py`, `pytest -q tests/ground_truth/test_noise_pair_contract.py tests/review/test_noise_pair_review.py tests/fit/test_noise_other_pins.py tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_concept_pairs.py tests/fit/test_fit_cv.py --basetemp <worktree>/.tmp/T-NOISE-CODE/bt` with `HYPOTHESIS_PROFILE=ci`: **123 passed in 6.99s**. First run had 96 pass and 1 test-fixture failure: rows were strings rather than mappings; corrected the fixture and reran.
- Step 2: scratch mutant `len(families_seen) >= minimum` -> `len(js) >= minimum` killed by `test_import_requires_a_judgment_and_counts_distinct_families[2]` (observed `True` instead of `None`); identity-conflict guard -> `if False` killed by `test_invalid_pairs_are_refused[split]` (did not raise). Both ran through the slot on `.tmp/T-NOISE-CODE/fix1-mutants` and exited 1 as expected.
- Step 3: `ruff check` on changed code/tests: `All checks passed!`; `ruff format --check` on those five files: `5 files already formatted`. `tests/profile`, larger suites, live judging and GPU: **not_run**, per brief. Retained scratch for PM cleanup.
- Step 3: Configuration audit unchanged except the new candidate-only and nonempty-batch guards: protocol-bound safety behavior, verified by `test_gold_false_own_row_is_not_relabelled` and `test_import_requires_a_judgment_and_counts_distinct_families`; no new operational value or example-profile change.

### Guard class sweep

| Guard class | Test exercising refusal or boundary | Mutation evidence |
|---|---|---|
| Seal missing/truncated; run, batch, sheet, sheet hash, question, judge, prompt and row binding | `test_import_refuses_malformed_seal`; `test_seal_refuses_changed_bound_fields`; `test_each_seal_field_is_checked_independently` | Binding mutant killed in prior QA; no fresh mutant for every field |
| Seal envelope format, integrity and answer digest | `test_seal_refuses_corrupt_envelope` | Not individually mutated |
| Membership index, batch/run identity, empty/duplicate keywords, role, positions, duplicate pairs and coverage | `test_membership_refuses_invalid_structure`; `test_membership_must_cover_questions_and_match_ordered_concept_key` | Not individually mutated |
| Two independent judge families; zero judgment files versus partial batch | `test_import_requires_a_judgment_and_counts_distinct_families` | Same-family mutant killed this round |
| Minimum judge count and invalid verdict value | `test_import_refuses_invalid_minimum_before_reading_store`; `test_resolver_refuses_unknown_value` | One-judge mutant killed in prior QA |
| Pair version, schema, null/empty values, key and occurrence, duplicate/unknown pair | `test_pair_schema_and_identity_guards`; `test_invalid_pairs_are_refused` | Not individually mutated |
| Role and construction-negative eligibility; own gold-false remains untouched | `test_invalid_pairs_are_refused`; `test_gold_false_own_row_is_not_relabelled` | Prior role/label mutant killed; own-row guard not separately mutated |
| Split, source, relative path and content identity | `test_invalid_pairs_are_refused[split/source/path/content]`; `test_concept_join_refuses_stale_identity_and_same_family` | Identity-conflict mutant killed this round |

This maps guard classes to tests; only the two listed fix-round mutants were rerun, so individual mutation kills are not claimed for every branch in the sweep.

## Fix round 2 (R-007)

- Step 1: renamed differently typed local variables in `concept_pairs.py` and `concept_review.py`, and typed the Arrow row list; inputs, branches, values and serialization remain unchanged.
- Step 1: configuration impact is none: no operational value, schema, profile, default or retained literal changed. Existing Configuration audit remains applicable.
- Step 2: `<main-checkout>/.venv/Scripts/python.exe -B -m mypy src`: `Success: no issues found in 277 source files`; no errors outside the task files remained.
- Step 2: `ruff check src/curation/ground_truth/concept_pairs.py src/curation/ground_truth/concept_review.py`: `All checks passed!`; `ruff format --check` on the same files: `2 files already formatted`.
- Step 3: through this worktree's `test_slot.py`, `pytest -q tests/ground_truth/test_noise_pair_contract.py tests/ground_truth/test_noise_cli_audit.py tests/review/test_noise_pair_review.py tests/review/test_noise_cli_settings.py tests/fit/test_noise_concept_pairs.py tests/fit/test_noise_other_pins.py --basetemp <worktree>/.tmp/T-NOISE-CODE/bt`, with `HYPOTHESIS_PROFILE=ci`: **100 passed in 4.27s**.
- Step 3: larger sets, GPU, model, provider and live agent judge **not_run** per brief; pytest basetemp remains for PM cleanup. No Git writes.

## Fix round 3 (R-007)

- Step 1: annotated test fixtures and values, used public class imports, and retained monkeypatched module values through their namespace; no runtime behavior or configuration changed.
- Step 1: configuration audit unchanged; no new setting, profile value, schema, evidence field or digest change. No type ignores added.
- Step 2: `<main-checkout>/.venv/Scripts/python.exe -B -m mypy` (no paths): `Success: no issues found in 483 source files`. Initial run exposed one optional-bytes indexing error; corrected with a type cast.
- Step 2: `python -m ruff check tests/ground_truth/test_noise_pair_contract.py tests/ground_truth/test_noise_cli_audit.py tests/fit/test_fit_keyword_labels.py tests/decision/test_s8_policy.py`: `All checks passed!`; `python -m ruff format --check` on those four paths: `4 files already formatted`.
- Step 3: with project `.venv` and `HYPOTHESIS_PROFILE=ci`, `python -B tools/agent-workflow/test_slot.py -- <main-checkout>/.venv/Scripts/python.exe -m pytest -q tests/ground_truth/test_noise_pair_contract.py tests/ground_truth/test_noise_cli_audit.py tests/fit/test_fit_keyword_labels.py tests/decision/test_s8_policy.py tests/fit/test_noise_concept_pairs.py tests/fit/test_noise_other_pins.py --basetemp <worktree>/.tmp/T-NOISE-CODE/bt`: **171 passed in 3.76s**. After replacing two `getattr` calls to satisfy Ruff B009, reran the changed `tests/fit/test_fit_keyword_labels.py` via the same slot and basetemp: **30 passed in 0.25s**.
- Step 3: larger suites, live models, GPU and providers **not_run** per brief; retained scratch and pytest basetemp for PM cleanup. No Git writes.

## Worker completion

- [x] **Changes:** test-only typing fixes in the four requested files; no runtime changes.
- [x] **Checks:** bare mypy passed; scoped Ruff and format checks passed; six test files passed, with the changed file rerun after the final edit.
- [x] **Cleanup:** no processes left running; existing scratch and pytest basetemp retained for PM cleanup.
- [x] **Remaining:** PM delta review and any larger suite rerun outside this brief.

## Handoff

- **Current status:** REVIEWING; fix round 3 ready for delta review.
- **What was already done:** bare mypy, scoped Ruff and the six requested test files passed.
- **What the next agent must do:** review the typing-only delta; PM handles retained scratch and larger suites.
- **What must not be repeated:** do not interpret synthetic verdicts as live agent evidence or rerun unchanged checks without a reason.
