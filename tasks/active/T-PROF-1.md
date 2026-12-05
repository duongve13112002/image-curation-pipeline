# T-PROF-1: CPU profiling scout

## Worker completion

- [x] **Changes:** Created this task file from the template and recorded Step 0.
- [x] **Checks:** Five CPU-only helper probes ran through the test-slot limiter; details below. Full-stage coverage remains incomplete.
- [x] **Cleanup:** Apply plan spools were discarded; small cited probe scripts and reports remain in task scratch. No process was left running by the synchronous commands.
- [x] **Remaining:** Profile the uncovered stages and real end-to-end CPU paths before treating the ranking as comprehensive.

## Step 0

- **Unknowns and failure modes:** Real stage entry points and safe direct-call boundaries remain to be verified; smoke tables and profiles may be inaccessible or unsuitable, some paths require GPU, model services, calibrated inputs or write to the original data root. Small inputs and profiler overhead can distort rankings; native-library time and Python loop time must be distinguished. The smoke report says S8 and apply did not run, so synthetic inputs may be needed. Concurrent workers may hide work from the main process profiler.
- **Questions, ranked:** None requiring a new product decision. Proposed handling: (1) if an entry point cannot run without a prohibited resource, profile its isolated CPU helpers or report it `not_run`; (2) use bounded synthetic inputs where smoke inputs are unsuitable, and state the data sizes and measurement limits; (3) list compiled-extension/new-dependency candidates separately for a later user question.
- **Plan and finish checks (R-030, R-031, R-032, R-040; decisions 675, 711, 712):**
  1. Read architecture, execution, the smoke report, CLI help and end-to-end test runners; identify actual CPU-only entry points, table dependencies and safe output paths.
  2. Under `.tmp/T-PROF-1/`, prepare bounded probes against real functions or stages for S0/S1 decode and thumbnails, S3 concepts, S4 pairs/centers/clusters, S5 flags/representatives, S6 routing, S8 policy/manifest, apply planning, and S2/S7 CPU orchestration; read smoke tables in place only. Exclude GPU, model calls and apply execution; classify unavailable work as `not_run`.
  3. Run each probe through the worktree limiter using the project interpreter, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `src` on `PYTHONPATH`, empty `CUDA_VISIBLE_DEVICES` and task-local temp. Planned command shape: `<project-venv-python> -B tools/agent-workflow/test_slot.py -- <project-venv-python> -B .tmp/T-PROF-1/profile_probe.py <case>`; the probe uses standard-library `cProfile`/`pstats`. Record actual commands and any subprocess limitations.
  4. Save small cited profile files or text summaries; rank measured functions with file:line, own/cumulative seconds, calls, stage share, Python-loop versus native classification, proposed changes, operation counts and equality tests. Separate dependency/extension candidates, report limitations and four handoff labels. No speed claim without measurement.

## Steps

- Step 1: Read architecture, execution, smoke-6, CLI help and end-to-end fixtures; the CLI runs its body on a separate thread, so direct function probes avoid missing its work.
- Step 2: Measured real apply, S8 policy, S6 band and S4 union helpers on 10,000 synthetic rows/nodes, plus seven smoke decode tables read in place; full-stage coverage is incomplete.

## Measurements and findings

Performance evidence, one cold unprofiled call followed by one profiled call; no repeat or statistical claim. Synthetic policy and band calls repeat a single test fixture; S4 is a 10,000-node chain; apply uses a real planner and 10,000 distinct synthetic paths with one shared tag and no collisions. It is based on `tests/apply/test_apply_plan.py` and its helper; S8 uses the pure-policy fixture from `tests/decision/test_s8_policy.py`, not the full S8 end-to-end fixture. Smoke IO reads seven decode files in place: 1,127 rows, 155,509 bytes (0.156 MB); no tables were copied. Top 15 own-time entries and all project frames are in the matching `.tmp/T-PROF-1/{apply,s8_policy,s6_band,s4_union,smoke_io}.txt` and `.pstats` files.

