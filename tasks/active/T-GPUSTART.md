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
