# T-E2E-SMOKE-5: end-to-end GPU smoke of current main vs T-E2E-SMOKE-4

Kind: run. R-IDs: R-001, R-029, R-031, R-040 (decisions 85, 88, 292, 296, 297, 308, 599). Main `e83ad701` (two STATUS/LESSONS-only commits past `d14ba91f`; `git diff d14ba91f HEAD -- src configs` is empty). Procedure: `tasks/active/T-E2E-SMOKE-4.md` (approved Step 0, decision 599: one dev-GPU smoke, 0 paid calls).

**Result: Step 0 stopped before any GPU job (refusal below, no key source); PM go 2026-11-28 for option A, which then ran: `score` exit 4, probe all `resumed`, `collect-artifact` 0, `route` 0 (local VLM, 351 calls, 0 paid). `decide`, `review-export`, `apply` `not_run`. Every S0-S7 count equals T-E2E-SMOKE-4; three differences, all explained (below).**

## Step 0 facts (read only: reads, scratch profile copies, `curation.profile` mode checks, gate check, `nvidia-smi`)

**Profiles** (`.tmp/T-E2E-SMOKE-5/`, written by `make_e5.py` from `.tmp/T-E2E-SMOKE-4/e4*.yaml`; diff checked: only `storage.data_root` `…/t-e2e-smoke-5/work`, `apply.{output_root,quarantine_root,journal}` `data/t-e2e-smoke-5/…`, `extends` and the header comment line differ)
| File | sha256 | Mode checks (`python -m curation.profile … --mode`) |
|---|---|---|
| `e5.yaml` | `29aed92c…89dc` | `score` exit 0 |
| `e5-route.yaml` | `15970b6d…a6bda` | base |
| `e5-collect.yaml` | `204e5591…cb84` | `route` 0, **`decide` 1 (refused)**, `review-export` 0, `apply` 0 |
| `e5-collect-fit.yaml` | `3033a040…28f` | `fit` 0 |

**The refusal** (`runs/t-e2e-smoke-5-2026-11-28/mode_decide.txt`): `configs/curation.example.yaml:578: vlm.stage.calibration_sha256: sentinel 'fit_from_gt' is read by S8 in mode 'decide': produced by the fit mode from ground truth (R-004); never typed by hand`. Not a missing or renamed key: the key is new since `91c6ee2` (T-VLMCAL, decision 513, commits `d473198c`, `888683fa`), and it is read by S8 only (`src/curation/profile/reads.py:291-292`).
- Replacing the sentinel would not be enough: `vlm.stage.calibration_use` is `collect` in the inherited profile (`configs/curation.example.yaml:577`), and `decide` refuses a collect profile by design: `docs/run-guide.md:96` ("`decide`, review, export and `apply` refuse such a profile, and the fit overlay sets name, digest and `adjudicate` later"); `src/curation/vlm/stage_settings.py:157-171` (the sentinel is accepted only under `collect`); `src/curation/decision/inputs.py:365-377` (S8 refuses chunks written under another calibration binding).
- **Source of a value:** none. `configs/curation.dev.example.yaml` has no `calibration_sha256`/`calibration_use` (grep: only `curation.example.yaml:577-578`, which holds the sentinel, not a dev/smoke value). A digest is, by the rule, produced by `fit` from ground truth and adopted by its overlay with the fitted file name. Fitted calibration files exist under `data/` (`e2elarge-cal`, `e2elarge-run`, `e2elarge-h2-run`: `vlm_calibration_fitted*.json`), but they belong to other experiments (Haiku cloud collection); choosing one changes the S7 mode from identity-map to calibrated probabilities, so S7/S8/manifest/apply would no longer be comparable with T-E2E-SMOKE-4, and picking one is a product/model-identity decision that is not mine. Nothing invented, nothing edited.
- **Consequence:** the T-E2E-SMOKE-4 chain `route` (collect) -> `decide` on the same profile cannot run on current main. `score`, `collect-artifact` and `route` would run; S8, the manifest, `review-export` and `apply` rows could not be reproduced, so the equality table would be half empty. I did not spend the one approved GPU smoke on a half chain; a PM choice is needed first.

**Gate:** `run_approval_gate.py check --run t-e2e-smoke-5 --profile .tmp/T-E2E-SMOKE-5/e5-collect.yaml` -> `REFUSED: no approval manifest t-e2e-smoke-5.json: record it after the user approved the profile` (exit 1; the known scratch-profile refusal, as T-E2E-SMOKE-4; not bypassed, not edited; file hashes above stand in).

