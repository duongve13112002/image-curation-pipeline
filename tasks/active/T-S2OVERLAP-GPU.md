# T-S2OVERLAP-GPU: dev-GPU measurement of S2 with `gpu_pass.cpu_head_workers` 0 versus 2

Kind: run. R-IDs: R-030, R-031, R-040 (decisions 296, S43, 711, 717). Measurement only, no source change, 0 paid calls. GPU authorized by decision 717 for this measurement only. Step 0 approved by the PM brief (finish in one turn).

## Brief header
- **Goal:** one table (A vs B) with numbers and sources and one paragraph on the measured S2 speed-up; one run each, dev machine, smoke-only profile (never a server timing claim).
- **Done check:** table and equality result here; 0 paid calls; teardown (PIDs not alive, `nvidia-smi` at baseline, no compute app of mine); data roots `data/t-s2overlap-gpu*` deleted except small cited summaries; GB written; four handoff labels.
- **Scope:** `.tmp/T-S2OVERLAP-GPU/`, `runs/t-s2overlap-gpu-2026-12-05/`, `data/t-s2overlap-gpu*/`, this file. **Out of scope:** any source/config change, commit, S3-S8 analysis. **Step budget:** about 60 tool calls. **Run limit:** two `score` runs, one at a time. **Trivial:** no.

## Step 0
1. **Unknowns / failure modes:** a peer project on the shared GPU (wait, never kill); run-to-run drift of S2 (T-GPUMEAS-7: 154-210 s without a change), so one run each cannot separate a gain from drift (will say so); `score` has no S0-S2-only mode (the narrowest command; S3-S5 run too, not measured); the gate refuses scratch profiles (record, never bypass); byte-equality may be spoiled by run-specific content in shard files (first differing file will be reported, never averaged away).
2. **Questions (proposed answers taken):** (a) data-root difference between A and B? Yes, fresh roots `data/t-s2overlap-gpu-a|b/work`, the only other difference; (b) RSS without psutil (not installed, no installs)? A PowerShell sampler of the process tree's working set, by PID.
3. **Plan:** (1) preflight (baseline, verify_models, gate); (2) scratch profiles `s2o-{a,b}.yaml` = T-GPUMEAS-7 collect chain copy plus override `gpu_pass.cpu_head_workers` 0 / 2 and own data root; (3) run A, record; run B, record; (4) analyze (S2 wall, timing rows, utilization, VRAM/RSS, shard-file hashes, row counts); (5) teardown, cleanup. Finish line = Done check.

### Configuration impact
None: no source or `configs/` change. Scratch profiles only: the T-GPUMEAS-7 `g7*` chain copied (data root and `extends` renamed) plus per-run override files that change **only** `gpu_pass.cpu_head_workers` (named override, validated key, `profile/model.py`, integer >= 0) and `storage.data_root`. No literal added.

## Steps
- s1 preflight (21:34): baseline `0 MiB / 8151 MiB`, 0 %, no compute app, port 8089 free; `verify_models.py` PASS (7 models); gate `run_approval_gate.py check --run t-s2overlap-gpu --profile .tmp/T-S2OVERLAP-GPU/s2o-{a,b}.yaml` -> `REFUSED: no approval manifest t-s2overlap-gpu.json` exit 1 (known scratch-profile refusal, recorded, not bypassed). Profiles: `s2o.yaml`, `s2o-route.yaml`, `s2o-collect.yaml` = T-GPUMEAS-7 `g7*` copies (diff: data root, apply roots, `extends` only); `s2o-a.yaml` / `s2o-b.yaml` extend `s2o-collect.yaml` and set ONLY `gpu_pass.cpu_head_workers` 0 / 2 and `storage.data_root` `data/t-s2overlap-gpu-{a,b}/work` (resolved keys confirmed: decode_threads 4, prefetch 2, gpus (0,), shard_size 200 in both).
- s2 run A (`score`, `s2o-a.yaml`, run id `s2o-a`): `run_score.ps1 a`; smi sampler PID 50672, score PID 49596, RSS sampler PID 24804; **exit 4** (same `not_run` filters as T-GPUMEAS-7), wall 190.9 s, err log only progress bars. The script's `Stop-Process` left the smi sampler alive; stopped by PID afterwards (not alive).
- s3 run B (`s2o-b.yaml`, run id `s2o-b`), after a recheck (VRAM `0 MiB`, no compute app): smi sampler PID 27444, score PID 36280, RSS sampler PID 45312; **exit 4**, wall 181.1 s; smi sampler stopped by PID (not alive). The pipeline's own S2 sampler processes (PIDs 40792 in A, 45212 in B) are not alive.
- s4 analysis (read only): `analyze_s2.py` (T-GPUMEAS-7 copy), `compare_s2.py` (sha256 of every `shards/<input shard>/gpu_pass/<hash>/*` file, 35 per run), `stage_hash_ab.py`. Outputs in `runs/t-s2overlap-gpu-2026-12-05/`.
- s5 teardown: see the section below.

