# Agent Task and Configuration Audit Template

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

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**


## Step 0 (approved)

R-030, R-031, R-005, R-037; decisions 672, 675, 678. The audit estimates seven hours, exceeding the target turn: prioritize PF-007, then PF-015 and PF-016, then PF-004 and PF-021. All five are must-fix in the brief; the separate corpus memory architecture claim is outside scope.

Root causes: PF-007 packs two int64 node IDs via a multiplication that overflows; PF-015 budgets index bytes without FAISS scratch; PF-016 starts a native callback thread per answer; PF-004 performs JSON serialization for each projected value; PF-021 repeatedly casts the same grayscale array. Questions: none pending; reproduction PF-015 predates the existing GPU identity and reservation settings and needs an accurate fixture.

Plan: 1. Inventory siblings and installed APIs; fix overflow preserving pair ordering and channel flags. 2. Address GPU admission and bounded callback delivery without breaking lifecycle. 3. Optimize projection and spatial conversion with equality evidence. 4. Run copied reproductions, branch and operation-count tests, scratch mutants, static checks and one slotted importer suite; record audit and handoff.

Pre-mortem: changing pair ordering or flag aggregation changes clusters; prove equality and sparse large IDs. Budget estimates may omit FAISS allocations; verify installed interface and account for scratch before data loads. Blocking callbacks may strand shutdown; exercise cancellation and teardown. Digest format changes invalidate cached artifacts; preserve encoding or bump identity. Grayscale reuse must preserve integer arithmetic and tiny-image cases.

### Class sweep before runtime changes

| Class | Sites inspected / planned disposition |
|---|---|
| Packed pair overflow | dedup/pairs.py multiplication; inspect other dedup/decode arithmetic and pair keys; replace unsafe packed representation. |
| Per-item thread/process | decode/pool.py _Answer; pool manager, worker parent watcher, generation lifecycle; dedup/search.py MultiTorchExact and dedup/run.py worker pools require lifecycle review. |
| Repeated serialization | decode/digest.py _put loop; inspect sibling JSON and hash loops. |
| Repeated allocation | decode/features.py spatial kernels; inspect other astype and array creation sites for equivalent repeated per-item casts. |
| Admission before load | dedup/search.py FAISS GPU planning; inspect remaining decode/dedup allocation and admission call sites. |

### Configuration impact

Existing validated decode workers and teardown timeouts, dedup block rows, FAISS index settings, GPU selection and VRAM reservation remain applicable. Schema: curation.profile.approval and dedup/settings.py; existing example profiles. No new model, provider, path, inference choice or timeout is anticipated. GPU scratch must be accounted within existing configured reservation or a validated new key with examples and override/refusal tests. Pair representation and any digest/stage version are artifact-bound; integer widths are protocol-bound. Complete a row-by-row audit and tests after implementation.

### Research evidence before runtime edit

| Question | Source | Finding | Class |
|---|---|---|---|
| Pair caller and current encoding | src/curation/dedup/pairs.py and run.py | compute_block deduplicates candidate channels via int64 a*n+b and run stores the result | source-verified |
| Stage identity | src/curation/dedup/stagehash.py | dedup.v2 enters stage hashes | source-verified |
| Existing decode lifecycle | tasks/active/T-AF-13.md and decode/pool.py | lifecycle and callback isolation must survive changes | source-verified |
| Search lifecycle | tasks/active/T-AF-14.md and dedup/search.py | multi-device executor has an existing documented unbounded-wait limit | source-verified |
| Audit and reproductions | tasks/active/T-AUDIT1201.md and .tmp/repro/ | five findings and requested reproduction scenarios | source-verified |
| Installed libraries | project interpreter | NumPy 2.4.6, FAISS 1.16.0; specific APIs still to verify before use | experiment |
| T-AF-19 | tasks/active/T-AF-19.md | project task file inspected; it concerns another subsystem in this checkout | source-verified |

## Steps

- [x] Research initiated, scope and approved Step 0 recorded.
- [ ] Complete class sweep, implement and verify in priority order.

- Progress: the overflow sweep also found the same packing in `dedup/mih.py:_batch` and `dedup/run.py` pair aggregation; both are must-fix for R-037. NumPy 2.4.6 `unique(axis=0, return_inverse=True)` documents lexicographic row sorting and inverse reconstruction; use two int64 columns and preserve channel reduction. Next fix all three sites and bump the dedup identity.

