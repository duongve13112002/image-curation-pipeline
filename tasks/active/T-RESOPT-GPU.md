# T-RESOPT-GPU: GPU pass decodes each thumbnail once across model groups

Task structure copied from `.agents/policy/AGENT_TASK_TEMPLATE.md` and completed below.

## Brief header

- **Kind / R-IDs:** feature; R-030, R-031; decision 296 and standing rule S43.
- **Goal:** decode each readable thumbnail once per shard attempt and prepare each selected model input once, reuse those inputs across VRAM groups, and remove preprocessing refill between groups without changing results.
- **Done check:** approved Step 0; differential doubles prove identical output tables, stored bytes and statuses for one versus two/three groups; decode/preparation counters, failure/resume and teardown checks pass; configuration audit complete; GPU execution docs match; selected tests, 3-10 scratch mutants, ruff, format and both mypy platforms have recorded results.
- **Scope:** `gpu_pass/shard.py`, necessary GPU settings/profile validation and example declarations, directly affected GPU/profile tests, `docs/gpu-execution.md`, relevant existing research note/index if needed, this task file. Change host/worker only if the approved implementation needs it.
- **Out of scope:** VLM, S3 concepts, review export, thresholds, GPU/model/provider/network runs, installs, full suite, PM-owned status/decision files, Git writes, commits and delegation.
- **Output:** approximately ten-line reply; detailed commands, audits and handoff here.
- **Step budget:** about 60 tool calls across planning and implementation; stop if exhausted or the same step fails twice. Target 2026-11-18 02:00 Asia/Saigon.
- **Run limit:** CPU doubles and tiny fixtures only. Every pytest/mutant/probe through this worktree's `test_slot.py`, pytest `-n 2`; at least 6 GiB FreeVirtualMemory checked before each test run; at most two simultaneous test runs on the shared machine.
- **Trivial:** no.

## Step 0 (before any runtime edit)

### Unknowns and failure modes

1. A shard-wide prepared-input buffer can exhaust RAM. The existing byte thumbnails and output dictionaries are already shard-scoped; the change must additionally bound prepared arrays and account for queued/in-flight preparation, not claim a bound on the entire process.
2. Some input shapes depend on thumbnail aspect ratio (`short_side`, `none`, `multiple_of`). Buffer admission must account for actual geometry and preparation workspace; checking `nbytes` only after unlimited parallel allocation is insufficient.
3. Reordering loops to run groups per chunk repeatedly unloads/reloads models and can alter batch boundaries. Detector gating also depends on earlier classifier outputs. Preserve current group order and each group's existing chunk/batch boundaries.
4. Decode failures must remain unreadable rows; preparation/model/contract failures must still prevent shard commit. Producer threads and cached arrays must be released on success, failure and early exit, including real spawned workers.
5. A budget-dependent stage hash would make a byte-equality comparison misleading. Existing `GpuPassSettings.hash_view()` excludes budgets/concurrency and `CODE_VERSION` changes only for semantic/schema changes; preserve this behavior and resume/adoption identities.
6. Installed Pillow/numpy implementation details and complete importing-test closure still need inspection before the first runtime edit. No experiment or speed measurement has run.

### Questions (original proposals; superseded by PM approval recorded in Steps)

1. **Approve a bounded buffer for the entire shard, with explicit resource refusal if it cannot fit?** Proposed yes: add required positive integer `gpu_pass.prepared_buffer_mb` (MiB, per worker), example `4096`; missing/invalid values are refused. If the shard cannot fit, raise a clear error naming the required budget and shard, commit nothing, and request a smaller configured decode shard or a larger buffer. No dropping rows, repeated decode fallback, or disk spill. This operational refusal is a proposal, not an approved product decision.
2. **Approve keeping group loads sequential?** Proposed yes: use the existing unload-before-load host. Preparing the full shard before group inference removes decode/preparation refill at every later group without loading a second heavy model. Do not introduce speculative GPU overlap; no GPU speed claim can be validated in this CPU-only task.

### Design choice and rejected alternative

