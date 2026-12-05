# T-GPUMEAS-7: dev-GPU measurement of S2 feed and S7 server parallelism

Kind: run. R-IDs: R-031, R-040, R-006 (decisions 296, S43, 711, 712, 716). Measurement only, no source change, 0 paid calls. GPU authorized by decision 716 for this measurement only. Step 0 approved by the PM brief (finish in one turn).

## Task brief
- **Task name:** T-GPUMEAS-7. **Role:** run agent. **Model:** Sonnet 5.5 (Claude Code).
- **Expected output:** (A) S2 GPU-utilization table; (B) S7 by slot count (`-np 1/2/4`) table with equality vs `-np 1`; teardown. **Scope:** `.tmp/T-GPUMEAS-7/`, `runs/t-gpumeas-7-2026-12-05/`, `data/t-gpumeas-7*/`, this file. No tracked change, no commit.
- **Must not be repeated:** scoring with a base profile then routing with the collect profile (F-062); typing a digest; bypassing the gate; reading these numbers as a benchmark.
- **Ignored evidence paths:** `runs/t-gpumeas-7-2026-12-05/*`, `.tmp/T-GPUMEAS-7/*`, `data/t-gpumeas-7*/`.

### Research required before code (done)
`tasks/active/T-E2E-SMOKE-6.md` (procedure, lesson: score with the collect profile); `gpu-live-run` skill (preflight, one job at a time, teardown); `src/curation/gpu_pass/settings.py` (feed keys); `src/curation/vlm/settings.py:475`, `client.py:256-357` (client width); `runs/t-e2e-smoke-5-2026-11-28/server_help.txt` (`-c`, `-np`, `-kvu`).

### Configuration impact
None: no source or `configs/` change. Scratch profiles `g7*.yaml` (`make_g7.py`) are SMOKE-6 copies: diff after rename is empty for the four copies (only data root `data/t-gpumeas-7/work`, apply roots and `extends` differ). Three override profiles `g7-np{1,2,4}.yaml` extend `g7-collect.yaml` and change **only** `vlm.backends.main.max_concurrency` (named override, scratch only). No literal added.

## Step 0 facts (read only)
- **Client width = 1 in the dev profile (brief premise corrected):** resolved `vlm.backends.main.max_concurrency = 1` (`configs/curation.dev.example.yaml:191`, schema default 1 at `vlm/settings.py:475`; the client pool has `max_concurrency` workers per backend, `vlm/client.py:357`; the stage wave width is the sum, `vlm/stage.py:1209`). So in SMOKE-6 requests were NOT sent concurrently: one at a time, and `-np 1` was not the binding cap. To measure server parallelism the scratch profiles set the client width equal to the slot count (`g7-np{N}.yaml`).
- **`-c` semantics (build b12329 help, lines 25, 463, 481):** `-c` is the total context; with an explicit `-np N` unified KV is off (`-kvu` default enabled only when slots are auto), so each slot gets `c/N`. Hence `-c 8192*N` keeps 8192 per slot.
- **S2 feed keys (resolved):** `gpu_pass.decode_threads 4`, `gpu_pass.prefetch_batches 2`, `gpu_pass.prepared_buffer_mb 4096`, `gpu_pass.cpu_processes 1`, `runtime.gpus [0]`, `runtime.shard_size 200`, `runtime.cpu_workers auto`, per model `models.<id>.batch_size` (siglip2 16, topiq 16, freepik-nsfw 16, watermark-siglip2 16, nudenet-320n 8, ppocrv6-small-det 8, sscd 16). `gpu_pass.profiling.sample_s 0.5` is the pipeline's own nvidia-smi sampler (`gpu_util-gpu_pass-*.parquet`).
- **Mode checks** (`modecheck.py`): score/route/review-export/apply/fit exit 0; `decide` 1 (known sentinel, not used). **Gate:** `run_approval_gate.py check --run t-gpumeas-7 --profile .tmp/T-GPUMEAS-7/g7-collect.yaml` -> `REFUSED: no approval manifest t-gpumeas-7.json: record it after the user approved the profile` (exit 1, the known scratch-profile refusal; not bypassed). `verify_models.py` exit 0 PASS; `check_local_only.py` PASS (budgets `{main 1200, cloud_claude 0, cloud_gemini 0}`); server files equal SMOKE-6 (gguf `79aa0b58`, mmproj `cd88edcf`, exe `384981a0`). Baseline 17:57:33: `0 MiB / 8151 MiB`, 0 %, no compute app, port 8089 free, D: 152 GB free.

