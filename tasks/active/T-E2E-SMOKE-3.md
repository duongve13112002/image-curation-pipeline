# T-E2E-SMOKE-3: end-to-end GPU smoke of main `b36934d` (dev machine, local VLM)

Brief: `.tmp/pm-briefs/e2e-smoke-b369.md` (PM). The worker fills the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` below.
R-001, R-031, R-040; decisions 85, 88, 296, 297. Earlier runs: `tasks/active/T-014-pilot.md` (first run), `tasks/active/T-014-rerun.md` (rerun numbers compared here).

## Brief header
- **Goal:** rerun the T-014 chain on main `b36934d` (score -> collect-artifact -> route -> decide -> review-export -> apply dry run) into a NEW data root; show the merged GPU pass (shared prepared buffer) and S7 live, plus resume; compare with the pilot rerun.
- **Done check:** every row run or `not_run` with a reason; VRAM back to baseline (quoted); no process left (PIDs); counts compared and every difference explained; GB written; scratch cleaned; `## Handoff`.
- **Scope:** scratch `.tmp/T-E2E-SMOKE-3/`, outputs `data/t-e2e-smoke-3/`, logs `runs/t-e2e-smoke-3-2026-11-17/`, this file. No source, `configs/` or Git write.
- **Run limit:** local VLM only, 0 paid calls, `route` cap 1200; one GPU job at a time, stop after `score`.
- **Trivial:** no.

## Configuration impact
None in tracked files. Scratch profiles only (table below); every value is copied from a committed config or the pilot rerun's PM-approved smoke overlay, except the two Q1 keys.

## Step 0 (2026-11-17; read-only so far: reads, profile copies, `curation.profile` checks, gate check, `nvidia-smi` read. No stage run, no GPU job, no data written)

**Profiles** (`.tmp/T-E2E-SMOKE-3/`, copies of `.tmp/T-014/*-rerun.yaml` and `pilot-collect-fit.yaml`; pilot files untouched)
| File | Extends | Use | Resolved hash (`curation.profile`) | File sha256 |
|---|---|---|---|---|
| `e2e3.yaml` | `configs/curation.dev.smoke.yaml` | `score` | `sha256:55fdcc64…0143` | `96fb1b55fdeaf2de6bdb48dfc326bba90edc482c2c753d2df3f0af69116ad5ac` |
| `e2e3-route.yaml` | `e2e3.yaml` | base | n/a | `5af54a852348da4ea212d746dcdca464ea4c66ed2478e5af1df143e736f9227d` |
| `e2e3-collect.yaml` | `e2e3-route.yaml` | route, decide, review-export, apply | `sha256:a6bead78…1ae3` (all four modes accepted) | `9d5a37744e4fa83d363f1c74496ccef7deb63c50e0fe6b55025c0c709c3fe08e` |
| `e2e3-collect-fit.yaml` | `e2e3-route.yaml` | `fit collect-artifact` | `sha256:1575c8a9…cd6c` | `2ed6f5c0fd5c73ad85c58f69c8fd771a0d39c829f5517494c94567c081443e1b` |

