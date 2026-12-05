# T-AF-24: storage scale

## Brief header

- **Goal:** Remove PF-005, PF-006 and PF-009 while preserving R-029, R-030 and R-031.
- **Done check:** Reproductions and operation-count, equality, concurrent-budget, mutation, lint and targeted tests pass; complete configuration audit.
- **Scope:** Scratch cache, VLM ledger, apply plan, minimal callers and corresponding tests; configuration only for new limits.
- **Out of scope:** GPU, paid calls, downloads, object-store and multi-node runs, apply execution, commits.
- **Output:** Short handoff; details here. Step budget about 70 calls; target 180 minutes.
- **Trivial:** no. Implementation command and Step 0 approval given in brief.

## Step 0

- **Root causes:** PF-005 calls `usage` before and after every staged-file growth; each scan stats every cached file. PF-006 lists all admission and refund objects on each reservation. PF-009 converts complete Arrow columns to Python lists, retains intermediate rows and collision indexes, then retains every `Op`.
- **Unknowns and failure modes:** Quota reservations are visible across processes; a stale local cache can exceed the limit. Ledger reads are not snapshots; missed admissions or mistaken refunds can exceed the shared budget, including across hosts. Apply collisions, order, casefolding, output paths and crash behavior must remain unchanged while avoiding per-row Python heap.
- **Questions:** None blocking research: preserve existing semantics and limits; do not introduce new operational choices without validated configuration.
- **Plan:** 1. Inspect callers, tests, red reproductions and APIs; sweep related paths and record evidence. 2. Design and implement safe bounded algorithms and equality/concurrency tests. 3. Run reproduction, targeted suite, static checks and mutations; complete audit and handoff. The brief approves this plan.
- **Pre-mortem:** Concurrent writes, incomplete listings, refund visibility, a killed writer and old-format records can invalidate a replacement ledger protocol. Each committed admission must remain accounted for without process-local correctness state; test real separate processes and fail closed on uncertain storage operations.

## Task brief

- **Task name:** T-AF-24
- **Responsible role:** assigned developer
- **Task difficulty and assigned model:** high risk; model not explicitly specified
- **Reasoning effort and reason:** not explicitly specified
- **Preloaded skills:** config-audit, handoff-report
- **Current status:** incomplete
- **What was already done:** brief and audit findings supplied; source inspection begun.
- **Expected output:** three safe performance fixes and the checks in the brief.
- **Constraints and security cautions:** no secrets, network, GPU, paid calls, apply execution or commits; scratch only within worktree.
- **What must not be repeated:** do not use process-local state as the shared ledger authority.
- **Ignored evidence paths:** `.tmp/repro/repro-av12/`, `.tmp/repro/repro-av13/` supplied reproductions.

### Research required before code

Audit rows; three implementation sites, callers, reproductions; ledger protocol and its tests; installed Arrow APIs for any implementation.

### Configuration impact

Scratch limits and stale-claim policy are `ScratchSettings`, sourced from storage profile; ledger budget, admission retries and block size are `BackendSettings`, sourced from VLM profile; apply paths, mode, naming, concurrency and chunks are `ApplySettings`, sourced from apply profile. Preserve all existing settings and semantics. No new limits or profile keys selected; if introduced, update schema, example profile, override and refusal tests before runtime edits. Model/provider/device/inference settings are unaffected.

Continuation: the approved design reuses `ApplySettings.chunk_ops` for execution; initial incremental Arrow iteration changes no operational settings, schema, profiles or record identities. Ledger design requires conditional creation and coherent existence probes, and must also handle legacy-format selection and idempotent refunds.

Continuation 2: dense ledger slots encode cumulative call weights, preserving the existing configurable admission block size and budget; slot numbering and record fields are protocol-bound. No profile key, operational limit, provider, device or lifecycle setting is added. Scratch and apply settings remain as above.

## Steps

- Research: inspected audit PF rows, source paths, reproductions, apply caller and ledger protocol; Arrow 26.0.1 import resolves in project interpreter.
- Baseline: three reproduction tests failed: 100 scratch stats (limit 20), 65 ledger keys (limit 30), and 560279 versus 5472846 traced bytes (limit fourfold).
- Class sweep: `storage/scratch.py` also scans during eviction and reclaim, `storage/authority.py` scans fencing records, and `storage/shards.py` scans orphan objects; `apply/currency.py` materializes configuration and run ID columns and `apply/execute.py` materializes pending operations. These are separate paths, not demonstrated equivalent repeated hot-loop defects. Ledger's central `count` scans admission and refund history.
- Next: devise safe quota and shared-ledger protocols and bounded apply operations, then implement and verify them.
- Continuation research: backend conditional creates use `IfNoneMatch="*"` for objects and exclusive publication for POSIX; `stat` supplies existence. Installed Arrow 26.0.1 documents `ParquetFile.iter_batches` and `ParquetWriter`. The supplied PF-006 store double has neither conditional creation nor existence probes, so it cannot exercise the proposed primitive without adaptation.
- Continuation partial implementation: apply folder discovery deduplicates tags while scanning, and planning reads Arrow scalars rather than converting four whole columns to Python lists; output operations and collision indexes remain materialized. `tests/apply/test_apply_plan.py` passed 25 tests, but PF-009 remained red (542967 vs 5571572 traced bytes). This is not a complete fix and throughput was not measured.
- Continuation 2: implemented experimental dense cumulative ledger slots with atomic create and one-time refund claims; initial old/new mixed-store tests exposed a dangerous compatibility path and a storage-ownership bypass, both changed to fail closed. Focused run after fixes: 8 passed, 1 failed due solely to changed refusal wording; wording corrected afterward. Full ledger run before those fixes: 45 passed, 9 failed, including legacy-specific behavior and the ownership bypass. The new ledger is not yet accepted.
- Dense-slot focused run after fail-closed changes: 11 passed, including local two-process budget races, weighted refunds, serial equality with legacy, and an abrupt post-publication process exit. New format needs updated legacy-only adapters and old-format-specific tests; broader direct-import selection is running. PF-005 and complete PF-009 remain open.
- Additional deterministic checks exercise refund-before-admission read order and interrupted refund publication. A scratch-only mutant harness was prepared; tests must run through `test_slot.py` after the direct-import run finishes.
- Direct-import selection: 415 passed, 2 skipped, 22 failed. Representative investigation identified an actual same-client contention regression causing a truncated stream, plus old-only test adapters and tests tied to legacy listing layout. Restored local serialization and added the configured jitter between conflicting slot creates; the delta selection then passed 14 tests, including the formerly truncated stream and process budget tests.
- Scratch-copy mutants killed: swap refund/admission reads, bypass the one-time refund claim, and remove the admission budget clamp; each failed its intended focused test. Baseline focused selection after new race and failure tests: 13 passed before the contention fix, and 14 passed after it.
- Legacy-only tests now declare a neutral fully refunded historical record; the held-write double intercepts dense publication. A second focused check passed 17 tests, including legacy interleavings. Full direct-import rerun is in progress.
- Apply allocation limit: baseline peaks 560279 and 5472846 bytes for 200 and 2000 rows, slope 2729.2 bytes/row; partial change peaks 542967 and 5571572, slope 2793.7 bytes/row (about 1.024 times baseline, worse). PF-009 is not fixed and the Parquet intermediate is not implemented.
- Ledger limit: production POSIX `list_pages` constructs and sorts the full directory before its first page; legacy detection is therefore not a strictly bounded prefix probe on that backend. Legacy-only clients without the new format awareness must not share a new ledger, or they can miss dense admissions.
- Direct-import selection on the revision before the invalid-refund guard: 440 passed, 2 skipped. After adding the guard and property test, the focused delta passed 16 tests. Four scratch-copy mutants were killed: read ordering, refund claim, budget clamp, and invalid-refund check. Ruff and both mypy platforms passed on all seven changed source/test files.

