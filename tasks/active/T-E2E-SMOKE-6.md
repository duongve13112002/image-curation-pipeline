# T-E2E-SMOKE-6: end-to-end dev-GPU smoke of main `5fc7d89f` vs T-E2E-SMOKE-5

Kind: run. R-IDs: R-001, R-029, R-031, R-040 (decisions 85, 88, 599, 711, 712). Main `5fc7d89f` (PF audit fixes T-AF-*, T-AF-24 dense ledger, spooled apply plan). Procedure: `tasks/active/T-E2E-SMOKE-5.md` option A. Step 0 approved by the PM brief (finish in one turn). GPU job authorized by decision 712 for exactly this one smoke; 0 paid calls.

## Task brief
- **Task name:** T-E2E-SMOKE-6. **Role:** run agent. **Model:** Sonnet 5.5 (Claude Code).
- **Expected output:** per-stage time and peak VRAM vs SMOKE-5; S0-S7 equality table; 0 paid calls; teardown evidence. **Scope:** `.tmp/T-E2E-SMOKE-6/`, `runs/t-e2e-smoke-6-2026-12-05/`, `data/t-e2e-smoke-6/`, this file. No tracked change, no commit.
- **Must not be repeated:** typing a digest; running `decide` on a collect profile; bypassing the gate.
- **Ignored evidence paths:** `runs/t-e2e-smoke-6-2026-12-05/*`, `.tmp/T-E2E-SMOKE-6/*`, `data/t-e2e-smoke-6/`.

### Research required before code
Read: `tasks/active/T-E2E-SMOKE-5.md`; `.agents/skills/gpu-live-run/SKILL.md`; SMOKE-5 scripts (the procedure). `--help` of `python -m curation` and `curation.fit collect-artifact` already used in SMOKE-5 with the same flags (checked by the mode checks and by running them below).

### Configuration impact
None: no source or config change. Scratch profiles `e6*.yaml` are SMOKE-5 copies; `diff` after rename (`smoke-5`->`smoke-6`, `e5`->`e6`, header line dropped) is identical for all four. Only `storage.data_root` (`data/t-e2e-smoke-6/work`), `apply.{output_root,quarantine_root,journal}` and `extends` differ.

## Step 0 facts (read only)
**Profiles** (`.tmp/T-E2E-SMOKE-6/`, written by `make_e6.py`): `e6.yaml` sha256 `b08ee0ab…d7e` (sic: full `b08ee0abbd4e37b26f5b4a6936f2c2183718112d8c4f51067669e8b5b1d9ad3e`), `e6-route.yaml` `edff0202a980401abe68af09366559a94dffb496c557b2d83bbd9b5bfa8e539e`, `e6-collect.yaml` `9590a8f6a24c68c6afa278eb551cfbfa960a4c78ab378b9920db971327d0e6e6`, `e6-collect-fit.yaml` `c1233f1e2ce3439d9c32250e0b4f5364d5a1c4e7c24a60f70135872a338ed7e4`.
**Mode checks** (`modecheck.py`, logs in `runs/t-e2e-smoke-6-2026-12-05/mode_*.txt`): `score` 0, `route` 0, `review-export` 0, `apply` 0, `fit` 0; **`decide` 1 (refused, same as SMOKE-5)**: `configs/curation.example.yaml:647: vlm.stage.calibration_sha256: sentinel 'fit_from_gt' is read by S8 in mode 'decide'` (line moved from 578 to 647; same key, same reason). No key changed or renamed; the mode check did not refuse `score`/`route`. `decide`, `review-export`, `apply` stay `not_run`.
**Gate:** `run_approval_gate.py check --run t-e2e-smoke-6 --profile .tmp/T-E2E-SMOKE-6/e6-collect.yaml` -> `REFUSED: no approval manifest t-e2e-smoke-6.json: record it after the user approved the profile` (exit 1; the known scratch-profile refusal; not bypassed; file hashes stand in).
**Resolved keys:** `review.run = {workers 2, read_ahead_batches 1}`, `router.reference` absent, `storage.data_root = data/t-e2e-smoke-6/work`.
**Preflight:** `verify_models.py e6.yaml` exit 0 **RESULT PASS**; `check_local_only.py e6-collect.yaml` **PASS** (budgets `{main 1200, cloud_claude 0, cloud_gemini 0}`, base URL `http://127.0.0.1:8089/v1`).

