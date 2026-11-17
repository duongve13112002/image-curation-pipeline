# T-RESOPT-CONCEPTS

T-RESOPT build B4 (decision 296): S3 phase overlap and idle devices, review read-ahead, T-P3BATCH2 item 1, CD1.

## Task brief

- **Task name:** T-RESOPT-CONCEPTS (B4 of T-RESOPT, plus T-P3BATCH2 item 1 and finding CD1).
- **Responsible role:** implementer (worker; the PM commits).
- **Task difficulty and assigned model:** medium-large; Claude Code worker (model set by the PM, not by this agent).
- **Reasoning effort and reason:** not set by this agent.
- **Preloaded skills:** none.
- **Current status:** built and tested (see `## Handoff`); not committed.
- **What was already done:** T-RESOPT scout ranks 5 and 6; T-P3BATCH2 item 1 analysis (`T-P3BATCH2.md:97`); CD1 filed (`T-P3BATCH2.md:184`).
- **Expected output:** overlapped S3 (DAG over source x phase, persistent workers, lazy start on every configured device), review thumbnail read-ahead, CD1 refusal; tests, docs, audit, Handoff.
- **Constraints and security cautions:** CPU only, no GPU run, no commit, no network; decision 92 (one writer per shard, state on shared storage, no process-local locks); keep T-ROOTFREE (decision 307) empty root-only chain; S43 (no barrier the graph does not need, no accuracy change).
- **What must not be repeated:** the T-P3BATCH2 item 1 analysis (reused below).
- **Ignored evidence paths:** None: the verdict depends only on tracked code and CPU tests.

### Research required before code

Project-owned code only, no external API. Read in place: `concepts/run.py` `_execute` and phases, `concepts/worker.py` (task handling, caches), `gpu_pass/run.py` `drive`/`teardown`, `gpu_pass/devices.py` `wait_for_free`/`check_returned`, `review/export.py` batch loop, `router/calibrator.py` identity check. Answers in `Research evidence`.

### Configuration impact

- New `concepts.run.overlap` (bool, required): `true` = the DAG scheduler; `false` = the same persistent pool running one phase node at a time in canonical order (the serial reference). Schema `contracts/schemas/profile.v0.schema.json`, model `src/curation/profile/model.py`, parser `concepts/settings.py`, examples `configs/curation.example.yaml`, `configs/curation.dev.example.yaml`.
- New `concepts.run.parent_threads` (int >= 1, required): width of the parent-step pool (concepts table, reference selection/assembly, health, empty commits).
- New `review.run.read_ahead_batches` (int >= 0, required): batches whose thumbnails are read while the current one renders; 0 = today's behaviour.
- Unchanged and still read: `runtime.gpus`, `runtime.vram_budget_gb`, `gpu_pass.vram_check.*`, `gpu_pass.retry_limit`, `concepts.run.{compute,cpu_processes,shard_timeout_s,worker_stop_s}`, `review.run.workers`, `review.batch_size`.
- CD1: no setting; artifact validation only.

## Step 0

### S3 phase dependency graph (per source; sources are independent of each other)

| Node | Where | Runs on | Reads (dependency) | Writes |
|---|---|---|---|---|
| text | `run.py:696-707` | worker (model) / parent empty (decision 307, `:702-705`) | queries only | `concept_text` |
| concepts | `run.py:709-715`, `:941` | parent | text attempt + truncated flags (`:948-950`), S2 vectors (`build_prototypes`) | `concepts` |
| ref_prepare | `run.py:865-873`, `:839-841` | parent | concepts attempt (digest `:360-369`), reference S2 vectors, discovery | `reference_nearest/inputs` |
| ref_nearest | `run.py:843-851`; `worker.py:212-220` | workers, one per S2 reference shard | nearest inputs shard, reference S2 shard | `reference_nearest/<shard>` |
| ref_finish | `run.py:874-937` | parent | nearest shards (`:853-854`) | `concept_references` |
| stats | `run.py:732-746`; `worker.py:199-204` | workers, one per block | concepts attempt, text (`load_text`) | `concept_stats` |
| ref_stats | `run.py:737-744`; `worker.py:205-211` | workers | `concept_references` | `reference_stats` |
| scores | `run.py:752-769` (empty commit `:759-764`) | workers / parent empty | concepts, all stats attempts (`scores_digest`) | `concept_scores` |
| ref_scores | `run.py:791-822` | workers | concepts, stats, scores, references, ref_stats (`:455-470`) | `reference_scores` |
| health | `run.py:777-788` | parent | concepts, scores | `concept_health` |

Edges: text -> concepts -> {stats, ref_prepare}; ref_prepare -> ref_nearest -> ref_finish -> ref_stats; stats -> scores; {scores, ref_stats} -> ref_scores; scores -> health. Today the barriers are: every node waits for the previous one; stats and ref_stats share one `_execute` (`:745-746`) so stats waits for the whole reference chain; scores waits for ref_stats; health waits for ref_scores; source N+1 waits for source N (`:657-658`). Each `_execute` (`:534-617`) starts fresh workers, runs `ensure_models` (text only), `wait_for_free`, and starts only `configured[:len(tasks)]` (`:569-571`).

