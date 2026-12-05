# T-AF-23b — probe, flags and decision population scans

## Fix round 2

- Continuation Step 0 (approved): bound retained Arrow batches and Python indexing, test peak admission and empty-plan resume, rerun corrected spawned workers, then execute scratch mutants and static checks. Unknowns: Arrow buffer accounting and exact row-group sizes; no questions pending. Both defects remain must-fix; no configuration changes beyond the existing required population budget.
- In progress: replace whole-batch Python conversion; verify metadata admission and retained size before completing the focused checks.
- Continuation unit run: `48 passed in 8.71s`, including the previously failing two spawned workers after their storage doubles were updated. A new peak-retention assertion first failed on the preceding implementation; the Arrow-backed implementation passes it. Two scratch mutants were killed: removing the empty-source fast path and bypassing the row-group precheck each triggered its corresponding regression.
- Added a real-storage empty-plan resume integration test and oversized-row-group refusal test. Initial integration fixture exceeded the Windows path limit; switched to the existing short `root` fixture before final verification. `.tmp/af23br2` is not empty and is left to the PM as instructed.
- Final slot command: `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider tests/probe/test_t_af_23b_fix2.py tests/probe/test_t_af_23b_fix1.py tests/probe/test_t_af_23b_population.py tests/probe/test_probe_t032x.py tests/probe/test_probe_units.py -q -n 2 --basetemp <worktree>/.tmp/af23bg/f`: `50 passed in 7.34s` (unit and real-storage integration, including spawned workers). The worktree package origin was asserted before the run.
- Final static checks: `ruff check` on `src/curation/probe/{run,stage}.py` and `tests/probe/test_t_af_23b_{fix1,fix2,population}.py`: `All checks passed!`; `ruff format --check` on the same files: `5 files already formatted`; mypy `--platform win32` then `--platform linux` on the two source files: each `Success: no issues found in 2 source files`. Two scratch mutants killed; `purge_tmp.py purge-children .tmp af23bg` removed `0.00 GB` (rounded).
- Research: installed `pyarrow/array.pxi` documents `get_total_buffer_size()` as the full referenced buffer size, potentially an overestimate. The row-group `total_byte_size` is uncompressed Parquet column data, not a documented upper bound on decoded Arrow allocations; the recorded peak is an admission estimate, not a measured process peak. Dictionary expansion and decoder working memory therefore remain unproven against a strict peak-memory bound.
- Step 0 (approved): reproduce the empty-source and reduced-budget resume failures; minimally fix and verify both plus sibling reads, regression tests, mutants and static checks. Unknowns: Parquet row-group admission and storage API; no questions pending.
- Both are must-fix for R-031 and bounded resource behavior. Configuration impact: existing required positive `concepts.probe.population_cache_max_bytes` in `ProbeSettings` and base example remains the only affected setting; no profile, identity, device, model or lifecycle choices change.
- Limits: degenerate IVF list occupancy is accepted by PM decision: identical vectors are collapsed to cluster representatives before probing (R-005), and data-dependent refusal could fail legitimate runs (R-001). No change requested.
- Red regressions on original bytes: `2 failed in 3.15s`: empty source invoked S2; shared path invoked whole-table read instead of metadata. Initial test launch had a missing scratch parent and ran no tests; created it and reran.
- Research: installed `pyarrow/parquet/core.py` documents `iter_batches` maximum rows; installed `_parquet.pyx` defines file/row-group `num_rows` and uncompressed row-group `total_byte_size`; `storage/layer.py:558` supplies a listed Parquet reader.
- Green scoped unit run: `test_slot.py -- python -m pytest -p no:cacheprovider tests/probe/test_t_af_23b_fix2.py tests/probe/test_t_af_23b_fix1.py tests/probe/test_t_af_23b_population.py tests/probe/test_probe_t032x.py tests/probe/test_probe_units.py -q -n 2 -k 'not test_shared_index_is_read_by_two_spawned_workers'`: `47 passed in 6.36s`. Before fixture updates the same set returned `4 failed, 43 passed in 36.51s`: empty test double lacked seed, two old storage doubles lacked open_parquet, and two spawned child processes exited with AttributeError; their parent timed out. The spawned-worker test was not rerun after that crash, per footer.
- Static checks on two source and three test files: `ruff check`: `All checks passed!`; `ruff format --check`: `5 files already formatted`. Mypy win32 and linux each: `Success: no issues found in 2 source files` (after runtime edits). Scratch mutants: `not_run`; complete importer suite: `not_run` because the crashed subprocess regression was excluded. No GPU, network, paid calls or full suite, per brief.

