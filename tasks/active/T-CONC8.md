# T-CONC8: live Haiku concurrency test, max_concurrency 4 vs 8

## Task brief

- **Task name:** T-CONC8 (kind: run). R-006, R-008, R-031; decisions 384, 382, 88, 296.
- **Responsible role:** run agent (Claude Code, worktree `conc8`, branch `conc8`, base `b4afc71`).
- **Expected output:** per run wall time, calls/s, HTTP 429 count, retries, other errors; per-image agreement between the 4 and 8 runs; the new ledger total. Scope: `.tmp/conc8/`, `runs/conc8/`, this file. No `src/` or `configs/` change.
- **Constraints:** `.secrets/` never opened (the project client loads the key); no commit; at most 200 Haiku calls (decision 382: at most 20% over, recorded); no GPU (no `gpu_preflight`, no `nvidia-smi` needed: the run is HTTP only).
- **Trivial:** no. Step 0 below; user-approved scope (decision 384), so work continues.

## Step 0

1. **Unknowns and failure modes.** (a) S7 proper needs an S6 queue (S0-S6 need the GPU in S2): it cannot run on 100 arbitrary images without a GPU. (b) A 429 without `Retry-After` is final and trips the circuit breaker for the client's life (`retry_429_without_retry_after: false`): the rest of the run would come back unsent. (c) The answer store keys on the question, not on concurrency, so a rerun of the same queue through S7 would make 0 calls. (d) Order effects (warm connections, provider-side load) between run 4 and run 8.
2. **Questions (settled, not blocking).** Q1 which entry point: the pipeline's `VlmClient.dispatch` (what S7 calls, decision 296) driven by a scratch script that builds `VlmRequest`s with the pipeline's own `concept_prompt`; the stage's answer store is not in this path, so every call is fresh. Q2 where is the cap enforced: one shared ledger `vlm-budget-conc8` with `budget_calls.cloud_claude: 210` (200 + the 5% for one smoke call and probe/retries; any overrun beyond 200 is recorded here).
3. **Plan.** Overlays `runs/conc8/c4.yaml` and `c8.yaml` (differ only in `max_concurrency`) -> one-image smoke (1 call) -> run 4 -> run 8 (same 100 images seeded from `dataset/real_dataset/`, read in place, same prompt, model, image size) -> compare. Done check: both result JSONs exist and the ledger count is at or under the cap.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where is the per-backend limit created | `src/curation/vlm/client.py:152-154` | raw | one `BoundedSemaphore(max_concurrency)` per backend; `Dispatch._submit` (`client.py:1210-1230`) also caps in-flight per backend at `max_concurrency` | source-verified |
| Value read and validated | `vlm/settings.py` (`max_concurrency`), `profile/model.py` min 1 | summary (brief) | the overlay value reaches `BackendSettings.max_concurrency` (printed by `.tmp/conc8/check_profiles.py`: 4 and 8) | experiment |
| Answer cache keyed by | `docs/stages/S7-vlm.md` "Answer store" (line 42) | raw | `ask_key` = prompt, content id, image size/resample, role, backend identity; concurrency and budget are NOT in it. The store belongs to the S7 stage; `VlmClient` itself has no cache | documented |
| Call counting | `docs/stages/S7-vlm.md` line 35; `vlm/ledger.py` `CallLedger.count/admit` | raw | every attempt (probe and retry included) is a ledger object under `<data_root>/<budget_ledger>/calls/` before it is sent; over `budget_calls` the client refuses (`BudgetExhausted`), so the cap is enforced by the pipeline | documented, source-verified |
| 429 handling | `client.py:965-1000`, `docs/stages/S7-vlm.md` line 34 | raw | 429 with `Retry-After`: retried up to `retries.max`, wait capped by `max_retry_after_s`; 429 without it is final (`QuotaExhausted`) and stops the backend | source-verified |
| Dispatch path of S7 | `client.py:342`, `Dispatch` (1083-1255) | raw | S7 feeds `VlmClient.dispatch`; `run` is the same over a list | source-verified |
| Run guide for S7 on a chosen set | `docs/execution.md` (modes), `docs/gpu-execution.md` | raw | `route` mode (S6+S7) needs fitted router values and an S2 GPU pass; no mode runs S7 on a bare image list | documented |

## Steps

