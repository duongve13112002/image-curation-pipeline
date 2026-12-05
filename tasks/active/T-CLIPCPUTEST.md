# T-CLIPCPUTEST

## Task brief
- Goal: R-040, decisions 702/705: repair the opt-in CPU smoke harness using production cache preparation, spawned pinning and teardown; no model load in this task.
- Scope: `tests/gpu_pass/test_mistral_embedding.py` and this file. Step 0 approved; implementation command given. Cost: CPU test execution only; no paid calls.
- Responsible role: assigned implementer; model/effort not specified. Current status: IMPLEMENTING.
- Constraints: project interpreter, test slot, no GPU/network/install/model load, no commit; PM owns live rerun.
### Research required before code
Production cache lifecycle, test and prior task records; real-model marker audit.
### Configuration impact
Test-only harness; no runtime settings, schema or profiles change. Existing cache root and model artifact paths are used as test inputs; process lifetime and fixture constants are test-only.
## Step 0
- Unknowns: spawn imports, cache containment, worker failure and teardown; preserve origin and numerical assertions.
- Questions: none unresolved; use the specified production helpers and labelled double.
- Plan: inspect lifecycle and marker users; implement spawned harness; run CPU tests, mutants and static checks. Finish when requested checks pass or report exact limits.
## Steps
- Research: production parent creates and verifies modules, worker pins before model load, parent removes after worker exit. Root cause is a must-fix because it blocks the brief goal.
- Implemented a shared spawn/pin/teardown harness and a labelled adapter double. Targeted test: 62 passed, 7 skipped; full GPU-pass CPU suite running.
- Four scratch mutants killed: omitted pin, wrong cache layout, omitted teardown, wrong embedding shape. Two initial collection attempts failed due to scratch helper imports; corrected without counting them.
- GPU-pass suite through `test_slot.py`, `pytest -p no:cacheprovider -q -n 2 --basetemp .tmp/clipcputest/suite tests/gpu_pass/`: 1141 passed, 26 skipped, 10 failed in 387.63s; 9 reported 260 characters vs Windows limit 259, one StorageError. Rerun of those 10 using shorter `.tmp/c/p`: 10 passed in 35.58s. Initial short-path rerun did not start: missing parent directory; created it and reran.
- Static final bytes: `ruff check tests/gpu_pass/test_mistral_embedding.py`: `All checks passed!`; `ruff format --check` on the same file: `1 file already formatted`; `mypy --platform win32` and `--platform linux` on the same file: each `Success: no issues found in 1 source file`.
## Completion report
- **Work completed:** shared parent preparation, spawned pin/load and parent teardown; labelled spawned double verifies cache environment, separate PID and cleanup. Original live numerical and module-origin assertions remain.
- **Result and evidence:** unit/mock-contract targeted `test_slot.py -- <project-python> -m pytest -p no:cacheprovider -q --basetemp .tmp/clipcputest/target tests/gpu_pass/test_mistral_embedding.py`: 62 passed, 7 skipped; full suite and targeted rerun above. Four mutants killed via slot (`.tmp/clipcputest/mutant{0..3}/test_mutant.py::test_cpu_smoke_spawned_cache_harness`, isolated scratch copies below 0.001 GB). Static checks above.
- **Important changes and reasons:** return arrays and child wall/peak RSS through a pipe; wait for exit before deleting cache. No runtime source or profiles changed.
- **Problems, risks and remaining work:** initial suite path too long; 10 failed cases all pass on shorter path. The whole suite was not rerun with the shorter path. Live model, GPU, network, downloads and paid calls `not_run` by brief. PM must run the live smoke after merge. Research evidence lacks the specified rerun section in this checkout. Scratch cleanup was blocked by the `write_guard` hook; `.tmp/clipcputest` and `.tmp/c` remain, with test-created reparse points in the former; PM must clean them without following links.
### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Lifecycle | `src/curation/gpu_pass/run.py`, `worker.py`; `tasks/active/T-EMB-CLIPSTRAL.md` | raw | Parent prepares/removes; spawned worker pins before load. | source-verified |
| Real-model test audit | `tests/**/*.py` marker search | raw | Only `test_cpu_live_mistral_smoke` uses `@pytest.mark.real_models`; it is fixed here. No other marked tests. | source-verified |
| Reported rerun | `tasks/active/T-CLIPSTRAL-SMOKE.md` | raw | The specified `## Rerun 2026-12-06` section is absent in this checkout; the root-cause report is user-supplied, not independently verified. | assumption |
### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal | Class |
|---|---|---|---|---|---|
| Synthetic test cache, CPU, timeout and vectors | N/A: test-only | Production pinning checks path | N/A | N/A | test-only |
## Handoff
- **Current status:** REVIEWING
- **What was already done:** harness, marker audit, CPU tests, four mutants and static checks; suite path failures passed in shorter-path rerun.
- **What the next agent must do:** PM review and live rerun after merge; clean the two scratch trees without following links.
- **What must not be repeated:** do not load a real model during this task.

