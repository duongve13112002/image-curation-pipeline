# T-E2E-SMOKE-7: end-to-end dev-GPU smoke of main `ad353848` vs T-E2E-SMOKE-6

Kind: run. R-IDs: R-040, R-030, R-031 (decisions 693, 705, 712). Main `ad3538488292257fe1c396dfa954c09220b72cad` at start (SMOKE-6 ran on `5fc7d89f`; since then S2 overlap/spool, S3 resume custody, aigc_materialize supervision and the Clipstral verifier changed). Procedure: `tasks/active/T-E2E-SMOKE-6.md`. **Step 0 approved by the PM brief under decisions 693 and 705 (user away; same procedure as SMOKE-6): continue.** 0 paid calls.

## Task brief
- **Task name:** T-E2E-SMOKE-7. **Role:** run agent. **Model:** Sonnet 5.5 (Claude Code).
- **Expected output:** per-stage wall time and peak VRAM vs SMOKE-6; S0-S7 equality table (`summary_route.py` diff); mode checks as in SMOKE-6; 0 paid calls; teardown evidence. **Scope:** `.tmp/T-E2E-SMOKE-7/`, `runs/t-e2e-smoke-7-2026-12-06/`, `data/t-e2e-smoke-7/`, this file. No source/test/tracked-config edit, no commit.
- **Ignored evidence paths:** `runs/t-e2e-smoke-7-2026-12-06/*`, `.tmp/T-E2E-SMOKE-7/*`, `data/t-e2e-smoke-7/`.
- Main embedding model stays the profile's (no Clipstral switch: S44).

### Research required before code
None (no code). Read: `tasks/active/T-E2E-SMOKE-6.md`, `.agents/skills/gpu-live-run/SKILL.md`, footer, SMOKE-6 scripts (`.tmp/T-E2E-SMOKE-6/`, present).

### Step 0 (unknowns, plan, finish line)
- **Unknowns:** (1) SMOKE-6 found `route` refused by the F-062 flags-hash freshness check when `score` ran under `e6.yaml` and `route` under `e6-collect.yaml`; its handoff said the next smoke should score with the collect profile directly. The brief says "same commands". Plan: run the SMOKE-6 command `score --profile e7.yaml` as job 1 (comparable S0-S5 times), then, before starting the server, one `score --profile e7-collect.yaml` (CPU-only resume plus S5 flags rerun) so `route` is not refused; recorded as "PM decision pending user review" (conservative, reversible, scratch data root only). (2) None blocking.
- **Plan:** s1 setup + Step 0 checks (mode checks, gate, verify_models, local-only); s2 baseline + gate + job 1 `score` (sample outputs, per-item verdicts) + probe; s3 `collect-artifact` + calibrator copy; s4 collect-profile `score`, gate, server + `route` (job 2); s5 compare via `summary_route.py` diff, tables, teardown.
- **Finish line:** the sections below filled with measured numbers and log paths; every difference from SMOKE-6 listed with stage and rows; VRAM back to 0 MiB baseline, no PID alive, port 8089 free.

### Configuration impact
None: no source or config change. Scratch profiles `e7*.yaml` are SMOKE-6 copies written by `.tmp/T-E2E-SMOKE-7/make_e7.py`; non-comment lines identical to SMOKE-6 after renaming (`smoke-6`->`smoke-7`, `e6`->`e7`), checked with `diff` for all four. Only `storage.data_root`, `apply.{output_root,quarantine_root,journal}` and `extends` differ in value.

