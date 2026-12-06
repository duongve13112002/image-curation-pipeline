# T-SAMPLERFIX: GPU utilization sampler unsettled at the teardown cutoff

## Task brief

- **Task name:** T-SAMPLERFIX — GPU utilization sampler unsettled at the teardown cutoff (`agy-dev` build)
- **Responsible role:** `agy-dev` (builder; Codex reviews)
- **Task difficulty and assigned model:** Hard / high-risk (subprocesses, threads, GPU lifecycle); Gemini 4 Hydrogen (High)
- **Reasoning effort and reason:** High; cross-cutting lifecycle, teardown budget, and concurrency analysis across `timing.py`, `gpu_pass/run.py`, `external.py`, `cancel.py`, and `devices.py`
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Current status:** `TESTING` (Fix and regression/audit tests written; awaiting `agy.test_runner` / reviewer verification).
- **What was already done:** Root cause proven from `.tmp/T-SAMPLERFIX/gpu-fail1.json` + `.tmp/T-SAMPLERFIX/clipstral.yaml`; fix implemented in `src/curation/timing.py`, `src/curation/gpu_pass/run.py`, `src/curation/cli/compose.py`, with 7 CPU-only tests added in `tests/gpu_pass/test_gpustart.py`.
- **Expected output:** Root cause verified with a CPU-only test double reproduction; fix so a long pass settles the sampler child, reader, and pipe within the configured teardown budget (or fails with the exact cause, never a false lifecycle defect or hidden leak); audit of sibling external children; failing-first regression and targeted test suites/mutants run via `test_slot.py` (or `not_run` if command execution stays disabled for `agy-dev`).
- **Constraints and security cautions:** CPU only; no GPU, no `nvidia-smi` calls, no downloads/installs; never open/mention `.secrets/`; no commits; no `src/` or `tests/` edits before Step 0 + design approval (decision 415); `agy-dev` currently has `run_command.prefixes: []` in `tools/agent-workflow/agy_profiles.json`.
- **What must not be repeated:** Treating `runtime.teardown_timeout_s` (`0.3 s` CPU lock/thread settle) as sufficient for killing and reaping an external `nvidia-smi` process; sharing `cpu_clock` across sampler process reap and evidence writes.
- **Ignored evidence paths:** `.tmp/T-SAMPLERFIX/gpu-fail1.json` (live failure report), `.tmp/T-SAMPLERFIX/clipstral.yaml` (run profile inheriting `curation.dev.example.yaml`).

## Step 0

### 1. Unknowns and failure modes

1. **Command execution in `agy-dev`:** `tools/agent-workflow/agy_profiles.json:58` configures `agy-dev` with `run_command.prefixes: []` (and a prior `run_command` call for `recall.py` was denied by `agy_guard` on `WaitMsBeforeAsync < 3600000`, and `check_command` would deny any prefix while `prefixes` is empty). `agy-dev` cannot run `pytest`, `mypy`, `ruff`, or `recall.py` locally; the PM / `agy.test_runner` (`codex-dev`) runs tests after edits unless `agy-retest`/command grants are enabled.
2. **Primary root cause vs. secondary classification/timeout bugs:**
   - Primary (`src/curation/gpu_pass/run.py:424-429,465`, `configs/curation.dev.example.yaml:21`): `_stop_sampler` runs on `cutoff()` (`cpu_clock`, `settings.teardown_timeout_s = 0.3 s` on dev, measured for Win32 CPU thread/lock settles, not external `nvidia-smi.exe` termination). After 2066.3 s / 918 samples, `nvidia-smi` PID 86460 received `TerminateProcess` (`signal settled`) but did not complete OS wait + pipe EOF within `0.3 s`.
   - Evidence proving PID 86460 exited shortly afterwards: `vram_step` ran for `0.485 s` (`durations.vram_return_s`), during which PID 86460 exited and thread 23284 closed stdout (`sampler.owned` became `False`). Thus `_keep_samples` (`run.py:877`) did not return early, appended `"21 sampler value(s) were not reported..."`, and then failed with `OperationCutoff` because `_stop_sampler` had already exhausted `cpu_clock` (`0.3 s`), starving both `sampler samples` and `pass timing`.
   - Secondary defects in the same path:
     - `UtilizationSampler` (`timing.py:217-221,302-321`) uses `gpu_pass.worker_start_timeout_s` (`start_timeout_s`) on start, but lacks `exit_timeout_s` on stop and passes `stop_interval=self.teardown_timeout_s` (`0.3 s`) to `ExternalCommand.wait`, so any Ctrl-C during `stop()` shrinks the process reap window to `0.3 s`.
     - `_stop_sampler` (`run.py:838-850`) reads `sampler.abandoned` from `self._sealed`, then reads `sampler.owned` / `child_alive` / `reader_alive` from fresh `snapshot(0.0)` calls; if the child settles between `seal()` and `owned`, `sampler_unsettled` is set while `sampler_alive_pid`, `sampler_reader_alive`, and `sampler_pipe_open` are all false/None.
     - `WorkerBounds.settle_after_stop` (`bounds.py:34-39`) models S2 settle as `3C + 2E + Q` (`stop_workers` `C+E`, `vram_step` `E+Q+C`, CPU tail `C`); giving `stop sampler` its own `E` sequentially without updating S2's `settle_s` in `compose.py` would under-budget S2 on Ctrl-C if the sampler ever took the full `E`.
