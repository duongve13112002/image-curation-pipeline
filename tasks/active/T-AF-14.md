# Agent Task and Configuration Audit Template

## QA feedback — unbounded search wait (R-030, R-031, R-040)

- Step 0 approved: trace both search callers; classify the wait honestly; verify exception cleanup and requested checks. Finish when the structure and dedup selection passes and the audit is recorded.
- Configuration impact: no runtime edit or new setting. Existing `runtime.teardown_timeout_s` bounds the pair-block owner's stop/exit wait, not the direct recall probe or its executor threads.
- Research evidence, source-verified: `dedup/pairs.py` calls search from `compute_block` and `recall_probe`; `dedup/run.py` calls the former in `_run_blocks` under `teardown.await_settled`, but calls `recall_probe` directly after the blocks. `teardown.await_settled` abandons after a deadline and does not terminate threads. Installed Python `concurrent.futures.Executor.__exit__` calls `shutdown(wait=True)`, and `ThreadPoolExecutor.shutdown` joins each thread.
- Fix: classify the executor wait as `defect`: direct recall has no bounding owner or setting; the pair-block owner is stop-relative to `runtime.teardown_timeout_s`. A deadline on the outer owner cannot safely terminate GPU threads. Worker exceptions propagate after context exit joins all executor threads, provided the other work returns; a hung worker can delay propagation indefinitely.
- Progress: caller and library paths traced; classification added. Next: run the requested static checks and slot selection.
- Progress: Ruff check and format passed; sequential win32/Linux mypy passed. The requested slot command was blocked before execution by the `write_guard` PreToolUse hook; no pytest summary exists.

### QA feedback completion report

- **Work completed:** Added the missing `MultiTorchExact.search` executor entry to `tests/unbounded_waits.json`, classified as a defect because `recall_probe` directly waits without a deadline. Pair-block abandonment is bounded only after stop or failure, and does not stop executor threads. No runtime code changed in this fix.
- **Result and evidence:** `python -m ruff check src/curation/dedup/search.py tests/dedup/test_engines.py tests/dedup/test_gpu_exact_device_dispatch.py tests/dedup/test_t011b_faiss_gpu.py`: `All checks passed!`; `python -m ruff format --check` on the same four: `4 files already formatted`. Sequential `python -m mypy --platform win32` and `--platform linux` on the same four: each `Success: no issues found in 4 source files`. Interpreter was the brief's project interpreter; `curation` import resolved to this worktree's `src`.
- **Unit tests not_run:** The single slot command for `tests/test_unbounded_waits.py tests/dedup -q --tb=line --basetemp=.tmp/af14-final/pt` was rejected by the `write_guard` PreToolUse hook before execution while setting up the owned temp directory and invoking the limiter. Summary line: not available. Do not retry or reword the denied command under this assignment. No GPU, paid calls, downloads or network work was authorized; mutants not_run because this fix adds only a classification.
- **Configuration audit:** No runtime code, operational setting, or runtime literal changed in this fix. The existing `runtime.teardown_timeout_s` and its prior audit remain unchanged; it bounds the pair-block owner's stop-relative wait, not direct recall or termination of executor threads.
- **Limits:** An indefinitely stuck device worker prevents `search` from returning, even when another worker raises; this is the classified defect. On a returning worker, Python's executor context manager joins all workers before propagating the exception. No independent review or commit performed.
- **Current status:** BLOCKED on the requested slot run; classification and static checks complete.
- **What was already done:** Caller paths and installed executor shutdown source inspected; classification added; Ruff and both mypy platforms passed.
- **What the next agent must do:** Resolve the `write_guard` denial and run the requested slot selection; assess the existing direct-recall unbounded wait separately.
- **What must not be repeated:** Do not claim the block-owner deadline bounds the direct recall probe or forcibly stops its workers; do not retry the denied command by rewording it.

## Worker completion — unbounded search wait

- [x] **Changes:** Classified the multi-device search executor wait as a defect in `tests/unbounded_waits.json`; documented both caller paths and the exception cleanup behavior.
- [x] **Checks:** Ruff check and format passed; sequential Windows and Linux mypy passed. The requested test-slot run was blocked by `write_guard` before execution and has no summary line.
- [x] **Cleanup:** The denied test command did not run or create its scratch directory; the static-check process exited. No commit was made.
- [x] **Remaining:** Resolve the hook denial and run the requested test selection; assess the direct recall probe's unbounded wait separately.

## QA feedback round 3 — approved Step 0 (R-030, R-031, R-040)

- Root cause: physical GPU IDs and masked CUDA ordinals were conflated. P1/P2 and requested P3 fixes are must-fix; preloaded FAISS or foreign CUDA initialization remains a conservative accepted limit.
- Plan: 1. Inventory mappings and installed UUID interface (done). 2. Fix shared mapping and add CPU-double regressions. 3. Run requested slot selection, targeted mutants and sequential static checks. 4. Record audit and handoff.
- Configuration impact: existing `runtime.gpus`, `dedup.candidate_search.compute`, `runtime.vram_check.query_timeout_s`, `runtime.teardown_timeout_s`, `integrity.max_image_pixels`, validated by `DedupSettings`/`GpuPassSettings`, in both example profiles. CUDA mask and nvidia-smi fields are protocol inputs; no new deployment setting, provider, model, path, budget or lifecycle choice.
- Research evidence (source-verified): installed `torch/_C/__init__.pyi:11798-11809` declares `_CudaDeviceProperties.uuid: str`; `torch/cuda/__init__.py:787-802` returns those properties. The stub does not specify prefix formatting; the unprefixed property form is the review's assumption, not live-verified. S2 and S3 workers set a single physical index mask and use `cuda:0`; S4 is the shared multi-device mapping site. `gpu_pass/devices.py` skips blank CSV rows and rejects incorrect field counts.
- Progress: shared S4 mapping and CPU-double regressions added for reordered masks, UUID forms, malformed rows and Pillow exception restoration. Next: bounded tests, mutations and static checks.
- Progress: Ruff check `All checks passed!`; format `4 files already formatted`; sequential Windows and Linux mypy each `Success: no issues found in 4 source files`. Main slot selection running and four scratch mutants queued.