## Steps
- s1 (`score`, job 1). Baseline 17:57:33 `0 MiB`, no compute app. `run_score.ps1 g7-score-1 score1` with the **collect profile** (`g7-collect.yaml`, SMOKE-6 lesson), sampler `nvidia-smi --query-gpu=timestamp,utilization.gpu,memory.used --format=csv -lms 500` PID 23760, `score` PID 47448: **exit 4** (same `not_run` filters as SMOKE-6), wall 267 s, err 0 lines, peak 2974 MiB, counts equal SMOKE-6 (S0/S1 2249, S2 10098, S3 6422, S4 2976, S5 1237; flags 9/3/0/6/94). Sampler stopped by PID (not alive). Stage elapsed: S0/S1 18.4 s, **S2 201.6 s** (SMOKE-6 154.2, SMOKE-5 209.9), S3 38.9 s, S4 10.1 s, S5 2.8 s. Worker lifecycle (S2): ready 1.375 s, start 0.265, exit 2.719.
- s2 (setup for B). `copy_cal_g7.py`: `router_calibrator.json` 815 B `8064a39e…7592` asserted. `collect-artifact` exit 0 (3 keys); `vlm_collect.json` `a0ad48ae…` **byte-equal to SMOKE-6's**. `root_copy.py snapshot`: **23.4 MB, 168 files** copied (the whole post-score root; the tables are small) to `data/t-gpumeas-7-pristine/work`; before each `route` the live root was deleted and re-copied from it (S6 and S7 state reset; S6 reruns in 3.6 s, its routing table was equal across the three runs).
- s3-s5 (`route`, jobs 2-4, one at a time). `run_route.ps1 <np>`: `llama-server` (b12329, same flags as SMOKE-6 except `-c 8192*np -np N`; server log confirms `n_slots = N, n_ctx_slot = 8192, kv_unified = 'false'`), `route` with `g7-np<N>.yaml`, sampler, all three stopped by PID. np1: server PID 4400, route PID 1384, sampler 43320, exit 0, wall 197.1 s; np2: 41884 / 41096 / 32900, exit 0, 163.9 s; np4: 14488 / 47972 / 8336, exit 0, 159.2 s. Each: S7 `351 queued, 351 request(s) sent`, 702 rows in 28 files of 29 shards, err log 0 lines, teardown line in `pids.txt` (server not alive, port 0, `0 MiB`). **0 paid calls** (cloud budgets 0; local 351 per run of cap 1200).
- s6. `analyze_s2.py`, `analyze_s7.py`, `compare_ctrl.py` (read only) -> `s2_analysis.txt`, `s7_analysis.txt`, `ctrl_analysis.txt`.

## Table A: S2 GPU utilization (one run, `score` PID 47448, 17:58:54 to 18:02:09; RTX 5070 Laptop; Windows 11; GPU live, performance label; other machine load not recorded)
S2 window = first to last sample of the pipeline's own sampler (`gpu_pass.profiling.sample_s 0.5`), 195.9 s of the 201.6 s S2 elapsed. `utilization.gpu` is nvidia-smi's share of the sample period with at least one kernel running; it is not SM occupancy.
| Sampler | Samples in window | Median % | p10 % | p90 % | Mean % | Share <30% | Share = 0% | Share >=90% |
|---|---|---|---|---|---|---|---|---|
| External `nvidia-smi -lms 500` (my PID 23760) | 348 | 17 | 0 | 100 | 38.1 | **61.5%** | 26.7% | 25.9% |
| Pipeline sampler (349 of 384 non-null; 35 nulls reported by the run itself) | 349 | 17 | 0 | 100 | 38.1 | 62.2% | 27.5% | 26.4% |