## Step 0 facts (read only)
**Profiles** (`.tmp/T-E2E-SMOKE-7/`, written by `make_e7.py`): `e7.yaml` sha256 `123e25c252992aeae41fa595440b97647c582050d90b602ec932d102f0de73b9`, `e7-route.yaml` `1d329c026fbe1d28210291682dc869d67989c00ae38d50afb50697f0bd1f7943`, `e7-collect.yaml` `bc007be7aa3861357da33fd4e956aa190bdc5cf92834c47a9dad9c52d3208f88`, `e7-collect-fit.yaml` `87cabd00d53778babf9a231ba4fe7468e092c9ae66949fbd7560342bf5140a77` (hashes differ from SMOKE-6 only through the header comment lines and renamed paths).
**Mode checks** (`modecheck.py`, logs `runs/t-e2e-smoke-7-2026-12-06/mode_*.txt`): `score` 0, `route` 0, `review-export` 0, `apply` 0, `fit` 0; **`decide` 1 (refused, as SMOKE-5/6)**: `configs/curation.example.yaml:648: vlm.stage.calibration_sha256: sentinel 'fit_from_gt' is read by S8 in mode 'decide'` (line 647 -> 648; same key, same reason). `decide`, `review-export`, `apply` stay `not_run`.
**Gate** (printed verbatim before every job, exit 1 each time; not bypassed; decision 705 smoke, no manifest): `REFUSED: no approval manifest t-e2e-smoke-7.json: record it after the user approved the profile`.
**Resolved keys** (`show_keys.py`): `review.run = {workers 2, read_ahead_batches 1}`, `router.reference` absent, `storage.data_root = data/t-e2e-smoke-7/work`.
**Preflight:** `verify_models.py e7.yaml` exit 0 **RESULT PASS**; `check_local_only.py e7-collect.yaml` PASS (budgets `{main 1200, cloud_claude 0, cloud_gemini 0}`, `http://127.0.0.1:8089/v1`); `server_preflight.py`: gguf 1940825248 B `79aa0b58`, mmproj 672423616 B `cd88edcf`, `llama-server.exe` 9728 B `384981a0` (equal to SMOKE-6). `scripts/gpu_preflight.py` does not exist: `nvidia-smi` before/after files recorded instead.
**Baseline** 07:04:16 (`baseline.txt`): `0 MiB, 8151 MiB`, no compute app, port 8089 0 listeners. HEAD `ad3538488292257fe1c396dfa954c09220b72cad` (28 commits after `5fc7d89f`); `git status`: only this new file.