- Progress: replaced all three packed keys with two-column int64 keys; advanced `dedup.v2` to `dedup.v3`; copied PF-007 reproduction and corrected its test double (unusable descriptors and uint8 byte-shaped hashes). Large sparse IDs and cross-shard flags pass. Next: PF-015, PF-016, PF-004, PF-021 and final combined checks.
- Progress: slotted PF-007/hash/stage selection `38 passed in 45.05s` before final test-only additions; final sparse selection `3 passed in 0.28s` before a type-annotation-only edit. Three scratch mutants killed. Ruff and both platform mypy checks passed on final files.

## Partial completion report

- **Work completed:** PF-007: `dedup/pairs.py`, `dedup/mih.py` and `dedup/run.py` now deduplicate lexicographically ordered pairs without arithmetic packing; `dedup/stagehash.py` bumps the stage identity to `dedup.v3`. `tests/dedup/test_large_pair_identity.py` tests sparse four-billion-node inputs and channel-flag aggregation.
- **Results and evidence:** Unit: project interpreter and slot runner, `tests/dedup/test_large_pair_identity.py tests/dedup/test_mih.py tests/dedup/test_stage.py -q`: `38 passed in 45.05s`; subsequently `tests/dedup/test_large_pair_identity.py -q`: `3 passed in 0.28s`. The final edit only annotated a test double. Scratch mutation: project interpreter through `tools/agent-workflow/test_slot.py -- <project interpreter> -B .tmp/af25-mut/driver.py`: pairs, mih, run killed (3/3). Ruff check: `All checks passed!`; Ruff format: `5 files already formatted`; mypy `--platform win32` then `--platform linux`: each `Success: no issues found in 5 source files`.
- **Research:** installed NumPy 2.4.6 `unique` docstring specifies `axis=0` row uniqueness, lexicographic order, and inverse indices (documented); installed FAISS 1.16.0 `index_cpu_to_gpus_list` source constructs `StandardGpuResources` internally (source-verified). `docs/note/N156` documents default scratch up to 1536 MiB but the installed build has no GPU resources; a GPU allocation is not verified. Prior `T-AF-13` lifecycle and `T-AF-14` search wait reviewed; `T-AF-19` in this checkout concerns another subsystem.
- **Important changes and reasons:** New two-column temporary keys preserve pair ordering and channel OR and avoid overflow. The stage identity changes because old pair shards may contain invalid results; all dedup stage hashes move. Existing output pins were not measured. No changed profile value, new knob, deployment constant or default.
- **Problems, risks and remaining work:** PF-015, PF-016, PF-004 and PF-021 are not implemented; their copied reproductions, operation-count and equality tests remain. Complete the sibling sweep and run the full requested decode/dedup/importer slot, final static checks, pin assessment and remaining acceptance checks. The estimated seven-hour scope exceeds the requested turn target; the priority PF-007 patch is the stopping point. Mutation evidence applies only to that partial patch. Scratch `.tmp/af25/` and `.tmp/af25-mut/` remain, including the cited driver; cleanup not performed. Existing unrelated Git status includes a missing `.secrets/README.md`; it was not opened or changed.
- **Not run:** full combined slot, final full importer sweep, digest pins, GPU, object-store and scale runs; no authorization for GPU/object-store/scale. No commit or network calls.

### Configuration audit — partial patch

| Behavior | Validated configuration path | Validation | Profile | Override/refusal or invariant evidence | Retained-literal class |
|---|---|---|---|---|---|
| Pair IDs and ordering | Internal int64 pair columns | NumPy row uniqueness; sparse ID and ordering tests | Not applicable | Large-ID, property and cross-shard tests above | protocol-bound |
| Dedup stage identity | `dedup.v3`, stage hash | Code identity in `dedup/stagehash.py` | Not applicable | Stage tests above; old shards must recompute | artifact-bound |
| Existing budgets, workers, devices, paths and thresholds | Existing `DedupSettings` and profile validators | Unchanged | Existing profiles | No new override/refusal required for this partial patch | configurable, unchanged |

## Partial handoff

- **Current status:** IMPLEMENTING; task incomplete, not ready for acceptance.
- **What was already done:** PF-007 and its two packing siblings changed, sparse reproduction and tests passed; version bumped; 3/3 partial mutants killed; static checks passed.
- **What the next agent must do:** Continue PF-015, PF-016, PF-004 and PF-021, the full class sweep, all remaining reproductions and final acceptance; inspect stage hash pin updates and run the required full slot.
- **What must not be repeated:** Do not treat the 38-test partial selection as the requested full suite; do not claim FAISS GPU scratch was measured; do not revert `dedup.v3` or prior T-AF-13/14/19 changes.

## Worker completion

