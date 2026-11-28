# T-TESTHYG2: the `storage-` thread leak that failed the moto session teardown on `d657bd7f`

Kind: code (tests only). R-IDs: R-031; decisions 75, 77, 288. Step 0: not applicable (defect revealed by the PM's suite, fixed unasked, decision 77).

## 1. Measured culprit

PM log `.tmp/pm-state/suite-src-0947.log` line 178: `moto_endpoint` (session fixture, `tests/storage/storage_fixtures.py:64`) saw a live `storage-*` thread at the end of worker gw1. The fixture runs once, so it names the last test of the worker, never the cause.

Measurement 1 (scratch plugin `.tmp/T-TESTHYG2/leakplug.py`, names every test after which a `storage-*` thread is alive; single process, `tests/vlm tests/fit tests/ground_truth`, 3062 passed, 20 min, log `run1.log`): six hits, all in `tests/ground_truth` and all tests that use the module-scoped `world` fixture (`tests/ground_truth/conftest.py:50`, closed at module end). They are live module fixtures, not leaks. T-KWREFIT files (`tests/fit/test_kwrefit_exclusions.py`, `tests/ground_truth/test_vlm_label_exclusions.py`) open every store in `try/finally`; `vlm_label_exclusions_cli.py` closes on every outcome. **T-KWREFIT is not the cause.**

Race probe (`.tmp/T-TESTHYG2/probe_race.py`: open a posix `Storage`, use both pools, `close()`, look at once): `rounds=300 load=0 alive_right_after_close=0`. The window between a worker's last `notify_all` (`pool.py:407-413`) and its return exists but was not observed. The loaded probe (4 spinning threads) was stopped for time: `not_run`.

Measurement 2 (the per-test guard that this task adds, `tests/conftest.py`, baseline taken after module and session fixtures, so live fixtures are not blamed), `-n 2`:

- `tests/flags` (`run4.log`): 10 errors, all `tests/flags/test_t030p3_chain.py` (`test_l0_an_early_shard_of_another_profile_is_the_first_refusal_at_every_depth`, `test_a_redone_early_shard_makes_the_election_stale_and_the_chain_recovers_in_order`, `test_l2_...`, `test_l3_...`, `test_l4_...`, `test_l5_...`, `test_an_input_replaced_while_the_election_reads_...`, `test_a_lazy_root_under_an_eager_profile_and_the_reverse_are_stale_never_mixed`, `test_i8_...`, `test_r3_the_late_pass_is_refused_before_any_worker_starts_...`), message `the test left pool worker threads alive ...: ['storage-read_1' ... 'storage-write_4']; they ended only after gc.collect(): the pool is unreachable but was never closed`. Cause: `fx.Lazy(root)` (`tests/gpu_pass/t030p3_fixture.py:122`) opens its store through `s5_store` -> `stage_helpers.open_store` and no test closes it; a `pytest.raises` traceback keeps the store in a reference cycle, so the eight workers live until a later collection. **These are the leaking tests**, pre-existing (the file is older than T-KWREFIT and H2 closed only `early_store`). When the cyclic garbage is still uncollected at the end of a worker, the session fixture fails: that is the gw1 error. Which of them ran on gw1 is not recoverable from the log (`-n 2` distribution); that the same class fails with the same names is measured.
- `tests/gpu_pass` (`run5.log`): 5 more errors of the same class: `test_gpu_pass.py::test_a_failed_model_load_commits_nothing_and_a_rerun_completes`, `test_gpustart_fix1.py::test_the_pass_timing_after_a_settle_past_stop_plus_c_is_written_through_the_real_pool`, `test_spawn.py::test_a_hard_crash_loses_only_the_shard_in_progress_and_a_rerun_resumes`, `test_spawn.py::test_a_hung_worker_is_killed_after_the_shard_timeout_and_the_pass_fails_cleanly`, `test_download.py::test_with_downloading_off_the_pass_stops_before_any_worker_or_gpu_read` (`build_decoded` returns an unclosed store). One of the five said `still referenced after gc.collect()` (a store held by a live reference: `test_gpustart_fix1.py:282` opens its own `Storage.open`; see section 3).
- `tests/storage` (`run3.log`): clean for the guard; one flaky failure, section 5.

## 2. Class audit

| Place | Opens a store | Closed on every outcome | Verdict |
|---|---|---|---|
| `src` (AST scan `.tmp/T-TESTHYG2/audit_open.py`, 25 call sites) | `Storage.open` / `open_read_only` | 23 in `try/finally`; `cli/main.py:_timings` closes on the error and the normal path (not a `finally`, no leak); `fit/cal_inputs.py:_open_run_store` returns the store to its caller | no production leak found; no src change, no red-first src test |
| `tests/stages/stage_helpers.py:open_store` (root of `s5_store`, `build_decoded`, `fx.Lazy`) | yes, returned to tests that drop it | no | **leak**: fixed by `owned_stores.own` |
| `tests/flags/test_t030p3_chain.py`, `tests/gpu_pass/test_t030p3_*` (`fx.Lazy`) | via `stage_helpers.open_store` | no | **leak**, fixed through the owner |
| `tests/gpu_pass/gp_helpers.py:build_decoded` and its callers | via `open_store` | no | **leak**, fixed through the owner |
| `tests/ground_truth/conftest.py` `world`, `store` | own `try/finally` | yes | clean |
| `tests/fit/fit_helpers.py:fit_open_store` callers | `try/finally` in `test_kwrefit_exclusions.py` | yes | clean |
| 16 helper factories listed by the scan (`audit_tests.txt`) | return a store | their callers close or the guard now measures | covered by the guard |

## 3. Changes

- `tests/pool_threads.py` (new): `leaked_since(before)` returns a message naming the surviving `storage-*` / `flags-input*` workers, with a bounded join (5 s, test-only) so the worker's return after its last notify is not a failure, and tells "ended after `gc.collect()`" (never closed, unreachable) from "still referenced".
- `tests/owned_stores.py` (new): `own`, `mark`, `close_since`: stores a helper opened for a test are closed when the test ends, on every outcome; module and session fixtures are before the mark and untouched.
- `tests/conftest.py`: autouse `_a_test_leaves_no_pool_thread_alive`: mark, yield, `close_since`, then the guard; the failing test is the one that caused the leak. Cost: two `threading.enumerate()` calls per test.
- `tests/stages/stage_helpers.py:open_store`: registers the store with `owned_stores.own`.
- `tests/storage/test_pool_thread_guard.py` (new, 10 tests): clean case, open store named / closed store clean, unreachable-unclosed store told apart, foreign `BoundedPool`, race tolerance, baseline thread ignored, `close_since` mark and failure semantics.
- The `moto_endpoint` end-of-session assertion stays as a backstop.

## 4. Checks

Current attempt: fixed the foreign-pool assertion to match the stable prefix; worker index depends on scheduling. Next: run the guard and split the wider set within the time limit.

Guard set: 9 passed in 5.47 s. `tests/flags`: 277 passed in 115.46 s, no teardown errors. Both used the limiter, `-n 2`, `.tmp/b`; next is `tests/gpu_pass`.

`tests/gpu_pass`: 1013 passed, 19 skipped, 7 warnings in 550.74 s, no teardown errors. Same limiter, interpreter, flags and basetemp. `tests/stages`, `tests/storage` (other than guard), and mutants: not_run, step budget exhausted. The previously recorded set 3 remains applicable: only the guard's test assertion changed since that run.

QA turn 2: stages first run: 9 failed, 375 passed, 1 skipped, no guard or teardown errors (152.61 s). Two weak-reference assertions exposed the owner's strong references after explicit close; seven child-process tests exposed `stage_helpers` importing `owned_stores` without `tests/` on the child's import path. Changed the registry to weak references and made the test helper add that path for subprocesses; retained references to owner-test doubles. Rerun pending. Earlier runs preceded this owner change and are not evidence for the final bytes.

QA turn 2 final results, Windows unit tests, project venv, `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree TEMP/TMP: `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 --basetemp=.tmp/b <set>`: stages 384 passed, 1 skipped in 137.17 s; storage 752 passed, 4 skipped, 1 failed in 200.04 s; flags 277 passed in 143.98 s; the five named gpu_pass leak tests in section 1, 5 passed in 19.98 s. No guard or teardown errors in these runs; the nine guard tests passed in storage. Storage failure is `test_map_unit_tickets.py::test_an_admitted_unit_never_runs_after_its_window_expired_across_a_drain[read-ahead]`: `_SubmitPark.resume.wait(PARK)` expired and `park.timeouts` contained `submit park`; this is the same previously observed harness timing failure, not a proven product failure. Its scheduling cause is not resolved. Full gpu_pass and set 3 results above precede the owner change; only the five previously leaking gpu_pass cases were rerun after it.

QA turn 3: the read-ahead test alone passed with the guard (1 passed, 1.12 s) and with the guard removed in a scratch copy of root conftest (1 passed, 1.00 s), both through the limiter. The latter used `-p unguarded --confcutdir=tests/storage`; scratch copied the root conftest except its guard fixture. The equal outcomes are consistent with a load-sensitive timing harness; the exact scheduling cause is unproved. `git log --all --oneline -- tests/storage/test_map_unit_tickets.py` lists `0945f510` and `dfc0ba67` but does not document an earlier failure. Search of `tests/ground_truth`, `tests/fit`, `tests/vlm` for the three module names found the direct importer `tests/ground_truth/test_keyword_review.py` and a comment in `tests/ground_truth/conftest.py`; no other importer.

QA turn 3 final: on the revised owner, the limiter command `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 --basetemp=.tmp/b <set>` yielded `tests/gpu_pass`: 1013 passed, 19 skipped, 7 warnings in 373.30 s; `tests/ground_truth/test_keyword_review.py`: 17 passed in 6.43 s. Both had zero guard and teardown errors. The original complete storage run remains 1 failed; the individual comparison does not turn it green.

Scratch-copy mutants, each once through the limiter with `-p mutant_plugin -p no:cacheprovider -q --basetemp=.tmp/b tests/storage/test_pool_thread_guard.py`, `PYTHONPATH` beginning with the corresponding `.tmp/t/mutants/<case>`: `no_close` killed (2 failed, 7 passed, 1 teardown error); `zero_mark` killed (1 failed, 8 passed); `zero_join` killed (1 failed, 8 passed). The plugin loads only the altered scratch module; failures are mutation evidence. Ruff, format and mypy on the three changed files: `All checks passed!`, `3 files already formatted`, `Success: no issues found in 3 source files`.

Windows static checks on the changed files: `ruff check` output `All checks passed!`; `ruff format --check` outputs `7 files already formatted` and `1 file already formatted`; `mypy` outputs `Success: no issues found in 7 source files` and `Success: no issues found in 1 source file` (the first group included an unchanged storage fixture; the second covered the remaining changed helper). The test slot is occupied by other worktrees; the guard command is waiting.

Merged tree `4ec4364b`, Windows, project venv, `PYTHONPATH` points to this worktree (`curation.__file__` verified). Test commands use `test_slot.py`, `-n 2`, separate worktree basetemps.

- Guard set: **1 failed, 8 passed**. `test_a_bounded_pool_of_another_owner_is_named_too` expects `flags-input_1`, but the guard reported the live `flags-input_2`; worker identity varies with scheduling. Fix required.
- Windows static checks on the seven changed test files: `ruff check`: `All checks passed!`; `ruff format --check`: `7 files already formatted`; `mypy`: `Success: no issues found in 7 source files`.
- Wider set `tests/flags tests/gpu_pass tests/stages tests/storage`: interrupted at 41% after four failures appeared; pytest printed no failure details. Result incomplete, no claim on teardown.
- `tests/ground_truth tests/fit tests/vlm`, `-x`: 153 passed, 1 failed, 1 error; Windows path lengths of 262 characters exceeded 259. Retried using `.tmp/c`: **3062 passed, 3 skipped, 643.17 s**. This exceeded the brief's 10-minute limit by 43 seconds.
- Mutations: not_run, pending implementation command and fix. Linux checks: not_run, Windows environment only.

## 5. Noticed, not done

- `tests/storage/test_map_unit_tickets.py::test_an_admitted_unit_never_runs_after_its_window_expired_across_a_drain[read-ahead]` failed once under `-n 2` (`['submit park'] == []`, line 222) and passed 3 of 3 alone: a timing-window flake of an existing test, not touched.
- `tests/stages/test_reference_listing.py::test_names_change` / `test_nested_shown` fail in this worktree only: the key path is 261 characters (Windows limit 259) because the worktree path plus `tmp_path` is long; environmental.
- I wrote the first tracked-file edits through scratch Python scripts under `.tmp/T-TESTHYG2/` (`edit_conftest.py`, `edit2-5.py`) instead of Edit/Write: a process slip against the brief (the shell guard did not catch it); the result is the same bytes as an Edit, and every later edit used the Edit tool.

## 6. Configuration impact and audit

Configuration impact: none. Only test code changes; no profile key, schema, model, device, path, timeout or retry of the product is touched or added.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override and refusal test | Class |
|---|---|---|---|---|---|
| `GRACE_S = 5.0` (join window of the guard) | none (test harness) | the `grace_s` parameter, tests pass `1.0` and `5.0` | none | `test_pool_thread_guard.py` race and leak tests | test-only |
| `POOL_THREAD_PREFIXES` | none | names the worker threads `BoundedPool` gives (`storage/layer.py:176-183`, `flags/inputs.py:126`) | none | foreign-pool test | artifact-bound |
| `SHORT_GRACE_S = 1.0` | none | tests only | none | the same tests | test-only |

Audit evidence: the guard set passes within storage, exercising the race, leak, owner and foreign-pool tests named above; all three targeted mutants were killed. No runtime value or profile key changed. Weak-reference ownership and subprocess import path are test-only lifecycle and test-discovery behavior, validated by the guard, stages, GPU-pass and keyword-review runs above; no profile, override or refusal applies. The earlier storage run has one load-sensitive timing failure; the individual test passed both with and without the guard.

## Completion report

QA turn 3: read-ahead comparison passed with and without the guard; the earlier full storage run still has one timing failure. On the revised owner, GPU-pass passed 1013 tests with 19 skipped and the sole relevant set 3 importer passed 17 tests. Earlier stages passed 384 with 1 skipped, flags 277, and three mutants were killed. Full evidence and audit are in sections 4 and 6. Scratch paths `.tmp/b`, `.tmp/t`, `.tmp/c`, `.tmp/T-TESTHYG2-run` remain after prior host-guard denials; no retry. No Git writes, GPU or network calls. Git previously reported restricted `.secrets/README.md` missing; it was not accessed or changed.

## Handoff

- **Current status:** TESTING; the full storage run has one timing failure, with the individual comparison passing both ways.
- **What was already done:** Stages, flags, revised-owner GPU-pass and the set 3 importer passed; three mutants killed; storage had no guard or teardown errors.
- **What the next agent must do:** Review the load-sensitive storage failure and decide whether to rerun the full storage set; PM removes listed scratch safely.
- **What must not be repeated:** Do not attribute the storage timeout to the guard without evidence, raise a timeout, retry policy-denied cleanup, or traverse links.
- **Lessons learned:** Test ownership must permit explicitly closed stores to be collected; subprocesses need their own test-helper import path.

## Worker completion

- [x] Changes: Fixed the worker-name assertion, changed the test store registry to weak references and fixed helper imports in subprocesses; updated this record.
- [x] Checks: Stages 384 passed, 1 skipped; storage 752 passed, 4 skipped, 1 failed; read-ahead passed once with and once without guard; flags 277 passed; gpu_pass 1013 passed, 19 skipped; keyword-review 17 passed; three mutants killed; Ruff, format and mypy passed. Details in section 4.
- [x] Cleanup: `.tmp/b`, `.tmp/t`, `.tmp/c` and `.tmp/T-TESTHYG2-run` remain; prior inspection or cleanup was blocked by the host guard. No test command started by this attempt remains running.
- [x] Remaining: The full storage run has one load-sensitive timing failure despite both individual comparisons passing; PM to review and remove listed scratch. No green full-storage claim.