## Steps
- s1. Baseline 15:17:53 (`baseline.txt`): `0 MiB, 8151 MiB`, compute apps none, port 8089 0 listeners, D: 153 GB free. `run_score.ps1 e6-score-1 score1` (`CUDA_DEVICE_ORDER=PCI_BUS_ID`), **PID 38636**, sampler **PID 42252**, 15:18:01, wall **206.2 s** (the script's exit field printed blank: handle not cached; exit read from the log's last line, as SMOKE-5): **`curate score: exit 4`** (`not_run` filters only: blur, compression, watermark, text_heavy, ai_detected, possible_dup). Err log 8 lines, 0 error/traceback. Peak **2974 MiB**. **Score counts reported before `route`:** S0/S1 2249 rows (14 files, 7 shards); S2 10098 (28, 7); S3 6422 (18, 11), keywords text_file 34; S4 2976 (10, 8); S5 1237 (2, 2), min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94. **Every count equals SMOKE-5.** Teardown: VRAM `0 MiB`, no compute app, PIDs not alive.
- s2. Probe (`score2`, PID 42972, sampler 12096): exit 4, every stage `resumed` (0.1 to 0.8 s each), wall 3.1 s, err 0 lines.
- s3. `copy_cal_e6.py`: `router_calibrator.json` 815 B, sha256 `8064a39e…7592` asserted. `fit collect-artifact --profile e6-collect-fit.yaml --run-id e6-collect-1 --name vlm_collect.json` exit 0 ("3 key(s)"). **`vlm_collect.json` is NOT byte-equal to SMOKE-5's**: 1445 B `a0ad48ae…0f63` vs 1166 B `19e31367…4ebb`; key diff (`json_diff.py`): `schema` `vlm_calibration.v1` -> `vlm_calibration.v2`, `entries` and `sha256` differ with it. Explained: the fit now writes only v2 (`src/curation/fit/vlm_confirm.py:54`, read by `src/curation/vlm/stage_calibration.py:30`; T-VLMKINDS, per answer mode and request kind). Identity-map semantics unchanged (S7 gave no probability, below). `check_local_only.py` PASS (budgets `{main 1200, cloud_claude 0, cloud_gemini 0}`, `http://127.0.0.1:8089/v1`). Server preflight (`server_preflight.txt`): gguf 1940825248 B `79aa0b58`, mmproj 672423616 B `cd88edcf`, `llama-server.exe` `384981a0`: equal to SMOKE-5.
- s4. **`route` attempt 1 refused (exit 3, 2.4 s, server PID 31320 started 15:22:09, 3232 MiB, stopped by PID: alive False, port 0, VRAM 0 MiB; route PID 23416, sampler 47080):** `S6 router: failed: RouterInputError: the committed flags table was made from other inputs or another profile; run S5 flags first`; S7 skipped; 0 VLM calls. **Cause (source-verified + experiment):** commit `93d1380c` (T-AF-09/T-AF-11, 2026-12-04, F-062: `src/curation/cli/compose.py:942-960`, `flags/run.py:256-264`) makes eager S6 check that the committed `flags` table matches `flags_hash` of the route profile. The smoke chain scores with `e6.yaml` and routes with `e6-collect.yaml` (`filters.{blur,compression,watermark,text_heavy}.enabled: false`, inert values): `flags_hash_diag.py` gives `baf6420a1…` (e6, score) vs `ae2f138af…` (e6-collect, route). Not a source defect (a table made under another profile is refused by design); SMOKE-5 predates the check. No key changed or invented. The attempt-1 `route1.*` logs were deleted by my own re-run command after being read (content: the three lines above); the server log is kept as `server_attempt1.err.log`.
- s5. **Deviation, PM decision pending user review (conservative, reversible, scratch data root only, no profile edit):** one more `score` under the collect profile itself (`mode_score_collect.txt` exit 0; `run_score_collect.ps1 e6-score-2 score3`, PID 33608, sampler 22380, 15:23:32, wall 4.4 s): **exit 4; S0/S1, S2, S3, S4 `resumed`; S5 `flags` and `dedup_rep` re-ran (1.1 s)** with the same flag counts (min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94, 1237 rows in 2 files of 2 shards). The S0-S5 times below are from `score1` (the only run that did the work). Scores under `e6.yaml` and `e6-collect.yaml` differ only in the disabled filters (`not_run` in one, disabled in the other; no flag rows).
- s6. `route` attempt 2 (`run_route.ps1`; server **PID 18988** 15:23:43, `/health` 200 after 3 s, loopback only, **3232 MiB**; route **PID 29168**, sampler **PID 20048**): **exit 0, wall 176.6 s**; S6 `done` 7 shards, 1003 rows, **general_only 176, partial 85, uncertain 742**, `RELATIONS_ABSENT`, 3.4 s; S7 `done: 351 queued, 351 request(s) sent`, 702 rows in 28 files of 29 shards, 168.9 s; err log 0 lines. **Local calls 351 of cap 1200; 0 paid.** Sampled peak **3388 MiB**. Server stopped by PID in `finally`: alive False, listeners 0, VRAM `0 MiB`.
- s7. `decide`, `review-export`, `apply`: **`not_run`** (`decide` refuses a collect-mode profile: `configs/curation.example.yaml:647`, as SMOKE-5).