3. **Sibling audit (`src/curation/gpu_pass/devices.py:168-229`):** `devices._run` (the only other `ExternalCommand` user) also uses `teardown_s` (`runtime.teardown_timeout_s = 0.3 s` on dev) for post-kill reap of `nvidia-smi` after a query timeout or Ctrl-C.
4. **Windows/Linux parity:** On Windows `_popen` uses `CREATE_NEW_PROCESS_GROUP` and `Popen.kill()` (`TerminateProcess`); on Linux hard entry `external_argv` uses `_PDEATHSIG_GUARD` + `os.execv` (same PID) and `os.pidfd_open` + `pidfd_send_signal(SIGKILL)` (`cancel.py:477-480,513-517,842-895`). Both rely on `Popen.wait()` + `_consume` EOF on `stdout`.

### 2. Questions (ranked by impact)

1. **Profile budget key for sampler stop/reap (highest impact):** Should `UtilizationSampler` exit/reap use the existing validated `gpu_pass.worker_exit_timeout_s` (`settings.worker_bounds.exit_s`, `12.3 s` on dev — symmetric with `gpu_pass.worker_start_timeout_s` already used for sampler start), or add a new `gpu_pass.profiling.stop_timeout_s` key?
   - *Proposed answer:* Reuse `gpu_pass.worker_exit_timeout_s` (`UtilizationSampler.exit_timeout_s = settings.worker_bounds.exit_s`, fallback to `teardown_timeout_s` when `None` in direct component calls). No profile schema/overlay/pin churn; already validated with `wait_problem(process=True)`.
2. **S2 teardown `cpu_clock` isolation & `compose.py` `settle_s`:** Should `stop sampler` use its own `began + exit_s` deadline (pausing `cpu_clock` and calling `cancel.observe()`, matching `vram_step`) and should `compose.py:_gpu_settles` add `gpu.worker_bounds.exit_s` to S2's `settle_s` when `gpu.profiling_sample_s is not None`?
   - *Proposed answer:* Yes to both, so `stop sampler` never starves `sampler samples` / `pass timing` and `compose._run_wave` never prematurely cuts off S2 on Ctrl-C while `stop sampler` is still reaping within `exit_s`.
3. **Standalone `UtilizationSampler.stop()` Ctrl-C clamping (`timing.py:308-321`):** When `deadline is None` and `exit_timeout_s` is set, should `stop()` compute `deadline = (max(now, stop + teardown_timeout_s) if stop is not None else now) + exit_timeout_s` and pass `stop_interval=None` to `ExternalCommand.wait` after `kill()`?
   - *Proposed answer:* Yes (matching `WorkerLane.start` in `custody.py:80`), so `_start_sampler` error cleanup after Ctrl-C still gets `exit_timeout_s` to reap the killed child instead of an already-expired `stop + 0.3 s`.
