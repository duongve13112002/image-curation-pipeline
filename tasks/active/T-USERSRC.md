# T-USERSRC

## Brief header

- **Goal:** Attribute user-only S8 removals and bind imported image verdicts to separate submission paths. R-001, R-002, R-003, R-007, R-029, R-031, R-034. Decisions 387, 397, 398, 400.
- **Done check:** Targeted suites, configuration and schema checks, one S8 digest pin change, static checks and targeted mutants.
- **Scope:** S8, image review import and audit, profile, contracts, run guide, fixtures and tests.
- **Out of scope:** T-025, other decision rules, data, dataset and run trees.
- **Output:** Under six chat lines, full evidence here.
- **Step budget:** About 60 calls.
- **Run limit:** CPU tests only, up to two pytest workers, no Git writes.
- **Trivial:** No.

## Step 0

1. **Unknowns and failure modes:** Same-batch user and agent rows currently collide in the merge. Source mismatch must be checked before either verdict table is written. An arbitrary folder key can overlap a review artifact or bypass portable path checks. A stale S8 digest can replay the old reason.
2. **Questions:** None. The approved scope and decisions 387, 397, 398 and 400 settle rejection authority, legacy refusal and sampling.
3. **Plan:** Inventory the source sites and callers. Bind source to a configured folder at import, preserve both same-batch sources, and update S8 and contracts. Verify the full requested targeted set, portability validation, exact digest movement and scratch mutants.

## Task brief

- **Task name:** T-USERSRC.
- **Responsible role:** Implementer.
- **Task difficulty and assigned model:** High risk at the import boundary. Model assignment unspecified in brief.
- **Reasoning effort and reason:** Unspecified in brief.
- **Preloaded skills:** config-audit, handoff-report.
- **Current status:** REVIEWING. Implementation and feature verification complete. The broad done check has unresolved Windows lifecycle failures.
- **What was already done:** Step 0 approved in the assignment. Scout references checked against the worktree.
- **Expected output:** Source-aware import and reason attribution with focused verification.
- **Constraints and security cautions:** Keep the test slot, short basetemp, data-root containment, and existing stored verdicts.
- **What must not be repeated:** Unscoped test runs and copying entire source or data trees for mutation.
- **Ignored evidence paths:** .tmp/usrscout/T-USERSRC-approach.md (advice verified independently).

### Research required before code

Read the S8 policy, merge, settings, review import/export/audit, profile model/reads/enums and contracts. Inspect the CLI help, storage listing, generated schema workflow, all verdict-source producers and consumers, and the test and experiment references to source and the old S8 salt.

### Configuration impact

Add required `review.user_path.folder` under the profile model and `ReviewSettings`. Base example declares `user`, inherited by derived profiles. Enforce one portable directory name, with a dot-free name to avoid review-file collisions. Inventory the key under the review-import reader only, so the folder has no S8, S9 or agent runner hash effect. Keep `review.verdict_schema`, `decision.user_reject_final`, `decision.reject_min_judges`, `review.audit.*` and the data-root selection in their existing readers. Neither policy nor import changes a model, provider, device, resource budget, inference, concurrency, timeout or lifecycle value.

### S31 source sweep before edits

The prescribed case-insensitive broad grep over `src/`, `experiments/` and `tests/` returned 5,076 lines in 493 files. The following verdict-specific sites were classified against the source. Other matches cover input/source IDs, model provenance, unrelated commands or fixtures. Line numbers refer to d1bd850.

| Sites | Reads or writes |
|---|---|
| src/curation/decision/verdicts.py:26-27,36,89-90,107,143-145,156,167-175 | Source values and column, enum check, ranking, judge identity, panel grouping, accumulation. |
| src/curation/review/answer.py:189,210 | Writes agent source from the runner and validates its encoded bytes through the importer's shared row rules. |
| src/curation/review/import_.py:83,103-112,119-129,150-152,221-224 | Reader trusts the typed input, uses source for agent constraints, copies it into storage, then merges and counts. |
| src/curation/review/export.py:542 | Uses an agent verdict to bar its family from a second-judge batch. |
| src/curation/decision/run.py:270,388 and src/curation/decision/inputs.py:387-396 | Storage reader and policy panel adapter. |
| src/curation/decision/policy.py:80,584-586,601-605 | Uses user judge identity for precedence and the final-reject switch. |
| src/curation/review/import_.py:167 and src/curation/review/export.py:502 | Effective source precedence in audit and monitoring reports via `effective`. |
| tests/decision/test_s8_stage.py:47,57,273 and tests/decision/test_s8_two_judges.py:28-29,118,127-129,380,388 | Stored verdict and judge fixtures. |
| tests/decision/test_s8_verdicts.py:46-47,91-92,113-115,143-144 and tests/review/test_rvw_p3batch9.py:132-139 | Precedence, merge, and source-derived judge assertions. |
| tests/review/test_rvw_import.py:40,194,197,220,365, tests/review/test_rvw_audit.py:462, tests/review/test_rvw_answer.py:307, tests/review/test_rvw_run.py:177, tests/cli/test_decide_e2e.py:113 | Import and runner source fixtures and assertions. |
| src/curation/concepts/tree/relations.py:34-36, src/curation/concepts/tree/merge.py:26,40-48,65, src/curation/concepts/tree/review.py:84,127,245-247, tests/concepts/test_s3t_review.py:107,112,216,266,279,292,427 | Separate S3 concept-relation verdict contract and precedence, inventoried for the sweep. |
| experiments/ | No image review verdict source producer or reader in the keyword and caller sweep. |

