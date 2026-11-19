# T-CISHARD: CI hang on ubuntu Python 3.12 and parallel test shards

Kind: code. R-IDs: R-040, R-031; decisions 75-77, 338. Branch `cish` (uncommitted).

## Evidence from the PM

- CI run 44422121438 (commit `5d0a6ab`): windows 3.11, windows 3.12 and ubuntu 3.11 green; ubuntu-latest Python 3.12 (job 135217487704) cancelled at the 45-minute job timeout.
- On ubuntu 3.12 `Tests of experiments/aesthetic` started 00:09:37Z and never completed (> 11 min); ubuntu 3.11: 25 s; windows 3.12: "225 passed, 11 skipped in 26.38s". The job log is unretrievable, so the hanging test is unknown.
- Per-job wall time: 27 to 37 min for green jobs (sequential steps). The stub holds no per-step durations; shards are balanced by collected test counts instead (below).

## Step 0

Unknowns: (1) which test hangs (no log, no Linux here); (2) per-step durations (not recorded); (3) whether a step-level timeout leaves later `!cancelled()` steps running (documented behaviour assumed, `not_run`). No blocking question; continued per the brief. Plan: read every aesthetic test/helper for unbounded waits and rank; bound those; split `ci.yml` into `checks` + sharded `tests` jobs with `faulthandler_timeout` and `timeout-minutes`; adapt `tools/ci/tests`; run test sets; mutants. Finish line: sets green, lint/mypy clean, mutants killed.

## Configuration impact

No profile key, pipeline setting, model, threshold or deployment value changes. The new numbers (step `timeout-minutes: 20`, job limits 30) live in the workflow (CI timeouts, `configurable` in the workflow, validated by `test_every_hang_is_bounded_without_pytest_faulthandler_timeout`); no `faulthandler_timeout` and no `FAULTHANDLER_TIMEOUT_SECONDS` exist any more (QA round 2). Test helper timeouts are `test-only`. Configuration audit: no configuration change, so no audit rows; no hidden default, no source literal for a deployment choice.

## RCA (candidates ranked; the cause is NOT proven)

Linux cannot run here (no WSL, no Docker): every Linux conclusion is `not_run`. The log of the hung job does not exist.

| # | Candidate | file:line | Evidence | Verdict |
|---|---|---|---|---|
| 1 | Unbounded wait on a child's pipe: `child.stdout.readline()` blocks forever if the child never prints `held` and keeps its stdout open (an import or lock stall) | `experiments/aesthetic/test_locking.py:74` (before the change) | Only unbounded blocking call in the directory that depends on a subprocess; this is the first CI run of the POSIX `flock` branch and of the kill tests on Linux | Most likely class of the hang; unproven. Fixed to a bounded read |
| 2 | `server.shutdown()` blocks forever when the `serve_forever` thread is not running (its `__is_shut_down` event starts unset); same sites in 5 test files | `test_locking.py:178` (kill test, fixed), `test_config_effect.py:106`, `test_dataset_fetch.py:79`, `test_qjudger_client.py:148`, `test_score_cli.py` (torch, skipped in CI) | stdlib `socketserver.BaseServer.shutdown` semantics; every double in `finally` | Possible; the whole class is fixed (QA round 1): all 6 sites use `bounded.stop_server` (kill test, `test_config_effect`, `test_dataset_fetch`, `test_qjudger_client` x2, `test_score_cli`); the two `holder.join()` calls (`test_locking`, `test_qjudger_client`) are `join(60)` plus an assertion. Grep of `experiments/aesthetic/` for `readline|wait(|join(|get(|communicate(|result(|recv(` found nothing else unbounded: the remaining `wait(`/`communicate(` carry timeouts, `test_locking.py:64` is the child's own `stdin.readline()` (the parent writes then kills it in `finally`), `qjudger_client.py:149` `future.result()` runs after the pool exit |
| 3 | Kill test waits that sum above the observed 11 min: `stalled.wait(120)`, `communicate(timeout=60)` x2, up to 10 reruns of `subprocess.run(timeout=180)` | `test_locking.py:152-177` | All bounded individually; worst case about 33 min, which fits a job that ran to its 45-min limit | Possible if the resume is refused or slow on Linux; not a pure hang |
| 4 | Total-deadline watchdog of `curation/vlm/transport.py` (`shutdown` + `_socket.socket.close`) on Linux | `src/curation/vlm/transport.py:121-134` | Documented "Linux not_run"; but `tests/vlm` passed on Linux and urllib3's read backstop (2x timeout) bounds every read | Unlikely; out of scope (`src/`) |
| 5 | `flock` between threads of one process, `fcntl` double with patched `sys.platform`, `os.open` monkeypatch | `test_locking.py:192-297`, `locking.py:54-86` | `flock` is non-blocking (`LOCK_NB`), every wait is a bounded polling loop | Ruled out by reading |
| 6 | fork, multiprocessing, xdist interaction, file lock held by a killed child | whole directory | no `fork`/`multiprocessing`; fds are close-on-exec; SIGKILL releases `flock` at once; xdist uses the same `-n 2` as the green runs | Ruled out by reading |

