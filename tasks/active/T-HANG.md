# T-HANG: blocking waits without a timeout (T-030 open item 10, decision 464)

Status: **build done, waiting for review** (turns 1 and 2 below; checkpoint `6a18c46d` plus the turn-2 delta, not committed). Step 0 written on base `59620f7` (branch `hang`), 2026-11-24.
R-IDs: R-031, R-040. Decisions: 92, 418, 445, 464.

## Brief header

- **Goal:** every blocking wait in `src/` that can wait forever is either bounded by a validated profile key, or is classified (with the reason) in a checked list; the hard entry never leaves the process hanging on a non-`SystemExit` `BaseException`.
- **Done check:** see "Plan, finish line" below.
- **Scope (build):** `src/curation/**` sites in the table, their tests, one allowlist file, docs. This turn: this file only.
- **Out of scope:** `src/curation/concepts/tree/` until T-023 merges; the T-032 probe stage; new deployment defaults for `runtime.teardown_timeout_s` and `storage.map_timeout_s` (decision 445: `deploy_required` stays).
- **Step budget / run limit:** about 40 tool calls (used about 35); no test run, network, GPU, model or paid call; never commit.
- **Trivial:** no.

## Step 0

### 1. Unknowns and failure modes

- U1. The brief cites `tasks/active/T-030PP.md` and `.tmp/pm-state/reviews/` notes for item 10. I did **not** re-read T-030PP, `exit_record.py` or `docs/note/N206*` in this turn (budget went to the code sites). `.tmp/pm-state/reviews/` returned nothing in the worktree. So the identity of "the 3 owner `rank` sites with a structural guard only" is **inferred**, not read (see R1-R4).
- U2. Which Python behaviours I rely on are **unverified assumptions** until read in the installed CPython 3.12.10 `Lib` (N137 pattern): (a) `concurrent.futures.thread._python_exit` joins pool worker threads at interpreter exit (this is why a re-raise at the hard entry can hang); (b) `multiprocessing` non-daemon children are joined at exit (`util._exit_function`). Build step 1 records both in a `docs/note` entry.
- U3. Several `rg` hits were seen but not read in full (marked `rg-seen` below). They are classified provisionally.
- Failure modes of the build: a new bound that fires on a healthy slow run (no value is typed here; every bound is an existing validated key); a wake-up lost between check and wait (every new wait must hold `cancel.publications` from check to wait, as `_await` does); a bounded wait that then leaks a thread (accepted: detached threads are the established pattern, recorded as `Abandoned`); tests that need real hangs (use labelled doubles with `teardown_timeout_s` of a few hundred ms).
- Hazard: `tree/` is being edited by two workers; nothing in `tree/` is touched here, and at `59620f7` it holds **no** blocking primitive (`rg` for `get()`, `result(`, `acquire`, `wait(`, `join()`, `Queue`, `Thread`, `_thread`, `publications` over `src/curation/concepts/tree/` returned no hit). Re-run the same `rg` after T-023 and T-032 merge.

### 2. Questions (ranked by impact, each with a proposed answer)

1. **Hung without a stop.** Every existing bound is relative to a stop (`cancel.first_stop() + runtime.teardown_timeout_s`) or to a request/job timeout. A dedup pair block, an inline decode or a posix read that hangs while nobody presses Ctrl-C has no bound at all. Do you want a per-operation watchdog (needs new keys, e.g. a block timeout) or only bounded stop/teardown paths? **Proposed: stop/teardown paths only, no new key**; the structural gate (plan step 6) forces every other unbounded wait to carry a written reason, and the gap stays visible. Dropped narrow option: fix only the 3 sites named in item 10.
2. **Hard entry exit code.** On a non-`SystemExit` `BaseException` at `entry()` (`cli/main.py:233-238`, `:259-260`), may it run the bounded forced route and `_exit` with an existing code after printing the traceback through the notice writer? **Proposed: yes, with the existing `EXIT_FORCED`-style path and no new exit code** (a new code is a contract change in `docs/execution.md`).
3. **The 3 owner `rank` sites.** Confirm which three. **Proposed:** `timing.py:319`, `gpu_pass/channel.py:311`, `storage/layer.py:654` (a 4th, `gpu_pass/devices.py:208`, has the same shape); fix all four through one helper.
4. **Sites off the pipeline run path** (`apply/execute.py:318`, `apply/undo.py:251`, `decision/run.py:411`, `fit/cv.py:229`, `fit/run.py:364`, `review/export.py:759`). **Proposed:** classify now, bound only if the build has budget; they go on the allowlist with a reason (local CPU or file copy; the apply script is a separate command).
5. **Child-process idle `jobs.get()`** (`gpu_pass/worker.py:90`, `concepts/worker.py:259`): does a child exit when its parent dies? Decode workers poll the parent (`decode/pool.py:68`, `PARENT_POLL_S`); I have not seen the same in the other two. **Proposed:** verify first (read-only); fix only if a gap is proven.