- [x] **Changes:** Implemented candidate fixes for PF-007, PF-015, PF-016, PF-004 and PF-021; bumped the dedup stage identity and added a validated FAISS scratch setting.
- [x] **Checks:** Current-byte focused selection: 48 passed; five applicable mutants killed; Ruff and both mypy platforms passed. The mixed-byte combined suite failed: 237 failed, 2,855 passed, 3 skipped, 13 errors, including Windows error 1450.
- [x] **Cleanup:** No command remains queued or running from this turn; `.tmp/af25/` and `.tmp/af25-mut/` remain, including cited scripts and protected test fixtures. No commit was made.
- [x] **Remaining:** Diagnose the combined-suite failures, resolve Windows resource exhaustion, measure and refresh dedup hash pins, run final-byte combined tests and the digest mutant, review, and safely clean owned scratch.

## QA continuation — approved Step 0

R-030, R-031, R-005, R-037; decision 675. PF-015 requires a new validated per-device FAISS scratch allocation under the existing reservation, explicit resource ownership and refusal before training/add/clone. Installed FAISS 1.16.0 `index_cpu_to_gpu_multiple_py(resources, index, co=None, gpus=None)` accepts explicit resources (source-verified); `StandardGpuResources` is unavailable in the installed CPU build, so GPU behavior remains not_run. PF-016 must isolate callbacks from `cancel.publications` and preserve bounded teardown; a callback executor must not block the manager on submission or shutdown. PF-004 must preserve existing digest bytes across batches and input types; PF-021 must preserve integer arithmetic. Plan: implement and test each branch; run the requested combined slot and audits. Pre-mortem: scratch can exceed configured headroom; blocked callbacks may prevent shutdown; JSON type collisions or batch boundaries may alter hashes; shared casts may alter output. Tests cover these risks.

### Configuration impact — continuation

Add `dedup.candidate_search.index.gpu_scratch_gb`: validated finite positive profile value, declared in examples, loaded in `DedupSettings`, checked against `vram_reservation_gb`, and passed to owned FAISS resources. Existing `runtime.cpu_workers` sizes the callback pool; existing teardown timeout governs its lifecycle. No other provider, model, path, device, or inference setting changes. Scratch reservation is an estimate, not a guarantee that the index and FAISS temporary fallback fit VRAM.

- Progress: implemented initial FAISS scratch admission, bounded callback dispatch, shared grayscale conversion and batch-local scalar serialization cache; all five reproductions have been copied. First focused slot is queued; no passing result yet. FAISS's coarse quantizer and any temporary fallback allocations are outside the estimate and require GPU evidence.
- Progress: focused reproduction/FAISS selection: `43 passed in 1.85s` with `CUDA_DEVICE_ORDER=PCI_BUS_ID`. The earlier combined-process selection without that environment had `14 failed, 28 passed`, all 14 due to the device-order guard. Added callback-pool, cached-vs-serial digest and scratch-resource checks; final-byte Ruff and both mypy platforms pass. The requested combined suite is running with two failures reported so far; continuation mutants are queued.
- Progress: continuation scratch driver killed 3/3 mutants in digest caching, feature conversion and FAISS admission, in addition to the 3/3 PF-007 mutants. The combined suite remains active; its summary is pending.
- Review finding (must-fix, not yet edited while the combined suite runs): `BoundedPool` uses `cancel.publications`; `_dispatch_callback` currently takes a separate callback condition first, while manager resolution takes `cancel.publications` first. A late registration can invert those locks and deadlock. Use the existing shared publication condition for callback bookkeeping, then add a regression and rerun the affected delta.
- Progress: fixed that inversion by sharing `cancel.publications`; timeout now fences and closes the callback pool rather than leaving it accepting work. Added a timeout regression. The running combined suite may now see mixed bytes and is diagnostic only; final-byte delta and acceptance checks remain required.
- Progress: added pre-training refusal for FAISS builds lacking explicit-resource APIs and a minimum one-byte scratch validation. The diagnostic run has accumulated additional failures/errors after the source edits. `Get-CimInstance Win32_Process` to inspect its owned process returned `Access denied`; per the brief no retry or rewording. The mixed-byte run continues; pin probe and focused run are queued. The focused command has a misspelled FAISS test path and must be rerun correctly after it exits.
- Progress: added terminal-error ranking across worker/callback teardown using the existing `first_terminal` helper, plus tests for each terminal order. Corrected focused command was separately queued. The mixed-byte run passed 39% and subsequently emitted further failures; exact failure reports remain pending.
- Progress: replaced the initial repeated-value cache with batch JSON serialization and scalar slicing: unique values now also use one serialization call per batch while retaining v1 scalar bytes. Added a 1,000-unique-value serial equality and call-count test. The earlier digest-cache mutant is stale; the continuation mutant driver was updated for the new batch path, pending a rerun. Prior pair, feature and admission mutant evidence remains applicable.
- Research: installed Python 3.12 `json.JSONDecoder.raw_decode` source returns the parsed object and end index in the same input string; `ensure_ascii=True` makes string and byte offsets identical. Classification: source-verified. The mixed-byte combined run has stopped emitting output for several minutes at over 76%; the owned-process inspection was denied and has not been retried.
- Diagnostic mixed-byte combined slot completed: `237 failed, 2855 passed, 3 skipped, 9 warnings, 13 errors in 6740.57s (1:52:20)`. Captured output includes Windows `[WinError 1450] Insufficient system resources` at fixture setup; full causes not classified and this is not final-byte acceptance. The incorrectly spelled focused path exited `no tests ran in 0.00s`. The corrected final-byte focused selection and pin probe remain queued; never report the task as complete until they exit and remaining failures are resolved.
- Current evidence: Ruff `All checks passed!`, format `14 files already formatted`, Windows and Linux mypy each `Success: no issues found in 18 source files` on the post-batch implementation. Five earlier mutants remain relevant (three pair identity, one grayscale conversion, one FAISS admission); the original digest-cache mutant became stale when the implementation changed. GPU, object-store and scale are not_run.
- Final-byte focused slot with `CUDA_DEVICE_ORDER=PCI_BUS_ID`: `tests/decode tests/dedup/test_large_pair_identity.py tests/dedup/test_faiss_scratch_budget.py tests/dedup/test_t011b_faiss_gpu.py -q` reported `48 passed in 1.22s`. The stage-hash probe remains queued; the mixed-byte combined failures and Windows resource exhaustion are unresolved.