**Item 1 (T-P3BATCH2):** stats reads the concepts and text shards; ref_nearest reads its inputs shard and the reference S2 shards; neither writes what the other reads, so they run concurrently (no "keep the order" case). The DAG covers it: both become ready as soon as concepts (and ref_prepare) commit.

### Plan per item

1. **Rank 5 + item 1, `concepts/run.py` + new `concepts/schedule.py`.** `_run_source` becomes a set of nodes (table above); `_write_references` splits into prepare / finish. A scheduler owns one persistent worker pool for the whole `run_concepts`: `ensure_models` once (when any source has a pending text task with queries) before any process starts; device resolve and `wait_for_free` once; workers started lazily, one more each time a task is ready, no worker is idle and an unstarted device or CPU slot remains (so no device idles while tasks remain, and no worker starts that never gets a task); `check_returned` once after teardown. Ready worker tasks are ordered by (source order, phase order, shard order) so a worker's per-source caches (`worker.py:209`, `:216`, `:224`) stay warm. Parent nodes run on `parent_threads` threads; their completion is polled with the worker results. Retries per task keyed by (stage, source, shard) because `ScoreTask` and `RefScoreTask` share shard ids. Timeout and dead-worker handling keep `drive`'s semantics (`gpu_pass/run.py:261-304`); `drive` is shared with S2, so it is not changed (copying its handling into the concepts driver; noted as a tradeoff). Failure: after a permanent task failure or a parent exception no new node starts, queued and in-flight tasks finish (as `drive` finishes a phase today), workers are torn down, then `ConceptsError` (or the parent exception). Reports: one `PassReport` per S3 run; `rep.ran` / `done_before` rebuilt in the canonical order so existing assertions hold. `overlap: false` runs one node at a time in canonical order through the same pool (the serial reference). Decision 307 paths (no queries, no concepts) stay parent-only empty commits.
2. **Rank 6, `review/export.py`.** One `ThreadPoolExecutor(review.run.workers)` for the export; the reads of the next `read_ahead_batches` batches are submitted before the current batch renders; at most `1 + read_ahead_batches` batches of thumbnail bytes held; output order and bytes unchanged.
3. **CD1, `router/calibrator.py:138`.** Refuse `identity.reference_ann` when present and not `True` (the schema's rule); absent stays the pre-B5 meaning (false). If T-REFFALLBACK touches this file, only this check is changed and the Handoff says so.

### Class sweep (`_execute(|ProcessPoolExecutor|ThreadPoolExecutor`)

| Site | Pattern | Verdict |
|---|---|---|
| `concepts/run.py:534`, `:701`, `:746`, `:766`, `:821`, `:850` | per-phase worker start | change (item 1) |
| `review/export.py:387` | pool per batch, no read-ahead | change (item 2) |
| `vlm/client.py:279` (wave pool), `:314-597` (`self._execute` is one request, not a phase) | per-wave pool | out of scope (B1) |
| `gpu_pass/shard.py:222` | decode pool per prefetcher per group | out of scope (B3) |
| `dedup/run.py:387-388` | `workers = 1` on GPU for pair blocks | out of scope; listed in Noticed (possible idle GPUs on multi-GPU) |
| `decision/run.py:404`, `router/run.py:235`, `apply/execute.py:318`, `apply/undo.py:251`, `fit/cv.py:229`, `fit/run.py:342`, `review/run.py:429`, `cli/compose.py:185` | one pool per run over all shards or jobs | keep |
| `flags/inputs.py:106` | pool per independent read call | keep (no phase barrier on a device) |
| `gpu_pass/modelstore.py:119`, `storage/pool.py:99`, `decode/pool.py:382` | download / storage / decode pools, long-lived or one per call | keep |

### Unknowns and failure modes

- Attempt ids are `uuid4` (`storage/shards.py:78`) and digests chain them, so "byte-identical" means every committed data file (Parquet, JSON) per (stage, shard) equal in bytes; state records and attempt ids are excluded. If a table embeds an attempt id, a serial-vs-serial run differs too: I check that baseline first and report it.
- Equality with the old code: before editing, I record per-file hashes of an S3 run (with references, 2 sources) on HEAD in `.tmp/rcon/`, and compare after.
- Interleaved sources can thrash the one-source worker caches (cost, not correctness); the ready order above limits it.
- A parent step that raises while workers run: teardown must still stop every process (tested with the launcher double).
- Tests asserting one `PassReport` per phase (`tests/concepts/test_s3_stage.py:393`, `:536`, `:618-619`, `test_s3_spawn.py:64`) change to the single-report shape.

### Questions (ranked, proposed answers)

1. Keys `concepts.run.overlap` (bool) and `concepts.run.parent_threads` (int >= 1), both required, examples `true` / `2`? Proposed: yes.
2. Overlap across sources too (the DAG spans every source), not only phases within a source? Proposed: yes; sources are independent (`run.py:657-658`), and S43 forbids the barrier.
3. One `PassReport` for the whole S3 run instead of one per phase (VRAM baseline once before, check once after)? Proposed: yes.
4. `review.run.read_ahead_batches` int >= 0, required, example `1`? Proposed: yes.
5. A concept-specific driver instead of changing the shared `gpu_pass.run.drive` (S2, B3's area)? Proposed: yes; the handling is mirrored and tested on the same failure cases.

### Test plan

- Differential (CPU doubles, `numpy` backend, in-process launcher double): per-file bytes of concepts, text, stats, scores, ref stats, ref scores, ref nearest, references, health equal for HEAD baseline vs `overlap: false` vs `overlap: true`, with `cpu_processes` 1 and 2, sources 1 and 2, references on.
- Idle assertion: the driver records, at every hand-out point, ready tasks vs idle workers and unstarted slots; assert never (ready and idle) and never (ready, no idle, unstarted slot left).
- Resume: interrupt the overlapped run (fatal task in ref_stats; parent exception in health), rerun, bytes equal the uninterrupted run (R-031); no process left (launcher double counts).
- Review: batch Parquet and sheet bytes equal for `read_ahead_batches` 0, 1, 3; at most `1 + depth` batches held (counting double).
- Config: override and refusal tests for the three keys (missing, wrong type, bound); `test_config_key_effect`, configs sweep, schema export.
- CD1: explicit `false`, string, integer refused; `true` and absent accepted.
- Class sets through `test_slot.py`, `-n 2`, basetemp `.tmp/rcon/bt`: `tests/concepts`, `tests/review`, `tests/router`, importers of changed modules, `rg -l "configs/" tests`, `test_config_key_effect`, digest-pin suites, `tests/profile/test_schema_export.py`. `not_run`: `tests/gpu_pass` and GPU-only tests (CPU-only), `test_evidence_hash_scopes`, `test_json_depth` (do not exist), full suite.
- Mutants 4-8 on changed lines (scratch copy, `-o pythonpath=`); ruff, format, mypy (Windows and `--platform linux`).

## Steps

Step 0 approved by the PM (answers 1-5 as proposed, PM decisions pending user review); CD1 moved to T-REFFALLBACK, `src/curation/router/` untouched.

1. **HEAD baseline.** Probe `.tmp/rcon/probe/s3_digest.py` (2 sources with references, thread launcher, numpy backend) on HEAD `93765a4`: 26 committed S3 shards, data-file sha256 equal for `cpu_processes` 1 and 2 (`headA.json`, `headB.json`).
2. **Scheduler.** New `concepts/schedule.py` (graph driver, one pool, lazy start, mirrored timeout/dead-worker/retry handling); `run.py` phases became nodes (`_source_nodes`), `_write_references` split into `_select_references` + `_write_references`; `_execute` removed. Keys `concepts.run.overlap`, `parent_threads`, `review.run.read_ahead_batches` in settings, model, schema (regenerated with `python -m curation.profile.export --write`), both examples, test fixtures.
3. **Differential + tests.** Probe after the change: `overlap` true/false x `cpu_processes` 1/2 all equal the HEAD hashes (26 shards; `compare.py`: `ov2 ov1 se2 se1 equal ran-equal`). `tests/concepts` 471 passed unchanged (no test asserted one report per phase, so none was edited). New `tests/concepts/test_s3_overlap.py` (equal x2, idle, fault die/hang, resume): 6 passed. Override/refusal/missing rows added to `test_s3_settings.py`, `test_rvw_settings.py`.
4. **Review read-ahead.** `review/export.py`: one reader pool, `read_ahead_batches` batches submitted ahead, the unchanged batch body moved into `emit`. Tests `test_read_ahead_keeps_every_byte` (depth 0/1/3 equal bytes of batch Parquet and PNG) and `test_read_ahead_overlaps_the_render` (depth 1: the next read starts before the first render; depth 0: never); `tests/review` 480 passed, 3 skipped.
5. **Docs and gates.** `docs/stages/S3-concept-scores.md` (scheduling), `docs/execution.md` (read-ahead), `docs/implementation-notes.md` (new section). `docs/gpu-execution.md` does not describe the S3 phase model, so it was not changed. ruff, format, mypy (Windows, linux) clean.

## Completion report

- **Work completed:** S3 graph scheduler over source x phase on one persistent, lazily grown worker pool (rank 5 + T-P3BATCH2 item 1); review thumbnail read-ahead (rank 6); three profile keys with tests and docs. CD1 not done (moved to T-REFFALLBACK by the PM).
- **Result and evidence:** HEAD vs change probe: byte-identical data files of all 26 S3 shards (2 sources, references) for overlap on/off x 1/2 workers; review batch bytes equal for depth 0/1/3. Test results below.
- **Important changes and reasons:** `concepts/schedule.py` (new), `concepts/run.py` (nodes instead of `_execute`), `review/export.py` (`emit` + one pool). `gpu_pass.run.drive` left unchanged (shared with S2).
- **Problems, risks and remaining work:** see pre-mortem; the gain is not timed (no GPU run, `not_run`); the PM's GPU smoke after merge is the first live evidence.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What each S3 phase reads and writes | `src/curation/concepts/run.py` @ `93765a4` :534-617, :679-938; `worker.py:172-235`; `refstage.py:142-232`; `loader.py:55-96` | raw | graph in Step 0; `reference_stats` reads only `concept_references` (+S2), `reference_scores` reads references, ref stats, scores | source-verified |
| Worker message protocol, retries, timeouts, teardown | `src/curation/gpu_pass/run.py:37`, `:197-340` | raw | `ready/done/error/exit`; retry `<= retry_limit`; timeout kill then dead path; `QUEUE_POLL_S = 0.2` | source-verified |
| GPU free wait and return check | `src/curation/gpu_pass/devices.py:93-139` | raw | `resolve_devices` (gpus or every probed GPU), `wait_for_free(probe, tuple, budget, timeout, poll)`, `check_returned` | source-verified |
| Launcher queues | `src/curation/gpu_pass/launch.py:38-63` | raw | spawn `Queue`; parent threads may `put` on it | source-verified |
| Attempt ids | `src/curation/storage/shards.py:78` | raw | `uuid4`: state records differ per run, data files compared instead | source-verified |
| Review batch loop | `src/curation/review/export.py` @ `93765a4` :378-456 | raw | a new pool per batch, read then render | source-verified |
| `ThreadPoolExecutor.shutdown(cancel_futures=True)` | Python 3.12 stdlib (`concurrent/futures/thread.py`) | summary | cancels pending futures, waits for running ones (3.9+) | documented |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| S3 overlap on/off | `concepts.run.overlap` | `profile/model.py` `Bool()`; `concepts/settings.py` `_bool` (required) | `curation.example.yaml` `true`; `curation.dev.example.yaml` `true` | override: `test_s3_settings.py::test_nested_non_default_values_reach_their_groups` (false) and `test_s3_overlap.py::test_equal` (false vs true); refusal: `test_a_bad_value_is_refused_with_its_dotted_key` ("yes", 1), `test_a_missing_field_is_refused_with_its_key` | configurable |
| Parent-step threads | `concepts.run.parent_threads` | `integer(min=1)`; `_int(..., 1)` (required) | both examples `2` | override: same test (7), `test_s3_overlap.py` (1 and 2 via probe; 2 in fixture); refusal: 0, True, 1.5, missing | configurable |
| Review read-ahead depth | `review.run.read_ahead_batches` | `integer(min=0)`; `int_at(..., 0)` (required) | `curation.example.yaml` `1`; dev `1` | override: `test_rvw_settings.py::test_a_non_default_value_is_taken` (0, 4), `test_rvw_export.py` (0, 1, 3); refusal: -1, True, 1.5, missing | configurable |
| Workers per device / CPU slots | `runtime.gpus`, `concepts.run.cpu_processes` (unchanged) | existing | existing | `test_s3_overlap.py::test_idle` (gpus [0, 1]), `test_equal` (1, 2) | configurable |
| Task timeout, retries, stop wait | `concepts.run.shard_timeout_s`, `runtime.retry_limit`, `concepts.run.worker_stop_s` (unchanged) | existing | existing | `test_s3_overlap.py::test_fault` (timeout 3 s, die/hang) | configurable |
| Parent poll interval | `gpu_pass.run.QUEUE_POLL_S` (reused, 0.2 s) | n/a | n/a | n/a | safety-bound (existing literal, unchanged) |
| Phase indexes `P_*`, `_CANONICAL` order | code | n/a | n/a | `test_equal` (canonical `ran`) | protocol-bound (graph identity and report order) |
| Hang bound in the test double (`release.wait(60)`) | test | n/a | n/a | n/a | test-only |

### Pre-mortem (own new code)

1. A parent step that blocks forever (storage hang) blocks `pool.shutdown(wait=True)` in teardown; bounded only by the storage layer's own timeouts (same as the old inline parent steps).
2. Interleaved sources clear the one-source worker caches (`worker._Cache`) more often: more reloads, not wrong results; the (source, phase) priority limits it; not timed.
3. A worker that dies before "ready" counts as starting until the dead path sees it; a replacement starts only from unused slots, so a crash loop is bounded by the device count.
4. Parent completions wait up to `QUEUE_POLL_S` when no worker message arrives (they are posted on the results queue, so usually at once).
5. Retries are keyed by (source, phase, shard); a duplicate shard id inside one node would share a counter, as in `drive`.

### Checks (all through `test_slot.py`, `-n 2`, basetemp `<project root>/.tmp/rcon/bt`)

- `tests/concepts`: 471 passed (before the new file); `tests/concepts/test_s3_overlap.py`: 6 passed; `tests/review`: 480 passed, 3 skipped.
- Class sets (`tests/profile`, `tests/cli`, `tests/decision`, `ground_truth` silver/keyword_review/t020b_pins/gt_profile, `fit` s3_references_linear/vlm_runs/report_pin/fit_profile/intervals/region_ownership/round1/fit_run/refitfix_overlay/noise_other_pins, `dedup/test_crop_off_path_pins.py`, `router` s6_refann/rep_store/s6_settings (importers of `curation.concepts`, read-only), `export/test_s9_settings.py`, `vlm/test_vlm_secret.py`): 1 failed, 3033 passed, 3 skipped. The failure was `test_config_key_effect::test_every_leaf_of_the_profile_has_an_owner_stage` (`review.run.read_ahead_batches` had no read rule); fixed in `profile/reads.py`; rerun `test_config_key_effect.py` + `test_schema_export.py`: 587 passed.
- ruff check: `All checks passed!`; `ruff format --check`: `117 files already formatted`; mypy `src/curation`: `Success: no issues found in 310 source files` (Windows and `--platform linux`).
- Mutants (`.tmp/rcon/probe/mutants.py`, copy of `src/`, `-o pythonpath=<copy>`): M1 grow one worker at a time, M2 no dependency check, M3 retry `<`, M4 finish a node one task early, M5 parent-written stage marked done before, M6 no read-ahead: all 6 KILLED; identity mutant M0 passes (harness check).
- `not_run`: `tests/gpu_pass` and GPU-only tests (CPU-only environment); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); full suite (PM); any timing of the gain (no GPU run).
- Scratch: mutant copies removed (0.02 GB). `.tmp/rcon/bt` (6.9 MB) and `.tmp/rcon/tmp` (8.3 MB) were refused by `purge_tmp.py purge-children` because they hold test-fixture `models/` folders (a protected name): left for the PM. Probe scripts and JSON reports kept in `<worktree>/.tmp/rcon/probe` (66 KB). Largest copy: `src/` per mutant (~0.003 GB each).

## Handoff

- **Current status:** built; tests above green; not committed. CD1 not done (moved to T-REFFALLBACK; `src/curation/router/` untouched).
- **What was already done:** S3 graph scheduler (`concepts/schedule.py`, nodes in `concepts/run.py`), review read-ahead (`review/export.py`), keys `concepts.run.overlap`, `concepts.run.parent_threads`, `review.run.read_ahead_batches` (settings, model, schema, read rule, both examples, fixtures), tests, docs, audit. No existing test asserted one report per phase, so none was rewritten (`test_s3_stage.py:393`, `:618-619`, `test_s3_spawn.py:64` pass unchanged). Decision 307 tests (`test_s3_rootfree.py`, `test_rootfree_chain.py`) green inside `tests/concepts`. The schema was regenerated with the project tool `python -m curation.profile.export --write` (a tool write to a tracked file, not Edit).
- **What the next agent must do:** review (scheduler lifecycle: teardown on parent exception, lazy start, timeout kill); run the GPU smoke after merge (2 GPUs if available: one `PassReport`, `devices` all configured, VRAM back to baseline); purge `.tmp/rcon/bt` and `.tmp/rcon/tmp`.
- **What must not be repeated:** the HEAD baseline (`headA.json`, `headB.json`) and the HEAD-vs-change probe (`compare.py`: all equal); the phase graph analysis.

**Noticed, not done:** `dedup/run.py:387` runs pair blocks on one worker when `compute` is gpu (possible idle GPUs on a multi-GPU machine); `gpu_pass.run.drive` and the S3 driver now hold the same timeout/dead-worker logic twice (a shared helper would need a change to S2's file).

## Fix round 1

Codex review FAIL on `94d26b7`: RC1, RC2 (both P2), from `.tmp/pm-state/rcon-cdx-review.md`. R-031, R-040; decisions 92, 296, 297. Recall: `recall.py build` gave indexed=0 unchanged=195. Searches "parent pool teardown cancel worker stop" and "read ahead window bound batches" found nothing.

### Step 0

**Research (stdlib, Python 3.12.10, `<Python 3.12 install>/Lib/concurrent/futures/`, the `.venv` base):** `thread.py:220-239` `shutdown(wait, cancel_futures)`. It sets `_shutdown`. With `cancel_futures` it drains every queued work item and calls `future.cancel()` on each. It then puts the wake-up `None`. It joins every thread only when `wait`, with no timeout. A second call is harmless: the queue is already empty, so it only joins. `thread.py:54-56`: a work item whose future was cancelled never calls `fn`. `_base.py:364-381` `Future.cancel()` returns False for a RUNNING or FINISHED future, so a running callable cannot be stopped. `thread.py:95` `del work_item` drops the item after it runs, so the pool keeps no result alive. Class: source-verified.

**RC1 class sweep: a blocking wait guards the release of another resource.**

| Site | Wait | Released behind it | Deadline | Verdict |
|---|---|---|---|---|
| `concepts/schedule.py:422-425` | `pool.shutdown(wait=True)` (parent threads) | worker teardown (processes, GPUs) at :425, then the VRAM return check | none (a parent step's storage I/O) | **defect RC1, fix** |
| `concepts/schedule.py:412` | `results.get(timeout=QUEUE_POLL_S)` | none | 0.2 s | keep |
| `concepts/run.py:564` | `run_nodes(...)` returns only after the scheduler's `finally` | the caller then closes the store | n/a | keep (intended: storage stays open until running parent commits settle) |
| `gpu_pass/run.py:322`, `:326`, `:329` (`teardown`) | `handle.join(deadline)`, `join(stop_s)` after terminate, `join(stop_s)` after kill | the worker processes themselves; `close_queue` after (`launch.py:61-63`, `cancel_join_thread`, never blocks) | yes, `worker_stop_s`: at most stop_s in total for the asks, then 2 x stop_s per worker still alive | keep |
| `gpu_pass/run.py:167-172` (`drive` inside `try`, `teardown` in `finally`) | `results.get(timeout=QUEUE_POLL_S)` (:271) | teardown, with no other wait before it | 0.2 s per poll; tasks bounded by `shard_timeout_s` | keep |
| `gpu_pass/run.py:129` | `wait_for_free` | runs before any worker starts | `vram_check.wait_timeout_s` | keep |
| `review/export.py:469` | `f.result()` (thumbnail read) | none (reader threads only) | storage-layer timeouts | keep |
| `review/export.py:473` | `shutdown(wait=True, cancel_futures=True)` | none (reader threads only) | running reads only | keep |
| `dedup/run.py:391`, `:393-394`, `:397` | `future.result()`; `shutdown(wait=True[, cancel_futures=True])` | none besides the blocks; the `searcher` (`:331`) is the running blocks' own resource | running blocks only | keep |

**RC2 class sweep: a bounded window whose previous element stays referenced.**

| Site | Stated bound | Real peak | Verdict |
|---|---|---|---|
| `review/export.py:466-471` | at most 1 + `read_ahead_batches` batches of thumbnails held (comment :459-461, `docs/execution.md`) | depth + 2. The previous `images` is still bound while the next window is submitted at :467-468 and filled at :469. Depth 0 gives 2 (Codex probe) | **defect RC2, fix** |
| `storage/layer.py:362-384` `prefetch` | `prefetch_shards` loads *in flight* | in flight: depth, correct. Results held: depth + 2, because the generator local `result` and the consumer's previous item are alive while `top_up` submits. The docstring promises no bound on held results | Noticed (P3, doc precision), not in the changed files |
| `gpu_pass/shard.py:200-238` `Prefetcher` | `prefetch_batches` chunks queued ahead (`profile/model.py:712`) | queue: depth, correct. The producer's chunk under construction (+1) and the consumer's current chunk (+1) are inherent pipeline stages, not stale references | keep |
| `vlm/stage.py:933-960` `_Feeder` | read window + dispatcher buffer at most `prefetch_requests` | the window is correct. The `data` local of the previous request survives the next `_top_up`. That is +1 request only when its request already left the dispatcher (source read; not probed) | Noticed (P3, plausible), not in the changed files |
| `decode/run.py:214-215` | `plans` queue `maxsize=prefetch_shards` | holds shard plans (metadata), no payloads | keep |

**Fix plan.**
1. **RC1, `schedule.py` `run()` `finally`:**
   - Normal exit (`primary is None`): no change. The loop ends with no parent step active, so `shutdown(wait=True)` returns at once, and teardown follows.
   - Exceptional exit, in this order:
     1. `pool.shutdown(wait=False, cancel_futures=True)`: unstarted parent callbacks never run.
     2. Mark the results queue closed under `self.lock`.
     3. `teardown(...)`, bounded by `worker_stop_s`.
     4. `idle_devices` and the VRAM return check.
     5. In an inner `finally`, `pool.shutdown(wait=True)`: running parent commits settle while the store is still open, because the caller closes it only after `run_nodes` returns.
   - `_call` posts its outcome only while the queue is open, holding the same lock, so it never `put`s on the queue teardown closed (`mp.Queue.put` after close raises).
   - Task-file note: a running parent step is not killed. Its `shard_writer` commit either lands, which is a valid commit because every dependency was committed before the step started, or it never lands, leaving no committed state. A rerun takes the committed shard (stage hash and input digest match) or redoes the pending one, so R-031 holds. Decision 92 holds too: one writer per shard, and state lives on storage.
   - Docstring updated.
2. **RC2, `export.py`:** release `images` right after `emit` (`images = None`) before the next window is submitted. In the `finally`, also drop `images` and `reads`, so an exception's traceback frame keeps no payloads. The bound is then 1 + depth on every path.

**Tests, written first, each shown failing on `94d26b7`:**
- `tests/concepts/test_s3_overlap.py::test_cancel_stops_workers_before_the_parent_settles`:
  - Setup: `parent_threads=1`; nodes (0,0) worker, (0,1) a parent blocked on an event, (0,2) a parent that records it ran. The observer raises `KeyboardInterrupt` once the blocked parent has entered and a task is in flight.
  - Asserts, bounded waits only, Codex-probe style: the worker handle is joined and dead while the parent is still blocked; the scheduler thread is still alive, so the store stays usable; after release the thread ends with `KeyboardInterrupt`; (0,2) never ran (`cancel_futures`); no `put` on a closed results queue.
- `tests/review/test_rvw_export.py::test_read_ahead_holds_at_most_one_plus_depth_batches`:
  - Setup: a tracked-bytes thumbnail double; the world extended to 4 queued items, `batch_size=1`.
  - Cases: depth 0 with the real reader pool. Depths 0, 1 and 2 with a labelled synchronous reader-pool double, which makes the timing deterministic: the bound is about references, not threads.
  - Asserts: peak live payloads ≤ 1 + depth (today 2 + depth); 0 live after the export.
  - Exception case: `contact_sheet` raises on batch 2. Assert the peak ≤ 1 + depth, and 0 live while `excinfo` still holds the traceback.
- Mutants (scratch copy of only the changed file, `-o pythonpath=`): M1 teardown back behind the parent wait; M2 `cancel_futures` dropped; M3 the `images` reference kept; M4 window `1 + depth` → `2 + depth`; M5 the closed-queue guard removed.
- Class sets through `test_slot.py`, `-n 2`, `--basetemp .tmp/rcfx/bt`:
  - `tests/concepts` and `tests/review`, plus the importers of the changed modules (`rg -l`).
  - `not_run`, with reasons: `tests/gpu_pass` (no `gpu_pass` change); the configs sweep and `test_config_key_effect` (no key change); the digest pins (no pin change); `test_evidence_hash_scopes` and `test_json_depth` (do not exist); the full suite.
- Gates: ruff check, `ruff format --check`, mypy (Windows and `--platform linux`).
- Docs: `docs/stages/S3-concept-scores.md`, `docs/execution.md`, `docs/implementation-notes.md`.

**Questions:** none. The brief settles the semantics.

**Finish line:** both tables written (done); both regressions red on `94d26b7` and green after the fix; 5 mutants killed; class sets green on one run; gates clean, with quoted output; docs updated; `## Fix round 1` handoff with the four labels.

Status: Step 0 approved by the PM, as written. The two P3 items stay under `Noticed, not done`; the PM will file them.

### Steps

1. **Regressions first.**
   - Added `test_s3_overlap.py::test_cancel_stops_workers_before_the_parent_settles` and `test_rvw_export.py::test_read_ahead_holds_at_most_one_plus_depth_batches` (4 cases), plus `::test_a_failed_render_holds_no_thumbnail_once_the_export_raised`.
   - On unchanged `94d26b7` source: **6 failed** (`.tmp/rcfx/red.log`). Peaks were 2, 3 and 4 against bounds of 1, 2 and 3 (that is, depth + 2). The exception case peaked at 3. "the worker was not stopped while the parent step ran" after a 10 s wait.
2. **Fixes.**
   - `schedule.py`: exceptional-exit order as approved, plus the `closed` guard in `_call`.
   - `export.py`: `images.clear()` after `emit`, and in `finally` with `reads.clear()`.
   - The same 6 tests: **6 passed** in 3.08 s (`.tmp/rcfx/green.log`).
3. **Mutants** (`.tmp/rcfx/mut/run_mutants.py`). Each is a copy of one changed file. A scratch `-p mutload` plugin on `-o pythonpath=.tmp/rcfx/mut` maps only that module to the copy; a per-mutant `loaded.txt` marker shows the copy was imported. Identity copies M0 (schedule, export) passed.

   | Mutant | Result | Failing assert |
   |---|---|---|
   | M1 teardown back behind the parent wait | KILLED | "the worker was not stopped while the parent step ran" |
   | M2 `cancel_futures` dropped | KILLED | `['blocked', 'late'] == ['blocked']` |
   | M3 batch reference kept | KILLED | 5 failed (peaks) |
   | M4 window `+2` | KILLED | 5 failed |
   | M5 closed-queue guard removed | KILLED | `late`: `1 == 0` |
   | M6 exception-path clear removed | KILLED | `live.now`: `1 == 0` |

   Afterwards `ruff format` moved one comment in `schedule.py` to its own line (no logic change); the mutant anchors are unchanged.
4. **Gates and docs.** On the final bytes of the 4 changed code and test files:
   - `ruff check`: `All checks passed!`
   - `ruff format --check`: `4 files already formatted`. The first check reported 3 files to reformat; I fixed them with Edit.
   - mypy `src/curation`, Windows: `Success: no issues found in 310 source files`. The same with `--platform linux`.
   - Docs: `docs/stages/S3-concept-scores.md` (the run paragraph), `docs/execution.md` (the review export), `docs/implementation-notes.md` (T-RESOPT-CONCEPTS items 4 and 6). None of the three has a budget in `doc_budgets.json`.

### RC1: what happens to a running parent step

- **It is not killed.** A thread cannot be stopped, and `Future.cancel` refuses a RUNNING future (`_base.py:371-372`).
- **Its outcome is never posted** on the closed results queue (the `closed` guard under `self.lock`).
- **Its `shard_writer` commit lands or never does.**
  - If it lands, the commit is valid: every node it reads was DONE before it started, and its stage hash and input digest are the expected ones.
  - If it never lands, no committed state exists, and a rerun redoes the shard.
  - Either way resume stays correct (R-031). There is one writer per shard, and state lives on the store (decision 92).
- **The final wait is unbounded by design.**
  - On an object store it is bounded per request by `storage.object.timeouts.connect_s`, `read_s` and `request_retries` (`storage/settings.py:236`, `:256-257`). On a local filesystem nothing bounds it.
  - It holds no worker or device: workers are stopped and the VRAM check is done before it starts.
  - At interpreter exit, the stdlib also joins such a thread (`thread.py:23-37`, `_python_exit`, registered with `threading._register_atexit`).

### Class sets (one run, on the final bytes)

- Run with `.tmp/rcfx/class_run.sh` through `test_slot.py`, `-n 2`, `--basetemp=<root>/.tmp/rcfx/bt`.
- Covered: `tests/concepts`, `tests/review`, and the importers of the changed modules: `ground_truth/test_silver.py`, `test_keyword_review.py`, `profile/test_t012p3_profile.py`, `test_examples_and_modes.py`, `test_family_modes.py`, `decision/test_s8_rootfree.py`, `cli/test_curate_mode_position.py`, `test_curate_modes.py`, `test_curate_units.py`, `test_curate_fup3.py`.
- Result: **1243 passed, 3 skipped in 432.72 s** (`.tmp/rcfx/class.log`).
- `not_run`:
  - `tests/gpu_pass`: no `gpu_pass` change.
  - The configs sweep and `test_config_key_effect.py`: no key changed.
  - The digest-pin suites: no digest changed.
  - `test_evidence_hash_scopes`, `test_json_depth`: they do not exist.
  - The full suite: the PM runs it.
  - Linux execution: only mypy `--platform linux` ran.
  - Any live GPU or process run: not authorized. The thread and queue doubles are not live evidence.

### Configuration audit (delta)

No key was added or changed.

| Operational value or behavior | Configuration path | Override and refusal evidence | Retained-literal class |
|---|---|---|---|
| Worker stop on an exceptional exit | `concepts.run.worker_stop_s` (existing, required) | `test_cancel_stops_workers_before_the_parent_settles` (0.01 s); existing refusal tests in `test_s3_settings.py` | configurable |
| Parent pool width | `concepts.run.parent_threads` (existing) | the same test (1); existing refusals | configurable |
| Read-ahead window bound | `review.run.read_ahead_batches` (existing) | `test_read_ahead_holds_at_most_one_plus_depth_batches` (0, 1, 2); existing refusals in `test_rvw_settings.py` | configurable |
| `cancel_futures=True`, `wait=False` on an exception; final `wait=True` | code | M1, M2 | safety-bound (worker and device release before a blocking wait; no deployment choice) |
| `closed` flag | code | M5 | protocol-bound (no post on a closed queue) |
| Test event bounds (`release.wait(20)`, `stopped.wait(10)`, `join(20)`), tracked bytes, inline pool | tests | n/a | test-only |

### Pre-mortem (own new code)

1. A parent step blocked forever still blocks `run_nodes` from returning (by design), but it no longer holds a worker or device. A second Ctrl-C interrupts that join.
2. `images.clear()` empties the list `emit` passed to `contact_sheet`. If a future `contact_sheet` kept the list after it returns, it would see an empty list. Today it returns PNG bytes and keeps nothing.
3. A parent step that finishes after `closed` drops its outcome. That is correct only because the loop has already exited. `closed` is set only in `finally`.
4. On a normal exit `closed` is also set before teardown, but no parent step is running then, so nothing is dropped.
5. The VRAM check on an exceptional exit now runs before running parent steps settle. Parent steps are CPU-side (tables, selection), so the reading is not affected. That is an assumption based on the node table in Step 0.

### Scratch

- Written: `bt` ~0.182 GB, mutant copies 0.0002 GB, logs about 15 KB; about **0.18 GB** in total.
- `purge_tmp.py purge-children .tmp/rcfx bt mut tmp` removed `mut` and `tmp`. It **refused `bt`**: protected `models` folders of the test fixtures, the same as the earlier round. Left for the PM.
- Kept: `red.log`, `green.log`, `class.log`, `run.sh`, `class_run.sh`.
- No process left running: the background pytest and the monitor both ended.

### Handoff (fix round 1)

- **Current status:** RC1 and RC2 fixed and tested; gates clean; not committed.
- **What was already done:**
  - Both RCA tables.
  - Regressions red on `94d26b7` (6 failed) and green after the fix.
  - 6 of 6 mutants killed; both identity mutants pass.
  - Class sets 1243 passed and 3 skipped in one run.
  - ruff, format and mypy (Windows and linux) clean.
  - Docs: S3 stage doc, `execution.md`, implementation notes.
  - Changed files: `src/curation/concepts/schedule.py`, `src/curation/review/export.py`, `tests/concepts/test_s3_overlap.py`, `tests/review/test_rvw_export.py`, and the three docs.
- **What the next agent must do:**
  - Review only the delta: the `run()` `finally` and `_call` in `schedule.py`; the batch loop in `export.py`.
  - The PM purges `.tmp/rcfx/bt`, runs the full suite and the GPU smoke after merge, and files the two P3 items.
- **What must not be repeated:** the RCA sweeps, the red/green runs, the mutants (`.tmp/rcfx` logs), the class-set run.
- **Noticed, not done:**
  - P3: `storage/layer.py:362-384` `prefetch` holds up to depth + 2 results; its docstring bounds only loads in flight.
  - P3, plausible, source read only: `vlm/stage.py:933-960` `_Feeder`. The previous `data` survives the next `_top_up` (+1 request).

## Follow-up: mypy test typing

T-MYPYS3 plan: (1) type `TOP1` as `dict[str, Any]` so `**TOP1` matches `**overrides: Any` (`c_helpers.py:328`); (2) `cast(Storage, NS(...))` for the labelled store double (`schedule.py:87`); (3) drop the unused `type: ignore`.
Result: `mypy` and `mypy --platform linux` on the whole repository: `Success: no issues found in 572 source files`; `ruff check`: `All checks passed!`; `ruff format --check`: `1 file already formatted`. No errors elsewhere in `tests`. `not_run`: configs sweep, config-key-effect, digest-pin suites, tests outside `tests/concepts`.