### 3. Plan

See "Plan, finish line".

## Research (what was read, on current bytes)

Read: `tasks/active/T-030-final-report.md` section 5; `profile/waits.py` 1-330 (the registry of time-valued keys); `cancel.py` 86-98, 425-540, 936-1006; `external.py` 170-210; `teardown.py` 575-615, 695-730; `timing.py` 290-332; `cli/main.py` 94-360; `storage/pool.py` 236-272, 336-392, 495-516; `storage/layer.py` 296-412, 560-670; `vlm/client.py` 236-260, 1125-1255; `vlm/images.py` 195-240; `vlm/ledger.py` 448-484; `vlm/transport.py` 270-287; `gpu_pass/custody.py` 108-218; `gpu_pass/channel.py` 180-320; `gpu_pass/shard.py` 252-262; `gpu_pass/stdio.py` 84-96; `gpu_pass/fetch.py` 404-412; `storage/scratch.py` 172-179; `decode/generation.py` 40-160; `decode/frames.py` 60-118; `decode/pool.py` 436-450; `dedup/run.py` 435-475; `concepts/schedule.py` 172-202, 570-600; `concepts/worker.py` 250-290; `review/run.py` 436-486; `configs/curation.example.yaml` (grep of timeout keys).
Not read in full: `rg-seen` rows; `decode/run.py` (only grep of `QUEUE_POLL_S`, `wait_ended`), `decode/pool.py` 180-330 (only grep of `wait_due`), `gpu_pass/run.py` (grep of `wait_due`, `results.get(timeout=)`), `review/process.py`; `T-030PP.md`, `exit_record.py`, `N206*`.

Registry facts (`profile/waits.py`, source-verified): `WAIT_KEYS` already lists `runtime.teardown_timeout_s` and `storage.map_timeout_s` (check `wait`, primitive `lock`), `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s`, `review.agents.providers.<n>.timeout_s`, `review.agents.kill_wait_s`, `vlm.backends.<n>.timeout_s`, `runtime.vram_check.*`, `storage.scratch.claim_*`, `model_store.download.claim.*`. Example profile: `runtime.teardown_timeout_s` and `storage.map_timeout_s` are `deploy_required` (`configs/curation.example.yaml:42, 55`); `shard_timeout_s` and `worker_stop_s` are `design_required` (`:348-349, 387`); `decode.worker_start_timeout_s: 60` (`:82`).

## Audit table

Legend. Wakes = who can wake the waiter. Class: `configurable` = a profile key bounds or should bound it; `protocol-bound` = idle wait by design, woken by a defined peer or by a kill; `safety-bound` = fixed poll that rechecks a stop flag; `defect` = a real gap. "Detached" = the waiting thread was started with `_thread.start_new_thread` or is a disposable closer, so an abandoned wait leaks a thread but blocks no caller.

### A. Real gaps (to fix in the build)

