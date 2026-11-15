# T-014: pilot on a simulated crawl of the whole gold set (dev GPU, local VLM)

Plan row 8, last part. Decisions 86 (pilot on a shuffled, augmented copy of the gold set, never the gold folders), 85 and 225 (dev-GPU job while the user is away, VRAM before and after), 89 (`vlm.image_max_side` 1024), 187 and 188 (local VLM smoke, no paid call here), 212 (test early). R-001, R-007, R-029, R-031, R-040. Earlier small-scale run of the same chain (60 files): `tasks/active/T-E2E-SMOKE.md` (Worker log, Root causes); its scratch scripts and profiles are still in `.tmp/T-E2E-SMOKE/` and may be copied.

## Brief header

- **Goal:** the whole chain `ground_truth build` (scenario `composed_crawl` over all 43 gold folders, `output.materialise: copies`) -> `score` -> `collect-artifact` (identity map) -> `route` with the local `llama-server` -> `decide` -> `review-export` -> `apply run` without `--execute`, on the dev machine, then a read-only comparison with the scenario's answer key.
- **Done check:** every mode ends with its documented exit code, or a stop is root-caused with file:line; the run record shows 0 paid calls and local calls within the cap approved at Step 0; the answer-key comparison reports, per key outcome, the pipeline outcome counts and every key `keep` the pipeline removed (R-001 requires none); 10 sampled items opened with a verdict each; the server stopped by recorded PID, port free, VRAM back to the baseline.
- **Scope:** scratch profiles and scripts under `.tmp/T-014/`; outputs under the canonical `data/t014-pilot/` and `runs/t014-*`; this task file.
- **Out of scope:** any paid call (a Haiku comparison is a separate task with its count reported to the user first); `apply --execute`; any source or tracked config edit; adopting any value into `configs/curation.dev.fitted.yaml`; fitting thresholds or calibrations from this run.
- **Status of results:** smoke on a dev profile, uncalibrated where overlay values are used: never thresholds, calibration or evidence.

## Configuration impact

None in tracked files: no source or tracked profile change. Scratch overlays under `.tmp/T-014/` may set smoke-only values for keys that are still sentinels (as T-E2E-SMOKE did); each such value is listed in Step 0 with its key, value and the reason, commented "smoke only" in the overlay, and approved by the PM before the run.

## Step 0

**Status (2026-11-16): read-only so far.** Done: reads, `--help`, `curation.profile` checks, scratch drafts in `.tmp/T-014/` (5 profiles, `finish_pilot.py`, copies of `kill_watch.py`, `vram_sampler.py`, `compare_key.py`). No stage, no GPU, no data written, no Git write. About 30 tool calls.

