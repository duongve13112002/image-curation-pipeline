# T-GPUSTART: GPU worker start and settle bounds on the dev machine

## Brief header

- **Goal:** the GPU worker start, graceful stop, reap and VRAM-return waits of S2 and S3 are bounded by validated keys measured for that wait class on the dev machine, so a correct run never fails on the CPU teardown clock `runtime.teardown_timeout_s` (R-031, R-037, R-040; decisions 438, 445, 464, 468, 470, 517).
- **Done check (build round):** the red tests of section 4 fail on `dfe55103` and pass after the change; the named suites pass; the measurement evidence report exists with every sample; the T-032 H2 score resume passes S3 on the dev profile (PM job).
- **Scope (this round):** this file only. No code, no test, no GPU, no model, no network, no commit.
- **Out of scope:** `storage.map_timeout_s` redesign (decision 468, its own task); CPU stop-relative waits; the cause of the 8-10 s VRAM release (decision 502 measurement), except that the job of section 5 records it.
- **Output:** reply under 15 lines; details here. **Step budget:** about 40 tool calls. **Run limit:** Step 0 by 26/11 12:00. **Trivial:** no.

## Task brief

- **Task name:** T-GPUSTART. **Responsible role:** dev (Step 0). **Model:** Claude Code, claude-opus-5-5 (as reported by the session; effort not stated to me).
- **Current status:** Step 0 written, stopped for PM approval.
- **What was already done:** T-032 B10 read the start path (`.tmp/worktrees/t032/tasks/active/T-032.md` lines 1172-1176); decisions 472 and 502 widened the A6 smoke overlay to 10 then 30 s for the same class (`configs/curation.dev.a6.yaml:8-11`).
- **Constraints:** no `.secrets/`; no Git writes; PM-owned files untouched.
- **What must not be repeated:** re-tracing the start wait (done below with file:line); retrying H2 score on 0.3 s.
- **Ignored evidence paths:** `runs/e2elarge/run-record.md` (heading "T-032 H2"), `.tmp/worktrees/t032/tasks/active/T-032.md`, `tasks/active/T-002b-A6.md` "Widening, step 3".

### Research required before code

1. Pipe buffer size of `subprocess.Popen(stdin=PIPE)` on Win32 in the installed CPython (`_winapi.CreatePipe(None, 0)`): does `writer.flush()` of the bootstrap payload (`stdio.py:156-159`) block until the child interpreter has started and read it? If yes, the start wait includes interpreter boot plus `import curation.cancel` in the child (`stdio.py:15,67-71`). Check against installed `subprocess.py` and note N206.
2. Win32 `TerminateProcess` and process-handle signalling when the process holds a CUDA context (does `poll()` stay `None` until the driver frees VRAM?). Primary: Microsoft docs plus a dev measurement (section 5); classify as experiment.
3. Installed `torch` CUDA context teardown on interpreter exit (time from `("stop",)` to exit) - experiment only, no external number quoted.

### Configuration impact

| Setting | Today | Proposed |
|---|---|---|
| `runtime.teardown_timeout_s` (`profile/model.py:643`, `profile/reads.py:117`, `profile/waits.py:212`; dev 0.3 `configs/curation.dev.example.yaml:21`; base `deploy_required` `configs/curation.example.yaml:42`) | also bounds GPU worker start, graceful stop, reap, relay drain, VRAM-return and sampler start | stop-relative CPU clock and normal close of project-owned threads only; no GPU worker wait uses it as its bound (meaning change: needs a user decision, Q1) |
| `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s` (dev 30, `curation.dev.example.yaml:63,70`; base `design_required`) | documented "a worker still alive this long after the stop signal is killed", but silently capped by the 0.3 s deadline (`gpu_pass/run.py:829,860`) - an ignored configured value, class `defect` | honoured as the graceful-exit window at normal close |
| NEW `gpu_pass.worker_start_timeout_s`, `concepts.run.worker_start_timeout_s` | none | admission to adoption of one worker (custody start); dev value measured; base/server `deploy_required` |
| NEW `gpu_pass.worker_exit_timeout_s`, `concepts.run.worker_exit_timeout_s` | none | kill or exit to reaped, relay drained and VRAM back within tolerance; dev value measured; base/server `deploy_required` |
| `vram_check.query_timeout_s` | per query, but the return window is capped by the teardown deadline (`run.py:361-379`, `schedule.py:600`, `dedup/vram.py:87`) | unchanged per query; the return window becomes the exit bound |
| Approval manifest, `test_config_key_effect` rows, digest pins of dev/base/server/A6/H2 profiles | - | move with the new keys (section 4) |

## Step 0

### 1. Root cause (source-verified reading, not an experiment)

