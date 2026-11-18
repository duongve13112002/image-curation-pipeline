# T-E2E-SMOKE-4: end-to-end GPU smoke of current main

Kind: run. R-IDs: R-001, R-031, R-040 (decisions 85, 88, 292, 296, 297, 307, 308, 314). Decision 314 step 1.
Brief: `.tmp/pm-briefs/e2e4.md`. Main at `91c6ee2` (merges of T-S6POP `8540702` and T-VLMHELD `75382b0`, decisions 311/312).

## Brief header

- **Goal:** rerun the T-RCON-SMOKE chain exactly (`score` -> `collect-artifact` -> `route` with local `llama-server` -> `decide` -> `review-export` -> `apply run` without `--execute`) into a new data root; (1) compare with the numbers recorded in `tasks/active/T-RCON-SMOKE.md` (byte comparison `not_run`: `data/t-rcon-smoke/` deleted), every difference explained or reported unexplained; (2) record that S6 accepted the representative table, the rep stage hash it checked and the S5 attempt it pinned; (3) wall time per stage next to T-RCON-SMOKE's, peak VRAM per stage, worker count, no process left; (4) no-op rerun of `score` and `decide`, every shard `resumed`.
- **Done check:** every goal run or `not_run` with a reason; VRAM baseline restored (nvidia-smi lines quoted), no process left (PIDs); equality table; GB written; scratch removed except cited reports, `data/t-e2e-smoke-4/` left for the PM; 6-item sample with verdicts; `## Handoff`.
- **Scope:** scratch `.tmp/T-E2E-SMOKE-4/`, outputs `data/t-e2e-smoke-4/`, logs `runs/t-e2e-smoke-4-2026-11-18/`, this file. No source, `configs/` or Git write; never commit.
- **Out of scope:** source fixes (a defect stops the stage and is reported with command, exit code, traceback tail, minimal repro), `apply --execute`, `fit`, agent judging, calibration, `router.reference`.
- **Run limit:** local VLM only, 0 paid calls, `route` cap as T-RCON-SMOKE (1200); one GPU job at a time; stop after `score`; GPU busy: wait and recheck every 10 min, never kill.
- **Step budget:** about 60 tool calls; target 18/11 14:00. **Trivial:** no.

### Research required before code
None: no code. `--help` of every `python -m curation` subcommand and of `llama-server` is read before use.

### Configuration impact
None in tracked files. Scratch profiles only: verbatim copies of the T-RCON-SMOKE profiles (smoke-only values kept, decision 308) with only `storage.data_root` and the three `apply.*` roots changed. No key added (below).

## Step 0 (2026-11-18; read-only so far: reads, profile copies, `curation.profile` mode checks, gate check, `nvidia-smi` read. No stage run, no GPU job, no data written)

**Profiles** (`.tmp/T-E2E-SMOKE-4/`, written by `copy_profiles.py`: `data/t-rcon-smoke/` -> `data/t-e2e-smoke-4/`, `extends` renamed `e4*`, one header line; T-RCON-SMOKE files untouched)
| File | Source | Use | Resolved hash (`curation.profile --mode`, exit 0) | File sha256 |
|---|---|---|---|---|
| `e4.yaml` | `rc.yaml` | `score` | `sha256:d53f27d67b7d3c9561571c1485dea53a21a03ba29c3de4cf4b99fe87fc69ee35` | `da80ebe349d0fb2f6da920a11c984d8231c17d019a900324a5d4ff43315dc3e9` |
| `e4-route.yaml` | `rc-route.yaml` | base | n/a | `aaeb30fea159934166a443137438203cff1d5b761503f4b6d798a3999d578370` |
| `e4-collect.yaml` | `rc-collect.yaml` | route, decide, review-export, apply (route, decide, review-export, apply all accepted, exit 0) | `sha256:c76fb9fc831e33124fb35b12bc13845fe160a352ef5c91f2eb836ff348378dbe` (route) | `3a2fa360e7b5308f92bf005774863bae7efc087e41177d9ed47b2a1c2f2dbed9` |
| `e4-collect-fit.yaml` | `rc-collect-fit.yaml` | `fit collect-artifact` (fit mode accepted, exit 0) | `sha256:0dc4417b4d31f1186884dd5181e2709da5f5f7cde6d5a84edc6fe39a2f562c75` | `113300e62b7ae94a3341b36fcdbdddcfaaf7830fea2ca98c453ee4495eaf9b69` |