Choose **one bounded prepared-input buffer per shard shared by every group**. Decode each readable thumbnail once, prepare its arrays for every distinct selected model once, then run the existing model groups and batch cuts over indexed cached arrays. Release the buffer at the end of the attempt. Keep bounded parallel preparation using `decode_threads` and `prefetch_batches`; account for in-flight arrays before admitting work.

This adds RAM proportional to the admitted shard's prepared data, capped by the new per-worker profile value, independently of total dataset size. On a billion-image run, the scheduler still processes configured shards; no cache spans shards or grows with the dataset. Multiple GPU workers each have their own declared cap, so the operator must budget the aggregate RAM. An oversized shard fails clearly rather than evicting data and decoding again.

The narrower alternative, only keeping decoded RGB images and preparing again at each group transition, leaves the refill delay. A streaming prefetcher that runs all groups for each bounded window avoids shard retention but repeatedly reloads heavy models and risks changing group batch boundaries; dropped for this task. Disk spilling adds SSD writes and intermediate-storage concerns under R-030/S41; not proposed. First-shard preparation and model-load time remain; no claim of eliminating every GPU idle gap.

### Plan (one item in progress)

1. **Complete: planning and research.** PM approved Step 0 with two amendments; installed-library source/API research recorded before runtime edits.
2. **Complete: bounded shared preparation.** Added multi-group-only buffer and pre-load geometry admission, required schema/settings/example values; preserved existing group/batch logic and semantic hash.
3. **Core feature verified: differential and failure validation.** Tests cover one/two/three groups, counters, corrupted rows, uneven tails, single-group bypass, pre-load refusal, later-group failure/resume, real spawned workers and Hypothesis geometry/configuration cases. The targeted feature/settings set passed: 252 tests.
4. **In progress: acceptance and report.** Static checks pass and GPU docs updated. Targeted, class/config/pin sets and 5 scratch mutants ran; see current results and remaining failures below. Handoff and scratch cleanup recorded here.

**Checkable finish line:** every brief Done check has a quoted result or an explicit `not_run` reason; unproved required checks remain open, not accepted. No full suite, live GPU/model run or commit.

## Task brief

- **Task name / role:** T-RESOPT-GPU; assigned implementation worker, no subagents.
- **Task difficulty and assigned model / effort:** preserve session configuration; assignment did not name overrides.
- **Preloaded skills:** config-audit and handoff-report, read before implementation.
- **Current status:** BLOCKED; core implementation verified; class-set residuals below.
- **What was already done:** approved design implemented, generated JSON Schema synchronized, targeted tests and 5 mutants passed, required class/config/pin set executed.
- **Expected output:** R-030/R-031 behavior and checks in the brief header; no commit.
- **Constraints:** CPU doubles/synthetic fixtures only, canonical project venv, own source import verified, temp under `.tmp/T-RESOPT-GPU/`, test_slot.py, pytest `-n 2`, at most two concurrent commands; no WMI retry, GPU/model/provider/download run or install.
- **What must not be repeated:** no full suite, model/data/worktree copies, commits, denied WMI calls, verbose basetemp names, or counting collection/path-limit failures as killed mutants.
- **Ignored evidence paths:** `.tmp/T-RESOPT-GPU/` contains cited test logs, exact-command JSON, selection and summary. Earlier `.tmp/rgpu/test-selection.txt` remains small planning evidence; no live-model evidence.

### Research required before code

Completed installed-library and project source/API inspection before runtime edits; details in Research evidence. No model or GPU benchmark was authorized.

### Configuration impact

Required positive integer `gpu_pass.prepared_buffer_mb` in `profile/model.py`, `GpuPassSettings.from_values`, generated `contracts/schemas/profile.v0.schema.json`, both example profiles (4096 MiB per worker) and GPU helper. Only multiple groups allocate shared inputs; header geometry admission precedes pixel decode/model load. Existing decode_threads, prefetch_batches, VRAM/group settings, model input/batch/slot ordering, retry/stop/storage lifecycle and hash identities are preserved. No new path, spill, model overlap, threshold or hidden default.