### Configuration audit — continuation, provisional

| Behavior | Validated configuration path | Validation | Example/profile | Override/refusal evidence | Literal class |
|---|---|---|---|---|---|
| FAISS scratch bytes per device | `dedup.candidate_search.index.gpu_scratch_gb` in profile model and `DedupSettings` | finite, positive, below S4 reservation | main example `deploy_required`; dev example `1` | `test_scratch_override_and_invalid_values`; actual resource value asserted in `test_t011b_the_profile_gpu_ids_and_layout_reach_the_clone_and_nprobe_is_set_before_it` | configurable |
| S4 per-device budget | existing `dedup.candidate_search.vram_reservation_gb` and `runtime.vram_budget_gb` | S4 reservation at most runtime budget; index estimate plus scratch at most reservation | existing examples | `test_gpu_index_budget_reserves_scratch`; existing reservation tests | configurable |
| Callback worker count and teardown | existing `runtime.cpu_workers` and `runtime.teardown_timeout_s` via `DecodeSettings` | existing validators | existing examples | `test_dispatch_is_bounded_and_preserves_callback_results`; lifecycle suite pending | configurable, existing |
| Pair, digest and scalar encodings | internal integer columns and existing projection v1 byte format | sparse IDs and cached-vs-serial tests | not applicable | partial tests passed; final suite pending | protocol-bound / artifact-bound |

FAISS GPU scratch uses explicit owned `StandardGpuResources` and `index_cpu_to_gpu_multiple_py`; the CPU installation has no `StandardGpuResources`, so the GPU implementation remains not_run. Its scratch pool is not a hard bound on FAISS's fallback allocations; the coarse quantizer and fallback are excluded from this lower-bound estimate.

### Class sweep — continuation

| Class | Sites and disposition |
|---|---|
| Pair packing | `dedup/pairs.py`, `dedup/mih.py` and `dedup/run.py`: fixed and versioned; no other `a * n + b` sites found in decode/dedup. |
| Per-answer threads | `decode/pool.py:_Answer`: bounded callback dispatcher. `decode/generation.py` starts one serving and one projection thread per generation, not per frame; `dedup/search.py:MultiTorchExact` uses one executor sized by selected devices. |
| Repeated serialization | `decode/digest.py` serializes each Arrow batch in one call and retains the v1 scalar encoding; dedup stage JSON writes are per shard/report. |
| Repeated allocations | `decode/features.py` shares one grayscale conversion; `dedup/corpus.py` converts descriptor pairs when checking repeated content IDs, a separate comparison workload. |
| Admission before loading | `dedup/search.py:_gpu_plan` accounts for configured FAISS scratch before training, adding or cloning. GPU index/quantizer/fallback memory remains an estimate; live validation not_run. |

## Continuation completion report — incomplete