## Result table (one run each, RTX 5070 Laptop 8151 MiB, Windows 11, `score` on the T-GPUMEAS-7 input, GPU live, performance label; smoke-only profile: NOT a timing claim for the server; other machine load not recorded)
Override: only `gpu_pass.cpu_head_workers` (A = 0, the old serial order; B = 2) and the data root differ (`s2o-a.yaml` / `s2o-b.yaml`).
| Metric | A: `cpu_head_workers` 0 | B: `cpu_head_workers` 2 | Source |
|---|---|---|---|
| **S2 elapsed (stage report)** | **142.5 s** | **133.4 s** (-9.1 s, -6.4%, 1.07x) | `run{a,b}.out.log` line 7 |
| S2 window (pipeline sampler, first to last sample) | 135.3 s | 127.5 s (-5.8%) | `analysis_{a,b}.txt` |
| Sum of S2 shard `wall_s` (7 shards, 1122 images) | 132.7 s | 124.8 s (-6.0%) | timing rows `timings/s2o-*/gpu_pass` |
| Shard 1 / full shard / last shard wall | 41.6 / 18.5-20.4 / 12.3 s | 38.1 / 18.1-19.0 / 11.4 s | same |
| Time in the GPU models (sum `forward_s`: siglip2, topiq, freepik, sscd, watermark) | 86.8 s | 100.0 s | same |
| Time in the CPU heads (sum `forward_s`: nudenet 12.9 / 21.9, ppocr 10.0 / 14.2) | 22.9 s | 36.1 s (run beside the GPU models, thread time) | same |
| Per-model forward: topiq-nr / siglip2 | 20.3 / 41.2 s | 31.8 / 44.1 s | same |
| `decode_s` (thread-summed) / `decode_wait_s` | 41.8 / 0.6 s | 54.9 / 0.8 s | same |
| GPU utilization, external `nvidia-smi -lms 500`, S2 window (n) | 238 samples | 221 samples | `run{a,b}.smi.csv` |
| median / p10 / p90 / mean | 53 / 0 / 100 / 53.2 % | 71 / 2 / 100 / 60.1 % | `analysis_{a,b}.txt` |
| share <30% / share = 0% / share >=90% | 35.3 / 25.6 / 37.4 % | 35.3 / 9.0 / 42.5 % | same |
| Pipeline sampler (n of 266 / 250; nulls 26 / 27): median / share <30% | 49 / 37.5 % | 68 / 36.3 % | same |
| Peak VRAM (whole run, sampled) | 2974 MiB | 2974 MiB | smi csv |
| Peak RSS (process tree working set, 1 s samples) | 3377 MiB | 3426 MiB | `run{a,b}.rss.csv` |
| Rows: S0/S1 2249, S2 10098, S3 6422, S4 2976, S5 1237 | equal | equal | `run{a,b}.out.log` |
| Whole `score` wall | 190.9 s | 181.1 s | `pids.txt` |

**Equality (decisions 296 / S43): EQUAL.** All 35 S2 shard output files (per input shard: `copy_descriptor.parquet`, `embedding.parquet`, `gpu_meta.json`, `index.parquet`, `scores.parquet`) have identical SHA-256 in A and B; `scores.parquet` total rows 6732 in both (and S2 rows 10098 in both logs). Hash list: `runs/t-s2overlap-gpu-2026-12-05/s2_hashes_ab.txt`, summary `equality.txt`. No differing file. Note: the `<stage-hash>` directory names under `gpu_pass/` differ between A and B in all 7 shards, but so do the names of the upstream S1 `decode` directories (which do not read `cpu_head_workers`), and the S2 stage hash itself (`stage_hash_ab.py`) is identical for both profiles (`sha256:b979b9d6…7c9d`). So the name difference is inherited from upstream (most likely the data root; not isolated, no third run), not from the new key; contents are byte-equal.

**Speed-up paragraph.** In one run each on the dev machine, S2 took 142.5 s with `cpu_head_workers` 0 and 133.4 s with 2: 9.1 s (6.4%, 1.07x) shorter, and every S2 output file is byte-equal. That is far below the 23-35 s that the two CPU heads cost when run serially (22.9 s of thread time in A, 35.3 s in T-GPUMEAS-7), and the GPU-model time grew when the heads ran beside it (sum of GPU-model `forward_s` 86.8 -> 100.0 s, topiq-nr alone 20.3 -> 31.8 s) while the thread-summed decode time also grew (41.8 -> 54.9 s): the heads, the decode feed and the ORT threads compete for the same CPU cores (hypothesis, not tested here: no core count or per-thread CPU was measured). GPU utilization in the S2 window rose (median 53 -> 71%, share of samples at exactly 0% 25.6 -> 9.0%), but the share under 30% did not change (35.3% both), so a third of the window is still not GPU-bound (the first two tenths of the window, warm-up and model load, sit near 0% in both). **This single pair cannot attribute the 6.4% to the change:** the same S2 took 191.7 s (T-GPUMEAS-7, serial code) and 154.2 s (SMOKE-6) with no change, and A here (serial order) took 142.5 s, i.e. run-to-run drift (up to about 30%) is larger than the measured difference. Decision 711 applies: this is a measurement of one pair, labelled smoke-only on the dev machine; it neither proves nor excludes a gain; a repeat (A, B, A, B) would be needed to size it, not run here.