**Profile diff vs T-RCON-SMOKE** (`diff`, header line aside): `storage.data_root` `data/t-rcon-smoke/work` -> `data/t-e2e-smoke-4/work`; `apply.{output_root,quarantine_root,journal}` -> `data/t-e2e-smoke-4/…`; `extends` renamed. Nothing else. Resolved hashes differ from T-RCON-SMOKE's (`fcb45a16…`, `cccf4088…`, `9c9c8ff9…`) by design: the data root is part of the stage view, and `configs/curation.dev.example.yaml` / `curation.example.yaml` changed since `99f8855` (3 + 2 lines: Codex review model ids, decisions 311/312).
**New keys: none required.** Every mode check (score, fit, route, decide, review-export, apply) passed on the unedited copies, so main refuses no key for this chain; nothing is added and no value is invented. Resolved (`show_keys.py`): `concepts.run = {gpu, cpu_processes 1, score_block 1024, shard_timeout_s 900, worker_stop_s 30, overlap true, parent_threads 2}`, `review.run = {workers 2, read_ahead_batches 1}` (both inherited, as T-RCON-SMOKE); `router.reference` absent (`KeyError`), so no references (decision 292).
**Calibrator:** `copy_cal_e4.py` = T-RCON-SMOKE's with the target `data/t-e2e-smoke-4/work/router_calibrator.json`; source `data/t022b-cal/router_calibrator.json` (815 bytes, present), asserted sha256 `8064a39e…7592`.
**Gate:** `run_approval_gate.py check --run t-e2e-smoke-4 --profile .tmp/T-E2E-SMOKE-4/e4-collect.yaml` -> `REFUSED: no approval manifest t-e2e-smoke-4.json: record it after the user approved the profile` (exit 1; scratch profiles refused as known since T-014-pilot.md:57; not bypassed, not edited). File hashes above stand in.
**Preflight read (now):** `nvidia-smi`: RTX 5070 Laptop GPU `0 MiB, 8151 MiB`, compute apps none; port 8089 no listener; `data/t-e2e-smoke-4` does not exist; D: 155 GB free. `scripts/gpu_preflight.py` does not exist: the preflight is the skill's list (model SHA/size check vs manifest with no download via `verify_models.py`, baseline, caches and TEMP under the project: `TEMP`/`TMP` = `.tmp/T-E2E-SMOKE-4/tmp`). `data/` holds no earlier smoke root (all deleted); inputs `data/t014-pilot/crawl-folder`, `crawl-free` present.

**Data root and order of rows:** `data_root` `data/t-e2e-smoke-4/work` (nothing resumes); apply roots `data/t-e2e-smoke-4/{apply-output,quarantine,apply-journal}`. Order, one GPU job at a time, a STOP and report after the first: (b) `verify_models.py`, baseline, `score --run-id e4-score-1` with `vram_sampler.py`, teardown check, **STOP and report**; then the resume probe (same command, every shard `resumed`); (c) `copy_cal_e4.py`, `curation.fit collect-artifact --run-id e4-collect-1 --name vlm_collect.json`, `check_local_only.py`; (d/e) `llama-server` (same ten flags as T-RCON-SMOKE d2, port 8089, loopback; `--help` read first), PID recorded, `route --run-id e4-route-1` with sampler, stop server by PID, port free, VRAM at baseline; (f) `decide --run-id e4-decide-1`, no-op probe; (g) `review-export --run-id e4-review-1`; (h) `apply run` without `--execute`, listings hashed before and after; (i) compare, 6-item sample, GB written, teardown, scratch cleanup.