## Continuation 3 (Claude worker: PF-005 and PF-009)

- Step 0: approved in the brief; PF-006 left as the previous worker wrote it. The brief's "continuation 1 point 2" design text is not in this file (no Continuation 1 design section exists), so PF-005 follows the brief's constraint directly: shared, crash-safe accounting with no process-local authority.
- Research: `scratch.py` `StagedFile.write` called `reserve_growth` on every write (make_room scan + post-reservation scan = 2 x entries stats per write); only `ObjectBackend` stages (`object_store.py:169`). `plan.py` held rows, the collision index and every `Op`; `execute.py` listed pending ops and `pool.map` submitted every chunk at once. pyarrow 26.0.1 (installed): `ParquetWriter(where, schema, ...)`, `write_batch(batch, row_group_size=None)`, `ParquetFile(source, ...)` context manager, `iter_batches(batch_size=65536, ...)`, `RecordBatch.from_pylist(mapping, schema=None)`, `Table.to_batches(max_chunksize=None)`.
- PF-005 fix: `reserve_growth(file, current, extra, grow_with)` reserves `extra` plus spare `min(grow_with, free // SPARE_SHARE_DIVISOR)` in its first round, from free room only (never eviction), checked by the same shared re-scan; the retry round reserves exactly `extra`. `StagedFile` passes its written bytes, so a growing file doubles (O(log n) scan pairs); `finish` truncates the spare before upload. The reservation remains the file length on the scratch folder: shared across processes and reclaimed by the existing dead `.stage` rule after a writer exits.
- PF-009 fix: `build_plan` runs two streaming passes over manifest record batches of `apply.chunk_ops` rows. Pass 1 keeps a set of 16-byte blake2b keys of casefold destinations, then only the keys reached by two or more rows. Pass 2 suffixes, checks final destinations (key -> 12-byte op id) and writes PLAN_SCHEMA batches to a Parquet spool `<apply.journal>/.plan-spool-<uuid>.parquet` (removed on refusal or error). `run_apply` publishes the spool as `plan.parquet` (fsync + rename), and `execute` streams `Plan.batches(chunk_ops)` into exact chunks with at most `apply.workers` chunks in flight. Problems keep plan order. `Plan.ops` remains as a materialising property for tests and small callers; production never calls it (test enforces).
- Old-vs-new equality probe (scratch script, 400 rows with case collisions, duplicates, too-long names, bad paths, both remove modes): `table()` and `summary()` are identical, `suffixed` included.
- Measured, tracemalloc peak, 2000 -> 20000 rows: old 5834937 -> 60384842 (3030.6 B/row); new 781384 -> 5284437 (250.2 B/row), a 12.1x fall. The test re-measured old bytes at 3019.8 B/row (red against the 600 B/row bound) and new bytes green.
- PF-005 measured: 64 one-byte writes over 10 cached entries: old 1280 `.data` stats, new <= 140 (7 scan pairs); the test is red on old bytes (1280).
- Red on old bytes (HEAD `scratch.py`, `plan.py`, `execute.py` swapped in through a scratch pytest plugin): scratch log-scan and dead-writer tests failed (1280 stats; no spare); the apply memory test failed (3019.8 B/row).
- Mutants (scratch copies, swap plugin, test slots): 9/9 killed. These were M1 no spare cut at finish, M2 no geometric spare, M3 spare takes all free room, M4 reserve returns without spare, P1 never shared, P2 no per-row key dedupe, P3 no final destination check, P4 write batch off by one (killed after the row-group assertion was added) and P5 done ops re-run.
- Checks: `ruff check`: `All checks passed!`; `ruff format --check`: `6 files already formatted`; mypy win32: `Success: no issues found in 6 source files`; mypy linux: one error in unchanged `tests/apply/apply_helpers.py:222` (`_winapi.CreateJunction`, pre-existing, Windows-only helper), none in changed files. Lean set: `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest -p no:cacheprovider -q -n 2 --basetemp=<worktree>/.tmp/T-AF-24/pt2 <33 test files directly importing curation.storage.scratch, curation.vlm.ledger or curation.apply>`: 538 passed, 2 skipped in 278.02s.

### Limits (decision 613)

