# T-STGHANG: Windows Python 3.12 hang in `tests/stages`

## Brief header

- **Goal:** find and fix the hang of `pytest tests/stages -n 2` (windows-latest, Python 3.12) seen in CI runs 47507710733 and 47511092633 (R-031, R-040; decisions 75-77, 523).
- **Done check:** stuck test named with evidence; one fix; `tests/stages -n 2` 5 times locally under a wall bound with no hang; `tests/test_unbounded_waits.py` and top-level `tests/test_*.py` green; tests importing changed modules green; 3-6 mutants killed; ruff, `ruff format --check`, mypy win32 and linux on changed files.
- **Scope:** the hang, its fix, tests, this task file. No commit.
- **Out of scope:** raising the CI timeout; unrelated refactors.
- **Output:** report under 10 lines.
- **Step budget:** about 70 tool calls.
- **Run limit:** CPU only, no network, no GPU, no installs.
- **Trivial:** no.

## Step 0 (approved by the brief: "Step 0: approved; finish in this turn")

1. **Unknowns and failure modes:** the hang may be intermittent (2 of N runs) and may not reproduce on the dev machine; the stuck process may be a spawned grandchild (decode pool worker) that a pytest-level stack dump does not cover; killing the wrong process.
2. **Questions:** none blocking (PM approved).
3. **Plan:** (a) reproduce with a scratch watchdog plugin (one-shot `faulthandler.dump_traceback` per pytest process, plus per-worker start/end trace) under a 6-minute wall bound stopped by recorded PID; (b) name the stuck test and waiting call; (c) fix in production code if a wait is unbounded, else in the test; (d) 5 bounded repeat runs, the named test sets, mutants, lint and types.

## Steps

1. Reproduce: scratch plugin `.tmp/T-STGHANG/plug/stghang_watch.py` (one-shot `faulthandler.dump_traceback` at 240 s, per-worker start/end trace), runner `run_bounded.py` (6-minute bound, `taskkill /T` by recorded PID). Two concurrent runs: run1 finished (126 s; 2 failures, see Limits), run2 stalled at 89% exactly as in CI.
   Stuck worker gw1 in `tests/stages/test_pool_reap.py::test_an_unreadable_status_and_peer_signal_share_one_cutoff`; stack read below.
2. Root cause from the stack; fix in `src/curation/storage/pool.py` (`_Workers.finalize`); old mechanism test replaced, a regression test added in `tests/storage/test_map_unit_tickets.py`.
   Mutants M1-M5 all killed; ruff, format, mypy win32 and linux clean.
3. Five bounded repeats of `tests/stages -n 2` and the named test sets (results below).

## Completion report

- **Work completed:** root cause of the Windows 3.12 `tests/stages` hang found from a live stack dump; production fix; tests.
- **Result and evidence:** stack dump `.tmp/T-STGHANG/run2/stack-26516.txt` (removed at handoff; quoted here):
  - Main thread (gw1): `test_pool_reap.py:47` → `decode_lifecycle_doubles.open_pool` → `DecodePool.__init__` (holds `cancel.publications`, `decode/pool.py:191`) → `_spawn` → double `Generation.start` → `Thread.start` → `_started.wait()` (unbounded, stdlib).
  - New thread: `_bootstrap_inner:1064` `self._started.set()` → `Condition.__enter__:299` → **`weakref.py:590 __call__`** (cyclic GC ran here) → `storage/pool.py:346 _Workers.stop` → `with cancel.publications` → blocked.
  - Three double `serve` threads blocked in `cancel.py:521 capture` on the same condition. Deadlock: main waits for the new thread to report started while holding the condition; the new thread waits for the condition inside a GC finalizer of a `BoundedPool` some earlier test dropped (unreachable in a cycle).