| Probe | Wall no profiler / with profiler, s | Profile own time: project / built-in native / other, % |
|---|---:|---:|
| Apply planning | 0.427 / 1.418 | 39.5 / 26.2 / 34.3 |
| S8 pure policy only | 0.034 / 0.095 | 39.3 / 14.2 / 46.6 |
| S6 band helper only | 0.0012 / 0.0045 | 70.2 / 0.3 / 29.4 |
| S4 union helper only | 0.116 / 0.105 | 72.5 / 10.2 / 17.3 |
| Smoke decode-table IO helper | 0.0575 / 0.00795 | 1.0 / 8.3 / 90.7 |

The category `other` includes library Python, synthetic driver and native operations charged to their Python caller; cProfile cannot separate all native time from frame own time. The second run benefits from caches, especially IO; the observed wall difference is not a reliable overhead estimate. S4 `find_all` own 0.0763 s, cumulative 0.1051 s, five calls, includes NumPy indexed operations; it is not classified as a Python row loop. It performs 5,006 `array_equal` calls for this chain. A different vectorized union strategy is an unverified candidate, with component-label and smallest-root equality over adversarial graphs required.

### Ranked Python-frame candidates (limited to the measured helpers)

Own/cumulative seconds are profiled values, shares are own time divided by the relevant helper's total profile time; nested functions overlap in cumulative time. Changes and counts after are proposals, not implemented or measured. All rows are Python per-row, per-character, or orchestration loops.

| # | Function | Own / cumulative s; calls; share | Proposed change; operation count; equality test |
|---|---|---|---|
| 1 | `apply/plan.py:308 _final_rows` | .1037 / 1.0482; 10,001; 7.4% | Batch columnar plan generation: 10,000 row yields to about 10 batches at 1,024 rows; compare every plan field and order, including collisions. |
| 2 | `apply/naming.py:55 safe_name` | .0611 / .2841; 20,001; 4.4% | Reuse normalized results for repeated components, avoiding duplicate pass work: 20,001 calls toward 10,001 distinct input components in this fixture; compare all Unicode, reserved-name and replacement cases. |
| 3 | `apply/plan.py:363 _rows` | .0494 / .5632; 20,002; 3.5% | Reuse prepared rows across the two passes in bounded batches or a spool: 20,000 row preparations toward 10,000; compare complete ordered plans and bounded-memory behavior. |
| 4 | `apply/plan.py:252 build_plan` | .0434 / 1.4173; 1; 3.1% | Batch collision-key processing: 10,000 first-pass row iterations toward 10 batches, preserving two-pass collision checks; compare collision, quarantine and suffix plans. |
| 5 | `apply/naming.py:59 <genexpr>` | .0395 / .0854; 177,784; 2.8% | Batch or cache name normalization: character callbacks reduced from 177,784 toward distinct-name characters; compare unsafe Unicode and trailing-dot results. |
| 6 | `apply/naming.py:42 _bad_char` | .0385 / .0539; 177,784; 2.7% | Same normalization change, reducing Python per-character calls toward one vectorized operation per batch; compare character classes and replacements. |
| 7 | `apply/naming.py:72 collision_key` | .0347 / .0584; 160,002; 2.5% | Cache repeated path-component casefolds: 160,002 calls toward distinct components; compare casefold collisions and destination refusal semantics. |
| 8 | `apply/plan.py:208 _key` | .0312 / .0797; 30,000; 2.2% | Reuse first-pass destination keys where safe: 30,000 hashes toward 20,000 with a bounded spool; compare collision and suffix keys exactly. |
| 9 | `apply/plan.py:333 <genexpr>` | .0301 / .0719; 130,000; 2.1% | Batch or reuse normalized destination components: 130,000 callbacks toward batch or distinct-component count; compare generated destinations and ordering. |
| 10 | `decision/policy.py:256 decide` | .0284 / .0932; 10,000; 29.8% | Batch common policy paths, avoiding per-row dataclass replacement: 10,000 calls toward about 10 batches; compare decisions, flags, reasons, uncertainty and edge cases. |