### Fix round 2 configuration audit

| Behavior | Validated setting | Validation | Example | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Population admission | `concepts.probe.population_cache_max_bytes` | required positive integer in `ProbeSettings` | `configs/curation.example.yaml` | `test_shared_population_reads_multiple_row_groups`, `test_shared_population_refuses_from_metadata_before_decode`, `test_oversized_row_group_refused_before_decode`; schema override/refusal tests not rerun, no config change | configurable |
| Empty plan and index | none; schema and attempt identity unchanged | normal commit and resume | existing profile | `test_empty_plan_commits_and_resumes` and `test_no_concepts_commits_empty_plan_without_loading_s2` passed | protocol-bound, artifact-bound |
| Batch admission | derived from configured limit and float32 width | row-group metadata and decoded Arrow buffer admission checks | existing profile | multi-group and oversized row-group tests pass; true decoder peak not measured | safety-bound |

### Fix round 2 handoff

- **Work completed:** empty plans skip S2 and resume; committed population reads use Arrow batches, metadata admission and per-entry Python indexing; storage doubles updated.
- **Result and evidence:** final scoped run 50 passed including spawned workers and real-storage resume; two scratch mutants killed; final static checks above.
- **Important changes and reasons:** the existing resource budget governs admission; no profile or hashed identity changes. Large row groups can be refused conservatively.
- **Problems, risks and remaining work:** metadata size does not establish a hard bound on Arrow decoder working memory or dictionary expansion; recorded peak is an accounting estimate, not an observed peak. `.tmp/af23br2` is nonempty and was left as requested. GPU, network, paid calls and full suite not_run by brief.
- **Current status:** REVIEWING; strict decoder peak-memory guarantee remains unproven.
- **What was already done:** both initial regressions and added resume, worker, admission and accounting tests pass; checks and mutant evidence above.
- **What the next agent must do:** review or establish a hard decoder peak-memory bound before claiming full closure, and have the PM remove `.tmp/af23br2`.
- **What must not be repeated:** do not treat metadata accounting as a measured process peak; preserve the accepted IVF occupancy limit above.

## Fix round 3

- Step 0 (approved): reproduce both findings with real Parquet batches, correct admission and batch sizing, then run the requested scoped checks. No open questions. R-030, R-031, R-001.
- Classification: false budget refusal is must-fix; overflow is explicitly requested despite P3. Configuration impact: existing required positive `concepts.probe.population_cache_max_bytes` remains the only operational setting affected; profiles, validation and identity do not change. Float32 width remains artifact-bound; the row-group row count is protocol-bound.
- Research: delta review closes both round-2 findings; installed PyArrow `table.pxi:2801-2830` counts distinct full buffers and `__sizeof__` adds `nbytes`; `_parquet.pyx:1759` takes `int64_t`, and `parquet/core.py:540` forwards batches. Limits: degenerate IVF and strict decoder peak allocation bound remain accepted; no process peak measured.
- Plan: (in progress) red tests; minimal fix and sibling-site sweep; scoped green tests, scratch mutants, static checks and audit.
- Red unit regressions: after correcting a missing state fixture, the limited `test_t_af_23b_fix3.py` run produced `2 failed in 2.64s`: the 8 KiB case raised `ProbeStale`, and `2**80` raised `OverflowError` at PyArrow's int64 boundary. Next: fix accounting and batch size.
- Fix: charge full Arrow buffers plus wrapper excluding `nbytes`, reserve list overhead independently, and cap batch rows at row-group count. Sibling sweep found no other `iter_batches`, `get_total_buffer_size`, or `sys.getsizeof(batch)` admission sites in this module. Scoped tests running; Ruff and both mypy platforms passed.
- Green unit suite: limiter + `.venv/Scripts/python.exe -m pytest -p no:cacheprovider -q -n 2` on `tests/concepts/test_probe_stage.py`, `tests/probe/test_audit_f013_duplicate_centroid_content.py`, `test_probe_t032x.py`, `test_probe_units.py`, `test_t_af_23b_fix1.py`, `test_t_af_23b_fix2.py`, `test_t_af_23b_fix3.py`, `test_t_af_23b_population.py`: `64 passed in 87.29s`. Importer list obtained with scoped PowerShell Select-String because rg is unavailable.
- Scratch mutations through the limiter and `-p mutant_plugin`: removing `- batch.nbytes` killed by `test_population_payload_charged_once` (`1 failed, 1 passed`); removing row-group batch cap killed by `test_population_huge_budget_uses_row_group_size` (`1 failed, 1 passed`). Each compiled an isolated copied source file; runtime source was never mutated.
- Static results on changed runtime and test files: `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`; `mypy --platform win32 src/curation/probe/stage.py`: `Success: no issues found in 1 source file`; `mypy --platform linux src/curation/probe/stage.py`: `Success: no issues found in 1 source file`.

