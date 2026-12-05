# T-S2OVERLAP: overlap the CPU-provider ONNX heads of S2 with the other models (decision 717)

## Brief header

- **Goal:** inside one S2 worker, the CPU-provider ONNX heads of a batch run on a small bounded executor while the main thread runs the other models; byte-equal S2 outputs.
- **Done check:** CPU test with labelled sleeping doubles (wall near max, not sum; equal to serial; failure, cancel, timeout); `tests/gpu_pass/`, top-level `tests/test_*.py`, digest pins green with no pin moved; 3-10 mutants killed; ruff, format, mypy win32 and linux; audit rows; S2 doc and `docs/gpu-execution.md`.
- **Scope:** `src/curation/gpu_pass/shard.py`, `settings.py`, profile schema (`profile/model.py`, `profile/load.py`, `profile/reads.py`, `contracts/schemas/profile.v0.schema.json`), the re-pinned whole-profile identity tests, `configs/curation.example.yaml`, tests, `docs/stages/S2-gpu-pass.md`, `docs/gpu-execution.md`, this file.
- **Out of scope:** model, device, tier or batch changes; real-model or GPU runs (the PM measures later); timing-file schema.
- **Step budget:** about 90 tool calls. **Run limit:** CPU only, no GPU, network, installs.
- **Trivial:** no. Step 0 approved in the brief (decision 717, implementation command given).

## Step 0