Compiled extension/new dependency only: none demonstrated by this evidence; do not infer necessity from the S4 chain. No extension or dependency was added.

**Not run:** S0/S1 decode/thumbnail computation, S3 concepts, S4 centers/pair generation and complete stage, S5 flags/representative, S6 complete stage, S8 complete stage and manifest writing, and S2/S7 CPU orchestration. Their real input wiring and safe recomputation were not completed in this turn; model/GPU operations and VLM calls are unauthorized. These are coverage gaps, not proof they cannot run CPU-only. No cross-stage top ten or compiled-language parity claim is supported.

**Commands:** Set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `CUDA_VISIBLE_DEVICES=`, `TEMP=TMP=<worktree>/.tmp/T-PROF-1`; from worktree run `<project-venv-python> -B tools/agent-workflow/test_slot.py -- <project-venv-python> -B .tmp/T-PROF-1/profile_probe.py` and the same command with `smoke_io.py`; both exit 0. The package origin was asserted under worktree `src`. CLI help was run through the same limiter. No tests, lint, GPU or network run; no runtime changes.

**Research evidence:** `docs/architecture.md` and `docs/execution.md` describe stage boundaries and threaded CLI; `tests/cli/test_decide_e2e.py` calls `main` with real S8 and a labelled input double; `tests/apply/test_apply_plan.py`, `tests/decision/test_s8_policy.py`, `tests/router/test_s6_bands.py`, and `tests/dedup/test_unionfind.py` supply synthetic fixture shapes. Classification: source-verified. Probe results above: CPU live performance, synthetic except smoke IO. No external API claim.

**Configuration audit:** Not applicable: no runtime source or operational configuration changed; settings above are test-only fixtures. Override and refusal tests not run because no configuration changed.

**Current status:** BLOCKED on remaining profiling work; partial evidence only.
**What was already done:** Five helper probes and top-15 reports; no source changed or commit made.
**What the next agent must do:** Drive the omitted stages and full S8/apply fixtures with at least 10,000 rows, measure their own time and wall overhead, then re-rank across stages.
**What must not be repeated:** Do not present this helper ranking as full pipeline profiling, treat cProfile caller time as exclusively Python, use the smoke data root for writes, invoke GPU or VLM, or rerun the same measurements without a reason.

# Attempt 2 (Claude Code, Opus 5.5; 2026-12-05)

## Step 0 (approved by the brief; scout, continues)
- **Unknowns:** whether CPU stages recompute while S2 resumes without a GPU; how to see worker-thread and child-process work; S3 workers need `compute: gpu` by default; S7 needs the VLM server.
- **Plan:** copy the smoke-6 data root (24 MB) to `.tmp/T-PROF-1/work`; per stage delete only that stage's `registry/state/<stage>/` dirs and run the real CLI three times (plain, process-wide cProfile, stack sampler) through `test_slot.py`; merge, rank, write here; delete the copy. Finish: per-stage tables, top-10, extension list, GPU-feed answer, four labels.