4. **`_stop_sampler` & `_keep_samples` classification (`run.py:838-880`):** Should `_stop_sampler` derive `sampler_alive_pid` / `sampler_reader_alive` / `sampler_pipe_open` from `sampler.abandoned` (the sealed `ExternalSnapshot`) instead of fresh `snapshot(0.0)` calls, and should `_keep_samples` skip writing when `sampler.abandoned is not None`?
   - *Proposed answer:* Yes, keeping report fields consistent with `sampler_unsettled` and preventing sample writes from an unsettled sampler.
5. **Sibling `devices._run` post-kill reap (`devices.py:207-210`):** Should `devices._run` stay on `teardown_timeout_s` in `T-SAMPLERFIX` (recorded as a sibling finding of the same bug class, since `WorkerBounds.settle_after_stop` and `dedup.vram.settle_after_stop` explicitly budget `C` for probe reap) or also switch to `worker_exit_timeout_s` here?
   - *Proposed answer:* Record `devices._run` as a sibling finding in `Problems / Noticed, not done` and keep it unchanged in `T-SAMPLERFIX` unless PM directs otherwise.

### 3. Plan and finish checks

1. **Await Step 0 & decision-415 design approval** from PM (and `agy-dev` test-execution guidance, since `run_command` is currently disabled in `agy_profiles.json`).
2. **Write failing-first regression test** in `tests/gpu_pass/` using a CPU-only test double of a slow-to-exit sampler process (exiting after `teardown_timeout_s = 0.3 s` and before `worker_exit_timeout_s`, e.g. `0.5 s` via an `Event`-driven process double) running through `run_gpu_pass`, plus standalone `UtilizationSampler.stop()` Ctrl-C reap test and `_stop_sampler` sealed-snapshot classification test.
3. **Implement minimal fix** in `src/curation/timing.py`, `src/curation/gpu_pass/run.py`, and `src/curation/cli/compose.py` (plus `src/curation/gpu_pass/bounds.py` or `waits.py` doc update if needed).
4. **Update `tasks/active/T-SAMPLERFIX.md`** with completed `## Steps`, `## Completion report`, `### Configuration audit`, and `## Handoff`.
5. **Finish checks (Done check):**
   - `tests/gpu_pass`, `tests/cli/test_curate_cancel.py`, `tests/cli/test_fix3_structure.py`, `tests/cli/test_fix3x2_findings.py`, and every test importing `curation.timing` or `curation.gpu_pass.run` pass via `tools/agent-workflow/test_slot.py` (executed by `agy.test_runner` / PM if `agy-dev` `run_command` stays disabled).
   - 3–10 targeted mutants on changed lines killed; `ruff check`, `ruff format --check`, and `python -m mypy` clean.

### Research required before code