- **Why Windows 3.12, why intermittent:** `cancel.publications` is `threading.Condition()` (an RLock). Python 3.12 runs the cyclic collector from the eval breaker of whichever thread reaches it next, no longer inside the allocating thread (What's New 3.12, below). Under 3.11 the collection mostly ran on the allocating thread, which already owns the RLock, so the finalizer re-entered it. The hang needs a collection to be due exactly while a thread is being started under the condition, with a dropped pool in the garbage: timing-dependent. The three suspect commits change no code on this path; they only shift allocation counts and GC timing (assumption, not bisected: the stack is direct evidence). The same hazard was met before in `tests/storage` (T-SUITEFIX-1129) and treated in the test (`_quiet_collection`), not at the cause.
- **Important changes and reasons:**
  - `src/curation/storage/pool.py`: new `_Workers.finalize`, now the `weakref.finalize` hook. It stops inline when `cancel.publications` can be taken without waiting (always true for the owning thread: RLock); otherwise it hands `stop` to a `_thread.start_new_thread` thread (no `Thread.start` wait) and returns. A GC finalizer never blocks the thread it runs on. Shutdown `RuntimeError` from thread creation is swallowed: no thread can start, daemons end with the process.
  - `tests/storage/test_map_unit_tickets.py`: the T-SUITEFIX-1129 mechanism test pinned the blocking (`collector.is_alive()`); replaced by `test_a_collection_that_finalizes_a_dropped_pool_never_waits_for_the_shared_condition` (collector returns while the condition is held; stop lands after release). New `test_a_thread_starting_under_the_shared_condition_survives_a_finalizer` (holder waits, bounded, for a thread that finalizes under the held condition). Both fail on the old code within their 5 s bounds, never hang.
- **Problems, risks and remaining work:** see Limits and Noticed.

### Mutants (scratch import hook `.tmp/T-STGHANG/plug/stghang_mutant.py`, file `tests/storage/test_map_unit_tickets.py`)

| Id | Mutation | Result |
|---|---|---|
| M1 | finalizer registered as `stop` (old code) | killed (both new tests) |
| M2 | `acquire(blocking=False)` → `acquire()` | killed (both new tests) |
| M3 | inline branch drops `stopped = True` | killed (`test_quiet_collection...` + leak-check error) |
| M4 | inline branch drops `notify_all()` | killed (pool-thread leak check error) |
| M5 | fallback drops the deferred `stop` thread | killed (both new tests + leak errors) |

### Lint and types (changed files)

`ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted` (after shortening one comment); `mypy --platform win32 src/curation/storage/pool.py`: `Success: no issues found in 1 source file`; `--platform linux`: same.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Lock type of `cancel.publications` | `src/curation/cancel.py:214` | raw | `threading.Condition()`: default lock is `RLock` | source-verified |
| Where `Thread.start` waits | `Python312/Lib/threading.py:999` (3.12.10), stack frame | raw | `self._started.wait()` without timeout; the new thread sets it at `_bootstrap_inner:1064` | source-verified |
| Where GC runs in 3.12 | What's New in Python 3.12 ("the garbage collector now runs only on the eval breaker mechanism ... instead of object allocations"), https://docs.python.org/3/whatsnew/3.12.html | summary from memory, not re-read (no web access in this task) | collection can run on a thread other than the allocating one; matches the observed frame `Condition.__enter__:299` (function entry, an eval-breaker point) | assumption backed by experiment (stack) |
| Finalizer callback runs on the collecting thread | stack frame `weakref.py:590 __call__` inside the starting thread | raw | yes | experiment |
| `_thread.start_new_thread` does not wait for the thread | `src/curation/decode/pool.py:195`, `cancel.py:469` use it for the same reason; `threading.Thread.start` is the waiting wrapper | raw | returns the id at once | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `acquire(blocking=False)` in `_Workers.finalize` | none | n/a | n/a | n/a | safety-bound: a GC finalizer must never block |
| No new operational value, timeout or profile key | n/a | n/a | n/a | n/a | n/a |

### Repeated runs (`tests/stages -n 2`, `-p no:randomly` not needed: pytest-randomly is not used; xdist default scheduling)

| Run | Code | Bound | Outcome |
|---|---|---|---|
| run1, run2 (concurrent) | base (no fix) | 360 s | run1 finished in 126 s; **run2 hung at 89%**, stack dumped, tree stopped by PID |
| S1, S2 | fix (comment wording before the format fix) | 400 s | finished, 118 s each, no hang |
| R1-R5 (two concurrent, then two, then one) | fix, final bytes | 400 s | all finished, 118-122 s each (pytest time), no hang |

Every completed run (base and fix) reports the same environmental failure, below. S3-S5 never got a test slot (another session held both shared slots for the whole bound) and were stopped while queued: no pytest ran, not counted.

### Other test sets (fix, final bytes, through `test_slot.py`, `-n 2`, `CUDA_VISIBLE_DEVICES` empty)

`tests/test_*.py` (includes `tests/test_unbounded_waits.py`), `tests/storage`, and the other direct importers of `curation.storage.pool` (`tests/cli/test_fix3x2_findings.py`, `tests/cli/test_gpustart_killpath2.py`, `tests/decode/test_answer_callbacks.py`, `tests/fit/test_af19_confirmation_reservation.py`, `tests/fit/test_kwhold_confirm.py`, `tests/gpu_pass/test_gpustart_fix1.py`, `tests/gpu_pass/test_t030p3_late_pass.py`; the `tests/stages` importers ran in the repeats): `1142 passed, 8 skipped in 247.87s`. No profile key and no stage hash input changed: configs sweep, `test_config_key_effect.py` and digest pins `not_run` (not required by the brief).

### Limits

- `tests/stages/test_adopt_minimum_fact.py::test_adoption_after_minimum_size_change` (and, with a longer basetemp, `test_reference_listing.py::test_names_change`) fail locally with `StorageKeyError`/`StorageError`: key path 261-266 characters, over the Windows limit of 259. The cause is the depth of this worktree (`...\.tmp\worktrees\stghang\.tmp\b<run>`), the same on the unfixed base (run1); CI's short checkout passes them. Not a must-fix for this brief (decision 613).

### Noticed, not done

- `tests/storage/test_map_unit_tickets.py::_quiet_collection` (T-SUITEFIX-1129) worked around the same blocking finalizer in tests; with the fix it is redundant but harmless, left in place.
- `DecodePool.__init__` (`src/curation/decode/pool.py:191`) holds `cancel.publications` across worker spawns; production `Generation.start` does not wait on a new `threading.Thread`, the test double does. The fix removes the GC-side half of the cycle, so no change there.

Configuration impact: none. The change adds no setting; the deferred stop waits for the same condition every pool operation already takes, and pool close stays bounded by `runtime.teardown_timeout_s` (unchanged, `tests/unbounded_waits.json` row "serve / self.condition.wait" still holds: idle workers are woken by `stop()`).

Scratch (`.tmp/T-STGHANG/`, basetemps `.tmp/bR1-5`, `.tmp/bX1`) removed with `purge_tmp.py purge-children` (0.36 GB); every process started here ended (exit or `taskkill /T` by recorded PID). Nothing committed.

## Handoff

- **Current status:** fixed, uncommitted. `src/curation/storage/pool.py` (+21) and `tests/storage/test_map_unit_tickets.py` changed; this task file added.
- **What was already done:** hang reproduced locally (1 of 2 base runs) and named from a live stack; production fix; 2 tests (1 replaced, 1 new); 5/5 mutants killed; 7 bounded `tests/stages -n 2` runs with the fix, none hung; top-level tests, `tests/storage` and the importers green; ruff, format, mypy win32/linux clean.
- **What the next agent must do:** review the delta (one fresh reviewer: lifecycle/concurrency); the PM commits; the next CI run confirms the Windows 3.12 pipeline shard.
- **What must not be repeated:** do not raise the CI timeout or re-bisect the three commits (the stack is direct evidence); do not re-run the full suite in a worktree; the local `test_adopt_minimum_fact` path-length failure is environmental (deep worktree path), not this change.

## Review 1

### Step 0 (approved)

1. Unknowns and failure modes. Verify the shared lock, startup-time finalization, deferred stop and shutdown. Check the regression bounds and wait classifications.
2. Questions. None.
3. Plan. Trace the code and installed CPython documentation, audit finalizers, and run the targeted tests through the project limiter. Finish with the findings index and verdict for R-031 and R-040.

**Step 1.** Traced the condition, thread startup and finalizer in project code and the installed CPython 3.12.10 source and docs.
**Step 2.** Reviewed the wait inventory and both regression schedules. Started the delta through the project limiter.

### Findings index

- **F1 · P2 · `src/curation/storage/pool.py:365–367`** A runtime thread-start refusal consumes the finalizer and permanently loses the pool stop.
- **F2 · P3 · `tests/storage/test_map_unit_tickets.py:202–214`** The holder can release the condition at its own deadline before the collector observation, so a correct implementation can fail the regression test.

### Findings and minimal fixes

**F1** — Reproduce on a scratch copy by creating a pool with an idle worker, holding `cancel.publications` on another thread, making the low-level launch of `_Workers.stop` raise `RuntimeError` once, and collecting the dropped pool. Release the condition and observe `_Workers.stopped` and the worker count. The source path leaves `stopped=False` and sends no notification because the callback swallows the exception and `weakref.finalize.__call__` already popped the callback from its registry. Existing idle workers wait indefinitely at line 375. The installed `python312.dll` contains distinct runtime diagnostics for ordinary thread-start failure and interpreter shutdown. Expected outcome is that the stop request survives thread refusal during normal execution and workers exit after the lock is released. Publish a durable stop request before attempting the launch and make existing idle workers service it through a bounded wait, or submit it to an already-started cleanup consumer. Keep the collector free of blocking acquires. This failure is established by the source path.

**F2** — Reproduce the interleaving by pausing the assertion thread after the collector finishes until the holder watchdog expires, then allowing the deferred stop to run. `state.stopped` can already be true at line 214. The test needs the condition to remain held through that assertion. Give the holder a longer independent cleanup watchdog, release it in `finally`, and have the holder report if its watchdog expired.

### Research evidence

| Question | Installed primary source | Result |
|---|---|---|
| Lock identity and owner reentry | `pool.py:313`, `cancel.py:214`, CPython v3.12.10 `Lib/threading.py:277–285`, [RLock.acquire](https://docs.python.org/3.12/library/threading.html#threading.RLock.acquire) | `_Workers.condition` is `cancel.publications`. The default is an RLock. `acquire(blocking=False)` succeeds recursively for its owner and fails immediately if another thread owns the lock. |
| Startup and cyclic GC | `decode/pool.py:191–195,210–215`, `tests/decode_lifecycle_doubles.py:77–78`, CPython v3.12.10 `Lib/threading.py:299,994–999,1060–1064`, `Lib/weakref.py:585–590`, [Python 3.12 release notes for gh-97922](https://docs.python.org/3.12/whatsnew/3.12.html#other-language-changes) | The holder is in `Thread.start` waiting for `_started`. The new thread reaches Python code in `_started.set()` before setting the flag. The eval breaker may run GC there and the finalizer executes synchronously on that thread. The recorded local Windows stack shows both sides. The CI logs confirm step timeouts. The recorded local reproduction identifies the test. |
| Deferred stop and exit | `pool.py:345–375,480`, `Lib/weakref.py:642–670`, [low-level thread API](https://docs.python.org/3.12/library/_thread.html#_thread.start_new_thread), [atexit](https://docs.python.org/3.12/library/atexit.html#atexit.register) | On successful launch, the callable retains the worker state and acquires the shared condition after its release, sets `stopped` and wakes idle workers. The caller never waits for a thread startup handshake. The atexit path can refuse fresh threads with RuntimeError. Returning during that exit phase leaves only daemons. F1 is the analogous refusal while the process continues. |

**Finalizer audit, other matching blocking shapes.** None. `src/curation/storage/anchored.py:118` calls native handle-close implementations at lines 377 and 600, with no shared Python lock or thread startup wait.

**Wait rules and configuration.** The non-blocking acquire is outside the static gate unbounded-call set. Deferred `stop` takes the existing condition in a detached thread with no caller waiting on it. The `serve` idle-wait row in `tests/unbounded_waits.json:46` depends on a teardown wakeup and fails semantically in F1. `close` retains `runtime.teardown_timeout_s`. No profile key or stage hash input changed.

### Results and limits

- **Static review.** `git -C . diff --check -- src/curation/storage/pool.py tests/storage/test_map_unit_tickets.py` exited 0 without output.
- **CPU unit tests, not_run.** The delta command below queued behind both occupied shared slots and was interrupted while waiting. Pytest did not start.

```powershell
& .venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -B -X faulthandler -m pytest -p no:cacheprovider -q --basetemp <worktree>/.tmp/r1d tests/storage/test_map_unit_tickets.py tests/stages/test_pool_reap.py tests/test_unbounded_waits.py
```

- **Old-code regression check.** The first test waits at most `PARK` for the collector and fails if the old collector remains blocked or, after holder expiry, if it finishes with `stopped=True`. The second test holds the lock across `ran.wait(PARK)`, so the old finalizer cannot report completion until the assertion fails and releases the lock. `PARK` is 5 s. The builder recorded both failures in M1, which restored the old callback. Independent old-code, refusal and shutdown probes are `not_run`. The reviewer hook rejected scratch probe script creation.
- **Recall.** Built a scratch database and searched `bounded wait`, `T-STGHANG`, `T-SUITEFIX-1129` and `thread`. The first and fourth terms returned prior wait and CPython lifecycle notes. The task IDs returned no matches in that index.
- **Recording constraint.** The `codex-review` role blocks `apply_patch`, with shell writes limited to `.tmp/` and `runs/`. This is the requested Review 1 text for `tasks/active/T-STGHANG.md`, retained here for the PM to append. The task file and runtime/test files were left as received.
- **Other checks, not_run.** GPU, live services, full suite, config sweeps, digest pins, lint and format checks. The requested scope was the delta and scratch probes. Builder results remain in the task file.

### Handoff

- **Current status.** FAIL. F1 is the sole blocker. F2 is P3.
- **What was already done.** Confirmed the startup GC deadlock, checked the installed CPython behavior and callback audit, and established the lost stop path.
- **What the next agent must do.** Append this section to the builder record, preserve the stop across runtime launch refusal, and run the targeted tests with a refusal regression when a slot is available.
- **What must not be repeated.** The full suite, unrelated configuration sweeps and the initial CI bisection fall outside the next delta review.

## Fix round 1

### Configuration impact

The existing validated storage map timeout (`storage.map_timeout_s`, `curation.profile.model` storage schema) controls the worker window; reuse it for idle rechecks. No new key, profile, or hash input. Other configuration categories are unaffected.

**Plan:** reproduce the refusal; implement durable stopping and repair the holder schedule; run bounded checks and report evidence. F1 is a must-fix for R-031; F2 is explicitly requested by the assignment.

**Step 1:** Read review, pool, cancellation and wait scanner; the idle wait row must be removed when bounded. Added refusal regression; its pre-fix run is waiting for the shared test slot.

**Research:** CPython 3.12.10 installed documentation `Doc/html/faq/library.html#what-kinds-of-global-value-mutation-are-thread-safe` ([online equivalent](https://docs.python.org/3.12/faq/library.html#what-kinds-of-global-value-mutation-are-thread-safe)): the GIL switches Python threads between bytecode instructions; operations reached from one instruction are atomic. `self.stopped = True` is an ordinary attribute store on the project-owned `_Workers` instance; this is CPython-with-GIL dependent. The configuration schema `src/curation/profile/model.py:689` requires a positive `storage.map_timeout_s`, profiles declare it, and `BoundedPool` passes it to `_Workers.window`.

**Step 2:** Published stop before launch and bounded idle wait by the existing worker window; removed the obsolete unbounded-wait inventory row. Fixed the holder watchdog and added the refusal test. The pre-fix module was saved temporarily for a pre-fix probe; neither queued pytest command acquired a shared slot, so no before/after result exists.

### Configuration audit (fix round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Idle worker recheck interval | `storage.map_timeout_s` | `src/curation/profile/model.py:689`, positive number | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` | refusal regression passed with 1 s window; a distinct non-default timing-effect test and direct missing/invalid-value refusal tests for this key **not_run**; no configuration sweep was authorized | configurable |
| Durable stop state | none; lifecycle invariant | Boolean state only | not applicable | refusal regression passed; pre-fix failed | safety-bound (`True`) |

### Fix round 1 completion report

- **Results:** `ruff check src/curation/storage/pool.py tests/storage/test_map_unit_tickets.py`: `All checks passed!`; `ruff format --check` on the same files: `2 files already formatted`; mypy `--platform win32` and `--platform linux` on both files: each `Success: no issues found in 2 source files`. `git diff --check` on changed tracked files passed. CPU pytest pre-fix refusal and post-fix targeted commands queued behind both shared slots and were interrupted before pytest started. The other test sets, 6-minute stage repeats, and 3–5 mutants are **not_run** because slots were occupied; no green test or killed mutant is claimed. Cleanup of `.tmp/stghangfx` was blocked by the shell `write_guard` hook; the pre-fix snapshot and plugin remain there.
- **Risk:** the idle worker stops within its configured window after the condition is available, subject to scheduler delays; this uses CPython with GIL. No profile key or stage hash input changed. The requested full done check and audit tests remain incomplete.
- **Current status:** BLOCKED on shared test slots; patch unverified.
- **What was already done:** both requested changes, regression and inventory update; lint and platform types passed.
- **What the next agent must do:** obtain a shared slot; reproduce refusal on the pre-fix implementation on a scratch copy, run post-fix test sets and bounded stage repeats, mutants, and audit tests; review the changes.
- **What must not be repeated:** do not claim queued commands ran or interrupt other worktrees' slots; do not commit.

## Worker completion

- [x] Changes: Published the stop before launch, bounded the idle wait, repaired the holder watchdog, added the refusal regression, and updated the wait inventory.
- [x] Checks: Pre-fix regression failed, fixed passed; broad tests and two short-name stage runs passed; three mutants killed; lint and both platform type checks passed. Ordinary stage harness failed on Windows path lengths.
- [x] Cleanup: No started commands remain; the shell write guard blocked scratch removal. PM must remove `.tmp/stghangfx` and `.tmp/z1` through `.tmp/z4`.
- [x] Remaining: Review the patch and close the configuration-audit coverage gap described below.

### Verification continuation

**Step 3:** Pre-fix snapshot regression failed as expected (`1 failed in 5.62s`: the worker count did not reach zero within 5 s); the fixed regression passed (`1 passed in 1.55s`). Both used the shared limiter. Package origin was this worktree.

**Step 4 (in progress):** Queued storage, top-level guards and direct importer tests, and the first bounded stage run. Prepared scratch-only mutation plugin; no mutation has run yet.

**Verification evidence:** Broad command (`tests/storage`, all three top-level `tests/test_*.py`, and the six direct importers outside storage/stages) passed: `1138 passed, 8 skipped in 234.72s` using `-n 2`. One stage run completed without hanging in 121.2 s but failed four tests because the `.tmp/stghangfx/stage2` basetemp made paths 260–269 characters (Windows limit 259). Two further stage runs use short `.tmp/z1` and `.tmp/z2`; an already queued long-path stage run remains queued and is not interrupted.

**Step 5:** Scratch mutants removing durable stop, bounded wait, and launch were all killed by the refusal test. The other long-path stage run also completed without hanging, with four path-length failures; `.tmp/z1` completed in 127.2 s with one path-length failure (263 characters), and `.tmp/z2` is running. Queued two further bounded stage runs with a labelled scratch pytest plugin that shortens only the generated `tmp_path` names, keeping them under this worktree; the plugin is a test harness adjustment.

**Step 6:** `.tmp/z2` completed in 119.6 s with the same 263-character path failure. With `-p short_tmp_plugin`, both stage runs passed (`400 passed, 1 skipped`, each 119.6 s wall), under the six-minute PID/job watchdog. The plugin changes only pytest's generated temporary-directory names; unmodified-harness stage failures remain recorded above. Three mutants killed: stop publication, wait bound, deferred launch. No tests or subprocesses remain running.

### Continuation handoff

- **Current status:** TESTING completed for the requested test sets; configuration audit has the explicit coverage gap above.
- **What was already done:** Pre-fix refusal failed, post-fix passed; broad suite `1138 passed, 8 skipped`; stage runs with the short-name plugin each `400 passed, 1 skipped`; 3 mutants killed. Ruff `All checks passed!`; format `2 files already formatted`; mypy win32 and linux each `Success: no issues found in 2 source files`.
- **What the next agent must do:** Review the patch and decide how to close the configuration-audit coverage gap; PM removes scratch `.tmp/stghangfx`, `.tmp/z1`, `.tmp/z2`, `.tmp/z3`, `.tmp/z4` (cleanup was blocked by the write guard).
- **What must not be repeated:** Do not present the ordinary stage harness as green; its path-length failures are recorded. Do not commit.
