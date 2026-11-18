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
(none yet; Step 0 only)
