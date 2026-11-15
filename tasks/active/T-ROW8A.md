# T-ROW8A: local llama-server S7 smoke (about 50 calls) on the dev GPU

Plan row 8, phase A. Decisions 187, 188 (about 50 local calls, a smoke of the local path, not a calibration), 225 (dev-GPU job while the user is away), 89 (`vlm.image_max_side` 1024), 85 (VRAM before and after). R-006, R-033, R-034, R-040. Facts map: tasks/active/T-ROW8SCOUT.md.

## Brief header

- **Goal:** one `route` run of the S7 stage against the local `llama-server` (Qwen3.5-4B GGUF of `models/README.md`) on the dev GPU, at most 50 VLM calls, on a scored scenario of the canonical data root; record the answers, the call count, timings, peak VRAM and the teardown.
- **Done check:** the run record shows at most 50 local calls and 0 paid calls; a sample of 10 answered pairs is opened (image, prompt, answer, probability) with a per-item verdict; the server is stopped by recorded PID, its port is free and VRAM is back to the recorded baseline.
- **Scope:** a scratch profile under `.tmp/T-ROW8A/` (Git-ignored) extending the dev profile and the fitted file; run outputs under the canonical `data/` and `runs/row8a-*`; this task file.
- **Out of scope:** any paid call (the Haiku phase is T-ROW8B); any source or tracked config edit (report config drift under `Noticed, not done`); `apply --execute`; adopting any value into `configs/curation.dev.fitted.yaml`.
- **Run limit:** about 90 minutes; one GPU job at a time; the PM tells the GPU peer before and after.

## Configuration impact

Scratch-only values: `vlm.backends.main.base_urls` (loopback URL and the port you start the server on), `vlm.backends.main.model.revision` (the pin in `models/README.md`), `vlm.budget_calls.main: 50`, `vlm.stage.chunk_requests` and `vlm.stage.calibration_artifact` (the identity map from `curation.fit collect-artifact`, per docs/run-guide.md), `vlm.image_max_side: 1024`, `data_root` the canonical `data/`. No tracked value changes.

## Step 0 (2026-11-15; read-only work so far: profile loads, `nvidia-smi` baseline; no server, no GPU job, no run)

Read: skill `gpu-live-run`, T-ROW8SCOUT, N171, `docs/run-guide.md` (route, collect-artifact), `docs/stages/S7-vlm.md`, dev example and fitted profiles, `curation --help`, gate `check --help`, `collect-artifact --help`, `models/README.md` pin. Baseline now: `nvidia-smi` 0 MiB of 8151, no compute app; `data/t022b-cal/vlm-budget` absent (the ledger starts at 0 for `main`); port 8089 has no listener.

**Unknowns.** (1) Whether the S0-S5 stage hashes of `data/t022b-cal` (made with the T-REBUILD-SC profile, 14 sources, worktree fitted file) still match my one-source profile; unverifiable without running; a mismatch would refuse or recompute upstream stages (a GPU job I did not plan). (2) `n_queued` of S7 is known only after S6. (3) Five sentinels that `route` reads (below).

**Scenario and why.** `sc-6333676d054a2b1b`, kind `wrong_folder`, 936 images, root `data/t022b-cal/ground_truth/sc-6333676d054a2b1b/crawl-b4f1978a2ae44a9e`. It is scored (S0-S5 state present, the rebuild smoke of 2026-11-15, peak 2872 MiB), is the smallest self-contained one-source scenario, and its labels name which images sit in a wrong folder, so a present/absent answer has a known truth for the 10-pair review. Not a gold_baseline (1374 rows with 438 non-images). Data root `data/t022b-cal` (canonical `data/`), run ids `row8a-collect-1` and `row8a-route-1`, logs under `runs/row8a-route-1/`.

