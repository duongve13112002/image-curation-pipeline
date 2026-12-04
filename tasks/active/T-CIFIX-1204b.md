# T-CIFIX-1204b

## Brief header
- **Goal:** Correct four apply tests for the F-023 no-replace contract (R-001, R-029, R-031; decisions 75–77, 692).
- **Done check:** POSIX-double and Windows native tests, sweep, four overwrite mutants, ruff and mypy.
- **Scope:** tests/apply, tests/gpu_pass, this file. No src edits, commit, GPU, network or real data.
- **Step budget:** approximately 45 tool calls; run limit approximately 90 minutes.
- **Trivial:** no; implementation and Step 0 approved in brief.

## Step 0
1. Unknowns: platform branch simulation must not mutate global `os.name`; a pre-existing competitor conflicts before publication; mutation coverage may depend on which path is exercised.
2. Questions: none blocking; use the existing POSIX proxy and inject the competitor at publication.
3. Plan: inspect CI and affected implementation; classify all patched operations; change only tests; run both platform paths and requested checks; report actual results.

## Task brief
- **Task name:** T-CIFIX-1204b; **Responsible role:** implementer; **Task difficulty and assigned model:** not specified; **Reasoning effort:** inherited; **Preloaded skills:** config-audit, handoff-report.
- **Current status:** implementing. **What was already done:** F-023 accepted; CI failure provided.
- **Expected output:** tests matching current POSIX refusal and Windows publication contract.
- **Constraints and security cautions:** synthetic files only; no secrets or source changes. **What must not be repeated:** blanket cross-volume doubles.
- **Ignored evidence paths:** CI log `.tmp/pm-runs/ci48/failed.log` outside worktree, supplied by brief.

### Research required before code
Read the supplied failure log, fsops functions, four failing tests, and POSIX proxy regressions; sweep both named test directories.

### Configuration impact
None: only synthetic tests and this task file change; no operational values, schema, profiles, or runtime literals change.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| CI failure | supplied failed.log lines 144–380, run 47230818563 | raw | blanket doubles intercept same-directory publication | experiment |
| Publication and removal | src/curation/apply/fsops.py, current worktree | raw | POSIX refuses unsupported publication; capture requires a same-directory link | source-verified |
| Branch simulation | tests/apply/test_af04_capture.py | raw | module-local os proxy selects POSIX without changing global os | source-verified |
| Test expectations | tests/apply/test_apply_paths.py, test_apply_fix_round2.py, test_af04_safety.py | raw | four tests depend on pre-F-023 fallback | source-verified |

### Sweep
| Test / patch | Behavior after F-023 | Platform |
|---|---|---|
| apply/test_apply_paths::test_a_move_across_volumes_copies_verifies_then_removes | fixed; cross-directory only, real publication | both plus forced POSIX |
| apply/test_apply_paths::test_a_file_system_without_hard_links_refuses_posix_publication | fixed; refusal and competing destination | both plus forced POSIX |
| apply/test_apply_paths::test_publish_refuses_an_existing_destination_on_every_path | fixed; unsupported refused on POSIX | both plus forced POSIX |
| apply/test_apply_fix_round2::test_undo_keeps_the_quarantine_when_the_restored_link_is_replaced | valid real-link race | both |
| apply/test_apply_fix_round2::test_undo_keeps_the_quarantine_when_the_restored_copy_is_damaged | fixed; cross-directory only | both plus forced POSIX |
| apply/test_af04_capture::test_concurrent_source_replacement_is_preserved_and_journalled | valid real capture race | forced POSIX on both |
| apply/test_af04_capture::test_capture_crash_points_reconcile_without_losing_bytes | valid capture fault injection | forced POSIX on both |
| apply/test_af04_capture::test_crash_after_competitor_restore_link_preserves_both_files | valid restore race | forced POSIX on both |
| apply/test_af04_fix1::test_publish_preserves_part_if_link_is_replaced | valid publication race | forced POSIX on both |
| apply/test_af04_fix1::test_capture_restore_preserves_capture_if_link_is_replaced | valid restore race | forced POSIX on both |
| apply/test_audit_no_clobber::test_fallback_does_not_overwrite_competitor | valid competing-link double | forced POSIX on both |
| apply/test_audit_no_clobber::test_unsupported_hard_links_refuse_without_placeholder | valid refusal | forced POSIX on both |
| gpu_pass/test_audit_fetch_race::test_adoption_never_replaces_a_competing_part | valid, independent fetch code | forced POSIX on both |
| gpu_pass/test_audit_fetch_race::test_claim_restore_preserves_both_files_if_link_changes | valid, independent fetch code | both |
| gpu_pass/test_audit_fetch_race::test_adoption_preserves_both_files_if_link_changes | valid, independent fetch code | forced POSIX on both |
| gpu_pass/test_download::test_a_stale_claim_that_cannot_be_seized_still_ends_at_the_wait_timeout | valid rename fault in fetch | both |
| gpu_pass/test_download::test_a_seizer_that_lost_the_file_to_another_seizer_backs_off_without_a_warning | valid rename race in fetch | both |
| gpu_pass/test_download::test_a_file_that_changes_right_after_publication_is_preserved_and_refused | valid native publication race in fetch | both |