**T-RCON-SMOKE numbers I compare against** (from `tasks/active/T-RCON-SMOKE.md`): S0/S1 2249 rows (7 shards) 8.7 s; S2 10098 (7) 130.7 s; S3 6422 (11), text_file 34, 22.6 s (commit span 1.81 s after `concept_text`); S4 2976 (8) 7.6 s; S5 1237 (2) 1.2 s, min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94, six `not_run` filters (`score` exit 4); S6 1003 rows, general_only 176 / partial 85 / uncertain 742, `folder_review` 476, `RELATIONS_ABSENT`, 1.0 s; S7 351 requests (own 315, kw 36, cand 0), 702 rows, 160.6 s, `CALIBRATION_MISSING x351`; S8 1954 rows (decisions 1127, review_queue 827), keep 1003 / duplicate 122 / invalid 2, `doubt:uncertain` 827, removed NEAR_DUP 116 / EXACT_DUP 6 / ANIMATED 1 / TRUNCATED 1; review-export 3 batch files (8/8/4), 20 items; apply copy 1003 / quarantine 124, listings `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`; peak VRAM score 2974 MiB, `llama-server` resident 3232 MiB, route 3388 MiB; hardware RTX 5070 Laptop 8151 MiB, Windows 11.
**Expected differences (to confirm, not assumed):** S6 gains the population check and pinned S5 attempt (the new evidence for goal 2); S7 `latency_ms` and review sample items (run id in the sample key, T-RCON-SMOKE F1) differ by design; S8/manifest/apply differ in run id and hashes; times are one run each.

**Unknowns and risks**
| Risk | Path |
|---|---|
| S6 refuses the representative table (`RouterPopulationError`) | a defect or a real mismatch: stop at `route`, record command, exit code, traceback tail, minimal repro |
| Where the S6 rep stage hash and pinned S5 attempt are recorded (state or report) | read `src/curation/router` at `91c6ee2` and the S6 state record after `route`; if neither carries them, `not_run` with the reason |
| T-RCON-SMOKE had no per-phase S3 times or worker count in the report | same substitute (commit times via `s3_phases.py`); worker count source-derived unless the report now shows it |
| GPU nondeterminism in S7 answers | compare request set and counts; per-answer differences counted |
| Peer GPU sessions | baseline must read 0 MiB; else wait and recheck every 10 min, never kill |
| Gate refuses scratch profile | recorded, not bypassed |

**Questions (ranked; proposal in brackets)**
1. No key is added: the chain's profiles pass every mode check unedited. [Approve; nothing added.]
2. The S6 evidence (goal 2) is read from the S6 state record / report after `route` and from the source's field names; if S6 persists neither value, record it `not_run` rather than add a probe script that reaches into the store. [Approve.]

**Finish line:** PM go on Q1-Q2 and confirmation that both GPU peers are told, then (b) `score` (stop and report), then the resume probe and c to i.