Median utilization per tenth of the window (external): 0, 0, 9, 10, 12, 22, 22, 56, 24, 16 %. Peak memory 2974 MiB.

**S2 worker's own timing rows** (`timings/g7-score-1/gpu_pass/*.parquet`, `stage_timing.v3`, 7 shard rows, 1122 images; the 10098 rows are 9 slots x 1122 images; sums over shards): `wall_s` 191.7 (shard 1: 60.3, shards 2-5: 26.0-30.8, shard 6: 18.5, shard 7: 0.7), `read_s` 2.2, `decode_s` 70.6 (thread-summed), **`decode_wait_s` 1.1** (the model loop blocked on the decode prefetcher), `write_s` 1.6. Per model, sums over shards (`load_s` / `forward_s` / batches): topiq-nr 2.1 / 55.3 / 74; siglip2-so400m 18.7 / 43.9 / 74; **nudenet-320n 0.3 / 21.3 / 142 (ONNX provider `cpu`)**; freepik-nsfw 0.9 / 16.1 / 74; **ppocrv6-small-det 0.7 / 14.0 / 142 (ONNX provider `cpu`)**; sscd-disc-mixup 0.5 / 7.9 / 74; watermark-siglip2 1.0 / 2.9 / 74. Total `forward_s` 161.4 s = 82% of the window (the models run one after another inside one worker loop: `gpu_pass/shard.py` `_run_group`, `_run_batches`).

**Knobs (source-verified, none changed):** `gpu_pass.decode_threads` (4) and `gpu_pass.prefetch_batches` (2) size the `Prefetcher` that decodes and resizes ahead of the model loop (`shard.py:462-470, 525-534`); `gpu_pass.prepared_buffer_mb` (4096) bounds the prepared inputs (`shard.py:439-449`); `models.<id>.batch_size` (16 for the five GPU models, 8 for the two ONNX heads) sets the chunk (`chunk_size = max(batch_size of the group)`, `shard.py:514`); `runtime.shard_size` (200); `models.<id>.onnx.{provider, intra_op_threads}` (cpu, 4) for the two ONNX heads. `runtime.gpus` lists distinct ids (`settings.py:321`) and `cpu_processes` only sizes CPU workers (`worker.py:1`, `run.py:356`): on one GPU there is exactly one S2 worker, so no profile key adds a second worker per GPU.

**What would make S2 faster (one run, measurements, no change made):** in this run the CPU feed did not starve the GPU: `decode_wait_s` is 1.1 s of 191.7 s (0.6%), so more `decode_threads` or `prefetch_batches` has nothing to recover here. The GPU is idle for other measured reasons: (1) 62% of samples are under 30% because the seven models run serially in one worker and two of them (nudenet 21.3 s, ppocr 14.0 s, 35.3 s together = 18% of the window) run on the CPU provider while the GPU waits; the CPU-provider heads' `intra_op_threads` (4) and `batch_size` (8) are the only profile values that act on that time; (2) the first two tenths of the window sit at about 0% and shard 1 takes 60.3 s against about 27 s for a full shard (siglip2 load 18.7 s, first-batch warm-up of the other models; worker ready 1.4 s), a fixed cost that a larger run amortizes; (3) topiq-nr alone is 55.3 s of forward time at batch 16: a larger `batch_size` there is an untested hypothesis. The effect of any value change is NOT measured here; S2 time also moved between runs without a change (209.9 s SMOKE-5, 154.2 s SMOKE-6, 201.6 s this run), so a single run cannot attribute a gain.

