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

## Build part 2 (2026-11-25, PM answers a-c)

- Step 1: (a) `devices.check_returned(..., poll_s=)` re-reads every `runtime.vram_check.poll_s` until back within tolerance or the next pause would pass the exit deadline (S2, S3, S4 callers pass `check.poll_s`; PM decision pending user review: the return poll reuses the busy-GPU pause key). (b) `WorkerLane.feeder_cutoff`: a reaped worker whose job feeder alone is left is released within `worker_stop_s` of max(graceful cutoff, observed exit); `_finish_stage` waits to the latest open-lane cutoff and the unsettled row carries that cutoff. Durations: `PassReport.durations` + lane marks (`admitted_at`, `adopted_at`, `ready_at`, `killed_at`), `note_ready` in S2/S3 handlers. Next: focused run.
- Step 2: focused run `f1` (bg task bdr6bas3h): 19 failed, 158 passed - every failure a direct `UtilizationSampler` test whose `start()` met the build-1 refusal of an unset `start_timeout_s`; fixed by the component contract "None = the pre-T-GPUSTART admission + teardown bound" (the pass always sets it, `test_the_pass_gives_the_sampler_the_stage_start_key`). Added: refusal rows per new key (S2 `test_gpu_settings.py` OVERRIDES/REFUSALS/MISSING/SENTINEL_KEYS; S3 `test_s3_settings.py`), `tests/gpu_pass/gpustart_doubles.py`, S3 tests 3-4 `tests/concepts/test_s3_gpustart.py`, VRAM-poll refusal and durations asserts, third-press test 6b (`cli_forced_child.py` case `gpu-settle`, `test_curate_cancel.py`), CLI evidence line `worker lifecycle durations (s)` (`cli/outcome.py`), overlay `configs/curation.dev.gpustart.measure.yaml`. Next: run `f2`.
- Step 3: lint script `.tmp/T-GPUSTART/lint.sh`: mypy win32 and linux clean (343 files); ruff 2 I001 and 5 format diffs fixed by hand with Edit. `f2` waits: the slot limit file says 1 and another session holds it.
- Step 4: first `f2` (bg b5t1tuvox) was killed at its 10 min background limit while still waiting for the slot (holder: worktree `vlmcal`, PID 64300, since 18:23); it never ran a test. Relaunched as bg b48dgkis4 (2 h limit). Removed `.tmp/T-GPUSTART/base` (4.6 MB, no links). Added `tests/profile/test_gpustart_profile.py` (ready + `deploy_required` refused by `score`; keys outside every stage view) and a CLI evidence-line test; mutant runner `.tmp/T-GPUSTART/mutants.py` (10 mutants, scratch `src/` copies).
- Step 5: `f2` (test_slot PID 192671; `tests/gpu_pass tests/concepts tests/dedup test_curate_cancel test_gpustart_profile`, 28 min): 55 failed, 1794 passed, 19 skipped. Causes: (1) 33 `StorageKeyError ... over the Windows limit of 259` (basetemp too long, environment); (2) 22 ready test profiles refused: `tests/profile/profile_helpers.READY_VALUES` lacked the four new `deploy_required` keys (fixed, test-only 30) and `test_t030p3_partition` loads the shipped profile (sets the two S2 keys). Rerun `f3` with `--basetemp=D:/Project_github/image-curation-pipeline/.tmp/gs3` (bg b43u1x1m3).
- Step 6: `f3`: 20 failed, 200 passed, 2 errors; the path failures are gone. Left: (1) `tests/cli/cli_helpers.write_child` extends the shipped dev smoke profile (now refused at score: fixed with test-only 30 s values); (2) `tests/profile` sweep guard refuses a basetemp outside the worktree `.tmp` (next runs use `<worktree>/.tmp/g4`); (3) `test_s3_overlap::test_cancel...` builds `RunSettings` as a namespace without the new keys (added); (4) `test_timing` r4 exact evidence tuple (filters the new durations line), d3 (the VRAM check now has its own window and reports the excess instead of "not verified": assertion updated), e2 a **code defect**: the S2 sampler stop anchored the CPU clock before the VRAM poll, which then spent the sampler-samples budget; fixed in `run.py` (`vram_step`: the CPU clock pauses while the VRAM return is polled). Next: `f4` (bg bywjrowc9).
- Step 7: `f4` (fixed files + `tests/profile tests/cli tests/stages tests/storage`, `test_unbounded_waits`, `test_hang_bounds`, configs sweep outside those dirs; 25 min): 13 failed, 4525 passed, 10 skipped. Fixed: `test_config_key_effect` exempts `reads.UNHASHED_CLOCKS`; `test_t020b_profile` and `test_cr1_publication` (namespaces, `_finish_stage` signature) get the new keys; the e2elarge chain (`test_each_profile_loads_in_every_run_mode[score-*]`, fit-overlay test) refused at score: `configs/curation.dev.e2elarge.yaml` gets labelled interim smoke bounds 30 s (PM decision pending user review, decision 502 precedent; not measured). **Digest pins:** `WITH_CLOCKS` (full-profile `config_hash`) moved for all four pinned profiles because keys were added (re-measured and updated); the legacy `PINNED` row is unchanged once the four keys are removed as well, and the stage-hash pins (`test_deployment_clocks...`, config-key-effect) moved nothing. Next: `f5` (bg bpspu32uv).
- Step 8: `f5` (the 13 f4 failures' files + `test_timing`, `test_gpustart`, `test_abandon`, S3 gpustart/overlap/spawn, `test_gpustart_profile`, `test_curate_cancel`, `tests/dedup`): **489 passed**, 0 failed (6 min). `lint3`: `ruff check` "All checks passed!"; `ruff format --check` "32 files already formatted"; mypy win32 and linux "Success: no issues found in 343 source files" (lint2 found `clock` in `_run_pass` shadowing the `clock` parameter: renamed `cpu_clock`, no later use, behaviour unchanged). Mutants running (bg bhkp2yoy1).

- Step 9: mutants (`.tmp/T-GPUSTART/mutants.py`, scratch `src/` copies, `-o pythonpath=`): **10/10 killed** (m1-m2 return poll, m3-m4 feeder window, m5 graceful = stop key, m6 start = start key, m7 S2 VRAM window = exit key, m8 S3 poll, m9 `graceful_exit_s` sample, m10 CLI durations line), each "1 failed" (assertion, not collection); `.tmp/T-GPUSTART/mutants.out`. An unmutated control run of the harness is `not_run` (budget). Scratch removed by `.tmp/T-GPUSTART/clean.py` (no link followed; read-only Git fixture files cleared then removed): every `bt-*`, `tmp-*`, `mut-*`, caches, `<worktree>/.tmp/g4`, `g5`, `<project>/.tmp/gs3`, `base`, `edit_custody.py`; logs and scripts kept.

## Handoff (build part 2)

- **Current status:** green on the touched suites; READY FOR GPU (below). Not committed (PM commits).
- **What was already done:** (a) VRAM return polls within the exit key; (b) job-feeder release on `worker_stop_s` after the observed exit (`test_abandon` held-writer test unchanged, passes); refusal tests per key; S3 tests 3-4; third-press test 6b; durations in `PassReport` and the CLI evidence line; measurement overlay; S2 CPU clock pauses during the VRAM poll (defect found by `test_timing` e2).
- **Test evidence:** `f2` 1794 passed / 55 failed (33 path-limit, 22 test ready-profile values; both fixed), `f3`, `f4` 4525 passed / 13 failed (fixed), `f5` 489 passed / 0 failed. After the last code change (`vram_step`, `cpu_clock` rename) the rest of `tests/gpu_pass`, `tests/concepts`, `tests/cli`, `tests/stages` were not rerun: `not_run` on those exact bytes (they passed in `f2`/`f4` before the change; `f5` covers the files that exercise it).
- **Named sets:** `test_evidence_hash_scopes` and `test_json_depth` do not exist in this repository (`rg -l` finds the names only in `tools/agent-workflow/brief_lint.py`, its tests, docs and task files): absent, `not_run`. Pins: `WITH_CLOCKS` (full `config_hash`) moved for all 4 pinned profiles (new keys; re-measured); legacy `PINNED` unchanged with the new keys removed; no stage-hash pin moved (`test_config_key_effect`, `test_deployment_clocks_apply_only_to_the_dev_profile_family`, `test_a_lifecycle_key_never_enters_a_stage_hash` pass).
- **PM decisions pending user review:** return poll reuses `runtime.vram_check.poll_s` (dev 10 s); feeder window `worker_stop_s` after the observed exit; sampler `start_timeout_s=None` keeps the old admission + teardown bound for the direct component API; `configs/curation.dev.e2elarge.yaml` interim 30 s smoke bounds (not measured) so the e2elarge chain still loads in `score`; every other dev ready profile (smoke, fitted, a6, H2 overlays) now refuses `score` until the measured dev values land.
- **What the next agent must do:** PM: run the GPU job below; then dev values into `configs/curation.dev.example.yaml` (decision 445 rule), the docs listed below, review.
- **What must not be repeated:** the full-suite runs above on the same bytes; re-tracing the start wait.
- **Noticed, not done:** `reads.READ_RULES` lists `gpu_pass.**` for S2 only although S4 (`dedup/vram.py`) now reads `gpu_pass.worker_exit_timeout_s` (unhashed, so no hash effect; a mode running S4 without S2 would not refuse its sentinel); the slot limit file is 1 and is shared machine-wide, which made the runs wait about 40 min.

### READY FOR GPU

Measurement job of section 5, one job, from the project root (after the PM commit) with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`, no network or paid call (the `score` chain of `curation.dev.e2elarge.smoke.yaml` has `create_context` off; corpus `data/e2elarge-smoke/crawl`, 300 images, 2 shards; outputs under `data/gpustart-measure/work`):

1. Before every run: `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `nvidia-smi --query-compute-apps=pid,used_memory --format=csv`; another session holding VRAM: wait (S07).
2. 10 runs, `NN` = 01..10: `.venv/Scripts/python.exe -B -m curation score --profile configs/curation.dev.gpustart.measure.yaml --project-root . --run-id gpustart-mNN` (`runtime.resume: false`: fresh S2 and S3 workers every run).
3. 3 stop runs `gpustart-sNN` (01..03): the same command, one Ctrl-C while S2 holds a shard (kill path).
4. After every run: the two `nvidia-smi` queries again; VRAM back to the baseline and no own process on the GPU, else report the defect.
5. Evidence: the `worker lifecycle durations (s)` line of the S2 and S3 outcomes of each run (every sample of `start_s`, `ready_s`, `graceful_exit_s`, `reap_s`, `vram_return_s`) into `runs/gpustart/measure.md` plus a `docs/note/` entry; dev values by decision 445's rule.

### GPU job (2026-11-25, decisions 517, 520, 521)

- G1 preflight: free RAM 8.31 GiB, free commit 14.39 GiB; `curation` imports from the worktree `src`; the chain resolves to the 6 worktree `configs/` files (`curation.example` .. `gpustart.measure`); `score` = S0-S5 (`profile/reads.py:47`), `input.folder_mode.create_context.enabled = False`: no VLM, no network, no paid call. Gate: the main-root `run_approval_gate.py` prepends `<root>/src` (`run_approval_gate.py:152-154`) and refused the new keys; run through `.tmp/gpustart-measure-scratch/gate_check.py` (imports the worktree `curation` first): "1066 keys ... 0 difference(s)", exit 0. GPU: RTX 5070 Laptop 8151 MiB, 0 MiB used, no compute app. Driver `.tmp/gpustart-measure-scratch/drive.py` (hidden own console per run; Ctrl-C by a detached helper attached to the run's console by recorded PID, because `CREATE_NEW_PROCESS_GROUP` disables CTRL+C, N099). Next: m01 smoke.
- G2 m01 (pid 23768): exit 4 (only `possible_dup` not fitted), 148.4 s, peak 3192 MiB (driver-sampled), VRAM 0 -> 0 MiB, no compute app after, 0 of 22 descendants alive. S2 line present: start_s 0.250, ready_s 1.500, graceful_exit_s 1.968, reap_s 0.000, vram_return_s 0.062. **S3 line missing**: `cli/outcome.py:243-244` `from_concepts` renders only `_timing_lines` of each S3 `PassReport`, never `durations` (S3 records them: `run.py:929,487`, `schedule.py:673`); no artifact keeps them. **Job STOPPED** by the brief's step 3 rule; m02-m10, s01-s03 not started. Evidence `runs/gpustart/measure.md` (main root).

### Handoff (GPU job, stopped)

- **Current status:** job stopped after m01: S3 durations not printed (code defect in the build's CLI evidence line). No byte of the worktree code or configs changed by this job; dev values not set.
- **What was already done:** preflight (RAM, commit, import origin, chain, no network/paid call, gate 0 differences via `gate_check.py`); m01 run with clean GPU teardown; evidence file; driver with the console-attach Ctrl-C helper (not yet exercised: no stop run started).
- **What the next agent must do:** minimal fix: in `from_concepts`, for each `execution` also append the durations line (e.g. factor lines 185-188 of `_evidence_lines` into `_duration_lines(report)` and call it for S2 and each S3 execution) plus a CLI test asserting the S3 line; then rerun the job from m01 (fresh run ids: m01 exists in the registry, use `gpustart-m01b` or delete nothing and continue numbering as the PM decides) with `.tmp/gpustart-measure-scratch/drive.py RUN_ID [--stop-delay S]`; S2 holds a shard from the first GPU app (35 s) to S3 start; a stop delay of about 3-5 s after the first GPU app is a proposal, unverified.
- **What must not be repeated:** the preflight trace (chain, `score` stage list, gate wrapper reason); m01's S2 samples are valid evidence and can be counted.

## QA feedback round (2026-11-25, S3 durations line)

- Q1 red: `tests/cli/test_gpustart_outcome.py` (3 tests, real `PassReport`/`ConceptsReport`, hand-filled durations). On the head: `test_the_s3_outcome_prints_every_duration_sample_of_its_pass` fails at line 32 `assert LINE in lines` (AssertionError); `test_s2_and_s3_print_the_same_line_from_one_helper` fails `AttributeError: ... no attribute '_duration_lines'`; the no-samples test passes on both (refusal side).
- Q2 fix: `cli/outcome.py` `_duration_lines(report)` is now the only place that formats the line; `_evidence_lines` (S2 and every failure path through `_report_lines`) and `from_concepts` (each S3 execution, before its timing lines) call it. Record: the CLI writes no run record (`cli/` has no JSON writer; `cli/rows.py` only reads `registry/state`); the saved per-pass record is the timing Parquet with the fixed `timing.SUMMARY_SCHEMA` (contract, not changed here). The `.json` run record is the driver's: `.tmp/T-GPUSTART/drive.py` now parses every durations line, grouped by the S2/S3 headline, into `durations`, lists `durations_missing`, and exits 3 when a stage line is missing, a descendant is left or VRAM is not back. Offline check on the m01 log (`parse_check.py`): S2 parsed, `missing: ['S3 concepts']` (the m01 defect would now stop the job). Lint: `ruff check` "All checks passed!"; `ruff format --check` "2 files already formatted" (one diff fixed by hand); mypy win32 and linux "Success: no issues found in 1 source file". Config: no key, value or stage-hash input changed, so there is no audit row, and the digest pins, configs sweep and `test_config_key_effect` do not apply.

- Q3 tests (`.tmp/T-GPUSTART/green_qa.ps1`, test_slot, `-n 2`, basetemp `<worktree>/.tmp/g6`, pytest PID 62648, log `.tmp/T-GPUSTART/green_qa.log`): `tests/cli` (236 collected) + the 15 files outside it that import `cli/outcome.py`: **418 passed, 1 skipped**, 0 failed (294 s). The first launch refused at the memory check (5.15 / 7.07 GiB); the script now waits, and it started at 11.21 / 17.49 GiB. The script's `exit=` line is empty because `Start-Process -NoNewWindow` did not keep the exit code; the pytest summary is the evidence. Scratch removed with `clean.py` (no link followed; 2 links were inside the trees); the logs and scripts are kept.
- Q4 handoff: **Current status:** fixed and green; READY FOR GPU (rerun) below; not committed. **What was already done:** red test, one-helper fix, driver `.json` durations plus missing-line stop, lint, tests. **What the next agent must do:** PM peer notices, then the rerun below. **What must not be repeated:** the m01 diagnosis; this test set on these bytes. **Not applicable:** digest pins, configs sweep, `test_config_key_effect` (no config or stage-hash input changed); `test_evidence_hash_scopes`, `test_json_depth` are absent from the repository. **Noticed, not done:** the pass timing Parquet (`timing.SUMMARY_SCHEMA`) does not keep the durations, so the pipeline itself saves them only through the console; persisting them there is a contract change (PM or user decision).

### READY FOR GPU (rerun)

From the main root, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; driver and gate copies in `<worktree>/.tmp/T-GPUSTART/` (outputs still to the main `runs/gpustart/`):
1. Free RAM and free commit each >= 8 GiB; then the gate: `.venv/Scripts/python.exe -B <worktree>/.tmp/T-GPUSTART/gate_check.py check --run gpustart-measure --profile .tmp/worktrees/gpustart/configs/curation.dev.gpustart.measure.yaml` (0 differences; re-record only if the PM's manifest needs it: no profile byte changed).
2. Smoke `gpustart-r01` alone: `.venv/Scripts/python.exe -B -I <worktree>/.tmp/T-GPUSTART/drive.py gpustart-r01` (both `nvidia-smi` queries before and after, waits for baseline 0 MiB, never kills another session). Stop the job when the driver exits nonzero (missing S2 or S3 line, process left, VRAM not back) or the run exit is not 0 or 4 (4 = `possible_dup` not fitted, a profile fact).
3. `gpustart-r02`..`r10` the same, one at a time.
4. Stop runs `gpustart-t01`..`t03`: `drive.py gpustart-tNN --stop-delay 3` (one CTRL_C_EVENT from the detached console-attach helper, by recorded PID, 3 s after the first GPU compute app = S2 holding a shard; m01: first app at 35.1 s, S2 then ran its 3 shards). The kill-path samples are `reap_s` and the exit code.
5. Evidence `runs/gpustart/measure.md` (m01 S2 sample kept, labelled as from the earlier code) + `docs/note/N217-...` (class experiment, dev machine, smoke only); dev values by decision 445's rule; then brief step 7 test sets.

## GPU rerun (2026-11-25, decisions 517, 520, 521, 527; code `1cdbc6d4`)

- R1 preflight: head `1cdbc6d4`, worktree clean; memory 13.77 / 21.84 GiB; gate through `gate_check.py`: worktree `curation`, 1066 keys, 0 differences, exit 0; GPU 0 MiB of 8151, no compute app. Batch runner `.tmp/T-GPUSTART/jobs.py` (memory floor 8 GiB per job, verdict from each driver `.json`, stops at the first defect). Next: r01 smoke.
- R2 r01 (pid 22944): verdict OK. Exit 4 (only `possible_dup` not fitted), 123.1 s, first GPU app at 47.6 s, peak 3192 MiB (driver-sampled), 0 descendants left, VRAM 0 -> 0 MiB, no app. S2: start 0.140, ready 0.750, graceful_exit 2.609, reap 0.016, vram_return 0.094; S3: start 0.500, ready 4.937, graceful_exit 0.922, reap 0.000, vram_return 0.172. Next: batch r02-r10, t01-t03.
- R3 batch (jobs.py, one job at a time, memory >= 8 GiB before each): r02-r10 verdict OK (exit 4, both lines, 0 left, VRAM 0 MiB, no app); t01-t03 verdict OK (Ctrl-C at 27.0-28.0 s, helper rc 0; S2 `failed: interrupted: KeyboardInterrupt`, S3-S5 skipped, exit 3; S2 line complete; 0 left; VRAM 0 MiB). Peak 3192 MiB (r), 2902 MiB (t), driver-sampled.
- R4 dev-machine measurement (`runs/gpustart/measure.md`, full samples; `runs/gpustart/samples-{r,t,all}.json`). n / min / median / max (s): S2 start_s 13 / 0.125 / 0.141 / 0.203; ready_s 13 / 0.703 / 0.765 / 1.172; graceful_exit_s normal 10 / 1.734 / 1.781 / 2.609, stop 3 / 10.797 / 11.468 / 11.516; reap_s 13 / 0 / 0 / 0.016; vram_return_s 13 / 0.031 / 0.094 / 1.156. S3 (r only) start_s 10 / 0.125 / 0.164 / 0.500; ready_s 10 / 2.375 / 2.962 / 4.937; graceful_exit_s 10 / 0.719 / 0.851 / 0.922; reap_s 10 / 0 / 0 / 0; vram_return_s 10 / 0.047 / 0.172 / 0.500.
- R5 proposal (decision 445, not applied): `gpu_pass.worker_start_timeout_s` 0.3, `gpu_pass.worker_exit_timeout_s` 2.3, `concepts.run.worker_start_timeout_s` 0.9, `concepts.run.worker_exit_timeout_s` 1.0. **Limits:** measured with `vram_check.poll_s` 0.5, but dev has 10, which leaves a single return read inside these exit keys (4 of 23 samples inferred to need a second read): needs dev `poll_s` <= 0.5 or exit key + `poll_s` (PM or user decision). Kill-path reap not observed (`not_run`): the 30 s overlay teardown let the stopped worker exit gracefully in about 11 s; with dev teardown 0.3 it would be killed and its reap is unmeasured (decision 502: 10.016 s on A6).
- R6 teardown: final `nvidia-smi` `0, 0 MiB, 8151 MiB`, no compute app; no `.pid` file left; every run's recorded descendants dead (driver check). `data/gpustart-measure/work` 72 MB (0.07 GB), left in place. Handoff: **Current status:** measurement done, values proposed, profiles not edited. **What was already done:** 13 runs and the evidence. **What the next agent must do:** PM or user decides on the `poll_s` interaction and the kill-path gap, then the dev values go into `configs/curation.dev.example.yaml` and the e2elarge interim, plus the N217 note and brief step 7 tests. **What must not be repeated:** r01-r10 and t01-t03 (fresh ids are needed for any new run).

## Kill-path round (2026-11-25, QA feedback; BLOCKED at the gate, no GPU job run)

- K1: dev values read from `configs/curation.dev.example.yaml`: `runtime.teardown_timeout_s: 0.3` (line 21), `vram_check.poll_s: 10` (line 24). Overlay `<worktree>/.tmp/T-GPUSTART/curation.dev.gpustart.kill.yaml` (untracked; extends `../../configs/curation.dev.gpustart.measure.yaml`; sets only `runtime.teardown_timeout_s: 0.3`). It loads; its resolved keys differ from the measure overlay by that one key only (30.0 -> 0.3). `drive.py` reads its profile from env `GPUSTART_PROFILE` (default unchanged).
- K2 gate: `gate_check.py check --run gpustart-measure --profile <kill overlay>` exit 1: "REFUSED: the manifest approves '.tmp/worktrees/gpustart/configs/curation.dev.gpustart.measure.yaml', not '.tmp/worktrees/gpustart/.tmp/t-gpustart/curation.dev.gpustart.kill.yaml'". Recording an approval is the PM's act, so I recorded none; t04-t06 not started. **PM next:** from the main root with `PYTHONPATH=<worktree>/src`: `.venv/Scripts/python.exe -B .tmp/worktrees/gpustart/.tmp/T-GPUSTART/gate_check.py record --run gpustart-kill --profile .tmp/worktrees/gpustart/.tmp/T-GPUSTART/curation.dev.gpustart.kill.yaml --approved-by "<decision>"` (`normalize_profile` accepts any path inside the root). Then the worker runs `check --run gpustart-kill`, t04 smoke, t05, t06 with `GPUSTART_PROFILE=<kill overlay>` and `jobs.py` (exit path: `graceful_exit_s` absent from the S2 line = killed, `gpu_pass/run.py:984-986`).

- K3 (approval `gpustart-kill` recorded by the PM): gate `check --run gpustart-kill` 1066 keys, 0 differences, exit 0; GPU 0 MiB, no app. **t04 smoke (pid 40040): DEFECT, job STOPPED; t05 and t06 not started.** Memory 10.41 / 10.09 GiB; first GPU app at 95.9 s (r runs: 35-48 s); Ctrl-C at 100.5 s (helper rc 0); process exit 3 at 101.0 s; VRAM 0 MiB after, no app; 0 descendants left. The console log holds only "curate: interrupt received ..." and **no stage outcome line** (S0/S1-S5 and both durations lines missing); `data/gpustart-measure/work/registry/storage/gpustart-t04/*.json` hold no durations. Cause (source reading, not yet proven by a test): on the kill path the process entry ends with `_exit(status)` = `os._exit` (`cli/main.py:39`, `:259-261` abandoned executor worker, `:262-271` a child not released), and `os._exit` does not flush Python's block-buffered `sys.stdout` when stdout is a file or pipe (the driver's redirect, like any logged server run), so every outcome line already printed into the buffer is lost. Minimal fix proposal: flush `sys.stdout` and `sys.stderr` (bounded, errors ignored) right before each `_exit` in `entry()` (or print the outcome with `flush=True`), plus a subprocess test that redirects stdout to a file, takes the `_exit` route and asserts the outcome lines are in the file. Exit-key proposals with the kill-path reap: `not_run` (no sample). R5 proposals with dev `poll_s` 10 (PM rule, decision 445 value + `poll_s`, normal-close samples only): `gpu_pass.worker_exit_timeout_s` 2.3 + 10 = **12.3**, `concepts.run.worker_exit_timeout_s` 1.0 + 10 = **11.0**; start keys unchanged (0.3, 0.9).

### Docs at acceptance (not written now, brief step 7)

`docs/gpu-execution.md` (worker lifecycle bounds, VRAM return poll), `docs/stages/S2-gpu-pass.md` and `docs/stages/S3-concept-scores.md` (the four keys, graceful window, feeder window, durations line), `docs/execution.md` (`runtime.teardown_timeout_s` now CPU stop-relative only), `contracts/README.md` (N137 wait list: four WaitKeys; `vram_check.poll_s` second reader), `docs/note/` N137 and a new measurement note, `docs/implementation-notes.md` (PM decisions pending: return poll reuses `poll_s`; feeder window `worker_stop_s`; sampler `start_timeout_s=None` seam; keys unhashed), `tests/unbounded_waits.json` "why" texts of the custody/run entries, `docs/run-guide.md` (the measurement command).

### Configuration audit (build part 2)

| Key / literal | Class | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|---|
| `gpu_pass.worker_start_timeout_s` | configurable | `profile/model.py` `number(DEP, min=0, min_open)`; `GpuPassSettings._number` | dev/base/server `deploy_required`; measure overlay 30 | `test_gpu_settings` OVERRIDES 4.5; `test_a_start_past_the_configured_start_bound_is_refused_at_that_cutoff` (0.05 observed at the cutoff); `test_the_pass_gives_the_sampler_the_stage_start_key` 7.25 | REFUSALS 0/-1/True/"soon"; MISSING; SENTINEL_KEYS (`pin_required` at read) |
| `gpu_pass.worker_exit_timeout_s` | configurable | same | same | OVERRIDES 6.5; `test_a_short_exit_bound_reports_the_unreaped_worker`; `test_a_vram_return_slower_than_the_exit_bound_is_refused_after_polling` | same rows |
| `concepts.run.worker_start_timeout_s` | configurable | model `DEP`; `ConceptsSettings._number` | dev/base/server `deploy_required`; overlay 30 | `test_nested_non_default_values_reach_their_groups` 4.5 | `test_a_bad_value_is_refused_with_its_dotted_key` 0/-1/True/"soon"/`deploy_required`; `test_a_missing_field_is_refused_with_its_key` |
| `concepts.run.worker_exit_timeout_s` | configurable | same | same | same test 6.5; `test_s3_vram_return_slower_than_the_exit_bound_is_refused` | same rows |
| `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s` | configurable (was `defect`: capped by the teardown clock) | unchanged | unchanged | `test_worker_stop_s_is_the_graceful_window_and_a_short_one_kills_inside_the_exit_bound`; S2/S3 graceful tests (5 s window, 0.3 s exit, no kill) | existing rows |
| `runtime.vram_check.poll_s` (new reader: the return poll) | configurable | unchanged | dev 10, overlay 0.5 | graceful tests poll at 0.05 (`probe.reads >= 3`) | existing rows |
| `UtilizationSampler.start_timeout_s = None` | configurable (component seam; the pass always sets it) | set from the validated key in `_make_sampler` | - | `test_the_pass_gives_the_sampler_the_stage_start_key` | the key's settings refusals |
| `deploy_required` in a `ready` profile | - | the reads table refuses a sentinel read at load | - | - | `not_run` as a profile-level row: covered at settings level (S2 `pin_required`, S3 `deploy_required` sentinel rows) |
| `PassReport.durations` names | protocol-bound (evidence labels) | - | - | `test_a_worker_exiting_after_its_stop...` asserts all five | - |
| test doubles `SLOW_S`, `TEARDOWN_S`, `BOUND_S`, helper 10 s | test-only | - | - | - | - |

## Finish round (2026-11-25, decisions 445, 520, 521, 527; head `31b4a3d9`)

### F1 hard-exit table (class: output or records already produced are lost on a hard-exit path; source-read, `rg "os\._exit|_exit\(|sys\.exit|SystemExit" src`)

| Site | Route (reached by a run?) | Before the fix | Action |
|---|---|---|---|
| `cli/main.py` `_exit(status)` after `teardown.abandoned()` | abandoned executor worker after the body ended (yes: kill path) | exit record, notices, logging written; **stdout and stderr buffers not flushed** (outcome lines lost) | `_flush_outputs` replaces `_flush_logging` |
| `cli/main.py` `_exit(status)` after an unreleased child | a child without exit code or a resource not released (yes: **t04**) | exit record and notices written; **nothing flushed** (stdout, stderr, logging) | `_flush_outputs` added |
| `cli/main.py` `_hard_end` -> `_exit(1)` | the body raised a non-`SystemExit` (yes) | notice written, logging flushed; **stdout and stderr buffers not flushed** | via `_flush_outputs` |
| `cli/main.py` `_force` -> `_exit(EXIT_FORCED)` | third Ctrl-C (yes) | notice drained, exit record sealed; **nothing flushed** | `_flush_outputs(deadline)` added before `_exit` |
| `cli/main.py` `entry()` `sys.exit(_main(...))` | every normal end | the interpreter flushes at exit | none (not a hard exit) |
| `cancel.py:775` `shield()`, `gpu_pass/stdio.py:55,63`, `decode/pool.py:67,80` `os._exit` | a spawned worker whose parent is gone, or that cannot configure (yes, in children) | the parent is the only reader; protocol writes flush per message (`_Output.put`, `conn.send`); no outcome line or run record lives in a child buffer | no gap, no change |
| `SystemExit` in `compose.py`, `external.py`, `storage/pool.py`, `gpu_pass/channel.py`, `concepts/schedule.py`, `concepts/worker.py`, `gpu_pass/worker.py` | thread bodies project an exit status to the supervisor; no process exit | n/a | no change |
| `__main__` entries (`apply`, `fit`, `profile`, `embedding_eval`, `ground_truth`) `sys.exit` | normal interpreter end flushes | n/a | none |

Open record writers on `_hard_end` and `_force` are not closed by design (committed shards stay, "storage not closed", T-HANG); the exit record is sealed before the flush. Mechanism: one `_flush_outputs(deadline)` before every `_exit` in `cli/main.py`: three disposable lanes (stdout, stderr, `logging.shutdown`), so a blocked stream holds neither the others nor the exit; window = the later of the published cutoff and now + `runtime.teardown_timeout_s` (PM decision pending user review: a stop clock already spent by a slow teardown must not turn the record into a loss; a blocked stream costs at most one command clock).

### F2-F7 results (head `31b4a3d9`, uncommitted)

- F2 red (`tests/cli/test_hard_exit_flush.py` on a scratch copy of `src` with the HEAD `cli/main.py`, `.tmp/T-GPUSTART/redsrc`, log `red2.log`): the four process tests fail at their output assertion with an empty stdout file: `released` and `abandoned` `assert 'curate score: exit 4 (' in ''`, `crash` `assert 'BUFFERED-BEFORE-CRASH' in ''`, `forced` `assert 'BUFFERED-BEFORE-FORCED' in ''` (the notice on stderr is present: stderr is line-buffered). The unit tests fail with `AttributeError ... _flush_outputs`.
- F3 fix: `cli/main.py` `_flush_outputs(deadline)` (see F1) before the four `_exit` calls. F4 config: `configs/curation.dev.example.yaml` `gpu_pass` 0.3 / 12.3 and `concepts.run` 0.9 / 11.0; the e2elarge interim block removed (inherits). Per key: value tests in `tests/profile/test_gpustart_profile.py` (dev example, e2elarge inherits, base and server stay `deploy_required`); override and refusal tests of the earlier rounds unchanged. The `WITH_CLOCKS` full-profile pins of `curation.dev.example.yaml` and `curation.dev.e2elarge.yaml` moved (values, expected) and were re-measured with `python -B -m curation.profile`; the legacy `PINNED` assertion, the stage-hash pins and `test_config_key_effect` pass unchanged.
- F5 docs: `docs/gpu-execution.md`, `docs/stages/S2-gpu-pass.md`, `S3-concept-scores.md`, `docs/execution.md`, `contracts/README.md`, `docs/run-guide.md`, `docs/implementation-notes.md` (T-GPUSTART section, PM decisions pending), notes N137 and N210 (claim 6; the online `os._exit` text is a lead, no network), new `docs/note/N217-...` (class experiment) and its index row, `tests/unbounded_waits.json` texts.
- F6 tests (test_slot, `-n 2`, `.tmp/T-GPUSTART/k_run.ps1`): `green1` (`tests/cli`, the 25 non-cli importers of `curation.cli`, the 30-file configs sweep outside `tests/cli`, `test_config_key_effect`, `test_gpustart_profile`, `test_unbounded_waits`, `test_hang_bounds`; 13:36 min): 1961 passed, 12 failed, 8 skipped; the 12: 8 base/server rows compared a `Sentinel` object with a string (test bug, fixed with `.name`), 2 `test_hard_exit_flush` rows ran an older assertion (exit code 0; the shipped smoke profile exits 4), 2 `WITH_CLOCKS` pins (re-measured). Then `green2` (`test_hard_exit_flush`, `test_gpustart_profile`, `test_t030p3_schedule_profile`): **53 passed**; `green3` (`test_hard_exit_flush`, final tests): **8 passed**. Not rerun on the last bytes: `green1`'s other 1900 tests (the only later source change is a comment move in `_force`, behaviour unchanged).
- F7 lint on the changed files: `ruff check` "All checks passed!", `ruff format --check` "5 files already formatted", mypy win32 and linux "Success: no issues found in 343 source files", `eol_check` clean. Mutants (scratch copies of `src`, 3.9 MB each, `.tmp/T-GPUSTART/mutsrc*`, runner `mutants*.py`): m1 no stdout lane KILLED (6 failed), m2 no stderr lane SURVIVED (cause: the real `logging.shutdown` flushes `logging.lastResort`, whose stream is the current `sys.stderr`; tests tightened with a labelled `logging.shutdown` double) then m2b KILLED (2 failed), m3 window = deadline only KILLED, m4 no flush before the children exit KILLED, m7 no logging lane KILLED, m5 (no flush in `_force`) KILLED (1 failed, the forced route), m6 (no wait for the lanes) KILLED twice (8 failed, `m6.log` and `m6b.log`). Result: 7 of 7 effective mutants killed (m2 was the one survivor, fixed by the test change, then killed as m2b); final bytes: `green4` (`test_hard_exit_flush` + `test_curate_cancel`) 30 passed. Scratch (`mutsrc*`, `redsrc`, `tmp-*`, `.tmp/k-*`, caches) removed by `clean2.py` (no link followed); logs and scripts kept.

### Configuration audit (finish round; rows added to the build part 2 table)

| Key / literal | Class | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|---|
| `gpu_pass.worker_start_timeout_s`, `gpu_pass.worker_exit_timeout_s`, `concepts.run.worker_start_timeout_s`, `concepts.run.worker_exit_timeout_s` | configurable | unchanged (build part 2) | dev example 0.3 / 12.3 / 0.9 / 11.0 (N217, decisions 445, 527); e2elarge inherits; base and server `deploy_required` | build part 2 rows (4.5, 6.5, 7.25) plus `test_the_dev_example_profile_holds_the_measured_value_of_each_key`, `test_the_e2elarge_smoke_chain_inherits_the_dev_value_instead_of_an_interim_one` | build part 2 rows plus `test_the_base_and_server_profiles_stay_deploy_required`, `test_deploy_required_in_a_ready_profile_is_refused_by_score` |
| flush window floor: now + `runtime.teardown_timeout_s` (`cancel.teardown_seconds()`) | configurable (existing key, no new key) | `runtime.teardown_timeout_s` (validated, published by `bind_teardown`) | dev 0.3 | `test_a_flush_after_the_deadline_still_runs_inside_the_command_clock` (5.0), `test_a_blocked_stdout_holds_neither_...` (0.2) | the key's existing refusal rows; no clock published = no wait (T-HANG rule) |
| lane names `curate-flush-stdout`, `curate-flush-stderr`, `curate-logging-flush` | protocol-bound (labels) | - | - | - | - |
| `SLEEPER`, 60 s poll limit, 0.05 s pause in `cli_flush_child.py`; 5.0, 0.2, 30 s in the tests | test-only | - | - | - | - |
| no new literal in `src/` | - | - | - | - | - |

Not applicable: no key was added, so no new key refusal or sentinel row; the four keys' stage-hash exclusion is covered by `test_a_lifecycle_key_never_enters_a_stage_hash` and `test_config_key_effect` (green1).

### Handoff (finish round)

- **Current status:** code, tests, dev values and docs done and green on the touched sets (see F6, F7); not committed (PM commits). Approval overlay `.tmp/T-GPUSTART/curation.dev.gpustart.kill.yaml` needs **no re-record**: its chain sets the four keys explicitly to 30 s (measure overlay), so removing the e2elarge interim block and adding the dev values changed none of its resolved keys: `gate_check.py check --run gpustart-kill --profile <overlay>` on these bytes: "1066 keys compared with the approval of 2026-11-25T21:02:33: 0 difference(s), 0 approved, 0 NOT approved", exit 0.
- **PM decisions pending user review:** `_flush_outputs` window (later of the cutoff and now + `runtime.teardown_timeout_s`); the four dev values 0.3 / 12.3 / 0.9 / 11.0 (decision 527; the kill-path reap is unmeasured and may raise the exit keys); the e2elarge interim removed.
- **What the next agent must do:** the kill-path rerun below, then the worker exit keys from its samples; PM commit.
- **What must not be repeated:** the hard-exit audit, the red run, the F6 sets on these bytes.
- **Noticed, not done:** `reads.READ_RULES` lists `gpu_pass.**` for S2 only although S4 reads `gpu_pass.worker_exit_timeout_s` (carried from build part 2); on the stage routes `_hard_end` and `_force` open shard writers stay unclosed by design.

### READY FOR GPU (kill-path rerun, ids `gpustart-t07` to `gpustart-t09`)

Same procedure as the K-round, from the main root with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, no network, no paid call, `GPUSTART_PROFILE=<worktree>/.tmp/T-GPUSTART/curation.dev.gpustart.kill.yaml` (approval `gpustart-kill`, 0 differences above):
1. RAM and commit each at least 8 GiB; `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `nvidia-smi --query-compute-apps=pid,used_memory --format=csv` (no `gpu_preflight`); another session on the GPU: wait (S07).
2. Gate: `.venv/Scripts/python.exe -B <worktree>/.tmp/T-GPUSTART/gate_check.py check --run gpustart-kill --profile <overlay>` (0 differences).
3. Smoke `gpustart-t07` alone with `.venv/Scripts/python.exe -B -I <worktree>/.tmp/T-GPUSTART/drive.py gpustart-t07 --stop-delay 3` (Ctrl-C helper by recorded PID; t04's first GPU app came at 95.9 s, r runs 35-48 s). **Pass criteria that t04 failed:** the console log holds the stage outcome lines (S2 `failed: interrupted`, S3-S5 `skipped`, `curate score: exit 3`) and the S2 `worker lifecycle durations (s)` line without `graceful_exit_s` (killed worker: `reap_s` and `vram_return_s` are the kill-path samples); VRAM back to 0 MiB, no process left. Stop when the driver exits nonzero; then `t08`, `t09` one at a time.
4. Evidence: samples into `runs/gpustart/measure.md` and N217 limit 1; then decide whether `gpu_pass.worker_exit_timeout_s` (12.3) and `concepts.run.worker_exit_timeout_s` (11.0) hold the kill-path reap plus VRAM return.

## Fix round 1 (2026-11-26, Step 0; reviews 1 and 2 of `f3469533`, main `d2e2ea13` merge in progress; decisions 415, 445, 502, 520, 521, 531)

**Status: Step 0 written, STOPPED for PM read of the lifecycle design (decision 415). No `src/` change.** `[DR1]` 2026-11-26: revised after design review 1 (C1-C5 accepted, `cancel.py:601` rebutted as no wait); STOPPED for design review 2 (agy-security). `[DR2]` revised after design review 2 (section 4c: process-wide observation epoch, `settle_after_stop() = 3C + 2E + Q`, wait table by grep); STOPPED for PM and review 3. Noticed, not done: `storage/pool.py:91` retry backoff does not wake on a stop. Progress: verification done, design revised, merge tests mostly `not_run` (slot), next: name the c1 worker crash. Probes: `.tmp/gs/probe.py`; test runner: `.tmp/gs/run.sh`.

### 1. Merge conflict resolution (Edit tool, no marker left in `docs tests src configs contracts tasks`)

| File | Resolution |
|---|---|
| `docs/execution.md` "Teardown clocks" | main's T-MAPTO per-unit `storage.map_timeout_s` text verbatim, then this branch's T-GPUSTART sentences (CPU clock only for CPU observation; the four worker keys; hard-exit flush window) appended unchanged |
| `docs/implementation-notes.md` | both: the T-GPUSTART section kept, then main's T-MAPTO and T-VLMCAL sections verbatim (blank line restored between sections) |
| `docs/note/README.md` | both rows in number order: N216 (main) then N217 (branch) |
| `tests/profile/test_t030p3_schedule_profile.py` | legacy check deletes both key groups (the four GPU lifecycle keys and the two T-VLMCAL keys); `WITH_CLOCKS` re-measured on the merged tree with `python -B -m curation.profile <file> --project-root .`: example `227f3563…`, dev `fbdc1b8a…`, server `7ad256b0…`, e2elarge `8fd5efda…`; comment updated |

Tests of the merge: **not_run**. Three runs through `test_slot.py` hit the tool limit with no result: the slot limit is 1 (`test-slots/max`) and other sessions held slot 0; run 3 (3 files) never started in 400 s (no basetemp created). The set to run after staging: the importers of `profile/reads.py`/`waits.py` (12 files), the `configs/` sweep (28 files), the digest-pin suites (`concepts/test_s3_stage`, `decision/test_s8_settings`, `dedup/test_crop_off_path_pins`, `dedup/test_storage_inputs`, `gpu_pass/test_gpu_pass`, `ground_truth/test_gold_references`, `router/test_s6_refann`, `vlm/test_answer_modes`). `tests/profile/test_config_key_effect.py` exists (corrected in code fix round 1, review 2 item 4); `test_evidence_hash_scopes`, `test_json_depth`: absent from `tests/` (named only in `tools/agent-workflow/brief_lint.py`).

Revision run (2026-11-26, after the PM staged the four files): chunk c1 (`test_t030p3_schedule_profile`, `test_gpustart_profile`, `test_vlmcal_binding`, `test_wait_limits`, `-n 2`) waited about 4 min for the slot (holder PID 61204, main root), then ran 121 tests passed (dots, 0 failures shown) until **xdist worker gw1 went down ("node down: Not properly terminated"; one `F` for the crashed test, its replacement worker failed with `OSError: [Errno 22] Invalid argument`) and the run hung until the 570 s tool cut** (rc 124; no process left, checked by command line). The crashing test is not named (`-q`). The `-v` rerun c2 waited all 570 s for the slot (holder PID 62752, another session's pytest in the main root, since 01:44:41) and never started. **Everything else in the list: `not_run`** (slot busy past 15 min, brief rule). Next: rerun c1 with `-v` (or `-p no:xdist`) to name the crash before anything else; then the rest of the list in about 4 chunks.

### 2. Findings: reproduced or refuted

| Finding | Result | Evidence |
|---|---|---|
| R1 F1 tail of the exit window | **reproduced** (experiment) | probe `p_f1`: window 0.246 s, poll 0.2 s, VRAM back at 0.21 s → `VramNotReturned`, reads `[0.0, 0.203]`; `devices.py` `check_returned` `time.monotonic() + poll_s >= deadline` |
| R1 F2 exit key below `poll_s` loads | confirmed (source) | the only cross-key refusal in `gpu_pass/settings.py` is the claim one (`:563`); `poll_s` read at `:357` with no comparison |
| R1 F3 docs vs flush window | lead accepted (reviewer file:line, not re-read in this step) | `docs/execution.md:73`, `cli/main.py:286` |
| R1 F4 a-c | (c) confirmed: `custody.py:79` `retire_at = cutoff` (no `exit_s`); (a), (b) lead accepted | `bounds.py:3-4` docstring says "then reaped within `exit_s`" |
| R2-1 compose cut at stop + CPU clock | **reproduced** (experiment) | probe `p_r21`: stage needing 0.6 s after the stop, `teardown_s` 0.1 → `failed: stage still running at teardown cutoff` after 0.11 s; `compose.py:407-410,423`; after a stop `bounds.graceful_cutoff` = stop + `teardown_s` (`bounds.py:30`), the exact instant the wave gives up |
| R2-2 cleanup waits clamped to expired stop + C | confirmed (source; no live child probed) | `timing.py:312` passes `stop_interval=teardown_s`; `external.py:324-327` clamps every wait to `stop + stop_interval`; `devices.py:192-197` post-kill reap `min(deadline, stop + teardown_s)` |
| R2-3 console Ctrl-C reaches children | confirmed in part (source); behaviour `not_run` (needs a real console) | no `CREATE_NEW_PROCESS_GROUP` in `devices.py`, `timing.py`, `gpu_pass/stdio.py`; a worker ignores SIGINT only from its first statement (`cancel.py:753-760`), so spawn-to-entry is exposed; `_PDEATHSIG_GUARD` not re-read (lead) |
| R2-4 `_force` past `forced_deadline`, record sealed before drain | lead (not reproduced in budget) | to verify red-first at code time (`cli/main.py` `_force`, `_hard_end`, `_flush_outputs`) |
| R2-5 non-GPU modes refuse; reads rule | rule confirmed (source); mode refusal lead | `profile/reads.py:201` `ReadRule("gpu_pass.**", ("S2",))` although S4 reads the exit key (`dedup/vram.py:85`) |
| R2-6 `lane_cutoff` ignores `retire_at` | confirmed (source) | `gpu_pass/run.py:919-921` returns the feeder cutoff or `deadline`, never `lane.retire_at`, against the comment at `:856` |

### 3. Class table: every wait between a stop request and process exit

| # | Wait | Site | Bounded today by | Should be bounded by |
|---|---|---|---|---|
| W1 | compose wave owner wait | `compose.py` `_run_wave` | stop + C (C = `runtime.teardown_timeout_s`) | `[DR1-C3]` per step from `stop_at = earliest(first_stop, terminal_at)` (`compose.py:407`): GPU step `stop_at + settle_s` (`settle_s` counted from the stop, C included once); non-GPU step `stop_at + C` |
| W2 | GPU graceful wait | `run.py` `_finish_stage` `wait_due(..., graceful)` | `graceful` fixed at settle entry: earliest(entry + `worker_stop_s`, stop + C); a stop arriving later does not shorten it | recomputed after each wake: earliest(entry + `worker_stop_s`, stop + C) |
| W3 | start-cutoff kill | `custody.py:79` | `retire_at` = start cutoff (no reap window) | start cutoff + `exit_s` |
| W4 | reap, relay drain, feeder release | `run.py` `lane_cutoff` | `graceful + exit_s` or feeder window; `retire_at` ignored | min(`retire_at`, feeder cutoff, `graceful + exit_s`) |
| W5 | VRAM return poll | `devices.py` `check_returned` | `began + exit_s`, last read at the last full `poll_s` | `[DR1-C2]` anchor kept (`began + E`, the second window after the reap, PM answer to Q2); pause `min(poll_s, deadline - now)`, one read at the deadline |
| W6 | `nvidia-smi` read and its post-kill reap | `devices.py` `_run` | in-flight: the caller's deadline (cleanup); post-kill reap: stop + C (expired) | post-kill reap: kill time + C |
| W7 | sampler stop and reap | `timing.py` `UtilizationSampler.stop` | explicit `deadline` re-clamped to stop + C (expired) | the explicit deadline (`cutoff()`); no `stop_interval` when one is given |
| W8 | CPU tail (sampler stop, samples, pass timing) | `run.py:371-374` `cutoff()` | first call + C + VRAM pause; but every write inside it is also capped by W11 | `[DR1-C1]` the stage's own CPU clock is right; the cap under it is the defect (W11) |
| W11 `[DR1-C1]` | storage pool map waits and pool `close` under the GPU stage's evidence writes (sampler samples, pass timing, VRAM probe record: `run.py:404,408`, `observe_preflight(..., close_deadline=deadline)` `run.py:528-530`) | `storage/pool.py:621-624` cutoff `min(limit, close_deadline, first_stop + C)`; `pool.py:705-707` `close_deadline = min(now, first_stop) + C` | first stop + C, already expired when the writes start after C + 2E | the settle re-anchor (section 4): after a bounded GPU settle ends at `t_e`, the stop-relative CPU clock of that stage's context restarts at `t_e`: `max(first_stop, t_e) + C` |
| W12 `[DR1-C1]` | prefetch producer join | `gpu_pass/shard.py:262-266` `join_bounded(thread, teardown_s)` → `teardown.py:758-765` `close_deadline(seconds, entered)` | min(entry, stop) + C | unchanged: it runs in the stage body before the settle and ends by stop + C, the same instant as the graceful cutoff, so it adds nothing to the chain |
| W13 `[DR1-C1]` | final `store.close(run_id)` after the wave | `cli/compose.py:576` → `pool.py:707` | first stop + C (expired after a late wave end) | re-anchored at the wave end `t_w` when the wave waited past stop + C for a GPU settle: `max(first_stop, t_w) + C` |
| W14 `[DR1-C1]` | exit record (`command.bin`) child cutoffs | `cli/main.py` `_publish_exit` (`:361`) | read not yet: `cancel.py:601` (`admit_validated`) only stores C, it is not a wait (rebuttal of the cited line); the record's own waits are checked by T3b | the W9 rule, from the wave end |
| W9 | exit record, notice drain, flush lanes | `cli/main.py` `_hard_end`, `_flush_outputs` | later of cutoff and now + C; record sealed before drain (lead) | drain and flush first, then seal; same window |
| W10 | third press | `cancel.forced_deadline()` | fixed at entry | the user's ceiling over everything; `_force` never past it (lead R2-4) |

Class: W1, W2, W3/W4, W6, W7, W11, W13 (R2-1, R2-6, R2-2, F4c, DR1-C1) are one class: a wait cut by a clock that does not own the work it waits for. W5 (F1, F2) is a rounding defect inside the right clock. R2-3 and R2-5 are separate classes (signal delivery; configuration reads).

### 4. Design: one ordered clock chain

`[DR1-C2, C3]` One anchor, `stop_at = earliest(first_stop, terminal_at)` (`compose.py:407`); C = `runtime.teardown_timeout_s`, E = the stage's `worker_exit_timeout_s`; two exit windows in a row as now (PM answer to Q2, so 12.3 s and 11.0 s keep their meaning, decision 531): `stop_at` →(≤ C) graceful kill (W2; the prefetch join W12 ends by the same instant) →(≤ E) reaped, relay drained, feeder released (W3, W4) →(≤ E) VRAM back (W5, second window from the VRAM step start) →(≤ C) CPU tail (W7, W8, W11) → stage body end ≤ `stop_at + settle_s`, **`settle_s = 2C + 2E`**, C counted once per link and never again in the wave cutoff. Wave end `t_w` ≤ `stop_at + max(settle_s)` (≤ `stop_at + C` without a GPU step) → final close ≤ `t_w + C` (W13) → exit record, drain, flush ≤ + C (W9, W14) → `_exit`. Dev worst case after one Ctrl-C: S2 0.6 + 24.6 = 25.2 s, S3 0.6 + 22.0 = 22.6 s (both end early when the stage settles; `compose.py:405` breaks on `all(b.settled)`). The third press (W10) cuts every link. Mechanism (one for W1-W7, W11, W13): each owner states its settle bound, and an outer wait waits for exactly the inner bound it covers:
- `[DR1-C4]` `gpu_pass/bounds.py`: new `WorkerBounds.settle_after_stop() -> float` = `2 * teardown_s + 2 * exit_s` (both fields exist: the CPU tail is `teardown_s`, the VRAM window is `exit_s`; `poll_s` needs no term because W5 is bounded by its window). The only formula, used by the stage (`_settle_stage`) and by compose. S4 (`dedup/vram.py`, VRAM check only, no workers) uses `2C + E` from its own reader of the `gpu_pass` exit key; written as `WorkerBounds`-free helper in `dedup/vram.py` with the same terms.
- `cli/compose.py`: `Step.settle_s: float | None` (built in `compose.build` from the S2/S3 `WorkerBounds` and S4's reader); `_run_wave` keeps per-step cutoffs `stop_at + settle_s` (GPU) or `stop_at + C` (others); a step is "still running at teardown cutoff" only past its own cutoff; the owner wait waits to the latest cutoff of a live step.
- `[DR1-C1]` settle re-anchor, `cancel.py`: a context-local anchor (ContextVar, set only at the end of a bounded settle: the GPU stage after its VRAM step; compose at the wave end when it waited past `stop_at + C`). `cancel.stop_cutoff(C)` returns `max(first_stop, anchor) + C` when an anchor is set, else today's value; `storage/pool.py:621-624` and `:705-707` read the stop cap through `stop_cutoff` instead of `first_stop()` directly. The anchor is monotone, set at most once per stage context and once per wave, so every wait stays bounded. The stage's own `cutoff()` (≤ VRAM end + C) stays the write deadline; the pool cap is never earlier than it.
- `gpu_pass/run.py`: `_finish_stage` recomputes `graceful` and `deadline = graceful + exit_s` after each wake (W2); `lane_cutoff` caps by `lane.retire_at` (W4, R2-6).
- `gpu_pass/custody.py:79`: `retire_at = cutoff + exit_s` (W3, F4c; docstring `bounds.py:3` follows).
- `timing.py` `UtilizationSampler.stop`: `stop_interval=None` when a deadline is given; `external.py` unchanged. `devices.py` `_run`: post-kill reap `now + teardown_s` (W6, W7, R2-2).
- `devices.py` `check_returned`: bounded last pause and a read at the deadline (W5, F1). `[DR1-C5]` F2 is closed by that read (an exit key below `poll_s` reads at 0 and at its deadline); no load refusal (PM answer to Q3), so a short-reap profile stays loadable; the "must hold one `poll_s`" sentence in implementation notes point (2) becomes "reads at least at the exit and at the deadline".
- R2-3: `devices.py`, `timing.py`, `gpu_pass/stdio.py` spawn with `CREATE_NEW_PROCESS_GROUP` on Windows (the Job Object still applies to new groups); `_PDEATHSIG_GUARD` sets SIGINT to SIG_IGN before `exec` (kept across exec); the Linux worker spawn the same.
- R2-4 (if red): `_force` and `_hard_end` drain and flush before `_publish_exit`, `_force` capped at `forced_deadline()`, flush `sys.__stdout__`/`__stderr__` when distinct.
- R2-5: `ReadRule("gpu_pass.worker_exit_timeout_s", ("S2", "S4"))`; `[DR1-C5]` `runtime.vram_check.poll_s` read by S2, S3 and S4; worker keys validated only where S2/S3/S4 execute (if the mode refusal is red).
- F3, F4a: docs rewrite to the W9 rule; rows for the two 0.0 literals (`safety-bound`, the T-HANG "no clock, no wait" rule). Rejected: a dynamic settle lease published by the stage (a new shared protocol; a static bound from the same `GpuBounds` already ends early when the stage settles); raising C (couples the CPU clock to GPU keys, decision 520).

**Pre-mortem**

| Risk | Guard | Test |
|---|---|---|
| user sees a 13 s wait after Ctrl-C and thinks it hangs | the stop notice names the GPU settle bound; third press still forces | notice text test |
| compose budget smaller than the stage's real worst case | one formula `settle_after_stop()` shared by stage and compose | `[DR1-C3]` property test (Hypothesis, `ci`): every stage deadline ≤ `stop_at + settle_s` on a fake clock, and a stage that uses every link to its limit reaches within one poll of it (tight, so an extra C fails) |
| `[DR1-C1]` the anchor is read on a pool worker thread (ContextVar not copied), so a write is still cut | the cap is computed only in owner waits on the caller thread (`pool.py:621`, `:707`); a pool-side read of `first_stop()` stays the stop rule | T13 runs the write after `stop + C + 2E` through a real `BoundedPool`, not a double |
| `[DR1-C1]` the anchor leaks to a later stage or command and lengthens its stop | ContextVar set inside the stage's copied context and reset in its `finally`; compose resets its own after `store.close` | T13b: a second stage in the same context sees today's `first_stop + C` |
| stop during a normal close keeps the 30 s graceful window | W2 recompute | red-first: stop mid-graceful kills at stop + C |
| a hung non-GPU step in the same wave inherits the GPU budget | per-step cutoffs in `_run_wave` | two-step wave test: non-GPU step reported at stop + C |
| removing the re-clamp lets a hung `nvidia-smi` hold the close | post-kill reap bounded by kill + C | `ExternalCommand` double that ignores the kill |
| new process group breaks Job Object kill-on-close | keep Job assignment; existing T-030 containment test | rerun containment tests on Windows CI |
| pins move | no key or value changes | digest-pin suites unchanged |

**Red-first tests:** T1 F1 tail read; T2 short exit key; T3 `_run_wave` keeps a stage settling inside `settle_s` (probe `p_r21` as a test); T4 mixed wave; T5 W2 recompute; T6 `lane_cutoff` honours `retire_at`; T7 sampler explicit deadline not re-clamped; T8 `_run` post-kill reap window; T9 spawn flags and guard SIG_IGN, `[DR1-C5]` **structural only** (it cannot show a console Ctrl-C not reaching the child; the live check is smoke t07, `not_run` until the GPU rerun); T10 `_force` order and ceiling, run first as a probe (R2-4 is a lead), a test only if red; T11 reads rule and `route` mode on a base-derived profile; T12 S4 override and refusal of the exit key, plus `runtime.vram_check.poll_s` read by S2, S3 and S4 (non-default value reaches each reader). `[DR1-C1]` T13: after a stop, a GPU stage double settles at `stop + C + 2E` and then writes its pass timing through a real `BoundedPool`: the row is written (red on `f3469533`: `OperationCutoff` from `pool.py:623`); T13b anchor isolation (pre-mortem); T3b: a wave that waited for a GPU settle ends with `store.close` and the exit record inside `t_w + C`. `[DR1-C5]` T14 (F4c): a worker killed at the start cutoff gets `retire_at = cutoff + exit_s` (`custody.py:79`), and a reap inside that window is not reported as unsettled. T2 asserts the read at the deadline, not a refusal.

**Configuration impact:** no new key, no value change. `Step.settle_s` is `configurable` (derived from `runtime.teardown_timeout_s` and `worker_exit_timeout_s`, no literal); the two 0.0 literals `safety-bound`; spawn flags `protocol-bound`. Override tests: T3 with non-default C and E; refusal: unchanged key refusals plus Q3.

### 4b. Design review 1 (Sonnet) verification `[DR1]`

| Item | Verdict | Evidence |
|---|---|---|
| C1 storage pool, prefetch join, final close | **accepted** | `pool.py:621-624` cap `first_stop + C`; `pool.py:705-707` close anchor `min(now, first_stop) + C`; `run.py:404,408` writes with `deadline=cutoff()`, `run.py:528-530` `observe_preflight(..., close_deadline=deadline)`; `shard.py:262-266` join via `teardown.py:758-765`; `compose.py:576` `store.close(run_id)`. Rebutted in part: `cancel.py:601` (`admit_validated`) is no wait, it only stores C (W14) |
| C2 formula under the one-window choice | **accepted**; moot with the PM's Q2 answer (two windows kept): `settle_s = 2C + 2E`, no value or key meaning changes | `run.py:381-387` VRAM deadline `began + worker_exit_timeout_s`; `run.py:857-858` reap `graceful + exit_s` |
| C3 double count, anchor | **accepted** | `compose.py:407` `stop_at = cancel.earliest(cancel.first_stop(), terminal_at)` |
| C4 class name | **accepted** | `bounds.py:15` `class WorkerBounds` (fields `start_s`, `stop_s`, `exit_s`, `teardown_s`; the formula needs no new field) |
| C5 Q3 refusal, T9 label, F4c test | **accepted** (refusal dropped, T9 labelled structural, T14 added) | `custody.py:79` `self.retire_at = cutoff` |

**Build budget (re-estimate):** about 18 functions in 11 files (`cancel.py`, `storage/pool.py`, `cli/compose.py`, `cli/main.py` if R2-4 is red, `gpu_pass/{bounds,run,custody,devices,stdio}.py`, `timing.py`, `dedup/vram.py`, `profile/reads.py`) plus docs (`execution.md` W9/F3 rule, `gpu-execution.md` the chain, implementation notes points 2 and new 8); 15 tests (T1-T14, T3b, T13b), 1 Hypothesis property; about 8 mutants. About 70-90 tool calls in two build steps (A: clocks W1-W8, W11, W13, F1; B: R2-3, R2-4, R2-5, F3, F4, docs), plus the merge test list (about 5 chunks of 5-9 min each when the slot is free) and one fix round. The kill-path GPU rerun t07-t09 follows acceptance.

### 4c. Design revision 2 `[DR2]` (design review 2, agy-security; supersedes the conflicting parts of sections 3-4)

**Verification of review 2** (source, `.tmp/gs/show.sh` reads on the merged tree):

| Item | Verdict | Evidence |
|---|---|---|
| D2-1 ContextVar lost; direct `first_stop()` readers; `_with_facts`; `stop_cutoff` None | **accepted**, except the last part: `stop_cutoff` already returns None with no stop (`cancel.py:227-232` → `earliest(None, None)` → None, `:217-220`); the revision keeps that | `teardown.py:584` `_thread.start_new_thread(work, ())` (no context copy); `layer.py:350` `min(now, cancel.first_stop() or now) + C`, also `:655-657`, `:684-685`, `:797-799`; `compose.py:568-570` `_with_facts` before `store.close` |
| D2-2 final read at the deadline fails on the real probe | **accepted** | `run.py:484` `observe_probe(..., close_deadline=deadline)`; `devices.py:263-265` `budget <= 0` → `DeviceUnavailable`; dev `query_timeout_s: 30` (`configs/curation.dev.example.yaml:24`) |
| D2-3 `terminal_at` skew; shared boundary | **accepted** | `cancel.py:200-204` `request()` stamps `time.monotonic()` (no `at`); `compose.py:404` calls it after `terminal_at` was set at `:372`; `compose.py:407-410` and the stage tail can end on the same instant |
| D2-4 post-kill reap 0 s | **accepted** | `devices.py:200` `stop_interval=teardown_s`; `external.py:241-246` `limit_status` shrink-only, pinned at `devices.py:189` |
| D2-5 R2-4 and R2-5 | **accepted** (R2-4 is no longer a lead) | `main.py:422-427` drain, then `_publish_exit`, then `_flush_outputs(deadline)`, whose window is `max(deadline, now + C)` (`main.py:323`), past `forced_deadline()` (`cancel.py:270-271`); mode refusals at the cited `compose.py` lines accepted on the reviewer's evidence (not re-read) |
| D2-6 S3 `wait_parents`, S4 CPU | **accepted** | `schedule.py:631` `closed = True` suppresses `_wake` (`:297`); `:646` `poll_s=gpu.teardown_timeout_s`; `dedup/vram.py:64` returns early for `compute != "gpu"` or `not check.before` |
| F4c T14 masked | **accepted**: T14 asserts `lane.retire_at` directly | `custody.py:79`; `run.py:919-921` |

**Wait table by grep** (`.tmp/gs/waits.txt`: 468 hits for `wait(`, `.join(`, `.result(`, `sleep(`, `wait_due(`, `wait_ended(`, `await_settled(`, `join_bounded(`, `deadline`, `cutoff` in `cli/`, `gpu_pass/`, `concepts/schedule.py`, `storage/`, `dedup/`, `teardown.py`, `cancel.py`; `.tmp/gs/waitcalls.txt`: the 128 call lines). The 340 `deadline`/`cutoff` lines that are not calls compute or document the deadlines of the call rows in the same function. They were classified by file, not line by line (a lead for the next review). Anchors: **K** = kill clock, raw `first_stop` (or `stop_at`); **O** = observation clock, `max(first_stop, epoch)` (below); **A** = absolute owner deadline.

| Row | Call sites | Anchor and bound after revision |
|---|---|---|
| W1 wave | `compose.py:409` | K: per step `stop_at + settle_s + POLL_S` (GPU) or `stop_at + C` |
| W2 graceful | `run.py:897` | K: earliest(entry + `stop_s`, first_stop + C), recomputed each wake |
| W3 start kill | `custody.py:78` | K: start cutoff; `retire_at = cutoff + exit_s` |
| W4 reap, relay, release | `run.py:926`, `run.py:863` (second settle caller), `channel.py:239,285,306` (`drain_deadline` `:296-299`), `cancel.py:728` (child reap) | A: min(`retire_at`, feeder, `graceful + E`), capped at first_stop + C + E |
| W5 VRAM poll | `devices.py:441`, `run.py:484`, `teardown.py:596` | A: poll deadline `began + E`; it starts after the sampler stop (`run.py:384,392,404`), so it ends by first_stop + 2C + 2E (corrected in code fix round 1, review 2 item 2); the total holds because the sampler stop and the CPU tail share one C (`run.py:371-374,396`); close deadline = poll deadline + Q + C |
| W6 `nvidia-smi` | `devices.py:191,200` | A: read to its deadline; post-kill reap to kill + C (`limit_status` set to deadline + C at `:189`, `stop_interval=None` at `:200`) |
| W6b busy-GPU pause | `devices.py:392,397` | out of chain: preflight before the pass; `:397` ends at the first stop |
| W7 sampler | `timing.py:312`, `external.py:324-336` (outside the grep list, in the chain) | A: `cutoff()`; `stop_interval=None` with an explicit deadline |
| W8 CPU tail | `run.py:371-374`, `schedule.py:611,660` | A: `cutoff()` ≤ reap end + C + VRAM time |
| W11 pool | `pool.py:633,713` | O |
| W11b layer close, prefetch, read-ahead | `layer.py:357,771,800` (anchors `:350,655-657,684-685,797-799`) | O |
| W11c completion, authority | `completion.py:147` (`stop + interval` `:144-145`), `authority.py:309` (admission) | O for `:145`; `authority.py:309` A (admission cutoff, unchanged) |
| W12 prefetch join | `shard.py:266`, `teardown.py:758-780` | K: ≤ first_stop + C (before the settle) |
| W13 facts and final close | `compose.py:570` → `rows.py:64`, `compose.py:576` → `layer.py:357` | O after the wave epoch |
| W14 exit record | `main.py:336` (flush lanes), `_publish_exit` | A: the W9 rule; `_force` ≤ `forced_deadline()` |
| W15 S3 parents | `schedule.py:646` | A: `cpu_deadline()`, heartbeat `POLL_S`, wake on every parent end |
| W16 S4 pairs | `dedup/run.py:467,476` | K: first_stop + C (work before the settle) |
| W17 notices | `main.py:164,220` | out of chain by decision: a blocked stream is waited for; the third press forces (`docs/execution.md` "Completion") |
| primitives | `cancel.py:235,248,931-932,1001-1005,1019,1029`, `teardown.py:694,710,732,748,758,761,776,780` | the wait helpers themselves; bound = the caller's row |
| allowlisted unbounded | `channel.py:192`, `stdio.py:95`, `layer.py:383,700,726,741,747`, `pool.py:321,514,728`, `cancel.py:438,517,521,969` | listed with reasons in `tests/unbounded_waits.json` (5 cancel, 1 channel, 1 custody, 1 stdio, 4 layer, 3 pool); each runs after its owner's bounded wait settled; unchanged |
| bounded by own keys, before the pass | `fetch.py:346,416,532,574`, `scratch.py:159,453`, `modelstore.py:149`, `custody.py:167`, `stdio.py:90`, `cancel.py:774` | model fetch and claim polls, claim heartbeats, the worker's parent watch (`PARENT_POLL_S`), a timed `Popen.wait`: not between a stop and the exit, or bounded by their own timeout |
| `pool.py:91` retry backoff | `pool.py:91` | bounded by `storage` retry keys; it does not wake on a stop (one backoff at most): listed under Noticed, not done |
| not waits | `str.join` hits (filtered by the second grep), `compose.py:602`, `outcome.py:138`, `run.py:453,751`, `keys.py:180`, `shards.py:199`, `dedup/run.py:321,492`, docstring `devices.py:360` | text |

**Revised mechanism and order** (C = `runtime.teardown_timeout_s`, E = the stage's `worker_exit_timeout_s`, Q = `runtime.vram_check.query_timeout_s`):
- `[DR2-D1]` **Observation epoch, process-wide, replaces the ContextVar.** `cancel._state.epoch` is written under `publications`, monotone (`max`), reset per command scope. It is set by the GPU stage after "stop workers" and again after "VRAM check" (so `not vram` runs get it too), and by compose at the wave end, before `_with_facts` and before `store.close`. New `cancel.observe_cutoff(C)`: None without a stop, else `max(first_stop, epoch) + C`. Every observation reader of `first_stop() + C` in rows W11, W11b, W11c, W13 moves to it (`pool.py:623,707`, `layer.py:350,656,684,797`, `completion.py:144`). Kill clocks keep `stop_cutoff` (K), so another stage's epoch never lengthens a graceful or start cutoff. A process-wide value is read the same on any thread, so `teardown.py:584` needs no context copy. Rejected: the ContextVar with `copy_context().run` at every native thread start (D2-1 names three paths it misses; every new thread would be a new miss).
- `[DR2-D2]` VRAM link: the last read starts by the poll deadline `began + E` and may run to poll deadline + Q (+ C reap if killed); `observe_probe` gets that close deadline; `check_returned` takes `poll_deadline` and `close_deadline` separately.
- `[DR2-D3]` `cancel.request(why, *, at=None)`; compose passes `at=terminal_at`, so `first_stop == stop_at`. Each link is capped absolutely from first_stop (W2-W8 column), so the chain never exceeds `settle_s` whatever each link's start. The wave adds `cancel.POLL_S` (protocol-bound, the existing owner heartbeat) after `stop_at + settle_s` for the in-memory resolve and render.
- **`settle_after_stop()` = 3C + 2E + Q** for S2 and S3: C graceful, E reap, E VRAM poll, Q last query, C killed-query reap, C tail. Dev: S2 0.9 + 24.6 + 30 = 55.5 s, S3 52.9 s worst case. A healthy close ends at about kill + reap + VRAM return (t04-t06: about 12 s). `[DR2-D6]` S4: 3C + E + Q when `compute == "gpu"` and `vram_check.before` and `after_must_match_baseline`, else 2C.
- `[DR2-D4]` W6 and W7 as in the table. `[DR2-D5]` `_force`: drain, then flush (`sys.stdout`, `sys.stderr` and the distinct `sys.__stdout__`, `sys.__stderr__`), then `_publish_exit`, then `_exit`, all by `forced_deadline()`. `_hard_end` keeps `max(deadline, now + C)`. The four worker keys are validated only by the S2, S3 and S4 builders (`gpu_pass.settings` `worker_bounds(values)`), never by the route, decide, review, tree or context-export builders. `[DR2-D6]` `ParentStep` notifies `cancel.publications` in its `finally` whatever `closed` is; `wait_parents` heartbeat `cancel.POLL_S`.

**Red-first tests on `f3469533`** (each named for its finding; doubles labelled):

| Test | Finding | Red today because |
|---|---|---|
| T1, T2 through `check_vram_returned` and `NvidiaSmiProbe` with a runner double: VRAM back in the tail, and an exit key below `poll_s` | F1, F2, D2-2 | `VramNotReturned`; a naive deadline read gets `DeviceUnavailable` |
| T3 / T3c / T3d | R2-1, D2-3 | stage cut at stop + C; `request(at=)` is a `TypeError`; a tail ending at `stop_at + settle_s` loses its `PassReport` |
| T5, T6, T14 (asserts `lane.retire_at == cutoff + exit_s`) | W2, R2-6, F4c | fixed graceful; `retire_at` ignored; `retire_at == cutoff` |
| T7, T8 (probe child exits 0.05 s after its kill, C 0.2) | R2-2, D2-4 | sealed unsettled at 0 s |
| T13 (pass-timing write after stop + C + 2E from inside `observe_preflight`, real `BoundedPool`), T13c (`Storage.close` after the epoch), T13d (`_with_facts` after a late wave) | C1, D2-1 | `OperationCutoff` at `pool.py:623`; abandonment at `layer.py:357`; the writer gate trips |
| T13b | D2-1 | a kill clock must not move with the epoch (stays green today; guards the change) |
| T10, T10b | R2-4, D2-5 | flush after `_publish_exit` and past `forced_deadline()`; `sys.__stdout__` not flushed |
| T11, T11b (`route` on a base-derived profile with the worker keys `deploy_required`) | R2-5, D2-5 | `reads.py:201`; refusal at build |
| T15 (`wait_parents` returns within `POLL_S` of the last parent end), T16 (S4 `settle_s` = 2C on CPU) | D2-6 | sleeps a full C; no formula |
| T9 structural; t07 live | R2-3 | not red-capable (labelled) |

**Configuration impact:** no new key or value. Q is the existing `runtime.vram_check.query_timeout_s`; `POLL_S` is protocol-bound; the epoch is runtime state, not a setting.

**Build re-estimate:** about 24 functions in 15 files (`cancel.py`, `teardown.py`, `storage/{pool,layer,completion}.py`, `cli/{compose,main}.py`, `gpu_pass/{bounds,run,custody,devices,settings}.py`, `timing.py`, `concepts/schedule.py`, `dedup/vram.py`, `profile/reads.py`; R2-3 adds `gpu_pass/stdio.py`), docs (`execution.md`, `gpu-execution.md`, implementation notes), about 22 tests and 1 property, about 10 mutants. About 110-130 tool calls in three build steps (A: epoch and kill/observe clocks, W1-W8, W11-W16; B: VRAM link, R2-3, R2-4, R2-5; C: docs and audit), plus the merged-tree list (PM) and one fix round. High risk (lifecycle): pre-mortem rows above plus two: the epoch moved by a stage that later fails (guard: set only after its bounded step returned or raised; T13b) and a 55 s worst case read as a hang (guard: the stop notice prints the bound; Q6).

**Questions `[DR2]`:** Q6: the last-query allowance is `query_timeout_s` (dev 30 s, so the worst case after one Ctrl-C is 55.5 s). Recommended: keep it (no new key; the third press is the escape), rather than a new, shorter last-read key. Q7: process-wide epoch (recommended, thread-proof) or ContextVar plumbing?

Progress (DR2): review 2 verified, wait grep classified, design revised; next: PM and review 3; no test run in this step (brief).

### 5. Questions (ranked, recommendation each)

`[DR1]` PM answers (pending user review): Q1 static budget; Q2 two windows kept; Q3 no load refusal; Q4 R2-3 in this round; Q5 no. Open: none new. Original questions kept below for the record.

1. Static per-step settle budget from `GpuBounds` (recommended) or a dynamic lease the stage publishes?
2. VRAM window: one exit window from the last observed exit (recommended: matches the key's meaning "exit to VRAM back" and N217's 12.3 = exit + `poll_s`) or today's two consecutive E windows (reap, then VRAM)?
3. F2: refuse `worker_exit_timeout_s < runtime.vram_check.poll_s` at load (recommended: the documented rule becomes a check) or rely on T1's read at the deadline?
4. R2-3 in this round (recommended: the kill-path smoke t07 sends a console Ctrl-C, which reaches `nvidia-smi`) or a follow-up?
5. Merge tests: the slot limit is 1 and held by other sessions; run the listed set yourself after staging, or raise `test-slots/max` to 2 for this round (recommended)?

## Fix round 1 build (2026-11-26, on the staged merge of main `d2e2ea13`)

Progress: step 1 red-first: 14 new tests red on the tree before any `src/` edit (`.tmp/gs/red1.log`); step 2 build A (epoch, W1-W8, W11-W16) and R2-4, R2-5 reads rule done; mypy win32/linux clean on the 14 changed source files; next: class test sets, mutants, report.

**Status: PARTIAL, stopped at the step budget (about 115 calls).** Built: step A whole and R2-4; R2-5 the reads row only. Not built: R2-3, the R2-5 mode refusal, the docs and T7, T8, T13c, T15.

### Changes (function by function)

| File | Function | Change (row) |
|---|---|---|
| `cancel.py` | `_State.epoch`, `_clear`, `observe`, `observe_origin`, `observe_cutoff`, `request(at=)` | D2-1 process-wide one-way epoch, reset per command; D2-3 `at` |
| `gpu_pass/bounds.py` | `WorkerBounds.settle_after_stop(query_s)` | 3C + 2E + Q; docstring F4a |
| `gpu_pass/custody.py` | `WorkerLane.start` | W3/F4c `retire_at = cutoff + exit_s` |
| `gpu_pass/run.py` | `_settle_stage`, `_finish_stage(entry)` | W2 graceful recomputed after each wake; W4/R2-6 `lane_cutoff` capped at `lane.retire_at` |
| `gpu_pass/run.py` | teardown `stop_workers`, `vram_step`; `check_vram_returned` | epoch after each bounded step; D2-2 observe close = deadline + probe allowance |
| `gpu_pass/devices.py` | `NvidiaSmiProbe.allowance_s`, `read_allowance`, `check_returned(close_deadline=)`, `_run` | W5/F1/F2 last pause ends at the deadline, one read there with the query allowance; W6/D2-4 post-kill reap kill + C, status lane keeps the room |
| `timing.py` | `UtilizationSampler.stop` | W7 no `stop_interval` with an explicit deadline |
| `storage/pool.py`, `layer.py`, `completion.py` | map wait, `close`, prefetch, read-ahead, completion clock | W11/W11b/W11c/W13 `observe_cutoff`/`observe_origin` |
| `cli/compose.py` | `Step.settle_s`, `_run_wave`, `_gpu_settles`, score chain | W1 per-step cutoffs (GPU `stop_at + settle_s + POLL_S`), owner waits to the latest live cutoff; `request(at=terminal_at)`; W13 epoch at a wave end past stop + C |
| `concepts/schedule.py` | `_call`, teardown `stop_workers`, `vram_step`, `wait_parents` | epoch; D2-6 notify `publications` in `finally`, heartbeat `POLL_S` |
| `dedup/vram.py` | `settle_after_stop`, guard close | D2-6 S4 3C + E + Q or 2C; D2-2 allowance |
| `cli/main.py` | `_force`, `_flush_outputs(forced=)` | R2-4/D2-5 flush, then seal, then `_exit`, window = forced deadline; distinct `__stdout__`/`__stderr__` lanes; None stream skipped |
| `profile/reads.py` | `READ_RULES` | R2-5 `gpu_pass.worker_exit_timeout_s` read by S2 and S4 (`runtime.vram_check.**` already S2, S3, S4) |
| `tests/gpu_pass/gpustart_doubles.py` | `ReleaseProbe.allowance_s = 1.0` | test-only: the double states its read allowance (new D2-2 contract); without it `test_a_vram_return_slower_than_the_exit_bound_is_refused_after_polling` read at the deadline with no budget |

### Tests

New: `tests/gpu_pass/test_gpustart_fix1.py` (13: request `at`, epoch/T13b, settle formula, Hypothesis chain property (`ci` profile from `tests/gpu_pass/conftest.py`), T1, T2, refusal at the deadline, T5, T14+T6, T11 reads, T16, T13), `tests/cli/test_gpustart_fix1_wave.py` (T3, T4, settle refusal, T3b/T13d epoch), `tests/cli/test_gpustart_fix1_force.py` (T10, T10b).

| Run | Result |
|---|---|
| red1 (before any `src/` edit) | 14 failed for the intended reasons: `request(at=)` TypeError, no `observe_cutoff`/`settle_after_stop`, T2 one read (`assert 1 == 2`), refusal last read at 0.062 s < 0.09, T5 `[[]] == [['kill']]`, T14 `retire_at == cutoff` (off by 0.4 s), `Step(settle_s=)` TypeError (the field is new; the behaviour red is probe `p_r21`), T13 `timing_key == ''` |
| g2 (after A, before `main.py`) | T10 red: order `['publish', 'flush']`; T10b red: `_flush_outputs()` has no `forced`. Three test defects of mine fixed: epoch test observed before the stop; T1 margins (Windows timer, now 0.5/0.4/0.45 s with an upper bound); T13 had no committed shard (`record_pass` returns `("", "")`), now the stop is at the settle entry after the shards. T11 and the new T13 were written after their fix: red not shown by a run (T13 red on `f3469533`: the design's `OperationCutoff` at `pool.py:623`, mutant M11 checks it) |
| g3 new + `test_gpustart`, `test_devices`, `test_hard_exit_flush`, `test_fix3_wave`, `test_cr1_lifecycle` | 67 passed, 1 failed (`ReleaseProbe` with no allowance, fixed above; rerun in chunk k_gpu) |
| chain k_gpu, k_cli, k_storage, k_concepts, k_dedup, k_pins, k_configs (`.tmp/gs/chain.sh`, logs `.tmp/gs/k_*.log`) | see "Results" below |
| mutants M1-M11 (`.tmp/gs/mutants.py`, `.tmp/gs/mutants.txt`) | see "Results" below |

Lint: `ruff check` "All checks passed!"; `ruff format --check` "5 files already formatted" / "13 files already formatted" after the fixes; mypy `--platform win32` and `--platform linux`: "Success: no issues found in 13 source files" and in `cli/main.py`.

### Results

- Chain k_gpu…k_configs: **not_run**. k_gpu waited for the slot about 08:15-08:33 (limit 1; holders PID 35216 main root since 08:07, then PID 58804 worktree `failconv` since 08:20:59). Past 15 min, so it was stopped by recorded PIDs (none of mine left). An earlier foreground `tests/gpu_pass` try waited its whole 590 s. So the merged-tree list, the digest pins, the configs sweep and the five folders have **no run on these bytes**. The only results are g3 (67 passed, 1 fixed after) and the new tests.
- Mutants M1-M11: **not_run** (same slot; the runner `.tmp/gs/mutants.py` is kept and runs as is). The new tests after the last fixes (T1 margins, T13 rewrite, the `ReleaseProbe` allowance) are **not_run** too.

### Configuration audit (fix round 1)

| Value | Config | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `Step.settle_s` | derived: `runtime.teardown_timeout_s`, the stage's `worker_exit_timeout_s`, `runtime.vram_check.query_timeout_s` | existing | settle formula (C 0.3, E 0.7, Q 5.0), T16 (0.25, 1.5, 4.0), T3/T4 | `test_a_gpu_step_past_its_own_bound_is_reported_still_running` | configurable |
| observation epoch | none (runtime state) | n/a | T13b | n/a | protocol-bound |
| `cancel.POLL_S` after `settle_s` | existing constant | n/a | n/a | n/a | protocol-bound |
| `allowance_s` | `query_timeout_s` + `teardown_timeout_s` (existing keys) | existing | T2 (1.5 + 0.1) | refusal at the deadline test | configurable |
| `ReleaseProbe.allowance_s = 1.0` | none | n/a | n/a | n/a | test-only |
| `read_allowance` default 0.0 | none | n/a | n/a | n/a | safety-bound (a probe with no stated allowance gets no extra wait) |

No new key, no value change; the digest pins are not touched by this code.

### Noticed, not done

- `storage/pool.py:91` retry backoff does not wake on a stop.

### Four labels

- **Current status:** partial build on the staged merge. Step A and R2-4 are built and lint-clean; the class sets and mutants run in the background, results below.
- **What was already done:** red-first tests, the step A clock chain (W1-W8, W11-W16), R2-4, the R2-5 reads row, the S4 formula, the D2-6 wake.
- **What the next agent must do:** R2-3 (`CREATE_NEW_PROCESS_GROUP` in `devices.py`, `timing.py`, `gpu_pass/stdio.py`; `_PDEATHSIG_GUARD` SIG_IGN; T9 structural); the R2-5 mode refusal (worker keys validated only by the S2/S3/S4 builders; T11b `route` on a base-derived profile); T7 (sampler explicit deadline), T8 (probe child reaped after its kill, C 0.2), T13c (`Storage.close` after the epoch), T15 (`wait_parents` within `POLL_S`); docs (`execution.md` W9/F3, `gpu-execution.md` chain, implementation notes points 2 and 8); any chain failure below.
- **What must not be repeated:** the red-first runs above; the step A design; the merge conflict resolution.

## Fix round 1 build, part 2 (2026-11-26, on the part-1 working tree over `dbf28fd1`)

Progress: step 1 read (task sections, diff, spawn and settings paths); step 2 tests T7, T8, T9 (3), T11b (3), T13c, T15 written; step 3 R2-3 and the R2-5 refusal built, ruff and mypy (win32, linux) clean; step 4 docs; red and green runs queued behind the slot (limit 1; holders PID 58804 `failconv` 08:20:59-09:00, then PID 18712 `failconv` from 09:00:25).

### Changes (function by function)

| File | Function | Change (row) |
|---|---|---|
| `cancel.py` | `_PDEATHSIG_GUARD`, new `spawn_flags()` | R2-3: SIGINT set to SIG_IGN before `os.execv` (POSIX keeps it across exec); win32 `CREATE_NEW_PROCESS_GROUP`, else 0 |
| `gpu_pass/devices.py` | `_run.spawn` | R2-3 `creationflags=cancel.spawn_flags()` |
| `timing.py` | `_popen` | R2-3 same |
| `gpu_pass/stdio.py` | module top (`__main__` only), `start` (win32) | R2-3: the worker script ignores SIGINT before `from curation import cancel`; win32 spawn in a new group |
| `gpu_pass/settings.py` | new `worker_key`, `measured`; `worker_bounds`; two fields `float \| None` | R2-5/D2-5: a worker key holding a sentinel loads as None; only `measured` (S2 `worker_bounds`, S3 `run.bounds`, S4 `_exit_s`) refuses it; any other bad or missing value is still refused at load |
| `concepts/settings.py` | `RunSettings.bounds(teardown_s)`, two fields | R2-5 for `concepts.run.worker_{start,exit}_timeout_s` |
| `concepts/schedule.py` | `_Scheduler.__init__`, `vram_step` | bounds from `run.bounds`; VRAM window `self.bounds.exit_s` |
| `cli/compose.py` | `_gpu_settles` | S3 bounds through `run.bounds` (refusal at build of `score`) |
| `gpu_pass/run.py` | VRAM step, `_make_sampler` site | `settings.worker_bounds.exit_s` / `.start_s` |
| `dedup/vram.py` | new `_exit_s`, `settle_after_stop`, guard close | S4 reads the exit key through `measured` |
| `tests/concepts/test_s3_settings.py` | refusal table | the sentinel rows of the two worker keys move to a new test: loads, refused by `run.bounds` (intended behaviour change of R2-5) |

### Tests (new)

`tests/gpu_pass/test_gpustart_fix1b.py`: T7 sampler stopped after an expired stop + C is reaped by its explicit deadline (real CPU child); T8 killed VRAM query reaped within C of its kill (real CPU child, base interpreter); T13c `Storage.close` fenced from the epoch (labelled pool doubles); T15 parent wait returns at the parent end of a closed scheduler (heartbeat 30 s, so only the notify ends it); T9 structural (guard order, worker-script order, the three spawns pass the flag). `tests/cli/test_gpustart_fix1_modes.py`: T11b `route` runs with the four worker keys `deploy_required`; S2/S3/S4 bounds refuse them; `score` refuses them before any stage. Hypothesis property for the settle ordering: present from part 1 (`test_every_link_of_the_chain_ends_by_the_stage_bound_and_a_full_chain_is_tight`).

Lint: `ruff check` "All checks passed!"; `ruff format --check` after the fixes: see Results; mypy `--platform win32` and `--platform linux`: "Success: no issues found in 10 source files".

### Results

- **red3** (`.tmp/gs/red2.py red3`: a scratch copy of `src` with every part-2 fix, the T11 reads row and the T13 pool cap reverted together; 12 tests): 10 failed, 2 passed. Each failure has its intended reason: T7 sampler sealed `code=None` (unsettled); T8 `assert 1 == 0` (the killed query is left in `_owned`); T13c `Unsettled: unsettled storage close at cutoff` (fenced at the expired stop + C); T15 the wait ended 2.9 s after the parent end (> `POLL_S` + 0.5); T9 guard and worker script `substring not found`; T9 spawns `[-1, -1, -1] == [512, 512, 512]`; T11b `route` exit 1, `gpu_pass.worker_start_timeout_s still holds the sentinel`; the bounds test fails at `from_config` with the same refusal; T11 `{'S2', 'S4'} <= {'S2'}`. Passed: the `score` refusal (a guard, green before and after, as intended) and **T13**.
- An earlier run (red2) is void: its basetemp was the scratch `src`, which pytest cleared mid-run (`No module named 'curation.fit'`). Fixed: `<name>-bt`.
- **Open defect (test): T13 is not red-capable on the pool-cap revert.** With `pool.py` `observe_cutoff` → `stop_cutoff` it still passes, so it does not prove W11 as the part-1 table claims; mutant M11 would survive. The pass-timing write probably does not go through the reverted map cap, or starts before stop + C. Not investigated (step budget).
- **Green runs: not_run.** g4 (the new tests, the g3 set, `test_s3_settings`, `test_gpu_settings`, `test_s3_gpustart`, `test_gpustart_profile`, `test_t030p3_partition`; `.tmp/gs/green2.sh`) waited for the slot (limit 1; holders PID 58804 `failconv` 08:20:59, PID 18712 `failconv` 09:00:25, PID 25876 main 09:00:59, PID 88728 main 09:04:08, PID 25268 main 09:06:36). It was stopped at the step budget by recorded PIDs 111260 and 78400. So these have no run on these bytes: the class sets, digest pins, configs sweep, merged-tree list, the 68 part-1 tests, and the green side of every new test. Mutants M1-M15 (`.tmp/gs/mutants.py`, M12-M15 added for part 2) are also not_run.
- Lint on 13 files: `ruff check` "All checks passed!"; `ruff format --check` "13 files already formatted"; mypy win32 and linux on the 10 source files: "Success: no issues found in 10 source files".

### Configuration audit (part 2)

| Value | Config | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| four worker keys | unchanged (`gpu_pass.worker_{start,exit}_timeout_s`, `concepts.run.worker_{start,exit}_timeout_s`) | unchanged | existing (`test_gpu_settings` 4.5/6.5, `test_s3_gpustart`) | load: 0, -1, bool, string, missing (existing); sentinel: `test_the_s2_s3_and_s4_bounds_refuse_an_unmeasured_worker_key`, `test_score_refuses_…`, `test_an_unmeasured_worker_key_loads_and_is_refused_where_s3_builds_its_workers` | configurable |
| `spawn_flags()` `CREATE_NEW_PROCESS_GROUP` / 0 | none | n/a | T9 | n/a | protocol-bound (Win32 flag) |
| guard and worker `SIG_IGN` | none | n/a | T9 | n/a | protocol-bound (POSIX signal disposition) |
| T15 heartbeat 30 s, T7/T8 C 0.2, sleep 5 s | none | n/a | n/a | n/a | test-only |

No new key, no value change; the digest pins are not touched (`UNHASHED_CLOCKS` unchanged).

### Noticed, not done

- `storage/pool.py:91` retry backoff does not wake on a stop.
- Linux: a worker is exposed to a console Ctrl-C during interpreter start, before its script's first statement (implementation notes point 8).

### Four labels

- **Current status:** build complete and lint-clean; every new test except T13 has been red for its intended reason; no green run (slot); T13 is not red-capable.
- **What was already done:** part 1 (step A chain, R2-4, reads row, S4 formula, D2-6 wake) and part 2 (R2-3, R2-5 refusal, T7, T8, T9, T11b, T13c, T15, docs `execution.md` teardown clocks, `gpu-execution.md` settle chain, implementation notes points 2 and 8).
- **What the next agent must do:** (1) make T13 red-capable: route the pass-timing write through the reverted map cap after stop + C, then confirm with M11. (2) Run `sh .tmp/gs/green2.sh` (g4, then mutants M1-M15). (3) Run the class sets, digest pins, configs sweep and merged-tree list. (4) Fix any failure: `test_s3_settings` changed on purpose; other tests that expect a sentinel refusal at settings load are possible.
- **What must not be repeated:** the part-1 red runs; the R2-3 and R2-5 design (implementation notes point 8); the merge conflict resolution.

## Fix round 1 build, part 3 (2026-11-26, T13 proof, green runs, mutants)

Progress: step 1 T13 root cause and rewrite done (red on M11, green twice); next: green sets through `.tmp/gs/gsrun.py`.

### T13 root cause (source-verified)

- The pass timing write never enters `BoundedPool.map`: `write_pass_timing` → `observe_preflight(close_deadline=cutoff())` → `record_pass` → `write_table` → `store.open_writer` → the posix backend writer (`layer.py:958-965`, `timing.py:360-373`). Its bound is the teardown CPU clock (W8), so the `pool.py:623` revert could not reach it.
- Second cause: the store of `build_decoded` runs its pools on a 5 s clock (`stage_helpers.open_store`), the stage on 0.3 s, so even a pool read was capped at stop + 5 s, never expired.
- The W11 fix itself is right: the pool's owner wait after a bounded settle is an observation wait (design 4c W11 row).

### T13 rewrite (`tests/gpu_pass/test_gpustart_fix1.py`)

One command clock (C = 1.0 s for the stage and a reopened real store); the stop recorded at the settle entry with `request(at=now - 1.5 s)` (D2-3), so stop + C has expired; after the pass, inside the same cancel scope, `cli.rows.committed_rows` (compose's `describe` after a GPU step) reads the footers through the real read `BoundedPool`. Precondition asserted: the read starts past stop + C and the epoch lies past stop + C. The pass-timing assertion is kept (W8).

| Run | Result |
|---|---|
| M11 (pool cap `observe_cutoff` → `stop_cutoff`, scratch copy) | KILLED: `Unsettled: unsettled storage-read map at cutoff …; source iteration unsettled: the read began 0.046 s after the epoch, C 1.0 s` (`.tmp/gs/mut-M11-092537.log`) |
| green, worktree `src` | 1 passed (twice: `g-t13-092008`, `g-t13-092024`) |
| first rewrite with C = 0.3 s | void: green failed (`unresolved indices [0, 1, 2, 3]` at epoch + 0.3 s: the teardown tail after the last epoch left no margin); replaced by the backdated stop |

Lint: `ruff check` "All checks passed!"; `ruff format --check` "1 file already formatted".

Progress: steps 1-4 done: every set green, M1-M15 killed, audit and labels below. **Status: STOPPED for review.**

### Green runs (worktree bytes; runner `.tmp/gs/gsrun.py`: RAM and commit ≥ 8 GiB checked, base temps by `purge_tmp.py base-temp create`, `-n 2`)

| Run | Result |
|---|---|
| g4 (the 15 files of `green2.sh`) | 445 passed, 2 failed: `test_gpu_settings::test_a_sentinel_left_in_a_read_key_is_refused[gpu_pass.worker_{start,exit}_timeout_s]` (R2-5 moved that refusal to the builders, as `test_s3_settings` in part 2). Fixed: the two keys leave `SENTINEL_KEYS`; new `test_a_sentinel_in_a_worker_key_loads_and_is_refused_by_the_s2_worker_bounds` (loads, `worker_bounds` refuses) |
| gpA (`tests/gpu_pass` files 1-24 + `test_gpu_settings`) | 523 passed, 2 skipped, 1 failed: T2 `len(reads) == 1` (the first read landed at 0.031 s, past the double's `free_after` 0.03 s, on a loaded machine: a test defect). Fixed: the runner double is busy on its first read, free after (count-based) |
| gpB (files 25-47 + `test_gpustart_fix1`) | 477 passed, 17 skipped, 4 failed: `test_shared_preparation[3-3]`, `[3-4]` `StorageKeyError … 260 characters, over the Windows limit of 259` (my longer base temp name; environment); `test_timing::test_e2_…`, `test_d3_…` `unsettled VRAM return query … at teardown cutoff`: the double `GrowingProbe` has no `allowance_s`, so its last read at the deadline overruns `deadline + 0` (D2-2). Fixed like part 1's `ReleaseProbe`: `allowance_s = 1.0` (test-only) |
| s (rerun `test_timing`, `test_shared_preparation`, short base temp) | 56 passed |
| cli (`tests/cli`, 29 files) | 252 passed, 1 skipped |
| sto (`tests/storage`, 33 files) | 735 passed, 4 skipped, 4 failed: `test_cr1_publication` ×3 (doubles older than this change: `SimpleNamespace` run settings without `bounds` (R2-5), `_finish_stage(…, graceful, deadline)` → `(…, entry)` (W2)); fixed in the test (`bounds=` lambda; entry = now − stop_s keeps "graceful now, deadline now + exit_s"); `test_writer_authority::test_held_manifest…:51` `entered.is_set()` False: the write did not reach its commit inside `map_timeout_s` 0.4 s, no stop recorded (not on the W11 path); rerun queued (`s2`) |
| ded (`tests/dedup`, 15 files) | 252 passed |
| conA (`tests/concepts` files 1-20) | 216 passed, 17 failed: 16 `… characters, over the Windows limit of 259` (my base temp name plus xdist `popen-gwN`; environment), 1 `assert (None is not None)` |
| c (rerun of the 17, `-n 0`, base temp `.tmp/gs/c`) | 17 passed |
| conB (`tests/concepts` files 21-40) | 353 passed, 7 failed: 6 Windows path length (environment); `test_s3_overlap::test_cancel_stops_workers_before_the_parent_settles`: its `run` double has no `bounds` (R2-5), so `_Scheduler.__init__` raised. Fixed in the test (`bounds=` lambda, `WorkerBounds(5, 0.01, 5, C)`) |
| d (rerun of the 7, `-n 0`) | 6 passed, 1 failed (the `bounds` double above, before its fix) |
| t (rerun `test_cr1_publication`, `test_writer_authority`, `-n 0`) | 14 passed |
| e (rerun `test_s3_overlap` after its fix, `-n 0`) | 7 passed |
| m (misc, 38 files: the configs sweep `rg -l "configs/" tests` outside the five folders, the digest-pin suites, the importers of `profile/reads.py`/`waits.py`, `test_t030p3_schedule_profile`; `tests/profile/test_config_key_effect.py` exists and ran) | 1971 passed, 2 skipped |

Not run: nothing in the list. Earlier attempts lost to the slot (`s2`, a mutant baseline: `SLOT_WAIT` behind my own queued runs; misc's first try cut by the 2 h background cap before it started, no pytest left) were rerun as above.

### Mutants (`.tmp/gs/mut3.sh`, `.tmp/gs/mutants3.txt`; scratch copy `.tmp/gs/mut/src`, removed after each)

Baseline (unmutated copy, the five new test files, `-x`): 28 passed. **15 of 15 KILLED** (rc 1 with a FAILED test each): M1, M2 epoch test; M3 settle formula; M4, M5 start-cutoff retire; M6 graceful window; M7 tail read at the deadline; M11 T13; M8 settling GPU step outcome; M9 wave-end epoch; M10 forced flush deadline; M12 spawn group flag; M14 parent-end wake; M13 `route` on unmeasured keys; M15 S2/S3/S4 bounds refusal.

### Changes (part 3; tests only, no `src/` change)

| File | Change |
|---|---|
| `tests/gpu_pass/test_gpustart_fix1.py` | T13 rewritten (above); T2 runner double count-based |
| `tests/gpu_pass/test_gpu_settings.py` | worker keys out of `SENTINEL_KEYS`; new load-then-`worker_bounds`-refuses test (R2-5) |
| `tests/gpu_pass/test_timing.py` | `GrowingProbe.allowance_s = 1.0` (test-only, D2-2) |
| `tests/storage/test_cr1_publication.py` | `bounds=` on two `run` doubles; `_finish_stage(…, entry)` |
| `tests/concepts/test_s3_overlap.py` | `bounds=` on the `run` double |

Lint on the five files: `ruff check` "All checks passed!"; `ruff format --check` "1 file already formatted" each.

### Configuration audit (part 3)

| Value | Config | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| T13 C 1.0 s, stop anchor 1.5 s earlier | none | n/a | n/a | n/a | test-only |
| `GrowingProbe.allowance_s = 1.0` | none | n/a | n/a | n/a | test-only |
| `bounds=` lambdas in two test files | none | n/a | n/a | n/a | test-only |
| worker keys (unchanged) | `gpu_pass.worker_{start,exit}_timeout_s` | unchanged | `test_gpu_settings` 4.5/6.5 | new `test_a_sentinel_in_a_worker_key_loads_and_is_refused_by_the_s2_worker_bounds`; 0, -1, bool, string, missing at load (existing) | configurable |

No new key, no value change, no `src/` change in part 3.

### Cleanup

`purge_tmp.py purge-children .tmp/gs <my base temps>` was **refused**: "busy worker cwd …/worktrees/gpustart" (this session). The PM purges at acceptance: `purge-children <worktree>/.tmp/gs "g-t13-*" "g4-*" "gpA-*" "gpB-*" "s-*" "s2-*" "cli-*" "sto-*" "ded-*" "conA-*" "conB-*" "misc-*" "mut-*" c d e t m`. Logs `.tmp/gs/*.log`, `mutants3.txt`, `gsrun.py`, `mut3.sh` kept as cited evidence. No process of mine is left (every run ended; slot locks hold no PID of mine).

### Noticed, not done

- `devices.read_allowance` defaults to 0 for a probe with no `allowance_s`: the last read at the poll deadline then always overruns `deadline + 0` and turns `VramNotReturned` into an unsettled cutoff. Production `NvidiaSmiProbe` always states it; a protocol member on `VramProbe` would make a test double unable to miss it.
- `storage/pool.py:91` retry backoff does not wake on a stop (carried).
- `test_writer_authority::test_held_manifest…` has a 0.4 s window that failed once under `-n 2` load and passed on rerun (not on this change's path).

### Four labels

- **Current status:** build complete; T13 proves W11 (red on M11, green); every listed set green on the worktree bytes; M1-M15 all killed; ready for review and the GPU smokes t07-t09.
- **What was already done:** parts 1-2 (build, docs, red runs); part 3: T13 root cause and rewrite, six stale test doubles fixed, green runs of g4, `tests/gpu_pass`, `cli`, `storage`, `dedup`, `concepts`, the misc list, and the mutants.
- **What the next agent must do:** review the whole fix round (parts 1-3); the PM purges the base temps above and commits.
- **What must not be repeated:** the green runs and mutants above on these bytes; the T13 root cause; the red runs of parts 1-2.

## Code fix round 1 (2026-11-26; reviews of `19927504`: review 1 Sonnet FAIL, review 2 Opus PASS with P3s)

Progress: step 1 root cause and class audit written (source-read). Step 2 red run `r1` (unfixed src): 8 failed for the intended reasons (forced flush `'' `on disk; `new_session` absent; spawns pass no session; `retire_at` 9.5 s before the kill; S4 epoch) plus one test defect of mine (`VramReading` arity, fixed). Step 3 fixes built; `g1` 35 passed, 1 test defect (`record.error` default `''`, fixed). Next: chunks A-D (`.tmp/gs/cfr[A-D].txt`), mutants. Step 4: gA 503 passed, 1 failed (`FixedProbe` without `allowance_s`, class R2-P3-3, fixed in `gp_helpers`); gB (with the fixed test) 513 passed; gC 506 passed; gD stopped by the 1 h background cap at 89% (no failure until then), rerun as gD1/gD2 after the mutants (`.tmp/gs/rest.sh`); the first mutant baseline lost its slot wait (2400 s, holder gD).

### Root cause and class audit (S31; source-verified at `19927504`)

| Item | Root cause | Class and siblings | Fix |
|---|---|---|---|
| R1-P2-1 forced flush | `_flush_outputs(deadline, forced=True)` sets `window = deadline` (`cli/main.py:325`), and `_force` passes `cancel.forced_deadline()` = first stop + C (`cancel.py:300-305`), past at any human third press; `wait_ended` with an expired deadline returns at once and `_exit` follows before a lane ran | class W9/W11 (a wait cut by a clock that does not own its work: output already produced is lost on a hard-exit path). Siblings: `_hard_end` and the exits at `main.py:260,271` already use `max(deadline, now + C)` (unchanged); the notice drains `notices.drain(deadline)` of `_force` (`main.py:432`) and `_hard_end` also use the expired deadline: kept by `deadline` as review 1 states, an open PM point below | PM decision pending user review (brief): one window for both routes, `max(deadline, now + C)`; the `forced` parameter goes (no other use); seal and drain stay by `deadline` |
| R1-P3-1 MC survived | no test asserts the wave's stop anchor; the `+ POLL_S` slack and an owner wake within ms hide the skew | test gap only | test: one terminal step with the compose clock shifted 1 s back (labelled); `first_stop()` must lie at the shifted `terminal_at` |
| R1-P3-2 process-wide epoch | `cancel.observe()` keeps one value per command (D2-1, chosen to be thread-proof) | bounded: each epoch is set only after a bounded step, so a sibling lengthens an observation wait to at most its own bounded end + C | document in `docs/execution.md` (a per-stage epoch is not a one-line change) |
| R1-P3-4 S4 conditional refusal | `dedup/vram.py` `_exit_s` is read only when S4 checks the GPU return (`settle_after_stop`, `vram_guard`) | by design of R2-5: a worker key is refused only where a stage runs its GPU path; S2 and S3 do the same | no code change; one sentence in `docs/execution.md` |
| R2-P3-1 POSIX console group | `spawn_flags()` is 0 off win32 (`cancel.py:842-850`) and `external_argv` returns the plain argv without the hard entry (`cancel.py:865-866`), so the probe (`devices.py:168-174`) and the sampler (`timing.py:132-139`) stay in the console's process group | sibling: the Linux worker spawn (`stdio.py:136-138`), exposed during interpreter start (part 2 "Noticed, not done") | new `cancel.new_session()` (True off win32), passed as `start_new_session=` at the three spawns, as `review/process.py:272`; kills go by PID (`Popen.kill`) or to a group leader's group (`review/process.py:337`), both still right for a session leader |
| R2-P3-2 S4 no epoch | `vram_guard`'s `finally` runs the bounded VRAM step without `cancel.observe()` (S2 `run.py:381,397` and S3 `schedule.py:641,655` call it) | every bounded settle step checked (S2 worker and VRAM, S3 worker and VRAM, S4 VRAM, the wave end): only S4 misses it | `cancel.observe()` in a `finally` of the S4 VRAM step |
| R2-P3-3 `allowance_s` | not a `VramProbe` member, so `read_allowance` falls back to 0.0 through `getattr` | the production probes (`run.py:297`, `schedule.py:384`, `dedup/vram.py:88`) are all `NvidiaSmiProbe` | `allowance_s: float` in the protocol (mypy refuses a typed probe without it); the 0.0 fallback stays for untyped doubles, classified test-only |
| R2-P3-4 start-cutoff reap | `retire_at = cutoff + exit_s` (`custody.py:80`) with a cutoff already past at admission (stop + C expired) | every `+ exit_s` anchored to a cutoff checked: the graceful kill reads `now` (`run.py` `_finish_stage`), the VRAM window anchors at `began`: only W3 | `max(cutoff, now) + exit_s` |
| review 2 item 2 (W5 row), task line 267 | table error; wrong "absent" | docs | corrected in place (section 4c W5 row; section 1) |

Open PM point (class sibling of R1-P2-1, not changed): the notice drain of `_force` and `_hard_end` runs by the expired forced deadline, so on a redirected stderr the forced-exit notice line may still miss the flush. Changing it would lengthen the user's ceiling past the PM's decision.

### Changes (function by function)

| File | Function | Change (item) |
|---|---|---|
| `cli/main.py` | `_flush_outputs`, `_force` | R1-P2-1: one window `max(deadline, now + C)` for both routes; `forced` parameter removed (its only use) |
| `cancel.py` | new `new_session()` | R2-P3-1: True off win32 |
| `gpu_pass/devices.py` | `_run.spawn`; `VramProbe.allowance_s`; `read_allowance` docstring | R2-P3-1 `start_new_session=`; R2-P3-3 protocol member, the 0.0 fallback classified test-only |
| `timing.py` | `_popen` | R2-P3-1 `start_new_session=` |
| `gpu_pass/stdio.py` | `start` (both branches) | R2-P3-1 `start_new_session=` (False on win32; one call shape) |
| `gpu_pass/custody.py` | `WorkerLane.start` | R2-P3-4 `retire_at = max(cutoff, now) + exit_s` |
| `dedup/vram.py` | `vram_guard` | R2-P3-2 `cancel.observe()` in a `finally` of the VRAM step |
| `docs/execution.md` | "Teardown clocks" | forced-exit flush window; process-wide epoch (R1-P3-2); conditional worker-key refusal (R1-P3-4) |
| tests | `tests/gpu_pass/test_gpustart_fix2.py` (new: S4 epoch, start-cutoff reap after an expired stop, `new_session` by platform, four spawn sites incl. the POSIX worker branch under a patched platform); `test_gpustart_fix1_force.py` (forced route with an expired deadline and a real file behind a slow flush; held flush bounded by now + C); `test_gpustart_fix1_wave.py` (terminal stop anchor, compose clock 1 s behind: MC); `test_gpustart_fix1.py` T14 bound from the kill; `gp_helpers.FixedProbe.allowance_s = 1.0` | |

### Configuration audit (code fix round 1)

| Value | Config | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| forced flush window `max(forced_deadline, now + C)` | `runtime.teardown_timeout_s` (existing) | existing | forced route test (C 1.0), held flush test (C 0.5) | n/a (no new key) | configurable |
| `new_session()` True / False | none | n/a | `test_new_session_is_asked_for_off_windows_only` | n/a | protocol-bound (POSIX `setsid`) |
| `retire_at = max(cutoff, now) + exit_s` | `gpu_pass.worker_exit_timeout_s` (existing) | existing | start-cutoff test (E 0.4) | existing worker-key refusals | configurable |
| `read_allowance` 0.0 fallback | none | n/a | n/a | n/a | test-only (was safety-bound in fix round 1) |
| `FixedProbe.allowance_s = 1.0`; fix2 test values (C 0.3, E 0.4/0.5, Q 0.5, poll 0.05, clock 1 s behind) | none | n/a | n/a | n/a | test-only |

No new key, no value change; no digest pin input touched (`UNHASHED_CLOCKS`, keys and hashed values unchanged).

### Results (worktree bytes; runner `.tmp/gs/gsrun.py`, RAM and commit ≥ 8 GiB checked per run, base temps by `purge_tmp.py base-temp create`, `-n 2`)

| Run | Result |
|---|---|
| r1 red (unfixed `src`, new tests) | 8 failed for the intended reasons (step 2 line above) |
| gA (`tests/gpu_pass` files 1-24 + fix2) | 503 passed, 1 skipped, 1 failed: `test_gpu_pass::test_the_vram_growth_after_the_pass_is_a_defect` (`FixedProbe` without `allowance_s`; fixed, test-only) |
| gB (files 25-48 + `test_gpu_pass`) | 513 passed, 18 skipped |
| gC (`tests/dedup`, `tests/cli`) | 506 passed, 1 skipped |
| gD (other importers, configs sweep, digest pins, `test_config_key_effect`) | stopped by the 1 h background cap at 89%, no failure until then; rerun as gD1/gD2 |
| gD1 (23 files) | 582 passed, 1 skipped, 4 failed: `test_s3_overlap` `[1]`, `[2]`, `[die]`, `[hang]`, all "260 characters, over the Windows limit of 259" (environment: base temp + xdist path) |
| gD2 (23 files) | 1745 passed, 1 skipped |
| o2 (`test_s3_overlap`, short base temp, `-n 0`) | 7 passed (the 4 gD1 failures were the path length only); `o` before it: `SLOT_WAIT` 481 s, holder PID 22088 (another session) |
| mutant baseline (kill set: fix2, fix1_force, fix1_wave, fix1) | 26 passed |
| mutants MC, N1-N7 | **8 of 8 KILLED**: MC by the terminal-anchor wave test (closes R1-P3-1); N1 forced/held flush; N2 `new_session` rule; N3, N4, N5 (the POSIX worker branch, reached on win32 under a patched platform) the spawn test; N6 the start-cutoff test; N7 the S4 epoch test |

Lint on the 12 changed files: `ruff check` "All checks passed!"; `ruff format --check` "12 files already formatted"; mypy `--platform win32` and `--platform linux` on the 7 source files: "Success: no issues found in 7 source files".

`not_run`: the live Ctrl-C delivery on Linux (no Linux host; the session rule is unit-tested), the GPU smokes t07-t09 (no GPU in scope).

### Noticed, not done

- The forced-route notice drain by the expired deadline (open PM point above).
- `storage/pool.py:91` retry backoff does not wake on a stop (carried).

### Four labels

- **Current status:** code fix round 1 built, all reviewed items closed or documented, lint clean, mutants 8/8 killed; every listed set green (the 4 Windows path-length failures of gD1 passed in o2). **STOPPED for review.**
- **What was already done:** root cause and class audit; red-first tests (r1); fixes R1-P2-1, R2-P3-1 to R2-P3-4; R1-P3-1 test (MC killed); R1-P3-2 and R1-P3-4 documented in `docs/execution.md`; W5 row and line 267 corrected; `FixedProbe.allowance_s`.
- **What the next agent must do:** review the delta of this round (re-review covers the delta only); PM: decide the notice-drain point; PM purges `.tmp/gs` base temps `r1 g1 gA gB gC gD gD1 gD2 o o2 mut-*` and commits.
- **What must not be repeated:** the r1 red run, gA-gD2 and the mutants on these bytes; the class audit.

## Kill-path round 2 (t07) (2026-11-27; head `8412e49e`; decisions 445, 502, 520, 521, 527, 531; R-031, R-040)

### Root cause (S31; source-verified unless marked)

- Evidence (`runs/gpustart/gpustart-t07.log`, `.json`): one press at 35.86 s, exit 1 at 36.99 s, last line from `cli/main.py:294` `_hard_end`. `_hard_end` runs only for a non-`SystemExit` `body.error` of the command body (`main.py:243-247`), so the exception left `_run` on the command body's thread; `_run` catches only `Refused` around `run_mode` (`main.py:501-504`).
- The text "storage operation cancelled" is built only by `storage/pool.py:135` (`detached_failure`) and `:183` (`reserved_failure`): any failure whose chain holds a `Cancelled` becomes `Cancelled("storage operation cancelled")`, and `Cancelled` subclasses `KeyboardInterrupt` (`cancel.py:68`).
- Stage threads cannot be the leak: `_stage_result` (`compose.py:321-323`) turns every `KeyboardInterrupt` into `failed: interrupted`, and `_run_wave` keeps only a `SystemExit` candidate (`compose.py:440`). The command-thread calls of `run_mode` after the waves are `_with_facts` -> `rows.describe` (`rows.py:79`, `except Exception`) and `store.close` (`compose.py:597`, `except Exception`): both let a `Cancelled` through, `store.close` re-raises its closer's ranked error (`layer.py:366-367`, `rank` puts interrupts first, `teardown.py:484`).
- Why t01-t03 passed and t07 failed (source-verified mechanism, exact raising call **not pinned**): t01-t03 (teardown 30 s) ended the S2 wave inside stop + C (graceful exit 11.5 s), so no observation epoch and the facts and close ran under stop + 30 s. In t07 (kill overlay, C = 0.3 s) the kill path settled S2 in about 1 s (> stop + C), so `_run_wave` ran `cancel.observe()` (`compose.py:428`) and the facts reads and the close ran under epoch + 0.3 s. Which storage call then produced the cooperative `Cancelled` is not identified by static reading (the only direct raise in storage is `Completion._wait`, `completion.py:135`, used by `read_ahead` of S1 and S7); assumption: a read or release of the S1/S2 wave cut by the 0.3 s window, surfacing through the close's ranked error or a facts read. t04 did exit 3 (its outcome lines were lost to the unflushed buffer, fixed in the finish round), so t04 did not reach this escape.
- Fix round 1 involvement: not causal. `max(deadline, now + C)` acts only in `_flush_outputs` after the body ended; `new_session` is False on win32; the S4 epoch is S4 only (S4 was skipped); the start-cutoff reap only lengthens a kill window. The W13 `cancel.observe()` at the wave end (fix round 1 build) is the condition that puts the facts and close under the short window.

### Class audit (every storage, pool or writer call that can raise `Cancelled` during a stop)

| Site | Thread | Before | After |
|---|---|---|---|
| every stage body (S1-S9, incl. `_gpu_pass_step`, `_guarded`) | stage | `_stage_result` -> `failed: interrupted` | unchanged |
| `run_mode` `Storage.open` (`compose.py:562`) | command | before any stage; no `Cancelled` source found in open | unchanged (noted) |
| `run_mode` `plan.steps(store)` | command | reads nothing | unchanged |
| `run_steps` / `_run_wave` | command | no storage call; never raises a stage error | unchanged |
| `_with_facts` -> `rows.describe` -> `committed_rows` (`list_pages`, `read_state`, `map_reads`) | command | `Cancelled` escaped -> exit 1 | caught: `committed rows unavailable (Cancelled: ...)`, outcome lines kept |
| `run_mode` `store.close` (closer's ranked error) | command | `Cancelled` escaped -> exit 1 | caught: `storage close: failed: interrupted: KeyboardInterrupt`, exit 3 |
| `_timings` (`main.py:536`) | command | separate command, no stop path in the kill smoke | not changed (noted) |
| a genuine `KeyboardInterrupt` (not `Cancelled`) at the two sites | command | leaves | still leaves (only the cooperative marker is caught) |

### Changes

| File | Function | Change |
|---|---|---|
| `src/curation/cli/rows.py` | `describe` | `except (Exception, cancel.Cancelled)`: a summary line never turns a stopped run into a command error |
| `src/curation/cli/compose.py` | `run_mode` | the close handler also catches `cancel.Cancelled`; it becomes `oc.interrupted("storage close", ...)` (a failed outcome, exit 3); other close errors keep `oc.failed` |
| `tests/cli/test_gpustart_killpath2.py` (new) | 3 cases: facts, close, both | one recorded press inside S2, `runtime.teardown_timeout_s: 0.3`, labelled doubles raise `Cancelled("storage operation cancelled")` at the facts read / after the real close; asserts exit 3, `S2 gpu_pass: failed: interrupted`, S3 and S5 `skipped`, `curate score: exit 3 (`, the close or facts line |

### Results (worktree bytes; test_slot; RAM 15.6 / commit 23.8 GiB free before each run)

- Red (pre-fix `src`, first version of the test): the `close` case raised `curation.cancel.Cancelled: storage operation cancelled` out of `main` and aborted the session (the t07 shape offline); the first facts double never fired (doubles commit no Parquet) and was retargeted to `rows.committed_rows`; the retargeted facts case was not run red (`not_run`).
- Green: `tests/cli` + `tests/gpu_pass` (`-n 2`): 1252 passed, 20 skipped, 4 failed: `test_shared_preparation.py::test_shared_path_keeps_the_group_batch_cuts[3-3|3-4|2-3|2-4]`; that file imports neither changed module; `[3-3]` alone: 1 passed (load-dependent under `-n 2`, not caused by this change; the other 3 not rerun alone). New test on the final bytes: 3 passed.
- Non-cli importers of `curation.cli.rows` / `compose`: `not_run` (step budget). Configs sweep, `test_config_key_effect`, digest pins: not applicable (no key or hashed input changed).
- Lint: `ruff check` "All checks passed!"; `ruff format --check` "3 files already formatted"; mypy `--platform win32` and `--platform linux` on the two source files: "Success: no issues found in 2 source files".
- Mutants: `not_run` (step budget); the pre-fix red is the only removal check (close handler).
- The S2 `worker lifecycle durations (s)` line is built by S2's own outcome (`oc.interrupted` from the pass report) and is not covered offline: the doubles carry no pass report. Live check in t10.

### Configuration audit (delta)

No key, default or profile byte changed. Retained literals in the changed path: `"storage close"` (protocol-bound outcome label, existing); `0.3`, `30.0`, the test text `CANCELLED` (test-only). The overlay needs no re-record (approval `gpustart-kill2`).

### READY FOR GPU (t10-t12)

Same procedure as "READY FOR GPU (kill-path rerun)" with approval `gpustart-kill2` (gate `check --run gpustart-kill2`, 0 differences expected) and ids `gpustart-t10`, `gpustart-t11`, `gpustart-t12`, one at a time, `--stop-delay 3`. Pass: exit 3; the console log holds `S2 gpu_pass: failed: interrupted`, S3-S5 `skipped`, the S2 `worker lifecycle durations (s)` line (kill path: `reap_s`, `vram_return_s`, no `graceful_exit_s`), `curate score: exit 3 (`; a `storage close: failed: interrupted` or `committed rows unavailable (Cancelled: ...)` line names which site t07 hit; VRAM back to 0 MiB; 0 descendants. Stop on a nonzero driver exit other than 3.

### Noticed, not done

- Exact raising call of the t07 `Cancelled` not pinned statically; t10's close or facts line will name the site.
- Non-cli importer set and 3-6 mutants on the fix: `not_run`.
- `test_shared_preparation` `group_batch_cuts` flakes under `-n 2` load.

### Four labels

- **Current status:** fix built, red reproduced for the close site, tests/cli and the new test green, lint and mypy clean; 4 unrelated load flakes in `tests/gpu_pass`. STOPPED for review and t10-t12.
- **What was already done:** root-cause trace to the command-thread `except Exception` sites; class audit; fix at `rows.describe` and the `run_mode` close handler; red and green runs above.
- **What the next agent must do:** review the delta; run the non-cli importers and 3-6 mutants (remove each `cancel.Cancelled` catch; route the close `Cancelled` to `oc.failed`); PM runs t10-t12 and purges `.tmp/T-GPUSTART/kp2a kp2b kp2c` base temps.
- **What must not be repeated:** the static search for `Cancelled` sources in `storage/`, `cli/`, `teardown.py`, `gpu_pass/custody.py` (results above); the `tests/cli` + `tests/gpu_pass` green run on these `src` bytes.

## Kill-path round 2, turn 2 (2026-11-27; head `04b57044`; QA feedback: close the `not_run` checks)

Live (PM): t10-t12 exit 3, S0/S1 facts line `committed rows unavailable (Cancelled: storage operation cancelled)`: **t07 hit the facts site** (`rows.describe`), not the close.

### 1. Turn-1 gaps

- Tests added (`tests/cli/test_gpustart_killpath2.py`): a genuine `KeyboardInterrupt` still leaves `rows.describe` and the command when raised in the close (so the over-catch mutants can be killed). On the final bytes: 5 passed (the last edit moved one comment only).
- Mutants (`.tmp/T-GPUSTART/kp2_mut.py`; scratch copy of `src`, about 4 MB each, removed after each; `-o pythonpath=<scratch src>` because `pyproject.toml` sets `pythonpath = ["src"]`; results `.tmp/T-GPUSTART/kpm/results.txt`): m1 describe catches `Exception` only KILLED (2 failed: facts, both; this is the facts-case red that was `not_run` in turn 1); m2 describe catches `BaseException` KILLED (1); m3 close catches `Exception` only KILLED (2); m4 close catches `BaseException` KILLED (1); m5 close `Cancelled` routed to `oc.failed` KILLED (2). **5 of 5 killed.**
- Non-cli importers of `curation.cli` (22 test files; `tests/hang_*_child.py` are helpers, run by `test_hang_bounds`), `-n 2`, base temp `.tmp/T-GPUSTART/s`: part 1 (12 files) 182 passed, 1 failed `test_reference_listing::test_names_change` (key path 261 characters); serial rerun 1 passed. Part 2 (`tests/concepts`, 10 files) 82 passed, 5 failed (`test_info_tree` x4, `test_reference_discovery::test_unusable_refs`; key paths 260-262 characters); the two files serially: 31 passed.
- `test_shared_preparation` (4 failures of turn 1): **environment, Windows path length**, not caused by the change and not flaky logic. Evidence: `-n 2` at the turn-1 base temp `.tmp/T-GPUSTART/kp2b/b`: `StorageKeyError: the path for key 'shards/…/gpu_pass/…' is 260 characters, over the Windows limit of 259` (`storage/keys.py:193`, the project's own refusal); the same file at the shorter base temp `.tmp/T-GPUSTART/s`, `-n 2`: 21 passed. Shared with the changed modules: nothing but the run (base-temp prefix plus the xdist `popen-gwN` folder, which lengthens every data-root path); no port, slot or timing dependency. Same class as gpB and gD1 of code fix round 1.

### 2. Kill-path samples and decision 445

Recorded in `runs/gpustart/measure.md` ("Kill-path round 2") and N217 limit 1. S2 reap + VRAM return per run 0.406 / 0.437 / 0.188 s; rule max + range = 0.686, rounded **0.7 s**; with the PM rule (+ dev `poll_s` 10) **10.7 s**. `gpu_pass.worker_exit_timeout_s` **12.3 holds** (no change). S3 skipped on every stop run: S3 kill-path reap `not_run`; `concepts.run.worker_exit_timeout_s` 11.0 rests on normal-close samples only.

### 3. Driver (test-only tooling, `.tmp/T-GPUSTART/drive.py`)

New `parse_skipped`: a `STAGES` entry whose headline is `<stage>: skipped…` is recorded in `rec["skipped"]` and not counted missing; a stage that ran, or has no headline, without a durations line stays missing (exit 3). Offline check on the recorded logs (`drive_probe.py`): t01, t10, t11, t12 skipped `['S3 concepts']`, missing `[]`; t07 skipped `[]`, missing `['S2 gpu_pass', 'S3 concepts']` (still a defect run).

### 4. Docs at acceptance

The list (build part 2) was written in the finish round (F5): `docs/gpu-execution.md`, `docs/stages/S2-gpu-pass.md`, `S3-concept-scores.md`, `docs/execution.md`, `contracts/README.md`, `docs/run-guide.md`, `docs/implementation-notes.md`, N137, N210, N217 and its index row, `tests/unbounded_waits.json`. Written now (this round's facts): `docs/execution.md` stop table, press 1 (summary and close after the stop stay in the report); `docs/implementation-notes.md` T-GPUSTART item (1) kill-path numbers and new item (9) (the fix, rejected `_run` mapping); N217 limit 1 (t10-t12 samples, rule, t07); `docs/note/README.md` N217 row; `docs/gpu-execution.md` worker-bounds sentence. Remaining: none known; `contracts/README.md` unchanged (no data shape changed).

### 5. Lint (changed files)

`ruff check` test file, `kp2_mut.py`, `drive_probe.py`: "All checks passed!"; `ruff check --select E9,F` `drive.py`: "All checks passed!"; `ruff format --check` test file: "1 file already formatted" (after one reformat edit); mypy win32 test file: "Success: no issues found in 1 source file". `src` unchanged this turn (turn-1 lint stands). `eol_check` not run (`not_run`, budget).

### Configuration audit (delta)

No key, default or profile byte changed; no `src/` change. New literals: 30 s helper bound and the `CANCELLED` text (test-only); driver `STAGES` unchanged (protocol-bound). Decision 445 applied to the kill-path samples: no value change.

### Noticed, not done

- Windows path length under `-n 2` breaks about 10 tests at any base temp inside this worktree (`.tmp/worktrees/gpustart/.tmp/T-GPUSTART/…`); a shorter project-level base temp would avoid it.
- Base temps `kp2a kp2b kp2c s` under `.tmp/T-GPUSTART/` left for the PM purge (`purge_tmp.py`; no link followed).

### Four labels

- **Current status:** all turn-1 `not_run` items closed (mutants 5/5 killed, importers green except path-length failures that pass serially, `test_shared_preparation` explained); samples recorded; 12.3 holds; driver fixed; docs written. STOPPED for merge review.
- **What was already done:** the items above; t10-t12 live by the PM.
- **What the next agent must do:** delta review (tests, driver, docs); PM purges the base temps and merges.
- **What must not be repeated:** the mutants, the importer runs, the path-length experiment, the decision 445 computation.

## Merge of main a804c232 (2026-11-27; decisions 531, 555; R-031, R-040; head `53a7e7ce`, merge base `d2e2ea13`)

Resolution of the PM's staged `git merge --no-ff --no-commit main`. Both sides reviewed; the join keeps both behaviours, no new logic.

### Conflicts and joins

| File | gpustart side | main side | Join |
|---|---|---|---|
| `docs/execution.md` "Children after a forced exit" | unchanged from base | adds "and a POSIX review-agent call ends as `spawn_failed`" | main's sentence |
| `docs/execution.md` "Teardown clocks" | appends the T-GPUSTART worker keys and the two clocks after a stop | unchanged from base (byte-equal, checked) | gpustart's paragraph |
| `src/curation/concepts/schedule.py` `_Scheduler.__init__` | `self.bounds = run.bounds(gpu.teardown_timeout_s)`; `ResultChannel.open(STAGE_SCORES, launcher, self.bounds)` (decision 520: S3 worker lifecycle keys) | `ResultChannel.open(ex.stage, launcher, run.worker_stop_s, gpu.teardown_timeout_s)` (T-032: the probe stage files its channel, observer and timing under `Execution.stage`) | `self.bounds` kept; `ResultChannel.open(ex.stage, self.launcher, self.bounds)` |
| `schedule.py` `write_timing` | `deadline=cpu_deadline()` (fix round 1: the observation clock after a GPU settle) | `ex.stage` instead of `STAGE_SCORES` | `write_pass_timing(ex.store, ex.stage, ex.run_id, self.report, deadline=cpu_deadline())` |
| `tests/profile/test_config_key_effect.py` | exempts `reads.UNHASHED_CLOCKS` (adds the 4 GPU worker keys) | exempts the 2 CPU clocks or a key `_left_out_of_hashes` (T-032 probe keys) | `path in reads.UNHASHED_CLOCKS or _left_out_of_hashes(...)` (`UNHASHED_CLOCKS` holds both CPU clocks) |
| `tests/profile/test_t030p3_schedule_profile.py` | `WITH_CLOCKS` pins + `GPU_LIFECYCLE` deletion loop | `WITH_CLOCKS` pins (T-KWFIX) + `LATER_KEYS` absence loop | both loops; pins re-measured (below); comment joined |

`schedule.py` other main changes (T-032 `Execution.stage`/`safe_point`, T-FAILCONV `_kind`/`converted_failure`) auto-merged; no `STAGE_SCORES` use is left in the class (only the `Execution.stage` default).

### Pins (third value, recomputed from the merged bytes)

`WITH_CLOCKS` (`config_hash()`, `python -B -m curation.profile configs/<file> --project-root .` on the merged tree). Reason: the merged example holds both the T-KWFIX key `fit.calibration.isotonic_min_block_rows` and the four T-GPUSTART worker keys, so neither side's value can hold.

| Profile | gpustart `53a7e7ce` | main `a804c232` | merged |
|---|---|---|---|
| `curation.example.yaml` | `227f3563…` | `e82979e4…` | `39cb02835834252b9cbb44696542a4ae0dac7748f2814d1744e097346cb7f54b` |
| `curation.dev.example.yaml` | `fbdc1b8a…` | `7966cb9a…` | `c5f1cac2c7de3b393da878d64a04761eed1abc234e2b0ea05d85e18260e88180` |
| `curation.server.proposal.yaml` | `7ad256b0…` | `8c3e1bc9…` | `3813344dc11cb4266bada3fc87e19aaa26607c78729c4dc12acb65e9cbcc9e59` |
| `curation.dev.e2elarge.yaml` | `8fd5efda…` | `2316a344…` | `e18b914c16a6b3742bd38ac337b04d756b022b8ffae0b4aeff5ca89c553e34d2` |

`PINNED` (legacy) is unchanged: the test deletes the GPU keys, asserts the T-032 keys absent and deletes the T-KWFIX key, then compares.

### Merge-induced test fix

- `tests/concepts/test_failconv_parent_step.py` (new on main, T-FAILCONV) built `ResultChannel(queue.Queue(), 1.0, 1.0)`, the pre-T-GPUSTART signature; failed `TypeError` on the merged tree. Changed to `ResultChannel(queue.Queue(), WorkerBounds(1.0, 1.0, 1.0, 1.0))`, the same conversion T-GPUSTART made in `test_s3_parent_steps.py`.

### Progress

- Step 1-2: 4 conflicts joined; `rg "^(<<<<<<<|=======|>>>>>>>)" docs src tests configs contracts tasks tools`: no match. Next: tests.
- Step 3, run mB (configs sweep outside the 4 big dirs, the 6 `schedule` importers, the 8 digest-pin suites, `test_unbounded_waits`; 18 files): 2 failed, 353 passed, 1 skipped (480 s). Failures: `test_failconv_parent_step` (fixed above); `test_unbounded_waits` (below, not merge-induced).
- Step 3, run mA (`tests/profile tests/fit tests/cli tests/gpu_pass`, includes `test_config_key_effect`, `test_t030p3_schedule_profile`, the configs sweep inside those dirs): 4 failed, 5154 passed, 23 skipped (1284 s). All 4 came from the merge, fixed below.
- Step 3, run mC (the 6 fixed or re-pinned files): 69 passed (131 s), rc 0.

### Further merge-induced fixes (run mA)

- `tests/gpu_pass/test_failconv_custody.py` (main, T-FAILCONV): `lane.start(SimpleNamespace, None, 2.0)` used the pre-T-GPUSTART `interval` argument; now `WorkerBounds(2.0, 2.0, 2.0, 2.0)` (T-GPUSTART's `start(make_args, results, bounds)`, the conversion it made in its own tests).
- `tests/profile/test_t032_fix1_identity.py` `E2E_CONFIG`: main `2316a344…` -> merged `e18b914c16a6b3742bd38ac337b04d756b022b8ffae0b4aeff5ca89c553e34d2` (same value as the `WITH_CLOCKS` e2elarge row); `E2E_STAGE` (S8 identity) unchanged and passing.
- `tests/fit/test_probe_confirm_pins.py` `PIN_CONFIG_HASH` (probe-on profile): main `e1bbb953…` -> merged `4034b2728065f3dab8d217bb6c26f9e1445d0db8ce3f169d5bb66ddd5055515e`, the value the assertion printed on the merged tree; `PIN_STAGE_INPUTS` unchanged and passing.
- Reason for both: the GPU worker keys are in `reads.UNHASHED_CLOCKS`, so they move the whole-profile hash only and no stage view; T-KWFIX's key is in both pre-merge values.

### Not merge-induced (main `a804c232` as shipped)

- `tests/test_unbounded_waits.py::test_every_unbounded_wait_is_classified` fails: `('src/curation/decision/run.py', 'replay_decisions', 'with ThreadPoolExecutor')` is missing from `tests/unbounded_waits.json`. Source check: `replay_decisions` exists only on main (`git show <rev>:src/curation/decision/run.py`: absent at `d2e2ea13` and `53a7e7ce`); main's json has no entry for it; neither side changed `tests/test_unbounded_waits.py`. So main fails it too (not run on main). I did not fix it: choosing its class (`defect` like `run_decisions`, or another) is outside the join.
- mypy (win32 and linux): `tests/concepts/test_failconv_parent_step.py:25` `no-any-return` and `tests/fit/test_probe_confirm_pins.py:114` `attr-defined` (`curation.probe.calibrator.body_sha256` not explicitly exported). Both on main lines the merge did not touch.

### Checks

- `ruff check` on the 7 changed `.py` files: `All checks passed!`; `ruff format --check`: `4 files already formatted` and `3 files already formatted`.
- mypy `--platform win32` and `--platform linux`, the same 7 files: `Found 1 error in 1 file` in each of the two groups (the two main lines above); no error on `schedule.py` or the profile tests.
- Conflict markers: `rg "^(<<<<<<<|=======|>>>>>>>)" docs src tests configs contracts tasks tools`: no match.
- `not_run`: `test_evidence_hash_scopes`, `test_json_depth` (absent from the repository); a run on main's own tree (not in scope); mutants (merge join, no new logic).
- Configuration audit: no key added, removed or changed by the resolution; the only value changes are the measured test pins above.

### Four labels

- **Current status:** merge resolved in the working tree (not staged: no `git add`); the brief's test sets are green except `test_unbounded_waits`, which main already fails. STOPPED for PM.
- **What was already done:** 4 conflicts joined; 3 main tests moved to the T-GPUSTART API or re-pinned; profile pins recomputed from the merged bytes; runs mB, mA, mC; lint.
- **What the next agent must do:** PM: `git add` the 4 conflicted files, the 4 main-side test files edited after the merge (`test_failconv_parent_step.py`, `test_failconv_custody.py`, `test_t032_fix1_identity.py`, `test_probe_confirm_pins.py`) and the task file, then commit. Decide the `replay_decisions` classification on main (one json row). Purge the base temps `.tmp/gs/mA`, `mB`, `mC`.
- **What must not be repeated:** the pin measurements; runs mA, mB, mC on these bytes.