- **Work completed:** PF-007 uses two-column pair identities at all three swept sites, with `dedup.v3`. PF-015 adds validated `dedup.candidate_search.index.gpu_scratch_gb`, admission of index estimate plus scratch before training/add/clone, and explicit owned FAISS resources. PF-016 dispatches callbacks through `BoundedPool`, shares the publication lock, fences on callback timeout and ranks teardown failures. PF-021 converts grayscale to int64 once. PF-004 serializes one JSON batch and reconstructs the original length-prefixed v1 bytes, including unique values.
- **Results and evidence:** Final-byte focused slot (project interpreter, `CUDA_DEVICE_ORDER=PCI_BUS_ID`, `tests/decode tests/dedup/test_large_pair_identity.py tests/dedup/test_faiss_scratch_budget.py tests/dedup/test_t011b_faiss_gpu.py -q`): `48 passed in 1.22s`. Mixed-byte combined slot including 92 importer files: `237 failed, 2855 passed, 3 skipped, 9 warnings, 13 errors in 6740.57s (1:52:20)`; Windows `WinError 1450` appeared at fixture setup, but the individual failures were not classified. This is not final-byte acceptance. Ruff: `All checks passed!`; format: `14 files already formatted`; sequential win32/Linux mypy: each `Success: no issues found in 18 source files`. Five applicable mutants killed: three pair sites, spatial conversion, FAISS scratch; earlier digest cache mutant is stale after batch redesign. The copied PF-007 fixture needed valid uint8 hashes and absent descriptor status; PF-015 fixture needed current reservation, scratch and GPU identity settings. PF-004 timing assertion was replaced by an operation-count assertion.
- **Pins:** `dedup.v2` to `dedup.v3` necessarily changes all dedup stage hashes; projected digest encoding is intended unchanged and covered by focused serial equality. Replacement hex pins were not measured: a scratch probe failed three times on missing test-helper import paths (`gp_helpers`, `checkout_guard`, `stage_helpers`). Existing `tests/dedup/test_crop_off_path_pins.py` hash pins still require refresh and verification; no pin suite pass is claimed.
- **Problems, risks and remaining work:** The combined suite failures and errors require diagnosis and final-byte rerun; the captured summary is not enough to attribute all failures to Windows resource exhaustion. `Get-CimInstance Win32_Process` returned access denied; it was not retried. FAISS GPU build, the coarse quantizer and temporary fallback allocations were not measured; scratch is a reserved estimate rather than a hard allocation cap. Digest unique-value test checks operation count and equality, not a wall-clock speedup. Independent review and final combined acceptance remain outstanding.
- **not_run:** GPU, object-store and scale acceptance; full final-byte combined suite; final batch-digest mutant; measured replacement hash pins. No commit, push, downloads, paid calls or network calls. Scratch `.tmp/af25/` and `.tmp/af25-mut/` remain, including cited scripts; protected fixture contents were not traversed for cleanup.

## Continuation handoff

- **Current status:** BLOCKED for acceptance on unclassified combined-suite failures and Windows resource exhaustion; implementation is not accepted.
- **What was already done:** All five candidate fixes are present; the focused current-byte selection passed 48 tests, five applicable mutants were killed, Ruff and both mypy platforms passed, and the class sweep and provisional configuration audit are above.
- **What the next agent must do:** Diagnose the mixed-byte suite failures with bounded, slotted probes after Windows resources recover; refresh and verify dedup stage hash pins; run the final-byte combined suite and digest mutant; complete the audit and independent review; safely clean owned scratch.
- **What must not be repeated:** Do not treat the mixed-byte diagnostic run or its 2,855 passes as final acceptance; do not count the stale digest-cache mutant; do not reattempt the denied process inspection or bypass the test-slot limiter.

## Worker completion — continuation

- [x] **Changes:** Five findings implemented in decode, dedup and validated scratch configuration; `dedup.v3` invalidates old stage shards.
- Takeover progress (R-030, R-031, R-032; decisions 672, 675, 702): schema export was stale after adding `gpu_scratch_gb`; regenerated with `python -m curation.profile.export --dir contracts/schemas --write`. Replaced callback teardown's direct wait with `cancel.wait_due` and added an admission-lock regression; pin and structure tests are queued.
- [x] **Checks:** Final-byte focused suite 48 passed; five applicable mutants killed; Ruff and both platform mypy checks passed. The combined mixed-byte suite failed with the summary above.
- [x] **Cleanup:** No test or probe command is queued or running from this turn. Owned scratch remains because protected fixture contents were not traversed; no commit was made.
- [x] **Remaining:** Diagnose the combined-suite failures and Windows resource exhaustion, refresh pins, run the final-byte combined suite and digest mutant, review, and clean owned scratch safely.