Every wait class bounded by `runtime.teardown_timeout_s` (rg `teardown_timeout_s|stop_cutoff` in `src/`):

| Class | Bound | Sites | Hit by a GPU / model-loading worker |
|---|---|---|---|
| A. Admission-bounded start (no stop needed) | admission + s | `gpu_pass/custody.py:64-75` (via `cancel.py:223-232` `admitted=`), passed by S2 `gpu_pass/run.py:333` and S3 `concepts/schedule.py:414`; `external.py:294-306` (sampler `timing.py:274`, VRAM probe `devices.py:164`); `gpu_pass/run.py:687` sampler construction `operation_deadline` | **yes**: H2 attempt 2 |
| B. Normal-close settle (no stop: now + s) | now + s | worker settle `gpu_pass/run.py:827-831` (`results.interval`), grace capped `run.py:860`, kill retire `custody.py:199`, relay drain `custody.py:191`, `channel.py:265,295-297`; teardown sequence `run.py:359-379` (sampler stop, VRAM check); S3 `schedule.py:597-634`; S4 `dedup/vram.py:84-95`; sampler stop `timing.py:297-308` | **yes**: H2 attempt 3 and T-032X P6 (`unsettled worker teardown`, then "VRAM return query was not started before the teardown cutoff") |
| C. Stop-relative (first stop + s) | stop + s | `cancel.py:266-271`, decode `pool.py:163`, `run.py:255-267,401`; storage `pool.py:445-454`, `layer.py:339,647`; router `run.py:399`; review `run.py:467`; VLM `client.py:301,1266`; pairs `dedup/run.py:459-468`; producer join `gpu_pass/shard.py:204,409,453`; preflight `teardown.py:535-554` | only after a stop; a GPU worker killed at stop + 0.3 s still needs its reap time (A6: 10.016 s seen, decision 502) |

Why attempt 2 fails: the start wait covers parent thread start, `children.starting`, queue creation, `make_args`, writer-fence file, `Popen` and the bootstrap write (`custody.py:82-117`, `stdio.py:103-159`) - all within 0.3 s of admission on a loaded Win32 machine; the record (deadline 592315.175, observed .187) matches. The model load itself is after "ready" (`worker.py:88`) and is not in this wait; the brief's "a worker that loads a model" applies to class B, not A. Why attempt 3 fails: at normal close the deadline is now + 0.3 s and the graceful window `min(deadline, now + worker_stop_s)` collapses to 0.3 s, so a CUDA worker that needs seconds to exit and free VRAM is killed and reported unsettled.

Why earlier e2elarge GPU runs passed: they ran 19-21/11, before T-030PP added the key and both bounds (git: admission bound `5d4062e8`, settle deadline `2bf6faf4`, dev 0.3 s `471eb462`, all 2026-11-23). **Correction to the brief:** T-HANG `41635074` did not touch `custody.py` or `channel.py` (`git show --stat`); it added stop-relative class C waits. A6 runs on 25/11 passed only with the 10/30 s overlay (decisions 472, 502).

### 2. Bug class audit

- S2 GPU pass: classes A and B, all sites above. S3 concepts and S3 probe: same lane and settle code (`schedule.py:414,627`) plus `schedule.py:600,634` parent-step wait (CPU storage; stays on the teardown key). S4: no worker process; VRAM-return window `dedup/vram.py:87` (class B, GPU). S7 VLM and review: HTTP and agent jobs, stop-relative only (class C), no start wait on this bound. Decode pools: CPU processes, no admission bound (rg `admitted` finds none), stop-relative; covered by the T-030PP CPU measurement. Sampler and nvidia-smi probes (`external.py:294`, `run.py:687`): class A on a CPU subprocess spawn; same Win32 spawn cost, so the same start key applies.

### 3. Fix design (one mechanism)

A per-class lifecycle bound object `WorkerBounds(start_s, stop_s, exit_s)` built once from the stage settings and passed to `WorkerLane.start`, `_settle_stage`/`_finish_stage`, the VRAM-return step and `ExternalCommand.wait_started`, replacing the bare `interval`. Rules: start = admission + `worker_start_timeout_s` (a recorded stop still shortens it to stop + teardown); normal close = graceful `worker_stop_s`, then kill, then `worker_exit_timeout_s` for reap, relay drain and VRAM return; after a recorded stop = kill at stop + `teardown_timeout_s`, then `worker_exit_timeout_s`; the third press still forces (decision 470). CPU class C sites stay on `teardown_timeout_s`. Values: dev profile from the section 5 measurement with decision 445's rule (max plus one observed range, rounded up to 0.1 s); base and server keep `deploy_required`. This changes what `runtime.teardown_timeout_s` bounds (decisions 438, 445 user answers) and lets a stopped command wait past stop + teardown for a GPU reap: **user decision needed** (Q1). Dropped narrow option: raise the dev `teardown_timeout_s` to 30 s (decision 502 style) - it hides the class, slows every CPU stop and keeps `worker_stop_s` ignored.