## Steps

- Step 0: PM approved the whole-shard buffer with multi-group-only selection and pre-load admission; sequential unload-before-load retained. PM decisions pending user review.
- Implementation: shared prepared inputs and cached group views added; original Prefetcher implementation untouched. Existing group chunk cuts, detector ordering, semantic hash and final shard commit ordering retained.
- Targeted validation: `252 passed in 13.41s`; includes one/two/three groups, exact stored bytes/status, decode/preparation counters, corrupt rows, unequal batches/tails, one-group bypass, refusal before load, later-group failure/resume, real spawned worker cleanup and Hypothesis geometry/config validation.
- Class sweep: initial `232 failed, 1573 passed, 15 skipped, 9 warnings in 494.17s`; found missing generated JSON Schema plus temporary-path limits. Generated schema delta applied once; only failed nodes rerun with a shorter `bt/d` base. Final delta: `4 failed, 228 passed in 101.97s (0:01:41)`.
- Mutations: 5/5 killed on scratch copies of changed shard.py lines. Early collection/path infrastructure errors excluded; final campaign uses `bt/m1` through `bt/m5`.
- Cleanup: every test command exited; owned scripts and copied mutant modules checked for containment/reparse points and removed. The class-test basetemp contains protected credential fixtures/reparse points and is retained intact at `.tmp/T-RESOPT-GPU/bt` for PM cleanup; no traversal through links or forced removal. Small cited reports retained. No commit.

## Completion report

- **Work completed:** `gpu_pass/shard.py` adds header-only prepared-byte admission and a bounded shard cache shared by multiple groups; one group keeps streaming. Settings/profile schema, generated JSON Schema, base/dev examples and GPU test helper declare the new required key. Added `test_shared_preparation.py`, settings override/refusal/hash cases, GPU execution docs and a versioned research note/index.
- **Result and evidence:** targeted `252 passed`; class initial `1573 passed, 15 skipped, 232 failed`; delta `4 failed, 228 passed in 101.97s (0:01:41)`. Failed class nodes are listed below without claiming a green suite. Five scratch mutants killed. Exact interpreter, commands, return codes, PIDs and sampled write counters are in `targeted.json`, `class.json`, `delta.json`, and `mutants.json` under `.tmp/T-RESOPT-GPU/`; readable logs accompany them. Class selection is `class-selection.txt`; full suite never run.
- **Important changes and reasons:** whole-shard inputs preserve model/batch order and avoid re-decoding; pre-load resource refusal prevents starting a shard that cannot fit. Conservative memory estimate covers retained float32 payload and producer RGB/float workspace; Python/allocator metadata, compressed bytes, model/adapter batches and outputs are outside this specific buffer budget. No per-shard spill or repeat-decode fallback; no speculative GPU overlap.
- **Problems, risks and remaining work:** see residual failures below. CPU doubles establish the tested contract, not GPU throughput or numerical identity on live hardware. Independent review remains the PM's next step. No safety screening or CSAM-screening claim is made.
- **GB written:** at least 0.728654 GB of sampled Windows process WriteTransferCount across the reported targeted/class/delta/final-mutant commands. This includes pipes/I/O and is a lower bound from sampled owned descendants, not an SSD-only measurement; early harness attempts are excluded. Exactly 135301 bytes of source copied for the five mutants (no data/model/worktree trees). Cleanup removes 0.000277 GB of owned scratch; earlier implementation cleanup removed 0.276398 GB.
- **not_run:** `test_evidence_hash_scopes` and `test_json_depth` do not exist (filesystem search confirmed). Full suite, Linux live pytest, GPU/model/provider/network inference and performance benchmark are outside scope. Digest-pin suites and `test_config_key_effect` were included in the class set. Hardware tests skipped transparently by their existing opt-in guards.
- **Noticed, not done:** fixture/path-limit residuals below were not addressed by unrelated production changes or by moving scratch outside the permitted task root.
- **Lessons learned:** adding a profile key also requires updating generated JSON Schema; the class sweep caught that omission and its delta was generated with `curation.profile.export`. Use short basetemp names from the start. The harness initially missed the bt parent, assumed unavailable psutil, omitted root test helpers in scratch collection and parsed parameter IDs at whitespace; those setup/selection failures are recorded, not counted as behavioral evidence or mutant kills. Final harness uses built-in Windows APIs, complete node IDs and recorded process handles/PIDs; no installation or WMI retry.