| ID | file:line | Waits on | Wakes | Stuck peer | Cancellation | Teardown | Existing bound | Proposed fix | Key | Class |
|---|---|---|---|---|---|---|---|---|---|---|
| G1 | `cli/main.py:233-238` and `:259-260` (hard entry `entry()` -> `_main(hard=True)`) | not a wait: a non-`SystemExit` `BaseException` from the supervisor loop (`_await`, `_notify`, `_force`) or `body.error` is re-raised instead of ending the process | n/a | after the raise, interpreter shutdown joins non-daemon threads (pool workers, mp children): assumption U2 | the forced route is the only bounded exit and it is skipped | `restore()` runs, `_exit` does not | none | at `hard`, catch `BaseException`, publish the exit record, run the bounded sweep inside `cancel.forced_deadline()`, `_exit` (Q2). In-process `main()` keeps raising | `runtime.teardown_timeout_s` (existing, via `forced_deadline`) | defect |
| G2 | `dedup/run.py:460` `future.result()`, `:462`, `:466` `shutdown(wait=True)` | one pair-block future at a time, in submit order | the block finishing | a hung ANN search or store write blocks the stage thread forever | cooperative cancel is not observed here; a press only reaches the body if `one()` checks it | `shutdown(wait=True, cancel_futures=True)` waits for running blocks | none | loop on `cancel.publications` with `wait_due` to `first_stop() + teardown_timeout_s`; on cutoff `shutdown(wait=False, cancel_futures=True)`, record `Unsettled`/`Abandoned`; keep fail-first order | `runtime.teardown_timeout_s` | defect |
| G3 | `decode/pool.py:446` `executor.shutdown(wait=True)` (inline decode) | running `analyse(data)` tasks | task end | a hung decode of one image blocks `close()` forever (the process pool has per-task deadlines, `decode/pool.py:191,279,324`; the inline pool has none) | `close()` is the only stop | `scope.close()` is in `finally`, after the wait | none | `shutdown(wait=False, cancel_futures=True)` then bounded `wait_due` on completed count to `teardown_timeout_s`; abandon and record | `runtime.teardown_timeout_s` (check the decode per-image timeout key in `DecodeSettings` first: prefer it) | defect |
| G4 | `gpu_pass/shard.py:259` `Prefetcher.__exit__` `_thread.join()` | prefetch thread end after `_stop.set()` | thread returns | the thread may sit in a chunk read (posix reads have no timeout; object reads have `connect_s`/`read_s`); `__exit__` hangs | `_stop` is polled every `QUEUE_POLL_S` only between chunks | the shard's exit path | object-store socket timeouts only | `join(timeout)` bounded by `teardown_timeout_s`, then record `Abandoned` and raise `Unsettled` | `runtime.teardown_timeout_s` | defect |
| G5 | `gpu_pass/fetch.py:410` and `storage/scratch.py:178` heartbeat `_thread.join()` | heartbeat thread end after `_stop.set()` (its loop `while not _stop.wait(period)` touches a claim file) | thread returns | a stalled mount blocks the touch, `__exit__` never returns | none | end of every fill/download | none | `join(timeout)` bounded by `teardown_timeout_s`; thread is daemon-like, leak recorded | `runtime.teardown_timeout_s` | defect |
| G6 | `vlm/images.py:226` `waiting.result()` | the other thread preparing the same image | its `prepare()` (CPU decode and resize) | a hung `prepare` blocks every request for the same image; owner's `BaseException` is propagated, a hang is not | none | `Client.close()` waits on pools (`client.py:251`) | none | wait with `timeout` = the backend request budget, then run `prepare()` locally (the memo is an optimisation) | `vlm.backends.<n>.timeout_s` (existing) | defect |
| G7 | `vlm/ledger.py:470` `_cond.wait()` in `draw()` | another thread's refill (`_reserve` -> ledger reserve, file I/O) | the refiller's `notify_all` (success or exception) | a refiller stuck in ledger I/O blocks all peers; `rg-seen`, the reserve body was not read | none | pool shutdown | none seen | verify first; if the reserve has no bound, `wait(timeout=backend.timeout_s)` then raise the ledger error | `vlm.backends.<n>.timeout_s` | defect (unverified) |
| R1 | `timing.py:319` `raise rank(..., describe_error=detached_describe)` | not a wait: `rank` runs on the owner thread over errors received from a sampler command | n/a | a received exception whose code blocks (`__str__`, `__eq__`) is shielded structurally (records only, T-030PP), not by time | n/a | runs in `stop()` | structural guard | run the rank+describe under the existing `teardown` operation cutoff (`teardown.py:584-611`, disposable thread, `OperationCutoff`) | `runtime.teardown_timeout_s` | defect (inferred, Q3) |
| R2 | `gpu_pass/channel.py:311` | same | n/a | same | n/a | `release()` after the bounded wait at `:304` | structural guard | same helper | `runtime.teardown_timeout_s` / `gpu_pass.worker_stop_s` | defect (inferred) |
| R3 | `storage/layer.py:654` (`prefetch` `finally`, class b) | same | n/a | same | n/a | `finally` of a generator, after the `:649` cutoff | structural guard | same helper | `runtime.teardown_timeout_s` | defect (inferred) |
| R4 | `gpu_pass/devices.py:208` | same | n/a | same | n/a | after `end.wait(...)` at `:201` | structural guard | same helper | `runtime.teardown_timeout_s` | defect (inferred, 4th site) |

### B. Already bounded by a surrounding deadline (cite it)