## Steps
**Go (2026-11-18): PM approved Step 0, Q1 (no key added), Q2 (S6 evidence from state/report, read-only script allowed); peers told. Row b only.**
- b1. Preflight: `verify_models.py .tmp/T-E2E-SMOKE-4/e4.yaml` exit 0, 7 S2 models OK, **RESULT PASS** (`runs/t-e2e-smoke-4-2026-11-18/verify_models.txt`). Baseline 07:22:58 (`baseline.txt`): `0 MiB, 8151 MiB`, compute apps none. Gate refusal not repeated (recorded in Step 0).
- b2. `score --profile .tmp/T-E2E-SMOKE-4/e4.yaml --project-root . --run-id e4-score-1` via `run_score.ps1` (PowerShell `Start-Process` gave no `ExitCode`; the exit code is read from the log's last line): **`curate score: exit 4`** (no failure, `not_run` filters only: blur, compression, watermark, text_heavy, ai_detected, possible_dup, as T-RCON-SMOKE). **PID 16952**, sampler **PID 25380**, start 07:23:20, wall **274.6 s** whole process (`pids.txt`). Err log 8 lines (weight-loading bars, `torch.jit.load` FutureWarning, two transformers token-id notices); 0 error/traceback lines.

| Stage | Result | Rows (files, shards) | Elapsed | T-RCON-SMOKE | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | done | 2249 (14, 7) | 10.9 s | 2249 (14, 7), 8.7 s | **2974 MiB** over the whole run (`score1.vram.txt`, 149 one-second samples; not a measured peak; T-RCON 2974) |
| S2 gpu_pass | done | 10098 (28, 7) | 231.1 s | 10098 (28, 7), 130.7 s | (in the run peak) |
| S3 concepts | done, all five steps; keywords text_file 34 | 6422 (18, 11) | 27.5 s | 6422 (18, 11), 22.6 s | |
| S4 center/pairs/clusters | done | 2976 (10, 8) | 8.8 s | 2976 (10, 8), 7.6 s | |
| S5 flags | done; min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94 | 1237 (2, 2) | 1.7 s | identical, 1.2 s | |
| S5 dedup_rep | done | | | done | |

All row counts, file counts, shard counts and flag counts equal T-RCON-SMOKE's. Only wall times differ (one run each, a measurement, R-008; dev machine RTX 5070 Laptop GPU 8151 MiB, Windows 11): S2 231.1 s vs 130.7 s is the large gap (T-ROOTFREE b2 had 208.5 s, so S2 time varies between runs; cause not investigated, not claimed; S2 is not touched by T-S6POP or T-VLMHELD). The sampled VRAM never exceeded 2974 MiB. Worker count: not printed in the stage report (as T-RCON-SMOKE); source-derived 1 GPU worker (`runtime.gpus: [0]`).
- b3. Teardown (07:28:03, `after_score1.txt`): `nvidia-smi --query-gpu=memory.used` -> **`0 MiB`** (baseline `0 MiB`), compute apps none; PIDs 16952 and 25380 not alive (`tasklist` no match). Four other `python.exe` processes exist (PIDs 14192, 24540, 6628, 24080): none is mine (not started by this task; likely peer sessions or tooling; not touched). Written: `data/t-e2e-smoke-4/` 23 MB, `runs/t-e2e-smoke-4-2026-11-18/` about 1 MB. **Stopped before the resume probe (PM go needed).**
- S2 time note (PM): during this `score` the PM ran a read-only directory-size walk over `data/` and a second worker ran tests, so disk and CPU were shared; S2 231.1 s is recorded next to that, not investigated further.

**Go (2026-11-18): row b accepted; resume probe and rows c to i.** Scripts `run_score.ps1`, `run_route.ps1`, `s6_evidence.py`, `summary_e4.py` in `.tmp/T-E2E-SMOKE-4/`; logs in `runs/t-e2e-smoke-4-2026-11-18/`.
- b4. Resume probe (same command and run id; PID 25288, sampler 30548; `score2.out.log`): **exit 4 (`not_run` filters only); every stage `resumed`**: S0/S1 7 of 7 already committed, S2 0 written / 7 committed, S3 "ran nothing, committed before" all five steps, S4 and S5 resumed; 0.1 to 0.5 s per stage, wall 4.1 s, sampled VRAM 0 MiB; err log 0 lines. **Goal 4 score half met.**
- c. `copy_cal_e4.py`: `router_calibrator.json` 815 bytes sha256 `8064a39e…7592` asserted. `curation.fit collect-artifact --profile .tmp/T-E2E-SMOKE-4/e4-collect-fit.yaml --project-root . --run-id e4-collect-1 --name vlm_collect.json` **exit 0** ("3 key(s)…"), sha256 `19e31367…` = T-RCON's file; err 0 lines. `check_local_only.py`: both roles -> `main`, `http://127.0.0.1:8089/v1`, budget `{main 1200, cloud_claude 0, cloud_gemini 0}`: **PASS**.
- d1. Preflight (`server_preflight.txt`, `server_help.txt` 770 lines): `--help` has the ten N171 flags; SHA-256 prefixes gguf `79aa0b58…`, mmproj `cd88edcf…`, `llama-server.exe` (b12329) `384981a0…` and sizes 1940825248 / 672423616 B equal the T-RCON d1 record. Before launch `0 MiB`, no compute app, port 8089 0 listeners.
- d2/e. `run_route.ps1`: server (N171 command: `-m …Q2_K_XL.gguf --mmproj …mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`) **PID 25404**, `/health` 200 after 8 s, listener `127.0.0.1` only (pid 25404), **3232 MiB** resident. `route --profile .tmp/T-E2E-SMOKE-4/e4-collect.yaml --project-root . --run-id e4-route-1` **PID 2832**, sampler **PID 6448**, **exit 0**, wall 190.3 s: S6 `done` 7 shards, 1003 rows, **general_only 176, partial 85, uncertain 742**, `RELATIONS_ABSENT`, 1.1 s; S7 `done: 351 queued, 351 request(s) sent`, `CALIBRATION_MISSING x351`, 702 rows in 28 shards, **185.1 s**; err log 0 lines. **Local calls 351 of the 1200 cap; 0 paid.** Sampled peak **3388 MiB**.
- e-stop. `Stop-Process -Id 25404` (finally block of the script): alive False, listeners on 8089 **0**, `nvidia-smi` **`0 MiB`**; PIDs 2832 and 6448 not alive.
- e2. **Goal 2, S6 population check (live; `s6_evidence.py`, `s6_evidence.txt`, read only).** S6 accepted the run's representative table: `route` exit 0, S6 `done`, no `RouterPopulationError`. S5 `dedup_rep` state `828bad64….json`: `stage_hash` = **`sha256:5f6a95174efff7c7de38674f6e16d7d5a9e0ce21acbc57f1aee3ff62a64b5340`**, equal to the hash recomputed from the profile with `flags.rep_hash(FlagsSettings.from_config(cfg))` (the call `cli/compose.py:360` hands to `StorageInputs`), so the check `state.stage_hash != self.rep_stage_hash` (`router/inputs.py:172`) passed. The S5 attempt S6 read and pinned (`inputs.py:164-176`) is **`9899eb737f7b46febe35dfdf950684b8`** (the only `dedup_rep` attempt, committed 2026-11-18T00:27:54Z = the end of `score`). **Limit:** the 7 S6 `router` state records carry only `input_digest` (e.g. `sha256:70123f4e…c6c82`), which hashes the pinned attempt id (`inputs.py:136-143`); neither the rep stage hash nor the attempt id appears verbatim in any S6 state record (search: 0 of 7), and the console report prints neither. So "S6 pinned attempt 9899eb73…" is source-derived (the single committed attempt) plus the matching digest not recomputed: **`not_run`: reading the pin as a stored value, recomputing `input_digest`, the refusal path live (a wrong-sources table).**
- f. `decide --profile … --run-id e4-decide-1` **exit 0**: S8 `done` 7 shards, 1954 rows, 0.5 s; binding answered 351 / queued 351 / repeated 0; **keep 1003, duplicate 122, invalid 2, `doubt:uncertain` 827**; S9 `done` 0.8 s; err 0 lines. **No-op rerun** (same command and run id): exit 0, S8 `resumed` 7 of 7 already committed (0.2 s), S9 `resumed` (0.1 s); err 0. **Goal 4 decide half met.**
- g. `review-export --run-id e4-review-1` **exit 0**: 3 batch files, **20 items** (8 / 8 / 4), 0 already in a batch, 0 unresolved, 0.4 s; err 0.
- h. `python -m curation.apply run --profile .tmp/T-E2E-SMOKE-4/e4-collect.yaml --project-root .` (no `--execute`) **exit 0**: plan `sha256:fb202a0b…7399` (dry run); copy **1003**, quarantine **124**, move/delete/skip 0; checks a, b, c passed, d `not_run` (known T-013a limit); err 0. Listings (`hash_tree.py`) before = after (`cmp` equal) and equal to T-RCON's: `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`, `gt` 2586 `3ed1f48a…`.

**i. Equality with T-RCON-SMOKE** (`data/t-rcon-smoke/` deleted: byte comparison `not_run`; numbers from `tasks/active/T-RCON-SMOKE.md` against `summary_e4.txt`, read from this run's own tables)
| Item | T-RCON-SMOKE | this run | Result |
|---|---|---|---|
| S0/S1, S2, S3, S4, S5 rows (files, shards) | 2249 (14,7), 10098 (28,7), 6422 (18,11), 2976 (10,8), 1237 (2,2) | same | equal |
| S3 keywords text_file | 34 | 34 | equal |
| S5 flags | min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94; six `not_run` | same | equal |
| `score` exit | 4 | 4 | equal |
| S6 bands, rows | 176 / 85 / 742, 1003 | 176 / 85 / 742, 1003 | equal |
| S6 `folder_review` | 476 | 476 (rows with a truthy `folder_review`) | equal |
| S6 warning | `RELATIONS_ABSENT` | `RELATIONS_ABSENT` | equal |
| S7 requests, kinds | 351; own 315, kw 36, cand 0 | 351; own 315, keyword 36 (no candidate kind) | equal |
| S7 rows, `CALIBRATION_MISSING` | 702 in 28 shards, x351 | 702 in 28 shards, x351 | equal |
| S7 `raw_p_present` | median 0.9649, >0.5 302 | median 0.9649, >0.5 302 | equal |
| S8 rows (decisions / review_queue) | 1954 (1127 / 827) | 1954 (1127 / 827) | equal |
| S8 outcomes | keep 1003, dup 122, invalid 2 | same | equal |
| `doubt:uncertain` | 827 | 827 (manifest `uncertain` True 827) | equal |
| removed reasons | NEAR_DUP 116, EXACT_DUP 6, ANIMATED 1, TRUNCATED 1 | same | equal |
| Manifest | 1127 rows, remove 124 | 1127 rows, remove 124 | equal |
| Review export | 3 files, 20 items (8/8/4) | 3 files, 20 items (8/8/4) | counts equal; the items themselves not compared (T-RCON files deleted; the sample is keyed by review run id, T-RCON F1, so a different run id draws a different sample by design) |
| Apply | copy 1003 / quarantine 124 | copy 1003 / quarantine 124 | equal |
| Apply plan id | `sha256:9408cf65…f850` | `sha256:fb202a0b…7399` | differs; T-RCON explained the same kind of difference by apply roots and the manifest bytes (run id, config hash), not re-traced here |
| Input listings | 1160 `1fef30c1…`, 1 `2eaae382…`, 2586 `3ed1f48a…` | same | equal |
**Every recorded count is equal. Unexplained differences: none** in counts. Differences in time only (one run each; dev machine RTX 5070 Laptop GPU 8151 MiB, Windows 11; a measurement, not a claim, R-008):
| Stage | this run | T-RCON-SMOKE |
|---|---|---|
| S0/S1 | 10.9 s | 8.7 s |
| S2 | 231.1 s (PM directory walk and a second worker's tests shared disk and CPU) | 130.7 s |
| S3 | 27.5 s | 22.6 s |
| S4 | 8.8 s | 7.6 s |
| S5 flags | 1.7 s | 1.2 s |
| S6 | 1.1 s | 1.0 s |
| S7 | 185.1 s (351 requests) | 160.6 s |
| `route` process wall | 190.3 s (server start excluded) | not recorded |
| S8 / S9 | 0.5 s / 0.8 s | not recorded |
| `score` process wall | 274.6 s | not recorded |
Peak VRAM (1 s samples, not a measured peak): `score` **2974 MiB** (T-RCON 2974), `llama-server` resident **3232 MiB** (3232), `route` **3388 MiB** (3388); `decide`, `review-export`, `apply` CPU, not sampled. Every stage was slower than in T-RCON-SMOKE (5% to 77%); other load on the machine was not recorded for the later stages, so no cause is claimed. **Worker count:** not printed by any stage report (as T-RCON-SMOKE); source-derived 1 GPU worker (`runtime.gpus: [0]`), S7 requests concurrent through the configured pool (not observed). Per-phase S3 times: `not_run` (stage report has none; unchanged).

**Six sampled items** (the T-RCON-SMOKE items by path prefix; this run's manifest, S6 band and S7 answer from `summary_e4.txt`; images not re-opened, verdicts carry over from T-RCON-SMOKE where the record is equal)
| # | Item | Key | This run (band, S7 raw, manifest) | = T-RCON | Verdict |
|---|---|---|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…jpg` | keep, Nón quai thao + Áo giao lĩnh | partial; S7 keyword 1.00; keep `UNCERTAIN_CONCEPT`, tags Áo giao lĩnh, Nón quai thao | yes | meets target |
| 2 | `Ao_nhat_binh_5day/9a5abfb9…jpg` | keep, Áo Nhật Bình | uncertain; S7 own 0.90; keep `UNCERTAIN_CONCEPT`, tag Áo Nhật Bình | yes | meets target |
| 3 | `Ao_nhat_binh_5day/96af27c1…jpg` (apricot blossom) | None (Hoa mai) | uncertain; S7 own 0.14; keep `UNCERTAIN_CONCEPT`, tag **Áo Nhật Bình** | yes | misses (uncalibrated identity-map answer cannot act; as before) |
| 4 | `004397d6…png` (root, pottery wheel) | None | general_only; no S7; keep, reasons `[]`, tags `[]` | yes | meets target |
| 5 | `t014_animated.gif` | removed | no band; `remove` True `ANIMATED` | yes | meets target |
| 6 | `0522955e…jpg` (root, uniform) | None | no band; `remove` True `NEAR_DUP` (twin kept) | yes | partial (representative swap, T-ROOTFREE Noticed 2) |
4 meet, 1 partial, 1 miss.

**GB written:** `data/t-e2e-smoke-4/` 26 MB; `runs/t-e2e-smoke-4-2026-11-18/` 0.6 MB (server error log 4710 lines); scratch 76 KB. Total about **0.03 GB**.
**Teardown (whole task):** PIDs 16952 (score), 25380 (sampler), 25288 (score probe), 30548 (sampler), 25404 (llama-server), 2832 (route), 6448 (sampler): none alive (`tasklist`, `final_teardown.txt`: 0 matches each); `collect-artifact`, `decide` x2, `review-export` and `apply` ran in the foreground and exited. Port 8089 0 listeners. 07:35:45 `nvidia-smi --query-gpu=memory.used --format=csv` -> `memory.used [MiB]` / `0 MiB`, baseline `0 MiB`; compute apps none. `.secrets/` never touched; no source, `configs/` or Git write.
**Scratch:** `tmp/` removed. Kept (cited, 76 KB): profiles `e4*.yaml`, `copy_profiles.py`, `copy_cal_e4.py`, `run_score.ps1`, `run_route.ps1`, `verify_models.py`, `check_local_only.py`, `hash_tree.py`, `vram_sampler.py`, `show_keys.py`, `s6_evidence.py`, `summary_e4.py` and the copied T-RCON compare scripts. `data/t-e2e-smoke-4/` (26 MB, stored embeddings) **left for the PM** as instructed.

## Completion report
- **Work completed:** rows b to i on main `91c6ee2`; every stage exit 0 (or 4 = `not_run` filters only); no source defect; no key added.
- **Result and evidence:** Steps above; logs `runs/t-e2e-smoke-4-2026-11-18/`.
- **Important changes and reasons:** none in tracked files.
- **Problems, risks and remaining work:** the S6 pinned S5 attempt is not stored readably (only inside `input_digest`); every stage was slower than in T-RCON-SMOKE with no recorded cause; byte equality `not_run` (data deleted).

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What S6 checks and pins | `src/curation/router/inputs.py:126-176` at `91c6ee2`; `cli/compose.py:352-364` | raw | `rep_stage_hash` = `flags.rep_hash(...)`; state refused unless its `stage_hash` equals it; first read pins the attempt, digest includes `attempt_id` | source-verified |
| Rep stage hash and attempt live | `s6_evidence.txt` | raw | recomputed hash = state's; attempt `9899eb73…`; S6 states hold only `input_digest` | experiment |
| llama-server flags | `llama-server.exe --help` (b12329) | raw | ten N171 flags present | source-verified |
| Cache env | `gpu_pass/environment.py:21-30` (T-RCON-SMOKE note) | cited | caches set under the project | source-verified |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked edit. Scratch profiles are T-RCON-SMOKE copies with only `storage.data_root` and `apply.*` roots changed; smoke-only values kept (decision 308); no key added (every mode check passed unedited); `router.reference` absent. The approval gate refused the scratch profile (recorded in Step 0; not bypassed). No retained literal added; `PICK` and `RUN` in `summary_e4.py` are test-only literals in a read-only analysis script.

**`not_run`:** byte comparison with T-RCON-SMOKE (data deleted); review items equality (run-id keyed sample, F1); S3 per-phase times and observed worker count; S6 pin as a stored value, `input_digest` recomputation, and the `RouterPopulationError` refusal path live; `apply` check d; `apply --execute`; calibrated S7; agent judging; images of the 6 items not re-opened.

**Noticed, not done**
1. S6 records neither the rep stage hash it checked nor the S5 attempt it pinned in a readable field (only `input_digest`), so goal 2's "pinned attempt" cannot be read back from the run.
2. PowerShell `Start-Process -PassThru -NoNewWindow` returns no `ExitCode` unless `$p.Handle` is read first (fixed in `run_route.ps1`; `score` exit read from the log).
3. `tool_guard` blocks `python -` stdin and variable command names; `python -I` ignores `PYTHONPATH`.

## Handoff
- **Current status:** T-E2E-SMOKE-4 done and torn down on main `91c6ee2`. `score` exit 4 (filters `not_run` only), probe all `resumed`; `collect-artifact` 0; local-only PASS; `route` 0 (S6 accepted the representative table, 351 local calls, 0 paid); `decide` 0, probe all `resumed`; `review-export` 0 (20 items); apply dry run 0 (1003 / 124, inputs untouched). VRAM `0 MiB` = baseline, no process left.
- **What was already done:** every count of T-RCON-SMOKE reproduced (S0 to S9, review, apply); S6 rep stage hash `sha256:5f6a9517…5340` checked, S5 attempt `9899eb73…` (single committed attempt; pin not stored readably); wall times, peaks 2974 / 3232 / 3388 MiB (equal), all stages slower than T-RCON-SMOKE with no cause claimed.
- **What the next agent must do:** (PM) decide whether S6 should store the checked rep hash and pinned attempt readably; reuse or delete `data/t-e2e-smoke-4/` (26 MB; T-AESTHETIC may reuse its embeddings).
- **What must not be repeated:** do not rerun `score`/`decide`/`route` on `data/t-e2e-smoke-4/` expecting new numbers (resume no-op); do not read the 1003 keeps as verified (identity-map S7, smoke values); do not compare these times as a benchmark.