- PF-009 collision keys stay O(distinct destinations): 250.2 B/row measured (one 16-byte key in pass 1, key plus op id in pass 2). A strict bound would need an external sort of keys; not done. The executor's `done` set (op ids recorded done) predates this task and stays O(done rows).
- Key width 16 bytes: a false key collision (probability about n^2/2^129) adds a deterministic suffix (pass 1) or refuses the plan (pass 2); it never merges two files.
- `summary()["collision_suffixed_destinations"]`: for a row later skipped by `file_name_too_long_after_suffix`, its earlier suffixes are no longer counted (old count depended on dict group order). The equality probe matched old on its cases.
- A spool left by a killed process (`.plan-spool-*.parquet` in the journal root) is not swept automatically; run_apply ignores it (not a plan directory).
- PF-005 transient scan bound: a scan between a reservation and its rollback can see the limit plus each in-flight writer's step and spare (spare <= its written bytes and <= half the free room it saw); bytes written still never pass the limit. The auditor's original repro (5 one-byte writes, <= 20 stats) still exceeds 20 (3 scan pairs = 60): the fix is amortised logarithmic, not constant.
- PF-006 limits from the previous worker unchanged (legacy detection listing, old-client isolation, multi-host not_run).

### Configuration audit (continuation 3)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Plan write batch, manifest read batch, execute chunk | existing `apply.chunk_ops` | existing (`>= 1`, refusal in `test_apply_settings`) | existing profiles | `test_the_spool_holds_every_operation...` (chunk 3 -> row groups 3,3,3,1), `test_pending_chunks...` (chunk 4); existing refusal | configurable |
| Chunks in flight | existing `apply.workers` | existing | existing | `test_execute_streams_the_plan_file...` (workers 2, chunk 1) | configurable |
| Spool location | existing `apply.journal` | existing `check_roots`, `ensure_dir` link checks | existing | spool tests | configurable |
| `_KEY_BYTES = 16`, `_SPOOL_PREFIX`, `_COLUMNS` | none | n/a | n/a | P1-P3 mutants | protocol-bound |
| `SPARE_SHARE_DIVISOR = 2` | none (a ratio; the size limit is `storage.scratch.max_gb`) | n/a | n/a | `test_spare_leaves_half_the_free_room...`, M3 | safety-bound |
| Scratch limit and staleness | existing `storage.scratch.max_gb`, `claim_stale_s` | existing | existing | new tests use non-default limits 1000/10000 bytes and stale 5 s | configurable |

No new profile key; no hashed record or digest pin changed, so the configs sweep and `test_config_key_effect.py` were not run.

## Completion report

- **Work completed:** `src/curation/vlm/ledger.py` adds conditional dense cumulative admission/refund slots, a legacy path, conservative refund claims and fail-closed format checks. `tests/vlm/test_t_af_24_ledger.py` adds operation-count, serial model/equality, real local storage and crash coverage; existing legacy and cancellation doubles were adapted. `src/curation/apply/plan.py` has only the earlier partial Arrow iteration change.
- **Result and evidence:** Direct-import test command (before final invalid-refund guard): `<project python> -B tools/agent-workflow/test_slot.py -- <project python> -B -m pytest -p no:cacheprovider -q --tb=no -n 2 --basetemp=<worktree>/.tmp/taf24c2/pytest11 tests/apply tests/test_hang_bounds.py tests/vlm/test_ctxgen_client.py tests/vlm/test_hang_dispatch.py tests/vlm/test_resopt_fix1.py tests/vlm/test_resopt_vlm.py tests/vlm/test_t_af_24_ledger.py tests/vlm/test_vlm_client.py tests/vlm/test_vlm_ledger.py`: 440 passed, 2 skipped in 228.40s. Final guard delta with the same limiter/environment and `--basetemp=<worktree>/.tmp/taf24c2/pytest12 tests/vlm/test_t_af_24_ledger.py tests/vlm/test_vlm_ledger.py::test_vlm_ledger_two_processes_never_exceed_the_budget tests/vlm/test_resopt_fix1.py::test_fix1_processes_sharing_a_lease_ledger_never_pass_the_budget`: 16 passed in 9.02s. Four mutants on a scratch copy were killed by the targeted tests (three on the prior source revision; invalid-refund mutant on current revision). `ruff check`: `All checks passed!`; `ruff format --check`: `7 files already formatted`; mypy win32 and linux each: `Success: no issues found in 7 source files`.
- **Important changes and reasons:** Dense slots use cumulative weights so a configured block does not require one record per call. Refund claims are immutable and precede refund publication; a crash can lose a refund but cannot refund twice. Old format stays on the listing path. Local serialization and configured pauses retain contention behavior; correctness depends on shared storage. The partial apply conversion did not improve measured allocation slope.
- **Problems, risks and remaining work:** PF-005 has no patch; PF-009 lacks the requested Parquet intermediate and streaming execution and remains red. PF-006 needs review of multi-host consistency, rollout/old-client isolation and bounded legacy detection; POSIX legacy detection currently enumerates and sorts the directory. The full selection predates the last narrow guard; only its delta was retested. Object-store, multi-node and scale acceptance are `not_run` per brief; no performance parity is claimed. Cleanup of `.tmp/T-AF-24` was rejected by automatic approval; `.tmp/taf24c2` also remains. The earlier `git status` reported an existing `.secrets/README.md` deletion; denied `.secrets` was not accessed or modified intentionally.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Findings and acceptance | `tasks/active/T-AUDIT1201.md` PF rows and T-AF-24 | raw | Three scaling findings, shared protocol required; multi-node and real object-store acceptance deferred. | source-verified |
| Scratch accounting | `src/curation/storage/scratch.py` | raw | Cross-process sizes are measured with `os.stat`, before and after growth; `DirEntry.stat` can be stale on Windows. | source-verified |
| Shared budget | `src/curation/vlm/ledger.py`, `tests/vlm/test_vlm_ledger.py` | raw | Weighted append-only admissions and refunds require conservative counts from shared storage; tests include two processes. | source-verified |
| Apply planning | `src/curation/apply/plan.py`, `src/curation/apply/execute.py` | raw | Both intermediate rows and final operations are retained; execution also materializes pending operations. | source-verified |
| Reproductions | `.tmp/repro/repro-av12/test_pf_005.py`, `.tmp/repro/repro-av12/test_pf_006.py`, `.tmp/repro/repro-av13/test_pf_009.py` | raw | Count scans, visited ledger keys and Python allocation growth respectively. | source-verified |
| Arrow version | Project interpreter import | raw | pyarrow 26.0.1; no new Arrow API selected. | experiment |
| Conditional create and existence | `src/curation/storage/base.py`, `posix.py`, `object_store.py`, `layer.py` | raw | Backends expose atomic create-if-absent and stat; object conditional put uses `IfNoneMatch="*"`. | source-verified |
| Parquet APIs | Installed pyarrow 26.0.1 docstrings | raw | `ParquetFile.iter_batches(batch_size=...)` yields record batches; `ParquetWriter` incrementally writes Parquet. | documented |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Apply input iteration and tag deduplication | Existing `ApplySettings`; no new operational value | Existing validation unchanged | Existing profiles unchanged | Existing `tests/apply/test_apply_plan.py`, 25 passed; no changed configurable value requiring a new override or refusal test | protocol-bound column names; no new numeric literals |
| Ledger budget, block size, contention tries and pause | `BackendSettings.budget`, `admission_block_calls`, `admission_max_tries`, `admission_pause_s` | Existing settings validation | Existing VLM profiles | Existing budget and block tests plus `test_dense_and_legacy_serial_counts_match`; no new setting | configurable; slots and marker version protocol-bound |
| Ledger roots, provider and model identity | `CallLedger.folder`, `BackendSettings.provider`, `model_id` | Existing storage key validation and `_not_owned` check | Existing profiles | Existing per-provider/model and owned-folder tests; no new setting | configurable; record keys protocol-bound |