## Steps
- s1. Read smoke-6, resume (`storage/shards.py:283`), S2 input digest (`gpu_pass/plan.py:43`, `decode/digest.py:42`: tar sha256; tars deterministic, `decode/thumbs.py:73` mtime 0), S3 worker devices (`concepts/worker.py:165`), worker spawn (`gpu_pass/stdio.py:123`, PYTHONPATH from sys.path), decode pool (`decode/pool.py`, multiprocessing). Worktree HEAD `132814ce` = `5fc7d89f` + docs (no `src`/`configs` diff).
- s2. Copy 24 MB; profiles `a2/p*.yaml` (smoke-6 copies, data root changed; overlays: `concepts.run.compute: cpu` (no GPU; not in the S3 stage hash: probe resumed S3), `storage.map_timeout_s: 120` + `runtime.teardown_timeout_s: 30` (dev 1.7 s / 0.3 s units overran under the profiler: first profiled run failed `Unsettled`), route `vlm.budget_calls.main: 0`, decode run `runtime.gpus: [7]` guard). Probe run: every stage `resumed`, 4.6 s, GPU 0 MiB before and after.
- s3. Per-thread `cProfile` is impossible on CPython 3.12.10: a second `Profile.enable()` raises `ValueError('Another profiling tool is already active')` and one Profile sees every thread (`a2/check_cprofile.py`, experiment). Design: `a2/site/sitecustomize.py` on PYTHONPATH loads in the CLI process and every child (decode pool spawn, S3 worker interpreters): mode `cprof` = one process-wide cProfile per process; mode `samp` = 5 ms `sys._current_frames` sampler, own/cumulative per thread name. Campaign `a2/campaign.sh` running.
- s4. S3 analysed (`a2/out/s3_cprof.txt`, `s3_samp.txt`): project Python own time 1.11 s of 13.4 s non-wait; the rest is imports (`compile` without bytecode cache), pickle, file IO, waits. S2 feed answered from the smoke timings (below). Next: S4, S5, S6, S0/S1 analyses, ranking.
- s5. Campaign done (15 runs, `a2/logs/campaign.txt`): every run exit 4 (score) or 0 (route), GPU `0 MiB`, 0 compute apps before and after each run and at the end. Decode recompute: S2 **resumed** (tars byte-identical, experiment), S5 reran (reads decode). S6 recompute: same bands 176/85/742; S7 resumed, **0 requests**. Decode-worker profiles lost (below). Copy deleted at the end.

## Results (one run each; 2249 images, smoke-6 data; Windows 11 dev machine; CPU only)

**Method.** `a2/site/sitecustomize.py` (on PYTHONPATH, so loaded by the CLI process, the decode pool children and the S3 worker interpreters) runs either one process-wide cProfile per process (`cprof`) or a 5 ms stack sampler per thread (`samp`). Python 3.12 limits: a cProfile sees every thread through one event stack, so **own time and call counts are reliable, cumulative time of functions that span waits is not** (for example `cli/main.py:_await` shows 548 s); waits (`WaitForSingleObject`, lock `acquire`, `_pickle.load` on worker pipes) are separated as `wait`. Stage seconds are the CLI's own `elapsed this invocation` (`a2/stage_walls.py`). Outputs: `.tmp/T-PROF-1/a2/out/{s01,s3,s4,s5,s6}_cprof.txt` (top 15 by own time, top 25 project functions, class shares), merged `out/{s01,s3,s4,s5,s6}.pstats`, `out/s3_samp.txt`; logs `a2/logs/`.

| Stage | Stage s plain / cprof / samp | Run wall s plain / cprof | Non-wait own s (cprof) | `src/curation` Python | stdlib + lib Python | native (io, os, compile, pickle, NumPy, FAISS, ...) |
|---|---|---|---|---|---|---|
| S0/S1 decode (parent only) | 18.6 / 16.3 / 14.9 | 32.5 / 31.8 | 17.9 | 2.43 (13.6%) | 3.67 | 11.8 (io 4.73, os 2.40, pickle 1.58, compile 0.72; NumPy 0, PIL 0 in the parent) |
| S2 gpu_pass | resumed 0.1-3.0 | n/a | n/a | `not_run`: GPU work (no GPU for this agent) | | |
| S3 concepts (`compute: cpu`) | 8.0 / 8.9 / 8.5 | 12.0 / 15.3 | 13.4 | 1.11 (8.2%) | 3.26 | 9.0 (compile 1.24, io 1.81, os 1.76; NumPy 0.07) |
| S4 dedup (+S5 rerun) | 3.3 / 4.2 / 3.2 | 10.2 / 13.5 | 9.6 | 1.26 (13.1%) | 2.91 | 5.4 (os 1.72, io 1.22, compile 0.79; NumPy 0.13, FAISS 0.06) |
| S5 flags | 1.3 / 2.1 / 1.6 | 6.2 / 8.4 | 6.9 | 0.78 (11.3%) | 2.2 | 3.9 |
| S6 router | 3.5 / 4.9 / 4.0 | 8.1 / 12.4 | 9.2 | 0.92 (10.1%) | 2.1 | 5.7 (compile 0.90, io 1.79, os 1.62) |
| S7 vlm | resumed 0.8 | | | `not_run`: needs the VLM server (no GPU) | | |

