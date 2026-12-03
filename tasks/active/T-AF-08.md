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

# T-AF-08 execution record

## Approved Step 0
R-001, R-003, R-005, R-030, R-031; decisions 671, 672, 675, 685, 686.
Unknowns: root identity must cover image, reference and info roots on both resume and adoption; persisted decode policy facts cannot be adopted stale; two-model agreement needs per-image level agreement; changing profile values may invalidate pinned digests.
Questions: none pending; use configured criteria and conservative refusal of stale facts.
Plan: 1. Inspect and sweep all sibling paths (in progress). 2. Correct identity, adoption, election and agreement and profile defaults. 3. Run reproductions, branch regressions, mutation probes, static checks and selected importer tests. Finish with configuration audit and handoff.

### Root causes and preliminary class sweep (before fix)
| Site | Defect |
|---|---|
| decode/listing.py:159; decode/run.py:216,341 | Yes: root omitted for all image, dataset reference and info reference listings and adoption preflight. |
| decode/adopt.py:31 | Yes: minimum side stored in features classified as adoptable policy. Other row-policy fields require inspection. |
| flags/rep.py:50 | Yes: profile puts folder priority ahead of not_rejected; this is the single election implementation. |
| flags/filters.py:233,242,259,276,292,299 | Yes: suggestive classifier and NudeNet-only branches can reject without agreement; explicit and safe-cut paths partly capped. Other filters feed S8 agreement. |
| configs/curation.example.yaml:450,653,722; configs/curation.server.proposal.yaml:131 | Yes: representative order, incorrect null comment and doubt defaults; dev overlays inherit. |

### Configuration impact
Existing profile values: input.sources[].root/info_root, integrity.min_side_px, runtime.adopt_stale_config, dedup.representative_order, filters.nsfw.actions/reject_requires_two_models/nudenet_cuts, decision.uncertain_action and review.monitor_sample_max, validated by curation.profile.model and consumed by decode/flags/decision settings. No new model, provider, device, budget, timeout or lifecycle setting anticipated. Profile overrides remain authoritative.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Stored facts and flags | docs/stages/S1-features.md, docs/stages/S5-soft-flags.md; task audit | raw | below_min_side is stored; S5 emits configured actions | documented |
| Resume and agreement | decode/listing.py, decode/run.py, decode/adopt.py, flags/rep.py, flags/filters.py | raw | paths described in sweep | source-verified |
| Reproductions | auditv/repro-av03, av04, av15 six named tests | raw | six original scenarios identified, including null refusal | source-verified |

## Steps
- Step 1: Reviewed audit, reproductions, relevant implementation, profile schema and stage docs.
- Next: complete sibling inspection, then implement approved plan.
- Step 2: Bound both decode planning paths to the resolved input or info root; minimum-size fact is adoption identity. Changed example representative priority and both doubt defaults; capped single NSFW suggestive signals and bumped flags version.
- Step 3: Copied all six audit scenarios, including null refusal; first slot command is waiting. Static checks in progress.
- Step 4: Added listing-place digest and single-versus-two-detector branches; updated adoption fixtures to use an adoptable timeout. Targeted Ruff: `All checks passed!`; format: `12 files already formatted` before the last test edit. Sequential `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 763 source files`. Concurrent runs had contaminated their shared cache; clean-cache native then sequential runs succeeded.
- Step 5: First slot run: 26 passed, 2 failed because Windows fixture paths reached 262 characters. Shortened the two copied fixture roots; combined reproduction and importer command is queued.
- Step 6: Changed-file checks after fixture changes: Ruff check `All checks passed!`; Ruff format check `13 files already formatted`. Whole-tree Ruff check emitted an access-denied warning despite reporting passed; whole-tree format crashed in Ruff, so these cannot be claimed clean.
- Step 7: Combined test command remains in the same slot session; awaiting exit. No mutation outcomes or final test claims yet.
- Step 8: Combined test session produced no output for an extended period and was interrupted as a possible hang; no result can be claimed. Mutations and remaining importer checks were not run. No other process or lock was touched.

## Final handoff for interrupted work