**Resolved keys** (`show_keys.py`): `review.run = {workers 2, read_ahead_batches 1}`, `router.reference` absent (decision 292); `storage.data_root = data/t-e2e-smoke-5/work`.

**Changes that may move counts** (`git log --oneline 91c6ee2..d14ba91f -- src configs`: 169 commits; read from subjects only, no per-file reading): T-032 (S6 routing probe, probe-bound routing index, S8 probe confirmation: defaults are off in this profile, unverified), T-KWFIX (S7 `CODE_VERSION`, S8 `POLICY_SALT`, pooled levels: can move S8 outcomes only with a calibrated map, not an identity map), T-VLMCAL (digest binding, the refusal above), T-VLMFITEXT, T-MAPTO, T-GPUSTART (worker start/exit lifecycle, S2/S3 durations printed), T-FAILCONV, T-HANG/T-VLMGATE (stop rules), T-REVLINUX. Which of them would move S0-S7 counts is `not_run` (no run).

**Preflight read:** `nvidia-smi`: RTX 5070 Laptop GPU `0 MiB, 8151 MiB`, compute apps none (twice: start and after the checks); port 8089 0 listeners; `data/t-e2e-smoke-5` absent; D: 125 GB free. `--help` read: `python -m curation`, `curation.profile`, `curation.fit collect-artifact`, `curation.apply run`; `llama-server.exe --help` saved (`runs/t-e2e-smoke-5-2026-11-28/server_help.txt`, 770 lines). `verify_models.py`: `not_run` at Step 0, run in a0 below (PASS).

## Option A run (PM go 2026-11-28 after the Step 0 stop: `score` -> probe -> `collect-artifact` -> `route`; `decide`, `review-export`, `apply` `not_run`)

- a0. `verify_models.py .tmp/T-E2E-SMOKE-5/e5.yaml` exit 0, **RESULT PASS** (`verify_models.txt`). Baseline 21:06:31 (`baseline.txt`): `0 MiB, 8151 MiB`, compute apps none, port 8089 0 listeners.
- a1. **`score` reported before `route`:** `run_score.ps1 e5-score-1 score1`, **PID 23104**, sampler **PID 28488**, start 21:06:37, wall **275.4 s**; exit read from the log's last line: **`curate score: exit 4`** (`not_run` filters only: blur, compression, watermark, text_heavy, ai_detected, possible_dup; as SMOKE-4). Err log 8 lines (weight bars, `torch.jit.load` FutureWarning, two transformers token-id notices), 0 error/traceback. Sampled peak **2974 MiB**. Rows/files/shards: S0/S1 2249 (14, 7) 12.7 s; S2 10098 (28, 7) 209.9 s; S3 6422 (18, 11) 47.2 s, keywords text_file 34; S4 2976 (10, 8) 9.8 s; S5 1237 (2, 2) 2.4 s, min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94. **Every count equals T-E2E-SMOKE-4.** New output lines since SMOKE-4 (T-GPUSTART): worker lifecycle durations (S2 ready 0.906 s, start 0.188 s, graceful exit 2.125 s, VRAM return 0.281 s; S3 ready 4.609 s, exit 0.875 s, return 0.266 s) and a GPU utilization sampler line (18 null samples warned). Teardown: VRAM `0 MiB` = baseline, compute apps none, PIDs 23104 and 28488 not alive.