### Fix round 3 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Population memory admission | `concepts.probe.population_cache_max_bytes` | required positive integer in `ProbeSettings` and profile schema | `configs/curation.example.yaml`; dev inherits | `test_population_payload_charged_once`, `test_population_huge_budget_uses_row_group_size`, `test_shared_population_refuses_from_metadata_before_decode`, `test_oversized_row_group_refused_before_decode`, `test_shared_population_reads_multiple_row_groups` passed; schema tests `test_every_stage_key_overrides`, `test_every_stage_key_refuses_a_bad_value`, `test_every_stage_key_is_required` recorded in round 1, not rerun (no key change) | configurable |
| Arrow batch size | derived from budget, row-group row count and float32 vector width | positive batch size, bounded by row-group size | existing profile | huge-budget regression and multi-row-group regression passed | protocol-bound row count; artifact-bound float32 width; safety-bound positive minimum |
| Population identity and lifecycle | existing source, plan attempt and dimension | existing attempt checks and cleanup | existing profile | fix1 and fix2 suite passed; no identity or profile change | artifact-bound, safety-bound |

### Fix round 3 completion report and handoff

- **Work completed:** `src/curation/probe/stage.py` fixes population accounting and batch size; `tests/probe/test_t_af_23b_fix3.py` reproduces both failures and verifies green; this task file records evidence.
- **Result and evidence:** 64 scoped unit tests passed; two scratch mutants killed; static checks quoted above. Initial red test run had a fixture error and was corrected before the two genuine red failures. No measured process peak.
- **Important changes and reasons:** list reservation is conservative; buffer accounting uses installed PyArrow's documented full-buffer size and subtracts its `__sizeof__` payload. Row-group metadata caps the signed batch size.
- **Problems, risks and remaining work:** accepted limits: degenerate IVF and strict Arrow decoder peak allocation bound. Full suite, profile sweep, digest pins, GPU, network, downloads and paid calls `not_run` per brief; schema key and hashed record unchanged. Cleanup of `.tmp/af23br3` was blocked by the PreToolUse write guard; retained for PM cleanup, bytes reclaimed: 0.
- **Current status:** REVIEWING; fix round 3 done, pending PM review.
- **What was already done:** both regressions demonstrated red then green, prior scoped regressions passed, and two mutants killed.
- **What the next agent must do:** review this delta and retain the stated limits; PM owns merge and broader tests.
- **What must not be repeated:** do not treat accounting estimates as measured process peaks; do not reopen accepted IVF or Arrow decoder limits.
- **Noticed, not done:** existing worktree-wide uncommitted changes and prior scratch belong to earlier rounds or PM.

## Worker completion

- [x] **Changes** — Corrected shared population buffer and wrapper accounting and bounded Arrow batch size by row-group rows; added two regressions.
- [x] **Checks** — Both regressions failed before the fix; the scoped suite passed 64 tests, two scratch mutants were killed, and Ruff, formatting and both mypy platforms passed.
- [x] **Cleanup** — Cleanup of `.tmp/af23br3` was blocked by the PreToolUse write guard; scratch remains for PM cleanup. No processes remain running.
- [x] **Remaining** — PM review and scratch cleanup; accepted limits and `not_run` checks are documented in the fix round 3 handoff. No commit made.

## Fix round 1