## Teardown evidence (21:42)
PIDs started: 50672, 49596, 24804 (A), 27444, 36280, 45312 (B), pipeline S2 samplers 40792 and 45212: none alive. Port 8089: 0 listeners (no server started). `nvidia-smi`: `0 MiB`, 0 % (baseline `0 MiB`), 0 compute apps. `data/t-s2overlap-gpu-a` and `-b` (23.4 MB each) deleted by `cleanup.py`; `.tmp/T-S2OVERLAP-GPU/tmp` removed; kept: `runs/t-s2overlap-gpu-2026-12-05/` (about 1 MB: logs, CSV samples, hash list, analyses) and the scripts in `.tmp/T-S2OVERLAP-GPU/`. **GB written:** 46.8 MB of data roots (deleted) + about 1 MB runs: about **0.05 GB**. 0 paid calls (no VLM, no network, no downloads). `.secrets/` never touched; no tracked file or Git write; no commit. The gate refusal was recorded, not bypassed.

## Completion report
- **Work completed:** two `score` runs on fresh data roots, differing only in `gpu_pass.cpu_head_workers` 0 vs 2; S2 timing, utilization, VRAM/RSS, 35-file byte comparison.
- **Result and evidence:** table above; equality EQUAL; S2 142.5 -> 133.4 s (1.07x, within drift).
- **Important changes and reasons:** none in tracked files; scratch profiles and scripts in `.tmp/T-S2OVERLAP-GPU/`.
- **Problems, risks and remaining work:** one pair only; drift larger than the difference; CPU contention hypothesis untested; the run script's `Stop-Process` on the nvidia-smi sampler did not end it (stopped by PID by hand: not a project issue).
- **Limits (decision 613):** no repeat, no core-count/CPU-time measurement, `cpu_head_workers` values other than 0 and 2 not run, `intra_op_threads` not varied; S3-S5 ran but are not measured here; the example profile ships 2, so B equals the shipped default.
- **Noticed, not done:** none beyond the above.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Overlap design, key meaning, hash exclusion | `tasks/active/T-S2OVERLAP.md` (incl. reviews), `docs/stages/S2-gpu-pass.md` | raw | `cpu_head_workers` 0 = serial order; not in `hash_view` | source-verified (prior task) |
| Baseline S2 numbers and sampler | `tasks/active/T-GPUMEAS-7.md`, `runs/t-gpumeas-7-2026-12-05/` | raw | S2 191.7 s, heads 35.3 s, median util 17% | experiment (prior run) |
| This measurement | `runs/t-s2overlap-gpu-2026-12-05/*` | raw | table above | experiment |
| S2 stage hash equal for A and B | `gpu_pass/stagehash.py:62`, `stage_hash_ab.py` output | raw | equal `sha256:b979b9d6…` | source-verified, experiment |

### Configuration audit
No source, `configs/` or tracked edit; no operational value or literal added. Scratch profiles override only `gpu_pass.cpu_head_workers` (validated integer >= 0, `profile/model.py`; override and refusal tests exist from T-S2OVERLAP: `test_gpu_settings` OVERRIDES 0 and 5, REFUSALS -1 / True / 1.5 / "auto" / missing) and `storage.data_root`. Not applicable otherwise (run task).

## Handoff
- **Current status:** T-S2OVERLAP-GPU done and torn down: two `score` runs exit 4 (known `not_run` filters), S2 elapsed 142.5 s (A, 0) vs 133.4 s (B, 2), 35 of 35 S2 files byte-equal, 0 paid calls, VRAM `0 MiB` = baseline, no process left, data roots deleted.
- **What was already done:** table and equality above; GPU median util 53 -> 71%; GPU-model time and decode time grew with the overlap (CPU contention hypothesis).
- **What the next agent must do:** (PM) decide whether to repeat the pair (A, B, A, B) to size the effect against drift, and whether to test CPU contention (`models.<id>.onnx.intra_op_threads`, `gpu_pass.decode_threads`) before any claim; record the equality result (decisions 296 / S43 met for this pair).
- **What must not be repeated:** do not read 6.4% as a measured speed-up of the change (drift 20-30% between unchanged runs); do not state a server timing from this smoke profile; do not use `Stop-Process` in the run script without checking the sampler PID is gone.
