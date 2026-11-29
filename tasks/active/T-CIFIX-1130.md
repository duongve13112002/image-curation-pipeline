# T-CIFIX-1130 — CI defects

## Brief header
- Goal and done check: repair the two CI defects, verify the class and prescribed tests; R-008, R-031, decisions 75–77 and 613.
- Scope: affected tracked docs, tests/cli, this task file. No runtime changes, commit, GPU, paid calls or user data.
- Budget: about 45 tool calls; output under eight lines.

## Step 0
- Unknowns: other ignored links, other ordering assumptions, and whether the supervisor can force before body end. The test slot may be busy.
- Questions: none pending; fixed scope and authorization are explicit.
- Plan: inspect evidence and audit the classes; deterministically reproduce the race; fix the document and test; run requested checks and mutants and record results.

## Task brief
- Task name: T-CIFIX-1130; role: implementer; status: IMPLEMENTING.
- Research required before code: CI log ranges, cancellation relay and supervisor, complete affected test, evidence document and link checker.

### Configuration impact
None: only documentation citations and test ordering change; no runtime configuration, behavior, settings or profiles change.

## Steps
- Turn 2: slot was released by PM. Scratch reproduction on original test with body held until forced failed as CI did: `assert [False] == [True]` (1 failed); forced exit assertion passed. Link script found 21 bad links before edits.
- Implemented acknowledged-second-press gate waiting for `body.ended`; replaced 21 ignored links with their unchanged labels plus paths and line numbers. Next: suite, repeated test and mutants.
- Background runner PID 99496: link check passed (`BAD_LINKS=0`); CLI suite in progress. The runner records completion in `.tmp/cifx/run.log`.
- Inspected CI failures and supervisor: relay may notify before body end. Next: reproduce and audit.
- Both CI failures are must-fix (block CI and the brief); no other defect classified for repair.
- Link audit: 21 links in docs/e2e-results.md to two ignored runs targets; no other tracked Markdown links into ignored paths (secret paths excluded by policy). `git check-ignore -z --stdin` checked each resolved target.
- Reproduction queued in test slot. Next: await result before fixing.
- `python -B tools/agent-workflow/setup_project.py check` failed with WinError 5 on denied `.secrets/README.md`; policy forbids retrying or opening that path. Full setup-project tests may hit the same denied path and cannot be run safely here.
- S31 test audit (8): `test_a_cooperative_stop_ends_the_stage_at_its_safe_point_and_the_store_is_closed_once_after_it` has no third press; `test_three_presses_in_process_return_1_and_the_body_closes_the_store_after_its_stage_ended` holds the stage until after return; `test_r6_1_three_recorded_presses_are_never_a_success_when_the_body_ends_before_the_poll` races; `test_r6_2_a_forced_in_process_return_keeps_the_blocked_writer_under_a_record` holds and waits for the body; `test_r7_1_a_press_during_the_forced_route_is_counted_in_its_report_and_changes_nothing` holds and waits for the body; `test_pending_snapshot_cannot_finish_or_replace_the_command` manually sets its event and has no presses; `test_a_cancelled_storage_operation_after_the_stop_is_an_interruption_not_a_command_error` has one press and waits for acknowledgment; `test_a_genuine_interrupt_from_the_close_still_leaves_the_command` uses an injected interrupt, not the relay. Only R6-1 has the same race.

## Completion report