- Continuation: the PM authorized waiting for the slot. The queued red run imported five pre-edit runtime modules from scratch snapshots. The implementation excludes operational budgets from fit/profile hashes, binds block rows into probe consumer identity, guards IVF search and commits a shared population with the plan.
- Red snapshot run: `8 failed, 1 passed in 0.79s`; the pass checked snapshot origins. Failures covered two worker-local caches, Flat and IVF1 full probing, calibrator and router block identity, fit and full-profile budget identity, and cutoff identity. Initial green regression: `8 passed in 0.66s` (before adding the spawned-worker test).
- Shared population now commits with the probe plan, reads each S2 population once in the parent and lets spawned workers load the committed copy; plan version `probe.v2` prevents resuming old plans. Scoped probe run: `2 failed, 123 passed`; failures were test-double neighbor count and have been corrected; delta/integration run in progress. Profile/pin run `4 failed, 52 passed in 226.88s`; four failures were a legacy test deleting a key now deliberately absent, corrected; no digest pins moved.
- Verification: corrected integration/pin delta `11 passed in 72.34s`; importer chunk `269 passed, 1 skipped in 28.19s`; profile schema/export chunk `610 passed in 341.84s`; two-worker, production export and regression delta `17 passed in 16.60s`. Schema regenerated with `python -m curation.profile.export --dir contracts/schemas --write`. Three scratch mutants (full IVF probing, block-row identity, decision budget identity) each failed their assertion; unmutated scratch baseline `3 passed in 1.65s`. Both mypy platforms reported `Success: no issues found in 6 source files` after runtime edits.
- Step 0 (approved): reproduce the four P2 and the requested P3, fix the causes, then run focused tests and audits. Unknowns: shared storage lifecycle, FAISS factory guarantees, and compatibility of historical identities. Finish: all five red-to-green or refuted, with scoped verification.
- Classification: the four P2 findings are must-fix; the P3 is explicitly in scope. Configuration impact: existing `concepts.tree.search` index factory, nprobe, train_rows, block_rows and cutoff govern search and identity; existing `concepts.probe.population_cache_max_bytes` and `decision.run.cluster_index_max_bytes` are validated operational resource bounds and must not alter result identity. Their schema and example profiles remain authoritative; no model, endpoint, device, or timeout choices are added. Shared population storage must preserve the existing configured bound and attempt freshness.
- Class sweep: parent membership and centroid construction, worker population reads, `ProbeScores`, routing and calibrator identity, fit identity and full-profile identity were traced; each affected path is covered by the listed tests.

### Fix round 1 configuration audit

Both example profiles inherit the base settings in `configs/curation.example.yaml`; schema is regenerated. The following rows cover settings whose handling changed in this round.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Shared population bound | `concepts.probe.population_cache_max_bytes` | required positive integer; admission failure | base; dev inherits | `test_every_stage_key_overrides`, `test_every_stage_key_refuses_a_bad_value`, `test_population_once_first_shard_and_release` | configurable |
| Cluster index bound | `decision.run.cluster_index_max_bytes` | required positive integer; admission failure | base; dev inherits | `test_a_non_default_value_is_taken`, `test_cluster_budget_required_and_validated` | configurable |
| Query batching and freshness | `concepts.tree.search.block_rows` | required positive integer | base; dev overrides | `test_calibrator_refuses_changed_query_blocks`, `test_router_identity_tracks_changed_query_blocks`, `test_the_reused_tree_search_is_validated_only_when_hard_negatives_are_on` | configurable |
| Indexed candidate selection | `concepts.tree.search.index.factory`, `.nprobe`, `.train_rows` | required factory and positive integers; refuse non-IVF, exhaustive nprobe and untrainable index | base; dev inherits or overrides | `test_nearest_concepts_index_matches_exact_and_ignores_old_cut`, `test_exhaustive_indexes_refused`, `test_small_population_flat_index_and_untrainable_index` | configurable |
| Former probe cutoff | `concepts.tree.search.exact_below_concepts` | nonnegative integer; probe results and identity ignore it | base; dev overrides | `test_cutoff_does_not_change_probe_identity`, `test_the_reused_tree_search_is_validated_only_when_hard_negatives_are_on` | configurable for S3; not a probe result input |
| Plan index file and version | `probe_population.parquet`, `probe.v2` | committed in plan attempt and state-checked | not a user choice | `test_two_workers_share_one_s2_read_per_shard`, `test_shared_index_is_read_by_two_spawned_workers` | protocol-bound / artifact-bound |