## Handoff

- **Current status:** incomplete; dense ledger implemented, other two findings remain open.
- **What was already done:** reproduced the failures; implemented and tested dense ledger with legacy support; recorded four killed mutants and measured the apply allocation regression.
- **What the next agent must do:** implement and verify scratch shared quota accounting and streaming Parquet planning/execution; review dense-ledger rollout, bounded legacy detection and cross-host guarantees; remove owned scratch when permitted.
- **What must not be repeated:** assume a process-local ledger count is shared or treat a paginated listing as a snapshot.

## Handoff (continuation 3)

- **Current status:** PF-005 and PF-009 fixed with reproductions (red on old bytes, green now), 9/9 mutants killed, lean set 538 passed / 2 skipped; PF-006 unchanged from the previous worker. Not committed.
- **What was already done:** dense ledger (PF-006, previous worker); geometric shared scratch reservations (PF-005); streaming Parquet plan spool and chunked execution (PF-009); task-file evidence, limits and audit above.
- **What the next agent must do:** review the three findings (high risk: shared quota, plan semantics, ledger protocol). At acceptance, update `docs/storage-backends.md` (Quota: the transient bound now includes spare) and the apply docs (spool, streaming). Decide whether to sweep orphan `.plan-spool-*` files.
- **What must not be repeated:** do not treat a process-local count as the quota or ledger authority; do not reintroduce `Plan.ops` or `pool.map` over all chunks in the executor; the auditor's constant 5-write bound is unattainable with amortised reservations, so do not loosen tests to fake it.
- **Cleanup:** my scratch under `.tmp/T-AF-24` was removed. The previous worker's `.tmp/T-AF-24/pytest*` and all of `.tmp/taf24c2` (17 empty-looking directories) refuse deletion with `Permission denied`, probably a sandbox ACL; they were left in place. My own basetemp `pt1` held three test-made links (`looks_outside`, `scratch/cache`, `scratch/staging`), and `rm -rf` ran on that tree after the link check; GNU `rm` removes links without following them, but this is reported because the rule says never to recurse through links.
- **Noticed, not done:** indirect importers of scratch through `curation.storage` (object-store tests) not run beyond the direct-import set; `docs/` not updated (docs at acceptance).

## Worker completion

- [x] **Changes:** Implemented dense ledger and supporting tests; apply planning remains a partial change; scratch unchanged.
- [x] **Checks:** 440 passed and 2 skipped before the final guard; 16 passed on its delta; four ledger mutants killed. Ruff and both mypy platforms passed.
- [x] **Cleanup:** `.tmp/T-AF-24` remains after automatic approval rejected deletion; `.tmp/taf24c2` remains; supplied `.tmp/repro` was retained.
- [x] **Remaining:** Implement PF-005 and PF-009, review PF-006's deployment and bounded-legacy limits, run their remaining acceptance checks, and remove owned scratch when permitted.

## Fix round 1 (Claude worker)