**Facts that change the T-E2E-SMOKE recipe** (source-verified this session)
- `configs/` moved on since the smoke: `curation.dev.fitted.yaml` is now sha256 `23f4c6e4…` (smoke: `ba505fcf…`), the dev example `0fabd078…` (was `4cddb688…`). **`router.candidate_p_min` is now fitted (0.008418984217515746)**: reused, no longer overlaid. The smoke profile `curation.dev.smoke.yaml` is unchanged (`1521be43…`).
- **Calibrator:** `data/e2e-smoke/work/router_calibrator.json` (sha256 `866d10d5…`, 08:38) is stale; `data/t022b-cal/router_calibrator.json` (sha256 `5b799616…`, 849 bytes, 13:59:54) has the timestamp of `evidence/fit/routerv1-fit-1/` (13:59), the fit that wrote the current `router.*` values: the likely current artifact (assumption; S6's identity check confirms or refuses). S6 reads `<data_root>/router_calibrator.json` (`router/artifact.py:32`, T-E2E-SMOKE).
- The five filters, `decision.vlm_*`, `router.present_p_min`, `absent_p_max`, `absent_proto_cos_max`, `vlm.image_resample`, `vlm.keyword_verification`, role seeds and `integrity.min_side_px` are still not in the generated block of the fitted file: they need the smoke overlay (below). No `smoke_only` purpose value exists (`purpose: smoke`, `model.py:328`).
- All four S7 roles (`scorer`, `keyword_scorer`, `teacher`, `relation_labeler`) use `backend: main` (`configs/curation.example.yaml:517,528,538,549`; the dev example does not override); `main` is `openai_compatible` on `base_urls`. No role selects a cloud backend.

**1. Unknowns and failure modes**
| Risk | How it shows | Path |
|---|---|---|
| Builder refuses with 43 folders (`min_items_per_class`: the mean folder has about 22 images; it is a fit-only guard, the smoke used 30 with 4-image folders) | exit 2 message | read the message; never edit source |
| `TransformSkip` leaves fewer than 188 copies | key row count below 1,124 | the key and `chain_step.near_duplicates.images_copied` are the truth; counts below are estimates |
| `free_style_mix` flattens about 9 folders (about 20 percent) into the root of `crawl-folder`: that root is ONE concept `crawl-folder` of the folder-mode source (F1, DESIGN, `S3-concept-scores.md:5`) | about 200 images with a junk concept; the key lists them with no expected tags | read as such in the comparison; not a defect claim |
| Wrong ranking for unrelated gold folders that merge (`merged_folders`, `wrong_folder`) | key `forbidden_outcomes` | the point of the pilot |
| S2/S3 time or VRAM larger than the smoke (1,125 images, 44 concepts; the smoke had 58 images, 6 concepts) | slow shard, VRAM check refusal | one job, shards, sampler; stop and report after `score` |
| `route` calls exceed expectations | `not_run: stopped` at the cap | resumable; a finding, not a defect |
| Stale calibrator identity | S6 refuses | PM question 2 |
| Server port or a GPU peer | connection refused / nvidia-smi shows a process | wait for the peer (S07), never kill |
| Windows shell guard rejects variable-built targets | block message | literal paths, Write tool for files |
| Disk | 936 gold files copied plus 188 copies plus a second copy for the finisher | about 2x the gold size under `data/t014-pilot/` (size of `dataset/real_dataset` read before the build) |

**2. Questions (ranked; each has a proposed answer; I proceed on it unless the PM says otherwise)**
1. **Smoke-only overlay values and the local call cap** (list in 3). Proposed: approve; `vlm.budget_calls.main: 1200`, `cloud_claude: 0`, `cloud_gemini: 0` (so no paid call is possible), plus a pre-run check script that loads the resolved profile and asserts every role's backend is `main` and every `base_urls` entry is loopback; the run does not start otherwise.
2. **Calibrator copy:** read-only copy of `data/t022b-cal/router_calibrator.json` into `data/t014-pilot/work/` (not the smoke copy). Proposed: yes; hash recorded; S6 refusal = stop and report.
3. **Free-style source = exactly one file** (the byte copy), as the brief says. A source with one file is a thin free-style check; the flattened folders inside `crawl-folder` already give the flat case at scale. Proposed: as the brief (1 file); no extra copies (they would be exact duplicates of crawl files and confound the duplicate count).
4. **`score` as one job** (`curate` has no stage or shard selector): `runtime.shard_size: 200` (resource value, not measured: 6 shards for `folder_src`, 1 for `free_src`), uncontrolled run, then STOP and report. Resume probe: a no-op rerun with the same profile and run id (expect every stage `resumed`, zero recomputed, as T-E2E-SMOKE c3), not a kill probe (the kill probe was proven in T-E2E-SMOKE c1/c2 and risks a half shard on 1,100 images). Proposed: yes; say so if you want the kill probe too.
5. **`vlm.budget_calls.main`:** proposed 1,200 (see 5). Local calls cost nothing; the cap bounds the wall time.

**3. Scratch profiles** (all under `.tmp/T-014/`; each accepted by `python -m curation.profile <file> --project-root . --mode <mode>` exit 0; resolved hashes from that command; file hashes below are prefixes, the full SHA-256 values are recomputed and recorded before the go)
| File | Extends | Used by | Resolved hash | File sha256 |
|---|---|---|---|---|
| `pilot-build.yaml` | `curation.dev.smoke.yaml` | `ground_truth build` | `sha256:fc543332…3f43` | `da9405fa…` |
| `pilot.yaml` | smoke | `score` | `sha256:a51293bb…0783` | `dfa3fbc1…` |
| `pilot-route.yaml` | `pilot.yaml` | base of the next two | n/a | `94fee924…` |
| `pilot-collect-fit.yaml` | `pilot-route.yaml` | `fit collect-artifact` only (fit mode) | `sha256:d7c172c2…15e2` | `42a5c8ae…` |
| `pilot-collect.yaml` | `pilot-route.yaml` | `route`, `decide`, `review-export`, `apply run` | `sha256:bead2e81…c41d` (accepted at route, decide and review-export) | `4ff77613…` |

`run_approval_gate.py check` refuses scratch profiles (known): run it once on `pilot-collect.yaml` to record the refusal, then the SHA-256 of every profile stands in; the gate is not bypassed or edited.

Values set (every row is a profile value, none a source literal):
| Key | Value | Class | Why |
|---|---|---|---|
| `ground_truth.gold_source.exclude` | `[]` | build | all 43 folders |
| `ground_truth.output.materialise` | `copies` | build | the pilot reads files; `manifests` is refused |
| `ground_truth.scenarios.composed_crawl` | enabled, `instances: 1`, `steps` all five, other keys = the example (`folders_per_merge 2`, `images_moved_fraction 0.1`, `parts 2`, `copies_fraction 0.2`, `copies_per_image 1`, transforms resize 0.5 / jpeg q70 / crop 0.9, `folders_fraction 0.2`); all other scenarios disabled | build | example values, not thresholds |
| `ground_truth.min_items_per_class` | 30 | **smoke only** (value of the fitted header; fit-only guard) | key is `design_required` in the example |
| `storage.data_root` | build `data/t014-pilot/gt`; run `data/t014-pilot/work` | path | inside the canonical root |
| `input.sources` | `folder_src` (`data/t014-pilot/crawl-folder`, folder, `concept_csv: auto`), `free_src` (`data/t014-pilot/crawl-free`, free_style) | path | |
| `runtime.shard_size` | 200 | resource, not measured | |
| `integrity.min_side_px` | 1 | **smoke only, uncalibrated** | no fit mode produces it; typed before the first `score` (T-E2E-SMOKE failure 2); the hard reason is off in effect |
| `concepts.health.*`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min`, `dedup.near_dup.*`, `filters.aspect/file_bytes/min_side`, `filters.nsfw.level_map`, `router.calibrator.*`, `router.candidate_p_min`, `router.keyword_present_p_min` | verbatim from the generated block of `curation.dev.fitted.yaml` | **fitted dev values reused** | provenance stays in that file |
| `dedup.possible_dup_band` | stays `fit_from_audit` | sentinel kept | `possible_dup` is `not_run` in `score` (exit 4 expected, as in the smoke) |
| `router.present_p_min` 1.0, `absent_p_max` 0.0, `absent_proto_cos_max` -1.0 | | **smoke only** | no auto-accept, no auto-reject: R-001; unfitted |
| `decision.vlm_present_p_min` 1.0, `vlm_absent_p_max` 0.0 | | **smoke only** | the VLM never decides alone; unfitted (needs a calibration this run does not have) |
| `filters.{blur,compression,text_heavy,ai_detected}` `enabled: false` with inert values; `filters.watermark` off, `0.97/0.98/0.99`; `filters.nsfw.nudenet_cuts` 1.0/1.0 | | **smoke only** | S8 requires a typed value even for a disabled filter (T-E2E-SMOKE Noticed 3); all five fits are `not_run` |
| `vlm.image_resample` | LANCZOS | **smoke only** | value of the T-022a scratch profiles; unfitted |
| `vlm.keyword_verification` | `per_keyword_calls`, `p_min: 1.0` | **smoke only** | unfitted (A16 not run) |
| `vlm.roles.scorer/keyword_scorer.sampling.seed` | 0 | **smoke only** | unfitted |
| `vlm.backends.main.base_urls` | `[http://127.0.0.1:8089/v1]` | deployment | the local server of this run |
| `vlm.backends.main.model.revision` | `e87f176479d0855a907a41277aca2f8ee7a09523` | artifact identity | repo sha of `unsloth/Qwen3.5-4B-GGUF` (T-022a download record, as T-E2E-SMOKE) |
| `vlm.budget_calls` | `main: 1200`, `cloud_claude: 0`, `cloud_gemini: 0` | **proposed** (Q1) | local cap; zero cloud budget |
| `vlm.stage.calibration_artifact` | `vlm_collect.json` (in `pilot-collect.yaml` only) | **smoke only** | identity map from `collect-artifact`; no probability exists, rows stay `unadjudicated`, `CALIBRATION_MISSING` expected |
| `review.batch_size` 8, `contact_sheet {grid [2,4], thumb_long_side 256}`, `cross_family_check_fraction` 0.0 | | **smoke only** | `fit_from_pilot` sentinels; export only, no agent judging |
| `apply.output_root`, `quarantine_root`, `journal` | `data/t014-pilot/apply-output`, `quarantine`, `apply-journal` | path | |

All "smoke only" values are extreme, direction-only (recall first), uncalibrated; the run record and the report say "uncalibrated: structural pass-through only". Because `present_p_min` is 1.0 almost every candidate stays `review`: expected (the smoke gave review 45 of 60). No `fit` mode runs; nothing is written to `configs/`.

**4. Plan and commands** (env: `.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`, `TEMP`/`TMP` under `.tmp/T-014/tmp`; logs, `pids.txt`, VRAM samples in `runs/t014-pilot-2026-11-16/`; data root `data/t014-pilot/`; run ids `t014-build-1`, `t014-score-1`, `t014-collect-1`, `t014-route-1`, `t014-decide-1`, `t014-review-1`; all flags read from `--help`)
| # | Command | GPU |
|---|---|---|
| a | `python -B -m curation.ground_truth build --profile .tmp/T-014/pilot-build.yaml --project-root . --run-id t014-build-1` then `python -B .tmp/T-014/finish_pilot.py data/t014-pilot/gt/ground_truth/<sc id>/<crawl dir> data/t014-pilot` (CPU, Pillow) | no |
| b | `python -B -m curation score --profile .tmp/T-014/pilot.yaml --project-root . --run-id t014-score-1` (S0/S1, S2, S3, S4, S5; sampler records VRAM every second) then **STOP, report** (rows per stage, peak VRAM, 10 sampled items); then the no-op rerun (resume probe) | S2, S3 yes; S4 CPU faiss |
| c | copy the calibrator (Q2), then `python -B -m curation.fit collect-artifact --profile .tmp/T-014/pilot-collect-fit.yaml --project-root . --run-id t014-collect-1 --name vlm_collect.json` | no |
| d | start `models/llama.cpp-b12329-win-cuda/llama-server.exe -m models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf --mmproj models/qwen3.5-4b-gguf/mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0` (N171 flags as in T-E2E-SMOKE; `--help` re-read before launch), started through `Start-Process -PassThru`, PID written to `runs/t014-pilot-2026-11-16/pids.txt` and `server.pid`; port 8089 free now (checked) and checked again before | about 3.4 GB |
| e | `python -B -m curation route --profile .tmp/T-014/pilot-collect.yaml --project-root . --run-id t014-route-1` (S6, S7 over HTTP); then stop the server by PID | via HTTP |
| f | `python -B -m curation decide --profile .tmp/T-014/pilot-collect.yaml --project-root . --run-id t014-decide-1` (S8, S9) | no |
| g | `python -B -m curation review-export --profile .tmp/T-014/pilot-collect.yaml --project-root . --run-id t014-review-1` | no |
| h | `python -B -m curation.apply run --profile .tmp/T-014/pilot-collect.yaml --project-root .` without `--execute`; listing hashes of `crawl-folder`, `crawl-free`, `gt` before and after | no |
| i | read-only comparison with the answer key (`compare_key.py`, adapted into `.tmp/T-014/`) and 10 sampled items | no |

**5. Expected numbers (estimates; the first four are arithmetic, the rest extrapolation from the 60-file smoke, none a benchmark)**
- **Files** (assumes no `TransformSkip`): gold 936 images in 43 folders (`.jpg/.jpeg/.png/.webp`; 438 `.json` and 43 `info.txt` are not images). The scenario crawl holds 936 + `count_of(0.2, 936)` = 188 copies = **1,124**; the finisher adds 2: `crawl-folder` **1,126**, `crawl-free` **1**; **1,127 listed**. Decode: 2 invalid (`animated` GIF, one undecodable file) and **1,125** features rows. S2: 1,125 embeddings. Decode shards **7** (6 + 1).
- **Concepts:** at most 43 folders after merges and splits (2 merged, 2 splits) and one root concept for the flattened images; the smoke had 6.
- **S7 queued pairs:** at most one per cluster (`vlm.max_calls_per_cluster: 1`; the queue is built from the S6 routing rows, `S7-vlm.md:41`), so at most about 1,120 (clusters after the merged near-duplicates). The smoke queued 14 of 57 clusters (25 percent): about **250** expected, range 100 to 1,120.
- **Local call cap:** `vlm.budget_calls.main: 1200` (above the upper bound, so it can only trip on a bug). Smoke: 14 requests in 8.0 s (about 0.57 s per request, one slot, N171 steady state 0.3 to 0.6 s): about **2.5 min** at 250 pairs, **about 11 min** worst case.
- **`score` GPU time:** the smoke took S2 25.3 s warm for 58 images and 72.9 s cold, S3 7.9 to 26.6 s: about 0.4 s per image. Extrapolated **about 8 to 20 min total** for 1,125 images (S2 dominant); an estimate, labelled so; peak VRAM expected near the smoke's sampled 2.5 to 2.7 GB, possibly more at `shard_size` 200.
- Manifest: 1,127 rows (`folder_src` 1,126, `free_src` 1); about 70 percent `review` (nothing auto-accepted), duplicates and the two hard reasons removed.

**6. Preflight after the go** (the PM tells the GPU peer first; I wait for "GPU free")
`python -m curation.profile .tmp/T-014/<file> --project-root . --mode <score|route|decide|review-export|fit>` shows no sentinel that mode reads; `nvidia-smi` baseline (memory and compute apps; read now: GPU 0 RTX 5070 Laptop, 0 of 8151 MiB, no compute app; port 8089 free); the local-only check script (Q1); one job at a time.

**7. Teardown (also on failure)** stop the server and every process I start by recorded PID only (sampler, score, watcher), confirm no child, port 8089 free, `nvidia-smi` back to the baseline (tolerance 64 MB, no process of mine on the GPU); a difference is a defect, reported. Scratch `.tmp/T-014/` is removed at handoff except the profiles and small cited reports; `data/t014-pilot/` and `runs/t014-*` stay (outputs).

**Step 0 finish line:** the PM's go (after the peer notice), then a to i in order, `score` first with a stop.

## Worker log

**Go (2026-11-16): rows a and b only** (PM answers 1 to 5 all as proposed: overlay approved, cap 1200 with cloud 0, calibrator copy, one free file, no-op resume probe). All results below: **uncalibrated, structural pass-through only; nothing enters thresholds, calibration or evidence.** Rows c to i not started.

**Preflight.** `dataset/real_dataset` 189 MB (936 images, 438 `.json` and 43 `info.txt` non-images); free disk on D: 122,089 MB before, 121,096 MB after; `data/t014-pilot/` 757 MB. GPU 0 baseline 0 of 8151 MiB, no compute app, port 8089 free. `run_approval_gate.py check --run t014-pilot --profile .tmp/T-014/pilot-collect.yaml`: `REFUSED: no approval manifest t014-pilot.json` (as known; not bypassed). Profile SHA-256 (full, recorded instead):
- `pilot-build.yaml` `da9405faaa6e6f208ba3b8d1dc9421213031287ecd1bdb3a0a8c1f34a55098a2`
- `pilot.yaml` `dfa3fbc14b3ae06a9679fcd2d453cf5e8c26595763caa5a26a55a2fd8d5077bc`
- `pilot-route.yaml` `94fee924df7e47c9d1ab169bd141a71c1107628c5e1d711ba8f99e068d309df4`
- `pilot-collect-fit.yaml` `42a5c8ae21e76b023d119efbfb49a128e409ff2405f6c66998ec713c187ed4ee`
- `pilot-collect.yaml` `4ff776134449517ba62f15283579a36fa3e3957f2f2046357595a91f7108ea0a`

**Row a: build and finisher.** `python -B -m curation.ground_truth build --profile .tmp/T-014/pilot-build.yaml --project-root . --run-id t014-build-1` exit 0: `gold_baseline` sc-d0bc086c… 1374 rows (936 images + 438 non-image `.json`), `composed_crawl` **sc-f786b53b9e4a4cb3, 1124 rows** (the estimate held: 936 + 188 copies). Crawl `data/t014-pilot/gt/ground_truth/sc-f786b53b9e4a4cb3/crawl-e34bed1bf7c54c06/` (1124 images, 34 other files); key tables `labels_gt`, `crawl_files` in `data/t014-pilot/gt/shards/*/ground_truth/` (labels_gt holds both scenarios: filter by `scenario_id`). Finisher `finish_pilot.py` exit 0: `crawl-folder` **1126 images** (+ `t014_broken_truncated.jpg` = a real JPEG cut at 40 percent, Pillow refuses it; + `t014_animated.gif`), `crawl-free` **1 file** (`free_dup_of_5d805308.jpg`, byte copy of `Ho_Chi_Minh_City_skyline/5d8053087d46ca047291.jpg`).

**Row b: `score`** `python -B -m curation score --profile .tmp/T-014/pilot.yaml --project-root . --run-id t014-score-1` (PIDs in `runs/t014-pilot-2026-11-16/pids.txt`: launcher 19080, interpreter 10704, GPU worker 17708, sampler 27372; logs `score1.out.log`, `score1.err.log`, `score1.vram.txt`). **Exit 4** (`not_run` only, no failure), as in the smoke. No `calibrator` copy yet (row c).
| Stage | Result | Rows committed | Shards | Elapsed (not a benchmark) |
|---|---|---|---|---|
| S0/S1 decode | done | 2249 (1127 files + 1122 features) | 7 (6 folder_src, 1 free_src) | 9.0 s |
| S2 gpu_pass | done | 10098 | 7 | 135.2 s |
| S3 concepts | done | 7977 | 11 | 35.1 s |
| S4 | center, pairs, clusters done | 2976 | 8 | 7.1 s |
| S5 flags | done; `min_side` 9, `aspect` 3, `file_bytes` 0, `nsfw` 6, `ai_metadata` 94; `not_run`: blur, compression, watermark, text_heavy, ai_detected (sentinels), `possible_dup` (sentinel) | 1237 | 2 | 1.0 s |
| S5 dedup_rep | done | 1125 | | |
Whole job about 3.1 min (the Step 0 estimate was 8 to 20 min: faster, extrapolation was conservative). **Sampled peak VRAM 2974 MiB** (1 s samples, not a measured peak); **after: 0 MiB, no compute app, PIDs gone, port 8089 free** (no server in this job). Decode statuses: ok 1125, `animated` 1, `truncated` 1 (as expected). S3: **35 concepts** (34 from `info.txt`, 1 from the folder name = the root of the flattened images, F1 DESIGN); 1118 clusters over 1125 occurrences.
**Resume probe (no-op rerun, same profile and run id, `score2.*.log`): exit 4; every stage `resumed`, 0 shards written, elapsed 0.1 to 0.3 s; VRAM 0 after.**
**Findings, not defects:** (1) estimate vs actual: features rows 1122 vs 1125 ok files: 7 byte-identical pairs share a `content_id` (1125 files, 1118 distinct ids): the free-style copy and **6 pairs inside the gold set itself** (for example `yem/7dbd7de4….png` and `Đấu_vật/a49a9b2b….png`, `Luc_quan_xuan_he/c0de7036….png`); the pipeline treats them as one content, the key does not mark them as duplicates. (2) the `ai_metadata` flag fires on any non-empty EXIF Software (`decode/features.py:237-238`, "presence only"): 94 of 1118 content ids, example PhotoScape; it is a `flag`, not a reject. (3) `check` of the profile earlier listed no sentinel the `score` mode reads (exit 0 each mode).

**Ten sampled items** (`.tmp/T-014/score_sample.png`: original beside the thumbnail S2 read; thumbnails are uniformly scaled copies, 256 px long side, never cropped; model input for S2/S3 is that thumbnail; the VLM has not run):
| # | Item | Scores / decode record | Verdict |
|---|---|---|---|
| 1 | `t014_broken_truncated.jpg` | status `truncated`, no features row; Pillow raises OSError | meets target |
| 2 | `t014_animated.gif` | status `animated`, 2 frames | meets target |
| 3 | `free_dup_of_5d805308.jpg` (free_src) | same `content_id` as the folder file, `n_occurrences` 2 | meets target |
| 4 | near-duplicate pair `dfe4f507….jpeg` / `02a6328e….jpg` (1080x1555) | edge `near`: pHash 2, SSCD 0.9968, one cluster | meets target |
| 5 | `edd2f293….png` 251x320 | `min_side` 251 below 256: `low_quality` flag, action flag | meets target |
| 6 | `Chợ_Bến_Thành/20eeb728….jpg` 1970x449 | aspect 4.39 above 3.0: flag only | meets target (a valid panorama, kept as a flag) |
| 7 | `yem/e876c0b4….jpg` | `nsfw_suggestive`, level `uncertain:medium`, action review (a person in a revealing top, borderline) | meets target (doubt goes to review, not reject) |
| 8 | `Chợ_Bến_Thành/b6405368….jpg` | `ai_metadata` flag, EXIF Software = PhotoScape | partial: the flag name says AI, the mark is any editor string; flag only |
| 9 | `yem/945657ee….jpg` 688x1024 | own concept rank 1 of 35, z 2.41, margin 0.005 | meets target |
| 10 | key wrong-folder `Non_la_ao_ba_ba/1e4b925e….jpg` (key: an Áo bà ba image) | its folder concept ranks 4; top concept is `Áo_bà_ba` (z 3.02) | meets target (the score finds the true folder, which is what the router needs) |

**Teardown (row b):** VRAM 0 MiB (baseline 0), no compute app, no process of mine alive (19080, 10704, 17708, 27372), port 8089 free, no `llama-server` started. Git: only this task file added (STATUS.md is the PM's).
## Rows c to i (go of 2026-11-16). Uncalibrated: structural pass-through only; nothing enters thresholds, calibration or evidence.

**c.** Calibrator: read-only byte copy `data/t022b-cal/router_calibrator.json` -> `data/t014-pilot/work/router_calibrator.json`, 849 bytes, **sha256 `5b799616ef002620f69b02e442ce53404a8139fd23da116806f01c3a5f4d416c`** (source unchanged; `.tmp/T-014/copy_cal.py`); S6 accepted its identity (no refusal). `python -B -m curation.fit collect-artifact --profile .tmp/T-014/pilot-collect-fit.yaml --project-root . --run-id t014-collect-1 --name vlm_collect.json`: exit 0, `vlm_collect.json` 2 keys, identity map (PM decision pending user review: identity map for this smoke, as in T-E2E-SMOKE).
**Local-only gate** (`check_local_only.py .tmp/T-014/pilot-collect.yaml`, loads the resolved profile in `route` mode): roles `scorer`, `keyword_scorer`, `teacher`, `relation_labeler` all `main`; `main.base_urls` `['http://127.0.0.1:8089/v1']`, provider `openai_compatible`; `budget_calls` `{main: 1200, cloud_claude: 0, cloud_gemini: 0}`: **PASS**. The negative case (a non-loopback URL or a cloud role) was not run: `not_run`.
**d. Server.** Flags re-read in `--help` (`-m`, `--mmproj`, `--host`, `--port`, `-ngl`, `-c`, `-np`, `--reasoning`, `--no-webui`, `--cache-ram` all present), command as Step 0 (N171), `TEMP`/`TMP` under `.tmp/T-014/tmp`; **PID 5096**, listening only on `127.0.0.1:8089`, `/health` ok about 2 s after launch, resident VRAM 3232 MiB (baseline 0). Logs `server.out.log`, `server.err.log`.
**e. `route`** (`t014-route-1`, PID 20200, sampler 12208) **exit 0**: S6 `done`, 7 shards, 1003 routing rows, bands **partial 80, uncertain 923**, warning `RELATIONS_ABSENT`; S7 `done: 76 queued, 76 request(s) sent`, 152 rows in 78 files, warning `CALIBRATION_MISSING x76` (expected: identity map), all `attempts_sent` 1, `status unadjudicated`, `scoring_mode score_first_token`, 34.7 s (about 0.46 s per request, one slot). **The 1200 cap did not trip: 76 of 1200 used; 0 paid calls** (all four roles on `main`, cloud budgets 0, loopback listener only). Request kinds: `own` 63, `candidate` 8, `keyword` 5. Sampled peak VRAM 3388 MiB (server plus S6, 1 s samples).
**Server stop:** `Stop-Process` on PID 5096 (child 8044 gone); `alive 5096` False; listeners on 8089 **0**; VRAM **0 MiB** (baseline), compute apps 0; no `llama-server` image running.
**f. `decide`** (`t014-decide-1`) **exit 0**: S8 7 shards, 2119 rows, outcomes **keep 11, review 992, duplicate 122, invalid 2** (1127), bindings answered 76 / queued 76 / repeated 0; S9 `done`; manifests `exports/t014-decide-1/{folder_src,free_src}/manifest.parquet` (1126 and 1 rows), `exports/latest.json`. Removed 126: `NEAR_DUP` 115, `EXACT_DUP` 7, `ANIMATED` 1, `TRUNCATED` 1 (every removed row has a reason code). Review reasons: `FOLDER_UNHEALTHY` 921, `UNCERTAIN_CONCEPT` 65, `NSFW` 6. Keep reasons: none 8, `KEYWORD_SUBSET` 3.
**g. `review-export`** (`t014-review-1`) **exit 0**: 124 batch files, 992 items sent, 0 unresolved (`data/t014-pilot/work/review/t014-review-1/`, 124 `.parquet` + 124 `.png`). No agent judging (out of scope).
**h. `apply run` without `--execute`: exit 0**, plan `sha256:7928ef22fa012c7cfa05a1bbc40c669cae03fe4a61c0ac32af244014942a2975` (`apply-7928ef22fa012c7c`, dry run): copy **1003**, quarantine **124**, move 0, delete 0, skip 0; checks a, b, c passed, **d `not_run`** ("the caller passed no S8 settings and inputs", the known T-013a limit). Listing hashes before and after **identical**: `crawl-folder` 1160 files `1fef30c1…8178`, `crawl-free` 1 `2eaae382…a40`, `gt` 2586 `3ed1f48a…b463`; `apply-output` and `quarantine` hold 0 files; only `apply-journal` (3 files) was added.

**i. Comparison with the answer key** (read only, `compare_key14.py`, output `runs/t014-pilot-2026-11-16/compare_key.out.txt`; key = `labels_gt` rows of `sc-f786b53b9e4a4cb3`, 1124 rows, all found in the manifest; the manifest's two extra rows are the finisher's GIF and broken JPEG; no precision claim, n is what it is)
- **Per key outcome -> pipeline outcome:** key `keep` (661): review 656, keep 5, removed **0**. Key outcome `None` (463: construction-only copies and foreign images, no expected outcome): review 336, duplicate 121, keep 6.
- **Key `keep` removed by the pipeline: none (R-001 holds on this run).** Forbidden-outcome hits: 0 (the key has 3 rows with forbidden `reject`/`no_match`).
- **Duplicate groups (key `near_dup_group`, 188 groups of more than one member):** 118 merged (exactly one member kept in each, none fully removed), **70 not merged** (both members kept, outcome review; the AND rule and cut of `dedup.near_dup`, as T-E2E-SMOKE root cause 2: crop copies shift the pHash; not analysed further). Duplicate outcomes 122: `NEAR_DUP` 115, `EXACT_DUP` 7; 3 of the 122 are in no key group.
- **Tags vs key `known_present_tags`:** 1113 rows empty, 6 equal, **5 other**. All 11 tagged rows are `keep`, and all 11 sit in two folders (`Ao_giao_linh_quai_thao`, `Khan_man_tron_ao_ngu_than_non_quai_thao`); which 5 folders are the healthy ones was not listed. **5 of the 11 keeps carry tags the key does not list** (key: the image comes from another gold folder: `Guốc mộc`, `Áo bà ba` x2, `Làm gốm`, a Biên phòng folder); 6 equal the key. Mixed-folder key rows (merged or wrong-folder): 899: review 795, duplicate 93, keep 11.
- **Byte-identical pairs** (7, shared `content_id`; in every pair one member is `duplicate` `EXACT_DUP` (removed) and the other `review` `FOLDER_UNHEALTHY`; the key does not mark them):
  1. `free_src:free_dup_of_5d805308.jpg` -> duplicate; `folder_src:Ho_Chi_Minh_City_skyline/5d8053087d46ca047291.jpg` -> review
  2. `folder_src:daf68e696f92dce4564d.jpg` (root, folder '') -> duplicate; `folder_src:4d92e08840d9d737502b.jpg` (root) -> review
  3. `folder_src:yem/7dbd7de47acb82b18902.png` -> review; `folder_src:Đấu_vật/a49a9b2b3e8b00a9fdc6.png` -> duplicate (two different gold folders)
  4. `folder_src:yem/86d752e67dfdcf0b3c2f.jpg` -> review; `folder_src:yem/e6893c6d5a56e98476e6.jpg` -> duplicate (same folder)
  5. `folder_src:774e9d5c726497936937.jpg` (root) -> review; `folder_src:848a6aaf25d08208c0f7.jpg` (root) -> duplicate
  6. `folder_src:7993062fb816bdf0c62f.png` (root) -> review; `folder_src:Luc_quan_xuan_he/c0de7036442fef05418c.png` -> duplicate (root vs a gold folder)
  7. `folder_src:Nhà_giàn_DK1_việt_nam_VnExpress/0b43af1d7e7e6b5ca691.jpg` -> review; `…/c8e93d15dc72633ebbe5.jpg` -> duplicate (same folder)

**VLM answers (S7, n 76, status `unadjudicated`; reading aid only, no calibration, no claim):** argmax letter D 67, A 9; `raw_p_present` min 0.05, median 0.94, max 0.999. Against the key's expected outcome: key `keep` rows 53 of 53 answered C or D; key-`None` rows 14 answered C/D and 9 A/B. The 4B Q2 model answers "clearly visible, main subject" for almost everything (unvalidated prompt `concept_visibility_abcd_v0`).
**Image sent to the VLM:** by the client's rule `vlm.image_max_side: 1024` (uniform downscale of the longest side, JPEG q90, data URI; the table has no size column and the bytes were not read back: documented rule, not measured), for example the 1536x1770 original of V1 goes as about 889x1024.
**Why only 76 queued (root cause, source-verified in docs):** `S7-vlm.md:41`: "`general_only` clusters, folder-review clusters and clusters with no concept are never sent"; 921 of 1003 routing rows are folder-review (`FOLDER_UNHEALTHY`): `folder_health` marks **5 of 35 folders healthy** (coherence min 0.027, median 0.887, max 1.0) under the fitted dev `concepts.health.min_coherence: 1.0`, so the Step 0 estimate (about 250 queued) was too high. A finding on the fitted dev value, not a code defect claim.
**S8 and the keeps:** all 11 keeps are band `partial`; S8 does not read `raw_p_present` (no hit in `src/curation/decision`), so the keeps rest on S6 keyword evidence (`keyword_present_p_min` 0.6349 fitted dev value; `S8-policy.md:20`), not on the uncalibrated VLM answers; the S6 source path was not traced further.

**Ten sampled items, post-route** (`.tmp/T-014/route_sample.png`; original opened, VLM answer or decision shown):
| # | Item | Pipeline record | Verdict |
|---|---|---|---|
| 1 | `Ao_nhat_binh_5day/9a5abfb9…jpg` 1536x1770 (a woman in a pink traditional dress with a fan) | VLM `own`: A 0.09, B 0.01, C 0.11, D 0.79, raw 0.90 | meets target |
| 2 | `Hầu_đồng/f8aa860f…jpg` 1600x901 (ritual scene, performer and audience) | VLM `own`: D 0.93 | meets target |
| 3 | `Hầu_đồng/223d3492…png` 250x173 (key: not keep; the picture shows a buffalo fight, an injected foreign image) | VLM `own` for Hầu đồng: A 0.35, D 0.57, raw 0.63 | **misses** (the model says the concept is clearly visible; it is not; outcome stays review) |
| 4 | `Hầu_đồng/4b7e5c4a…jpg` 1245x830 (performer in yellow robes with a horse prop; key `None` because it is a copy) | VLM `own`: D 0.97 | meets target |
| 5 | `Ao_giao_linh_quai_thao/d075fceb…jpg` 680x540 (key: a `Guốc mộc` image: wooden clogs) | S8 `keep`, tags `Nón quai thao`, `Áo giao lĩnh`; VLM `candidate` D 0.96 | **misses** (kept with tags that are not visible) |
| 6 | `…non_quai_thao/203a031c…png` 596x719 (key: an `Áo bà ba` portrait) | S8 `keep`, tags `Mấn tròn`, `Nón quai thao`, `Áo ngũ thân`; VLM `candidate` D 0.90 | **misses** (kept with wrong tags) |
| 7 | `…non_quai_thao/2d6ff002…jpg` 1036x1707 (woman in red with a conical hat) | S8 `keep`, three tags equal to the key | meets target |
| 8 | `yem/e6893c6d…jpg` 1024x688, exact copy of `yem/86d752e6…jpg` | `duplicate` `EXACT_DUP`, twin `review` | meets target |
| 9 | near-duplicate pair `004397d6…png` 922x619 and `…/4d682023…jpg` 1024x688 (same pottery photograph, 0.9 crop) | both `review`, not merged | partial (no loss, but the duplicate stays; the known crop case) |
| 10 | `012a25ed…jpg` 1307x3382 (Landmark 81 tower, key `keep`) | `review`, `FOLDER_UNHEALTHY`, never sent to the VLM | partial (not lost, but a clearly fine image waits for a person) |
Post-score items 1 to 10 (earlier section) stand: 9 meets target, 1 partial.

**Teardown (whole run):** server 5096, route 20200, samplers 27372 and 12208, score 19080, 10704, 17708: all gone; port 8089 free; VRAM **0 MiB** = baseline; compute apps 0; no `llama-server` running. Written under the canonical `data/t014-pilot/` (757 MB) and `runs/t014-pilot-2026-11-16/` only; `dataset/` and `.secrets/` never touched (`.secrets/` never opened, listed or searched); no Git write. Scratch `.tmp/T-014/`: removed `tmp/`, `kill_watch.py`, `compare_key.py` (smoke copy), `finish_crawl.py` (smoke copy), `schemas.py`, `peek_labels.py`, `exif_check.py`, `keep_why.py`, `inspect_score.py`; kept the five profiles (hashes unchanged, listed above), the cited scripts (`finish_pilot.py`, `check_local_only.py`, `copy_cal.py`, `hash_tree.py`, `vram_sampler.py`, `sample10.py`, `sample_route.py`, `inspect_gap.py`, `inspect_route.py`, `compare_key14.py`) and the two sheets (`score_sample.png`, `route_sample.png`), 2.3 MB. The `curation.profile` check of Step 0 was on the same profile bytes (hashes equal at the end).

**Configuration audit (summary; no tracked change).** No source, tracked config or `configs/curation.dev.fitted.yaml` edit: `git status` shows only this task file (and the PM's STATUS.md). Every operational value of the run is a scratch-profile value listed in Step 0 section 3 (paths, `shard_size 200`, local `base_urls`, model revision, `budget_calls`, sampling seeds, review and apply paths) or a fitted dev value copied verbatim; the smoke-only overlay values (`integrity.min_side_px`, `router.present_p_min`/`absent_p_max`/`absent_proto_cos_max`, `decision.vlm_*`, the five filters off, `vlm.image_resample`, `keyword_verification`, role seeds, review values, `ground_truth.min_items_per_class`) are each commented "smoke only" in the profile. Override tests and refusal tests of the schema are the repository's (this run adds no code); the refusals met were: the approval gate (scratch profile, known), and none from the profile loader. No retained literal in a changed path (nothing changed). Local-only: PASS, negative case `not_run`.

**`not_run`:** the kill-probe resume (PM decision: no); the negative case of the local-only gate; the `apply` check d (command limit); agent judging of the review batches; `apply --execute` (out of scope); any Haiku/cloud comparison (out of scope); S8/S6 source trace of why each of the 11 keeps passed; analysis of why 70 near-duplicate groups stayed unmerged beyond the AND rule.

**Noticed, not done** (one line each): (1) `concepts.health.min_coherence: 1.0` makes 30 of 35 folders unhealthy, so 921 of 1127 images go to review without a VLM call: check the fit that wrote it. (2) 5 of 11 keeps are wrong-folder images with the folder's tags (S6 keyword evidence at 0.6349 let them through); precision of tags needs the silver check. (3) 6 byte-identical pairs exist inside the gold set (`yem` and `Đấu_vật`, `Luc_quan_xuan_he` and others): a data-hygiene question for the user. (4) The `ai_metadata` flag fires on any EXIF Software. (5) `apply` check d `not_run` (T-013a). (6) The shell write guard resolves bare names against the persisted cwd (a `rm` of a bare name inside `.tmp/T-014` was blocked; absolute paths worked).

## Handoff
- **Current status:** T-014 rows a to i done and torn down: build, finisher, `score` (exit 4 `not_run` only), resume probe, calibrator copy, identity `collect-artifact`, local-only gate PASS, `route` exit 0 (76 local calls, 0 paid), `decide` exit 0, `review-export` exit 0, `apply` dry run exit 0 with identical listings, key comparison, 20 items opened (post-score 10, post-route 10). Smoke, uncalibrated; no refusal, no stop. Data in `data/t014-pilot/`, records in `runs/t014-pilot-2026-11-16/`.
- **What was already done:** everything above; the Step 0 plan; profiles hashed; GPU baseline 0 MiB before and after each GPU job; server stopped by PID.
- **What the next agent must do:** (PM) record the findings in `Noticed, not done`; decide whether to feed the 992-item review export (124 batches) to agent reviewers within quota, whether to look into the health cut and the wrong-tag keeps, and the gold duplicates question for the user. Nothing from this run may enter a fit, a threshold or `configs/curation.dev.fitted.yaml`.
- **What must not be repeated:** do not rebuild `data/t014-pilot/` (the build refuses an existing path; the key and crawl are the evidence); do not rerun `score` expecting different numbers (resume is a no-op); do not read the smoke counts (60 files) as the pilot's; do not use the identity map `vlm_collect.json` as a calibration; the bash guard needs absolute targets for `rm` inside `.tmp/`.