Not found by reading: a deterministic Linux 3.12 only blocking path. The CI change below makes the next occurrence fail instead of cancel: the bounded helpers turn a hang into a `TimeoutError` naming what was awaited, and a step over 20 min is ended with its log kept; every pytest interpreter runs under `python -X faulthandler` (a crash dumps stacks; no timer). **The PM verifies with the next CI run.**

## Fix (what changed)

- `experiments/aesthetic/bounded.py` (new): `read_line(stream, timeout)` and `stop_server(server, thread, timeout)` turn a would-be hang into `TimeoutError`; `test_bounded.py` tests both. `test_locking.py` uses them at the pipe read and at the kill test's server stop.
- `.github/workflows/ci.yml`: see the shard plan.
- `tools/ci/tests/test_workflow_and_assert.py`: adapted to two jobs; new `test_every_hang_is_bounded_and_fails_with_a_dump`, `test_the_shards_cover_the_whole_suite_once_through_the_slot_limiter`.
- `docs/test-plan.md` CI paragraph. `tools/ci/gh_ci.py` unchanged: it waits for the run and reads the run-level `conclusion`, which aggregates every job (it never listed jobs), so more jobs need no change.

## Workflow diff and shard plan

Job `checks` (one per OS, Python 3.12): visibility check, install, lint, mypy, drift, doc checks (steps unchanged). Job `tests`: matrix os x python (3.11, 3.12) x shard; each shard installs the CPU profile and runs its trees as separate pytest sessions (`python -X faulthandler -m pytest`, `-n 2`, `test_slot.py`, basetemp per tree), all trees run even after a failure, the step ends with the failing status. Jobs: 4 x 5 + 2 = 22 (was 4).

| Shard | Trees | Collected tests (Windows) |
|---|---|---|
| profile | tests/profile, embedding_eval, apply | 2250+60+125 = 2435 |
| agent-workflow | tools/agent-workflow/tests | 2368 |
| fit-vlm | tests/fit, vlm, tools/ci/tests | 1260+920 = 2180 + 286 |
| data | tests/ground_truth, gpu_pass, storage, decision | 660+713+636+276 = 2285 |
| pipeline | tests/concepts, review, dedup, flags, router, stages, export, cli, experiments/aesthetic | 532+488+243+252+285+341+123+110+388 = 2762 |

