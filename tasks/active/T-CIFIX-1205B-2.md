# T-CIFIX-1205B (second brief, file -2): three Windows CI failures of run 47536016707 (main 576b1c17)

> File note: the brief named `tasks/active/T-CIFIX-1205B.md`, which already holds the closed first T-CIFIX-1205B (CI run 47498144931, commit aa3cd65d). That file was overwritten by mistake, then restored verbatim from HEAD; this report lives here instead. PM: keep this name.

**PM acceptance (2026-12-06 01:4x):**
- Review 1 (Codex): FAIL, with F1 (P2: the checker accepted an extra selection argument) and F2 (P3: a docstring).
- Fix round 1 (Codex) fixed both. The PM read the delta under decision 721 (small test-only change): the shard script is pinned verbatim, with negative cases for an extra `--deselect`, `-k` and `--ignore`.
- PM run on main (`tools/ci/tests`, `tests/concepts`, `tests/cli/test_fix3x2_findings.py`, `tests/storage/test_writer_authority.py`, top-level tests): 1073 passed, 1 skipped, in 28 min 42 s.
- Hosted CI follows with T-SPOOLRETRY.
- Limits:
  - S2 has the same test-headroom exposure (not failed; decision 613).
  - The six mypy errors in `test_workflow_and_assert.py` lines 17-52 are pre-existing on main.

## Brief header

- **Goal:** all three causes named with evidence and fixed; the affected tests pass repeatedly on Windows.
- **Done check:** brief of 2026-12-05 (before/after counts for (3), durations table for (1), the fix for (2) with reasoning, listed suites green, lint, four labels).
- **Scope:** the three failures, the class audit for (3), CI workflow sharding, tests, this file. R-031, R-040; decisions 75-77, 613, 721.
- **Trivial:** no. Step 0 approved in the brief ("finish in this turn").

## Step 0

1. **Unknowns and failure modes:** (1) the profile shard may be dominated by one file (fix there) or uniformly slow (split); a split must keep every test run exactly once and the checker `tools/ci/tests/test_workflow_and_assert.py` must still prove coverage. (2) the 0.2 s bound may encode a contract or a scheduler race. (3) `run_concepts` strips the traceback (`run.py:576`), so the raising site must be recovered by a probe; the failure may not reproduce on an idle machine.
2. **Questions:** none open (Step 0 approved; CI defects are fixed unasked, decision 77).
3. **Plan:** read the log windows; per-file durations from a local Windows junit run; loop (3) with a probe plugin that dumps the refusal stack and fence state; inject the suspected delay to prove the mechanism; fix; rerun the done-check suites.

## Steps

- S1 log read: profile shard ~40 s per 72 tests from 2% to 88% (2.6k tests), no single stall; (2) 0.266 s vs 0.2 s; (3) refusal raised inside the first cut run (line 257), not at the resume.
- S2 (2): `Storage.prefetch` release waits `while not ended` up to `teardown_timeout_s` (0.3 s, `src/curation/storage/layer.py:810-816`); 0.266 s = the producer still running after the test's fixed `sleep(0.3)`, ending inside the bound. Fixed the test (event wait, no wall-clock bound).
- S3 (3): 20/20 pass locally (no load). Probe: a 6 s delay in the worker store close of the fatal run reproduces the exact CI message (same PID as the test, `kind=worker`, fence byte 1, raised from a parent step `schedule.py:197/263`). Fixed with test-only headroom; production recovery proven by a new real-process test.
- S4 (1): per-file durations (table below); split into `profile` (deselects two files) and `profile-heavy`; checker extended; coverage 1430 + 591 + 596 = 2617 = before.
- S5 lint/type, suites, task file.

## Root causes and fixes

**(1) profile shard timeout.** Not one hot test: `tests/profile` is ~2.6k tests at ~0.5-1.2 s each on Windows. Two files are 53% of the summed test time (dev machine, `-n 2`, junit):