### Takeover configuration audit (R-030, R-031, R-032)

| Behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| FAISS scratch per GPU | `dedup.candidate_search.index.gpu_scratch_gb` | finite, at least one byte, below reservation | example: `deploy_required`; dev: `1` | `test_scratch_override_and_invalid_values`, `test_gpu_scratch_profile_schema_override_and_refusal`, `test_t011b_the_profile_gpu_ids_and_layout_reach_the_clone_and_nprobe_is_set_before_it` | configurable |
| Callback teardown | `runtime.cpu_workers`, `runtime.teardown_timeout_s` | existing validators | existing examples | `test_dispatch_is_bounded_and_preserves_callback_results`, `test_callback_timeout_stops_pool`; existing validator tests | configurable, unchanged |
| Dedup stage code identity and pair representation | `dedup.v3`; int64 pair columns | sparse identity tests | not applicable | `test_large_pair_identity.py` | artifact-bound, protocol-bound |
| Projection encoding | `decode.projection.v1` | serial equivalence | not applicable | `test_projection_digest_work.py` | artifact-bound |

- Progress: win32 and linux mypy each reported `Success: no issues found in 18 source files`; Ruff reported `All checks passed!`, format `18 files already formatted` before the last test-only edits. Pin selection remains in the shared queue; audit tests for missing and invalid scratch were added.
- Takeover pin selection: `8 failed, 51 passed in 58.98s`; all eight were the four full-profile pins, S8 config pin, two fit pins and dedup stage pins. A slotted probe removed only `dedup.candidate_search.index.gpu_scratch_gb` and restored all four prior profile hashes, probe-on profile and stage-input hashes, and old fit report and overlay bytes; setting only `CODE_VERSION` to `dedup.v2` restored all five old dedup hashes. Updated those pins with field-specific comments; calibrator and S8 stage identity did not move.
- Mutation driver, slotted, restored bytes by SHA-256 after every mutation: batch digest killed, callback immediate deadline killed, callback expired deadline killed (3/3). The new callback drain test tests that a pending callback can finish before its cutoff. The 160-path single-process acceptance selection is running with its base under `.tmp/af25m/`.

## Takeover completion report — incomplete

- **Work completed:** regenerated `contracts/schemas/profile.v0.schema.json`, fixed the callback teardown wait, added lock-ownership and draining tests, added scratch schema validation coverage, and refreshed profile, fit and dedup identity pins. The staged scratch key was absent from the main-branch committed schema; export drift is caused by this change, not established main drift.
- **Evidence:** slotted focused selection before pin edits: `8 failed, 51 passed in 58.98s`; failures were precisely four profile pins, one S8 config pin, two fit pins and one dedup pin. Slotted identity probe: removing `dedup.candidate_search.index.gpu_scratch_gb` restored all four previous profile hashes, the probe-on config and aggregate stage-input hashes, and both previous fit report and overlay pins; reverting `CODE_VERSION` alone to `dedup.v2` restored all five dedup pins. Three slotted mutants killed: batch digest, immediate callback cutoff and already-expired cutoff; original file hashes verified after each. `python -m curation.profile.export --dir contracts/schemas --check` passed. Ruff: `All checks passed!`; format: `23 files already formatted`; mypy win32 then linux: each `Success: no issues found in 23 source files`.
- **Acceptance:** 160-path single-process slotted selection was interrupted at the approximate tool-call budget; no final summary, last observed 5% without failure markers. Its slotted runner exited 1 after Ctrl-C; child-process teardown is not independently verified. Earlier PM run environment-only hypotheses remain unclassified. The schema override/refusal test and updated pins have not completed the final selection. No GPU, network, paid call or commit.
- **Limits:** `git diff --check` encountered the denied `.secrets/README.md` path and cannot be claimed clean; cached diff had a blank EOF line in this task file, addressed in the working copy but not restaged (PM owns Git index). A later log-read process creation failed with `CreateProcessWithLogonW failed: 5` and was not retried. Owned scratch `.tmp/af25m/` and `.tmp/af25m-mut/` remains because process teardown and safe cleanup are not verified. The complete acceptance audit remains open until its named tests pass.

## Takeover handoff

- **Current status:** IMPLEMENTING; acceptance incomplete.
- **What was already done:** schema regeneration, bounded wait, lock and drain regressions, named-field pin probes and replacements, three killed mutants, Ruff and both platform mypy checks.
- **What the next agent must do:** confirm no owned process remains; safely clean the cited scratch; run the requested full slotted selection on final bytes, classify and fix every failure, complete audit and whitespace checks, and record its summary.
- **What must not be repeated:** do not treat the interrupted run or the earlier mixed-byte PM run as acceptance; do not reattempt denied secret access or the rejected process-creation action; do not change pins without identifying the responsible field.