Remaining importer and configuration chunk: `540 passed in 82.38s`; budget refusal delta: `4 passed in 0.88s`; remaining S8 configuration-path sweep: `10 passed in 1.02s`; final constant-reuse delta: `2 passed in 14.21s`. Final Ruff: `All checks passed!`; format: `13 files already formatted`; mypy win32 and linux each `Success: no issues found in 6 source files`. Scratch cleanup removed 588,612,490 bytes, with no skipped entries.

### Fix round 1 research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Review failures | `.tmp/cli-jobs/af23br/001.result.md`, brief | Four P2 and one requested P3 | source-verified |
| Stage and consumer identity | `src/curation/probe/{stage,settings,calibrator,reader}.py`, `src/curation/router/run.py` | Stage previously hashed block rows but routing and calibrator did not | source-verified |
| Budget identity | `src/curation/profile/{config,load}.py`, `src/curation/export/run.py`, decision 675 | Budget-only differences preserve fit and resumed-export identity | source-verified |
| Storage and FAISS | `src/curation/storage/shards.py`, installed FAISS in regression tests | Plan commits data before state; Flat and fully probed IVF are refused | source-verified / CPU experiment |
| Sibling S2 reads | `src/curation/probe/{run,stage}.py` | Parent membership and centroids share S2 data with the committed worker index | source-verified |

### Fix round 1 handoff

- **Current status:** REVIEWING; fix round ready for independent review, not committed.
- **What was already done:** Four P2 and the requested P3 reproduced against scratch snapshots and fixed. Results and configuration rows are above; no digest pins moved. The plan carries the shared population; `probe.v2` invalidates older probe plans.
- **What the next agent must do:** Independently review shared-index freshness, retained memory accounting, FAISS admission, calibrator/routing identity and export compatibility. The PM owns merge selection and commit.
- **What must not be repeated:** Do not run the previous broad suite or bypass the limiter; previous broad-run failures are historical, not final-byte evidence.
- **Limits / not_run:** GPU, multi-node, object-store live and scale/performance measurements, network and paid calls were outside scope. Multiprocess index test uses a synthetic file; integration uses labelled thread workers. Selected test time exceeded the ten-minute target; no broad suite ran. No scratch or background process retained.

## Worker completion

- [x] **Changes** — Empty-plan resume and Arrow-backed population admission with per-entry Python index accounting; test doubles updated.
- [x] **Checks** — Scoped run 50 passed including spawned workers and real-storage resume; two scratch mutants killed; Ruff, format and both mypy targets clean.
- [x] **Cleanup** — Removed owned `.tmp/af23bg` (0.00 GB rounded); nonempty `.tmp/af23br2` remains for the PM. No test commands remain running.
- [x] **Remaining** — Strict decoder peak-memory bound is unproven; metadata is not a documented upper bound on decoded Arrow allocations. PM review and scratch removal remain; no commit made.

## Brief header

- **Goal:** Fix PF-002, PF-008 and probe exhaustive routing, retain PF-017 regression (R-030, R-031, R-032; decisions 672, 675, 702).
- **Done check:** bounded population work, indexed probe search and resume identity; regression and serial-equivalence tests, mutation, lint, type checks and requested single-process slot suite.
- **Scope:** probe, flags/run, decision/run, associated tests and relevant profile settings; no commit, GPU, network or paid calls.
- **Step budget / run limit:** about 70 calls / 180 minutes. **Trivial:** no. **Step 0:** approved in assignment.

## Step 0