- a2. Resume probe (same command and run id, `score2`; PID 29688, sampler 31160): **exit 4; every stage `resumed`** (S0/S1 7 of 7 already committed, S2 0 written / 7 committed, S3 "ran nothing, committed before" all five steps, S4, S5 and `dedup_rep` resumed; 0.2 to 0.7 s per stage; wall 4.6 s; VRAM 0 MiB; err 0 lines).
- a3. `copy_cal_e5.py`: `router_calibrator.json` 815 bytes sha256 `8064a39e…7592` asserted. `fit collect-artifact --profile e5-collect-fit.yaml --run-id e5-collect-1 --name vlm_collect.json` **exit 0** ("3 key(s)…"); `vlm_collect.json` 1166 B sha256 `19e31367…4ebb` = T-E2E-SMOKE-4's file (`sha_cmp.py`). `check_local_only.py`: **PASS** after one scratch-script fix: main now has a fifth role `context_writer` with `backend: null`, which the script's old test (`backend == main`) refused; per decision 327 (`configs/curation.example.yaml:625-626`) null binds `vlm.backends.main`, so the scratch check accepts null (my script edit only; main/profile untouched). Budget `{main 1200, cloud_claude 0, cloud_gemini 0}`, base URL `http://127.0.0.1:8089/v1`.
- a4. Server preflight (`server_preflight.txt`, `server_help.txt`): sizes and SHA-256 prefixes gguf 1940825248 B `79aa0b58…`, mmproj 672423616 B `cd88edcf…`, `llama-server.exe` (b12329) `384981a0…`: equal to the T-E2E-SMOKE-4 record; the ten N171 flags present in `--help`. Before launch `0 MiB`, no compute app, port 8089 0 listeners.
- a5. `run_route.ps1`: server (same ten flags: `-m …Q2_K_XL.gguf --mmproj …mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`) **PID 33356**, started 21:12:29, `/health` 200 after 8 s, listener `127.0.0.1` only, **3232 MiB** resident. `route --profile e5-collect.yaml --run-id e5-route-1` **PID 33152**, sampler **PID 26024**, **exit 0**, wall **194 s**: S6 `done` 7 shards, 1003 rows, **general_only 176, partial 85, uncertain 742**, `RELATIONS_ABSENT`, 2.9 s; S7 `done: 351 queued, 351 request(s) sent`, 702 rows in 28 files of 29 shards, 185.5 s; err log 0 lines. **Local calls 351 of the 1200 cap; 0 paid.** Sampled peak **3388 MiB**. Server stopped by PID in the finally block: alive False, listeners on 8089 0, VRAM `0 MiB`.
- a6. `decide`, `review-export`, `apply`: **`not_run`**: `decide` (and with it review and export) refuses a collect-mode profile since T-VLMCAL (Step 0 section); no fitted calibration for the local VLM exists (PM, R-006: calibration is per mode and model; the `data/e2elarge-*` files are for the paid model). **A full-chain smoke now needs a local-VLM calibration fit (`fit --vlm-calls` on gold), a separate user decision.**

## Per-stage table (this run)
| Stage | Result | Rows (files, shards) | Elapsed | T-E2E-SMOKE-4 | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | done | 2249 (14, 7) | 12.7 s | 2249 (14, 7), 10.9 s | `score` run: **2974 MiB** (1 s samples) |
| S2 gpu_pass | done | 10098 (28, 7) | 209.9 s | same, 231.1 s | (in the run peak) |
| S3 concepts | done, five steps; text_file 34 | 6422 (18, 11) | 47.2 s | same, 27.5 s | |
| S4 center/pairs/clusters | done | 2976 (10, 8) | 9.8 s | same, 8.8 s | |
| S5 flags / dedup_rep | done; min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94 | 1237 (2, 2) | 2.4 s | same, 1.7 s | |
| S6 router | done | 1003 (7, 7) | 2.9 s | same, 1.1 s | `route` run: **3388 MiB**; server resident **3232 MiB** |
| S7 vlm | done, 351 requests | 702 (28 files, 29 shards incl. the extent state) | 185.5 s | 702 in 28 shards, 185.1 s | |
Process wall: `score` 275.4 s (SMOKE-4 274.6 s), probe 4.6 s, `route` 194 s (190.3 s, server start excluded). Worker count: S2 and S3 each one worker lifecycle line (one GPU worker, `runtime.gpus: [0]`); not printed as a number. Times are one run each on RTX 5070 Laptop GPU 8151 MiB, Windows 11 (a measurement, R-008): S2 is 9% faster, S3 72% slower (ready_s 4.609 s is only part of the 19.7 s gap; no cause claimed), S6 2.9 s vs 1.1 s (no cause claimed), S7 equal within 0.2%; other machine load not recorded.