1. Read docs, `client.py`, `stage.py`, ledger and transport; found S7 proper needs S0-S6 (GPU), so the pipeline's `VlmClient.dispatch` is driven directly. Next: overlays and driver.
2. Overlays `runs/conc8/c4.yaml`, `c8.yaml` (diff: `max_concurrency` only); `drive.py`, `compare.py` under `.tmp/conc8/`. Worktree has no `.secrets/` (Git-ignored): the driver passes the main checkout as the settings' `project_root` so the project's own key loader reads the key there (never opened by me). Gate check printed `REFUSED: no approval manifest conc8.json` only (accepted, decision 384). No GPU used; `nvidia-smi` not needed.
3. Smoke (1 call): HTTP 200, ledger 1, answer D for a Bến Thành market image, warnings `PARAM_UNSUPPORTED output.strict` and `SCORING_FALLBACK` (documented, N127).
4. Run 4 then run 8 (order as briefed; not alternated). Results below.

## Result

| max_concurrency | wall s | calls/s | HTTP 429 | retries | other errors | peak in flight | latency p50/p90 ms |
|---|---|---|---|---|---|---|---|
| 4 | 56.56 | 1.77 | 0 | 0 | 0 (100 x HTTP 200, 100 `ok`) | 4 | 2032 / 2625 |
| 8 | 27.69 | 3.61 | 0 | 0 | 0 (100 x HTTP 200, 100 `ok`) | 8 | 1954 / 2750 |

- Speed-up 2.04x (wall 56.56 s to 27.69 s), about linear in the width; per-call latency did not grow at 8.
- Calls: 1 smoke + 100 + 100 = 201 ledger objects (the 1 over 200 is the smoke call; decision 382 allows up to 240). Ledger total about 19,880 + 201 = about 20,081 of 50,000.
- Agreement (`runs/conc8/compare.json`), 100 images: same choice 99/100 (the one difference: `Non_la_ao_ba_ba`, D vs C, both "present"); the share of present letters (C+D of the verbal confidence vector, raw and uncalibrated) differs by 0.0019 on average, at most 0.05, none above 0.05; the whole confidence vector is identical on 71 images, max single-letter difference 0.71 (that same C/D flip). The model is not deterministic under the API (no sampling control on this API version), so a few differences are expected at any width; the choice counts are A8/B0/C4/D88 at 4 and A8/B0/C5/D87 at 8.
- Verdict: 8 works on this key (no 429, no retry, no error in 100 calls) and is about 2x faster. Not shown: the ceiling (no 429 at 8, so 16 or more is untested), a longer run, a different time of day. Order effect: not tested (4 then 8); the unchanged per-call latency makes a provider-side warm-up or load explanation of the 2x unlikely, but it is not excluded.
- Backoff behaviour of the pipeline under 429: not observed (no 429); the documented rule (429 with `Retry-After`: retried up to `retries.max`; without it: final, breaker trips) is unchanged and untested live.

## Configuration impact / audit

No `src/` or `configs/` change and no profile key added: the config sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and digest pins are not affected; no test was run. Operational values used: `vlm.backends.cloud_claude.max_concurrency` (4 / 8, validated min 1, `profile/model.py`; overridden by the overlays, refusal path is the existing test), `vlm.budget_calls.cloud_claude` 210 (cap enforced by the ledger), `vlm.budget_ledger`, `storage.data_root` (under the project root). Driver literals (`seed` 8, 100 images, dataset path) are test-only scratch values.

## Noticed, not done

- Worktrees have no `.secrets/`; a live run from a worktree needs the main checkout's key path (done only in the driver's settings object).
- `drive.py` reads `client._ledger` (private) for the count; a public ledger count accessor would avoid that.

## Handoff

- **Current status:** done; the run is finished and nothing is running.
- **What was already done:** smoke, run 4, run 8, comparison, run record draft (`runs/conc8/run-record-draft.md`).
- **What the next agent must do:** PM records decision 384 as applied and the ledger (+201); decide whether to set `max_concurrency: 8` in profiles; optionally test 16 under a new budget.
- **What must not be repeated:** the 201 paid calls; the images are in `runs/conc8/images.json` (seed 8).

## PM acceptance (2026-11-20)

- Accepted by the PM from the task file and `runs/conc8/compare.json`; the result files and the image list were copied to the main checkout's `runs/conc8/` before the worktree was removed.
- Profile default for `max_concurrency` unchanged: changing it is the user's choice.