| ID | file:line | Waits on | Wakes | Bound that covers it | Class |
|---|---|---|---|---|---|
| B1 | `storage/layer.py:588`, `:607` `result()` in the prefetch producer | one `read_pool` load | load end | consumer waits to `map_timeout_s` (`:562`, `:635`) and teardown cutoff `min(deadline, now + teardown_timeout_s)` (`:647-651`); producer is detached; lease held until the load ends | configurable (`storage.map_timeout_s`, `runtime.teardown_timeout_s`); thread leak accepted |
| B2 | `storage/layer.py:372` `_release_backend` wait on `_leases`; `storage/pool.py:515` `wait_released` | lease or borrow release | `notify_all` on lease exit | both run on the private closer `_finish_close` (`layer.py:344`); `close()` waits to `_close_deadline = min(now, first_stop) + teardown_timeout_s` (`layer.py:339-352`), then `_abandon()` and `Unsettled` | configurable (`runtime.teardown_timeout_s`) |
| B3 | `storage/layer.py:597`, `:613` condition waits in the producer | `stopped` or room in `ready` | consumer `finally` sets `stopped` and notifies (`:644-646`) | wake guaranteed by the consumer's `finally`; a generator never closed is closed at GC | protocol-bound |
| B4 | `storage/pool.py:260` worker idle wait | a job or `stop()` | `stop()` `notify_all` | `close()` bounded at `pool.py:500` `wait_due(close_deadline)` | protocol-bound |
| B5 | `storage/pool.py:376` `future.result()` | none (done-callback, the future is already done) | n/a | cannot block | protocol-bound |
| B6 | `vlm/client.py:1148` `wait(inflight, FIRST_COMPLETED)`, `:1162` `wait(inflight)`, `:251` `shutdown(wait=True)` | `_guard(request)` futures | request end | each request ends by `vlm.backends.<n>.timeout_s` (`Timer`, connect and `2 x timeout_s` read, `vlm/transport.py`; registry `waits.py:302-309`) plus the bounded retry chain; `:1241` `result()` is on a done future | configurable (`vlm.backends.<n>.timeout_s`); does an in-flight request abort on cancel: not read |
| B7 | `vlm/transport.py:285` `timer.join()` | the watchdog `Timer` after `timer.cancel()` | cancel | a cancelled timer thread returns at once | protocol-bound |
| B8 | `review/run.py:450` `wait(futures, FIRST_COMPLETED)`, `:453` `result()` (done future), `:480` `shutdown(wait=True)` | agent CLI jobs | job end | `Popen.wait(timeout=)` with `providers.<n>.timeout_s` then `kill_wait_s` (`review/process.py:521,537`; registry `waits.py:265-276`); `UNSTOPPED` is handled | configurable |
| B9 | `cancel.py:512`, `:516` `handle.wait()` / `join()` in `_observe` | child exit | child exit, or `_signal` killing it | consumers use `limit_status`, `status_deadline` and the sweep deadline (`cancel.forced_deadline()`, `timing.py:305-308`); a failed kill leaves the thread parked, detached | configurable (`runtime.teardown_timeout_s`) |
| B10 | `cancel.py:433` `ticket.wait()` in `_signal`; `external.py:190` `child.observed.wait()` | kill ticket, or child exit observation | `ticket.set()` at exit (`cancel.py:530`), `observed.set()` | detached threads nobody joins; callers wait on `Command.wait(deadline)` (`timing.py:308`) | protocol-bound |
| B11 | `cancel.py:93` `events.get()` press relay | a press or uninstall | `events.put(True/False)` (`:104`, `:132`, `:145`) | owns no resource | protocol-bound |
| B12 | `cancel.py:964` Notices writer wait; `:969` stream write | a queued line or `finish` | `put`, `finish` | `drain(deadline)`, `close(deadline)` in `_force` (`cli/main.py:348-352`); `_supervise` `:219` waits for the writer with no time bound but a third press forces the exit (by design, R6-2) | protocol-bound (the press is the bound) |
| B13 | `decode/generation.py:66`, `:96` `get()`; `:112`, `:114` `publications.wait()`; `:116`, `:117` `observed.wait()`, `drained.wait()` | `retire()` puts `None` and notifies | `retire()` (`:129-141`) | the pool's `wait_due` cutoffs (`decode/pool.py:191, 279, 324`, rg-seen); per-worker threads are detached | configurable (`runtime.teardown_timeout_s`) |
| B14 | `decode/frames.py:93` child `jobs.get()` | parent job | parent write, or parent kills the child (`retire` -> `end.kill()`) | decode children poll the parent (`decode/pool.py:68`, `PARENT_POLL_S`) | protocol-bound |
| B15 | `decode/run.py:342`, `:362` `put/get(timeout=QUEUE_POLL_S)`; `:440` `wait_ended(deadline)`; `teardown.py:586-611`, `:695-711` | stop flag, deadline | poll | `QUEUE_POLL_S = 0.2` (`decode/run.py:61`, safety-bound); `wait_ended` and `Operation` take a deadline | safety-bound |
| B16 | `concepts/schedule.py:588`, `gpu_pass/run.py:630` `results.get(timeout=)` | worker result | result or timeout | `next_worker_wait(..., run.shard_timeout_s)`; teardown `gpu_pass/run.py:835,866,878` `wait_due` (rg-seen) | configurable (`shard_timeout_s`, `worker_stop_s`) |
| B17 | `gpu_pass/channel.py:190`, `:198`, `:237`, `:283`, `:304` | request, `raw.get(timeout)`, drain deadline | request/close, timeout | `get(timeout)`, `drain(deadline)`, `release(deadline)` | configurable |
| B18 | `gpu_pass/custody.py:124` `messages.get()`; `:143` `join_thread()`; `:160` `observed.wait(timeout)` | `release()` puts `None`; queue feeder flush | `kill()` -> `release()` | owner reads `ended` with a deadline (`pending(deadline)`, `retirement_expired`, `drained_exit` raising after `retire_at`, `:185-207`); the feeder thread is detached | configurable (`gpu_pass.worker_stop_s`) |
| B19 | `concepts/schedule.py:182` pool `jobs.get()` | `close()` puts `None` | `close()` | idle by design; the scheduler `finally` is deadline-bound (`:595-600`, rg-seen) | protocol-bound |
| B20 | `gpu_pass/stdio.py:90` `proc.wait(timeout)` (bounded), `:95` `wait()` (unbounded) | child exit | child exit / kill | `:95` is only reached from `cancel._observe` (B9) | protocol-bound |