Top own-time entries are the same in every stage (full top 15 in each `out/*_cprof.txt`): `_winapi.WaitForSingleObject` (12-32 s, wait), lock `acquire` (2-12 s, wait), `builtins.compile` (397-695 calls, 0.7-1.24 s: imports compiled from source because the runs use `-B`/`PYTHONDONTWRITEBYTECODE=1`), `_io.open`/`open_code`, `nt.stat` (16k-27k calls), `nt._getfinalpathname` (7.4k-14.9k calls, 0.57-1.0 s). **No stage has a Python row loop among its top 15**; the largest project function by own time is 0.31 s (`cancel.py:269 wait_due`, decode). S3 on CPU took 8.0 s against 32.2 s on the GPU in smoke-6 (that one included the GPU worker start; not a controlled comparison).

**Not captured:** the code inside the decode workers (PIL decode, phash, features). The workers are stopped at pool close while dumping: four `.pstats` files of 0 B and two truncated sampler JSONs (raw dumps deleted at cleanup; listing in this session: `*-stdio_py.pstats` 0 B ×4, `*-stdio_py.samp.json` 8,274 B and 40,834 B, both cut off). The decode timings give 1127 items, 34.7 s summed per worker (32.4 items/s per worker), 18.6 s stage wall, so the stage is worker-bound. The fix for a later run is a periodic dump in the worker sampler. S3 workers exit normally and were captured.