1. **Unknowns and failure modes:** PF-002 reads every S2 shard per block; sharing must respect per-worker memory, content ordering, input freshness, multiprocessing and teardown. PF-008 filters the whole Arrow cluster population twice per shard; an index must preserve duplicate and representative behavior and be safe across threads. PF-017 already loads once; its remaining allegations are unproven. Probe nearest concepts selects exhaustive blocked search below the cutoff; an indexed route can change results and requires resume invalidation. FAISS training on small populations can fail and must refuse rather than silently switch to exhaustive search.
2. **Questions:** None pending: assignment approves implementation and specifies indexed route; unsupported small indexes must fail clearly.
3. **Plan:** (in progress) inspect sources, execution ownership, settings and reproductions; record configuration impact before runtime edits. Implement bounded population sharing/indexing and indexed-only routing, preserving semantics and resume identity. Run regressions, equality and operation-count checks, requested mutation and static checks, then the slot suite and audit. GPU and scale remain not_run.
4. **Class sweep:** probe/stage also reads shards for centroid sums and plans per block; probe/run sends blocks to worker processes. Decision/run filters clusters per shard; decision/inputs has other global reads to inspect. Flags/run loads once; flags/inputs materializes upstream population for eager computation. Probe nearest_concepts invokes the S3 exhaustive search below cutoff; inspect remaining scoped paths for similar routes.
5. **Pre-mortem:** stale shared data could cross attempts; unbounded cache could exhaust memory; shared state could race; missing FAISS or insufficient training rows could cause hidden fallback; unchanged stage hash could resume old results; equality tests must cover first-shard selection and cross-source representatives.

## Task brief

- **Task name:** T-AF-23b; **Responsible role:** assigned implementer; **Current status:** IMPLEMENTING.
- **Expected output:** scoped changes and evidence in this file; short PM report.
- **Constraints and security cautions:** CPU-only synthetic tests; project interpreter and slot limiter; no secrets, git writes, installs, network, GPU or model runs.
- **What must not be repeated:** do not treat PF-017 as a red test; do not create an unbounded process cache or exhaustive fallback.
- **Ignored evidence paths:** .tmp/repro copied reproductions, retained for PM.

### Research required before code

Audit T-AF-23 and PF-002/008/017; probe, flags and decision sites and reproductions; S3 route and installed FAISS behavior where used.

### Configuration impact

**Approved continuation, decision 702:** Add required positive integer `concepts.probe.population_cache_max_bytes` and `decision.run.cluster_index_max_bytes` to profile schema, example and respective validated runtime settings; both are operational budgets, not result identity. Probe workers own a one-source population cache tied to pinned S2 attempts, dropped with the worker and replaced when source changes; cache admission refuses a source above the configured budget. S8 owns a cluster lookup index in the bound per-run context, shared read-only by shard threads and released after the run. It preserves last-row behavior for duplicate occurrences and representatives. Index admission refuses above its configured budget. No process-global cache or cross-process dependency; each worker still computes and commits its own shard. Account resident arrays and retained Python objects, and avoid silently falling back to repeated global scans. Tests cover input identity, budget refusal, override, operation count, serial equality, and release.

Probe hard-negative search uses validated `concepts.tree.search` via `ProbeSettings._tree_search`: method, index factory, nprobe, training rows and block rows in `configs/curation.example.yaml`; count and neighbors in `concepts.probe.hard_negatives`. The old `exact_below_concepts` route must no longer control probe selection; route identity and candidate-affecting index settings must enter `ProbeSettings.view` so R-031 resumes cannot mix engines. Existing CPU/GPU settings, process count, VRAM and paths remain unchanged. Any new memory budget needs explicit validation, example and override/refusal coverage before use; unbounded cache is forbidden. Decision lookup is an in-memory structural change and adds no user configuration. Flags regression changes no runtime configuration.

**Decision 702 continuation:** The cutoff now bounds FAISS query blocks and is hashed together with block rows, factory, nprobe and training rows. A flat index has no nprobe parameter and accepts the neutral value 1; incompatible nprobe settings are refused. For scan elimination, options are per-worker RAM caches (duplicated per process and require lifecycle integration) or a stage-owned partition/index with a configured resource bound. Choose stage-owned index/partition so attempt identity and cleanup remain explicit; reject over-budget input rather than silently use an unbounded cache. The input budget must be a required validated profile key with example, override and refusal tests. PF-017 remains a counter-test, not a runtime change.

## Steps