## Table B: S7 by llama-server slot count (one run each; same 351 requests, same S6 output, client width = slot count)
Client width: the dev profile sets `vlm.backends.main.max_concurrency = 1` (`configs/curation.dev.example.yaml:191`), so SMOKE-6 sent one request at a time and `-np 1` was not the binding cap (brief premise corrected). The scratch profiles `g7-np<N>.yaml` override **only** `vlm.backends.main.max_concurrency` to N (named override, no source change).
| `-np` / `-c` (8192 per slot) | client width | S7 wall s | requests/s | vs np1 | peak VRAM MiB (sampled, whole route) | server resident MiB (before route) | median / mean GPU util % | route wall s |
|---|---|---|---|---|---|---|---|---|
| 1 / 8192 | 1 | 188.0 | 1.87 | 1.00x | 3388 | 3232 | 80 / 65.8 | 197.1 |
| 2 / 16384 | 2 | 154.7 | 2.27 | 1.22x | 3694 | 3538 | 85 / 76.3 | 163.9 |
| 4 / 32768 | 4 | 149.9 | 2.34 | 1.25x | 4310 | 4150 | 86 / 76.5 | 159.2 |

SMOKE-6 serial for reference: S7 168.9 s (same flags and width; this task's np1 took 188.0 s: +11% with no change, a measure of run-to-run drift).

**Equality (per request key `content_id` + `request_kind`, `raw_p_present`, 351 requests each; S6 routing table equal across all three runs):**
| Comparison | Same 351 keys | Exactly equal | Max abs diff | Mean abs diff | Diff > 1e-2 | Answers on the other side of 0.5 (description only) |
|---|---|---|---|---|---|---|
| np2 vs np1 | yes | **0 of 351** | 0.0636 | 0.00723 | 87 | 2 |
| np4 vs np1 | yes | **0 of 351** | 0.0894 | 0.00803 | 87 | 5 |
| control: SMOKE-6 serial vs this np1 | yes | **351 of 351** | 0 | 0 | 0 | 0 |

**Result against decisions 296 / S43 ("prove equal to serial"): NOT equal.** Serial is bit-reproducible across two runs (control 351/351), so the differences come from the slot count with concurrent requests, not from run noise. Why (batch composition in the concurrent decode, or the per-slot KV layout) is not established here: untested hypothesis; a width-1 client on an np2/np4 server was not run. Description only: `raw_p` values differ by up to 0.09, and 2 (np2) and 5 (np4) of 351 answers fall on the other side of 0.5; no threshold is claimed from this.

**What would make S7 faster (one run each, measurements):** serving more than one request at once helped modestly: 188.0 -> 154.7 s (1.22x) at np2 and 149.9 s (1.25x) at np4, the second doubling worth only 3% more; peak VRAM rose 3388 -> 3694 -> 4310 MiB (8151 available). The profile value that changes it is `vlm.backends.main.max_concurrency` (client width; 1 in the dev profile, so the smoke never used a second slot) together with the server's `-np`/`-c` (not a profile key: the run guide's server command). The GPU is already at median 80% utilization at np1, which fits a small gain. Because the answers are not equal to serial (above), raising the width is not free of effect on `raw_p`; it needs a PM/user decision before any profile value changes, and decision 296's "prove equal to serial" is not met at np2 or np4. Larger `-np` was not run; a gain beyond np4 is unmeasured.