## Per-stage table (measurements, one run each; RTX 5070 Laptop 8151 MiB, Windows 11; other machine load not recorded; no cause claimed)
| Stage | Rows (files, shards) | Seconds | SMOKE-5 s | Delta % | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | 2249 (14, 7) | 13.1 | 12.7 | +3.1 | `score`: 2974 MiB (SMOKE-5 2974) |
| S2 gpu_pass | 10098 (28, 7) | 154.2 | 209.9 | -26.5 | in the score peak |
| S3 concepts | 6422 (18, 11) | 32.2 | 47.2 | -31.8 | in the score peak |
| S4 dedup | 2976 (10, 8) | 9.0 | 9.8 | -8.2 | in the score peak |
| S5 flags | 1237 (2, 2) | 2.4 | 2.4 | 0.0 | in the score peak |
| S6 router | 1003 (7, 7) | 3.4 | 2.9 | +17.2 | `route`: 3388 MiB (SMOKE-5 3388); server 3232 (3232) |
| S7 vlm | 702 (28 files, 29 shards) | 168.9 | 185.5 | -8.9 | in the route peak |
| `score` wall | n/a | 206.2 | 275.4 | -25.1 | |
| `route` wall (server start excluded; attempt 2) | n/a | 176.6 | 194 | -9.0 | |

Worker lifecycle lines (T-GPUSTART): S2 ready 1.297 s (SMOKE-5 0.906), exit 1.578 s (2.125); S3 ready 2.891 s (4.609), exit 0.766 s (0.875). Probe 3.1 s (SMOKE-5 4.6); collect-profile `score3` 4.4 s.

## Equality with T-E2E-SMOKE-5 (`summary_route.py` on both data roots, `summary_route5.txt` vs `summary_route6.txt`: **diff empty**)
| Item | SMOKE-5 | this run | Result |
|---|---|---|---|
| S0/S1, S2, S3, S4, S5 rows (files, shards) | 2249 (14,7), 10098 (28,7), 6422 (18,11), 2976 (10,8), 1237 (2,2) | same | equal |
| S3 keywords text_file; S5 flags | 34; 9 / 3 / 0 / 6 / 94 | same | equal |
| `score` exit, probe | 4, all `resumed` | same | equal |
| S6 bands, rows, `folder_review`, warning, columns (17) | 176 / 85 / 742, 1003, 476, `RELATIONS_ABSENT` | same | equal (summary diff empty) |
| S7 requests, kinds, rows, `raw_p_present` median / >0.5 | 351 (own 315, keyword 36), 702 (28 files, 29 shards), 0.9649 / 302 | same | equal (summary diff empty; includes warnings and reason columns) |
| `vlm_collect.json` | `19e31367…` (v1) | `a0ad48ae…` (v2) | **differs**: schema v1 -> v2 (`fit/vlm_confirm.py:54`, `vlm/stage_calibration.py:30`) |
| `route` command | one attempt | attempt 1 refused by the F-062 freshness check, attempt 2 after a collect-profile `score` | **differs in procedure**: `93d1380c` (`cli/compose.py:942-960`) |