### Ranked Python-bound hot spots (across stages; savings are estimates from own or single-thread cumulative seconds, not measured)
| # | file:line | own / cum s; calls (stage) | Proposed change | Calls before → after | Equality test | Expected saving on this run |
|---|---|---|---|---|---|---|
| 1 | `storage/keys.py:199 local_path` → `fspath.py:41 resolve` → `ntpath.realpath` → `nt._getfinalpathname` | own 0.57-1.0 (getfinalpathname); 1.7k-3.3k `local_path`, 4.8k-7.1k `resolve`, 7.4k-14.9k realpath syscalls per run | resolve the anchored data root once; cache resolved parent directories per run (a key is already validated lexically); keep the per-open link check of `storage/anchored.py` | about 10k realpath walks → about 100 (distinct directories) | `local_path` equal for every key of a run; existing link/junction refusal tests unchanged (safety-bound: AGENTS section 6) | 0.6-1.0 s per stage run, about 3-4 s per score+route |
| 2 | `decode/digest.py:42 projected_digest` + `:23 _put_many` | own 0.12-0.17, cum 0.5-0.87; 54-138 calls per run from `gpu_pass/plan.py:62 plan_jobs` (28 calls/run), `flags/inputs.py`, `dedup/corpus.py:78` | memoize per (shard, decode attempt_id, file, columns, thumbnails) in the process (an attempt is immutable); `_put_many` keeps a per-value `raw_decode` loop: replace with one length pass | 138 → 14 (7 shards × 2 projections) | digest equal to the uncached v1 for every shard and column set; new attempt id → recomputed | 0.5-0.8 s per stage run |
| 3 | imports: `builtins.compile` via `importlib` | own 0.72-1.24; 397-695 calls per process (CLI and each S3 worker) | configuration, not code: let runs keep a bytecode cache under the project (`PYTHONPYCACHEPREFIX=.cache/pycache`) instead of `-B` | 400-700 compiles → 0 after the first run | same outputs (no code change) | 0.7-1.2 s per process per run |
| 4 | `decode/pool.py:414 _scan`, `:392 <genexpr>`, `cancel.py:269 wait_due` (decode manager) | own 0.13 + 0.04 + 0.31; 88,880 / 94,435 / 22,196 calls | wake on the next due time or a change of the generation that published, not on every publication; rescan only that generation | 88,880 scans → about 2 × 1127 items | pool lifecycle tests (retirement, timeouts, dead worker, cancellation) unchanged | 0.4 s GIL time in the decode parent |
| 5 | `storage/state.py:116 parse_state` + `:197 _file_entry` | own 0.02-0.03, cum 0.16-0.23; 575-713 / 2.1k-2.5k calls | cache parsed state per (key, size, mtime) for a run; consumers re-read the same ~100 state files | 700 → about 100 | `ShardState` equal; a rewritten state is re-read | 0.15-0.2 s per run |
| 6 | `storage/keys.py:46 validate_component` → `components.py:20 component_problem`; `keys.py:54 validate_key` | own 0.04-0.075 + 0.02; 13k-27k / 4.2k-4.8k calls | validate a key once (`functools.lru_cache` on the string, or validate at key construction) | 25k → about 2k distinct keys | same refusals for every bad key (existing Hypothesis tests) | 0.1 s per run |
| 7 | `concepts/kernels.py:94 rank_features` | own 0.127, cum 0.256; 12 calls (S3) | own time in a NumPy kernel suggests per-concept Python work: read the source, then one batched rank (`argsort` over the block) | per concept → per block | ranks equal on ties and NaN | at most 0.1 s here; scales with concepts |
| 8 | `router/run.py:860 _feature_row`, `:840 _nan`, `:920 concept_pairs` | own 0.021 + 0.016 + 0.028; 8,623 / 51,738 / 827 calls (S6) | build the feature matrix by columns (Arrow/NumPy `fill_null`, vector ops) per shard | 60k → about 7 × columns | S6 bands, probabilities and the 17 columns byte-equal | 0.05-0.1 s here; linear in images × concepts |
| 9 | `vlm/stage.py:416 _plain` from `:556 ask_key_of` | own 0.021, cum 0.053; 13,412 recursive calls for 351 asks | canonicalize the shared (profile) part of the request identity once; per ask only the varying fields | 13k → about 700 | `ask_key_of` equal for every request (resume of committed S7) | 0.04 s; linear in VLM asks |
| 10 | `profile/config.py:59 thaw`, `profile/yamlio.py:158 _node` | own 0.012 + 0.014; 12k-26k / 4.8k calls | keep one frozen view per stage instead of thawing per access | 26k → about stage count | profile equality and stage hashes unchanged | 0.03 s |

Sum of rows 1-6: about 2-3.5 s per stage run, about 6-10 s across S0-S6 of one score+route on this run; most rows scale with the number of shards and consumers, not with images. The image-scaled CPU work is inside the decode workers (not captured) and the native libraries.

**Only a compiled extension or a new dependency could speed up:** nothing shown by this evidence. A candidate needs a decode-worker profile first: per-image JPEG decode and resize (Pillow, already native; a SIMD build or another decoder would be a new dependency) and phash. The FAISS (0.06 s), NumPy (≤ 0.13 s) and hashing (≤ 0.16 s) shares are already native and small.

**Does CPU feeding leave the GPU waiting?** S2: no. Smoke-6 timings (`timings/e6-score-1`, read from the copy): `gpu_pass decode-bound share (decode_wait_s / wall_s): 0.005`. The prefetch thread (`gpu_pass/shard.py:239`, `gpu_pass.prefetch_batches`) keeps ahead of the consumer. Of 147.4 s of S2 wall, model forwards take 117.1 s and loads 25.6 s (siglip2 load 21.3 s). GPU utilization samples (`gpu_util-gpu_pass-*.parquet`, 274 non-null): mean 50%, median 43%, 53% under 50%. The low utilization therefore comes from the GPU side (seven models forwarded one after another, batch sizes, the loads), not from CPU feeding. S0/S1: `gpu_pass/plan.py:62-76` plans S2 only from a source's committed decode index, so for a source the GPU is idle during decode by construction (13.1 s in smoke-6). That is serialization, not starvation; overlap would need per-shard S2 planning.