| File | Tests | Summed s | Cum % |
|---|---|---|---|
| test_validation.py | 591 | 700.2 | 32.3 |
| test_schema_export.py | 596 | 455.3 | 53.4 |
| test_config_key_effect.py | 28 | 229.8 | 64.0 |
| test_reserved_words.py | 173 | 137.4 | 70.3 |
| 47 other files | 1229 | 642 | 100 |
| **all** | 2617 | 2165 | wall 1295 s (2615 passed, 2 skipped) |

Fix: `.github/workflows/ci.yml` shard `profile-heavy` runs `test_validation.py` and `test_schema_export.py` (two sessions); `profile` runs `tests/profile` with `--deselect` of exactly the job-level `SPLIT_FILES` list. `tools/ci/tests/test_workflow_and_assert.py` now asserts that the nested file trees equal `SPLIT_FILES`, that each lies in a directory tree, and that the directory coverage is unchanged. Speeding up the two files was rejected: their cost is per test (about 1,190 tests at ~1 s each), with no single slow test to make cheaper. Raising the 32-min step limit was rejected: the split halves the job.

After (dev machine, `-n 2`, wall per session):

| Shard | Session | Result | Wall s |
|---|---|---|---|
| before: `profile` | `tests/profile` | 2615 passed, 2 skipped | 1295 |
| after: `profile` | `tests/profile` minus the two files | 1428 passed, 2 skipped | 510 |
| after: `profile-heavy` | `test_validation.py` | 591 passed | 468 |
| after: `profile-heavy` | `test_schema_export.py` | 596 passed | 204 |

On CI the whole tree had reached 88% at 32 min, so about 36 min projected. Scaled by the local shares (510/1295 and 672/1295), that gives about 14 and 19 min, under the 32-min step. This is an estimate until the next CI run. Collection check (`--collect-only`): 1430 + 591 + 596 = 2617 = the before count.

**(2) `test_r3_prefetch_release_ranks_hostile_failures_without_their_code`.** The 0.2 s bound measured no contract. It assumed that the test's fixed `sleep(0.3)` let the producer end. The release contract is the cutoff `teardown_timeout_s` (0.3 s), and a producer that misses it raises `Unsettled`, not the ranked failure. Fix (`tests/cli/test_fix3x2_findings.py`): wait on an event set by the orphan's `close` (bounded 5 s) instead of sleeping, and assert `on_owner == []` plus that the error is not `Unsettled` (via `type`, so no hostile `__class__` runs). The notes assertion is kept. No wall-clock bound.

**(3) `tests/concepts/test_s3_overlap.py::test_resume`.** Mechanism: a worker store whose close passes its cutoff (`runtime.teardown_timeout_s`, 5 s in `stage_helpers.open_store`, `layer.py:370-377`) or whose lane is killed at `worker_stop_s` (10 s) is fenced (gate byte 1). `WriteAuthority.close` then keeps its worker claim (`authority.py:509`). A fenced claim is unhealthy, and the parent refuses it (`_unsettled`) until the owner PID is gone, when it becomes recoverable (`authority.py:299-306`). With the thread launcher double the "owner PID" is the test process, so on the overloaded CI runner (the concepts job had 6-7 min gaps per 72 tests) a slow worker close turned the cut run's fatal `ConceptsError` into this refusal. Production: no permanent claim after a fatal error (new test `tests/storage/test_writer_authority.py::test_a_fenced_worker_claim_is_recovered_once_its_process_has_exited`: a real child fences and closes, the claim stays and is unhealthy, the parent's next claim recovers it). While a fenced worker process is alive, the parent fails closed by design. Not an R-031 defect, so production code is unchanged. Fix: `test_resume` builds both projects with `storage_teardown_s=60` and runs with `concepts.run.worker_stop_s=60` (test-only; healthy runs never reach them). Plumbing: `build_project(storage_teardown_s=5)` and `open_store(teardown_timeout_s=5)`, keyword-only with the old default.