## Worker completion — takeover

- [x] **Changes:** Regenerated the profile schema; fixed the callback teardown wait; added callback and scratch validation tests; refreshed measured profile, fit and dedup pins.
- [x] **Checks:** Focused selection before pin updates: `8 failed, 51 passed in 58.98s`; three mutants killed; schema export check, Ruff, formatting and win32/Linux mypy passed. Final acceptance was interrupted without a summary.
- [x] **Cleanup:** The slotted runner exited after Ctrl-C, but child teardown was not independently verified; owned scratch remains and needs safe cleanup. No commit was made.
- [x] **Remaining:** Verify process teardown, clean owned scratch, complete the full slotted selection and configuration audit, classify any failures, and establish a clean whitespace check.

## Fix round 1 — approved Step 0 (R-030, R-031, R-032; decisions 672, 675, 702)

- Unknowns: sparse IDs must preserve lexicographic order, first-row data and channel OR; the class sweep may uncover other packed keys; Windows resources may prevent acceptance.
- Questions: none requiring a user decision; approved scope explicitly includes all packed-key sites.
- Plan: (1) finish class sweep and reproduce both sites; (2) replace packed pair keys and test; (3) run mutants, static checks and the requested single-process slot; (4) report pins and handoff.
- Configuration impact: pair identity is an internal representation; no model, profile, device, path, resource, lifecycle or inference setting changes. Existing `dedup.v3` remains the stage identity. Concept-tree ordinal schema remains int32; output order and data are preserved.
- Research: `audit.py`, `pairs.py`, `mih.py`, `run.py`, `concepts/tree/pairs.py` and prior PF-007 handoff read; NumPy row uniqueness was documented in the prior research table above.
- Progress: source sweep located the reported audit encoding and concept-tree canonical pair encoding; both are must-fix under the requested class sweep. Next: sparse regression tests and replacements.

### Packed identity sweep

| Sites or pattern | Classification and disposition |
|---|---|
| `dedup/audit.py` | Pair IDs packed with Arrow int64 multiply/add; fix and sparse audit regression. |
| `concepts/tree/pairs.py` | Concept ordinals packed in NumPy int64; fix and sparse regression. The output schema is int32, so the five-billion-node synthetic shape exceeds the representable full corpus; retained as an arithmetic stress test. |
| `dedup/pairs.py`, `dedup/mih.py`, `dedup/run.py` | Previously replaced with two-column identity; existing sparse tests. |
| `dedup/mih.py` bit shifts | pHash substring and Hamming-neighborhood bit operations, not combined node or row identities. |
| Other multiply/add and shifts in `src/curation/` | Scalar image, buffer, statistics, timing, hardware or protocol computations and bit-field operations; no other combined node or row identities. No `ravel_multi_index` found. |

- Progress: both sparse tests written; baseline slot is queued, with runtime files unchanged until it completes. Next: capture the baseline and implement both fixes.
- Progress: baseline queue was cancelled before execution; both sites now use two-column keys, and the old packing is included in the slotted mutation driver. Ruff `All checks passed!`; format `4 files already formatted`; win32 and linux mypy each `Success: no issues found in 4 source files` after fixing test imports. Next: mutation and acceptance slots.
- Progress: mutation and final acceptance are combined in one shared-slot driver, queued behind two occupied slots; no runtime mutation or test has run yet. Next: record their actual results.
- Progress: shared slot acquired; `audit-old-packing`, `audit-order`, and `concept-old-packing` each killed (one failed regression each); SHA-256 restoration verified after each. Combined acceptance selection is running on restored bytes.

### Fix round 1 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal or invariant evidence | Class |
|---|---|---|---|---|---|
| Dedup pair identities, ordering and channel merge | Internal int64 columns, not configurable | NumPy row uniqueness and Arrow input schema | Not applicable | `test_audit_sparse_large_ids_keep_order_and_channels` and existing pair tests passed in acceptance | protocol-bound |
| Concept pair identities and ranks | Internal ordinals, not configurable | Concept pair output schema uses int32 | Not applicable | `test_sparse_large_concept_pairs_do_not_pack_ordinals` and existing pair properties passed in acceptance | protocol-bound |
| Stage identity | Existing `dedup.v3`; concept tree `concept_tree.v3` | Existing stage hash implementation | Not applicable | No output change within representable concept corpus; selected pin suites passed | artifact-bound |
| Models, devices, budgets, paths and lifecycle | Existing profile schemas | Unchanged | Existing examples | No new operational value or override/refusal obligation | configurable, unchanged |