## Limits
- The cumulative seconds of functions that span waits are not reliable (shared cProfile stack on 3.12). Rows use own time or single-thread cumulative time.
- Profiled runs used `storage.map_timeout_s: 120` and `runtime.teardown_timeout_s: 30` (the dev 1.7 s / 0.3 s failed under the profiler). S3 ran with `compute: cpu`. One run each; no variance.

## Completion report
- **Work completed:** real-CLI profiling of S0/S1, S3, S4, S5 and S6 on a copy of the smoke-6 data root, three runs per stage; cross-stage ranking; S2 feed analysis.
- **Result and evidence:** the tables above; files under `.tmp/T-PROF-1/a2/` (`out/`, `logs/`, scripts).
- **Important changes and reasons:** none tracked. Scratch profiles and the profiler only.
- **Problems, risks and remaining work:** decode-worker internals, S2 and S7 are `not_run`; no fix implemented (later tasks).
- **Noticed, not done:** decode workers are killed before atexit (`decode/pool.py` close path), so no in-worker exit hook ever runs, profilers included. The smoke and run guides use `-B`, which costs about 1 s of compile per process.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How resume decides | `storage/shards.py:283`, `gpu_pass/plan.py:43-89`, `decode/digest.py:42`, `decode/thumbs.py:73` | raw | stage hash + input digest; S2 binds decode tar sha256; tars deterministic | source-verified, experiment (S2 resumed after decode rerun) |
| S3 on CPU | `concepts/worker.py:165`, `configs/curation.example.yaml:456` | raw | `concepts.run.compute: cpu` is a profile choice, not in the S3 hash | source-verified, experiment (probe resumed S3) |
| Child processes inherit the profiler | `gpu_pass/stdio.py:123-159` | raw | PYTHONPATH from sys.path, `-B` only | source-verified, experiment |
| Per-thread cProfile on 3.12 | `a2/check_cprofile.py` | run | second enable raises ValueError; one Profile sees all threads | experiment |
| S2 feed | smoke-6 `timings/e6-score-1` via `curation timings`, `a2/gpu_util.py` | raw | decode-bound share 0.005; util mean 50% | experiment (recorded by the smoke) |

### Configuration audit
No source or tracked configuration change. Scratch overlays (`a2/p-*.yaml`): data root, `concepts.run.compute: cpu`, `storage.map_timeout_s`, `runtime.teardown_timeout_s`, `vlm.budget_calls.main: 0`, `runtime.gpus: [7]` guard. All are existing validated keys and test-only for this scout. No literal added.

## Handoff (attempt 2)
- **Current status:** done. Real `score`/`route` CPU stages were profiled per process and thread on a copy of the smoke-6 data. At this scale, `src/curation` Python is 8-14% of non-wait own time per stage, with no row loop in any top 15. GPU 0 MiB throughout; copy deleted.
- **What was already done:** per-stage tables, a 10-row ranking with calls before and after and equality tests, the S2 feed answer (decode-bound 0.005), the extension list (none shown).
- **What the next agent must do:** (PM) choose fix tasks for rows 1, 2, 4 (and the bytecode setting, row 3). Profile the decode workers with a periodic dump (`a2/site/sitecustomize.py` plus a timer) before any decoder or extension question. Repeat on a larger corpus (shard count, not images, drives rows 1-6).
- **What must not be repeated:** per-thread cProfile on 3.12 (impossible); profiling with the dev 1.7 s map unit (fails `Unsettled`); reading cumulative times of waiting functions as work; running decode recompute without the `runtime.gpus` guard.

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