**Scratch profile** `.tmp/T-ROW8A/row8a.yaml` (SHA-256 `bfc405ca4e62516624267182147fdad4a57d7532ebcbfebfea485a47aad32ad9`; `extends: ../../configs/curation.dev.fitted.yaml`, `purpose: smoke`) and `row8a-collect.yaml` (SHA-256 `35907d66…4d68`; only for `collect-artifact`, whose `--name` must differ from the profile's own `calibration_artifact`). Values set: `input.sources` = the scenario above; `storage.data_root: data/t022b-cal`; scratch `.tmp/T-ROW8A/scratch`; resource, path and runtime fills copied from the T-REBUILD-SC scratch (smoke values of `curation.dev.smoke.yaml`); `vlm.backends.main.base_urls: ["http://127.0.0.1:8089/v1"]`; `model.revision: e87f176479d0855a907a41277aca2f8ee7a09523` (`models/README.md:57`); `timeout_s 60`, `retries {max 2, backoff_s 1.0, max_retry_after_s 30, jitter 0.25}` (the T-REBUILD-SC smoke values); `vlm.budget_calls {main: 50, cloud_claude: 0, cloud_gemini: 0}` (paid backends cannot start); `vlm.stage {chunk_requests: 50, calibration_artifact: vlm_collect.json}`; `vlm.image_max_side` 1024 and `max_concurrency` 1 inherited (decision 89, dev example). `python -m curation.profile .tmp/T-ROW8A/row8a.yaml --project-root . --mode route` now prints `accepted at route level` (no sentinel the mode reads). **It first refused with five sentinels; I filled them with smoke-only values the PM must approve (question 1):** `vlm.image_resample: LANCZOS` (a `PIL.Image.Resampling` name, `vlm/images.py:131`), `vlm.keyword_verification.form: per_keyword_calls` (the only form the code accepts, `stage_settings.py:56`), `vlm.keyword_verification.p_min: 1.0` (inert: a collection run gives no probability, so nothing can pass it; not a threshold), `vlm.roles.scorer.sampling.seed: 0` and `vlm.roles.keyword_scorer.sampling.seed: 0` (temperature 0).

**Commands** (env `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src`, `TEMP`/`TMP` under `.tmp/T-ROW8A/`, `PY=.venv/Scripts/python.exe`; flags read from each `--help`):
1. Gate: `$PY -B tools/agent-workflow/run_approval_gate.py check --run row8a-route-1 --profile .tmp/T-ROW8A/row8a.yaml` (flags `--run --profile` read from `--help`); expected `REFUSED: no approval manifest`, quoted; not bypassed. Substitute: the SHA-256 above is recorded here.
2. `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `--query-compute-apps=pid,process_name,used_memory --format=csv` (baseline; wait if a peer holds the GPU, standing rule S07). The PM tells the GPU peer first.
3. Server (a script `.tmp/T-ROW8A/start_server.py` in project Python; no `psutil` in the venv, so children are read with `Get-CimInstance Win32_Process` by parent PID): `models/llama.cpp-b12329-win-cuda/llama-server.exe -m models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf --mmproj models/qwen3.5-4b-gguf/mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0` (N171 "Server flags of the smoke", read from this build's `--help`; I will re-check each flag with `llama-server.exe --help` before launch and stop if one differs), stdout and stderr to `.tmp/T-ROW8A/server.log`, `TEMP`/`TMP` under `.tmp/T-ROW8A/`. Wait for `GET /health` or the log's listening line (bounded, 120 s). PID and child PIDs written to `.tmp/T-ROW8A/server.pid` and `server.children`; file hashes of the model files compared to `models/README.md` (SHA-256 of 1.94 GB plus 0.67 GB) before launch.
4. `$PY -B -m curation.fit collect-artifact --profile .tmp/T-ROW8A/row8a-collect.yaml --project-root . --run-id row8a-collect-1 --name vlm_collect.json` (CPU; writes `data/t022b-cal/vlm_collect.json`).
5. `$PY -B -m curation route --profile .tmp/T-ROW8A/row8a.yaml --project-root . --run-id row8a-route-1` (S6 on CPU, S7 over HTTP; output to `runs/row8a-route-1/route.out`); read back `vlm_calls` rows, the ledger object count under `data/t022b-cal/vlm-budget/calls/` and the stage summary.
6. Sample 10 `vlm_calls` rows (spread over statuses and the highest and lowest `p_present`), open the original at its sent size (681x1024 style, per N171's rule), the prompt text, the raw answer and probability; verdict per pair against the scenario labels.

**Queued pairs and the cap.** `n_queued` is unknown until S6 ran; with `max_calls_per_cluster: 1` and 936 images the queue is at most one request per cluster, so I expect it well above 50 (an estimate, not measured). The cap: the ledger counts every attempt (probe and retry included) before sending and deletes its own object and refuses over `main: 50` (`docs/stages/S7-vlm.md`, "Budget"); `max_concurrency 1` means waves of one request, so it stops at exactly 50 attempts, prints `not_run: stopped: ...` and exits 4 (a documented outcome, not a failure). The queue is priority-ordered, so the 50 pairs are the highest-priority clusters, not a random sample: the sample says nothing about the whole scenario. Calls above 50 are impossible by the ledger; paid calls are 0 (`cloud_claude: 0`, no role binds to it, no `.secrets/` read).

**Teardown (also after failure).** Stop the server by the recorded PID with `Stop-Process -Id <pid>` then each recorded child PID; confirm with `Get-CimInstance` that no process with a recorded PID or the server path remains; confirm port 8089 has no listener (`netstat -ano`); `nvidia-smi` within 64 MiB of the baseline (0 MiB) and no compute app. Remove `.tmp/T-ROW8A/` except `row8a.yaml`, `server.log` excerpt and the small reports cited here.

**Risks.** The `route` code path against a live local backend has never run in this repository (the only live S7 evidence is the 3-image client smoke of N171), so a code defect is plausible: I stop and report with file:line, no source fix. The first-run `llama-server` may warn about image tokens (N171, `--image-min-tokens 1024` not applied). Writes: `data/t022b-cal/vlm-budget/`, `vlm_collect.json`, S6/S7 state and tables, `runs/row8a-*`; none is an image, a fit input or the fitted file.

**Questions (ranked).**
1. Approve the five smoke-only values above (`image_resample: LANCZOS`, `form: per_keyword_calls`, `p_min: 1.0`, both seeds 0)? They are labelled "PM decision pending user review"; `tasks/STATUS.md` is PM-owned, so the PM records them.
2. `sc-6333676d054a2b1b` (`wrong_folder`) as the scenario, or another scored one (a `merged_folders` scenario for multi-keyword concepts)?
3. May the run write `data/t022b-cal/vlm-budget/` and `vlm_collect.json` into the calibration store (new files only, no existing file touched)?

**Finish line.** The run record shows at most 50 local calls and 0 paid calls; 10 pairs opened with verdicts; server stopped by PID, port free, VRAM at the baseline.

## Steps

- **Gate (quoted, exit 1):** `REFUSED: no approval manifest row8a-route-1.json: record it after the user approved the profile`; not bypassed. Profile SHA-256 at the run (14 sources, see deviation): `0b595e179254b81a2375deb0b75e754eae12d07b88954cb7e3b063d3c5e6abaf`; first (one-source) profile `bfc405ca…ad9`.
- **Preflight:** `nvidia-smi` 0 MiB / 8151, no compute app; every flag of the N171 command found in `llama-server.exe --help` (`-m`, `--mmproj`, `--host`, `--port`, `-ngl`, `-c`, `-np`, `--reasoning`, `--no-webui`, `--cache-ram`); model SHA-256 equal to `models/README.md` (`79aa0b58…59463`, `cd88edcf…1f864`).
- **Server:** `.tmp/T-ROW8A/start_server.py`, PID 12660 listening on 127.0.0.1:8089 (health 200), no child process (the listener is the recorded PID itself); VRAM 3232 MiB resident.
- **collect-artifact** `row8a-collect-1`: exit 0, `data/t022b-cal/vlm_collect.json` (2 keys).
- **Route 1 (`row8a-route-1`, one-source profile): exit 0, 931 queued, 0 sent, `IMAGE_READ_FAILED` x931 (0 budget used).** Cause: the store's dedup clusters are cross-scenario (the 14 scenarios are copies of one gold set), so a cluster representative is often from another scenario (`source_id sc-098e622c3ce122e1`), whose root the one-source profile does not list. Profile-only fix: all 14 sources (copied from T-REBUILD-SC `reb-score.yaml`); no source edit. **Deviation:** the 50 calls are therefore not restricted to `sc-6333676d054a2b1b` (the pairs below are `own` requests whose representative is from `sc-098e622c3ce122e1`, `merged_folders`).
- **Route 2 (`row8a-route-2`, 14 sources, guard on upstream state files): no S0-S5 file changed (guard silent; unknown 1 resolved: the stage hashes match).** S6: 72 shards, bands partial 108, uncertain 823. S7: `not_run: stopped: BUDGET_EXHAUSTED; 17 chunk(s) not run, 51 request(s) sent`; exit 4 (documented); 49.7 s wall; peak 3386 MiB total (resident 3232 at start); log `runs/row8a-route-2/route.out`, VRAM samples `vram.txt`.
- **Call count:** 50 `vlm_calls` rows with `attempts_sent` 1 (all `own`, none retried, 0 `attempts_sent` > 1), 50 `release: id` lines in `server.log` (50 requests served), 0 provider other than `openai_compatible`, 0 paid calls (`cloud_claude: 0`). All 50 rows: `status unadjudicated`, `CALIBRATION_MISSING` (expected with the identity map), `raw_p_present` and `p_a..p_d` present (mode `score_first_token`); one `IMAGE_FORMAT_CHANGED` warning (transparent image sent as PNG). **Discrepancy, unexplained: the ledger holds 51 objects (`data/t022b-cal/vlm-budget/calls/openai_compatible/4a7c11a7913f653e/`) and the S7 summary says 51 sent, while 50 requests reached the server.** `docs/stages/S7-vlm.md` says a client over the budget deletes its own object; one survived. `ledger.py` not read (out of scope); possible defect, `unverified`: a later run starts at 51 of the `main` budget.
- **Teardown:** `Stop-Process -Id 12660`; no child; process gone; no LISTENING on 8089; `nvidia-smi` 0 MiB (baseline 0) and no compute app; no process of mine remains.

### Ten answered pairs (`runs/row8a-route-2/sample.json`, `sample-sheet.png`; chosen at 10 even ranks of the 50 by `raw_p_present`; prompt `concept_visibility_abcd_v0`, concept words = folder name; image sent = the client's `image_max_side 1024` rule; sheet thumbnails are 300 px, the sent size is in the table)

| # | folder | sent size | p A/B/C/D | verdict |
| --- | --- | --- | --- | --- |
| 0 | Ho_Chi_Minh_City_skyline | 683x1024 | .002/.000/.013/.985 | meets target: night skyline |
| 1 | Chọi_trâu | 1024x576 | .002/.001/.012/.986 | meets target: two buffalo butting |
| 2 | Xe_xích_lô | 1024x683 | .002/.002/.028/.968 | meets target: cyclo on a street |
| 3 | Ấm_tích | 960x960 (WebP re-encoded) | .003/.002/.039/.956 | meets target: teapot and cups |
| 4 | Làm_gốm | 1024x576 | .005/.002/.017/.977 | meets target: hands on a potter's wheel |
| 5 | Ho_Chi_Minh_City_skyline | 820x511 | .007/.002/.050/.941 | meets target: skyline |
| 6 | Làm_gốm | 1024x688 | .007/.003/.040/.949 | meets target: woman shaping a pot |
| 7 | Ho_Chi_Minh_City_skyline | 626x352 | .012/.002/.067/.919 | meets target: skyline |
| 8 | Ho_Chi_Minh_City_skyline | 1024x622 (from 6000x3644) | .013/.003/.057/.927 | meets target: skyline |
| 9 | Ho_Chi_Minh_City_skyline | 1024x634 (from 2048x1268) | .052/.009/.325/.613 | partial: right direction, skyline small and distant, D only .61 |

Reading (a smoke, not a quality claim): 9 of 10 meet, 1 partial, 0 miss; but all 50 asked pairs are `own` requests on mostly clean images, so this shows the local path works end to end and says nothing about absent or wrong-folder discrimination or about calibration. Latencies 250-625 ms per request (single slot; no throughput claim). The pairs are not a random sample (priority ties, cluster order); the 10 are spread by probability rank, so they are an upper-tail view of the 50 (the lowest ranks were not sampled).

## Completion report

**Behaviour:** the local S7 path (S6 router, then S7 over HTTP to `llama-server` Qwen3.5-4B Q2_K_XL, 14-source profile, identity-map calibration) ran end to end on the dev GPU; 50 requests served, stopped by the budget, exit 4 as expected. Dev smoke only (`purpose: smoke`): nothing enters a fit, a threshold or `configs/curation.dev.fitted.yaml`.
**Commands and tests:** as in Steps; no test suite (a run task). `not_run`: `decide`, `review-export`, `apply`, any paid call.
**Changed files:** none tracked. New untracked: `data/t022b-cal/vlm-budget/`, `data/t022b-cal/vlm_collect.json`, S6/S7 state and tables under `data/t022b-cal/`, `runs/row8a-route-1/`, `runs/row8a-route-2/`; scratch kept in `.tmp/T-ROW8A/` (`row8a.yaml`, `row8a-collect.yaml`, three small scripts, `server.log` 75 KB).
**Open issues / Noticed, not done:** (1) ledger 51 objects against 50 requests served (above); (2) `route` over a one-source profile queues cross-scenario representatives it cannot read (`IMAGE_READ_FAILED` x931, retryable, 0 calls): a scenario-scoped S7 needs either all sources listed or a source filter (design question for the PM); (3) route-1 left 931 unadjudicated rows in the shard store under the same stage hash (route 2 recomputed them: the 1031 rows in the store are partly stale); (4) the `data/t022b-cal` state now holds route state, so a later calibration run on this root starts from them.
**Configuration audit:** no tracked config changed. Scratch values and their class: `base_urls`, `revision`, `budget_calls`, `chunk_requests`, `calibration_artifact`, `image_max_side` (inherited), `max_concurrency` (inherited), `timeout_s`, `retries`: `configurable` (profile values); five smoke-only sentinels filled with PM approval (`image_resample LANCZOS`, `form per_keyword_calls`, `p_min 1.0`, seeds 0): `configurable`, approved for this scratch profile only. No literal added to source.

**Current status:** run finished, server stopped, VRAM at baseline.
**What was already done:** collect-artifact, two route runs, 50 calls, 10 pairs opened, teardown.
**What the next agent must do:** PM decides on the ledger discrepancy (read `ledger.py`) and on a scenario-scoped source setup before any larger collection or the Haiku phase (T-ROW8B).
**What must not be repeated:** do not rerun `route` with the one-source profile; do not treat these 50 answers as calibration or as a quality result.


## Handoff