## Steps
- Research complete: CI and source confirm the publication boundary and proxy approach.
- Next: update tests, preserving real same-directory links.
- Updated the four doubles, native and forced POSIX branches; the shared limiter remained occupied for several minutes and the waiting command was interrupted.
- Replaced the concurrent directory scan with thread-local verification observation; static checks pass, behavioral and mutation checks remain outstanding.
- QA continuation: expanded per-test sweep and added POSIX refusal scenarios to cross-volume and undo tests.
- The two changed test files are queued in the shared limiter; wait for their result before mutations.
- First run: 19 passed, 1 skipped, 3 failed because a retry encountered the injected competitor before publication.
- Set the affected synthetic runs to zero retries; second run: 22 passed, 1 skipped; four scratch mutants now queued.
- Four scratch copies each changed the POSIX refusal to `os.replace`; each corresponding rewritten test killed its mutant, after asserting original and scratch module origins.
- Final formatting-only wrap applied; ruff check, ruff format check, mypy and diff whitespace checks passed; scratch removed without following links.

## Completion report
- **Work completed:** changed tests/apply/test_apply_paths.py and tests/apply/test_apply_fix_round2.py; no runtime files changed. Sweep above lists each patched test.
- **Result and evidence:** mock_contract: `D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -m pytest tests/apply/test_apply_paths.py tests/apply/test_apply_fix_round2.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/cf2`: 22 passed, 1 skipped (account cannot create file symlink). This includes native Windows and forced POSIX variants. Four overwrite mutants: each killed by its named rewritten test, with original fsops import and scratch mutant origin asserted; run under the same limiter with `.tmp/pmb/mutant_runner.py` (scratch removed). `python -m ruff check` on both changed test files: `All checks passed!`; `python -m ruff format --check` on them: `2 files already formatted`; `python -m mypy`: `Success: no issues found in 771 source files`. `git diff --check` passed. Tests and mutants preceded a formatting-only line wrap.
- **Important changes and reasons:** cross-volume and undo doubles preserve real same-directory links; forced POSIX uses the existing module-local proxy; competitor appears at publication to avoid early destination conflict. Undo retains damaged-copy coverage.
- **Problems, risks and remaining work:** native Linux `not_run` (Windows host); POSIX branch forced on Windows. GPU, paid calls and real-data execution `not_run` (outside scope). No source defect established. Git status: two modified test files and this untracked task file; no commit. An unrelated pre-existing `.secrets/README.md` deletion was reported by unscoped git status; it was not inspected or changed.

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None changed; test-only synthetic paths and bytes | N/A | N/A | N/A | N/A; no runtime change | test-only |

## Handoff
- **Current status:** REVIEWING; implementation and requested checks complete.
- **What was already done:** per-test sweep, test changes, two-file suite, four overwrite mutants and static checks.
- **What the next agent must do:** review the test changes and integrate if accepted; native Linux remains CI coverage.
- **What must not be repeated:** blanket link double for cross-volume moves; the first refusal attempt allowed a retry to encounter the injected competitor prematurely.

## Worker completion

- [x] Changes: Updated the four test cases and documented the per-test sweep; runtime source remains unchanged.
- [x] Checks: 22 passed, 1 skipped; four overwrite mutants killed; ruff check and format and mypy passed.
- [x] Cleanup: Removed task scratch without following links; no commit was made.
- [x] Remaining: Review and integrate; native Linux remains for CI.