**Every S0-S7 count equals SMOKE-5; two differences (collect file schema, route procedure), each explained by commit or file:line. Unexplained: none.** Parquet bytes not compared (`not_run`: different run ids and stage hashes).

**Paid calls: 0** (cloud budgets 0; local cap read from the profile: main 1200, used 351). **GB written:** `data/t-e2e-smoke-6/` 24 MB, `runs/t-e2e-smoke-6-2026-12-05/` about 1 MB, scratch under 1 MB: about **0.03 GB**.

## Teardown evidence (`final_teardown.txt`, 15:27:22)
PIDs started: 38636, 42252, 42972, 12096, 31320, 23416, 47080, 33608, 22380, 18988, 29168, 20048: none alive (`tasklist`, 0 matches each). Port 8089 0 listeners. `nvidia-smi` `0 MiB` = baseline `0 MiB` (15:17:53), compute apps 0. `collect-artifact` and checks ran in the foreground. `.secrets/` never touched; no tracked or Git write; `tmp/` removed; scratch scripts kept (small); `data/t-e2e-smoke-6/` left for the PM.

## Completion report
- **Work completed:** SMOKE-5 option A on main `5fc7d89f`: `score`, probe, `collect-artifact`, local-only check, `route` (after one refusal and one collect-profile `score`).
- **Result and evidence:** tables above; logs in `runs/t-e2e-smoke-6-2026-12-05/`.
- **Important changes and reasons:** none in tracked files; one procedure deviation (s5) forced by F-062.
- **Problems, risks and remaining work:** the smoke profile pair (`e6.yaml` score, `e6-collect.yaml` route) is no longer consistent on main since `93d1380c`; `decide`, `review-export`, `apply` `not_run`.
- **Noticed, not done:** smoke profile copies that score with a base profile and route with a collect profile that disables filters now hit the F-062 refusal (the next smoke should score with the collect profile directly).

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why route refused | `flags/run.py:256-264`, `cli/compose.py:942-960`, commit `93d1380c`, `flags_hash_diag.py` | raw | eager S6 refuses a `flags` table with another `flags_hash`; hashes differ between the two profiles | source-verified, experiment |
| Why collect file differs | `fit/vlm_confirm.py:54`, `vlm/stage_calibration.py:30`, `json_diff.py` | raw | schema v2 only | source-verified, experiment |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked edit; scratch profiles are SMOKE-5 copies with only data root, apply roots and `extends` changed (diff after rename identical); no key invented, no digest typed. Gate refusal recorded, not bypassed. No literal added.

## Handoff
- **Current status:** T-E2E-SMOKE-6 done and torn down on main `5fc7d89f`. `score` exit 4 (206.2 s), probe all `resumed`, `collect-artifact` 0, local-only PASS, `route` exit 0 (176.6 s, 351 local calls of 1200, 0 paid) after attempt 1 was refused by the F-062 freshness check. `decide`, `review-export`, `apply` `not_run`. VRAM `0 MiB` = baseline, no process left, port 8089 free.
- **What was already done:** every S0-S7 count equals SMOKE-5; times vs SMOKE-5 (one run each): S2 -26.5%, S3 -31.8%, S7 -8.9%, `score` -25.1%, `route` -9.0%, S6 +17.2% (3.4 vs 2.9 s); peaks identical (2974 / 3232 / 3388 MiB). Collect file now schema v2.
- **What the next agent must do:** (PM) review the s5 deviation; for the next smoke score with the collect profile directly (one `score`, then `route`); decide on a local-VLM calibration fit for a full chain; reuse or delete `data/t-e2e-smoke-6/` (24 MB).
- **What must not be repeated:** do not score with the base profile and route with the collect profile on main; do not type a digest; do not read these times as a benchmark or attribute the S2/S3 gains to a commit without a controlled run.