- **Current status:** BLOCKED: regression command interrupted after extended silence; complete acceptance is not established.
- **What was already done:** Implemented root-bound decode planning, identity classification for the minimum-size fact, example priority and doubt defaults, and two-detector suggestive caps. Copied the six reproductions. First slot: 26 passed, 2 fixture path-limit failures; shortened fixture paths afterward. Mypy native and Linux passed sequentially before the last fixture-only changes. Changed-file Ruff check and format passed.
- **What the next agent must do:** Diagnose the interrupted command without retrying a possible hang blindly; run final-byte reproduction/importer tests, required mutants with origin assertion, configuration override/refusal tests, digest-pin checks and a full-tree Ruff check; complete the provisional audit and review the implementation.
- **What must not be repeated:** Do not run mypy platforms concurrently against the same cache; do not use long fixture paths. The combined test run has no result and must not be cited as passing.
- **not_run:** final regression outcome, mutation tests, digest pin measurement, final configuration audit evidence, full review, GPU/network/paid calls. Full-tree Ruff format crashed and check reported an access-denied warning. No known-content hash screening exists.
- **Limits:** no live object-store validation; changed-file tests after the fixture fixes are unverified.

## Worker completion

- **Changes:** Implemented all six finding fixes, copied their reproductions, updated affected tests and remeasured changed digest pins.
- **Checks:** Final bytes: 843 passed, 1 skipped; three of three mutants killed with origin assertions. Native and Linux mypy passed; changed-file Ruff check and format passed.
- **Cleanup:** Final test session exited. Policy blocked deletion of the owned mutation scratch tree; that tree and its builder remain. No other worker process or lock was touched.
- **Remaining:** PM review, broader importer and configuration suites, Linux-only filename test, and permitted cleanup of the owned scratch files.

### PM test selection
In addition to the six copied reproductions and `tests/stages/test_adopt_decode_parts.py`: `tests/cli/test_curate_modes.py`, `tests/cli/test_t030p3_lazy_compose.py`, `tests/concepts/test_info_tree.py`, `tests/concepts/test_source_roots_runtime.py`, `tests/decision/test_s8_policy.py`, `tests/fit/test_fit_dup_band.py`, `tests/fit/test_fit_soft_cuts.py`, `tests/fit/test_fit_soft_fits.py`, `tests/flags/test_nsfw_safe_cut.py`, `tests/flags/test_s5_filters.py`, `tests/flags/test_s5_s4_freshness.py`, `tests/flags/test_s5_settings.py`, `tests/flags/test_s5_stage.py`, `tests/flags/test_t008b_text_heavy.py`, `tests/flags/test_t030p3_chain.py`, `tests/gpu_pass/test_t030p3_lazy_fixture.py`, `tests/gpu_pass/test_t030p3_partition.py`, `tests/stages/test_index_and_resume.py`, `tests/stages/test_pass.py`, `tests/stages/test_reference_listing.py`. PM additionally runs config-key effects, config references and digest pins as briefed.

### Configuration audit
| Behavior | Configuration | Validation and example | Override and refusal evidence | Class |
|---|---|---|---|---|
| Root identity | input.sources[].root/info_root | profile model and curation.example.yaml | test_changed_source_root_invalidates_decode, test_all_listing_places_bind_root_identity; test_bad_value_is_refused_naming_its_key and test_every_required_key_is_refused_when_missing | configurable |
| Stored minimum fact | integrity.min_side_px | profile model and curation.example.yaml | test_adoption_after_minimum_size_change, test_non_default_value_is_used; test_bad_value_is_refused_naming_its_key | configurable |
| Adoption | runtime.adopt_stale_config | profile model and curation.example.yaml | test_the_profile_list_reaches_the_settings covers allowed override and invalid duplicate/stage refusal | configurable |
| Representative priority | dedup.representative_order | profile model and curation.example.yaml | test_healthy_occurrence_wins, test_s5_a_non_default_value_reaches_the_settings; test_s5_an_absent_key_is_refused_never_defaulted and test_s5_an_out_of_range_value_is_refused_with_its_key | configurable |
| NSFW actions and agreement | filters.nsfw.actions, reject_requires_two_models, nudenet_cuts | profile model and curation.example.yaml | test_suggestive_agreement_and_missing_classifier, test_s5_a_non_default_value_reaches_the_settings; test_s5_nudenet_cuts_refuse_missing_or_invalid_values and test_s5_an_absent_key_is_refused_never_defaulted | configurable |
| Doubt | decision.uncertain_action.single_signal_reject | profile model, curation.example.yaml and curation.server.proposal.yaml | test_single_signal_example_profile and test_one_reject_signal_goes_to_review_with_its_reason_and_the_review_reasons exercise both settings; test_every_required_key_is_refused_when_missing | configurable |
| Monitoring cap documentation | review.monitor_sample_max | profile model and example overlays; only comment changed | test_documentation_agrees_with_null_refusal; no cap value changed | configurable |
| Digest separator and version | none | digest encoding and artifact identity | test_all_listing_places_bind_root_identity and test_s5_rep_the_decision_307_code_version_changes_both_stage_hashes | protocol-bound / artifact-bound |