### Remaining class-set failures

- FAILED tests/concepts/test_info_tree.py::test_nested_info_ref - curation.stor...
- FAILED tests/concepts/test_info_tree.py::test_s3_other_tree - curation.storag...
- FAILED tests/concepts/test_info_tree.py::test_no_info_index - curation.storag...
- FAILED tests/concepts/test_info_tree.py::test_losing_origin - curation.storag...

### Research evidence

| Question | Source (version / baseline) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Repeated decode and commit behavior | `gpu_pass/shard.py`, baseline 21cb8ed; scout rank 4 reread | Raw | A prefetcher per group repeated decode; commit follows all groups. | source-verified |
| Group residency and spawned-worker cleanup | `host.py`, `worker.py`, `launch.py`, relevant tests; baseline 21cb8ed | Raw | Ordered VRAM packing, unload-before-load and worker finally cleanup; same one/many-GPU scheduler. | source-verified |
| Pillow ownership/lazy headers and numpy dtype/layout | Installed Pillow 13.0.0 `PIL/Image.py` open/convert/resize/array interface; numpy 2.4.6 API docstrings; `docs/note/T-RESOPT-GPU-prepared-buffer.md` | Raw/API | Header size can be read without pixel decode; RGB conversion and prepared float32 contiguous CHW inputs retain independent storage. | source-verified / documented |
| Resume identity | `settings.hash_view`, `stagehash.py`, baseline 21cb8ed plus tested override | Raw and CPU-double test | Resource budget remains outside semantic stage identity; no pin, code-version or score change. | source-verified / experiment |
| Output/failure/resource contract | `test_shared_preparation.py`, targeted log | CPU doubles, real storage and spawned workers | Differential bytes/status/counters and pre-load refusal/failure/resume cases passed. | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Shared prepared-input capacity | `gpu_pass.prepared_buffer_mb` | Required strict positive integer in profile/settings/generated schema; header bound checked before decode/load | Base/dev/helper explicitly 4096 MiB per worker | `test_buffer_override_refuses_before_decode_or_load_then_admits` (1 vs 64), settings OVERRIDES (17), REFUSALS/MISSING and Hypothesis invalid values; targeted passed | configurable |
| Buffer versus streaming selection | Existing VRAM packing, no new mode default | More than one group selects cache; one group bypasses estimate/allocation | Existing residency profile values | One/two/three-group differential and `test_one_group_never_uses_the_shared_buffer`; targeted passed | protocol-bound structural branch / configurable packing |
| Decode and producer concurrency | `gpu_pass.decode_threads`, `gpu_pass.prefetch_batches` | Existing required positive integer validators; same prefetch implementation; bounded concurrent workspace in estimate | Existing example values unchanged | Existing non-default, refusal/missing tests passed in targeted settings; prefetch order/early-stop and spawn tests in class set | configurable |
| Residency and GPU topology | `runtime.vram_budget_gb`, `models.*.vram_gb`, `runtime.gpus` | Existing group packer and unload-before-load host unchanged | Existing examples retained | Budgets 8/3/2 force 1/2/3 groups; existing oversize/device/spawn tests in class set | configurable |
| Input geometry, precision, batches and gating | `models.*.input`, `models.*.batch_size`, GPU slots | Existing validators/prepare function unchanged; cached slices recreate original group cuts | Existing geometry, threshold and precision values retained | Differential with batch sizes 2/3, image counts 3/4, corrupt rows; five-mode Hypothesis geometry; targeted passed; detector tests in class set | configurable |
| Resume, retry, stop and commit | Existing runtime/GPU/storage protocol | No lifecycle defaults added; prepare precedes groups; commit after every group | Existing profiles retained | Later-group failure/resume, spawned-worker cleanup and resumed no-load tests passed; existing stop/crash/timeout tests in class set | configurable / protocol-bound |
| Semantic identity | Existing GPU hash_view/model identity/code version | Budget excluded, no semantic version/pin change | No evidence/threshold update | Hash resource override test and admission test hash comparison passed; digest-pin suites ran, residuals listed separately | protocol-bound |
| MiB, RGB channels and float32 payload | Configured input geometry; `MIB=1024**2`, RGB=3, dtype itemsize | Unit/format constants; size derived from geometry and dtype | No hidden deployment default | Geometry property tests and admission test passed; changed-line mutants killed | protocol-bound |
| Producer temporary allocation allowance | Geometry and configured decode_threads | Two source RGB float32-sized payloads plus four target float-array payloads conservatively cover conversion/normalization/layout temporaries | No tuning default or fallback | Geometry/admission tests passed; CPU evidence only, no measured live RAM/GPU peak | safety-bound allocation accounting |