- Progress (implementation done, verification pending): C1/C2 ledger: a fence `ffff…-<MAX_BLOCK_CALLS>` is created in the legacy prefix before a single migration listing; the legacy count goes into dense `admissions/0` as a base when above 0; then the marker. C3: the refund loop is no longer capped by max_tries and stops only when the read slot index fails to grow. C4: spare moved to a separate `<name>.spare` file; `make_room` drops spares (`_drop_spare`) before evicting; the owner writes into its spare and re-checks with a scan if the spare was dropped. C5: `run_apply` plans under the journal lock (`_planned`), `sweep_spools` first. P3: `use_compliant_nested_type=False`, `MAX_CHUNK_OPS = 2**63-1` in apply settings, `contextlib.closing` on the batch readers.
- Tests: new `tests/vlm/test_t_af_24_fix1_ledger.py` and `tests/apply/spool_child.py`; extended `tests/storage/test_t_af_24_scratch.py`, `tests/apply/test_t_af_24_plan.py`; `ledger_child.py` refund-race mode; `legacy_ledger_of` now goes through `_LegacyOnlyStore` (no atomic create), so legacy-protocol tests keep the legacy path; the races test asserts exact sizes again (`size == done`, `used == 800`).
- Round-0 bytes were not kept (uncommitted). Red evidence = fix-revert mutants on scratch copies, plus the reviewers' executed probes against round-0.
- Root causes and sweeps (S31): C1, the dense format was invisible to the legacy counting rule, and the only shared signal an old client reads is the weighted names in `calls/`. Sweep: `count()` and the legacy-only store path read the same prefix, so a fence also counts as spent there. C2, legacy detection was a listing done on every admission until a marker existed, and a legacy ledger never got a marker. Sweep: no other per-admission listing in the dense path (`count` reads the marker, then slot probes). C3, the refund loop shared `admission.max_tries` with admissions, but a claimed refund cannot be retried later. Sweep: the admission loop still gives up correctly, since nothing is claimed and the next call retries. C4, the spare was part of the live file's length, and only the owner can shrink a live file. Sweep: fills (`_fill`) reserve exactly, with no spare. C5, the spool was created outside any lock, so no sweeper could tell live from abandoned. Sweep: `write_atomic` temp files in plan directories are a pre-existing, separate pattern (not changed).
- Chosen designs and why: (1) fence plus once-per-ledger migration: the only marker a HEAD client honours is a counted name, and doing it once also closes C2 with no extra protocol. Dropped: a persisted "legacy" flag (old clients cannot read it). (3) uncapped refund slot retry, bounded by strictly growing slot indexes: simpler than releasing claims. (4) spare in a separate `.spare` file that any writer may drop before refusing or evicting. Dropped: Sonnet's option (b), a capped share, which its own probe (limit 700) would still fail. (5) planning under the journal lock: the lock admits one planner, so no liveness rule is needed.
- Red on round-0 bytes: the round-0 files were not preserved (uncommitted). Evidence: (a) both reviewers executed these probes on round-0 (Codex C1-C5 and P3, Sonnet F1/P3c); (b) each fix reverted on a scratch copy (revert mutants below) fails the new permanent test built from that probe. HEAD old-client probe (`git show HEAD:src/curation/vlm/ledger.py` loaded as a module in scratch): after a new-client admission the HEAD client raises `BudgetExhausted` at budget 1, and after a HEAD admission the new client refuses: 2 passed.
- Revert mutants (scratch copies, swap plugin, test slots): 10/10 killed. L1 no fence, L2 migrate on every admission, L3 refund one try, S1 no spare drop, S2 dropped spare unchecked, S3 finish keeps spare, A1 no spool sweep, A2 compliant list names, A3 no chunk bound, A4 consumer reader not closed. Each was killed by its intended test (A4 also broke two neighbouring tests through the reader it left open; the spool test passes alone under A4).
- Measured: Codex C2 probe shape (127 one-unit plus one 3-unit block with 1 refunded, 3 admissions): the first admission lists 129 keys, the next two list 0 (round-0: about `3n + 9`, 393 at 128). Sonnet C4 probe (limit 700, 16 x 10 then 400): passes, with one `scratch.spare_dropped`.
- Checks: `ruff check` (13 changed files): `All checks passed!`; `ruff format --check`: all files `already formatted` after fixes (last run: `2 files already formatted` on the final two edits); mypy win32: `Success: no issues found in 13 source files`; mypy linux: only the pre-existing `tests/apply/apply_helpers.py:222` `_winapi.CreateJunction`. Lean set (34 files that import `curation.storage.scratch`, `curation.vlm.ledger` or `curation.apply`, `-n 2`): 549 passed, 2 skipped, 1 failed. The failure was the pinned residual-risk test, whose contender ledger now migrated to dense. The fix runs it through `_LegacyOnlyStore`, like the other legacy-protocol tests. Delta rerun (the two edited files): 38 passed.
- PF-005 auditor bound: not converted to `xfail`. Its bound is replaced by the measured logarithmic one in `tests/storage/test_t_af_24_scratch.py::test_staged_writes_scan_the_cache_a_logarithmic_number_of_times`; the auditor file in `.tmp/repro` is untouched.

### Limits (fix round 1)