1. **Unknowns and failure modes:** two threads entering one adapter (ORT session or a double with Python state); a gated detector (`run_on.mode: nsfw_level_at_least`) reading `outputs["nsfw_level"]` before a deferred classifier wrote it; two threads mutating `outputs`/`labels`/`status`/stats dicts; an exception in a CPU head lost or raised late; an executor exit that waits without a bound (T-HANG scan `tests/test_unbounded_waits.py`); more decoded batches alive than before; the stage hash moving because a new key entered `hash_view`.
2. **Questions (answered by PM decision 717 or source):** (a) thread count: a new resource key `gpu_pass.cpu_head_workers` (int >= 0, 0 = the serial order), not `onnx.intra_op_threads` (that sizes one ORT session's intra-op pool, not how many heads run at once): proposed and taken. (b) Which heads: every model whose `onnx.provider` is `cpu` (the registry value), whatever `gpu_pass.compute`.
3. **Plan:** `shard.py` gets a `CpuHeads` helper (bounded `ThreadPoolExecutor`, one in-flight task per head, results applied by the main thread in submit order, bounded waits through `teardown.await_settled`/`cancel.stop_cutoff`, close through `teardown.close_deadline`); `_run_group` submits CPU heads instead of running them inline, settles all before a gated head and at the group's end. New key through settings, profile spec, schema, example profile, helpers. Tests in `tests/gpu_pass/test_s2_overlap.py`. Finish: the done check above.

### Configuration impact

- New `gpu_pass.cpu_head_workers` (resource/concurrency): `profile/model.py` (`integer(min=0)`), `contracts/schemas/profile.v0.schema.json` (required, minimum 0), `GpuPassSettings.cpu_head_workers` (`_int(..., 0)`), `configs/curation.example.yaml` (2: the two CPU-provider heads of the example registry, nudenet-320n and ppocrv6-small-det), dev profile inherits. Not in `hash_view` (resource, not result); added to `PRODUCTION_FIT_OPERATIONAL_KEYS`.
- Reused: `runtime.teardown_timeout_s` bounds the close of the executor (as the prefetcher join). `models.<id>.onnx.provider` selects the heads (no new meaning). `gpu_pass.prefetch_batches` unchanged.

## Steps

1. Research: `shard.py` `_run_group` runs every model of a group per chunk on one thread; ONNX threads are `models.<id>.onnx.intra_op_threads` (one session's pool), so a separate resource key was added. Stage hash: `hash_view` lists slot identities only; untouched.
2. Wall-time assertion was noisy (read/decode/write overhead dominates a 4-image shard: 2.49 s vs 2.57 s wall); the overlap test now bounds the model span (first run start to last run end) from the run log. 9/9 overlap tests pass.
3. Built `CpuHeads` + `_head_task`/`_head_apply`/`_apply_rows` in `shard.py`; key through settings, profile spec, schema, example, helpers; tests `tests/gpu_pass/test_s2_overlap.py`; docs S2 and gpu-execution. ruff, format, mypy win32/linux clean on changed files. Next: test sets, mutants.

## Completion report

- **Work completed:** S2 worker overlap of CPU-provider ONNX heads (`src/curation/gpu_pass/shard.py`: `is_cpu_head`, `HeadRows`, `CpuHeads`, `_apply_rows`, `_head_task`, `_head_apply`, `_run_group`); key `gpu_pass.cpu_head_workers`; tests; docs.
- **Design:** per chunk, the worker thread runs the device models inline and submits each CPU head's batches to `CpuHeads` (a `ThreadPoolExecutor` of `min(cpu_head_workers, heads in group)` threads, created on first submit). One task per head: submitting a head first settles its previous task, so a head is never entered by two threads, its rows are applied in chunk order, and its inputs lag at most one chunk. A task reads only its own model's prepared arrays (`prepare` builds one array per model, `preprocess.py:55-88`) through a fresh list and returns rows plus its own counters; the worker thread alone writes `outputs`, `labels`, `status` and the per-model stats. A gated head (`nsfw_level_at_least`) settles every pending head first, so its gate reads what the serial order read; the group ends with `settle()`. Waits: `teardown.await_settled` with `cancel.stop_cutoff(runtime.teardown_timeout_s)` (no cutoff until a stop, like the router and dedup owners; the parent's `shard_timeout_s` still kills a stuck worker); exit: `shutdown(wait=False, cancel_futures=True)` then a wait bounded by `teardown.close_deadline(teardown_timeout_s)`, a cutoff becoming a note of the in-flight error (`exit_settled`).
- **Memory bound:** decoded chunks alive = `prefetch_batches` queued + 1 being produced + 1 current (as before) + at most one earlier chunk's inputs of each CPU head (the head's own arrays only; with several VRAM groups they already sit in the shared prepared buffer, so nothing extra). VRAM unchanged (CPU heads hold none).
- **Stage hash:** untouched. S2 shard hash: `cpu_head_workers` is not in `GpuPassSettings.hash_view` (`test_gpu_settings` hash-equality list holds it). Profile stage views: `gpu_pass.**` is read by S2 (`reads.py:212`), so the new key first moved every S2 stage input; it is now in `reads.UNHASHED_RESOURCES` (skipped by `_hash_leaves`, precedent T-AF-10 `decision.run.workers`), and `.tmp/s2o/pin_probe.py` showed all four shipped profiles and the probe-on fit profile keep identical `stage_hash_inputs()` with the key at 2, 7 or removed; `PIN_STAGE_INPUTS` and `E2E_STAGE` unchanged.
- **Pins moved (whole-profile identity only, each with a comment):** `test_t030p3_schedule_profile.WITH_CLOCKS` (4 rows; legacy check deletes the key), `test_probe_confirm_pins` `PIN_CONFIG_HASH`, `PIN_FIT_JSON`, `PIN_OVERLAY` (the fit report and overlay embed the profile hash; calibrator unchanged), `test_t032_fix1_identity.E2E_CONFIG`. Every earlier added key moved the same pins (comments in those files).
- **Failure ordering (accepted limit):** a contract error of a CPU head is now raised when its task is settled (same chunk's later models or the next chunk), so with two failing models the message of a device model can come first. Both fail the shard (fatal classes unchanged).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How S2 sequences models | `src/curation/gpu_pass/shard.py:495-565` (base f9e65772) | raw | per chunk, every model of the group in slot order on the worker thread; gate reads `outputs["nsfw_level"]` | source-verified |
| How ONNX threads are set | `adapters/_onnx_runtime.py:37-39`, `settings.py:119-125` | raw | `intra_op_threads`/`inter_op_threads` size one session's pools; not a count of concurrent heads, so a new key | source-verified |
| Do models share prepared buffers | `preprocess.py:55-88`, `shard.py:241-255` | raw | `prepare` returns a new array per model id | source-verified |
| Bounded wait helpers | `teardown.py:724-797`, `cancel.py:229-238`, `dedup/search.py:169-208` | raw | `await_settled` + `wake` done-callback + `close_deadline` on exit is the existing pattern | source-verified |
| `ThreadPoolExecutor.shutdown(cancel_futures=True)` | CPython stdlib 3.9+ (`concurrent.futures.thread`) | summary | cancels queued futures; running ones continue | documented |
| Why overlap matters | `tasks/active/T-GPUMEAS-7.md` | raw | two CPU-provider heads 35.3 s of a 191.7 s S2 window, GPU median 17% | experiment (PM's run) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| CPU heads running at once beside the device models | `gpu_pass.cpu_head_workers` | `profile/model.py` `integer(min=0)`; schema required, minimum 0; `GpuPassSettings` `_int(..., 0)`; missing refused | `configs/curation.example.yaml` 2 (dev inherits) | override: `test_gpu_settings` OVERRIDES 0 and 5, `test_validation` case 0; refusal: REFUSALS -1, True, 1.5, "auto", MISSING, `test_validation` -1 | configurable |
| Which models are CPU heads | `models.<id>.onnx.provider` (existing) | existing enum | existing | overlap tests with provider cpu on the detector and on the classifier double | configurable (existing key) |
| Close and stop wait bound | `runtime.teardown_timeout_s` (existing) | existing | existing | `test_a_stop_ends...`, `test_an_error_beside...` (0.3 s) | configurable (existing key) |
| Key outside stage views | `reads.UNHASHED_RESOURCES` | `test_config_key_effect` (no owner stage), pin probe | - | - | safety-bound (resume identity; outputs proven equal) |
| `"gpu-pass-cpu-head"` thread prefix, `"gpu_pass"` stage label, `"cpu head batch"` operation text | - | - | - | - | protocol-bound (diagnostic names) |
| `or 1` executor size when no head (pool never created then) | - | - | - | - | safety-bound (ThreadPoolExecutor refuses 0) |

### Checks (runner `.tmp/s2o/run.sh`, `test_slot.py`, CPU only, `CUDA_VISIBLE_DEVICES` empty)

- `tests/gpu_pass/` (`-n 2`): 1135 passed, 22 skipped.
- Sweep (configs users outside `tests/gpu_pass`, digest-pin files, `tests/profile/test_validation.py`, every top-level `tests/test_*.py`, `-n 2`): 3017 passed, 7 skipped, 24 failed. 7 were the profile pins above; after the re-pin and `UNHASHED_RESOURCES` those files plus `test_config_key_effect.py` and the overlap file: 80 passed. The other 17 (`tests/dedup/test_gpu_exact_device_dispatch.py` 7, `tests/dedup/test_t011b_faiss_gpu.py` 10) are environment-caused: their errors read `CUDA_VISIBLE_DEVICES disagrees with runtime.gpus` / `requires explicit runtime.gpus`, from the brief's empty `CUDA_VISIBLE_DEVICES`; untouched module; `not_run` under an unset mask (GPU belongs to a peer project).
- Final bytes: `test_s2_overlap.py` + `test_unbounded_waits.py` + `test_hang_bounds.py`: 38 passed.
- Equality: serial (`cpu_head_workers` 0) vs overlapped (2) shard files byte-equal for gate `all` and `nsfw_level_at_least` 1.52 (gate stops some images), with the classifier as a device model and as a deferred CPU head; per-model batches/items equal. Overlap: head and device runs on disjoint threads, at least half the head's time inside device runs, model span < max(totals) + one head batch + half the smaller total, serial span >= sum.
- Mutants (8, scratch copy loaded by `.tmp/s2o/mut/mutload.py`): all killed. m1 provider test inverted, m2 no per-head settle, m3 no settle before the gate (killed after the gate cut was sharpened from 1.5, where it survived), m4 no final settle, m5 counter overwrite, m6 no re-pend on cutoff, m7 unbounded close, m8 settle without stop cutoff.
- ruff check, `ruff format --check` (all 13 changed Python files: "All checks passed!", "already formatted"), mypy win32 and linux on `shard.py`, `settings.py`, `profile/model.py`, `load.py`, `reads.py`, `test_s2_overlap.py`: "Success: no issues found".

## Handoff

- **Current status:** done; awaiting review and the PM's dev-GPU measurement.
- **What was already done:** overlap implemented, key added end to end, docs updated, CPU double tests.
- **What the next agent must do:** PM: measure on the dev GPU (`cpu_head_workers` 2 vs 0, same profile otherwise), compare S2 wall and byte-equality of `gpu_pass` shards; review.
- **What must not be repeated:** do not claim a real-model speed-up from the double tests (decision 711); do not move `cpu_head_workers` into the stage hash.

<!-- Review 1, appended verbatim from `.tmp/T-S2OVERLAP/review1.md` by the fix-round agent (the review role could not edit this file). -->

## Review 1

**Agent review under user delegation.** R-030, R-031, R-040. Decisions 296, S43, 523, 711 and 717.

### Step 0 (approved)

- Unknowns were serial-equivalent ordering and gating, isolation of model state and buffers, ownership at a teardown cutoff, and the scope of the hash changes. The brief resolved the permitted difference in error message order.
- Plan and finish line were to trace the runtime and installed dependencies, exercise the changed paths and profile pins with CPU tests, then report reproducible defects and a verdict. Three scratch probes were reserved for worker reuse, failure classification and restoring the previous pins by removing the key.

### Findings index

| ID | Severity | Location | Finding |
|---|---|---|---|
| R1-1 | P2 | `src/curation/gpu_pass/shard.py:378` | A teardown cutoff leaves an executor task active while a retryable error makes the same worker available for another shard. |
| R1-2 | P2 | `src/curation/gpu_pass/shard.py:385` | A later retryable device error can suppress an earlier fatal CPU model contract failure and change the worker protocol's fatal flag. |
| R1-3 | P3 | `docs/stages/S2-gpu-pass.md:22` | The cancellation description conflates an in-process stop with the production parent stopping and reaping a child. |

**R1-1.** Let the final CPU head of the first chunk block after it enters its adapter, then raise a retryable device-model error at the start of the next chunk. Keep the head blocked beyond `runtime.teardown_timeout_s` and queue the same shard again on the same worker. The close clears its pending entries, cancels queued futures, and attaches the cutoff as a note to the existing error. The normal worker treats that error as retryable and the parent marks the worker idle. The next executor can enter the very same adapter while its previous invocation is still active. On a stop or fatal unwind, model unload can also encounter that retained call, and CPython can join the executor at interpreter exit. Expected a bounded retirement of the affected owner with its diagnostic and no access to the live adapter. Minimal fix: propagate an unsettled-executor outcome to the supervisor and retire/reap that worker before reuse or model unload, using the existing bounded process ownership path. Keep ordinary retry behavior for a fully settled executor. See `shard.py:376-390`, `teardown.py:789-797`, `worker.py:105-122`, `run.py:690-701`, `host.py:85-92`.

**R1-2.** Make the CPU head in the first chunk raise `ModelContractError` and a device model in the next chunk raise `RuntimeError`. The serial path sends a fatal error and leaves its job loop. The overlapped path sends a retryable error and keeps its job loop because the exceptional exit checks only `future.done()` and never handles its result. A fatal head contract error is meant to retire the worker. The accepted limit allows the displayed error order to change. Minimal fix: on a device error, resolve the already submitted earlier work within the existing budget, including its row contract checks, and preserve the fatal outcome with any secondary error attached. See `shard.py:376-391, 645-654, 810-814`, `worker.py:30, 111-118`.

**R1-3.** Follow Ctrl-C through the production launcher with a blocked head. `stdio.worker` ignores SIGINT. The parent queues a stop that the worker can read only between jobs, then kills the process at the graceful cutoff and owns the reap. The builder's stop test calls `cancel.request` in the same process as `CpuHeads` and exercises that helper's cutoff. Expected the S2 documentation to identify which component enforces each bound. Minimal fix: describe the parent-owned stop, kill and reap on the spawned path, and scope the future-wait cutoff to a stop recorded inside the worker process. See `stdio.py:55-57, 69-92`, `worker.py:100-106`, `custody.py:163-164`, `bounds.py:27-39`, `run.py:922-949`.

### Research evidence and scope

| Question | Source | Class | Result |
|---|---|---|---|
| Order, gate and buffers | `shard.py:247-279, 623-654, 692-719, 771-815`, `preprocess.py:55-88`, `settings.py:419-424` | Source-verified | Data is prepared in separate per-model arrays before handoff. CPU tasks capture only their image arrays and return private results/counters. The worker files rows per head in chunk order and gates on settled classifier output. Final tables follow the original input and slot order. |
| Bounded prepared inputs while healthy | `shard.py:235-239, 266-280, 348-370, 515-567, 623-654` | Source-verified | Streaming retains the original queued, producer and current chunks plus head arrays from at most one earlier readable chunk. An all-unreadable chunk can make the last submitted task more than one raw chunk old without adding retained input batches. Multi-group execution reuses the already admitted shard buffer. R1-1 breaks this ownership bound across attempts. |
| Installed ONNX Runtime behavior | `onnxruntime-gpu 1.31.1`, project venv `onnxruntime/capi/onnxruntime_inference_collection.py:307-326, 372-404, 815`; `adapters/_onnx_runtime.py:36-54`, `adapters/onnx_detector.py:100-115`, `adapters/onnx_text_detector.py:95-124` | Source-verified | Each adapter opens its own session with the selected provider. The installed synchronous Python call delegates to the native session and can recreate the session on EP fallback. The Python source gives no blanket thread-safety guarantee for sharing that wrapper. During healthy execution, the previous task is settled before the next invocation of that session and model unload follows settlement. R1-1 violates that serialization. Native same-session concurrency under failure was outside the CPU-double review evidence. |
| Executor close | Installed CPython 3.12.10 `Lib/concurrent/futures/thread.py:23-37, 220-239`; `teardown.py:724-755, 789-797` | Source-verified | Pending futures can be canceled. Running calls survive `shutdown(wait=False)` and a live pool thread can still hold interpreter exit. The project cutoff bounds waiting by the owner without ending native work. |
| S2 shard identity and profile views | `stagehash.py:62-69`, `settings.py` `hash_view`, `profile/reads.py:649-701`, `profile/config.py:238-254`, `profile/load.py:278-301` | Source-verified and differential | This key has no semantic read for committed S2 output on the healthy path. Both view APIs use the same filtered leaf iterator, and S2's actual shard identity comes from `GpuPassSettings.hash_view()`. Operational production-fit binding also excludes it. Whole-profile provenance remains sensitive to it and appears in fit evidence and S8 decision identity. The exclusion is appropriate for the successful path, with R1-1/R1-2 blocking overall serial-equivalent failure behavior. |
| Overlap and output tests | `tests/gpu_pass/test_s2_overlap.py:141-241` | CPU doubles | The timing test records intervals and distinct threads then asserts actual intersection. The equality tests compare all committed files from independent 0-worker and 2-worker arms and test a gate that lets only some items through. They are meaningful differential tests. Timeout tests bound the caller and release their blocked double in `finally`, leaving R1-1 and R1-2 untested by the builder suite. |
| Motivation and performance | Parent checkout `tasks/active/T-GPUMEAS-7.md`, Table A, decision 711 | Prior dev measurement | The existing run measured 35.3 s total for the two CPU heads in a 191.7 s S2 timing window. It supplies the baseline motivation. Real overlap speed and real-model byte equality are pending live measurement. |

### Configuration audit

| Operational value or behavior | Validation and examples | Override and refusal evidence | Classification |
|---|---|---|---|
| CPU head width | `gpu_pass.cpu_head_workers` required strict integer ≥ 0 in `profile/model.py:829`, `profile.v0.schema.json` and `settings.py:381, 939-943`. Base example sets 2 and the dev example inherits 2. | `test_gpu_settings.py` override cases 0 and 5 and refusals for missing, negative, boolean, float and string; profile validator accepts 0 and refuses -1; differential tests observe behavior at 0 and 2. | Configurable |
| CPU-provider selection | Existing `models.<id>.onnx.provider` validation and per-adapter ONNX block; both example profiles resolve their CPU head providers from the registry. | `test_t008c_nudenet.py` and `test_t008b_text_signal.py` exercise adapter/provider rules; the overlap test exercises selection on the CPU double. | Configurable |
| Teardown deadline | Existing `runtime.teardown_timeout_s` from `settings.py:384-385`; prior profile examples and strict interval validation. | Builder stop/error tests observe the override of 0.3 s. R1-1 proves the deadline needs worker retirement when exceeded. | Configurable; handling defect |
| Hash and fit exclusions | `profile/reads.py:659` excludes the key from stage views; `profile/load.py:281` classifies it as an operational production-fit value. | Config key-effect, production loader guard, identity pins and removal probe. | Safety-bound identity rules |
| Dispatch and diagnostics | 0 is the serial selector; the effective executor size is bounded by distinct eligible heads. The positive construction fallback is used only when no task will be submitted. Thread prefix, stage label, and operation messages are diagnostic identifiers, and timeout=0 reads only a completed future. | Per-head ordering test, timing proof and cutoff tests. | Protocol-bound diagnostics and safety-bound dispatch |

### Progress

- Traced worker/shard/adapter data flow and profile identity consumers. The two runtime findings use scratch copies of `shard.py` and `worker.py`; the third probe removes the key from thawed profile values and recomputes the pins without editing the live worktree.
- Scratch fallback used because the worker role hook rejects the edit tool on its exact allowlist. The builder task record was left intact.

### Checks and probe evidence

The launcher asserted the worktree import origin and ran the project Python 3.12.10 with user-site and bytecode disabled, forward-slash worktree `PYTHONPATH`, task-local `TEMP` and `TMP`, and an empty `CUDA_VISIBLE_DEVICES`. Every test command used `<venv-python> -B tools/agent-workflow/test_slot.py -- <venv-python> -m pytest -p no:cacheprovider -q`. The shared limiter admitted the jobs as slots became available.

| Check | Arguments after the common launcher | Observed result |
|---|---|---|
| Delta and configuration | `--basetemp .tmp/T-S2OVERLAP/review-tmp/a tests/gpu_pass/test_s2_overlap.py tests/gpu_pass/test_gpu_settings.py tests/gpu_pass/test_t008c_nudenet.py tests/test_unbounded_waits.py tests/test_hang_bounds.py tests/profile/test_config_key_effect.py tests/profile/test_validation.py` | **972 passed**, CPU, 837.61 s. |
| Config consumers, examples and digest pins | `--basetemp .tmp/T-S2OVERLAP/review-tmp/b tests/fit/test_probe_confirm_pins.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/profile/test_examples_and_modes.py tests/profile/test_schema_export.py`, followed by deduplicated test modules selected by `git grep -lE 'configs/curation\|curation[.].*example[.]yaml' -- tests ':!tests/gpu_pass'` (regex uses an alternation, and the launcher retains files with `/test_` in their path). | **1,839 passed, 3 skipped**, 1 initial Windows path-length failure, CPU, 973.85 s. |
| Config sweep rerun of the path-length failure | `--basetemp .tmp/T-S2OVERLAP/e tests/fit/test_production_ingestion_cli.py::test_manifest_to_calibration_overlay_resumes_after_interruption` | **1 passed**, CPU, 6.94 s. The initial temporary path was 262 characters against the 259-character Windows limit. |
| Changed-module importer spot checks | `--basetemp .tmp/T-S2OVERLAP/review-tmp/d tests/gpu_pass/test_shared_preparation.py tests/gpu_pass/test_t008b_text_signal.py tests/gpu_pass/test_t030p3_late_pass.py tests/gpu_pass/test_t008b_text_adapter.py tests/gpu_pass/test_t008c_onnx_adapter.py` | **180 passed, 2 skipped**, CPU, 98.46 s. |
| Three review probes | `--basetemp .tmp/T-S2OVERLAP/p -s .tmp/T-S2OVERLAP/review-tmp/test_review_probes.py` | **3 passed**, CPU doubles and synthetic fit, 9.23 s. The following observations confirm the two blockers and the pin change. |

1. **R1-1** yielded `ready → error(fatal=False) → done → exit`. The retry entered the same adapter before the first call returned. The double was then released and all head threads ended.
2. **R1-2** yielded `('ModelContractError: fatal CPU head failure', True)` with width 0 and `('RuntimeError: retryable device failure', False)` with width 2.
3. **Pin removal** restored all four previous shipped full-profile hashes, the old probe-on config hash, fit JSON and fit overlay digests, and the old S8 decision config hash. The probe stripped exactly `gpu_pass.cpu_head_workers` at canonical serialization for calls that require valid runtime settings. Every profile stage input stayed identical, including the probe-on stage digest, the S8 stage hash and the normalized calibrator digest. Previous expected values came from `git show HEAD:<test-file>`.

The first attempt at these same three probes used longer temporary paths and removed the key before runtime validation. It hit Windows path guards in the lifecycle fixtures and the required-key refusal in the fit fixture. The corrected run kept the key in runtime validation and removed it only from the material being compared.

`python -B -m ruff check --no-cache` on the 13 changed Python files returned `All checks passed!`. `python -B -m ruff format --check --no-cache` on the same files returned `13 files already formatted`. Scoped `git diff --check` returned clean. The recall queries were `prove equal to serial bounded waits CPU heads`, `717 711 523 296`, `717`, `serial`, `523` and `CPU`. Primary decisions 296, 523, 711 and 717 were read from the decision indexes, and S43 from the standing rules.

**Not run.** GPU jobs, live production-model measurement, real-model byte comparison, full suite, additional mutation tests, native Linux and fresh mypy. The review remained CPU-only and scoped to the requested delta, with no downloads, installs, paid calls or external requests.

### Handoff

- **Current status** Review 1 complete. **FAIL** on R1-1 and R1-2. R1-3 is nonblocking.
- **What was already done** Reviewed the uncommitted delta, checked the configuration audit and docs, reproduced both worker failures, verified the re-pins, and completed the scoped CPU test sets.
- **What the next agent must do** Retire and reap a worker whose head exceeds its teardown deadline before reusing or unloading its adapters. Preserve the serial fatal classification when a later device error races an earlier pending head failure. Clarify the S2 cancellation documentation and review the fix delta.
- **What must not be repeated** Use short task-local pytest paths on Windows. Reuse the pinned baseline when the fix leaves identity unchanged and reserve performance claims for measured dev-GPU runs.

### Review artifacts

This review report is the only requested write. The role hook disallowed the edit tool, so the report is saved here instead of the builder's task file. Repository source, configuration and tests were reviewed in place, with no Git write, commit or push.

All owned test commands exited. Scratch cleanup reclaimed approximately 0.91 GB and retained only this report. Scoped Git status showed the original tracked implementation delta and the untracked builder task file and overlap tests.


## Worker completion

- [x] Changes: Review 1 recorded in the authorized scratch report. No tracked files were edited.
- [x] Checks: 2,992 scoped CPU tests passed, five skipped, and three review probes confirmed both blockers and restored the previous pins. The Windows path-length failure passed on rerun. Ruff checks passed. Dev-GPU and real-model checks were not run.
- [x] Cleanup: All owned test commands ended. Scratch cleanup reclaimed approximately 0.91 GB and retained this report.
- [x] Remaining: FAIL on R1-1 and R1-2. Retire workers with unsettled heads and preserve fatal error classification. R1-3 documents a nonblocking clarification. The stop hook reads the bound task file, which this review role cannot edit.

<!-- end of Review 1 (verbatim) -->

## Fix round 1

Implementation command GIVEN (decision 717); Step 0 approved by the PM brief. R-030, R-031, R-040; decisions 296, S43, 523, 613, 717. Classification (decision 613): R1-1 and R1-2 must-fix (break serial equivalence and R-031 ownership); R1-3 doc-only, fixed in the same edit because it is one sentence block.

### Fixes

| Finding | Fix | Files |
|---|---|---|
| R1-1 | `CpuHeads.__exit__` records every head whose task is still running at the teardown cutoff in `unsettled` (shared with `ShardProcessor.unsettled_heads`). The worker turns any ordinary error with an unsettled head into a **fatal** `error` message (text gets `; worker retired: CPU head <id> still running after the teardown cutoff`), leaves its job loop, and closes the host with `ModelHost.close(retain=...)`, which drops those adapters without `unload`. No new mechanism: the parent's existing fatal path (`run.py` `handle`: `alive`/`idle` discard) stops sending it shards and the pass teardown stops, kills and reaps the process (the process exit may wait on the abandoned executor thread; the parent's graceful cutoff bounds that). Stop/interrupt paths were already fatal; they now also never unload a live head adapter. | `gpu_pass/shard.py`, `gpu_pass/worker.py`, `gpu_pass/host.py` |
| R1-2 | On an ordinary failure in flight, `__exit__` no longer cancels queued head tasks, waits for all (same `teardown.close_deadline` budget), then resolves the pending tasks in submit order, applying rows with the same contract checks; the first failure the serial order would have met is raised, and the in-flight error stays as its `__context__`. Tasks submitted after a head failure that `settle` raised (`_failed_at`, a submit counter) are not considered: the serial path never ran them. An interrupt/stop keeps the old behaviour (cancel queued, propagate the stop). If a task is still unsettled at the cutoff, R1-1 retirement applies (fatal anyway, so a fatal error is never downgraded). | `gpu_pass/shard.py` |
| R1-3 | S2 doc now separates the in-worker failure-exit wait and retirement, the production Ctrl-C path (worker ignores SIGINT; parent stops sending shards, sends `stop`, kills and reaps at the graceful cutoff) and the stop-bounded head wait that applies only to a stop recorded in the same process (in-process callers, tests). | `docs/stages/S2-gpu-pass.md` |

### Regression tests (labelled TEST DOUBLES, CPU) in `tests/gpu_pass/test_s2_overlap.py`

- `test_a_head_left_running_at_the_cutoff_retires_the_worker` (R1-1): real `worker_main` and `ShardProcessor`, `ScriptedAdapter` double blocks the head's first call; a device model fails on chunk 2; jobs = same shard twice then stop. Expects `ready, error(fatal=True), exit`, one thread in the head adapter, no unload under it.
- `test_an_earlier_fatal_head_error_outranks_a_later_device_error[0|2]` (R1-2): head raises `ModelContractError` on chunk 1, device `RuntimeError` on chunk 2; both widths must raise `ModelContractError`.
- `test_a_head_failure_outranks_only_tasks_submitted_after_it[True|False]` (R1-2 ordering): an earlier-submitted failing head wins; a later-submitted one never does.
- **Before** (pre-fix code rebuilt in scratch `.tmp/T-S2OVERLAP/fx/src` by `fx/revert.py`; worker.py byte-equal to HEAD ignoring CR, host.py differs only in a docstring and an import; run with `-o pythonpath=` because `pyproject.toml` prepends `src`): **3 failed, 2 passed** (failed: R1-1 got `error(fatal=False), done`; R1-2[2] got `RuntimeError`; ordering[True] got `a second`; the passing ones are the serial arm and the `b ok` case, as expected).
- **After:** whole `test_s2_overlap.py` **14 passed**.

### Checks (all through `test_slot.py`, CPU, `CUDA_VISIBLE_DEVICES` empty, worktree `PYTHONPATH`)

- `tests/gpu_pass/` `-n 2`: 1136 passed, 22 skipped, 4 failed; the 4 (`test_shared_preparation.py::test_shared_path_keeps_the_group_batch_cuts[*]`) were `StorageKeyError ... 260 characters, over the Windows limit of 259` from basetemp `ga` plus the xdist dir; rerun with basetemp `.tmp/T-S2OVERLAP/c`, no xdist: **4 passed**.
- `tests/test_hang_bounds.py`, `tests/test_scratch_dirs.py`, `tests/test_unbounded_waits.py`, other importers of the changed modules (`tests/concepts/test_af13_text_model_cleanup.py`, `tests/concepts/test_text_adapter.py`, `tests/storage/test_cr1_publication.py`, the 19 `tests/**/test_*.py` using `tests/cli/cli_doubles.py`), `-n 2`: **244 passed, 1 skipped**.
- Digest pins unchanged (no profile, schema or stage-hash code touched): `tests/fit/test_probe_confirm_pins.py`, `tests/profile/test_t032_fix1_identity.py`, `tests/profile/test_t030p3_schedule_profile.py` + final `test_s2_overlap.py`: **57 passed**.
- Mutants (7, each on a scratch copy of `src`, `fx/mutants.py`, run on the 5 new tests): all **KILLED**: M1 `if not ordinary:` (skip unsettled return), M2 no `_failed_at`, M3 `unsettled` from done futures, M4 no resolve of earlier tasks, M5 worker never retires, M6 `host.close()` without retain, M7 `close(retain)` ignores retain.
- `ruff check --no-cache` (shard.py, worker.py, host.py, test_s2_overlap.py): `All checks passed!`; `ruff format --check --no-cache`: `4 files already formatted`; mypy `--platform win32` on the 3 sources + test: `Found 1 error in 1 file (checked 4 source files)`, the test's `worker.Storage` attribute (not explicitly exported); fixed by replacing the module name `worker.Storage` with a namespace, then the test alone: `Success: no issues found in 1 source file`; mypy `--platform linux`: `Success: no issues found in 3 source files` and `in 1 source file` (test).

### Configuration audit (delta)

No new profile key, no new literal deployment value. `retain` and `unsettled` are runtime state, not configuration. The only bound is the existing `runtime.teardown_timeout_s` (configurable; override 0.3 s in the new tests). No new unbounded wait: the exit wait is the same `await_settled`/`close_deadline`; the worker's process exit after retirement is bounded by the parent's existing graceful cutoff and kill. Retained literals: the retirement message text (protocol-bound diagnostic).

### Limits

- A retired worker is not replaced during the pass (the parent has no restart path; same as a fatal model error today); its pending shards go to other workers or end `unfinished`.
- With an ordinary error in flight, queued head tasks now run before the shard reports (at most one batch per head, bounded by `runtime.teardown_timeout_s`; past it the worker retires).

### Noticed, not done

- An abandoned prefetch producer (`Prefetcher.__exit__` cutoff) still leaves the worker retryable; it holds no adapter, so out of scope.

### Handoff (fix round 1)

- **Current status:** R1-1, R1-2, R1-3 fixed; CPU checks green; awaiting delta re-review and the PM's dev-GPU measurement.
- **What was already done:** fixes above, 5 new regression cases (failed before, pass after), 7/7 mutants killed, lint/format/mypy clean, pins unchanged.
- **What the next agent must do:** reviewer: review the fix delta only (`shard.py` `CpuHeads`, `worker.py` error branch and closers, `host.py` `close(retain)`, S2 doc, new tests). PM: dev-GPU measurement as before.
- **What must not be repeated:** do not reapply cancel-on-error for ordinary failures (it loses the serial-first error); use a short basetemp without xdist for `test_shared_preparation.py` on Windows; pre-fix comparisons need `-o pythonpath=<scratch src>` because `pyproject.toml` prepends `src`.

## Review 2 (delta)

Agent review under user delegation; fix-round-1 delta only (`shard.py` `CpuHeads`, `worker.py` error branch and closers, `host.py` `close(retain)`, S2 doc, new tests). R-030, R-031, R-040; decisions 296, S43, 523, 613, 717. Step 0 approved; finished in this turn.

### Findings index

None. No P0-P2, no P3 that needs a fix round. **Verdict: PASS.**

| Item | Result |
|---|---|
| R1-1 closed | `worker.py:116-123` retires on any ordinary error with `processor.unsettled_heads`; `host.close(retain)` drops those adapters without `unload`; the stdlib executor thread is the only thing left, reaped with the process. Probe 1 below: one thread in the head adapter, no unload under it. |
| R1-2 closed | `CpuHeads.__exit__` (`shard.py:386-417`) waits within `close_deadline(teardown_s, entered)` for submitted tasks, applies them in submit order with the contract checks, skips those with `number > _failed_at`, raises inside `__exit__` so the in-flight error is `__context__`. Re-traced the order for group `[device, head]`, `[head, device]` and the gate (`cpu.settle()`): each matches the serial first error. Builder tests plus the delta run below agree. |
| `close(retain)` healthy path | Healthy path passes `retain` = empty set: identical to the old `close()`. CPU heads hold no VRAM, so no claim leaks; the retained adapter ends with the process. `ModelHost.use()` (which calls `close()`) is unreachable after retirement. |
| Parent fatal path | `run.py:691-704`: `attempt_failed` re-queues the shard (limit `retry_limit`), the worker leaves `alive`/`idle`; the shard is never written (commit follows only a settled run). Only `worker.py` constructs `ShardProcessor`/`CpuHeads`, so no other caller can reuse an unsettled adapter. |
| `__exit__` bound | Wait ends at `close_deadline` (never unbounded; a stop moves it earlier, never later). Interrupt/stop: `cancel_futures=True`, nothing applied. Ordinary error: queued tasks run, at most one per head (accepted Limit, decision 613). |
| Byte equality | Serial-vs-overlapped differential tests (incl. gated) still pass; the fix touches only the failure exit. |

### Probes (3 reserved, 1 used; scratch `.tmp/T-S2OVERLAP/rv2/test_probe_pass.py`, thread workers, doubles, CPU)

1. **Parent loop, R1-1 + R-031:** real `run_gpu_pass` with `ThreadLauncher`; head of chunk 1 blocked, device error on chunk 2. Observed: pass raised `GpuPassError ... worker 0: RuntimeError: injected run failure 2; worker retired: CPU head nudenet-test still running after the teardown cutoff`; no shard state written; head adapter calls 1, peak concurrency 1, never unloaded under a running call. After the block was released, a fresh pass over the same store **resumed and finished the shard** (`failed={}`, `unfinished=[]`). Not shown: replacement on another worker (the harness has one worker; the parent logic is the unchanged `attempt_failed` re-queue).

### Checks (all through `test_slot.py`, CPU, `CUDA_VISIBLE_DEVICES` empty, worktree `PYTHONPATH`, basetemp `.tmp/r`)

`tests/gpu_pass/test_s2_overlap.py tests/test_unbounded_waits.py tests/test_hang_bounds.py`: **43 passed**, 45.8 s. Not rerun (builder ran them): importer suites, digest-pin suites; no profile key changed. Probe file `.tmp/T-S2OVERLAP/rv2/` kept (small); other scratch removed.
**Not run:** GPU, real models, a spawned-process kill of a retired worker (needs real processes; existing teardown path), mutation tests (builder's 7 mutants taken as reported).

### Noticed, not done

- A retired worker's process may linger until the pass teardown kills it at the graceful cutoff (documented Limit); an abandoned prefetch producer remains retryable (builder's own note).

### Handoff (Review 2)

- **Current status:** Review 2 complete, **PASS**; no blocking findings.
- **What was already done:** fix delta traced end to end, parent fatal/resume path probed, delta tests green.
- **What the next agent must do:** PM: accept, then dev-GPU measurement of the overlap (speed and real-model byte equality are unmeasured).
- **What must not be repeated:** use short basetemp names on Windows; the probe needs `sys.path` entries `tests`, `tests/gpu_pass`, `tests/stages` outside the test tree.