| Run | Loops (`-n 2`) | Result |
|---|---|---|
| before, idle machine | 20 | 20 passed, 0 failed (no repro without load) |
| before + 6 s worker-close delay (probe) | 1 | failed: the CI message, verbatim shape |
| after + 6 s worker-close delay (probe) | 1 | passed |
| after | 20 | 20 passed, 0 failed (288 s) |

Class audit (fatal worker error, then parent writes on the same store, with thread worker doubles):

| Stage | Verdict | Evidence |
|---|---|---|
| S3 | fixed (`test_resume`) | above |
| S2 | same exposure, not fixed: an accepted limit (decision 613, not observed failing) | `gpu_pass/run.py` uses the same `WorkerLane` + `teardown` path (`run.py:377`, `907-1016`). `tests/gpu_pass/test_s2_overlap.py:327,376` run fatal worker errors on `gp_helpers.ThreadLauncher` (shares the test PID) with `runtime.teardown_timeout_s` 5 |
| S4 | not affected | `src/curation/dedup/*.py` starts no worker processes or lanes (no `launcher`, `worker_main` or `Process` match), so it has no worker claims |
| production (all) | no defect | a fenced worker claim is recovered once its process exits (new storage test); while that process lives the parent fails closed by design |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| storage close cutoff in `test_resume` (60 s) | `runtime.teardown_timeout_s` via `StorageSettings.from_values` | existing | tests only | `test_resume` (override); refusal: existing storage settings tests | test-only |
| `concepts.run.worker_stop_s` in `test_resume` (60) | `concepts.run.worker_stop_s` | existing | tests only | `test_resume` (override); refusal: existing S3 settings tests | test-only |
| CI `SPLIT_FILES` / `profile-heavy` shard | `.github/workflows/ci.yml` | `tools/ci/tests/test_workflow_and_assert.py` | n/a | checker asserts list agreement and coverage | test-only (CI) |

No runtime source changed: no production configuration impact.

## Checks

All through `tools/agent-workflow/test_slot.py`, project `.venv`, `PYTHONPATH` = worktree `src`, CPU only, `-n 2`, basetemp under the worktree `.tmp/`:

| Suite | Result |
|---|---|
| `tests/profile` (before, timed) | 2615 passed, 2 skipped, 1295 s |
| `tests/profile` split sessions (after, timed) | 1428 passed + 2 skipped / 591 passed / 596 passed |
| `test_resume` x20 (after) | 20 passed |
| `tests/concepts` | 675 passed, 1605 s |
| `tests/stages` (imports changed `stage_helpers`) | 399 passed, 1 skipped, **1 failed**: `test_adopt_minimum_fact.py::test_adoption_after_minimum_size_change`, `StorageError` key path 262 > 259 chars. The worktree basetemp root is 71 chars vs CI's 66; the test does not pass the new parameter (an environment artifact, not this change) |
| `tests/cli/test_fix3x2_findings.py` + `tests/storage/test_writer_authority.py` | 62 passed |
| every top-level `tests/test_*.py` (incl. `test_unbounded_waits.py`, `test_hang_bounds.py`) | 45 passed, 1 skipped |
| `tools/ci/tests` | 288 passed |
| `ruff check` (6 changed .py) | `All checks passed!` |
| `ruff format --check` | `6 files already formatted` |
| mypy `--platform win32`, then `linux` | 0 errors in 5 files; `tools/ci/tests/test_workflow_and_assert.py`: 6 errors at lines 17-52, which this change did not touch (see Noticed) |