1. How is the sampler child started (`_popen`, `external_argv`, `ExternalCommand._start`)?
2. How is its exit confirmed on Windows and Linux (`Child.capture`, `_observe`, `_signal`)?
3. Why can `stdout=reading` and `exit unknown` still hold at teardown cutoff after 918 samples / 2066 s (inherited pipe, buffered output, starter handle, or budget spent)?
4. Is the cutoff budget spent elsewhere first, and which other external children use the same teardown path?

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| 1. Sampler start & starter | `src/curation/timing.py:131-140,272-286`, `src/curation/external.py:117-207`, `src/curation/cancel.py:839-895` | Raw | `starter` (`66328`) is the Python `_start` thread (`_thread.start_new_thread`). `_popen` spawns with `stdout=PIPE, stderr=DEVNULL, stdin=DEVNULL, text=True` (`close_fds=True` default). Under Linux hard entry (`PDEATHSIG`), `external_argv` execs via `_PDEATHSIG_GUARD` at the same PID. `start()` uses `start_timeout_s = gpu_pass.worker_start_timeout_s`. | source-verified |
| 2. Exit confirmation (Windows & Linux) | `src/curation/cancel.py:471-588` | Raw | `_signal` sends `pidfd_send_signal(SIGKILL)` on Linux (when `_pidfd` opened) or `handle.kill()` (`TerminateProcess` on Windows), setting `signal_finished=True`. `_observe` calls `handle.wait()` (`WaitForSingleObject` / `waitpid`) and stores `self.code`, `exit_observed_at`, notifies `publications`, sets `observed`. | source-verified |
| 3. Why `exit unknown, signal settled, stdout=reading` + 918 samples | `.tmp/T-SAMPLERFIX/gpu-fail1.json:6289-6329`, `.tmp/T-SAMPLERFIX/clipstral.yaml`, `configs/curation.dev.example.yaml:21,61,65`, `src/curation/gpu_pass/run.py:424-478,826-905` | Raw | `clipstral.yaml` inherits `runtime.teardown_timeout_s: 0.3` (CPU lock/thread settle). `_stop_sampler` ran on `cutoff()` (`0.3 s` `cpu_clock`). `nvidia-smi` (918 samples over 2066 s, ~2.25 s/sample) took > `0.3 s` to finish OS termination after `TerminateProcess`, so at `0.3 s` `code` was `None` (`exit unknown`) and `_consume` was still in `for line in stream:` (`stdout=reading`). During the subsequent `0.485 s` `vram_step`, the child exited and stdout closed (`sampler.owned` became `False`), proven by `_keep_samples` advancing past line 877 to append `"21 sampler value(s)..."` before hitting `OperationCutoff` on the already-expired `cpu_clock`. | source-verified (code), experiment (`.tmp/T-SAMPLERFIX/gpu-fail1.json`) |
| 4. Shared `cpu_clock` & sibling external children | `src/curation/gpu_pass/run.py:424-476`, `src/curation/gpu_pass/bounds.py:14-39`, `src/curation/gpu_pass/devices.py:168-229`, `src/curation/gpu_pass/stdio.py:95-213`, `src/curation/decode/pool.py`, `src/curation/review/process.py` | Raw | `stop_workers` and `vram_step` use `gpu_pass.worker_exit_timeout_s` (`12.3 s`), and `vram_step` pauses `cpu_clock`; `_stop_sampler` used `cutoff()` (`0.3 s`), spending `cpu_clock` so `sampler samples` and `pass timing` failed `OperationCutoff`. Sibling audit: `devices._run` (VRAM probe `ExternalCommand`) also uses `teardown_timeout_s` (`0.3 s`) for post-kill reap (`devices.py:207-210`); `stdio.Process`/`WorkerLane` uses `worker_exit_timeout_s`; `review/process.py` uses `review.agents.kill_wait_s`; `decode/pool.py` uses `teardown_timeout_s`. | source-verified |

### One-page design (decision 415)

- **Owners:**
  - `UtilizationSampler` (`timing.py`) owns one `ExternalCommand` ("GPU utilization sampler") with `teardown_timeout_s` (CPU fallback / stop-delay clock) and `exit_timeout_s` (process reap + stream close window, set from `gpu_pass.worker_exit_timeout_s` by `run._make_sampler`).
  - `_run_pass` (`gpu_pass/run.py`) owns `sampler` through `Teardown.run` and classifies its sealed outcome in `_stop_sampler` / `_pass_failure`.
  - `compose._gpu_settles` (`cli/compose.py`) owns S2's wave `settle_s` bound.
- **Ordering (normal & interrupted pass):**
  1. `stop workers` (`WorkerBounds` -> `cancel.observe()`).
  2. `remove module cache`.
  3. `stop sampler`: runs with its own deadline `began + settings.worker_bounds.exit_s`, pausing `cpu_clock` by elapsed time and calling `cancel.observe()` in `finally` (matching `vram_step`). Inside `UtilizationSampler.stop(deadline=...)`, `command.kill()` issues `TerminateProcess`/`SIGKILL` at entry and `command.wait(deadline, finish_after_error=True, stop_interval=None)` waits up to `exit_s` for child exit, `_consume` EOF, and `stream.close()`.
  4. `VRAM check` (`began + settings.worker_bounds.exit_s`, pausing `cpu_clock`, calling `cancel.observe()`).
  5. `sampler samples` (skipped if `sampler.abandoned is not None`, else bounded by `cutoff()`, which now retains full `runtime.teardown_timeout_s`).
  6. `pass timing` (bounded by `cutoff()`).