### 4. Tests (build round)

Red at the intended assertion on `dfe55103`, labelled doubles, scaled timings (teardown 0.05 s, other bounds 2 s):
1. `WorkerLane.start` with a launcher double whose start takes 0.2 s: today `GpuPassError ... during worker start`; expected adopted. Refusal: `worker_start_timeout_s` 0.05 raises at the start cutoff.
2. S2 `teardown` with a worker double exiting 0.3 s after `("stop",)`: today unsettled and killed; expected graceful exit, no kill, `report.unsettled == ()`.
3. S3 schedule normal close, same double (`tests/concepts/test_s3_spawn.py` style).
4. VRAM return reaching baseline 0.3 s after exit (S2, S3, S4 `dedup/vram.py`): today "not started before the teardown cutoff"; expected returned.
5. Sampler `ExternalCommand.wait_started` with a 0.2 s spawn: expected started.
6. Stop path: recorded stop, worker killed at stop + teardown, reaped within exit bound; third press forces at `forced_deadline`.
Config: per new key a refusal test (absent, `deploy_required` in a ready profile, 0, negative, bool, string) and a non-default override test observed at the cutoff; `worker_stop_s` override now observable (graceful window); `test_config_key_effect` rows; `profile/reads.py` and `profile/waits.py` entries; approval-manifest paths. Suites: digest-pin suites (located with `rg -l "digest|sha256" tests/profile tests/cli`), `test_evidence_hash_scopes`, `test_json_depth`, configs sweep (`rg -l "configs/" tests`), `test_config_key_effect`, `tests/unbounded_waits.json` users (`test_unbounded_waits`, `test_hang_bounds`), and every test importing `gpu_pass/custody.py`, `gpu_pass/run.py`, `gpu_pass/channel.py`, `concepts/schedule.py`, `dedup/vram.py`, `external.py`, `timing.py`, `gpu_pass/settings.py`, `profile/model.py`.

### 5. GPU measurement job (one job; PM sends the peer notice)

Prerequisite: the build adds evidence-only durations to the pass report: `start_s` (admission to adoption), `ready_s` (adoption to "ready"), `graceful_exit_s` (stop sent to exit), `reap_s` (kill or exit to reaped and relay drained), `vram_return_s` (exit to VRAM within tolerance). Job: `nvidia-smi` baseline (per-device VRAM and processes), wait if held (S07); a measurement overlay with every bound at 30 s (decision 502 precedent, never refusing); 10 fresh-worker S2 and 10 S3 starts on a one-shard fixture root with fresh run ids (no resume skip), plus 3 runs with a recorded stop mid-shard for the kill path; per run `nvidia-smi` after, VRAM back to baseline, no own process on the GPU. Evidence report `runs/gpustart/measure.md` plus a `docs/note/` entry: every sample, min, max, the rule, the proposed dev values; this also serves the decision 502 "why 8-10 s" measurement (decision 517 authorizes it).

### 6. Questions (ranked, with proposed answers)

1. Change the meaning of `runtime.teardown_timeout_s` so GPU worker start, exit and VRAM return use their own keys, and a stopped command may wait `worker_exit_timeout_s` past stop + teardown for a GPU reap? Proposed: yes (user decision; recorded in DECISIONS_INDEX).
2. Two new keys per stage block (`gpu_pass`, `concepts.run`) or one shared `runtime.gpu_worker.{start,exit}_timeout_s`? Proposed: per stage block, beside `worker_stop_s`.
3. Margin rule: decision 445's (max plus one observed range, rounded up to 0.1 s) on 10 samples? Proposed: yes.
4. Interim for H2: may the PM rerun S3 on an H2 overlay with `teardown_timeout_s: 30` (decision 502 precedent) before the fix lands? Proposed: yes, smoke-only, labelled.
5. Should the sampler/nvidia-smi spawn (class A on CPU) share `worker_start_timeout_s` or get `vram_check.spawn_timeout_s`? Proposed: share the stage start key.

### Plan (build round, after approval)

1. Research rows 1-2; 2. red tests 1-6; 3. `WorkerBounds`, keys, settings, profiles, manifest; 4. config tests and suites; 5. instrumentation; then the PM's GPU job and the dev values. Finish line: section 4 tests green, suites green, evidence report, H2 S3 passes.

## Steps