## Worker completion

- [x] **Changes:** Updated the CPU smoke harness to prepare the production cache in the parent, pin and load in a spawned child, and remove the cache after exit; added a labelled double test.
- [x] **Checks:** Targeted file 62 passed, 7 skipped; full suite 1141 passed, 26 skipped, 10 failed with the longer temporary path, and all 10 passed on a shorter-path rerun. Four mutants killed; Ruff, format and both mypy targets passed.
- [x] **Cleanup:** Cleanup of `.tmp/clipcputest` and `.tmp/c` was blocked by `write_guard`; the former contains test-created links. No cleanup was retried.
- [x] **Remaining:** PM reviews, removes those scratch trees without following links, and reruns the live model smoke after merge. The full suite was not rerun using the shorter path.

## Review reviewer-1
Step 0: read-only diff review; no unknowns; plan: compare harness with `run.py`/`worker.py`, run the changed file once.
**Verdict: PASS** (no P0-P2). Probe 1 of 3: `tests/gpu_pass/test_mistral_embedding.py` through `test_slot.py`, basetemp `.tmp/rv/b`: 62 passed, 7 skipped (live smoke skipped: opt-in `real_models` via `tests/gpu_pass/conftest.py:48-56`, model files absent).
1. Layout/order match: `<cache_dir>/gpu_pass/runs/<uuid>/modules` equals `_module_cache_path` (`run.py:165-167`); parent `_prepare_module_cache` (it runs `_check_path` and `mkdir`) runs before `process.start()`; child `pin_worker_caches` runs first, before `ModelHost`/torch; `_remove_run_module_cache(root, modules, {})` removes `modules.parent` after the child exited, in `finally`, also when prepare/start/recv fail. The parent skips production's separate `modules.parent.mkdir` (`run.py:366`): harmless, `modules.mkdir(parents=True)` creates it.
2. Child bounded: `poll(600)`, `join(30)`, then `terminate()` + `join(30)`; the cache is kept if the child is still alive (matches production's "retain if exit unconfirmed"). A child crash gives `EOFError` (sender closed in the parent), not a hang.
3. The double uses the same spawn + `pin_worker_caches` path; it asserts the env pin, `dont_write_bytecode`, a different PID and an empty `runs/` after teardown. It does not populate module files (`specs=()`), by design.
4. Original assertions kept (1024 dims via `(2, 1024)`, unit norms, `not truncated`, match > mismatch, `curation` origin check). 5. No model load in the default suite.
P3 (limit, no fix): `_run_cpu_smoke` finally: `terminate()` has no `kill()` escalation, so on POSIX a child ignoring SIGTERM stays alive past `join(30)` (Windows `terminate` is a hard kill). Optional fix: `process.kill(); process.join(5)` after the failed join.
P3: a child exception surfaces as a bare `EOFError` in the parent; the traceback appears only on stderr.
Cleanup: probe basetemp `.tmp/rv/b` left in place (shell delete not attempted); it holds only pytest tmp dirs.

## PM run and live CPU smoke (2026-12-06 05:11)
PM live rerun on main (CPU only, offline, `-m real_models tests/gpu_pass/test_mistral_embedding.py::test_cpu_live_mistral_smoke`): the test PASSED, `CPU smoke wall_s=22.38 peak_rss_bytes=5948801024`. Teardown reported one error: the checkout guard flagged `data/a4-qwen-2026-12-06/...`, written at the same time by the concurrent T-CLIPSTRAL-BAKEOFF run in this checkout, not by this test. Review reviewer-1 PASS; both P3s are accepted limits (footer rule 18). Scratch `.tmp/clipcputest` (contains links) is removed without recursing.