## Equality with T-E2E-SMOKE-4 (S0-S7; its tables read from `data/t-e2e-smoke-4/work` with the same read-only `summary_route.py`, `summary_route4.txt` vs `summary_route5.txt`; diff of the two files = rows below marked "differs")
| Item | T-E2E-SMOKE-4 | this run | Result |
|---|---|---|---|
| S0/S1, S2, S3, S4, S5 rows (files, shards) | 2249 (14,7), 10098 (28,7), 6422 (18,11), 2976 (10,8), 1237 (2,2) | same | equal |
| S3 keywords text_file | 34 | 34 | equal |
| S5 flags | min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94; six `not_run` | same | equal |
| `score` exit, probe | 4, all `resumed` | 4, all `resumed` | equal |
| `collect-artifact` file | `19e31367…` | `19e31367…` | byte-equal |
| S6 bands, rows | 176 / 85 / 742, 1003 | same | equal |
| S6 `folder_review` true | 476 | 476 | equal |
| S6 warning | `RELATIONS_ABSENT` | `RELATIONS_ABSENT` | equal |
| S7 requests, kinds | 351; own 315, keyword 36 | same | equal |
| S7 rows | 702 in 28 shards | 702 in 28 files of 29 shards | **differs in the shard count**: the 29th shard is the extent state S7 commits before chunk 0 (`vlm/chunk_sets.py:62-68`, fix round 1 F6 of T-VLMCAL; read by `decision/inputs.py:343-349`); it holds no Parquet file, so the file count (28) is equal |
| S7 `raw_p_present` | median 0.9649, >0.5 302 | median 0.9649, >0.5 302 | equal (351 values) |
| S7 row warnings / reason | `CALIBRATION_MISSING` x351 | none (`[]`); reason `CALIBRATION_COLLECT` x351; status `unadjudicated` x351 | **differs**: `vlm/stage.py:752-753` (T-VLMCAL, commit `d473198c`): a collection run keeps the raw answer "by design, never missing"; before, the identity file went through `calibrate()` and found no entry (`stage.py:757-759`). The rows still carry no probability |
| S6 routing columns | 15 columns | 17: adds `absent_by`, `probe_p` | **differs**: T-032 (`dfff4ee5`, `101d7a25`; `router/bands.py:39`, `router/run.py:70`); both are null in all 1003 rows (probe off), so no band moved |
| Stored `stage_hash` / run ids | n/a | not compared | differ by design (run id, code versions: S7 `CODE_VERSION` bumped by T-KWFIX `5cefbad5`; routing columns) |
**Every S0-S7 count equals T-E2E-SMOKE-4; three differences (S7 shard count, S7 warning/reason, two routing columns) are each explained above by commit or `file:line`. Unexplained: none.** Byte comparison of the Parquet tables not made (`not_run`: different run ids and stage hashes).