- Step 0 (2026-11-25): traced all `teardown_timeout_s`/`stop_cutoff` sites; wrote this plan. Next: PM approval.
- Build 1 (2026-11-25, decisions 520-521): red tests `tests/gpu_pass/test_gpustart.py` (8). Run on a scratch copy of `src/` at `c344124f` (`.tmp/T-GPUSTART/base`, 4.6 MB; pytest `-o pythonpath=` override because `pyproject.toml` pins `src`): 5 S2 tests fail at the intended assertion (`unsettled worker 0 during worker start`; `unsettled worker teardown`; `VRAM return query was not started before the teardown cutoff`; stopped path `report.unsettled` non-empty); the start refusal test fails as `DID NOT RAISE`; the sampler test fails with `Cancelled: start unsettled at teardown cutoff` (a BaseException that ended that session; the test now converts it to `pytest.fail`). The short-exit refusal test passes on both (expected: refusal side).
- Build 2: code. `gpu_pass/bounds.py` `WorkerBounds(start_s, stop_s, exit_s, teardown_s)`; `WorkerLane.start(..., bounds)` (admission + start key, a stop shortens to stop + teardown); kill/relay retire on the exit key; `ResultChannel(raw, bounds)`; `_settle_stage` graceful = `graceful_cutoff(now)` (now + `worker_stop_s`, or stop + teardown), deadline = graceful + exit key; S2/S3 VRAM check deadline = step start + exit key; CPU steps after the worker step share one teardown clock anchored at the end of that step; S4 `dedup/vram.py` VRAM return on `gpu_pass.worker_exit_timeout_s`; `devices._run` no longer clamps a cleanup return read to stop + teardown; sampler `start_timeout_s` (refused when unset) and `ExternalCommand.wait_started(start_s=)`. Keys in `profile/model.py` (`DEP`), settings (both stages), `waits.py` (4 WaitKeys), `reads.py` `UNHASHED_CLOCKS` (the four keys stay out of the stage hash, like the teardown clock: no resume invalidation; PM decision pending user review), schema regenerated (`profile.v0.schema.json` +8 lines), profiles dev/base/server `deploy_required`, test helpers 10 s test-only, 11 test call sites moved to `WorkerBounds`. Process note: custody.py was edited by a scratch Python script (`.tmp/T-GPUSTART/edit_custody.py`) instead of Edit, against footer rule 15; content reviewed via `git diff`. Next: green run `green1` (S2, S3, S4, config suites).

### Left (step budget spent at about 120 calls)

- `green1` (`tests/gpu_pass tests/concepts tests/dedup` + `test_config_key_effect`, `test_schema_export`, `test_validation`, `-n 2 -x`, log `.tmp/T-GPUSTART/green1.log`): stopped at 2 failures, totals not printed because of `-x`. (a) `test_gpustart::...never_killed_and_vram_returns`: `VramNotReturned ... GPU 0: +4096 MiB` - the worker now exits gracefully (no kill), but the return check reads once and does not poll inside the exit window; whether `devices.check_returned` should poll until `worker_exit_timeout_s` (section 3 "VRAM back within tolerance") must be read and fixed. (b) `test_abandon::test_s2_returns_with_the_native_job_writer_still_blocked`: the held job writer is now waited for up to graceful + exit key (10 s test helper) instead of the 0.1 s `worker_stop_s`; decide whether the job-feeder release belongs to the exit bound (then the test sets `gpu_pass.worker_exit_timeout_s` small) or stays on `worker_stop_s`.
- Then the rest of the brief's sets: digest-pin suites, `test_evidence_hash_scopes`, `test_json_depth` (not found by Glob under `tests/`; locate), configs sweep, `tests/stages`, `test_unbounded_waits`, `test_hang_bounds`, `tests/cli`, `tests/storage`.
- Config refusal tests per new key (absent, `deploy_required` at ready, 0, negative, bool, string) in `test_gpu_settings.py` and `test_s3_settings.py`; S3 red tests 3 and 4 (S3 normal close, S3/S4 VRAM return); third-press force test (6b).
- Evidence-only durations (`start_s`, `ready_s`, `graceful_exit_s`, `reap_s`, `vram_return_s`) in `PassReport` (prerequisite of the GPU job, section 5); the measurement overlay with explicit generous values.
- 6-10 mutants; ruff, `ruff format --check`, mypy win32 and linux; docs (`docs/gpu-execution.md`, `docs/stages/S2-gpu-pass.md`, `S3-concept-scores.md`, `contracts/README.md`, N137, implementation-notes), `tests/unbounded_waits.json` texts; Configuration audit rows; scratch cleanup (`.tmp/T-GPUSTART/base`).
- Not started: GPU job (needs `READY FOR GPU`, not reached).