`not_run`: mutants, because no production source changed (the brief's condition "if production changes"). The other ~50 importers of `stage_helpers.open_store` / `c_helpers.build_project` (review, router, gpu_pass, decision, ...) were not run: the change adds a keyword-only parameter whose default is the old literal 5, so their calls are byte-identical. `--collect-only` counts ran without the slot limiter (collection only, no tests executed).

## Noticed, not done

- `test_r1_sampler_stop_...` and `test_r4_vram_probe_...` (same file) keep `elapsed < 0.2` bounds of the same wall-clock class; they have not failed.
- S2 thread-double exposure above; a double that models a process exit (recovering an ended thread's claim) would close it.
- mypy on `tools/ci/tests/test_workflow_and_assert.py` reports 6 errors at lines 17-52 (unresolved `ci_helpers`, yaml `Any`), all in lines this change did not touch.

## Handoff

- **Current status:** done; all three causes fixed in tests and CI sharding, production unchanged; not committed. Changed: `.github/workflows/ci.yml`, `tools/ci/tests/test_workflow_and_assert.py`, `tests/cli/test_fix3x2_findings.py`, `tests/concepts/test_s3_overlap.py`, `tests/concepts/c_helpers.py`, `tests/stages/stage_helpers.py`, `tests/storage/test_writer_authority.py`, this file (new). `tasks/active/T-CIFIX-1205B.md` restored to HEAD.
- **What was already done:** root causes (1)-(3) with evidence above; fixes in the CI workflow, its checker and four test files; a production regression test.
- **What the next agent must do:** PM: review the diff, commit, and run CI on both runners (the split shard's real Windows durations are not measured until then).
- **What must not be repeated:** do not loop `test_resume` on an idle machine expecting a repro (20/20 pass); the delay probe is the reproduction. Do not raise the step timeout for the profile shard.

Cost: about 110 tool calls, about 3 h 45 min wall (mostly test-slot waits and the 27-min concepts suite).

## Review 1

**Step 0 (approved)**

- Unknowns: shard membership, omission detection, bounded prefetch ranking, fatal worker claim recovery, and mypy baseline.
- Questions: none.
- Plan: compare the diff with the CI log, run focused Windows CPU checks and up to three probes, and record blocking findings.

**Verdict FAIL** (R-031, R-040; decisions 75–77, 613, 721). F1 blocks acceptance. F2 is a coverage limit.

- **F1 · P2 · The workflow checker misses extra deselections.** In scratch YAML, replace `skip=()` with `skip=(--deselect tests/profile/test_config_key_effect.py)`. The checker still passes (1 passed), and the resulting pytest selection drops all 28 tests in that file (1,430 → 1,402). The checker should reject this omission. Minimal fix is to verify the complete construction of the deselect arguments and permit only the files in `SPLIT_FILES`. Removing `test_schema_export.py` from the heavy shard while keeping its configured deselection correctly fails at line 148. [Checker](../../tools/ci/tests/test_workflow_and_assert.py#L135) · [Workflow](../../.github/workflows/ci.yml#L252)
- **F2 · P3 · The custody test describes a broader sequence than it exercises.** Run `test_a_fenced_worker_claim_is_recovered_once_its_process_has_exited` and inspect its child. The child explicitly abandons its authority, closes, and exits successfully. The first parent check happens after the child exits. This proves post-exit reclamation of the retained worker claim. The test description also claims refusal while the child is alive and connects the result to the fatal S3 path. Scope the description to custody reclamation. [Custody test](../../tests/storage/test_writer_authority.py#L493)

**Research evidence.** Source-verified the Bash selection and the two-OS, two-Python matrix, the prefetch ranking and bounded close, and the custody state transitions. CI log `ci-47536016707-failed.log` lines 103–117, 260–267, 363–364 and 421–423 show the unsettled claim, 0.266 s close and the two step timeouts. Windows collection matched every unsplit node ID to the split union (1,430 + 591 + 596 = 2,617). Recall queries were `shard`, `fenced worker`, and `CI shard whole suite exactly once worker custody recover fenced process exit`. [CI syntax note](../../docs/note/N099-github-actions-ci.md) · [Prefetch release](../../src/curation/storage/layer.py#L803) · [Recovery](../../src/curation/storage/authority.py#L296)

**CPU checks.** Project `.venv`, Windows Python 3.12, worktree `src`. Used `python -B tools/agent-workflow/test_slot.py -- python -X faulthandler -m pytest -q -p no:cacheprovider` with a worktree basetemp. With `-n 2`, workflow checker 15 passed, CLI and writer authority 62 passed, concepts overlap plus `test_info_tree`, `test_s3_keyword_sources` and `test_reference_discovery` 43 passed. Stage importers `test_adopt_decode_pass`, `test_facts`, `test_index_and_resume` and `test_adopt_minimum_fact` gave 80 passed and one 264-character path failure. The failing test passed alone with serial pytest and the shorter resulting path. `python -B -m mypy --platform win32` and `--platform linux` on both the worktree file and `git show main:<path>` scratch copy reproduced the same six errors at lines 17, 30, 35, 44, 49, 52. Scoped `git diff --check` passed.

**Configuration audit.** `runtime.teardown_timeout_s` stays at 5 for existing helper callers. `test_resume` supplies 60 there and for `concepts.run.worker_stop_s` as test-only headroom. The prefetch event wait is test-only and bounded to five seconds. `SPLIT_FILES` is CI-only and its omission guard has F1. No profile keys or profiles changed. Config sweeps, standalone `test_config_key_effect`, digest-pin suites, Linux and Python 3.11 execution, and hosted CI were `not_run`. The evidence-hash and JSON-depth files are absent.

**Current status** REVIEWING, FAIL. **What was already done** Three probes, focused suites and baseline mypy comparison. **What the next agent must do** Fix F1 and append this section to the task file. The `codex-review` allowlist rejected the append tool. **What must not be repeated** The six baseline mypy errors need no fix under this brief. Git has the seven scoped edits and the untracked task file. This review made no Git changes.

## Fix round 1

- F1 is must-fix (lost tests); F2 is a P3 coverage limit, addressed by the requested docstring correction. R-031, R-040; decisions 75–77, 613, 721.
- Research: review above, workflow, checker, current diff, and custody test read. No external API or runtime configuration changed.
- Before fix: three new cases failed with `DID NOT RAISE AssertionError` on extra `--deselect`, `-k`, and `--ignore`.
- The guard now verifies the complete non-comment shard script and existing tree/split equality. The custody docstring states only post-exit recovery.
- Checks: `test_slot.py -- python -X faulthandler -m pytest -q -p no:cacheprovider -n 2 tools/ci/tests tests/storage/test_writer_authority.py --basetemp=.tmp/bt1205`: **326 passed**. Three scratch-copy mutants killed: remove script check (3 failures), ignore initial skip assignment (1 failure), ignore extra `-k` (1 failure). Project Python, worktree `src`, CPU; import origin verified.
- Ruff check: `All checks passed!`; ruff format --check: `2 files already formatted`. Mypy win32 then linux: each `Found 6 errors in 1 file (checked 2 source files)`, the six pre-existing checker errors at lines 17–52; no new errors.
- Configuration audit: CI split file selection is CI-only/test-only; validated by exact script and tree/split equality, negative extra selection tests, and existing split coverage checks. No runtime configuration, profile, or operational literal changed; example profile and runtime override/refusal tests not applicable.
- Limits / not_run: F2 tests recovery after exit, not refusal during the child's lifetime. Hosted CI, Linux execution, GPU, profile/config sweeps, and digest-pin suites not run (outside scope). Full Git status was denied because it encountered protected `.secrets/README.md`; scoped status shows the workflow, checker and storage test modified, with earlier task edits also present. No commit.
- **Current status:** fixes complete, focused checks green. **What was already done:** review appended, guard and description fixed, tests and mutants run. **What the next agent must do:** review and integrate; run hosted CI. **What must not be repeated:** baseline mypy errors and pre-fix negative reproduction.

Cost: approximately 19 tool calls, 5 minutes wall time.

## Worker completion

- [x] **Changes:** Appended Review 1 verbatim; guarded the complete CI shard script against extra selections; corrected the custody test docstring.
- [x] **Checks:** 326 tests passed; three mutants killed; ruff and format passed; both mypy platforms reported only the six documented baseline errors.
- [x] **Cleanup:** Removed the owned test and mutation scratch trees and scripts; no commit made.
- [x] **Remaining:** Review and integrate the changes and run hosted CI; the custody test does not cover refusal while the child is alive.