- Research: PF-002 and PF-008 are reproduced repeated scans; PF-017 is a passing counter-test. S3 in this checkout still contains the audited old route; AUD1-02/03 describe the defect.
- Next: inspect worker ownership and safe indexed search before changing runtime bytes.
- Route: probe now always dispatches to the configured FAISS index; the hashed route marker invalidates old hard-negative plans. PF-017's one-load counter-test is retained.
- Next: validate route behavior and resolve bounded cross-worker population sharing and decision indexing.
- Static checks: Ruff check `All checks passed!`; Ruff format initially failed on a blank line, corrected, then `4 files already formatted`. Mypy win32 and linux each `Success: no issues found in 2 source files`.
- The targeted slot run is queued. Existing dev example `IVF16,Flat` may reject fewer than 16 training vectors; no fallback is introduced.
- Worker inspection: `src/curation/concepts/worker.py` owns process-lifetime `_Cache` and dispatches `ProbeTask`; it is outside this brief's edit scope. A correct bounded per-worker probe cache needs explicit ownership and teardown integration there, or another scoped architecture.
- Decision indexing requires preserving global representative semantics and a bounded design; no speculative global Python cache was introduced.
- Continuation: added a Flat FAISS route for small populations, refusal for incompatible Flat nprobe, cutoff-bounded query batches, and hash coverage for cutoff and block rows. Added small Flat and untrainable IVF tests. The scoped shared helper still rejects Flat and was not changed.
- Ruff check `All checks passed!`; Ruff format `4 files already formatted`; both mypy platforms `Success: no issues found in 2 source files`. Targeted pytest remains queued behind two other workers.
- Targeted slot run completed: `tests/probe/test_probe_t032x.py tests/flags/test_t_af_23b_pf017.py`: `22 passed in 4.87s` (unit). This covers Flat and untrainable IVF, route/cut behavior, and PF-017's one-load counter-test.
- PF-002 and PF-008 still need bounded indexes and a way to carry their required profile budgets to the worker and decision contexts; the original scope excludes those integration modules.
- The combined slot suite produced `1 failed, 3519 passed, 2 skipped in 2771.20s (0:46:11)`. The failure was ours: the calibrator schema rejected new stage-only search properties. It was fixed by keeping batching in `stage_view` and using an existing schema string for route freshness. The follow-up delta first exposed a test-fixture mutation (1 failed, 1 passed), fixed with an independent copy; final delta: `2 passed in 0.77s`. No pin assertion moved in the combined run; hard-negative stage and calibrator identity intentionally move via indexed route, cutoff and block rows.
- Mutation driver under `.tmp/af23b-mut/` ran four changed-line mutants in the shared slot, restoring each source by SHA-256: `mutants: 4/4 killed`. Its baseline after the schema fix was `27 passed in 1.97s`. Later test-only fixture correction passed the delta above.
- Final static checks: Ruff `All checks passed!`; format `7 files already formatted`; mypy win32 and linux each `Success: no issues found in 4 source files`. The project `purge_tmp.py purge-children .tmp af23b af23b-mut b` removed 1.13 GB; `.tmp/repro` retained.
- Decision 702 continuation: added bounded, attempt-validated worker-owned probe population cache and bounded run-owned S8 occurrence/representative index; both have explicit cleanup and fail on an insufficient budget. Added required profile budget keys and regenerated profile schema. First configuration/cache checks: `177 passed in 0.92s`; a wider run returned `4 failed, 539 passed` solely from old `stage_view` test doubles, now updated. Lifecycle/delta run queued.
- Two platform mypy checks on nine changed source files: `Success: no issues found in 9 source files`. Four new-line mutants prepared; not run yet.
- Focused lifecycle, operation-count, equality, bounded-admission and previously failing double tests: `16 passed in 6.79s`. S8 duplicate occurrences and representatives from another source are covered. Probe caches are per worker and hold one source at a time, so switching a worker back to an earlier source can reread that population; this is a bounded performance limit, not cross-worker shared state.
- Four mutants on the new probe/S8 cache and lookup lines were killed and source files restored by SHA-256. The sweep also found repeated whole-plan reads: the worker cache now retains a budgeted index keyed by the plan attempt, preserving input row order. The combined CPU suite is queued to validate that additional change and profile pins.
- The subsequent slot run accidentally included all CPU tests rather than the requested importer subset. Pytest stopped with `MemoryError` while formatting a failure: `7 failed, 6195 passed, 17 skipped, 12 deselected, 10 warnings, 8 errors in 7825.97s (2:10:25)`. No failure details or pin outcomes were emitted; these failures are unclassified and cannot be called regressions or passes. A focused final-byte run is queued. A read-only process query was denied by Windows; no retry was attempted.