Root cause: incoming file contents declare their own authority; the old importer checks only the source enum before applying source-dependent rules. A separate configured prefix supplies the expected source independently, and every file is preflighted before committing either verdict table.

## Steps

1. Verified decisions, source sweep, scripts and CLI help. Next, implement the two paths and preserve both votes.
2. Implement policy attribution, cache salt, configuration and hand-off docs. Verify with regressions and mutants.
3. Implemented and documented both paths and the S8 reason. Long targeted pass started through the worktree limiter after the parent limiter's lock write was denied. Pre-mortem found same-number file aliases and linked child prefixes; import now enumerates verdicts from the run prefix and validates candidates independently.
4. Schema generation and static checks passed. Final focused verification includes the alias refusal, portable profile validation, and an audit import with a valid file pending when the other path fails.
5. Broad tests exposed the agent runner's raw-byte call to `_rows_of` and a separate silver test profile fragment. Preserve the raw-byte entry point and declare the folder in the fixture. Recheck importer callers, profile validation, digest pins and mutants.

## Completion report

- **Work completed:** `decision/{policy,verdicts,settings}.py` attributes user-only removals and preserves both source slots. `review/{import_,settings}.py` binds path to source, writes refusal evidence and retains the runner's raw-byte validator. `profile/{enums,model,reads}.py`, both examples, three generated schemas, contracts and the run guide define the inputs and outputs. Decision, review, profile and silver fixtures exercise the change.
- **Important changes and reasons:** The existing CLI imports two folders in one validation pass. The new folder is a portable, extension-free component. The refusal record holds the latest mismatch and hashes the precise bytes read. The S8 pin moved from `d68d957a7f755df2eb199cfc22f5e611bf1c361c750b56c91d601b5f0019c7f2` to `04a3776bce66020ade36c0a8acb04260309009407c53f1dcc90b0e90272967b2` because of the v9 salt for decision 397. The test diff contains only this digest pin change. No other stage salt moves.
- **Result and evidence:** Windows CPU unit and mock-contract verification. Interpreter `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe`. Worktree `src/curation/__init__.py` origin asserted. The canonical limiter failed to create its slot lock with errno 13, outside writable roots. The worktree copy has identical SHA-256 `1FA2E8DC0EC3A7813D1A070E98D3C5C3CFB4472DCB7CE64668C1753B26A2BB56` and owns the lock.
  - Broad run: `python -B tools/agent-workflow/test_slot.py -- <interpreter> -B -m pytest -q --basetemp .tmp/b -o pythonpath=src -o cache_dir=.tmp/T-USERSRC/pytest -n 2 <226 test files>`. Selection was the union of the prescribed grep hits in `tests/` and `experiments/`, decision/review/profile imports in the named test trees, and the named profile, schema and digest suites. 8,101 passed, 77 failed, 19 skipped (30m34s). Failures exposed an incompatible raw-byte validator call in the agent runner, the separate silver fixture, the missing-key assertion, and 16 Windows process lifecycle or handle-count failures. The caller and fixture fixes were made before the focused run.
  - Final focused run: same limiter and interpreter, `-B -m pytest -q --tb=short --basetemp .tmp/b -o pythonpath=src -o cache_dir=.tmp/T-USERSRC/pytest -n 0`. Paths were `tests/{review,cli,export,decision}`, `tests/ground_truth/test_silver.py`, the two new folder tests in `tests/profile/test_examples_and_modes.py`, `tests/profile/test_obj_builder.py`, `tests/flags/test_s5_stage.py`, `tests/router/test_refitfix_sentinel.py`, and `tests/gpu_pass/{test_gpu_settings,test_s2_adopt_parts}.py`. The final three direct import consumers added here were `test_obj_builder`, `test_s5_stage`, and `test_refitfix_sentinel`. 1,510 passed, 2 failed, 3 skipped, 3 deselected (285.20s). The two failures were `test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid` and `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`. Both hit unchanged `review/run.py:357` because stopping the recorded PID failed. The three ineffective-termination cases excluded by `-k` were `test_a_kill_needs_the_creation_time_that_was_recorded`, `test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger` and `test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`. They failed in the broad pass and were not retried under the brief's timeout rule. All 13 handle-count failures cleared in the serial pass. The two final test PIDs (4164 and 16760) had exited after fixture teardown.
  - Mutants: `python -B .tmp/T-USERSRC/mutants.py` ran six one-line mutations. Each child used the worktree limiter, `-q --basetemp .tmp/b -o pythonpath=<sparse-copy>/src` with forward slashes, and asserted the modified module's import origin. Six of six killed: user reason, joint reason, source check, refusal record, merge source and S8 salt. Evidence in `.tmp/T-USERSRC/mutant-report.txt`.
  - Static final: `python -B -m ruff check --cache-dir .tmp/T-USERSRC/ruff <15 changed Python files>` → `All checks passed!`. `python -B -m ruff format --check --cache-dir .tmp/T-USERSRC/ruff <15 changed Python files>` → `15 files already formatted`. `python -B -m mypy --platform win32 --cache-dir .tmp/T-USERSRC/mypy-win <15 files>` then `--platform linux --cache-dir .tmp/T-USERSRC/mypy-linux` → `Success: no issues found in 15 source files` on both. `python -B -m curation.profile.export --dir contracts/schemas --check` and scoped `git diff --check` pass.