- Work completed: fixed test ordering in `tests/cli/test_curate_fix6.py` and replaced the 21 ignored links in `docs/e2e-results.md` with evidence paths and line numbers.
- Result and evidence: reproduction of the original test with an adversarial body wait: 1 failed, `assert [False] == [True]`, with `EXIT_FORCED` assertion passed. Link script: 21 before, 0 after. `tests/cli`: 267 passed, 1 skipped; test repeated 30/30 passed. Scratch link mutant: 1 bad link; scratch ordering mutant, with seam removed and adversarial scheduling: `assert [False] == [True]`. Background runner `.tmp/cifx/run.log` ended `SCRIPT_FINISHED failures=[]`.
- Commands: project venv Python `-B tools/agent-workflow/test_slot.py -- <venv Python> -m pytest -p no:cacheprovider tests/cli -q -rf --basetemp=<worktree>/.tmp/cifx/b`; same command 30 times on the changed test, and once on the scratch mutant. Link script: `<venv Python> -B .tmp/cifx/check_links.py` (also against the scratch document mutant). Unit evidence, not live GPU or cloud evidence.
- Static checks: `<venv Python> -m ruff check tests/cli/test_curate_fix6.py`: `All checks passed!`; `<venv Python> -m ruff format --check tests/cli/test_curate_fix6.py`: `1 file already formatted`; `<venv Python> -m mypy tests/cli/test_curate_fix6.py`: `Success: no issues found in 1 source file`.
- Important changes and reasons: wait for the body end after acknowledging the second press; the supervisor cannot read the third until the body ends. No runtime change. Both CI defects are must-fix.
- Problems, risks and remaining work: PM will run setup check and setup-project tests, excluded by turn 2 after WinError 5 on a denied path. No commit. Git status initially showed a pre-existing inaccessible `.secrets/README.md` deletion; this task did not touch it. PM reports no turn-1 process remained; the turn-2 runner wrote its own completion line.
- Test-set applicability: configs sweep, profile importers and config key tests are not applicable because there are no contract, schema, example, or profile changes; digest-pin suites are not applicable because no hashed input or record changed.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| CI failure | CI 46291639079 failed log lines 100–170, 340–360 | raw | forced [False]; 21 dead links | documented |
| Ordering | src/curation/cli/main.py and src/curation/cancel.py at 318c7dea | raw | relay notifies publications; supervisor may force before body ends | source-verified |
| Links | tools/agent-workflow/setup_project.py at 318c7dea | raw | relative targets are resolved against the document and must exist | source-verified |

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changed | N/A | N/A | N/A | N/A | test-only |

## Handoff
- Current status: REVIEWING; PM-only setup verification remains.
- What was already done: deterministic reproduction, both fixes, S31 audits, CLI suite, 30 repetitions, two mutants and static checks.
- What the next agent must do: PM runs setup check and setup-project tests with the necessary access, then reviews and integrates.
- What must not be repeated: do not retry denied filesystem or PID operations in this sandbox, change runtime code without proving a product defect, or track ignored evidence.

## PM verification and review

- PM: `tools/agent-workflow/tests/test_setup_project.py` 12 passed in worktree `cifx` (no `runs/` there, as on CI), 30/11 01:5x.
- Review 1 (Claude Sonnet, high, `318c7dea..04be94a9`): PASS, no P0-P3. The wrapped `acknowledge` keeps the named scenario (body ended before the third press is read, caught at the seal, `EXIT_FORCED`); no deadlock (bounded by `WAIT_S`); `_force` with a live body stays covered by `test_r6_2` and `tests/cli/test_curate_fix7.py:164-186`; no other test exposed. Doc: 65 lines compared, 0 unexplained text changes, no link into `runs/` left. Probes: `tests/cli/test_curate_fix6.py` 10 passed, 1 skipped (Windows only).
- Merged into main as `23a3bade`. Status: DONE pending the CI rerun on main.

## Worker completion
- [x] Changes: Test ordering, 21 documentation citations and this task report; no commit.
- [x] Checks: CLI suite 267 passed, 1 skipped; 30/30 repeats; both mutants detected; Ruff, format and mypy passed. Setup checks deferred to PM due denied path.
- [x] Cleanup: PM confirmed turn-1 processes ended; turn-2 runner logged `SCRIPT_FINISHED failures=[]`. Removed scratch mutants, test basetemps and runner; retained the requested link script and cited run log.
- [x] Remaining: PM runs the two setup checks and reviews the change.