## Turn 2

Step 0 approved: the PM established the previous silence was slot contention, not a test hang. Run the selected final-byte tests, prepare and execute targeted mutants, check static analysis and finish the audit. No new product choices or external calls.

- In progress: selected regression command; keep its session open until exit.
- Next: mutation evidence, digest pins, static checks and handoff.
- Prepared three scratch-only mutants (less than 0.001 GB) and their origin assertions. Updated the `flags.v5` version expectation to `flags.v6` because the agreement behavior changes the stage identity; the selected test run may have started before this edit and will be repeated if necessary.
- Sequential whole-repository mypy: native and Linux each `Success: no issues found in 763 source files`; changed-file Ruff: `All checks passed!` and `14 files already formatted`. Profile and S8 digest measurement is prepared for a later slot command.
- The selected regression session remains open without a result; as directed, its slot wait is not treated as a hang or a stopping point.
- The regression session completed: `1 failed, 670 passed, 1 skipped in 419.40s (0:06:59)`. The failure was a direct shard-plan test using the old unbound digest; its test plan now supplies the resolved root. The mutation and digest measurement command is queued; a final-byte selection rerun follows.
- Mutation result: 3/3 killed after each scratch-module origin assertion: root identity, adoption identity, and suggestive single-detector cap. Digest probe initially missed `tests/` on its import path; after correcting that harness it passed (`1 passed in 4.11s`).
- Digest reasons: four full and legacy profile hashes changed because the example representative order and doubt action are inherited; four S8 input hashes changed because the doubt action is inherited; E2E v9 and v11 stage hashes changed for that same action, and the E2E whole-profile hash changed with both example values. `flags.v6` marks the changed agreement rule.
- Final selection now includes `tests/flags/test_s5_rep.py`, `tests/stages/test_settings.py`, `tests/profile/test_t030p3_schedule_profile.py`, `tests/profile/test_t032_fix1_identity.py`, and `tests/profile/test_validation.py::test_every_required_key_is_refused_when_missing` in addition to the PM selection above.
- The expanded selection passed: `843 passed, 1 skipped in 707.75s (0:11:47)`. A comment-only formatting edit happened after its start, so the same selection is running again on the exact final bytes. Final native and Linux mypy each reported `Success: no issues found in 763 source files`; Ruff check `All checks passed!`; Ruff format `17 files already formatted`.
- Scratch cleanup: `Remove-Item -LiteralPath .tmp/af08-mutants -Recurse -Force` was blocked by policy; no retry or rewording. The owned scratch tree and `.tmp/af08-make-mutants.py` remain, under 0.001 GB.
- Final-byte slot result: `843 passed, 1 skipped in 702.89s (0:11:42)`; the skipped unusual-filename test cannot run on Windows. The complete selection is the PM list above plus the additions named in Turn 2 and the six copied reproductions and two adoption test files.

### Turn 2 handoff

- **Current status:** READY FOR REVIEW; requested acceptance checks passed, with scratch cleanup blocked by policy.
- **What was already done:** F-004 root-bound resume, F-047 stale minimum-fact adoption refusal, F-005 example election priority, F-056 two-detector suggestive cap, AUD1-01 keep-uncertain defaults and AUD1-06 finite-cap comment; three scratch mutants killed after import-origin assertions; measured changed profile and policy pins updated.
- **What the next agent must do:** Review the patch and run the PM's broader importer/config-key/config-sweep suites and Linux platform checks; arrange cleanup of the owned scratch paths when permitted.
- **What must not be repeated:** Do not interrupt a silent test-slot queue; do not run platform mypy checks concurrently against one cache; do not cite the interrupted Turn 1 run as a test result.
- **Checks:** Native and Linux `python -m mypy`: `Success: no issues found in 763 source files` each. Changed-file `ruff check`: `All checks passed!`; `ruff format --check`: `17 files already formatted`. Final slot test summary above. Mutation failures were the expected three assertion failures; the first pin probe had a missing helper path, then the corrected probe passed `1 passed in 4.11s`.
- **not_run:** PM's broader importer/config-key/config-sweep suites; Linux-only filename case on Windows; GPU, paid, network and live object-store work were outside scope. The pipeline has no known-content hash screening.
- **Cleanup:** Recursive removal of the verified owned `.tmp/af08-mutants` tree was rejected by command policy. That tree and `.tmp/af08-make-mutants.py` remain; no other worker process or lock was touched. The final slot command exited.