- **Pre-mortem:** Preserve separate user and agent votes on the same item. Refuse before either verdict writer even with a valid audit row pending. Read all numeric file aliases from the run prefix, whose local traversal skips nested linked directories. Restrict permission to replace or write to the user folder at deployment. Preserve the encoded-byte validation call in the agent runner. Keep old stored rows and invalidate cached S8 decisions through the salt.
- **Noticed, not done:** S3 concept-relation verdicts use a separate contract and importer with no production CLI caller in this checkout. They are outside the assigned image review import scope. Native Linux tests, live models, GPU and paid calls are `not_run`.
- **Problems, risks and remaining work:** Full acceptance remains open on the existing Windows recorded-process recovery paths above. The implementation and final feature tests are complete. Branch `usersrc` remains at `d1bd850` with scoped worktree edits and the new task file. Cleanup removed 96,430,379 bytes, including `.tmp/b`. Only the small mutant report remains in task scratch.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Authority and audit rules | tasks/DECISIONS_INDEX.md rows 387, 397, 398, 400 at d1bd850 | Raw | User-only rejection is final when enabled, receives its own code, and remains auditable. The source must agree with the submission path. | documented |
| Where import can reject atomically | src/curation/review/import_.py:173-236 and src/curation/decision/verdicts.py:167-175 at d1bd850 | Raw | Both verdict tables are written after input validation. The old merge key cannot retain two sources for a batch occurrence. | source-verified |
| Path discovery and containment | src/curation/review/export.py:117-135, src/curation/storage/posix.py:170-171,267-309 and src/curation/components.py:20-42 at d1bd850 | Raw | Numbered files are direct children. The existing storage and portable component checks govern traversal and links. | source-verified |
| CLI import entry | Canonical venv, `python -B -m curation review-import --help`, worktree import origin printed | Raw | The mode takes profile, root and run ID. A profile path works through the existing entry point. | experiment |
| S8 and schema identities | src/curation/decision/settings.py:20-22,122-132 and tests/profile/test_schema_export.py:57,100 at d1bd850 | Raw | S8 needs a salt bump for the changed output reason. Profile, decision and manifest schemas are generated. | source-verified |
| Read the declared sources after Arrow casting | Installed PyArrow 26.0.1, `pa.ChunkedArray.unique.__doc__`; two-chunk local probe | Raw | `unique().to_pylist()` inspects the values across all chunks and finds an opposite source even in a mixed file. | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| User verdict folder | `review.user_path.folder` | Required string, ASCII letters/digits/hyphen/underscore; portable component, no extension collision. `_ReviewFolder` and `ReviewSettings.from_values`. | `configs/curation.example.yaml` uses `user`; dev and server examples inherit it. | `test_user_folder_override_retains_the_agent_vote_and_reimports_idempotently`; `test_review_user_folder_is_required_by_the_profile`; `test_user_folder_is_required_in_runtime_settings`; `test_review_user_folder_must_be_portable_and_cannot_shadow_a_file`; `test_user_folder_refuses_nonportable_or_colliding_components`. | configurable folder; pattern, profile field names, `filename` and reader `RI` are protocol-bound. |
| Submission source and batch binding | Expected source derives from the configured folder or existing agent path. | Both sources and the numbered filename come from the existing judge protocol. Validate source before accepting, then run the existing row and batch checks. | Both paths documented in contracts and run guide. | `test_source_mismatch_refuses_the_import_and_records_the_file` both directions; `test_a_number_alias_cannot_hide_a_misdeclared_source`; `test_tags_are_stored_in_the_runs_spelling_and_a_user_verdict_needs_no_agent`. | protocol-bound source enum, `source` column, paths, separator, batch numbers and refusal diagnostic text. |
| Refusal evidence | `review/<run_id>/import-refusals.parquet` | Atomic one-row Parquet write with the refused file, expected and declared source, diagnostic and hash, before either verdict shard is written. | Run guide and contracts. | `test_source_mismatch_refuses_the_import_and_records_the_file`; `test_legacy_user_file_requires_move_and_preserves_an_already_stored_row`. | protocol-bound filename and Parquet field names; artifact-bound file SHA-256. |
| Independent verdict slots | Existing `agent_reviews` and `audit_reviews` row schemas | Identity adds the existing `source` column to the run/batch/occurrence key. Same-source rank, deterministic sorting and old stored rows are preserved. | Contracts. | `test_user_folder_override_retains_the_agent_vote_and_reimports_idempotently`; `test_legacy_user_file_requires_move_and_preserves_an_already_stored_row`; `test_merge_is_order_independent_and_idempotent`. | protocol-bound merge key fields. |
| S8 reason attribution | Existing `decision.user_reject_final` and `decision.reject_min_judges` gate | Existing final/floor logic confirms the removal. The confirmed panel determines `USER_REJECT` or `REVIEW_REJECT`. | Existing base enable/floor, generated decision and manifest reason enums. | `test_a_lone_user_reject_is_final_and_removes`; `test_user_and_agent_reject_keep_the_review_reason_with_dissent`; existing key toggle, absence and floor refusal tests in `test_s8_two_judges.py`. | protocol-bound verdict and reason codes. Existing configurable gates unchanged. |
| Resume identity | S8 policy version | Only S8 salt increments from v8 to v9 for decision 397. The user folder enters only the RI reader's view. | One S8 digest pin. | `test_numeric_stage_hash_matches_94a11e0`; `test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage`; digest-pin suites. | protocol-bound salt. |
| Audit sample | Existing `review.audit.*` and `export.remove.*` | Stratifies by the reasons on removed decision rows with thumbnails. Audit verdicts remain in `audit_reviews`. | Base profile and S8 docs. | `test_user_reject_remains_in_the_removed_row_audit_sample`; `test_audit_settings_read_each_key_and_refuse_bad_values`; `test_audit_verdicts_go_to_their_own_table_and_never_to_the_one_s8_reads`. | protocol-bound reason enum; existing configurable limits and seeds unchanged. |