### C. Seen, not fully read (provisional)

| ID | file:line | Note | Provisional class |
|---|---|---|---|
| C1 | `gpu_pass/worker.py:90`, `concepts/worker.py:259` child `jobs.get()` | idle wait in a child; no parent-liveness poll seen (Q5); hard entry sweeps children (`cli/main.py:101-103`), in-process `main()` does not | protocol-bound, verify |
| C2 | `apply/execute.py:318`, `apply/undo.py:251-252`, `decision/run.py:411-412`, `fit/cv.py:229`, `fit/run.py:364`, `review/export.py:720-766` `with ThreadPoolExecutor` / `pool.map` | file copies, local CPU, image reads; no deadline; apply is a separate script | defect-low, on the allowlist (Q4) |
| C3 | `ground_truth/build.py:236` `store.write_pool.map` | goes through `_map` with `storage.map_timeout_s` (`storage/pool.py:348`) | configurable |
| C4 | `gpu_pass/devices.py:365` poll loop | bounded by `runtime.vram_check.wait_timeout_s` (`devices.py:172-201`, rg-seen) | configurable |
| C5 | `gpu_pass/fetch.py:265, 485, 558`, `external.py:317`, `concepts/context.py:411`, `decision/inputs.py:308`, `cli/compose.py:236, 368` `while True` | read/retry loops, not waits on a peer; not audited | not a wait |

### D. After T-023 merges

`src/curation/concepts/tree/`: **none found at `59620f7`**. The T-023 fix adds cancellation at spend boundaries and the T-032 probe stage adds a stage; re-run the `rg` and classify every new site with this table's columns before the build starts.

## Plan, finish line

Build only after T-023 and T-032 merge and the user commands it (`BẮT ĐẦU IMPLEMENTATION T-HANG`). Steps, each two task-file lines:

1. Re-read the unread research (T-030PP item 10, `exit_record.py`, N206, `decode/run.py`, `decode/pool.py` 180-330, `vlm/ledger.py` reserve, the two worker files); settle Q3 and Q5; record the CPython claims U2 in a new `docs/note/N2xx` (source-verified from the installed `Lib`) and its index. Re-run the `tree/` `rg`.
2. Fill `Configuration impact` (below) and get it checked; no value typed: every bound is an existing key.
3. One helper in `teardown.py`: `join_bounded(thread_or_executor, deadline)` and `ranked_bounded(errors, ...)` built on the existing `wait_due`/`Operation` machinery (no new primitive). Fix G2-G5, R1-R4, then G6-G7 (if G7 is confirmed).
4. G1: hard-entry catch of `BaseException`, publish, sweep, `_exit`; the in-process `main()` contract is unchanged.
5. Docs: `docs/execution.md` (hard entry behaviour), `docs/implementation-notes.md`, the profile comments of the keys whose reach grew (`runtime.teardown_timeout_s`, `storage.map_timeout_s`), `waits.py` `goes_to` text.
6. Structural gate: one test that walks `src/` with `ast` (not a word list) and finds calls to `get`/`result`/`acquire`/`wait`/`join`/`shutdown(wait=True)` without a timeout argument, and compares them with an allowlist file (`tests/.../unbounded_waits.json`: `file`, `function`, `why`, `class`); an unlisted site fails. This turns the audit into a regression guard.

**Finish line (checkable):**
- `rg`-based list and the allowlist agree: the gate test passes and every row of A is either removed from the unbounded set or on the allowlist with a class and a reason.
- For each of G1-G5, R1-R4: a stuck-peer test with a labelled double and a non-default `teardown_timeout_s` (for example 0.3 s) that returns inside `timeout + slack`, leaves an `Abandoned`/`Unsettled` record, and does not hang; run through `tools/agent-workflow/test_slot.py`, `-n` at most 2.
- G1: a subprocess test of `entry()` with a command body raising `RuntimeError`-derived `BaseException` while a non-daemon pool thread is blocked: the process ends before `forced_deadline()` + slack with the expected code (labelled `_exit` seam for the in-process variant; `-X faulthandler`, test timeout, never `faulthandler_timeout`).
- Refusal tests: a missing `runtime.teardown_timeout_s` / `storage.map_timeout_s` is still refused (already tested; re-run), a negative or over-`TIMEOUT_MAX` value refused by `wait_problem`.
- Targeted mutants (3-10) on the changed lines; `ruff check`, `ruff format --check`, `mypy` on changed files; `not_run` for Linux `pidfd`/POSIX paths on this Win32 host.