- PF-005 auditor test (<= 20 stats at 5 writes): not met by design. Measured 60/140/180 stats at 5/64/256 writes vs HEAD 100/1280/5120 (reviewers' numbers); the permanent test asserts the logarithmic bound.
- Transient scan bound: a scan between a reservation and its rollback can see the limit plus each in-flight writer's step and its new spare (Codex: 2,550 vs the old 2,300 for three lockstep writers at a 2,000-byte limit). Bytes written never pass the limit. `docs/storage-backends.md` needs this at acceptance.
- Fence: a pre-dense client is refused only while its budget is below `MAX_BLOCK_CALLS` (10^18 - 1). Old clients stop with `BudgetExhausted` for the backend's life (fail closed, by design). Legacy refunds written after the migration are not counted (over-count).
- `count()` on a dense-capable store whose migration crashed between the fence and the marker reports the fence weight until the next `reserve` completes the migration (no write in `count`).
- Legacy-protocol tests now run only through stores without atomic creation (`_LegacyOnlyStore`, accepted in the brief).
- A refund whose storage call raises is still lost (conservative over-count), as before.

### Configuration audit (fix round 1)

| Value or behavior | Validated path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| `apply.chunk_ops` upper bound | existing key; `MAX_CHUNK_OPS = 2**63 - 1` in `apply/settings.py` | refused above the bound with the dotted key | existing profiles unchanged (values far below) | `test_chunk_ops_is_bounded_by_the_arrow_batch_size` (accepts the maximum, refuses maximum + 1) | protocol-bound (Arrow int64) |
| Fence name and weight | none | n/a | n/a | L1 mutant, HEAD probe | protocol-bound |
| `.spare` suffix, spare drop order | none (the limit stays `storage.scratch.max_gb`) | n/a | n/a | S1-S3 mutants | protocol-bound |
| Refund retry bound | none: the retry ends when slot indexes stop growing; `admission.max_tries` still governs admissions | n/a | n/a | L3 mutant | safety-bound |
| Spool sweep | existing `apply.journal` | link checks: regular files only, never entered | n/a | `test_a_killed_planners_spool_is_swept_by_the_next_run` | protocol-bound |

No profile key was added and no hashed record changed (the fence lives in the ledger, not in a stage hash), so the configs sweep and `test_config_key_effect.py` were not run.

### Handoff (fix round 1)

- **Current status:** all brief items fixed (C1-C5, three P3), 10/10 revert mutants killed, lean set green after one test adaptation; not committed.
- **What was already done:** fence plus once-per-ledger migration, uncapped refund slot retry, dropable `.spare` files, planning under the journal lock with a spool sweep, `MAX_CHUNK_OPS`, compliant-name fix, closing readers; tests and probes as listed.
- **What the next agent must do:** re-review the delta (ledger migration protocol and scratch spare are high risk). At acceptance, update `docs/stages/S7-vlm.md` (fence, migration, dense slots) and `docs/storage-backends.md` (spare files, transient bound).
- **Cleanup:** my scratch and `.tmp/review-sonnet` were removed. The six test-made links under my basetemp were deleted by literal path before `rm -rf`, never followed. Left: `.tmp/review-codex/p` and the previous worker's `.tmp/T-AF-24/pytest*`, which refuse deletion (`Permission denied`). Also left: an untracked `profile.yaml` (50,304 bytes, 13:42:37) in the worktree root, written by my HEAD probe through `make_settings(root)` because I passed the worktree as root. The write guard blocks deleting it from the shell; the PM should delete it, and it must not be committed.
- **What must not be repeated:** never pass the worktree itself as a test `root` (helpers write `profile.yaml` there); never cap a claimed refund by `admission.max_tries`; never keep spare inside the live staged file; never create the apply spool outside the journal lock; do not use a format-aware adapter as evidence about a pre-dense client (use the HEAD module).

### Codex review findings index (copied from `.tmp/review-codex/Codex-review.md`)

| ID | Severity | Location | Finding |
|---|---|---|---|
| AF24-C1 | P1 | `src/curation/vlm/ledger.py:378` | Mixed versions each spend a shared one-call budget. |
| AF24-C2 | P2 | `src/curation/vlm/ledger.py:377` | Existing ledgers still pay a history-wide enumeration on every admission. |
| AF24-C3 | P2 | `src/curation/vlm/ledger.py:532` | Ordinary contention permanently consumes an unused block unit. |
| AF24-C4 | P2 | `src/curation/storage/scratch.py:350` | Live spare refuses a fitting upload, and the original PF-005 scan bound remains red. |
| AF24-C5 | P2 | `src/curation/apply/plan.py:257` | Killed planners accumulate incomplete Parquet files across successful retries. |
| P3 | P3 | `src/curation/apply/plan.py:192` | `apply.chunk_ops=2**63` raises Arrow OverflowError. |
| P3 | P3 | `src/curation/apply/plan.py:124` | `Plan.table()` renames list children `item` -> `element`. |

Codex verdict: FAIL (5 P0-P2).

## Review (sonnet)

**Step 0 (read-only review):** unknowns: object-store behaviour (not_run), multi-host (not_run). Plan: read the three diffs; probe the shared-quota, ledger and plan-equality risks with executed scratch tests under `.tmp/review-sonnet/`; verdict. Finish line: findings with executed reproductions plus a verdict.

### Findings

**F1 (P2, `src/curation/storage/scratch.py:344-355` `reserve_growth`, `:581` `StagedFile.write`): a live writer's unused spare reservation causes a spurious `QuotaError` for another writer, although the bytes actually written fit.**
- Reproduction (executed): `.tmp/review-sonnet/test_probe_scratch.py`, limit 700, writer A does 16 writes of 10 bytes (160 written, file length 310 because the last doubling reserved 150 spare), writer B writes 400 bytes in one write (total written 560 <= 700).
- Observed: `QuotaError ... 310 bytes belong to fills or uploads that are still running ... and 400 more are needed` raised from `make_room`. Run against HEAD `scratch.py` (scratch copy, `-o pythonpath` override): the probe passes (A's file length 160).
- Expected: no failure while written bytes fit. The spare cannot be reclaimed by any other process (only the owner can truncate its live file), `make_room` neither evicts nor reclaims it, and `SPARE_SHARE_DIVISOR` only halves what ONE writer takes. With k concurrent staging uploads the spare held is up to the sum of their written bytes, so near-full scratch fails uploads that fit before the change. Limits section of this task file and `test_spare_leaves_half_the_free_room...` cover only the over-limit transient, not this under-limit failure.
- Minimal fix: when `make_room(extra)` would raise while live `.stage` files hold spare, the writer must not fail. Options: (a) make the spare releasable (the owner trims its spare to written bytes when `used_bytes` plus a new need exceeds the limit, which needs a cross-process signal, so heavier); (b) cheapest: take spare only while the whole scratch usage after the spare stays under a fraction of the limit and count live `.stage` writers (one `scandir`) to divide the share (`free // (2 * writers)`), plus a test with two writers each close to doubling; document the residual bound. Not a data-loss defect (the upload fails and the shard is retried); R-031 resume holds.

### P3 (not blocking)

- P3a `scratch.py` PF-005 auditor bound: the new 140-stat bound for 64 writes (`<= 2*entries*(log2(writes)+1)`) is honest and red on the old bytes (1280); 60 vs 20 at 5 writes is a real amortised cost, not loosened to hide a failure. The unattainability of a constant bound is accepted; no change needed except F1.
- P3b `plan.py` / `execute.py`: a spool left by a killed run (`.plan-spool-*.parquet`, journal root) is never swept, one plan-sized file per kill. Not harmful: `plan_hex` ignores the name (executed reading of `_run_plan` loop), resume replaces `plan.parquet` by `os.replace`. A sweep needs a liveness rule because the spool is built before `journal_lock`; leave as a documented limit.
- P3c `execute.py` `_pending_chunks`: on an exception in a chunk the generator keeps its `ParquetFile` handle open until garbage collection (a Windows file lock on `plan.parquet` until then). Wrap the consumer in `contextlib.closing`.
- P3d `ledger.py` `refund`: a refund that loses `admission_max_tries` slot races silently leaks its units (claim already taken). Executed: 8 processes, block 16, 4 repetitions, counted == wins every time (no leak seen); lost refunds only cost budget conservatively.
- P3e `ledger.py`: no version gate; an old client on a ledger with a dense marker counts only `calls/` and can double-spend. Documented in the module docstring (same limit as the weighted-record rollout).
- P3f the legacy-protocol tests (R-A, R-B, residual-risk) now run only on a ledger pre-seeded with a historical record; the default fresh-ledger path (dense) has no lockstep/liveness test beyond the two-process budget race and crash test. Acceptable because dense never removes objects.

### Refuted suspicions (counter-tests executed)

- Dense admission loses calls under contention versus the legacy protocol: `.tmp/review-sonnet/test_probe_ledger.py`, 6 processes, 60 attempts each, `max_tries 3`, budget 100000, block off: new ledger wins 33-42 of 60 each; HEAD ledger (scratch overlay) 35-42 of 60. Same loss level, not a regression. With block 16: 58-59 vs 57-60.
- Mixed formats merge: `_select_dense` lists the legacy prefix before creating the marker and the marker is read first on every call; the only unsafe pair is an old-version client (P3e).
- Binary search over slots reads a hole or over-admits: slot creation is atomic (`posix._publish_new`: fsynced temp then rename without replace; object store `IfNoneMatch="*"`), indexes are created only at highest+1, a stale search can only undercount and then fails its `create` and retries; refunds are read before admissions, so `refunds <= admitted` holds.
- Apply plan differs from the old planner: differential probe `.tmp/review-sonnet/test_probe_diff.py` (HEAD `plan.py` loaded beside the new one): 150 random manifests (two sources, case-variant names, 247/250-character stems, unsafe paths, concept files, multi-tag, both modes and remove modes, chunk 1/2/5/100) gave identical `table().to_pylist()` and identical `summary()`, or the same refusal.
- Publish bypasses journal write safety: `write_atomic` also only does temp, fsync and `os.replace` with no link checks; `publish` is equivalent.

Verdict: FAIL (1 P2)

## Fix round 2 (Claude worker: N1)

- Step 0: approved in the brief (finish in this turn). Plan: root cause and class sweep; permanent tests red on current bytes; fix; race 10x, stress 60x, mutants, lint, lean set. Finish line: the brief's Done check.
- Progress 1: root cause found; 4 tests added; red on current bytes (race 0/10 passed, `PermissionError` at `scratch.py:635`); fix at the three sites; race 10/10 green; stress 0 bad of 60; mutants 4/4 killed. Next: ruff, mypy, lean set.
- Progress 2: lint and mypy clean; lean set 106 passed (second run; the first had one intermittent ledger failure, below). Done.

### Delta review findings index (copied from `.tmp/review-delta/report.md`)

| ID | Severity | Location | Finding | Status after round 2 |
|---|---|---|---|---|
| C1, C2, C3, C5, round-1 P3s | - | ledger, apply | closed by the delta review | unchanged |
| C4 | P2 | `scratch.py` | closed only once N1 is fixed | closed with N1 (C4 tests green) |
| N1 | P2 | `scratch.py:635`, `:384`, `:128` | a peer's `_drop_spare` makes the owner's next spare operation raise `PermissionError` on Windows | fixed |
| P3 | P3 | `scratch.py` `_drop_spare` | skips a spare its owner is resizing (rare spurious `QuotaError`) | accepted limit, not changed |
| P3 | P3 | `scratch.py` | a dead writer's orphan `.spare` stays counted until a writer needs room | accepted limit, not changed |

### Root cause and class sweep (S31)

- Root cause: the spare code treated "a peer removed my spare" as `FileNotFoundError` only. On Windows a path operation on a file another process is deleting fails instead: Python's `open`, `os.truncate(path)` and `os.unlink` open the file without `FILE_SHARE_DELETE`, so they collide with the peer's delete handle (sharing violation) or hit the delete-pending file (access denied); the CRT maps both to errno 13, `PermissionError`. The window is short, but a peer that drops in a loop hits it in about 100 bytes.
- Class: every path operation on a staging file that another process may delete. Members: `os.truncate(spare)` in `_write_into_spare`, `open(spare, "ab")` in `reserve_growth`, `_unlink_quietly` (5 callers: the spare in `write`, the `reserve_growth` rollback, `finish`, `discard`, and the `.stage` file in `discard`, which can race a peer's `_reclaim_dead`). All fixed. Already safe: `_drop_spare`, `_try_evict`, `_reclaim_dead`, `_remove_taker_leftovers` catch `PermissionError`; `usage()` `os.stat` did not fail in 60 stress runs or the 10 race runs. Same class, out of scope: `.data` entries (`_open_lease`, `_open_ok` catch only `FileNotFoundError` while `_try_evict` deletes an unheld entry; present at HEAD, below).

### Fix and design choice

- A refusal means "spare lost", like a missing spare: `_write_into_spare` sets `_spare = 0` and re-checks the growth with the shared scan (rolls back over the limit, as for `FileNotFoundError`); `reserve_growth` reserves no spare this time (`spare = 0`); `_unlink_quietly` ignores the refusal. The quota still holds: the writer's belief only shrinks, and a spare file that survives a refusal is still counted by every scan (over-count, never under) and is dropped by `make_room` or reclaimed as before. A dead writer's spare is still reclaimed (`test_a_dead_writers_reservation...`, new test 3).
- Dropped: (a) the reviewer's bounded retry on the `open`: not needed, the next write that passes the spare re-reserves through the shared scan, so no retry setting is used; (b) "drop only dead owners' spares, the live owner trims its own": it reopens C4 (a live spare again refuses a fitting write until its owner trims, which needs a cross-process signal the storage layer does not have).

### Research evidence

| Claim | Class | Source |
|---|---|---|
| The owner's spare operation raises `PermissionError [Errno 13]` while a peer drops spares | experiment | new race test on round-1 bytes: 10 of 10 failed at `scratch.py:635`; reviewer probe `p/drop.py` and `p/dropfix.sh` (6 of 10 at `:384` with only two sites fixed) |
| `DeleteFile` marks the file delete-on-close; later `CreateFile` opens fail with `ERROR_ACCESS_DENIED`; an open without `FILE_SHARE_DELETE` fails while another handle has delete access | documented (Microsoft Learn `DeleteFileW` and `CreateFileW` `dwShareMode`; recalled, not re-fetched: web calls not allowed in this brief) | consistent with the experiment row |
| Python `open` and `os.truncate(path)` on Windows open through the CRT without `FILE_SHARE_DELETE`; the CRT maps both errors to `EACCES` | assumption (CPython and UCRT behaviour, not re-read here) | consistent with errno 13 observed |
| `os.stat` on Windows falls back to directory data on access and sharing errors | assumption (CPython `win32_xstat`) | no `os.stat` failure in 60 stress and 10 race runs |

### Tests and checks (commands in `.tmp/T-AF-24-fix2/*.sh`, through the test slot)

- New in `tests/storage/test_t_af_24_scratch.py`: `test_a_peer_dropping_spares_in_a_loop_never_crashes_the_owner` (the reviewer's probe: child `tests/storage/spare_drop_child.py` drops spares in a loop while the test stages 4,000 writes of 1-7 bytes on a 10 MB limit; asserts the final size, the limit and that spares were dropped), plus three deterministic doubles of a refused spare operation (`_refusing`): write into it, reserve it, remove it.
- Red on round-1 bytes: race 0 of 10 passed (`PermissionError` at `scratch.py:635` every time); the write-into-spare double failed the same way. Green after: race 10 of 10; whole file 11 passed.
- 4-writer stress (`p/stress.py`, limit 4000, 60 reps): 0 bad reps (76 s). C4 tests (`test_a_live_spare_never_refuses_bytes_that_fit`, `test_two_uploads_that_fit_side_by_side_still_fit`, `test_a_write_into_a_dropped_spare_is_checked_and_refused_when_full`) green.
- Mutants (scratch copies loaded by `.tmp/T-AF-24-fix2/mut/swap_plugin.py`): 4 of 4 killed on the final bytes. M1 `_unlink_quietly` catches only `FileNotFoundError` (killed by the removal test, and by the race on the first run); M2 `_write_into_spare` catches only `FileNotFoundError` (write-into test and race); M3 `reserve_growth` no longer catches `PermissionError` (reserve test, race on the first run); M4 a refused reserve keeps `spare` (reserve test).
- `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`; mypy `--platform win32`: `Success: no issues found in 3 source files`; mypy `--platform linux`: `Success: no issues found in 3 source files`.
- Lean set (4 T-AF-24 test files plus `test_storage_scratch.py`, `test_storage_scratch_races.py`, `test_hang_bounds.py`; `-n 2`): run 1: 105 passed, 1 failed (`tests/vlm/test_t_af_24_fix1_ledger.py::test_refunds_from_separate_processes_all_land`, a child exited non-zero; its stderr was not captured); that file alone: 5 passed; run 2 of the lean set: 106 passed. The ledger file does not import `curation.storage.scratch`. The race test's 10 repetitions ran before the last edits, which changed only a comment in `scratch.py` and test formatting (the `os.truncate`/`os.unlink` doubles now patch `os` directly, the same module object).
- `not_run`: Linux run of the race (no Linux host; `unlink` of an open file succeeds there, so the path is not exercised); configs sweep, `test_config_key_effect.py`, digest pins (no profile key or hashed record changed).

### Limits (fix round 2)

- A spare refused for a reason other than a peer's delete (for example a scanner holding it) is treated as lost: the writer re-reserves on its next write (one extra scan) and the surviving file stays counted until `finish`, `discard` or a peer's `make_room` removes it (over-count only).
- The two delta-review P3s stay as accepted limits.

### Configuration audit (fix round 2)

| Value or behavior | Validated path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| `PermissionError` on a spare or staged file read as "gone" | none (OS error semantics; limit stays `storage.scratch.max_gb`) | n/a | n/a | three double tests, race test, M1-M4 | protocol-bound |
| Race test sizes (4,000 writes, 10 MB limit, 120 s child deadline, 60 s waits) | test only | n/a | n/a | n/a | test-only |

No profile key, setting or hashed record changed; no retry setting was added or used.

### Noticed, not done

- `_open_lease` and `_open_ok` catch only `FileNotFoundError`; on Windows a lease opening a `.data` entry while a peer's `_try_evict` deletes it can raise `PermissionError` (same class as N1, present at HEAD, not reproduced).
- Intermittent `test_refunds_from_separate_processes_all_land` failure under the parallel lean load (1 of 2 lean runs); needs a captured stderr to diagnose.

### Handoff (fix round 2)

- **Current status:** N1 fixed (C4 now closed with it); race test 10 of 10, stress 0 of 60, 4 of 4 mutants killed, lint and mypy clean, lean set 106 passed on the second run; not committed.
- **What was already done:** root cause and class sweep; the three spare sites plus `_unlink_quietly` treat `PermissionError` as a lost spare; reviewer probe made permanent (`spare_drop_child.py` plus four tests).
- **What the next agent must do:** delta re-review of `scratch.py` (three `except` changes) and the four tests; at acceptance, `docs/storage-backends.md` gets the spare-file and refusal notes (with the round-1 items); diagnose the intermittent ledger refund test if it recurs.
- **Cleanup:** removed my basetemps, stress folders, mypy caches, logs and mutant copies under `.tmp/T-AF-24-fix2/`; kept its small cited scripts (`rep.sh`, `stress.sh`, `lint.sh`, `lean.sh`, `mut/`). The lean basetemp held three directory links made by `test_scratch_child_link_outside_root_is_refused`; their targets were `tmp_path/outside` inside the same removed tree, and `rm -rf` removes a link without following it. `profile.yaml` left untouched.
- **What must not be repeated:** never handle only `FileNotFoundError` for a file a peer may delete on Windows; do not add a retry setting for the spare open (a refused reserve just takes no spare); do not reopen C4 by restricting spare drops to dead owners.