## Handoff

- **Current status:** REVIEWING. Feature regressions, stage pins, schemas, lint, types and mutants verified. Windows recorded-process recovery failures remain.
- **What was already done:** Scope and source audit, separate source import, same-batch vote retention, S8 attribution, audit coverage, docs and profile updates, focused checks and cleanup.
- **What the next agent must do:** Review the scoped diff and resolve the disposition of the recorded-process failures before acceptance. The PM owns integration and Git delivery.
- **What must not be repeated:** Using a shared verdict path, collapsing same-batch source slots, or replacing the S8 pin without the policy salt. The broad run already exercised the requested sweep, and its outdated caller failure is superseded by the focused pass.

## Worker completion

- [x] **Changes** — Implemented `USER_REJECT`, the separate configured user verdict path, durable source-mismatch records, and audit coverage. Updated contracts, schemas, profiles and the run guide. Only the S8 digest pin moved.
- [x] **Checks** — Final focused run had 1,510 passes, two Windows recovery failures, three skips and three deselections. All six mutants were killed. Ruff, schema drift, and mypy for win32 and Linux passed.
- [x] **Cleanup** — Removed `.tmp/b` and task scratch, reclaiming 96,430,379 bytes. Retained only `.tmp/T-USERSRC/mutant-report.txt` in task scratch. Both recorded test PIDs had exited.
- [x] **Remaining** — Two final Windows recorded-child recovery failures and three earlier ineffective-termination cases remain open. The PM owns review and Git delivery.