## Completion report

- **Work completed:** Indexed probe routing, flags regression, bounded per-worker probe population/plan cache, and bounded per-run decision cluster index.
- **Result and evidence:** Combined suite on pre-fix bytes `1 failed, 3519 passed, 2 skipped in 2771.20s (0:46:11)`; failure fixed and final delta `2 passed in 0.77s`. Four mutants killed; source restored by hash. Ruff and both mypy targets pass as recorded above. GPU and scale acceptance not_run by brief. The complete suite was not repeated after the delta.
- **Important changes and reasons:** Indexed route marker, cutoff and query block size enter hard-negative probe stage identity. The calibrator's search method identity also changes so old route calibrators are refused. Small populations can use Flat or fail clearly when IVF training is impossible, as specified by decision 702.
- **Problems, risks and remaining work:** The broad run stopped in pytest with MemoryError and did not identify its failures; classify them with a scoped run. A Flat index or fully probed IVF can execute exhaustive comparisons by user choice. The final-byte requested suite and full configuration audit remain incomplete.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Findings and route | tasks/active/T-AUDIT1201.md PF table, AUD1-02/03 and T-AF-23 | raw | repeated scans; S3 cutoff routes to all-pairs | source-verified |
| Probe route | src/curation/probe/stage.py and concepts/tree/neighbors.py, checkout | raw | probe dispatches exact below cutoff, indexed above | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Indexed route identity | `concepts.tree.search.method`, `index.factory`, `index.nprobe`, `index.train_rows`; `concepts.probe.hard_negatives` | `ProbeSettings.from_values` validates keys | `configs/curation.example.yaml` | `test_small_population_flat_index_and_untrainable_index`, `test_the_reused_tree_search_is_validated_only_when_hard_negatives_are_on` passed; override coverage incomplete | configurable; route marker artifact-bound |
| Query block size | `concepts.tree.search.block_rows` | positive integer | `configs/curation.example.yaml` | Override and refusal execution not established | configurable |
| Former exhaustive cutoff | `concepts.tree.search.exact_below_concepts` | nonnegative integer; bounds query batches below the cutoff | `configs/curation.example.yaml` | `test_nearest_concepts_index_matches_exact_and_ignores_old_cut` and invalid cutoff test passed | configurable |
| Probe worker population/plan cache budget | `concepts.probe.population_cache_max_bytes` | required positive integer in `ProbeSettings` and profile schema | `configs/curation.example.yaml` | `test_every_stage_key_overrides`, `test_every_stage_key_refuses_a_bad_value`, `test_every_stage_key_is_required`, `test_population_once_first_shard_and_release`; shared-block plan/read regression added and pending combined run | configurable |
| S8 cluster index budget | `decision.run.cluster_index_max_bytes` | required positive integer in `DecisionSettings` and profile schema | `configs/curation.example.yaml` | `test_a_non_default_value_is_taken`, `test_cluster_budget_required_and_validated`, `test_index_once_equals_serial_filter_and_releases` | configurable |
| S2 attempt and plan identity | source S2 digest, S2 attempts and plan attempt | checked on reuse; plan index invalidated on attempt change | committed S2 and probe plan tables | `test_population_once_first_shard_and_release`, `test_probe_blocks_share_population_read` | artifact-bound |
| Cache lifetime | worker lifetime for probe; run/replay context for S8 | explicit cleanup on success and failure | not a deployment choice | `test_worker_releases_cache_on_stop_and_failure`, `test_stage_releases_index_on_success_and_failure` | safety-bound |

## Handoff

- **Current status:** TESTING; focused CPU suite queued after broad run stopped, final audit and pins pending.
- **What was already done:** indexed probe dispatch, stage and calibrator identity, PF-017 regression, bounded probe and decision indexes and four killed cache mutants as recorded above.
- **What the next agent must do:** classify broad-run failures, verify final-byte importer tests and pins, complete configuration audit and clear remaining scratch.
- **What must not be repeated:** do not treat the combined suite's pre-fix failure as a final-byte failure; do not introduce an unbounded cache or silently change the configured FAISS factory.