**Estimate of changed files:** src 9-11 (`teardown.py`, `cli/main.py`, `dedup/run.py`, `decode/pool.py`, `gpu_pass/shard.py`, `gpu_pass/fetch.py`, `storage/scratch.py`, `timing.py`, `gpu_pass/channel.py`, `gpu_pass/devices.py`, `storage/layer.py`; `vlm/images.py`, `vlm/ledger.py` conditional); tests 7-9 (one new per site family plus the gate and its allowlist); docs 4-5 (`docs/note/N2xx` + index, `docs/execution.md`, `docs/implementation-notes.md`, `waits.py`/example comments); about 22 files. Overlap risk with T-023 and T-032: none in `tree/`; `storage/layer.py` and `teardown.py` are shared with other lifecycle work, so merge order matters.

### Configuration impact

| Value | Path | Source | Change |
|---|---|---|---|
| teardown budget for joins, shutdowns, owner `rank` and the hard-entry sweep | `runtime.teardown_timeout_s` | schema + `waits.py` `WAIT_KEYS`, `configs/curation.example.yaml:42` | reach grows to G1-G5, R1-R4; stays `deploy_required` in base and server profiles (decision 445); example and dev profile carry a value |
| ordered map and prefetch | `storage.map_timeout_s` | same, `:55` | no new reach (already used by B1, C3) |
| VLM request | `vlm.backends.<n>.timeout_s` | same, `:473` | reach grows to G6, G7 |
| worker stop and shard | `gpu_pass.worker_stop_s`, `shard_timeout_s`, `concepts.run.*` | same | no change |
| **new keys** | none proposed | n/a | Q1: a hung-without-stop watchdog would need one key per stage; not proposed |

Configuration audit rows (to fill at handoff): one row per key above with its non-default override test (a stuck double returns near the set value) and refusal test (missing or invalid value refused), plus the allowlist rows classified `protocol-bound` / `safety-bound` with the reason. Retained literals in the changed path: `QUEUE_POLL_S = 0.2` (`decode/run.py:61`, safety-bound), `PARENT_POLL_S` (protocol-bound), `READ_BACKSTOP_FACTOR` (artifact-bound, `waits.py`); the build adds none.

## Steps

- Step 0 (this turn): audit of `src/` with `rg` plus reading each site; table written; no code changed.

## Build turn 1 (2026-11-24, head `8bbf7333`; partial: step budget spent at a clean boundary)

Re-read on current bytes: T-030PP item 10 (`T-030PP.md:1887`): the 3 owner `rank` sites lack a **behavioural hostile test**, not a time bound (`rank` with `detached_describe` runs no received code). So R1-R4 need hostile tests, not a source change; R2 already has one. Line numbers of G1-G7 are unchanged at `8bbf7333`.
CPython 3.12.10 (installed `Lib`, source-verified, note N210 still to write): `concurrent/futures/thread.py:23-37` `_python_exit` joins every executor worker without a timeout and is registered by `threading._register_atexit`; workers are non-daemon `threading.Thread` (`:198`); `threading.py:1575-1625` `_shutdown` runs those atexits, then acquires every non-daemon thread's lock without a timeout.

Changes:
- `teardown.py`: `close_deadline`, `await_settled` (holds `cancel.publications` check-to-wait, `wait_due` + `POLL_S` heartbeat, `Abandoned` row kept and attached; `Cancelled` after a stop else `OperationCutoff`), `join_bounded`, `join_in_command`, `wake`, `exit_settled`, `abandoned()`. `cancel.py`: `teardown_seconds()` accessor. No new key, no typed value.
- G1 `cli/main.py`: hard entry `_hard_end` (sweep in `forced_deadline()`, one `detached_line` notice, publish, `_exit(1)`), on both raise routes, skipped once `cancel.forced()`; called before `cancel.end()` (which drops the clock). Normal hard exit also `_exit`s when `teardown.abandoned()` is non-empty (an abandoned executor worker would hold `_python_exit`).
- G2 `dedup/run.py`: ordered `await_settled` per future (stop-relative, decision 467), failure path `shutdown(wait=False, cancel_futures=True)` + bounded settle; key `gpu_pass.teardown_timeout_s` (= `runtime.teardown_timeout_s`).
- G3: `InlinePool` is a labelled TEST DOUBLE, off the run path: allowlisted `test-only`, no change.
- G4 `gpu_pass/shard.py`: `Prefetcher(..., teardown_s=)` required keyword, `__exit__` bounded. G5 `gpu_pass/fetch.py`, `storage/scratch.py`: heartbeat joins bounded by the published command clock (no clock = no command: unbounded, **PM decision pending user review**).
- G6: allowlisted protocol-bound (decision 467). G7 `vlm/ledger.py`: proven gap fixed: a `BaseException` from the refill left `_refilling` set and parked peers forever; now always reset and notify; a terminal error is never swallowed by the early-refill return.
- Gate: `tests/test_unbounded_waits.py` (ast; ContextVar reads excluded structurally; stale rows fail) + `tests/unbounded_waits.json` (47 rows, classes and reasons). Stuck-peer tests: `tests/test_hang_bounds.py` (+ child `tests/hang_entry_child.py`), `SECONDS = 0.3` non-default.