- **Failure and timeout paths:**
  - If `sampler` fails to settle within `exit_s`, `command.seal()` freezes `self._sealed`, `_abandoned` retains custody, `_stop_sampler` classifies `sampler_unsettled`, `sampler_alive_pid`, `sampler_reader_alive`, and `sampler_pipe_open` from the single sealed snapshot, `_keep_samples` skips writing partial/unsettled samples, and `_pass_failure` raises `GpuPassError` with the exact cause (no false failure after a clean run, no hidden leak).
  - If `sampler.stop()` is called without an explicit `deadline` (standalone or `_start_sampler` cleanup), when `exit_timeout_s` is set `deadline` uses `now + exit_timeout_s` with `stop_interval=None` after `kill()`, so a prior or concurrent Ctrl-C never reduces the process reap window below `exit_timeout_s` (when `exit_timeout_s` is `None`, the direct-API legacy fallback retains `min(now, stop or now) + teardown_timeout_s` and `stop_interval=teardown_timeout_s`).
  - In `compose._gpu_settles`, when `gpu.profiling_sample_s is not None`, S2's `settle_s` adds `gpu.worker_bounds.exit_s` so wave supervision waits for `stop sampler` on Ctrl-C.
- **Dispatch path:** Nothing added to the worker/shard dispatch path (`drive()`); all changes run at sampler construction (`_make_sampler`), stage teardown (`seq.run`), or wave bound calculation (`_gpu_settles`).

### Configuration impact

- **Settings touched (proposed Option A — no new profile key):**
  - `gpu_pass.worker_exit_timeout_s` (`src/curation/profile/model.py:850`, `src/curation/gpu_pass/settings.py:389`, `src/curation/gpu_pass/bounds.py:18`, `src/curation/profile/waits.py:296`, `configs/curation.example.yaml:426`, `configs/curation.dev.example.yaml:65`): extended from S2 worker reap + VRAM return to also bound `UtilizationSampler` stop/reap (`UtilizationSampler.exit_timeout_s`) and S2's `settle_s` when `gpu_pass.profiling.sample_s` is set. Validation: `number(DEP, min=0, min_open=True)`, `wait_problem(process=True)` (existing).
  - `runtime.teardown_timeout_s` (`src/curation/profile/model.py`, `src/curation/gpu_pass/settings.py:384`, `configs/curation.dev.example.yaml:21`): continues to bound `sampler samples`, `pass timing`, and direct-API `UtilizationSampler.stop()` fallback when `exit_timeout_s is None` (CPU tail only, no longer shared with sampler process reap).
  - `gpu_pass.profiling.sample_s` (`src/curation/profile/model.py:840`, `src/curation/gpu_pass/settings.py:383`): gates whether S2 starts a sampler and whether `_gpu_settles` adds `worker_exit_timeout_s` to S2's `settle_s`.

## Steps

1. Inspected `.tmp/T-SAMPLERFIX/gpu-fail1.json`, `.tmp/T-SAMPLERFIX/clipstral.yaml`, `configs/curation.dev.example.yaml`, `src/curation/timing.py`, `src/curation/gpu_pass/run.py`, `src/curation/external.py`, `src/curation/cancel.py`, `src/curation/gpu_pass/devices.py`, `src/curation/gpu_pass/bounds.py`, and `src/curation/cli/compose.py`; authored Step 0, decision-415 design, and `Configuration impact` (`brief-001.md`).
2. Added `UtilizationSampler.exit_timeout_s` (`src/curation/timing.py`) and updated `UtilizationSampler.stop()` so `exit_timeout_s` keeps its full `now + exit_timeout_s` window with `stop_interval=None` across Ctrl-C while preserving the legacy `teardown_timeout_s` fallback when `exit_timeout_s is None`.
3. Updated `src/curation/gpu_pass/run.py` (`_make_sampler`, `_run_pass` `stop_sampler_step` + `+=` `cpu_clock["paused"]` + expiry on unsettled sampler, `_stop_sampler` classification from `sampler.abandoned` sealed snapshot, and `_keep_samples` skip when `sampler.abandoned is not None`).
4. Updated `src/curation/cli/compose.py:_gpu_settles` to add `gpu.worker_bounds.exit_s` to S2 `settle_s` when `gpu.profiling_sample_s is not None`.
5. Added 7 CPU-only tests (`SlowExitStream`, `SlowExitSpawn`, slow-exit pass, tight `worker_exit_timeout_s` refusal, standalone Ctrl-C reap, sealed-snapshot classification, non-default override, sentinel/zero refusal, compose wave settle) in `tests/gpu_pass/test_gpustart.py`.
6. Completed `Configuration audit` and handoff in `tasks/active/T-SAMPLERFIX.md`.