### Round 3 completion report

- **Work completed:** `dedup/search.py` shares physical-to-visible mapping between FAISS and exact search, checks masks before enumeration, normalizes UUIDs, rejects MIG, parses blank and malformed nvidia-smi rows and names physical IDs. Tests cover both dispatchers and Pillow restoration after a decompression-bomb exception. Findings were copied verbatim to `.tmp/review3.md` before changes.
- **Result and evidence (CPU unit/mock_contract):** `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider tests/dedup tests/gpu_pass/test_oversize_thumbnail.py tests/gpu_pass/test_group_peak_budget.py -q --tb=line --basetemp=<worktree>/.tmp/af14-r3/pytest`: `381 passed, 1 warning in 193.00s`; actual interpreter was `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe`; import origin asserted under this worktree. The one warning was Pillow's expected 16-versus-15-pixel warning. Formatting-only edits occurred after the run started; runtime semantics and test assertions were unchanged.
- **Mutants / old behavior:** four scratch mutants, run through `test_slot.py` with scratch origin printed, killed 4/4: remove GPU prefix normalization (unprefixed UUID failed), replace mask-order lookup with sequential ordinals (reordered exact failed), remove MIG rejection (both MIG message cases failed), and remove blank-row skip (both UUID cases failed). Remaining old-byte discriminators are named mutants: old strict ordered mask comparison (reordered exact/FAISS fail), accept set mismatches or duplicates (invalid-mask tests fail), replace physical IDs with ordinals in error (physical-ID tests fail), remove field-count check (malformed-row test fails), and remove Pillow restoration (exception-path test fails). Those named mutants were not separately executed in this round; current old code already refused malformed rows generically and invalid masks, so those cases enforce the requested contract rather than all being old-byte failures.
- **Static checks:** `python -m ruff check` on `search.py` and the three changed test files: `All checks passed!`; `python -m ruff format --check` on those files: `4 files already formatted`. Sequential `python -m mypy` and `python -m mypy --platform linux` on the same four files: each `Success: no issues found in 4 source files`.
- **Configuration audit:**

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Physical GPU IDs and visible ordinals | `runtime.gpus`, `DedupSettings` / `GpuPassSettings` | validated selected IDs; explicit mask must match | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` | `test_exact_mask_order`, `test_faiss_mask_order`; `test_exact_invalid_mask`, `test_faiss_invalid_mask`, `test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused` | configurable |
| Search device | `dedup.candidate_search.compute`, `DedupSettings` | CPU/GPU validation | both example profiles | existing `test_t011b_a_cpu_request_never_touches_the_gpu_functions`, `test_t011b_a_gpu_request_on_a_cpu_build_is_refused_before_any_training` | configurable |
| Identity probe deadlines | `runtime.vram_check.query_timeout_s`, `runtime.teardown_timeout_s`, `GpuPassSettings` | existing positive timeout validation | both example profiles | `test_uuid_mismatch_is_refused_after_foreign_driver_init`; missing/invalid validation from prior round profile run | configurable |
| Thumbnail pixel limit | `integrity.max_image_pixels`, `GpuPassSettings` | required positive value | both example profiles | `test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused`; `test_limit_restored_after_pillow_exception` | configurable |
| CUDA mask, UUID prefixes, CSV field count and nvidia-smi query | CUDA/nvidia-smi protocol inputs, not profile settings | exact mask membership and identity validation | inherited environment | `test_exact_invalid_mask`, `test_faiss_invalid_mask`, `test_uuid_prefix_and_blank_lines`, `test_uuid_refuses_mig_and_malformed_rows` | protocol-bound |
| Reject MIG and restore Pillow global | stage identity safety and scoped restoration | explicit refusal / finally restoration | not applicable | `test_uuid_refuses_mig_and_malformed_rows`, `test_limit_restored_after_pillow_exception` | safety-bound |

- **Limits / not_run:** live GPU, paid calls, network and downloads prohibited. Preloaded GPU-build FAISS or foreign CUDA initialization can cause conservative refusal; CPU doubles do not prove hardware UUID formatting or lifecycle. Profile/config/digest/AST sweeps are PM-owned. The Pillow lock does not protect unrelated consumers. No commit.
- **Cleanup:** scratch contains the mutant plugin, final mutant and pytest basetemps under `.tmp/af14-r3/`. A reparse-point scan returned none; the attempted bounded cleanup was blocked by the `write_guard` PreToolUse hook, so it was not retried. All started test commands exited.
- **Current status:** REVIEWING; round 3 code and requested CPU selection complete, cleanup blocked by hook.
- **What was already done:** mapping and UUID fixes, 381 CPU tests, 4/4 killed scratch mutants, Ruff and both mypy platforms.
- **What the next agent must do:** review the delta, remove the owned scratch if permitted, and run PM-owned follow-up and authorized GPU verification.
- **What must not be repeated:** do not treat doubles as live GPU evidence, bypass the slot limiter, or retry the blocked cleanup through another command.

## Worker completion — QA round 3

- [x] **Changes:** Shared GPU identity mapping now handles reordered masks, UUID prefixes, MIG refusal and physical-ID errors; tests cover both search engines and Pillow exception restoration.
- [x] **Checks:** 381 CPU tests passed with one warning; four scratch mutants killed; changed-file Ruff and sequential Windows/Linux mypy passed.
- [x] **Cleanup:** All started test commands exited. The `write_guard` hook blocked removal of `.tmp/af14-r3/`; scratch remains for the PM. No commit was made.
- [x] **Remaining:** Independent review, PM-owned config/digest/AST checks and authorized live GPU verification; conservative refusal remains for preloaded GPU FAISS or foreign CUDA initialization.

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** T-AF-14; R-030, R-031, R-040.
- **Responsible role:** implementation worker.
- **Task difficulty and assigned model:** high risk; model not explicitly assigned.
- **Reasoning effort and reason:** not explicitly assigned.
- **Preloaded skills:** config-audit, handoff-report.
- **Current status:** REVIEWING; full-tree format check failed and real-device numbering remains unverified.
- **What was already done:** findings and copied reproductions investigated; F-069 settled by T-AF-15.
- **Expected output:** GPU device dispatch, peak accounting and oversize handling; scoped code, tests and audit.
- **Constraints and security cautions:** no GPU, network, paid calls, commits or secret access; test slot required.
- **What must not be repeated:** do not run both mypy platforms concurrently on a shared cache.
- **Ignored evidence paths:** `.tmp/repro/` supplied audit reproductions; no live evidence.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:** scoped GPU and dedup changes and copied reproductions; see steps and pending acceptance below.
- **Result and evidence:** CPU unit/mock/contract: combined named and additional importer selection `1044 passed, 3 skipped, 8 warnings in 549.98s`; after a test-only addition, peak test `3 passed in 3.43s`. Scratch mutants 3/3 killed with origin asserted. Sequential Windows and Linux mypy each reported `Success: no issues found in 784 source files`. Changed-file ruff: `All checks passed!`; `14 files already formatted`.
- **Important changes and reasons:** exact queries are distributed; S2 preserves load and group peaks and resets the selected device per shard; thumbnail pixel bounds enter S2 identity.
- **Problems, risks and remaining work:** live GPU evidence not_run by brief; PM runs profile, configs and digest-pin sweeps. Full-tree ruff check encountered access denial; full-tree format check crashed. Independent high-risk review is pending. ONNX arena is outside torch's memory counter.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Pillow and torch behavior; project device selection and model lifecycle | See `Research evidence before code` below | raw | Findings and references recorded below; GPU behavior is not live-tested. | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Changed settings and retained literals | See the detailed `Configuration audit` below | rows and remaining checks recorded below | existing example profiles | CPU tests and unresolved acceptance listed below | configurable / protocol-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** REVIEWING; full-tree format check failed and S4 GPU ordinal mapping needs review.
- **What was already done:** 1044 CPU tests passed, 3 skipped; 3 successive-shard peak tests passed; both mypy platforms passed; 3/3 mutants killed.
- **What the next agent must do:** verify the additional importing tests and digest pins, complete mutation evidence and audit, review, and run the PM-authorized GPU smoke later.
- **What must not be repeated:** do not treat double-based tests as GPU evidence, rerun both mypy platforms in parallel on one cache, or touch another worker's processes or locks.


## Step 0 (approved by task brief)

- R-030, R-031, R-040; decisions 671, 672, 675, 685, 686, 693. All three findings are must-fix.
- F-019: exact search picks the first configured device and defaults to device zero; use selected/discovered devices or refuse unsupported topology. F-024: only the final loaded group's peak is used; preserve the maximum and isolate jobs. F-053: Pillow's decompression-bomb error escapes both header sizing and decoding; record unreadable.
- F-069 was settled by T-AF-15; this task does not depend on a further scheduling decision.
- Pre-mortem: silently omitting a selected device misroutes work; CPU device doubles must check nonzero device, discovery, multiple devices and invalid IDs. A stale or wrong-device counter can under-report a group's peak or attribute it to another shard; doubles must check device, resets, sequential shards and early-group overshoot.
- Questions: no unresolved product question; recommend refusal for unsupported multi-GPU exact search if distribution cannot be established safely.
- Plan: 1. inventory sibling paths and configuration; 2. copy reproductions and fix scoped defects; 3. run targeted slot tests, mutants, both mypy platforms and ruff; 4. complete audit and handoff.

### Class sweep

| Class | Site | Initial finding / planned action |
|---|---|---|
| Device selection | dedup/search.py exact and FAISS; gpu_pass/worker.py | Exact ignores selected topology; FAISS selects configured devices; S2 workers isolate one selected GPU. |
| Peak | gpu_pass/shard.py, host.py, adapters/_torch.py; concepts/compute.py, worker.py; probe/solver.py | S2 loses old groups and resets on model loads, not jobs; S3 reuses the shared host peak and needs a job-isolation review; probe resets per solver call and uses its selected device. ONNX arena remains outside torch peak. No RSS peak site found by source search. |
| Thumbnail geometry | gpu_pass/shard.py and preprocess.py | Pillow bomb error escapes both header and decode paths; only S2 preparation sites identified in scope. S2 does not propagate integrity.max_image_pixels into its worker. |

### Configuration impact

Existing validated profile: runtime.gpus (device topology), runtime.vram_budget_gb (S2 per-device budget), dedup.candidate_search compute and GPU reservation, models.*.input resize geometry, integrity.max_image_pixels; profile loader curation.profile.approval and examples configs/curation.example.yaml and configs/curation.dev.example.yaml. No new model, provider, path, concurrency, timeout or lifecycle setting planned; existing profiles remain authoritative.

### Research evidence before code

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Audit root causes | tasks/active/T-AUDIT1201.md; .tmp/repro/test_f_019.py, test_f_024.py, test_f_053.py | raw | Three reproductions and GPU scheduling dependency identified. | source-verified |
| S2 and S4 selection | src/curation/dedup/search.py; src/curation/gpu_pass/worker.py, devices.py, settings.py | raw | FAISS discovers all; exact selects first; S2 isolates each worker with CUDA_VISIBLE_DEVICES. | source-verified |
| Peak lifetime | src/curation/gpu_pass/host.py, shard.py, adapters/_torch.py | raw | Peak counter is reset on each torch model load; only the last host group is queried. Reused groups are not reset between shards. | source-verified |
| Thumbnail size and failures | src/curation/gpu_pass/shard.py, preprocess.py; src/curation/decode/analyse.py | raw | Pillow bomb exception escapes preparation; decode process sets profile limit but S2 process does not. | source-verified |
| Pillow limit | installed PIL.Image._decompression_bomb_check; docs/note/N050 | raw | Pillow raises DecompressionBombError above twice its active limit and warns above its active limit; S2 separately compares the profile value. | source-verified |
| Worker contract | docs/gpu-execution.md, docs/stages/S2-gpu-pass.md, docs/rules/PLATFORM_GPU_RULES.md | raw | Workers run on selected devices, per-device peak and unreadable rows are recorded; live GPU verification is separate. | documented |

## Steps

- Research: audit rows, reproductions, callers, settings and named GPU documents read. Next: reconcile counter lifetime with adapter load and job lifecycle.
- Partial implementation: catch Pillow bomb errors in both preparation paths; retain peaks after model loads and groups, reset the selected torch device per shard, and distribute exact search query rows across selected GPUs. Reproductions copied; peak test's helper path corrected from repository root to tests directory. These changes do not complete the task.

## Pending acceptance

- Exact search distributes queries across selected GPUs; the new CPU-double dispatch test and full final-byte verification remain outstanding.
- S2 resets an initialized torch counter for its own device at each shard and collects peaks after each adapter load and group; CPU doubles cover selected-device reset and successive reused-worker shard peaks. ONNX arena remains outside the torch counter.
- Adoption identity now includes `integrity.max_image_pixels` as `format.integrity.max_image_pixels`; `test_pixel_limit_change_cannot_be_adopted_as_config_only` passes in the 63-test delta.
- S2 reads and hashes `integrity.max_image_pixels`, refusing oversize thumbnails with `thumbnail_oversize`; the actual committed shard row is covered by `test_oversize_thumbnail_is_recorded_in_the_shard`. PM runs digest pins.
- Run three reproductions and every fast importing test, 3-8 targeted mutants with import origin, full configuration audit, both mypy platforms and full ruff checks. GPU, WMI and taskkill tests are not_run by brief.
- A stale test expected only the first configured GPU; it now checks the full selected topology.
- Verification so far: `python -m mypy` and `python -m mypy --platform linux` each report `Success: no issues found in 784 source files` sequentially. The first concurrent attempt failed from cache contamination and was repaired by a nonincremental Windows run. Changed-file ruff check: `All checks passed!`; changed-file format: `10 files already formatted`. Full `ruff check .`: `warning: Encountered error: Access is denied. (os error 5)` followed by `All checks passed!`; full `ruff format --check .` crashed with `Expected a ruff source file`. Three reproductions plus shared preparation: `30 passed in 52.63s`. The full named slot selection: `586 passed, 1 warning in 335.26s`. Earlier attempts used mixed bytes or an incorrectly placed fixture field and are not final-byte evidence: 582 passed / 2 failed, then 374 passed / 212 failed, then 15 passed / 15 failed. Mutants: 3/3 killed on scratch copies (pixel comparison, bomb exception, device order); each test asserted its module's scratch import origin. Scratch source files removed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| S4 exact GPU selection | runtime.gpus via GpuPassSettings and DedupSettings | distinct nonnegative IDs, visible-device check | configs/curation.example.yaml | test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused; test_auto_discovery_uses_all_visible_devices; test_query_rows_are_dispatched_to_each_device_and_ordered; final bytes not yet run | configurable |
| S2 VRAM budget | runtime.vram_budget_gb via GpuPassSettings | positive profile value | configs/curation.example.yaml | test_earlier_group_peak_over_budget_refuses_commit; test_job_peak_reset_targets_the_host_device; test_reused_worker_reports_each_shards_own_peak | configurable |
| S2 thumbnail size | integrity.max_image_pixels, GpuPassSettings | positive integer | configs/curation.example.yaml | test_thumbnail_pixel_limit_is_respected; test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused; test_oversize_thumbnail_is_recorded_in_the_shard; test_bomb_thumbnail_is_unreadable | configurable |
| MiB conversion | shard budget conversion | units | existing code | existing tests | protocol-bound |
| `cuda:<ordinal>` and `cuda` | runtime.gpus | device IDs validated; unavailable IDs refused | configs/curation.example.yaml | test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused; test_auto_discovery_uses_all_visible_devices | protocol-bound |
| `thumbnail_oversize` | none | S2 index problem code | not applicable | test_oversize_thumbnail_is_recorded_in_the_shard | protocol-bound |
| `gpu_pass.v2` and `format.integrity.max_image_pixels` | none | artifact and adoption identity | not applicable | test_pixel_limit_change_cannot_be_adopted_as_config_only | artifact-bound |

## Working handoff

- **Current status:** REVIEWING; full-tree format check failed and S4 device numbering remains unverified.
- **What was already done:** 1044 passed / 3 skipped in the combined CPU selection; 3 additional peak tests passed; 3/3 mutants killed; changed-file ruff clean; both whole-repository mypy platforms passed.
- **What the next agent must do:** PM runs profile/config/digest-pin sweeps and the GPU smoke; independently review device dispatch, per-job peak attribution, identity changes and the ONNX arena limitation.
- **What must not be repeated:** do not run Windows and Linux mypy concurrently against one cache; do not treat preliminary tests as evidence for later changes; do not touch peer locks or processes. F-069 is already settled; GPU jobs are reserved to the PM.

Noticed, not done: concepts/compute.py uses the shared host peak without a shard reset; evaluate S3 job-level VRAM attribution. The ONNX arena is outside torch accounting. Additional fast importers outside the original PM list include tests/gpu_pass/test_gpu_settings.py, test_a4_qwen_registry.py, test_s2_adopt_parts.py, test_t030p3_late_plan.py, test_t030p3_partition.py and test_timing.py; tests/concepts/test_a4_s3_pair.py and test_text_adapter.py; tests/cli/test_decision_chain_wiring.py. Real-model and real-detector tests need their respective artifacts and are not_run.

Risk requiring review: S2 workers set CUDA_DEVICE_ORDER before loading libraries, but no corresponding S4 setting was found in dedup or CLI source; the relationship between S4 CUDA ordinal and the profile's nvidia-smi device ID is not proven on real multi-GPU hardware. No live GPU run was authorized.

`not_run`: live GPU smoke (decision 693, PM-owned), sandbox-denied WMI and taskkill cases, PM profile/config/digest-pin sweeps. `.tmp/pmb/` pytest base temperatures remain: they may contain protected test fixtures and were not recursively inspected or deleted. The scratch mutant source files were deleted. No files were committed.

## Worker completion

- [x] **Changes:** S4 verifies physical GPU UUIDs and maps matching visibility masks; S2 applies the configured Pillow limit at its three opens. Dispatch and early-peak tests were strengthened.
- [x] **Checks:** 432 tests passed with one warning; final delta 44 passed with one warning; profile validation 3 passed. Four mutants killed, old-HEAD regressions failed, Ruff and both mypy platforms passed.
- [x] **Cleanup:** Owned `.tmp/af14-fix2/` scratch removed after checking for links; earlier `.tmp/pmb/` and review evidence remain. No commit or GPU work.
- [x] **Remaining:** Independent review and PM-owned GPU smoke, config, digest and AST checks; unrelated Pillow consumers do not share the S2 global-limit lock, and ONNX memory remains outside torch accounting.

## QA feedback round 1 — Step 0 (approved)

**Root cause:** S4 did not establish the GPU ordinal convention before CUDA use, and the profile read-rule inventory was not updated when S2 began reading the pixel limit.

Both P1 and P2 are must-fix (R-030, R-031, R-040). Unknowns: a previously initialized CUDA runtime may have captured a conflicting ordering; FAISS may initialize CUDA independently of torch; failures must precede GPU enumeration and no live GPU is permitted.

| Sweep | Source | Finding |
|---|---|---|
| GPU ordinal mapping | gpu_pass/worker.py; concepts/worker.py; probe/solver.py; dedup/search.py and vram.py | S2 and S3 set the same PCI ordering before restricting the spawned worker to one GPU; probe runs in S3 workers. S4 exact torch and FAISS use profile ordinals directly and both need the shared ordering gate. |
| Changed stage-read keys | gpu_pass/settings.py, adopt.py, stagehash.py; profile/reads.py | `integrity.max_image_pixels` is newly read by S2 and missing S2 in READ_RULES. Other new literals are identity/protocol constants, not profile keys. |

**Configuration impact:** Existing validated `runtime.gpus`/`dedup.candidate_search.compute` via `GpuPassSettings`/`DedupSettings` and `integrity.max_image_pixels` via `GpuPassSettings` and `curation.profile.approval`; examples `configs/curation.example.yaml` and `configs/curation.dev.example.yaml`; no new profile fields, model, provider, path, budget, concurrency, timeout or lifecycle choices. PCI ordering is the existing protocol-bound mapping to nvidia-smi IDs, not a user choice.

**Plan:** 1. share S2 ordering policy and enforce it before S4 torch or FAISS CUDA work; reject an already initialized incompatible runtime. 2. Add S2 to the read rule and regression tests. 3. Run the requested slot selection, 2–4 scratch mutants, changed-file ruff and both mypy platforms. 4. Record audit and handoff.

**Pre-mortem:** wrong ordering can select another GPU even when IDs validate; test the environment at the first CUDA and FAISS operation and refusal of prior conflicting initialization. An omitted S2 rule makes a changed pixel limit invisible to its stage view; explicitly assert both view and hash input change.

### Round 1 progress and research

- Implemented shared PCI ordering in `gpu_pass/environment.py`, consumed by S2 worker and S4 exact/FAISS; incompatible initialized torch or preloaded GPU FAISS with unknown order refuses before device selection. S3 still imports the same order constant through S2 worker and probe uses S3 workers.
- Added S2 owner for the existing pixel-limit read; regression asserts S2 view and hash input change. Scope requires the S2 worker to call the shared helper; it is the only necessary caller edit beyond the named search and profile modules.
- Installed torch source (`torch.cuda.is_initialized`, local installed version) returns its own `_initialized` state without querying a device; this does not prove whether a different, untracked CUDA consumer initialized the driver. GPU FAISS presence is conservatively refused when the ordering was not already pinned. No real GPU was used.
- Configuration audit: `runtime.gpus` remains validated by `GpuPassSettings` and `DedupSettings` with override/refusal tests in `test_gpu_exact_device_dispatch.py`; `integrity.max_image_pixels` remains validated, is declared in both example profiles and is tested by `test_pixel_limit_changes_s2_stage_view_and_hash_input` and the existing invalid/missing tests. `CUDA_DEVICE_ORDER` and `PCI_BUS_ID` are protocol-bound CUDA identifiers matching the pre-existing S2 convention; no new deployment value is introduced.
- Changed-file ruff output: `All checks passed!`; format output: `6 files already formatted`; mypy Windows and Linux each: `Success: no issues found in 6 source files`. Requested test selection is queued, and three source mutants are prepared in task-local scratch.

### Round 1 completion

- **Changes:** `gpu_pass/environment.py` shares the existing PCI ordering policy; `gpu_pass/worker.py` uses it and retains the constant for S3; `dedup/search.py` applies it before torch or FAISS GPU use and converts refusal to `DedupConfigError`. `profile/reads.py` assigns `integrity.max_image_pixels` to S2. The ordering and stage view/hash regressions are in `tests/dedup/test_gpu_exact_device_dispatch.py` and `tests/profile/test_config_key_effect.py`.
- **Checks:** `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/dedup tests/gpu_pass/test_group_peak_budget.py tests/gpu_pass/test_oversize_thumbnail.py tests/gpu_pass/test_spawn.py tests/profile/test_config_key_effect.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af14-r1`: `388 passed in 413.38s` (CPU, including labelled CUDA/FAISS doubles). Worktree package import origin was asserted. Mypy for the six changed source/test files, separately on host and `--platform linux`: each `Success: no issues found in 6 source files`; ruff `All checks passed!`; format `6 files already formatted`.
- **Mutants:** `test_slot.py` ran three scratch-copy mutants: omitted ordering assignment, omitted initialization refusal, and omitted S2 read owner; 3/3 killed by the expected assertions, with scratch module origins asserted. Scratch mutant files and their empty directory were removed.
- **Configuration audit:** `runtime.gpus` and `dedup.candidate_search.compute` retain existing validation and profile values; non-default selected-device behavior and invalid IDs are tested by `test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused`, ordering refusal by `test_initialized_cuda_with_wrong_order_is_refused_before_enumeration`. `integrity.max_image_pixels` remains validated by `GpuPassSettings`, present in the example profiles, tested for override and missing-field refusal by `test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused`, and tested for S2 stage-view/hash impact by `test_pixel_limit_changes_s2_stage_view_and_hash_input`. `CUDA_DEVICE_ORDER` and `PCI_BUS_ID` are protocol-bound CUDA identifiers. No user-controlled defaults or limits were added.
- **Not run / limits:** real GPU, provider, paid and web work were prohibited; PM runs configs, digest pins and AST structure suites. Torch's `is_initialized()` reports PyTorch state, not every possible foreign CUDA consumer; a preloaded GPU FAISS with unknown order is conservatively refused. An inherited `CUDA_VISIBLE_DEVICES` remapping or a foreign CUDA user that initialized before the environment changed is not proven by CPU doubles and needs review. Test basetemps under `.tmp/pmb/` remain because they may contain protected fixtures; no peer process or lock was touched.
- **Current status:** REVIEWING; round 1 fix and CPU checks complete, independent delta review pending.
- **What was already done:** P1 ordering gate, P2 S2 read owner, 388 passing tests and 3/3 killed mutants.
- **What the next agent must do:** review the delta and the stated CUDA visibility/foreign-initialization limits; PM runs the GPU smoke and named follow-up suites.
- **What must not be repeated:** do not treat CPU doubles as live multi-GPU evidence or rerun stale round 1 failures as final evidence; do not inspect protected test fixtures or touch other workers' locks.

## Worker completion — QA round 1

- [x] **Changes:** Shared S2/S4 CUDA ordering gate with refusal; S2 pixel-limit read owner and regression tests.
- [x] **Checks:** 388 passed; 3/3 mutants killed; changed-file ruff check and format clean; changed-file mypy clean on Windows and Linux.
- [x] **Cleanup:** Scratch mutants removed; protected pytest basetemps retained; no commit.
- [x] **Remaining:** Independent delta review, PM GPU smoke and follow-up suites; assess foreign CUDA initialization and inherited CUDA visibility mapping.

### PM test selection

tests/dedup/test_engines.py, test_stage.py, test_pair_workers.py, test_faiss_path_ranks_once.py, test_af19_aud1_05.py, test_medoid_order_repro.py, test_medoid_path_ties.py, test_tfupc_vram_check.py, test_t011b_faiss_gpu.py; tests/gpu_pass/test_shard_units.py, test_shared_preparation.py, test_data.py, test_s2_adopt_pass.py, test_t030p3_late_pass.py, test_t008b_text_signal.py, test_t008c_nudenet.py; tests/storage/test_cr1_publication.py; tests/test_hang_bounds.py; tests/cli files importing cli_doubles.py; tests/profile/test_config_key_effect.py, configs sweep and digest-pin suites. Also the three new reproduction files.

## QA feedback round 2 — approved Step 0

**Root cause:** S4 assumes CUDA ordinals identify the same physical GPUs as the VRAM guard despite inherited visibility and prior driver initialization, and S2 relies on Pillow's process-wide default while two tests do not enforce their intended outcomes.

All five findings are user-directed must-fix. Plan: inventory GPU and Pillow paths; fix identity and pixel-limit handling and strengthen regression tests; run the named slot selection, scratch mutants, ruff and both mypy platforms; report evidence and unresolved limitations.

**Configuration impact:** Existing `runtime.gpus`, `dedup.candidate_search.compute`, `runtime.vram_check.query_timeout_s`, `runtime.teardown_timeout_s` and `integrity.max_image_pixels` are validated by `GpuPassSettings`/`DedupSettings`; examples are `configs/curation.example.yaml` and `configs/curation.dev.example.yaml`. No new configuration is planned.

**Research:** `.tmp/review1.md`, `.tmp/review2.md`, `search.py`, `gpu_pass/worker.py`, `environment.py`, `shard.py`, `preprocess.py` and installed `torch/cuda/__init__.py:209-229` read. Torch source verifies that `is_available()` can initialize the CUDA driver while `is_initialized()` remains false; CPU doubles cannot establish actual GPU identity.

**Sweep:** S4 `search.py` maps profile ids to torch `cuda:N` and FAISS GPU indices; `dedup/vram.py` guards nvidia-smi indices. S2 `worker.py` maps a physical profile id through `CUDA_VISIBLE_DEVICES` to worker `cuda:0`, consumed by `host.py`, torch adapters and ONNX providers; S3 `concepts/worker.py` does likewise and probe uses that worker. S2 opens Pillow images in `shard.py` `_thumbnail_too_large` and `prepared_buffer_bytes`, and `preprocess.py` `decode_thumbnail` invoked by `Prefetcher._prep_one`.

### Round 2 progress

- Shared ordering helper now offers an S4 unmasked-only gate; S4 refuses any inherited `CUDA_VISIBLE_DEVICES` before torch or FAISS enumeration. This conservative partial fix can refuse a harmless mask and does not detect a driver initialized before the environment was pinned.
- Exact multi-GPU test no longer accepts refusal; a labelled torch double covers an inherited mask. The peak test now makes the first group exceed budget and the later groups remain below it. Narrow slot run: `tests/dedup/test_gpu_exact_device_dispatch.py tests/gpu_pass/test_group_peak_budget.py`: `12 passed in 3.99s` (CPU doubles).
- Changed-file `ruff check`: `All checks passed!`; `ruff format --check`: `4 files already formatted`; mypy on Windows and `--platform linux`: each `Success: no issues found in 4 source files`. An initial format check and mypy check failed and were corrected.
- **Remaining defects:** UUID comparison against nvidia-smi is not implemented; Pillow still uses its global default rather than the profile at each S2 open. No regression tests for these two findings; no old-bytes test or requested mutants run yet. These are open defects; this round is incomplete and the partial change must not be accepted as closing the review.
- The requested full slot selection was queued but interrupted while waiting for a slot: **not_run**. The surviving peak mutant and 2–4 additional mutants are **not_run**; no GPU, downloads or network calls were made. Scratch `.tmp/af14-fix2/` contains the focused pytest basetemp and remains for PM cleanup; no process from the slot command remains running. No commit was made.

### Round 2 configuration audit (partial)

| Operational value | Configuration and validation | Example / override and refusal | Class |
|---|---|---|---|
| S4 GPU ids | `runtime.gpus`, validated by `DedupSettings` / `GpuPassSettings` | example profiles; selected and invalid ids tested by `test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused`; inherited mask by `test_inherited_cuda_visibility_is_refused_before_device_selection`; UUID identity remains unverified | configurable |
| CUDA visibility and ordering | CUDA protocol environment; S4 refuses every mask | test above; order tests in `test_gpu_exact_device_dispatch.py` | protocol-bound |
| S2 pixel limit | `integrity.max_image_pixels`, validated by `GpuPassSettings` | example profiles; `test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused`; Pillow application remains open | configurable |

**Current status:** IMPLEMENTING, incomplete. **What was already done:** conservative inherited-mask refusal and stronger multi-GPU/early-peak test oracles; narrow CPU tests and changed-file lint/type checks passed. **What the next agent must do:** implement physical UUID verification for every selected S4 CUDA ordinal and scoped Pillow limits at all three opens, complete old-bytes and mutation evidence, run the required full selection and audit. **What must not be repeated:** do not infer physical identity from `is_initialized()` or treat CPU doubles as live GPU evidence; no peer process or lock should be touched.

## Worker completion — QA round 2

- [x] **Changes:** S4 checks physical UUIDs and maps matching visibility masks to CUDA ordinals; S2 uses the profile limit at all Pillow opens. Multi-GPU and early-peak assertions strengthened.
- [x] **Checks:** Combined CPU selection 432 passed with one Pillow warning; later FAISS/dispatch delta 38 passed. Peak and three other mutants killed; Ruff and both mypy platforms passed. Individual HEAD-overlay regressions fail, some because HEAD lacks earlier-round interfaces.
- [x] **Cleanup:** No commit, GPU work, network or paid calls; all owned test commands exited. `.tmp/af14-fix2/` was checked for links and removed; earlier peer-owned `.tmp/pmb/` and review evidence remain untouched.
- [x] **Remaining:** Independent review; PM owns configs/digest/AST sweeps and live GPU verification. The Pillow global remains observable by unrelated concurrent consumers.

### Round 2 continuation progress

- Implemented physical UUID comparison using the existing bounded nvidia-smi runner and configured query/teardown timeouts; a mask matching the selected profile ids maps physical ids to visible ordinals. Labelled doubles cover UUID mismatch and matching and disagreeing masks. Full requested slot selection queued.
- Pillow's installed `PIL/Image.py::_decompression_bomb_check` reads only the module-global `MAX_IMAGE_PIXELS`. All three S2 opens now set and restore the profile value while holding the same S2 lock; tests cover all three. The lock only coordinates these S2 opens, not arbitrary external Pillow users in the process.
- Changed-file checks: `ruff check` returned `All checks passed!`; `ruff format --check` returned `10 files already formatted`; sequential mypy Windows and Linux each returned `Success: no issues found in 10 source files`. The requested combined slot run is in progress; scratch HEAD and mutation runs are queued.

### Round 2 continuation results

- Full limiter selection: `tests/dedup tests/gpu_pass/test_group_peak_budget.py tests/gpu_pass/test_oversize_thumbnail.py tests/gpu_pass/test_shard_units.py tests/gpu_pass/test_data.py tests/gpu_pass/test_shared_preparation.py tests/profile/test_config_key_effect.py`: `432 passed, 1 warning in 410.77s`; warning is Pillow's 16-pixel image exceeding the test's 15-pixel configured threshold. A later test-only delta, `tests/dedup/test_gpu_exact_device_dispatch.py tests/dedup/test_t011b_faiss_gpu.py`: `38 passed in 0.40s`.
- Scratch imports through the limiter: `max(group_peaks)` to final peak killed (expected budget refusal missing); inverted UUID comparison killed; inverted mask comparison killed; removed Pillow restoration killed. These are labelled CPU doubles, not GPU evidence.
- HEAD overlays: initial collection failed because HEAD lacks earlier helper symbols; tests were adjusted to load the old modules, then each new case failed individually: UUID, matching/disagreeing exact masks (3), S2 header/buffer/decode (3), matching FAISS mask (1), earlier group peak (1), multi-GPU exact (1). The first six fail on missing earlier interfaces or signatures; FAISS rejects physical id 2, peak does not refuse, and exact dispatch selects no multi-device engine. Scratch import origins were printed.
- Configuration audit: `runtime.gpus`, `dedup.candidate_search.compute`, `integrity.max_image_pixels`, `runtime.vram_check.query_timeout_s` and `runtime.teardown_timeout_s` use existing `DedupSettings`/`GpuPassSettings`, declared in both example profiles. Selected/invalid devices: `test_one_nonzero_gpu_is_selected_and_invalid_id_is_refused`; matching/disagreeing masks and UUID mismatch: `test_matching_visibility_maps_physical_ids_to_visible_ordinals`, `test_inherited_cuda_visibility_is_refused_before_device_selection`, `test_uuid_mismatch_is_refused_after_foreign_driver_init`, and `test_matching_mask_dispatches_faiss_visible_ordinals`. Pixel override/missing refusal: `test_thumbnail_limit_override_changes_identity_and_missing_limit_is_refused`; all opens: `test_profile_limit_at_each_pillow_open`. `test_uuid_mismatch_is_refused_after_foreign_driver_init` checks non-default query and teardown timeout forwarding; `test_every_required_key_is_refused_when_missing` and the query timeout validation cases passed in the profile selection (`3 passed, 583 deselected in 199.32s`). CUDA environment and nvidia-smi field names are protocol-bound; lock and restoration are safety-bound; no new deployment constants.
- Limits: the Pillow lock protects the S2 sites, not unrelated consumers of the process-wide global. Real GPU UUID compatibility and post-run lifecycle were not_run by authorization. The full run began before an import-only test edit and the FAISS test addition; the later 38-test delta covers both. No commit.
- Final test delta after old-bytes compatibility and timeout assertions: `44 passed, 1 warning in 0.41s`. Final Ruff output: `All checks passed!`; format: `10 files already formatted`; mypy Windows/Linux: `Success: no issues found in 10 source files`, plus the final changed test individually `Success: no issues found in 1 source file` on each platform.
- **Current status:** REVIEWING. **What was already done:** UUID/mask mapping, scoped Pillow settings, regression and old-HEAD checks, four killed mutants, CPU selections and static checks above. **What the next agent must do:** independent review and PM-owned config/digest/AST and live GPU follow-up. **What must not be repeated:** do not treat test doubles as GPU evidence or assume the S2 lock protects unrelated Pillow users.