Checks (actual): ruff check clean ("All checks passed!") on the 12 changed files; `ruff format --check` clean after 2 manual reflows (last run on all 12 before the final `cli/main.py` edit; `ruff check` re-run after it). Pytest through `test_slot.py`, `-n 2`: `tests/test_hang_bounds.py tests/test_unbounded_waits.py tests/cli tests/gpu_pass/test_data.py tests/dedup tests/vlm tests/storage/test_storage_scratch.py`: **1443 passed, 2 skipped** in 416.78 s. Before the `cancel.forced()` guard, `tests/cli/test_curate_fix7.py::test_r7_1_premortem...` failed (second `_exit` via the double): fixed.

not_run (budget): mypy win32/linux; targeted mutants; remaining suites `tests/decode`, rest of `tests/gpu_pass`, `tests/storage`, timing/teardown tests; R1/R3/R4 hostile behavioural tests (`devices._run`, `timing.stop`, `layer.prefetch`); `docs/note/N210` + index, `docs/execution.md` (hard entry), `docs/implementation-notes.md`, `waits.py` `goes_to`; Configuration audit rows; `tree/` rg re-run (the gate now covers `src/curation/concepts/tree/`: 0 findings there). Configs sweep and `test_config_key_effect`: no `configs/` key or comment changed. Linux POSIX paths: Win32 host.
T-032 at its merge: the gate test fails on any new unlisted wait; re-check the new probe-stage files under `src/curation/` that branch `t032` adds (not read here).

## Build turn 2 (2026-11-24, base checkpoint `6a18c46d`)

Progress 1: R1/R3/R4 hostile tests written (`tests/cli/test_fix3x2_findings.py`, `test_r1_sampler_stop_*`, `test_r3_prefetch_release_*`, `test_r4_vram_probe_*`: `_HostileCommand` double, received `_Hostile` failures, 0 owner hooks, raise within 0.2 s): **pass on the current bytes, so no source defect and no source change** (item 10 is closed by the tests; mutants M7-M9 show each guards its site). Next: answers (a), (b).
Progress 2: (a) the gate now also flags `await_settled(..., lambda: None)`; `teardown.join_in_command` is allowlisted `safety-bound`; `docs/execution.md` states the heartbeat bound holds inside a command only. (b) `cli/main.py`: the abandoned-worker branch is split from the unsettled-children branch and runs `logging.shutdown()` after the exit record and notice writer, then `_exit(status)`; `_hard_end` also flushes `logging` before `_exit(1)`. The two `logging.shutdown` sites are allowlisted. Skipped library `atexit` handlers (source-verified, N210): `multiprocessing.util._exit_function`, `weakref.finalize._exitfunc`, `concurrent.futures` `_python_exit` (the point), `pyarrow.fs.ensure_s3_finalized`, `PIL.Image` `core.clear_cache`; `rg atexit src` finds none of the project's own. Tests: `test_an_abandoned_worker_ends_the_hard_entry_after_record_and_logging` (order freeze, seal, logging, exit 0) and its control `test_without_an_abandonment_the_hard_entry_returns`.
Progress 3: N210 note + index row; docs: `docs/execution.md` (2 bullets in Ctrl-C), `docs/implementation-notes.md` (T-HANG section), `waits.py` `goes_to` of `runtime.teardown_timeout_s`, `configs/curation.example.yaml:42` comment (a `configs/` comment changed, so `tests/profile` including `test_config_key_effect.py` and the profile sweep ran; no value changed). mypy, ruff, format clean. Mutants 10/10 killed.

### Checks (turn 2, exact)