## Completion report

- **Changed files (uncommitted):**
  - `src/curation/timing.py`: `UtilizationSampler.exit_timeout_s`, Ctrl-C-safe stop window when `exit_timeout_s` is set.
  - `src/curation/gpu_pass/run.py`: wired `settings.worker_bounds.exit_s` to `sampler.exit_timeout_s` and `stop_sampler_step` (`began + exit_s`), paused `cpu_clock` cumulatively (`+=`) on settled stops and expired `cpu_clock` on unsettled stops, classified `_stop_sampler` report fields from `sampler.abandoned` snapshot first, skipped `_keep_samples` when `sampler.abandoned is not None`.
  - `src/curation/cli/compose.py`: added `gpu.worker_bounds.exit_s` to S2 `settle_s` in `_gpu_settles` when `gpu.profiling_sample_s is not None`.
  - `tests/gpu_pass/test_gpustart.py`: added `SlowExitStream` / `SlowExitSpawn` test doubles and 7 unit/integration tests covering slow sampler exit, timeout refusal, Ctrl-C standalone reap, sealed-snapshot classification, non-default override, invalid/sentinel refusal, and CLI wave settle calculation.
  - `tasks/active/T-SAMPLERFIX.md`: Step 0, design, completion report, configuration audit, and handoff.
- **Not run (`not_run`):** `pytest`, `ruff check`, `ruff format --check`, `mypy`, and targeted mutation checks are `not_run` directly by `agy-dev` because `brief-004.md` forbids running commands (`agy-dev` has `run_command.prefixes: []` in `tools/agent-workflow/agy_profiles.json`).
- **Host test runner history:**
  - Pre-edit baseline (`brief-002.md`, before any `src/` or `tests/` edits): `rc=1` (`12 errors, 133 failed, 1063 passed, 26 skipped`), failing in `tests/gpu_pass/test_timing.py`, `tests/cli/test_curate_cancel.py`, `tests/gpu_pass/test_t030p3_compare_runs.py`, and `tests/gpu_pass/test_t030p3_lazy_fixture.py`.
  - Turn 2 (`brief-003.md`, before fixing `GpuPassConfigError` import): `rc=1` (`14 errors, 124 failed, 1049 passed, 26 skipped`); `test_gpustart.py` and `test_gpustart_fix1.py` raised `ImportError` on `GpuPassConfigError`. Fixed in `tests/gpu_pass/test_gpustart.py`.
  - Turn 3 (`brief-004.md`, after `GpuPassConfigError` import fix): `rc=1` (`12 errors, 136 failed, 1067 passed, 26 skipped`); collection errors returned to the Turn 1 baseline (`12`), `+4` passed and `+3` failed over Turn 1 (`2` new tests call `build_decoded` which already fails in Turn 1; `test_standalone_sampler_stop_after_ctrl_c_keeps_exit_timeout_window` also lacked `start_timeout_s=BOUND_S` against a `0.05 s` thread-start race, fixed in `tests/gpu_pass/test_gpustart.py`). Re-verification by the host test runner is pending.