## Steps
- s1. **Job 1 `score`** (`run_score.ps1 e7-score-1 score1`, gate printed first, `nvidia-smi` clean): PID **46332**, sampler **18952**, 07:04:23, wall **155.9 s** (exit field blank again: handle not cached; exit from the log's last line): **`curate score: exit 4`** (`not_run` filters only: blur, compression, watermark, text_heavy, ai_detected, possible_dup). Err log 8 lines (progress bars, a `torch.jit.load` FutureWarning, 2 transformers config notes), 0 error/traceback. Peak **2974 MiB**. Counts: S0/S1 2249 rows (14 files, 7 shards); S2 10098 (28, 7); S3 6422 (18, 11), keywords text_file 34; S4 2976 (10, 8); S5 1237 (2, 2), min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94. Teardown: VRAM `0 MiB`, no compute app (`after_score1.txt`), PIDs not alive.
- s2. **Job 1 sample** (`sample_score.py`, `sample_score.txt`; read from the committed S0-S5 tables, thumbnails not re-opened; verdicts below). Then probe `score2` (PID 31692, sampler 28796, 07:07:53): exit 4, every stage `resumed`, wall **2.9 s**, err 0 lines, VRAM 0 MiB before and after.
- s3. `copy_cal_e7.py`: `router_calibrator.json` 815 B sha256 `8064a39e…7592` asserted. `fit collect-artifact --profile e7-collect-fit.yaml --run-id e7-collect-1 --name vlm_collect.json` (after `--help`): exit 0 ("3 key(s)"). **`vlm_collect.json` is byte-equal to SMOKE-6's**: 1445 B `a0ad48aeb9f3bbd232af47f15188b302107d3ce983af292f23a1886d966f0f63` (`cmp` equal). `check_local_only.py` PASS.
- s4. **Deviation, PM decision pending user review (conservative, reversible, scratch data root only, no profile edit):** `flags_hash_diag.py` still gives different flags hashes (`e7.yaml` `baf6420a1…` vs `e7-collect.yaml` `ae2f138af…`, identical to SMOKE-6), so `route` under the collect profile would hit the F-062 refusal (SMOKE-6 attempt 1: `RouterInputError`, server started for nothing). As SMOKE-6's handoff advised, I ran one `score` under the collect profile before starting the server (`run_score_collect.ps1 e7-score-2 score3`, PID 13400, sampler 53412, 07:08:29, wall **3.8 s**): exit 4; S0/S1, S2, S3, S4 `resumed`; S5 `flags` and `dedup_rep` re-ran with the same counts (min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94). The refusal itself was **not re-run** in SMOKE-7 (saves one server start); `route` therefore had one attempt. Difference vs SMOKE-6: no refused attempt 1 (procedure, not output).
- s5. **Job 2 `route`** (`run_route.ps1`, gate printed first, `before_route.txt` 0 MiB, port 0): server **PID 27840** 07:08:41, `/health` 200 after 8 s (SMOKE-6 3 s), loopback only, resident **3232 MiB**; route **PID 24364**, sampler **9604**, 07:08:50: **exit 0, wall 158.8 s**; S6 `done` 7 shards, 1003 rows, **general_only 176, partial 85, uncertain 742**, `RELATIONS_ABSENT`, 2.9 s; S7 `done: 351 queued, 351 request(s) sent`, 702 rows in 28 files of 29 shards, 151.8 s; err log 0 lines. **Local calls 351 of cap 1200; 0 paid.** Sampled peak **3388 MiB**. Server stopped by PID in `finally`: alive False, listeners 0, VRAM `0 MiB` (`after_route.txt` 07:11:38).
- s6. `decide`, `review-export`, `apply`: **`not_run`** (`decide` refuses a collect-mode profile: `configs/curation.example.yaml:648`).

## Job 1 sample: per-item verdicts (`sample_score.txt`; stage outputs of `score`, no VLM yet)
| Item | Decode / S2 / S3 / S4 / S5 | Verdict |
|---|---|---|
| `Ao_giao_linh_quai_thao/44bd5285….jpg` | JPEG 1534x2048 ok; iqa 0.567, nsfw 0.013, watermark_p 0.358, text 0.0; own_rank 5, margin 0.002; cluster size 1; no flag | `partial`: technical stages meet; concept evidence is weak (own rank 5, margin 0.002), so the later band is not general-only (S6: `partial`) |
| `Ao_nhat_binh_5day/9a5abfb9….jpg` | WEBP 1536x1770 ok; iqa 0.58, nsfw 0.012; own_rank 4, margin 0.006; size 1; no flag | `partial`: same reason (S6: `uncertain`) |
| `Ao_nhat_binh_5day/96af27c1….jpg` | JPEG 1280x853 ok; iqa 0.62, nsfw 0.001; own_rank 4, margin 0.001; size 1; no flag | `partial`: same reason (S6: `uncertain`) |
| `004397d6….png` (free-style) | PNG 922x619 ok; iqa 0.435, nsfw_level 0.565 (nsfw flag not raised: 6 flags in the whole set), no S3 row, cluster size 1 | `meets target` for decode, S2, S4; the nsfw level is a score, the flag threshold decides (not judged here) |
| `t014_animated.gif` | status `animated`, 2 frames; no S2/S4 rows | `meets target`: hard reason (animated), excluded from GPU stages as designed |
| `0522955e….jpg` | JPEG 541x544 ok; text_area_ratio 0.318, watermark_p 0.5, cluster size 2, no flag | `partial`: signals recorded, but the watermark and text_heavy filters are `not_run` (unfitted), so nothing acts on them |
The S3 concept evidence is weak on this smoke set (own rank 4-5, margins 0.001-0.006); this is the dev smoke profile, nothing is calibrated, and it matches the 742 uncertain rows SMOKE-6 reported. Thumbnails sent to the model in S2 were not re-opened (read-only table sample): a visual check is `not_run`.

## Per-stage table (measurements, one run each; RTX 5070 Laptop 8151 MiB, Windows 11; other machine load not recorded; no cause claimed)
| Stage | Rows (files, shards) | Seconds | SMOKE-6 s | Delta % | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | 2249 (14, 7) | 9.6 | 13.1 | -26.7 | `score`: 2974 MiB (SMOKE-6 2974) |
| S2 gpu_pass | 10098 (28, 7) | 115.7 | 154.2 | -25.0 | in the score peak |
| S3 concepts | 6422 (18, 11) | 24.5 | 32.2 | -23.9 | in the score peak |
| S4 dedup | 2976 (10, 8) | 9.7 | 9.0 | +7.8 | in the score peak |
| S5 flags | 1237 (2, 2) | 2.5 | 2.4 | +4.2 | in the score peak |
| S6 router | 1003 (7, 7) | 2.9 | 3.4 | -14.7 | `route`: 3388 MiB (SMOKE-6 3388); server 3232 (3232) |
| S7 vlm | 702 (28 files, 29 shards) | 151.8 | 168.9 | -10.1 | in the route peak |
| `score` wall | n/a | 155.9 | 206.2 | -24.4 | |
| `route` wall (server start excluded; one attempt) | n/a | 158.8 | 176.6 | -10.1 | |
| probe (`score2`) / collect-profile `score3` | n/a | 2.9 / 3.8 | 3.1 / 4.4 | -6.5 / -13.6 | 0 / 0 |

Worker lifecycle lines: S2 ready 0.735 s (SMOKE-6 1.297), graceful exit 1.906 s (1.578), `vram_return_s` 0.063 (not in SMOKE-6's recorded line); S3 ready 2.531 s (2.891), exit 0.672 s (0.766). Server `/health` after 8 s (3 s). Peaks identical in all three rows; the S2/S3 gains are one run each and are not attributed to a commit.

## Equality with T-E2E-SMOKE-6 (`summary_route.py` on both data roots: `summary_route6.txt` vs `summary_route7.txt`, **`diff` exit 0, 0 lines**)
| Item | SMOKE-6 | this run | Result |
|---|---|---|---|
| S0/S1, S2, S3, S4, S5 rows (files, shards) | 2249 (14,7), 10098 (28,7), 6422 (18,11), 2976 (10,8), 1237 (2,2) | same | equal |
| S3 keywords text_file; S5 flags | 34; 9 / 3 / 0 / 6 / 94 | same | equal |
| `score` exit, probe | 4, all `resumed` | same | equal |
| S6 bands, rows, `folder_review`, warning, columns (17) | 176 / 85 / 742, 1003, 476, `RELATIONS_ABSENT` | same | equal (summary diff empty) |
| S7 requests, kinds, rows, `raw_p_present` median / >0.5, warnings, reason | 351 (own 315, keyword 36), 702 (28 files, 29 shards), 0.9649 / 302 | same | equal (summary diff empty) |
| 6-item S6/S7 sample | band and S7 per item | same lines (diff empty) | equal |
| `vlm_collect.json` | `a0ad48ae…0f63` (v2, 1445 B) | `a0ad48ae…0f63` | equal (`cmp`) |
| `route` procedure | attempt 1 refused (F-062), collect-profile `score`, attempt 2 | collect-profile `score` before the server, one attempt | **differs in procedure only** (s4; refusal not re-run) |
| Times, `/health` wait | see per-stage table | | differ (measurements, no count) |

**Every S0-S7 count and the summary output equal SMOKE-6; the only difference is the route procedure (the refused attempt was skipped on purpose). Unexplained: none.** Parquet bytes not compared (`not_run`: different run ids and stage hashes). Whether the F-062 refusal still occurs on this HEAD was not exercised (only the differing flags hashes were re-confirmed).

**Paid calls: 0** (cloud budgets 0; local cap read from the profile: main 1200, used 351). **GB written:** `data/t-e2e-smoke-7/` 24 MB, `runs/t-e2e-smoke-7-2026-12-06/` 1 MB, scratch about 1 MB: about **0.03 GB**.

## Teardown evidence (`final_teardown.txt`, 07:11:57)
PIDs started and checked with `tasklist`: 46332, 18952, 31692, 28796, 13400, 53412, 27840 (llama-server), 24364, 9604, plus the pipeline's own GPU-utilization sampler 2916: none alive. Port 8089 0 listeners. `nvidia-smi` `0 MiB` = baseline `0 MiB` (07:04:16), compute apps none. `collect-artifact` and checks ran in the foreground. `.secrets/` never touched; no tracked or Git write (`git status`: only this file); `.tmp/T-E2E-SMOKE-7/tmp` empty; scratch scripts kept (small); `data/t-e2e-smoke-7/` left for the PM.

## Completion report
- **Work completed:** SMOKE-6 procedure on main `ad353848`: gated `score` (job 1, sampled), probe, `collect-artifact`, local-only check, collect-profile `score`, gated `route` (job 2).
- **Result and evidence:** tables above; logs in `runs/t-e2e-smoke-7-2026-12-06/` (`score1/2/3.*`, `route1.*`, `server.*`, `summary_route6/7.txt`, `summary_route_diff.txt`, `*_teardown`, `before/after_*.txt`, `pids.txt`).
- **Important changes and reasons:** none in tracked files; one procedure deviation (s4), the one SMOKE-6 recommended.
- **Problems, risks and remaining work:** `decide`, `review-export`, `apply` `not_run`; the smoke profile pair (base for score, collect for route) is still inconsistent for F-062 (flags hashes differ), so a future smoke should score with the collect profile first.
- **Noticed, not done:** the run guide or smoke script should score with the collect profile directly; `/health` took 8 s vs 3 s (one sample, not investigated); `scripts/gpu_preflight.py` named in the brief does not exist.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does the F-062 hash mismatch still exist | `flags_hash_diag.py` output (`flags_hash_diag.txt`) | raw | e7 `baf6420a1`, e7-collect `ae2f138af`, same as SMOKE-6 | experiment |
| Is the collect file unchanged | `cmp` and sha256 of both `vlm_collect.json` | raw | byte-equal | experiment |
| `collect-artifact` flags | `--help` output | raw | `--profile --project-root --run-id --name` | documented |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked edit; scratch profiles are SMOKE-6 copies with only data root, apply roots and `extends` changed (non-comment diff after renaming identical); no key invented, no digest typed. Gate refusal recorded each time, not bypassed. No literal added.

## Handoff
- **Current status:** T-E2E-SMOKE-7 done and torn down on main `ad353848`. `score` exit 4 (155.9 s), probe all `resumed` (2.9 s), `collect-artifact` 0, local-only PASS, `route` exit 0 (158.8 s, 351 local calls of 1200, 0 paid). `decide`, `review-export`, `apply` `not_run`. VRAM `0 MiB` = baseline, no process left, port 8089 free.
- **What was already done:** every S0-S7 count and the `summary_route.py` output equal SMOKE-6 (diff empty); `vlm_collect.json` byte-equal. Times vs SMOKE-6 (one run each): S0/S1 -26.7%, S2 -25.0%, S3 -23.9%, S4 +7.8% (9.7 vs 9.0 s), S5 +4.2%, S6 -14.7%, S7 -10.1%, `score` -24.4%, `route` -10.1%; peaks identical (2974 / 3232 / 3388 MiB).
- **What the next agent must do:** (PM) review the s4 deviation; decide whether to exercise the F-062 refusal on this HEAD; reuse or delete `data/t-e2e-smoke-7/` (24 MB).
- **What must not be repeated:** do not score with the base profile and route with the collect profile on main; do not type a digest; do not read these times as a benchmark or attribute the gains to a commit without a controlled run.