## Six sampled items (S6 band and S7 answer from `summary_route5.txt`; no S8 so no manifest verdict; images not re-opened; verdicts carry over from T-E2E-SMOKE-4 where its record is equal; key = what `decide` should produce)
| # | Item | Key | This run (band, S7 raw) | = SMOKE-4 | Verdict (S6/S7 level) |
|---|---|---|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…jpg` | keep, Nón quai thao + Áo giao lĩnh | partial; keyword 1.00 | yes | meets target |
| 2 | `Ao_nhat_binh_5day/9a5abfb9…jpg` | keep, Áo Nhật Bình | uncertain; own 0.90 | yes | meets target |
| 3 | `Ao_nhat_binh_5day/96af27c1…jpg` (apricot blossom) | None (Hoa mai) | uncertain; own 0.14 | yes | misses (uncalibrated answer cannot act; as before) |
| 4 | `004397d6…png` (root, pottery wheel) | None | general_only; no S7 | yes | meets target |
| 5 | `t014_animated.gif` | removed (ANIMATED) | not in routing (hard reason, S1) | n/a | not assessable without S8 (`not_run`); absent from S6 as expected |
| 6 | `0522955e…jpg` (root, uniform) | removed (NEAR_DUP) | not in routing (non-representative member) | n/a | not assessable without S8 (`not_run`) |
3 meet, 1 misses, 2 not assessable (the S8 outcome is the key for those two).

**GB written:** `data/t-e2e-smoke-5/` 24 MB, `runs/t-e2e-smoke-5-2026-11-28/` about 1 MB (server error log 4710 lines), scratch under 1 MB: about **0.03 GB**.

## Teardown evidence

PIDs started: 23104 (score), 28488 (sampler), 29688 (probe), 31160 (sampler), 33356 (llama-server), 33152 (route), 26024 (sampler): none alive (`final_teardown.txt`: 0 `tasklist` matches each). `collect-artifact` and the short checks ran in the foreground and exited. At 21:17:07: `nvidia-smi` `0 MiB` = baseline `0 MiB`, compute apps 0, port 8089 0 listeners. `.secrets/` never touched; no source, `configs/` or Git write; no paid or cloud call (cloud budgets 0).

**Scratch:** `tmp/` removed. Kept (cited, small): `e5*.yaml`, `make_e5.py`, `modecheck.py`, `run_score.ps1`, `run_route.ps1`, `check_local_only.py` (null-backend fix), `server_preflight.py`, `sha_cmp.py`, `summary_route.py`, `copy_cal_e5.py`, reused helpers (`summary_e5.py`, `s6_evidence.py`, `s3_phases.py` unused: they read S8 or were not needed). `data/t-e2e-smoke-5/` (24 MB, stored embeddings, S6/S7 tables) **left for the PM**.

## Completion report
- **Work completed:** Step 0 (profiles, mode checks, gate, change list, refusal analysis) and option A on main `e83ad701`: `score`, probe, `collect-artifact`, local-only check, `route` with local `llama-server`; every stage exit 0 or 4 (`not_run` filters only); no source defect; no key added or invented.
- **Result and evidence:** equality table above; logs in `runs/t-e2e-smoke-5-2026-11-28/`.
- **Important changes and reasons:** none in tracked files.
- **Problems, risks and remaining work:** `decide`, `review-export`, `apply` `not_run` (T-VLMCAL refuses a collect-mode profile); a full-chain smoke needs a local-VLM calibration fit (`fit --vlm-calls` on gold), a separate user decision; S3 and S6 wall times are slower than in SMOKE-4 with no cause claimed.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why `decide` refuses | `runs/…/mode_decide.txt`; `reads.py:291-292`; `stage_settings.py:157-171`; `decision/inputs.py:365-377`; `docs/run-guide.md:96`; `configs/curation.example.yaml:575-578` | raw | S8 reads the binding; collect + sentinel refused by design | source-verified, experiment (mode check) |
| Any dev/smoke value for the key | grep `calibration_sha256\|calibration_use` in `configs/*.yaml` | raw | only `curation.example.yaml:577-578` (sentinel) | experiment |
| Other fitted files | `data/*/vlm_calibration_fitted*.json` (names only, not opened) | listing | exist, belong to e2elarge experiments | experiment |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked edit. Scratch profiles are T-E2E-SMOKE-4 copies with only data root, apply roots and `extends` changed; no key added or invented (the one refused key has no dev/smoke source). Gate refusal recorded, not bypassed. No retained literal added.

**Noticed, not done:** (1) `docs/run-guide.md` and AGENTS-level smoke procedures that assume `route` -> `decide` on one collect profile are stale since T-VLMCAL; the smoke profiles `.tmp/T-RCON-SMOKE/*` and `.tmp/T-E2E-SMOKE-4/*` cannot reach `decide` on main.

## Handoff
- **Current status:** T-E2E-SMOKE-5 option A done and torn down on main `e83ad701` (code equal to `d14ba91f`). `score` exit 4 (filters `not_run` only), probe all `resumed`; `collect-artifact` 0; local-only PASS; `route` 0 (351 local calls of cap 1200, 0 paid). `decide`, `review-export`, `apply` `not_run` (T-VLMCAL). VRAM `0 MiB` = baseline, no process left, port 8089 free.
- **What was already done:** every S0-S7 count equals T-E2E-SMOKE-4 (bands 176/85/742, 351 requests own 315 / keyword 36, 702 rows, raw_p median 0.9649); three differences explained by source: S7 extent shard (29 shards, 28 files), S7 reason `CALIBRATION_COLLECT` instead of `CALIBRATION_MISSING` (`stage.py:752-753`, T-VLMCAL), routing columns `absent_by` and `probe_p` all null (T-032). Peaks 2974 / 3232 / 3388 MiB (equal to SMOKE-4); wall times in the table (one run each, no cause claimed for S3 and S6).
- **What the next agent must do:** (PM) decide whether to fit a local-VLM calibration (`fit --vlm-calls` on gold, per mode and model, R-006) so a full-chain smoke can run `decide` on an `adjudicate` profile; until then reuse or delete `data/t-e2e-smoke-5/` (24 MB; the S6/S7 tables serve S7 fit design and aesthetic reuse); decide whether the stale smoke path in `docs/run-guide.md` and the profile copies `.tmp/T-RCON-SMOKE`, `.tmp/T-E2E-SMOKE-4` needs a note.
- **What must not be repeated:** do not type a `sha256:` digest by hand, do not switch `calibration_use` to `adjudicate` over the identity map or use the paid model's fitted files for the local VLM; do not rerun `score`/`route` on `data/t-e2e-smoke-5/` expecting new numbers (resume no-op); do not read the 1003 S6 rows or the S7 raw answers as verified (identity map, smoke values); do not compare these times as a benchmark.