## Fix round 1 completion report

- **Work completed:** `dedup/audit.py` and `concepts/tree/pairs.py` now use two-column identities; sparse regressions in `tests/dedup/test_large_pair_identity.py` and `tests/concepts/test_s3t_pairs.py` cover both. The concept stress test deliberately simulates a corpus shape beyond its int32 output schema. Review finding is preserved verbatim in `.tmp/review1.md`.
- **Results and evidence:** Unit, single process, project interpreter through `tools/agent-workflow/test_slot.py -- <project interpreter> -B .tmp/af25-mut3/driver.py`: `688 passed in 622.81s (0:10:22)`. Driver selection: `tests/dedup`, `tests/concepts/test_s3t_pairs.py`, `tests/cli/test_decision_chain_wiring.py`, `tests/fit/test_noise_other_pins.py`, `tests/fit/test_probe_confirm_pins.py`, `tests/fit/test_report_pin.py`, `tests/ground_truth/test_t020b_pins.py`, `tests/profile/test_config_key_effect.py`, `tests/profile/test_examples_and_modes.py`, `tests/profile/test_canonical_and_cli.py`, `tests/profile/test_tracked_copy.py`, `tests/profile/test_t032_fix1_identity.py`, `tests/cli/test_fix3_structure.py`, `tests/cli/test_fix3x2_findings.py`, `tests/test_unbounded_waits.py`, `tests/fit/test_fit_region_ownership.py`, `tests/ground_truth/test_review_truth.py`; `-p no:cacheprovider -q`, basetemp `.tmp/af25-fix1/acceptance`. The three in-place mutants `audit-old-packing`, `audit-order`, `concept-old-packing` were killed (each one failing regression); original SHA-256 verified after each. The first reproduces the exact pre-fix Arrow code. Ruff check `All checks passed!`; Ruff format check `4 files already formatted`; mypy win32 then linux each `Success: no issues found in 4 source files` on both runtime and both test files.
- **Research evidence:** `audit.py` and the three earlier fixed sites were read directly; `concepts/tree/pairs.py` was found by the full source sweep above. NumPy 2.4.6 `unique(axis=0)` lexicographic row order and inverse reconstruction are documented in the prior PF-007 research entry; interpreter import origin was verified under this worktree. All tests are CPU unit tests with labelled sparse doubles, not live scale evidence.
- **Pins and limits:** No pin moved in this fix round; `dedup.v3` and `concept_tree.v3` remain. Earlier in this task the scratch configuration changed profile, S8 and fit pins and the prior `dedup.v3` bump changed dedup pins (takeover evidence above). GPU, object-store and scale runs `not_run`: outside authorization. No commit or network call. Scoped Git status: two runtime files and concept test modified; task file and dedup test staged before this round and additionally modified. Other existing changes are untouched.
- **Cleanup:** `.tmp/review1.md` is retained as requested. Scratch `.tmp/af25-fix1/` and `.tmp/af25-mut3/` remains: after resolving both within this worktree and finding no reparse points, the `Remove-Item -LiteralPath ... -Recurse -Force` command was rejected with `approval request failed`; no retry or workaround. No command remains queued or running.

## Fix round 1 handoff

- **Current status:** REVIEWING; fix and requested checks complete, scratch cleanup blocked by rejected command.
- **What was already done:** Both packed sites replaced, full-source class sweep recorded, three mutants killed, 688-test slot and four-file lint/types passed, no new pins moved.
- **What the next agent must do:** Independently review the fix and clean the two named scratch directories with an authorized cleanup method; preserve `.tmp/review1.md`.
- **What must not be repeated:** Do not rerun current-byte checks without a new reason; do not treat the synthetic five-billion-concept shape as a supported int32 corpus or claim GPU/scale evidence; do not repeat or reword the rejected cleanup command.

## Worker completion — fix round 1

- [x] **Changes:** Replaced packed identities in dedup audit and concept-tree pairs; added sparse regressions and the full-source sweep table.
- [x] **Checks:** Three mutants killed and original hashes restored; acceptance `688 passed in 622.81s (0:10:22)`; Ruff and win32/Linux mypy passed on the four changed code and test files.
- [x] **Cleanup:** No process remains queued or running; `.tmp/review1.md` retained. Cleanup of `.tmp/af25-fix1/` and `.tmp/af25-mut3/` was rejected with `approval request failed`; both remain.
- [x] **Remaining:** Independent review and authorized cleanup of those two scratch directories; no new pin changes or commit.