- `ruff check` (14 files): `All checks passed!`; `ruff format --check`: `14 files already formatted` (after 3 manual reflows).
- `mypy --platform win32` and `--platform linux` (14 files): `Success: no issues found in 14 source files` (both).
- New and hostile tests: `tests/test_hang_bounds.py tests/test_unbounded_waits.py tests/cli/test_fix3x2_findings.py`: 44 passed in 9.02 s (before the last reflows; re-run in the suite below).
- Mutants (`.tmp/T-HANG/mutants.py`, overlay copy of `src/curation`, 4.6 MB, `-o pythonpath=<copy>`; `mutants.log`): M1 `await_settled` kind swapped: killed (by the 300 s runner timeout: the swapped `Cancelled` is a `KeyboardInterrupt` and stalled the pytest session; no process left, checked by PID listing); M2 `exit_settled` swallows without in-flight: killed; M3 ledger back to `except Exception`: killed; M4 drop `not cancel.forced()`: killed (`test_curate_fix7`); M5 drop `logging.shutdown()`: killed; M6 invert the abandoned test: killed; M7/M8/M9 drop `describe_error=detached_describe` at `timing.stop`, `layer.prefetch`, `devices._run`: killed; M10 skip `_hard_end` on the body-error route: killed (subprocess test). **10/10.** A first run without the `-o pythonpath` override tested the worktree bytes (pyproject `pythonpath = ["src"]` wins over `PYTHONPATH`): discarded.
- **Suite result** (`test_slot.py`, `-n 2`, final bytes): `tests/test_hang_bounds.py tests/test_unbounded_waits.py tests/cli tests/profile tests/gpu_pass tests/storage tests/stages` (decode tests live in `tests/stages`; there is no `tests/decode`, a first launch naming it collected nothing and was discarded; `tests/profile` holds the profile sweep and `test_config_key_effect.py`; timing is `tests/gpu_pass/test_timing.py`): **4681 passed, 27 skipped, 0 failed** in 1251.57 s. Not re-run in turn 2 (modules unchanged since the turn-1 run): `tests/dedup`, `tests/vlm`. not_run: `tests/concepts`, `tests/review`, `tests/router`, `tests/flags`, `tests/ground_truth`, `tests/export` (import `teardown`/`cancel`, changed in turn 1 only by additions; for the PM checkpoint run); digest-pin suites (no pinned digest input changed); Linux runtime (Win32 host).

### Configuration audit

| Key | Validated by | Example profile | Non-default override test | Refusal test | Reach added here |
|---|---|---|---|---|---|
| `runtime.teardown_timeout_s` | `local_interval` per stage, `waits.py` `WAIT_KEYS` (`lock`) | `curation.example.yaml:42` `deploy_required`; `curation.dev.example.yaml:21` 0.3 | `tests/test_hang_bounds.py` (0.3 s through `join_bounded`, `Prefetcher(teardown_s=)`, `bind_teardown` for the heartbeats and the G1 child); `tests/profile/test_e2elarge_profiles.py:93` (profile value 0.3 reaches the config) | `tests/gpu_pass/test_worker_boundary.py::test_local_interval_refuses` (None, sentinel, 0, -1, nan, inf, 10**100); `tests/profile/test_wait_limits.py::test_a_wait_the_platform_cannot_take_is_refused_at_load_naming_the_key[runtime.teardown_timeout_s]`; missing key: `tests/profile/test_t030p3_schedule_profile.py:65` | G1 sweep, G2 settles, G4 join, G5 joins (command clock) |
| `storage.map_timeout_s` | same | `:55` `deploy_required` | unchanged (`test_e2elarge_profiles.py:93`, 1.7) | same files, `[storage.map_timeout_s]` | none (semantics unchanged) |
| `vlm.backends.<n>.timeout_s` | `waits.py` | `:473` | unchanged | unchanged | none: G6 stayed allowlisted, G7 fixed without a timeout |
| new keys | none | n/a | n/a | n/a | n/a |

Retained literals in the changed path: `POLL_S` (cancel, heartbeat of `wait_due`, safety-bound, existing); `oc.EXIT_REFUSED` (protocol-bound exit code 1); test-only `SECONDS = 0.3`, `SLACK = 1.5`, 5.0 s double waits. None added to `src/` as a deployment value.

T-032 merge re-check list: every file branch `t032` adds or changes under `src/curation/` (not read; the gate fails on any unlisted wait there); `tests/unbounded_waits.json` rows of a changed file.

## Noticed, not done

- `timing.py:319` and the other owner `rank` sites: identity inferred, to be confirmed (Q3).
- T-030 items 1 (RR5-1, RR5-2) are lifecycle neighbours of G1/R1-R4; not touched.
- `docs/note` entry for the CPython shutdown-join claims is missing (U2).

## Handoff

- **Current status:** build complete for review: plan steps 1-6 done, finish line met (see turn 2 checks and the suite result); not committed.
- **What was already done:** helper and fixes G1, G2, G4, G5, G7; G3/G6 classified; gate + 50-row allowlist; stuck-peer tests per G1-G5, G7 and the (b) exit; R1/R3/R4 hostile tests (no defect); N210; docs; Configuration audit; 10/10 mutants; ruff, format, mypy win32 + linux clean.
- **What the next agent must do:** review the delta `6a18c46d..` and turn 1 (`8bbf7333..6a18c46d`) as one change (high-risk: process lifecycle, so pre-mortem and two reviewers); at the T-032 merge, run the gate and classify new rows.
- **What must not be repeated:** do not add a key or type a value; do not re-derive the CPython claims (N210); do not re-scan by hand (the gate is the list); run mutants with `-o pythonpath=<copy>` (pyproject `pythonpath` otherwise tests the worktree).