### Static checks (same Python bytes as the prior verified implementation)

Interpreter: canonical project `.venv/Scripts/python.exe`, worktree src import verified. Changed-file list: `src/curation/gpu_pass/shard.py`, `src/curation/gpu_pass/settings.py`, `src/curation/profile/model.py`, `tests/gpu_pass/test_shared_preparation.py`, `tests/gpu_pass/test_gpu_settings.py`, `tests/gpu_pass/gp_helpers.py`.

- `python -B -m ruff check` on those six files `--no-cache`: `All checks passed!`
- `python -B -m ruff format --check` on those six files `--no-cache`: `6 files already formatted`
- `python -B -m mypy --cache-dir .tmp/rgpu/mypy-win`: `Success: no issues found in 558 source files`
- `python -B -m mypy --platform linux --cache-dir .tmp/rgpu/mypy-linux`: `Success: no issues found in 558 source files`

This test turn changed only the generated JSON Schema and task documentation among tracked files, so Python static checks were not redundantly repeated. The schema delta was generated from the canonical exporter and validated by the delta tests.

### Mutation evidence

Five copied `shard.py` mutants, all killed by behavioral failures in the final short-path campaign: disable shared preparation; reverse admission comparison; drop cached chunk tail; force zero memory estimate; drop prepared IDs. The mutated module's file origin was asserted in every scratch test worker. See `mutants.json` and the five `m*.log` files. Earlier path/collection failures are excluded from the 5/5 count.

## Handoff

- **Current status:** BLOCKED; targeted feature verified, class residuals listed above; no commit.
- **What was already done:** approved feature, validated required key/examples/generated schema/docs, targeted 252 passed, final 5/5 mutants killed, class/config/pin sweep and failed-node delta executed.
- **What the next agent must do:** PM inspect residual class failures, resolve the permitted fixture/path infrastructure if needed, remove the retained basetemp using the project's authorized cleanup procedure, then arrange independent review. Do not claim the whole class set green while residuals remain.
- **What must not be repeated:** full suite, live GPU/model runs, denied WMI, large copies, long basetemps, unrelated production edits, or counting infrastructure errors as killed mutants. Do not rerun passing checks on unchanged bytes.

## Worker completion

- [x] Changes: Shared multi-group preparation/admission, required config/examples/generated schema, tests, research note and GPU docs delivered; no commit.
- [x] Checks: Targeted 252 passed, final mutants 5/5 killed; class/delta results and residual failures recorded; exact static outputs retained above. No false claim of a green class set.
- [x] Cleanup: Test commands exited; owned scripts/mutant copies checked before removal. Basetemp `.tmp/T-RESOPT-GPU/bt` is retained for PM cleanup because it contains protected credential fixtures/reparse points. No GPU/server/model process started.
- [x] Remaining: PM resolve residual class failures and obtain review; full suite/CI/integration belong to PM. No hidden unfinished behavior or unrun GPU claim.