- **Noticed, not done (sibling finding):** `src/curation/gpu_pass/devices.py:207-210` (`_run`) still waits `teardown_s` (`0.3 s` on dev) for post-kill reap of `nvidia-smi` after a query timeout or Ctrl-C (`WorkerBounds.settle_after_stop` and `dedup/vram.py:62` explicitly budget `C` for that probe reap); left untouched in `T-SAMPLERFIX` for PM decision.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Sampler kill/exit/pipe-close window in S2 and `UtilizationSampler.stop()` | `gpu_pass.worker_exit_timeout_s` (`settings.worker_bounds.exit_s`) | `number(DEP, min=0, min_open=True)` (`model.py:850`); `worker_key` + `measured` -> `GpuPassConfigError` (`settings.py:389,427`); `wait_problem(process=True)` (`waits.py:296`) | `configs/curation.example.yaml:426`, `configs/curation.dev.example.yaml:65` (`12.3`), `.tmp/T-SAMPLERFIX/clipstral.yaml` | Override: `test_the_pass_gives_the_sampler_the_stage_exit_key`, `test_a_sampler_exit_slower_than_teardown_clock_settles_within_worker_exit_timeout`; Refusal: `test_a_sampler_exit_past_worker_exit_timeout_fails_with_exact_cause`, `test_worker_exit_timeout_sentinel_refused_for_sampler_pass` | `configurable` |
| S2 CPU evidence writes (`sampler samples`, `pass timing`) and direct-API `UtilizationSampler.stop()` fallback | `runtime.teardown_timeout_s` (`settings.teardown_timeout_s`) | `local_interval` > 0 (`settings.py:384`) | `configs/curation.dev.example.yaml:21` (`0.3`), `.tmp/T-SAMPLERFIX/clipstral.yaml` | Override: `test_a_sampler_exit_slower_than_teardown_clock_settles_within_worker_exit_timeout`, `test_d1_a_reader_still_running_after_its_join_stays_owned_and_fails_the_pass`; Refusal: `test_teardown_timeout_refuses_non_positive` | `configurable` |
| Gate for S2 sampler creation and `compose._gpu_settles` `+ exit_s` wave allowance | `gpu_pass.profiling.sample_s` (`settings.profiling_sample_s`) | `float > 0` or `null` (`model.py:840`, `settings.py:383`) | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` (`null`), `.tmp/T-SAMPLERFIX/clipstral.yaml` (`5.0`) | Override: `test_compose_gpu_settles_adds_sampler_exit_budget_when_profiling_enabled`, `test_the_pass_gives_the_sampler_the_stage_exit_key`; Refusal: `test_t030` profiling sample validation (`test_timing.py`) | `configurable` |
| Initial accumulators (`0.0`), clock dict keys (`"at"`, `"paused"`), stream state `"reading"`, pipe note `"the sampler ended but its pipe was not closed"`, test fixtures (`0.05`, `5.0`, `0.25`, `0.4`, `0.5`, `5252`, `6161`) | N/A | N/A | N/A | N/A | `protocol-bound` (stream phase `"reading"`, additive identity `0.0`, internal keys/diagnostic); `test-only` (scaled fixtures/PIDs in `tests/gpu_pass/test_gpustart.py`) |

## Handoff

- **Current status:** `TESTING` (Implementation and CPU regression tests complete in workspace; awaiting host `pytest`, `ruff`, `mypy`, and targeted mutation checks).
- **What was already done:** Root cause proven from `.tmp/T-SAMPLERFIX/gpu-fail1.json` + `clipstral.yaml`; `UtilizationSampler.exit_timeout_s`, S2 `stop_sampler_step` budget isolation + cumulative `cpu_clock` pause + sealed-snapshot classification + `_keep_samples` guard, `compose._gpu_settles` wave budget, 7 tests in `tests/gpu_pass/test_gpustart.py`, and `Configuration audit` completed.
- **What the next agent must do:** Run `tests/gpu_pass/test_gpustart.py`, `tests/gpu_pass/test_timing.py`, `tests/gpu_pass/test_fix7_children.py`, `tests/cli/test_curate_cancel.py`, `tests/cli/test_fix3_structure.py`, `tests/cli/test_fix3x2_findings.py`, `tests/test_hang_bounds.py`, `tests/test_unbounded_waits.py`, `ruff check`, `ruff format --check`, `mypy`, and 3–10 targeted mutants on the changed lines in `timing.py`, `run.py`, and `compose.py`; review the diff; decide whether sibling `devices._run` post-kill reap (`0.3 s` on dev) needs a follow-up task.
- **What must not be repeated:** Using `runtime.teardown_timeout_s` (`0.3 s` CPU lock/thread settle) to bound external `nvidia-smi` termination/reap, or reading live `snapshot(0.0)` instead of sealed `sampler.abandoned` in `_stop_sampler`.