## Teardown evidence (`final_teardown.txt`, 18:15:24)
PIDs started: 23760, 47448, 46916 (the pipeline's own S2 sampler), 4400, 43320, 1384, 41884, 32900, 41096, 14488, 8336, 47972: none alive. Port 8089: 0 listeners. `nvidia-smi` `0 MiB`, 0 % (baseline `0 MiB`), no compute app. `data/t-gpumeas-7/` (24.1 MB) and `data/t-gpumeas-7-pristine/` (23.4 MB) deleted; `.tmp/T-GPUMEAS-7/tmp` removed. **GB written:** data roots 47.5 MB at the peak (deleted), `runs/t-gpumeas-7-2026-12-05/` 2 MB, scratch 0.03 MB: about **0.05 GB**. `.secrets/` never touched; no tracked or Git write; no commit. Gate refusal recorded above, not bypassed.

## Completion report
- **Work completed:** (A) one `score` with a 0.5 s GPU sampler, S2 utilization and timing rows; (B) three `route` runs at `-np 1/2/4` with equality against `-np 1` and a control against SMOKE-6.
- **Result and evidence:** tables above; logs, CSV samples, JSON per-request values and analyses in `runs/t-gpumeas-7-2026-12-05/`; scripts in `.tmp/T-GPUMEAS-7/`.
- **Important changes and reasons:** none in tracked files. Procedure: scored with the collect profile (SMOKE-6 lesson); client width overridden in scratch profiles only (dev value 1).
- **Problems, risks and remaining work:** parallel S7 answers are not equal to serial (decision S43 not met at np2/np4); cause untested; one run each, with S2 and S7 drifting 11-30% between runs without a change.
- **Limits (decision 613):** single runs, no repeat; no `-np 8`; width-1-on-np2/4 control not run; `decide`, `review-export`, `apply` not run (outside scope).
- **Noticed, not done:** the brief and `docs/gpu-execution.md` describe concurrent requests, but the dev profile's client width is 1 (`configs/curation.dev.example.yaml:191`): the PM may want the doc or the profile reconciled.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Client concurrency | `vlm/settings.py:475`, `vlm/client.py:256-357`, `configs/curation.dev.example.yaml:191`, `show_feed.py` | raw | width = `max_concurrency` per backend, resolved 1 | source-verified, experiment |
| `-c` with `-np` | `runs/t-e2e-smoke-5-2026-11-28/server_help.txt:25, 463, 481`; server logs `n_ctx_slot = 8192, kv_unified = 'false'` for N = 1, 2, 4 | raw | `-c` is split per slot | documented, experiment |
| S2 feed structure and timing meaning | `gpu_pass/shard.py:231-309, 433, 462-470, 495-581`, `settings.py:274-377`, `worker.py:1`, `run.py:356` | raw | prefetcher decodes ahead, models run serially in one worker, `decode_wait_s` = consumer blocked | source-verified |
| Utilization and timings | `s2_analysis.txt`, pipeline `gpu_util` and `gpu_pass` timing parquet | raw | Table A | experiment |

### Configuration audit
No source, `configs/` or tracked edit; no operational value or literal added. Scratch profiles are SMOKE-6 copies (diff empty after rename) plus `g7-np{1,2,4}.yaml`, which change only `vlm.backends.main.max_concurrency` (a validated profile key, `profile/model.py:213`, integer min 1); server flags `-c`/`-np` are run-guide command values, not profile keys. Override and refusal tests: not applicable (no change).

## Handoff
- **Current status:** T-GPUMEAS-7 done and torn down on main. `score` exit 4 (S2 201.6 s), three `route` runs exit 0 (S7 188.0 / 154.7 / 149.9 s at np 1 / 2 / 4), 0 paid calls, VRAM `0 MiB` = baseline, no process left, port 8089 free, data roots deleted.
- **What was already done:** Table A: S2 GPU utilization median 17%, p10 0, p90 100, 61.5% of samples under 30%; the decode feed did not starve it (`decode_wait_s` 1.1 of 191.7 s); two CPU-provider ONNX heads take 35.3 s. Table B: 1.22x at np2, 1.25x at np4, peak VRAM 3388 -> 4310 MiB; answers not equal to serial (0 of 351 exactly equal, max diff 0.064 / 0.089, 2 / 5 side-of-0.5 flips); serial bit-reproducible (control).
- **What the next agent must do:** (PM) decide whether the non-equality blocks parallel S7 (decision S43) and whether to run the width-1-on-np>1 control and an np1 repeat for noise; reconcile the doc statement about concurrent requests with the dev width of 1.
- **What must not be repeated:** do not claim parallel S7 equals serial; do not read these single-run times as a benchmark or attribute S2/S7 changes across runs to a commit; do not score with a base profile and route with the collect profile.