Expected wall time (ESTIMATE from the 27-37 min per sequential job, assuming about 5 min of install and lint and test time proportional to the count): install 3-4 min + largest shard 20-23% of about 22-32 min = 5-7 min, so about 9-12 min per job, whole run about 12 min instead of 37 (the runner queue may add time: 22 jobs against the plan's concurrency limit). Not measured.

Conflict resolved (QA round 2): footer rule 6 forbids pytest `faulthandler_timeout`; the first PM brief ordered it for CI, which was a PM error recorded in LESSONS_LEARNED. The footer wins: the option and its env variable are removed, the workflow runs `python -X faulthandler -m pytest`, and `test_every_hang_is_bounded_without_pytest_faulthandler_timeout` refuses `faulthandler_timeout` and `dump_traceback_later` anywhere in `ci.yml`. Mutant M5 (the option put back into the run line, scratch copy) is killed by that test (1 failed). Round 2 results: `tools/ci/tests` 286 passed, 0 skipped; ruff check and format clean (14 files); mypy and `--platform linux` clean (586 files).

## Test results

All on Windows through `test_slot.py`, `-n 2`, `-rs`, base temp `.tmp/cish/bt`.

| Command | Result |
|---|---|
| `tools/ci/tests` | 286 passed, 0 failed, 0 skipped (an earlier run: 1 failed = my own assertion counting comments, fixed) |
| `experiments/aesthetic` | 383 passed, 5 skipped, 0 failed. Skips: test_datasets.py:39 label files absent; test_judge_pilot.py:343 symbolic links unavailable (x2); test_qjudger.py:69 upstream source absent; test_v25_head.py:37 checkpoint absent |
| `ruff check` (changed files, `tools/ci`) | All checks passed! |
| `ruff format --check` | 17 files already formatted (after formatting two files) |
| `mypy` and `mypy --platform linux` | Success: no issues found in 586 source files (both) |

`not_run`: every Linux behaviour (the workflow itself, the aesthetic step, `flock` kill tests) until the next CI run; the YAML matrix-object syntax (`matrix.shard.trees`) and step timeout semantics are verified by parsing only (`yaml.safe_load` in the tests), not by GitHub; configs sweep, `tests/profile/test_config_key_effect.py`, digest-pin suites (no profile key or hash input changed); `tools/agent-workflow/tests` (no test there reads `ci.yml` or `gh_ci.py`, checked by grep).

## Mutants (scratch copy `.tmp/cish/mut`, real files untouched)

| Mutant (changed line of `bounded.py`) | Killed by |
|---|---|
| `if reader.is_alive():` -> `if False:` | `test_read_line_returns_a_line_and_times_out_on_a_silent_stream` |
| `if stuck or thread.is_alive():` -> `if thread.is_alive():` | `test_stop_server_stops_a_running_server_and_fails_on_one_that_cannot_stop` |
| `stuck = stopper.is_alive()` -> `stuck = False` | same test |

QA round 1, M4 (newly bounded call site): `stop_server(server, thread, 30)` -> `stop_server(server, thread, 0)` in a scratch copy of `test_dataset_fetch.py`: killed by `test_download_extract_budget_and_server_double` (1 failed, 4 passed). Round 1 results: `experiments/aesthetic` 383 passed, 5 skipped (same skips), ruff check and format clean (61 files), mypy and `--platform linux` clean (586 files); `.tmp/cish` removed.

A first run survived all three only because the scratch run imported the worktree copy (cwd); rerun from the scratch directory: 3 of 3 killed.

## Noticed, not done

- (Done in QA round 3, no longer open.) The `api` fixture of `tools/ci/tests/test_workflow_and_assert.py` now stops its server through a local `_stop_server` (same logic as `bounded.stop_server`, local because `tools/ci/tests` must not import from `experiments/`): a stuck `shutdown` or thread raises `TimeoutError`. `tools/ci/tests` 286 passed, 0 skipped; ruff check and format clean (14 files); mypy and `--platform linux` clean (586 files). Mutants: none needed (test-only helper, a copy of the helper already killed three mutants in `test_bounded.py`).
- `src/curation/vlm/transport.py` Linux half of the deadline watchdog is still `not_run` (candidate 4).

## Handoff

**Current status:** code and workflow changes complete and uncommitted in worktree `cish`; Windows tests, lint and mypy green; Linux `not_run`; hang root cause not proven (ranked table above).
**What was already done:** RCA by reading; `bounded.py` helpers with tests; workflow split into `checks` + 5 shards x 4 jobs under `python -X faulthandler`, step timeout 20 min, job limit 30 min; workflow tests adapted; docs line; 3 of 3 mutants killed; `.tmp/cish` removed.
**What the next agent must do:** the PM commits, then runs `python tools/ci/gh_ci.py run`; if a job hangs, read the failed step's log (it now fails at 20 min with its log kept, or earlier with the `TimeoutError` of a bounded helper) and fix that test; check the 22-job queue time and rebalance shards from real step durations.
**What must not be repeated:** do not skip a test on Linux to hide a hang; do not run the full suite in the worktree; do not re-derive the candidate table (Linux was not available, so only a CI run can promote a candidate).