**Differences from the pilot rerun profiles**
| Key | Pilot rerun | Here | Source |
|---|---|---|---|
| `storage.data_root` | `data/t014-pilot/work` | `data/t-e2e-smoke-3/work` | brief (no resume from the pilot) |
| `apply.{output_root,quarantine_root,journal}` | `data/t014-pilot/…` | `data/t-e2e-smoke-3/…` | brief |
| `input.sources[*].info_root` | absent | `null` (refusal `missing_key` named it) | `configs/curation.dev.example.yaml:12` |
| `concepts.health` | overlay `0.4878…/1.0` | **overlay removed**: dev example `0.4878 / 0.90` applies | decision 245 (`curation.dev.example.yaml:80-89`); the 1.0 was a fitted value that is no longer committed |
| `router.candidate_p_min` | 0.00867972 (pending, uncommitted) | 0.008943302036629075 | committed `curation.dev.fitted.yaml:117` (routerv1-fit-4) |
| router calibrator file | fit-3 `f99c644d…` | fit-4 `data/t022b-cal/router_calibrator.json` `8064a39e1a15de5ee78dba2e10e75c04cf3f72f9fa20f08a57678cfbaff97592` (mtime 11:24:31 = `evidence/fit/routerv1-fit-4/` mtime; S6's identity check confirms) | committed fit-4 record |
| `decision.vlm_candidate_present_p_min` / `vlm_candidate_absent_p_max` | absent (new key) | **1.0 / 0.0 smoke only, pending Q1** (`decide` refused the `fit_from_gt` sentinels) | none in any config |
| `fit.vlm_precision_min.candidate` (collect-fit only) | absent | 0.99 (`fit` refused `ask_user`) | `curation.dev.fitted.yaml:47` |
| `gpu_pass.prepared_buffer_mb` | n/a | 4096, inherited (no overlay) | `curation.dev.example.yaml:56` |
Everything else unchanged (smoke-only overlay of the pilot: router present/absent extremes, `decision.vlm_*` 1.0/0.0, five filters off, LANCZOS, keyword verification, seeds 0, review values, `budget_calls {main 1200, cloud 0, cloud 0}`, loopback `base_urls`, model revision, `shard_size 200`, `min_side_px 1`). The S7 identity map `vlm_collect.json` is written again by row c in the new root.

**Gate:** `run_approval_gate.py check --run t-e2e-smoke-3 --profile .tmp/T-E2E-SMOKE-3/e2e3-collect.yaml` -> `REFUSED: no approval manifest t-e2e-smoke-3.json` (exit 1; known for scratch profiles; not bypassed). Profile hashes above stand in.
**Preflight read (now):** RTX 5070 Laptop `0 MiB, 8151 MiB`, no compute app; port 8089 no listener; model files gguf 1940825248 B, mmproj 672423616 B (sizes = T-014 record; SHA-256 recomputed at the go), `llama-server.exe` b12329 present; input `crawl-folder` 273 MB + `crawl-free` 1 file present (no rebuild); `data/t-e2e-smoke-3` does not exist; D: 154 GB free.

**Unknowns and risks**
| Risk | Path |
|---|---|
| Health 0.90 makes most folders healthy: many more S7 calls than the rerun's 76 (upper bound about 1003 routing rows, one per cluster) | cap 1200 bounds it; about 0.46 s/request: at most about 8 min |
| `prepared_buffer_mb` 4096 refused before load (host or VRAM budget) | refusal = record and stop (no edit) |
| Fresh root: S1-S5 recompute (about 3 min in the pilot) and the S7 answer store is empty (all calls new, no reuse as in the rerun) | expected |
| A source defect at any stage | stop, record exit code, traceback tail, repro |

**Questions (ranked; proposal in brackets)**
1. `decision.vlm_candidate_present_p_min` 1.0 and `vlm_candidate_absent_p_max` 0.0, smoke only, as the pilot's `vlm_present_p_min`/`vlm_absent_p_max` extremes (the VLM never decides alone; no tuned value). The alternative is stopping at `decide`. [Approve.]
2. Remove the health overlay so decision 245's 0.90 applies (the current main setting) instead of the pilot's 1.0. Folder-review counts and S7 calls will change; I explain the difference rather than reproducing the old 1.0. [Approve.]
3. The fit-4 calibrator and the committed `candidate_p_min` instead of the rerun's fit-3 pair. [Approve.]

**Rows** (env `.venv`, `PYTHONPATH=src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` `.tmp/T-E2E-SMOKE-3/tmp`; logs, PIDs and VRAM samples in `runs/t-e2e-smoke-3-2026-11-17/`; `--help` read before each command)
- b. `nvidia-smi` baseline; `python -B -m curation score --profile .tmp/T-E2E-SMOKE-3/e2e3.yaml --project-root . --run-id e2e3-score-1` with `vram_sampler.py`; **STOP and report**; then the resume probe (same command, every shard `resumed`).
- c. Copy the fit-4 calibrator (hash asserted) into `data/t-e2e-smoke-3/work/`; `python -B -m curation.fit collect-artifact --profile .tmp/T-E2E-SMOKE-3/e2e3-collect-fit.yaml --project-root . --run-id e2e3-collect-1 --name vlm_collect.json`; `check_local_only.py` must PASS.
- d/e. `llama-server` with the N171 flags of T-014 (port 8089, loopback), PID recorded; `route --run-id e2e3-route-1`; stop the server by PID; port free; VRAM at baseline.
- f. `decide --run-id e2e3-decide-1`; g. `review-export --run-id e2e3-review-1`; h. `python -m curation.apply run` without `--execute`, with listings hashed before and after.
- i. Compare with the rerun table (keep/review/duplicate/invalid, VLM calls, copy/quarantine), explain every difference, 10 sampled items with verdicts, GB written, teardown, scratch cleanup.

**Finish line:** PM go on Q1-Q3, then b (stop), then c to i.

## Steps
**Go (2026-11-17): PM approved Step 0, Q1-Q3 as proposed (Q1 values are smoke only, PM decision pending user review). Row b only.**
- b1. Baseline `runs/t-e2e-smoke-3-2026-11-17/baseline.txt`: `0 MiB`, no compute app. `score` launched (PID 29748, sampler PID 16964, `pids.txt`); waiting for exit.
- b2. `python -B -m curation score --profile .tmp/T-E2E-SMOKE-3/e2e3.yaml --project-root . --run-id e2e3-score-1` **exit 4** (`not_run` only, no failure; `score1.out.log`). Smoke, uncalibrated.

| Stage | Result | Rows (shards) | Elapsed | Pilot (T-014 row b) | Sampled peak VRAM (1 s samples, window by elapsed; not a measured peak) |
|---|---|---|---|---|---|
| S0/S1 decode | done | 2249 (7) | 10.2 s | 2249 (7), 9.0 s | 0 MiB (CPU) |
| S2 gpu_pass | done | 10098 (7) | 178.3 s | 10098 (7), 135.2 s | **2974 MiB**; `gpu_meta.json` per shard `peak_vram_mb` 2816 to 2818 |
| S3 concepts | done; keywords from text_file 34, folder_name 1 | 7977 (11) | 37.9 s | 7977 (11), 35.1 s | 1718 MiB (S3 to S5 window) |
| S4 center/pairs/clusters | done | 2976 (8) | 7.3 s | 2976 (8), 7.1 s | in the window above (CPU faiss) |
| S5 flags | done; min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94; `not_run` blur, compression, watermark, text_heavy, ai_detected, possible_dup (sentinels) | 1237 (2) | 1.0 s | identical | CPU |
| S5 dedup_rep | done | | | done | |
All row counts equal the pilot. The S2 time is +43 s (+32 percent), one run each, so this is not a benchmark and the cause was not analysed. The health change (Q2) does not show in `score`: it acts from S6 on.
- **Finding: the merged GPU pass's shared prepared buffer was NOT exercised.** `shard.py:303` calls `_shared_inputs` only when `len(self._groups) > 1`. `pack_groups` (`host.py:33`) packs the seven S2 models (`siglip2-so400m` 2.0, `sscd-disc-mixup` 0.5, `topiq-nr` 1.0, `freepik-nsfw` 1.0, `watermark-siglip2` 0.5, `nudenet-320n` 0, `ppocrv6-small-det` 0, from `curation.dev.example.yaml:33-45`; models from `gpu_meta.json` slots) = 5.0 GB, under `runtime.vram_budget_gb: 7`, so they form one group. `prepared_buffer_mb` 4096 was loaded but never checked. No log or meta line records buffer use. To exercise the path, a smoke budget below 5.0 GB (for example 3) would split the models into groups: a profile change for the PM to decide, not made.
- b3. Resume probe (same command and run id, `score2.out.log`): **exit 4; every stage `resumed`**, S0/S1 7 of 7 already committed, S2 0 written / 7 committed, S3 ran nothing, S4 and S5 resumed; elapsed 0.1 to 0.5 s; err log 0 error lines. (PowerShell returned an empty `ExitCode` for this launch; the exit 4 is from the log line.)
- b4. Teardown: `nvidia-smi --query-gpu=memory.used` -> `0 MiB` (baseline `0 MiB`), compute apps: none; PIDs 29748, 16964, 25412 not running (`tasklist`: "No tasks are running"). Written: `data/t-e2e-smoke-3/` 23 MB. 10 sampled items: deferred to row i (counts equal the pilot's items of T-014 row b).
**Go (2026-11-17): b5 and c, then stop before d.**
- b5-1. `e2e3-split.yaml` (extends `e2e3.yaml`; `storage.data_root: data/t-e2e-smoke-3b/work`, `runtime.vram_budget_gb: 3`, smoke only, PM decision pending user review), sha256 `6d1d422894608937e3dd95b020279b132a9bae3436d5bfa3d2ee404933920741`, resolved `sha256:1b1d11b0…c8a2` (score accepted); gate `REFUSED: no approval manifest t-e2e-smoke-3.json` (exit 1). Key path: `settings.py:327` reads `runtime.vram_budget_gb`; `worker.py:73` `pack_groups(settings.models(), budget)`; `ShardProcessor` gets the groups and `shard.py:303` builds the prepared buffer when `len(self._groups) > 1` (`shard.py:338-345` checks `prepared_buffer_mb`); `shard.py:310` refuses a shard peak above the budget (3072 MiB > row b's 2818). `groups_probe.py` (same `pack_groups` call, no model load): budget 7 -> **1 group** (5.0 GB); budget 3 -> **2 groups**: [siglip2-so400m 2.0, sscd 0.5] and [topiq-nr 1.0, freepik-nsfw 1.0, watermark-siglip2 0.5, ppocrv6-small-det 0, nudenet-320n 0].
- b5-2. Baseline `0 MiB`, no compute app; `score --run-id e2e3-score-split-1` PID 18552, sampler 7864. `s2_compare.py` (pure pyarrow) dry check, row b vs pilot S2: 7 shards, every column of the 4 tables `exact` including `stage_hash`, **RESULT EQUAL** (main's merged pass gives byte-equal S2 values to the pilot's commit on this input).
- b5-3. `score --run-id e2e3-score-split-1` **exit 4** (`not_run` only; `split1.out.log`); rows equal to row b at every stage (2249 / 10098 / 7977 / 2976 / 1237); S2 197.7 s; err log 0 error lines. **Sampled peak 1958 MiB** (row b 2974); `gpu_meta.json` `peak_vram_mb` per shard 606 to 1658 (row b 2816 to 2818): one group resident at a time.
- **Buffer path evidence:** no log, metadata or registry field records the prepared buffer (`gpu_meta.json` keys: code_version, device, images, peak_vram_mb, slots, statuses). Indirect evidence only: 2 groups from the same `pack_groups` call (`groups_probe.py`), which by `shard.py:303` takes `_shared_inputs`; the `prepared_buffer_mb` check (`shard.py:338-345`) did not refuse; the peak fell to one group's size. The value that would prove it is `needed` at `shard.py:338`: it is computed and then dropped (not logged, not in `_meta`).
- **S2 differential** (`s2_compare.py compare data/t-e2e-smoke-3/work data/t-e2e-smoke-3b/work`, `runs/…/s2_compare.out.txt`): 7 shards with the same ids; tables `copy_descriptor`, `embedding`, `index`, `scores`; every column `exact` (vectors and float scores bit-equal, `stage_hash` equal: the budget is not in the S2 hash); **RESULT EQUAL**. No column differs, so none needs a legitimate-difference label (timings live in the registry, not in the tables).
- **S2 per-shard times** (`s2_times.out.txt`; gaps between consecutive registry `created_at` commits of the single worker, the first shard's time not recorded; **lead only**: one run each, and the machine was loaded by another worker's tests): pilot `18.3 19.4 20.6 20.1 13.4 0.4` s; row b `24.4 26.9 24.9 23.4 16.8 0.7`; split `33.6 30.6 29.0 29.7 22.6 6.0`. The split's 1-image shard taking 6.0 s suggests the two groups are loaded again per shard (assumption; not traced).
- b5-4. Teardown: `0 MiB` (baseline `0 MiB`), no compute app; PIDs 18552, 7864 gone. `data/t-e2e-smoke-3b/` (23 MB, no links) **not deleted**: the shell guard refused `rm` outside `.tmp/`/`runs/` ("outside the shell-write allowlist"); left for the PM.
- c. `copy_cal_e2e3.py`: fit-4 `router_calibrator.json` 815 bytes, sha256 `8064a39e…7592` asserted on source and copy. `python -B -m curation.fit collect-artifact --profile .tmp/T-E2E-SMOKE-3/e2e3-collect-fit.yaml --project-root . --run-id e2e3-collect-1 --name vlm_collect.json` **exit 0**: "3 key(s); S7 keeps raw answers and gives no probability"; sha256 `19e313678aca8c3c3427ad0fcb074557ac01c7bfb537d3648562b96fa5d74ebb`; identity entries now carry `request_kind` (one per `vlm.stage.calibration_kinds`), the pilot's file had one entry without it. `check_local_only.py .tmp/T-E2E-SMOKE-3/e2e3-collect.yaml`: roles scorer, keyword_scorer, teacher, relation_labeler -> `main`; `base_urls ('http://127.0.0.1:8089/v1',)`; budget `{main 1200, cloud_claude 0, cloud_gemini 0}`: **PASS**. Stopped before row d.

**Go (2026-11-17): rows d to i on `data/t-e2e-smoke-3/`.** All results are smoke and uncalibrated (identity-map S7; Q1 values are smoke only, PM decision pending user review). Nothing here may enter thresholds, calibration or evidence.
- d1. Preflight: gate re-run `REFUSED: no approval manifest t-e2e-smoke-3.json` (exit 1); profile hashes unchanged (Step 0). SHA-256: gguf `79aa0b583c888976013002f66b9f617070d91cf8de6a09dc775983640ac59463`, mmproj `cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864`, `llama-server.exe` `384981a0f0ecaa464520604bc52dc37c5b78e039982468063ef3045eb5d713c1`: all equal the T-014 record. `--help` re-read: `-m`, `-mm/--mmproj`, `--host`, `--port`, `-ngl`, `-c`, `-np`, `-rea/--reasoning`, `--no-webui`, `-cram/--cache-ram` present. Baseline `0 MiB`, no compute app, port 8089 no listener.
- d2. Server with the T-014 N171 command (`-m models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf --mmproj models/qwen3.5-4b-gguf/mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`): **PID 22416**, `/health` 200 after 6 s, listener `127.0.0.1` only, 3232 MiB resident (pilot 3232).
- e. `python -B -m curation route --profile .tmp/T-E2E-SMOKE-3/e2e3-collect.yaml --project-root . --run-id e2e3-route-1` (PID 18568, sampler 26240) **exit 0**: S6 `done`, 7 shards, 1003 rows, bands **partial 80, uncertain 923**, warning `RELATIONS_ABSENT`, 0.9 s. S7 `done: 364 queued, 364 request(s) sent`, `CALIBRATION_MISSING x364`, 728 rows in 370 shards, 179.7 s (about 0.49 s per request, one slot). Request kinds: own 330, keyword 34, candidate 0. All `unadjudicated`. **Local calls 364 of the 1200 cap; 0 paid.** Sampled peak 3388 MiB (pilot 3388).
- e-stop. `Stop-Process -Id 22416`: alive False, children 0, listeners on 8089 **0**, sampler gone; `nvidia-smi` **`0 MiB`** (baseline `0 MiB`), compute apps none.
- f. `decide --run-id e2e3-decide-1` **exit 0**: S8 7 shards, 2130 rows; binding answered 364 / queued 364 / repeated 0; outcomes **keep 1003, duplicate 122, invalid 2**, `doubt:uncertain` 1003; S9 `done`, `exports/e2e3-decide-1/`. `report.json`: `REVIEW_BUDGET_EXCEEDED: 1`, `uncertain_fraction` 0.8900 (budget `decision.review_budget_fraction` 0.05). The console output does not print that warning (see Noticed).
- g. `review-export --run-id e2e3-review-1` **exit 0**: 3 batch files, **20 items** (= `review.monitor_sample_max` 20 of the dev example), 0 unresolved.
- h. `python -B -m curation.apply run --profile .tmp/T-E2E-SMOKE-3/e2e3-collect.yaml --project-root .` (no `--execute`) **exit 0**: plan `sha256:ac1d47900a0b423fddaff3a3dc19aae9ce6bf7acbca6aeb18704bc8bce67e3cf` (dry run); copy **1003**, quarantine **124**, move/delete/skip 0. Checks a, b, c passed; **d `not_run`** ("the caller passed no S8 settings and inputs", known T-013a limit). Listings (`hash_tree.py`) before and after **identical**: `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`, `gt` 2586 `3ed1f48a…` (same digests as the pilot). Only `apply-journal` was added.

**i. Comparison** (`compare_e2e3.py`, read only, `runs/…/compare_e2e3.out.txt`; key = 1124 `labels_gt` rows of `sc-f786b53b9e4a4cb3`, all found)
| | pilot first run | pilot rerun (`t014r-decide-1`) | this run (`e2e3-decide-1`) |
|---|---|---|---|
| keep | 11 | 0 | **1003** (all `uncertain`) |
| review | 992 | 1003 | **0** (20 monitoring items exported) |
| duplicate | 122 | 122 | 122 |
| invalid | 2 | 2 | 2 |
| removed reasons | NEAR_DUP 115, EXACT_DUP 7, ANIMATED 1, TRUNCATED 1 | identical | identical (0 remove flips vs the rerun) |
| S6 bands | partial 80, uncertain 923 | same | same |
| S6 `folder_review` rows | 921 | 921 | **639** |
| S7 requests | 76 (63 own, 8 cand, 5 kw) | 76 queued, 11 sent (65 reused) | **364 queued, 364 sent** (330 own, 34 kw) |
| raw_p_present (n, median, >0.5) | 76, 0.94, | 76, 69 of 76 > 0.5 | 364, 0.968, 313 |
| apply copy / quarantine | 1003 / 124 | not run | 1003 / 124 |
| key `keep` (661) | review 656, keep 5 | review 661 | **keep 661** |
| key `None` (463) | review 336, dup 121, keep 6 | review 342, dup 121 | keep 342, dup 121 |
| near-dup groups merged | 118 of 188 | 118 of 188 | 118 of 188 |
| tagged rows | 11 | 0 | 1003 (key tags: equal 636, subset 1, empty 121, **other 366**) |
**R-001: no key `keep` removed; forbidden hits 0; removed rows without a reason 0.**

**Every difference explained**
1. **review 1003 -> keep 1003 `uncertain`:** decision 291 (T-NOREVIEW), merged after the rerun. `decision.uncertain_action` (`configs/curation.example.yaml:655`) maps `uncertain_concept` and `folder_unhealthy` to `keep_flagged`, so doubt is kept with the `uncertain` flag and its reason codes, and `review-export` sends only `review.monitor_sample_max` (20) items (`docs/stages/S8-policy.md:27`). The rerun→new transitions are exactly `review→keep` 1003, `duplicate→duplicate` 122, `invalid→invalid` 2. The same rows are removed and kept, so apply copy/quarantine 1003/124 equals the pilot's (the pilot copied review rows too).
2. **Tags on 1003 rows:** per the same rule, an uncertain own concept keeps the folder's own tags (the user's label). 636 equal the key and 366 are "other". The "other" rows are (a) the flattened root images, whose one concept is the folder name `crawl-folder` (F1, T-014 risk 3; about 200 images), and (b) foreign images in mixed folders (merged or wrong-folder rows) that keep the host folder's tags. The rerun's "5 foreign keeps -> 0" no longer holds as a keep count. It now shows as kept, flagged `uncertain`, with folder tags: design behaviour (recall first, R-001), but a precision cost the monitoring sample must catch.
3. **S7 76 -> 364:** Q2 removed the 1.0 health overlay, so decision 245's `min_coherence 0.90` applies. Folder-review rows fall from 921 to 639, so 364 routing rows are no longer folder-review. The queue rule (`S7-vlm.md:41`: folder-review clusters are never sent; one call per cluster) gives one request per such row: 364 = 1003 − 639. The answer store of the new data root was empty, so all 364 were sent (the rerun reused 65).
4. **Bands unchanged** (partial 80, uncertain 923) although the calibrator (fit-4 vs fit-3) and `candidate_p_min` (0.00894 vs 0.00868) changed: under the smoke extremes `present_p_min 1.0` / `absent_p_max 0.0` no row can be `present` or `absent`, so bands move only between partial and uncertain. That split did not move on this input; not traced further.
5. **Candidate requests 0** (first run 8, rerun 0): as the rerun; not traced.
6. S1-S5 counts and S2 values are identical to the pilot (row b and the b5 differential).

**Ten sampled items** (`.tmp/T-E2E-SMOKE-3/sample_e2e3.png`; originals opened, thumbnails uniformly scaled; size sent to the VLM by the client rule `vlm.image_max_side: 1024`, uniform downscale: documented rule, not read back)
| # | Item (size) | Key | Pipeline record | Verdict |
|---|---|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…jpg` (1534x2048) woman in orange robe with a conical hat | keep, Nón quai thao + Áo giao lĩnh | keep `uncertain` `UNCERTAIN_CONCEPT`, both tags; S7 keyword 1 raw 1.00 | meets target |
| 2 | `Ao_nhat_binh_5day/9a5abfb9…jpg` (1536x1770) pink robe with fan | keep, Áo Nhật Bình | keep `uncertain`, tag Áo Nhật Bình; S7 own raw 0.90 (sent as about 889x1024 by the client rule) | meets target |
| 3 | `Bản_đồ_Việt_Nam_process/0452560c…jpg` (916x1024) framed map of Vietnam | keep | keep `uncertain`, tag Bản đồ Việt Nam; own raw 0.99 | meets target |
| 4 | `Bản_đồ_Việt_Nam_process/0b2640fc…jpg` (1024x1024) administrative map | keep | keep `uncertain`, same tag; own raw 0.99 | meets target |
| 5 | `004397d6…png` (922x619, root) pottery wheel; key None (copy), tag Làm gốm | | keep `uncertain` `FOLDER_UNHEALTHY`, tag `crawl-folder`; no S7 call | partial (kept, tag is the root folder name) |
| 6 | `012a25ed…jpg` (1307x3382, root) Landmark 81 tower | keep, Vincom Landmark 81 | keep `uncertain`, tag `crawl-folder`; no S7 call | partial (kept, which beats the rerun's review; tag meaningless) |
| 7 | `02d8e401…jpg` (1024x688, root) hands shaping a clay pot | keep, Làm gốm | keep `uncertain`, tag `crawl-folder` | partial |
| 8 | `02a6328e…jpg` (1080x1555) two people in red robes | None (copy) | `duplicate` `NEAR_DUP` (its near-dup twin of T-014 item 4 kept) | meets target |
| 9 | `Ao_nhat_binh_5day/96af27c1…jpg` (1280x853) yellow apricot blossom (key: a Hoa mai image placed in this folder) | None | keep `uncertain`, tag **Áo Nhật Bình**; S7 own raw **0.14** (the VLM is right) | **misses** (wrong tag kept: the uncalibrated answer cannot act; with a calibration `own absent` would keep no tag, `S8-policy.md:27`) |
| 10 | `t014_animated.gif` (320x240) | — | `invalid` `ANIMATED` | meets target |
6 meet, 3 partial, 1 miss.

**GB written:** `data/t-e2e-smoke-3/` 30 MB; `data/t-e2e-smoke-3b/` 23 MB (left for the PM); `runs/t-e2e-smoke-3-2026-11-17/` under 1 MB; scratch `.tmp/T-E2E-SMOKE-3/` 0.7 MB. Total about **0.05 GB**.
**Teardown (whole task):** PIDs 29748 (score), 16964 (sampler), 25412 (resume probe), 18552 (split score), 7864 (sampler), 22416 (llama-server), 18568 (route), 26240 (sampler): none alive (`tasklist`). Port 8089: no listener. `nvidia-smi --query-gpu=memory.used` -> `0 MiB`, baseline `0 MiB`; compute apps none. `.secrets/` never opened, listed or searched; no source, `configs/` or Git write (`git status --short`: `?? tasks/active/T-E2E-SMOKE-3.md` only).
**Scratch:** removed `tmp/` (empty), unused copies `compare_rerun.py`, `sample_rerun.py`, `pilot-rerun.yaml`. Kept (cited, 0.7 MB): the five profiles `e2e3*.yaml`, `check_local_only.py`, `copy_cal_e2e3.py`, `hash_tree.py`, `vram_sampler.py`, `groups_probe.py`, `s2_compare.py`, `compare_e2e3.py`, `sample_e2e3.png`.

## Completion report
- **Work completed:** rows b, b5, c, d, e, f, g, h, i on main `b36934d`; nothing failed; no source defect stopped a stage.
- **Result and evidence:** see the Steps above; logs in `runs/t-e2e-smoke-3-2026-11-17/` (`baseline.txt`, `pids.txt`, `score1/2`, `split1`, `collect`, `server`, `route`, `decide`, `review`, `apply` logs, `*.vram.txt`, `s2_compare.out.txt`, `s2_times.out.txt`, `listing.before/after.txt`, `compare_e2e3.out.txt`).
- **Problems, risks and remaining work:** under Noticed and `not_run`.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Which key sizes S2 groups | `src/curation/gpu_pass/settings.py:327`, `worker.py:73`, `host.py:33`, `shard.py:303,338-345,310` at `b36934d` | raw | `runtime.vram_budget_gb` -> `pack_groups`; buffer only for more than one group | source-verified |
| Why no review outcome | `docs/stages/S8-policy.md:27`, `configs/curation.example.yaml:598-599,653-655` | raw | decision 291 `keep_flagged`, monitoring sample | documented |
| Budget warning | `src/curation/decision/run.py:419-421`; `exports/e2e3-decide-1/report.json` | raw | warning set (1), recorded in the report | source-verified + experiment |
| S7 queue rule | `docs/stages/S7-vlm.md:41` (via T-014) | cited | folder-review never sent | documented |
| llama-server flags | `llama-server.exe --help` (b12329) | raw | all ten flags present | source-verified |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked file edit. Every operational value is a scratch-profile value (Step 0 table, plus b5's `runtime.vram_budget_gb: 3` and `storage.data_root` for the split): copied from committed configs (`info_root: null`, fitted dedup/filters/router values, `fit.vlm_precision_min.candidate`, `prepared_buffer_mb` inherited), the pilot rerun's PM-approved smoke overlay, or the new smoke-only values approved by the PM (`decision.vlm_candidate_present_p_min` 1.0, `vlm_candidate_absent_p_max` 0.0; `vram_budget_gb` 3), each commented "smoke only" in its file. Refusals met: the profile loader (`info_root` missing_key; the two candidate sentinels in decide; `fit.vlm_precision_min.candidate` `ask_user`), resolved by those values; the approval gate (scratch profile, known; not bypassed). Override and refusal tests are the repository's (no code). No retained literal added.

**`not_run`:** the negative case of the local-only gate; `apply` check d (command limit, T-013a); agent judging of the 20 monitoring items; `apply --execute` (out of scope); any calibrated S7 (needs `fit --vlm-calls`); deleting `data/t-e2e-smoke-3b/` (shell guard); investigation of the unlogged buffer and the per-shard model reload (PM follow-ups, told not to investigate); a kill-probe resume (no-op probe only, as the pilot).

**Noticed, not done** (one line each)
1. The `decide` console output omits `REVIEW_BUDGET_EXCEEDED` although `report.json` records 1 (`uncertain_fraction` 0.89 vs budget 0.05); the S8 renderer in `src/curation/cli/outcome.py` was not traced.
2. With `keep_flagged` and no VLM calibration, 366 kept rows carry tags the key does not list (root `crawl-folder` concept and foreign images with host-folder tags); item 9 shows the VLM saying no (0.14) while the tag stays.
3. The flattened root folder's concept is named after the source root (`crawl-folder`) and becomes a tag on about 200 kept images.
4. The prepared buffer is unlogged (`needed` at `shard.py:338` dropped), and the split run may reload models per shard (PM follow-ups).
5. `data/t-e2e-smoke-3b/` (23 MB) remains (shell guard).

## Handoff
- **Current status:** T-E2E-SMOKE-3 done and torn down on main `b36934d`. `score` exit 4 (`not_run` only) with the resume probe all `resumed`. Split-budget `score` gave 2 groups and S2 equal to row b (and both equal to the pilot). `collect-artifact` exit 0, local-only PASS, `route` exit 0 (364 local calls, 0 paid), `decide` exit 0 (keep 1003 `uncertain`, duplicate 122, invalid 2), `review-export` exit 0 (20 monitoring items), `apply` dry run exit 0 (copy 1003, quarantine 124, listings identical). R-001 holds. VRAM `0 MiB` = baseline, no process left.
- **What was already done:** everything in Steps; Q1-Q3 and b5 values approved by the PM (smoke only, PM decision pending user review); every count difference against the pilot rerun explained (decision 291, decision 245's health, fresh answer store).
- **What the next agent must do:** (PM) record the follow-ups (Noticed 1-5); delete `data/t-e2e-smoke-3b/`; decide whether a calibrated S7 (`fit --vlm-calls`) should come before judging the keep/tag precision; feed the 20 monitoring items to agent review if wanted.
- **What must not be repeated:** do not rerun `score` on `data/t-e2e-smoke-3/` expecting new numbers (resume is a no-op); do not read keep 1003 as verified keeps (all `uncertain`, identity-map S7); do not use the Q1 extremes, `vram_budget_gb: 3` or the identity map `vlm_collect.json` as fitted values; do not re-copy the calibrator (the script asserts the target is absent).
