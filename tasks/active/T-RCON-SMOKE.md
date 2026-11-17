# T-RCON-SMOKE

End-to-end GPU smoke of main `99f8855` (merges of T-RESOPT-CONCEPTS and T-REFFALLBACK) on the T-014 scenario, compared with T-ROOTFREE-SMOKE. Smoke only, uncalibrated: nothing here enters thresholds, calibration or evidence.

## Brief header

- Kind: run. R-IDs: R-001, R-031, R-040 (decisions 85, 88, 292, 296, 297, 307, 308).
- **Goal:** rerun the T-ROOTFREE-SMOKE chain (rows b to i) on `99f8855` into a new data root; (1) S3 data files byte-equal; (2) S6 and later equal with `router.reference` absent; (3) review batch files byte-equal; (4) S3 wall and per-phase times, peak VRAM per stage, worker count, no process left; (5) `score` and `decide` no-op reruns all `resumed`.
- **Done check:** every goal run or `not_run` with a reason; VRAM at baseline (quoted); no process left (PIDs); equality table with every difference explained; GB written; scratch removed except cited reports; `## Handoff`.
- **Scope:** scratch `.tmp/T-RCON-SMOKE/`, outputs `data/t-rcon-smoke/`, logs `runs/t-rcon-smoke-2026-11-18/`, this file. No source, `configs/` or Git write.
- **Out of scope:** source fixes (a defect stops the stage and is reported), `apply --execute`, agent judging, calibration.
- **Run limit:** local VLM only, 0 paid calls, `route` cap 1200 (as T-ROOTFREE-SMOKE); one GPU job at a time; stop after `score`.
- **Step budget:** about 60 tool calls. **Trivial:** no.

### Research required before code
None: no code. `--help` of every `python -m curation` subcommand and of `llama-server` is read before use.

### Configuration impact
None in tracked files. Scratch profiles only: verbatim copies of the T-ROOTFREE-SMOKE profiles (decision 308 accepted their smoke-only values) with only `storage.data_root` and the three `apply.*` roots changed. No key added: the three new keys are inherited (below).

## Step 0 (2026-11-18; read-only so far: reads, profile copies, `curation.profile` checks, gate check, `nvidia-smi` read. No stage run, no GPU job, no data written)

**Profiles** (`.tmp/T-RCON-SMOKE/`, written by `copy_profiles.py`: string replace `data/t-rootfree-smoke/` -> `data/t-rcon-smoke/`, `extends: rf` -> `extends: rc`, one header line added; T-ROOTFREE-SMOKE files untouched, their SHA-256 still equal the T-ROOTFREE Step 0 record)
| File | Source | Use | Resolved hash (`curation.profile --mode`, exit 0) | File sha256 |
|---|---|---|---|---|
| `rc.yaml` | `rf.yaml` | `score` | `sha256:fcb45a168d28c4497d690b3e36b1955bf70b33d1fd81baf0bd7795a304ee0f26` | `743152ab3b1141da5a08a375c237ed93facb3da84ca4247fb7f929e4eaf3c562` |
| `rc-route.yaml` | `rf-route.yaml` | base | n/a | `c1b4fad390e7a41f651b56cf2147cbd302b195e6a89b1780d446158bd18f7041` |
| `rc-collect.yaml` | `rf-collect.yaml` | route, decide, review-export, apply (all four exit 0) | `sha256:cccf4088836469e83313c5d2602cc63d50ee62ac52f5d0eed849e53fa43b3982` (route) | `19a67062456de1e88851c820097e565489961b6186d52f4e05c53909e00f9fa5` |
| `rc-collect-fit.yaml` | `rf-collect-fit.yaml` | `fit collect-artifact` | `sha256:9c9c8ff9ecf3c5419229cf30d27638f8e2f73f8c17b10f19c4e2a914068e5358` | `b9a029faa8f11a2fb96cf1750002c67909981b5604b7164b06569a64828a3429` |

**Profile diff vs T-ROOTFREE-SMOKE** (`diff`, header line aside): `storage.data_root` `data/t-rootfree-smoke/work` -> `data/t-rcon-smoke/work`; `apply.{output_root,quarantine_root,journal}` -> `data/t-rcon-smoke/…`; `extends` renamed. Nothing else.
**New keys: none refused, none added.** Every mode check passed unedited. Resolved (`show_keys.py`, `Config.get`): `concepts.run = {compute gpu, cpu_processes 1, score_block 1024, shard_timeout_s 900, worker_stop_s 30, overlap true, parent_threads 2}`, `review.run = {workers 2, read_ahead_batches 1}`: inherited via `rc.yaml -> configs/curation.dev.smoke.yaml -> configs/curation.dev.example.yaml:65,99` (the values the brief names). `router.reference`: **absent** (`KeyError`), so references stay off (decision 292). Helpers copied verbatim: `vram_sampler.py`, `check_local_only.py`, `hash_tree.py`, `verify_models.py`; `copy_cal_rc.py` = `copy_cal_rf.py` with the target root replaced (source `data/t022b-cal/router_calibrator.json`).
**Gate:** `run_approval_gate.py check --run t-rcon-smoke --profile .tmp/T-RCON-SMOKE/rc-collect.yaml` -> `REFUSED: no approval manifest t-rcon-smoke.json: record it after the user approved the profile` (exit 1; known for scratch profiles; not bypassed). File hashes above stand in.
**Preflight read (now):** RTX 5070 Laptop GPU `0 MiB, 8151 MiB`, no compute app; port 8089 no listener; `data/t-rcon-smoke` does not exist; D: 151 GB free. Model SHA-256 recomputed at the go (`verify_models.py`, row b; gguf, mmproj, `llama-server.exe` at row d) against the T-ROOTFREE d1 record.

**Comparison base: `data/t-rootfree-smoke/work` still exists**, so goals 1 and 3 are byte comparisons. S3 files sit in `shards/<hash>/<stage>/<attempt uuid>/`; the shard and attempt names may differ, so the compare script matches per S3 stage (`concepts`, `concept_text`, `concept_stats`, `concept_scores`, `concept_health`) the sorted multiset of (file name, SHA-256) of every Parquet/JSON payload, excluding `registry/state`; review: `review/<run>/batch-{1,2,3}.{parquet,png}` by name.
**T-ROOTFREE-SMOKE numbers** (its rows b to i): S0/S1 2249 (7); S2 10098 (7); S3 6422 rows (11), text_file 34, 30.2 s (no per-phase times recorded then); S4 2976 (8); S5 1237 (2), min_side 9, aspect 3, nsfw 6, ai_metadata 94; peak VRAM score 2974 MiB, route 3388 MiB, server 3232 MiB; S6 1003, general_only 176 / partial 85 / uncertain 742, `folder_review` 476, `RELATIONS_ABSENT`; S7 351 sent (own 315, kw 36, cand 0), 702 rows; S8 1954 rows, keep 1003 / duplicate 122 / invalid 2, `doubt:uncertain` 827, `REVIEW_BUDGET_EXCEEDED` 1; removed NEAR_DUP 116, EXACT_DUP 6, ANIMATED 1, TRUNCATED 1; review-export 3 files, 20 items; apply plan `sha256:253bd200…8827`, copy 1003 / quarantine 124; listings `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`, `gt` 2586 `3ed1f48a…`.

**Unknowns and risks**
| Risk | Path |
|---|---|
| S3 overlap reorders writes: equal rows but different Parquet bytes (row order, row groups) | byte compare first; on a mismatch compare sorted rows and report the byte difference as a finding, not explained away |
| Shard or attempt directory names carry the config hash, so paths differ | match per stage by file name + SHA-256 (above) |
| S7 local VLM answers are not bit-stable across runs (GPU nondeterminism) | compare request set and counts; per-answer differences counted and reported; S8 counts checked against them |
| Review export PNG bytes depend on rendering library state | compare Parquet and PNG separately; a PNG-only difference reported with a pixel compare |
| Source defect at a stage | stop, record command, exit code, traceback tail, repro |
| Peer GPU sessions | baseline must read 0 MiB; else wait and recheck every 10 min, never kill |

**Questions (ranked; proposal in brackets)**
1. No new keys: all three resolve through `extends` to the `curation.dev.example.yaml` values the brief names. [Approve; nothing added.]
2. Byte equality per S3 stage as a multiset of (file name, SHA-256), ignoring shard and attempt directory names and state records. [Approve.]

**Rows** (env `.venv`, `PYTHONPATH=src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` `.tmp/T-RCON-SMOKE/tmp`; logs, PIDs, VRAM samples in `runs/t-rcon-smoke-2026-11-18/`)
- b. `verify_models.py`; `nvidia-smi` baseline; `python -B -m curation score --profile .tmp/T-RCON-SMOKE/rc.yaml --project-root . --run-id rc-score-1` with `vram_sampler.py`; S3 wall and per-phase times from the stage report, worker count; teardown check; **STOP and report**; then the resume probe (same command, every shard `resumed`).
- c. `copy_cal_rc.py`; `python -B -m curation.fit collect-artifact --profile .tmp/T-RCON-SMOKE/rc-collect-fit.yaml --project-root . --run-id rc-collect-1 --name vlm_collect.json`; `check_local_only.py` PASS.
- d/e. `llama-server` with the N171 flags (T-ROOTFREE d2, port 8089, loopback), PID recorded; `route --run-id rc-route-1` with sampler; stop by PID; port free; VRAM at baseline.
- f. `decide --run-id rc-decide-1`, then the no-op probe; g. `review-export --run-id rc-review-1`; h. `python -m curation.apply run` without `--execute`, listings hashed before and after.
- i. Compare script (read only): goal 1 S3 bytes, goal 3 review bytes, goal 2 table (S6 bands and rows, `folder_review`, S7 request set and answers, S8 counts, `doubt:uncertain`, apply); 6 sampled items with verdicts; GB written; teardown; scratch cleanup (`data/t-rcon-smoke/` left for the PM unless `purge_tmp.py` allows a worker).

**Finish line:** PM go on Q1-Q2, then b (stop), then c to i.

## Steps
**Go (2026-11-18): PM approved Step 0, Q1 (no keys added) and Q2 (per-stage multiset byte compare); peers told. Row b only.**
- b1. Preflight: `verify_models.py .tmp/T-RCON-SMOKE/rc.yaml` (project `inspect_files`, no download): 7 S2 models (siglip2-so400m, sscd-disc-mixup, topiq-nr, freepik-nsfw, watermark-siglip2, ppocrv6-small-det, nudenet-320n), **RESULT PASS** (`runs/t-rcon-smoke-2026-11-18/verify_models.txt`). `score --help` read; caches are set under the project by `gpu_pass/environment.py:21-30`. Baseline (`baseline.txt`): `0 MiB, 8151 MiB`, compute apps none. `score --run-id rc-score-1` **PID 29420**, sampler **PID 4908**, start 03:57:19 (`pids.txt`).
- b2. `python -B -m curation score --profile .tmp/T-RCON-SMOKE/rc.yaml --project-root . --run-id rc-score-1` **exit 4** (`not_run` only, no failure; `score1.out.log`; err log 8 lines: weight-loading progress bars, the `torch.jit.load` FutureWarning, two transformers token-id notices; 0 error/traceback lines, same kinds as T-ROOTFREE). Smoke, uncalibrated.

| Stage | Result | Rows (files, shards) | Elapsed | T-ROOTFREE b2 | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | done | 2249 (14, 7) | 8.7 s | 2249 (7), 9.8 s | **2974 MiB** over the whole run (`score1.vram.txt`, 116 one-second samples; not a measured peak; T-ROOTFREE 2974) |
| S2 gpu_pass | done | 10098 (28, 7) | 130.7 s | 10098 (7), 208.5 s | (in the run peak) |
| S3 concepts | done, ran all five steps; keywords text_file 34 | 6422 (18, 11) | **22.6 s** | 6422 (11), text_file 34, **30.2 s** | (in the run peak) |
| S4 center/pairs/clusters | done | 2976 (10, 8) | 7.6 s | 2976 (8), 8.8 s | |
| S5 flags | done; min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94; same six `not_run` (sentinels / no head) | 1237 (2, 2) | 1.2 s | identical, 1.1 s | |
| S5 dedup_rep | done | | | done | |

- b3. **Goal 1, S3 bytes** (`compare_s3.py data/t-rootfree-smoke/work data/t-rcon-smoke/work`, exit 0, `runs/…/compare_s3.txt`; per stage the multiset of (file name, SHA-256) of the Parquet/JSON payloads, state records not read; one attempt directory per shard on both sides): concepts 3/3, concept_text 2/2, concept_stats 2/2, concept_scores 12/12, concept_health 1/1: **all 20 files byte-equal**. No sorted-row fallback needed.
- b4. **Goal 4, S3 timing** (dev machine: RTX 5070 Laptop GPU 8151 MiB, Windows 11; one run each, a measurement, not a benchmark, R-008). Stage wall time (console "elapsed this invocation"): **22.6 s** vs T-ROOTFREE **30.2 s**. **Per-phase start and end times: `not_run` from the stage report**: `ConceptsReport`/`PassReport` (`concepts/run.py:150-153`, `gpu_pass/run.py:41-58`) hold devices, PIDs, shards and VRAM readings but no timestamps, and the console prints none. Derived instead (`s3_phases.py`, `runs/…/s3_phases.txt`): commit times (`created_at` of each step's state records, so end times only), offset from the `concept_text` commit:

| Step (shards) | this run first..last commit | T-ROOTFREE first..last commit |
|---|---|---|
| concept_text (1) | +0.00 | +0.00 |
| concepts (1) | +0.39 | +1.26 |
| concept_stats (2) | +0.63..+0.69 | +6.25..+6.31 |
| concept_scores (6) | +1.25..+1.54 | +10.43..+10.71 |
| concept_health (1) | +1.81 | +11.45 |
Commit span after `concept_text`: 1.81 s vs 11.45 s; the rest of the 22.6 s (model check, worker start, `concept_text` itself) is not split by any record. **Worker count: not observed** (the report's `pids` are not printed or persisted); `runtime.gpus: [0]` (`configs/curation.dev.example.yaml:18`) and one worker per configured device (`concepts/schedule.py:236-248`) gives 1 GPU worker, source-derived; `concepts.run.parent_threads` 2. S2 also ran 78 s faster than T-ROOTFREE (not an S3 change; one run each).
- b5. Teardown: `nvidia-smi --query-gpu=memory.used` -> `0 MiB` (baseline `0 MiB`), compute apps none; PIDs 29420 (score) and 4908 (sampler) not alive, no child process. Written: `data/t-rcon-smoke/` 23 MB, `runs/t-rcon-smoke-2026-11-18/` 27 KB. **Stopped before the resume probe (PM go needed).**
**Go (2026-11-18): row b accepted; per-phase times and worker count stay `not_run` with the commit substitute (PM files an observability follow-up). Resume probe, then rows c to i.**
- b6. Resume probe (same command and run id; PID 18652; `score2.out.log`): **exit 4; every stage `resumed`**: S0/S1 7 of 7 already committed, S2 0 written / 7 committed, S3 "ran nothing, committed before" all five steps, S4 and S5 resumed, every filter `resumed`; 0.2 to 0.3 s per stage; err log 0 lines.
- c. `copy_cal_rc.py`: fit-4 `router_calibrator.json` 815 bytes, sha256 `8064a39e…7592` asserted. `python -B -m curation.fit collect-artifact --profile .tmp/T-RCON-SMOKE/rc-collect-fit.yaml --project-root . --run-id rc-collect-1 --name vlm_collect.json` **exit 0** ("3 key(s); S7 keeps raw answers and gives no probability from it"), sha256 `19e31367…4ebb` = T-ROOTFREE's file; err 0 lines. `check_local_only.py .tmp/T-RCON-SMOKE/rc-collect.yaml`: both roles -> `main`, `base_urls ('http://127.0.0.1:8089/v1',)`, budget `{main 1200, cloud_claude 0, cloud_gemini 0}`: **PASS**.
- d1. Preflight (`runs/…/server_preflight.txt`): SHA-256 gguf `79aa0b583c888976…`, mmproj `cd88edcf8d031894…`, `llama-server.exe` (b12329) `384981a0f0ecaa46…` (16-hex prefixes compared, equal to the E2E-3 d1 full values), sizes 1940825248 / 672423616 B equal. `--help`: the ten N171 flags present. Baseline `0 MiB`, 0 compute apps, port 8089 0 listeners.
- d2. Server, N171 command of E2E-3 d2 (ten flags, port 8089, loopback): **PID 16732**, `/health` 200 after 9 s, listener `127.0.0.1` only (PID 16732), 3232 MiB resident (T-ROOTFREE 3232). `route --run-id rc-route-1` **PID 6052**, sampler **PID 7308**.
- e. `python -B -m curation route --profile .tmp/T-RCON-SMOKE/rc-collect.yaml --project-root . --run-id rc-route-1` **exit 0**: S6 `done`, 7 shards, 1003 rows, bands **general_only 176, partial 85, uncertain 742**, warning `RELATIONS_ABSENT`, 1.0 s. S7 `done: 351 queued, 351 request(s) sent`, `CALIBRATION_MISSING x351`, 702 rows in 28 shards, 160.6 s (T-ROOTFREE 164.7 s). **Local calls 351 of the 1200 cap; 0 paid.** Sampled peak 3388 MiB (T-ROOTFREE 3388). err log 0 lines. All equal T-ROOTFREE e.
- e-stop. `Stop-Process -Id 16732`: alive False, children 0, listeners on 8089 **0**; route 6052 and sampler 7308 gone; `nvidia-smi` **`0 MiB`** (baseline `0 MiB`), compute apps none.
- f. `decide --run-id rc-decide-1` (PID 22740) **exit 0**: S8 7 shards, 1954 rows; binding answered 351 / queued 351 / repeated 0; **keep 1003, duplicate 122, invalid 2, `doubt:uncertain` 827**; S9 `done`; err 0 lines. Equal to T-ROOTFREE f.
- g. `review-export --run-id rc-review-1` (PID 8520) **exit 0**: 3 batch files, **20 items**, 0 already in a batch, 0 unresolved, 0.4 s; err 0. `review.run` read-ahead 1, workers 2 (inherited).
- h. `python -B -m curation.apply run --profile .tmp/T-RCON-SMOKE/rc-collect.yaml --project-root .` (no `--execute`) **exit 0**: plan `sha256:9408cf65…f850` (dry run); copy **1003**, quarantine **124**, move/delete/skip 0; checks a, b, c passed, d `not_run` (known T-013a limit). Listings (`hash_tree.py`) before = after = T-ROOTFREE's listing, byte for byte: `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`, `gt` 2586 `3ed1f48a…`.
- f2. **`decide` no-op rerun** (same command and run id; PID 26844): exit 0, S8 `resumed` 7 of 7 already committed, S9 `resumed`; err 0. **Goal 5 met** (with b6).

**i. Comparison** (read-only scripts `.tmp/T-RCON-SMOKE/compare_rc.py`, `diag_rc.py`, `sample_rc.py`; outputs `runs/…/compare_rc.txt`, `diag_rc.txt`, `sample_rc.txt`). Per-stage payload multisets (file name, SHA-256), then sorted rows and differing columns on a mismatch. State-record `hash_parts` (code, config, libraries, models) are **equal for all 20 stages** (`diag_rc.txt` a).

| Item | T-ROOTFREE | this run | Bytes | Explained by |
|---|---|---|---|---|
| S0-S5 payloads (decode, gpu_pass, concepts x5, dedup x5, flags) | | | **byte-equal** | none needed |
| `decode_index`, `router_index` | 7 rows each | 7 rows each | differ | only `attempt_id` (fresh random attempt directory per run) |
| S6 `router` (1003 rows) | general_only 176, partial 85, uncertain 742; `folder_review` 476 | same | **byte-equal** | none needed |
| S7 `vlm_calls` / `vlm_answers` (351 each) | own 315, kw 36, cand 0; raw_p median 0.9649, >0.5 302 | same; **same keys, raw_p_present differs on 0 of 351** | differ | only `latency_ms` (wall time per call) |
| S8 `decisions` (1127) / `review_queue` (827) | keep 1003, dup 122, invalid 2; `doubt:uncertain` 827 | same | differ | only `run_id`, `stage_hash`, `config_hash` (decisions) and `run_id`, `stage_hash` (queue). `storage.data_root` is read by every pipeline stage (`profile/reads.py:151`), so the S8 stage view (`config.py:135-136`, `decision/settings.py:154`) and the profile hash change with the new data root; run ids are new per the brief. Source-verified read rule; that the state `hash_parts` exclude it is observed (equal), not traced |
| removed reasons | NEAR_DUP 116, EXACT_DUP 6, ANIMATED 1, TRUNCATED 1 | same | | |
| S9 manifest (1127 rows, both sources) | | same keys; every column equal except `run_id`, `config_hash` (1127 each) | differ | as S8 |
| `export/report.json`, `decide_counts.json` | | | differ, sorted content equal at JSON level not compared | run id and hashes, as S8 (not traced field by field) |
| apply plan (1127 rows) | copy 1003, quarantine 124 | same | differ | only `destinations`: the apply roots `data/t-rcon-smoke/…` (brief) and the quarantine folder `apply-<plan id>`, which changes with the manifest bytes; plan_report differs in `apply_run_id`, `latest_attempt_id`, `manifest_config_hashes`, `manifest_sha256`, `plan_id` after path normalisation |
| **Review batches (goal 3)** | 3 files, 8/8/4 items | 3 files, 8/8/4 items, same schema | **all 6 files differ: DIFFERENT ITEMS** | **Finding F1** below |
| apply inputs | untouched | untouched, listing = T-ROOTFREE's | equal | |

**Finding F1 (goal 3 not met; cause source-verified, not explained away).** The 20 review items are a different sample: e.g. batch-1 row 1 `sha256:3ac2db13…` (Bánh_Bột_Lọc) -> `sha256:924771ee…`; parquet columns differ in content, PNG pixels differ over the whole sheet. Cause: the monitoring sample key is `sha256(SALT, seed, run_id, source, path, content)` (`review/monitor.py:40-45`, used at `review/export.py:235, 346`), so review run `rc-review-1` draws a different 20 from the same pool as `rf-review-1`. The pool is equal (S8 `review_queue` 827 rows, differing only in `run_id`/`stage_hash`). **`not_run`:** a replay with run id `rf-review-1` on this root (a second export would see the first one's items as already sent, `export.py:347`, so it would not be a clean equality test) and a selection replay from `monitor.py`. With equal run ids the sample is designed to repeat (docstring `export.py:114-117`, `monitor.py:41-42`), which is not tested here. The brief's byte equality cannot hold across different review run ids.

**Goal 4 (route and later):** peak VRAM sampled: `score` 2974 MiB, `llama-server` resident 3232 MiB, `route` 3388 MiB; `decide`, `review-export`, `apply` are CPU (no GPU sampling). Route S7 160.6 s vs 164.7 s (one run each, a measurement).

**Six sampled items** (the T-ROOTFREE sample items, records read in this run; `sample_rc.txt`; originals viewed in T-ROOTFREE `.tmp/T-ROOTFREE-SMOKE/sample_rf.png`, not re-opened)
| # | Item | Key | This run (band, S7 raw, manifest) | = T-ROOTFREE row | Verdict |
|---|---|---|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…jpg` woman in orange robe, conical hat | keep, Nón quai thao + Áo giao lĩnh | partial; S7 keyword 1.00; keep `UNCERTAIN_CONCEPT`, both tags | yes | meets target |
| 2 | `Ao_nhat_binh_5day/9a5abfb9…jpg` pink robe with fan | keep, Áo Nhật Bình | uncertain; S7 own 0.90; keep `UNCERTAIN_CONCEPT`, tag Áo Nhật Bình | yes | meets target |
| 3 | `Ao_nhat_binh_5day/96af27c1…jpg` yellow apricot blossom | None (Hoa mai) | uncertain; S7 own 0.14; keep, tag **Áo Nhật Bình** | yes | misses (uncalibrated answer cannot act; as before) |
| 4 | `004397d6…png` (root) pottery wheel | None (Làm gốm) | general_only; no S7; keep, `[]`, tags `[]` | yes | meets target |
| 5 | `t014_animated.gif` (root) | — | `invalid` ANIMATED | yes | meets target |
| 6 | `0522955e…jpg` (root) officer in uniform | None | `duplicate` NEAR_DUP (its subfolder twin kept) | yes | partial (rep swap, T-ROOTFREE Noticed 2) |
4 meet, 1 partial, 1 miss; all six rows equal T-ROOTFREE apart from `run_id`/`config_hash`.

**GB written:** `data/t-rcon-smoke/` 26 MB; `runs/t-rcon-smoke-2026-11-18/` 0.6 MB; scratch 0.1 MB. Total about **0.03 GB**.
**Teardown (whole task):** PIDs 29420 (score), 4908 (sampler), 18652 (score probe), 16732 (llama-server), 6052 (route), 7308 (sampler), 22740 (decide), 8520 (review-export), 26844 (decide probe): none alive (`tasklist` 0 matches each); `apply` ran in the foreground and exited. Port 8089 0 listeners. `nvidia-smi --query-gpu=memory.used --format=csv` -> `memory.used [MiB]` / `0 MiB`, baseline `0 MiB`; compute apps 0. `.secrets/` never touched; no source, `configs/` or Git write (`git status --short`: `?? tasks/active/T-RCON-SMOKE.md`).
**Scratch:** `tmp/` removed. Kept (cited, 0.1 MB): profiles `rc*.yaml`, `copy_profiles.py`, `copy_cal_rc.py`, `verify_models.py`, `check_local_only.py`, `hash_tree.py`, `vram_sampler.py`, `show_keys.py`, `compare_s3.py`, `s3_phases.py`, `compare_rc.py`, `diag_rc.py`, `sample_rc.py`, `server_help.txt`. `data/t-rcon-smoke/` (26 MB) **left for the PM** as instructed.

## Completion report
- **Work completed:** rows b to i on main `99f8855`; every stage exit 0 (or 4 = `not_run` filters only); no source defect.
- **Result and evidence:** Steps above; logs `runs/t-rcon-smoke-2026-11-18/`.
- **Important changes and reasons:** none in tracked files.
- **Problems, risks and remaining work:** F1 (review sample keyed by run id: goal 3 byte equality fails by design); per-phase S3 times and the worker count are not in the stage report (accepted `not_run`, PM follow-up).

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why review batches differ | `src/curation/review/monitor.py:40-45`, `review/export.py:114-117, 235, 346-349` at `99f8855` | raw | sample key includes the review run id | source-verified + experiment (different items, same pool) |
| Why S8 `stage_hash`/`config_hash` differ | `src/curation/profile/reads.py:151`, `profile/config.py:135-136`, `decision/settings.py:154` | raw | `storage.data_root` is in every stage view | source-verified; state `hash_parts` equal = experiment |
| S3 report timestamps | `concepts/run.py:150-153`, `gpu_pass/run.py:41-58`, `concepts/schedule.py:236-248` | raw | no timestamps; pids not printed | source-verified |
| Cache env | `gpu_pass/environment.py:21-30` | raw | caches set under the project | source-verified |
| llama-server flags | `llama-server.exe --help` (b12329) | raw | ten N171 flags present | source-verified |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked file edit. Scratch profiles are T-ROOTFREE copies with only `storage.data_root` and `apply.*` roots changed; smoke-only values kept (decision 308). `concepts.run.overlap` true, `concepts.run.parent_threads` 2, `review.run.read_ahead_batches` 1 inherited from `configs/curation.dev.example.yaml:65,99` (Q1); `router.reference` absent. The approval gate refused the scratch profile (known; not bypassed). No retained literal added; `IGNORE` and `PICK` in `sample_rc.py` are test-only literals in read-only analysis scripts.

**`not_run`:** S3 per-phase start/end times and the observed worker count (not reported by the stage; commit-time substitute given); review selection replay with an equal run id (F1); `apply` check d (T-013a limit); `apply --execute`; agent judging of the 20 items; calibrated S7; JSON field-level trace of `report.json` / `decide_counts.json`; deleting `data/t-rcon-smoke/` (PM).

**Noticed, not done**
1. F1: goal 3's byte check can only be met by a review export under the same run id; a smoke chain with new run ids always draws a new monitoring sample.
2. S3 stage report has no per-phase timestamps or worker count (PM follow-up filed).
3. The tool guard resolves relative redirection targets against a stale cwd after a `cd` into `data/` (blocked twice; absolute paths worked).

## Handoff
- **Current status:** T-RCON-SMOKE done and torn down on main `99f8855`. `score` exit 4 (filters `not_run` only), its probe all `resumed`; `collect-artifact` 0 (file = T-ROOTFREE's); local-only PASS; `route` 0 (351 local calls, 0 paid); `decide` 0 (keep 1003, dup 122, invalid 2, `doubt:uncertain` 827), its probe all `resumed`; `review-export` 0 (20 items); apply dry run 0 (1003/124, inputs untouched). VRAM `0 MiB` = baseline, no process left.
- **What was already done:** goal 1: all 20 S3 files byte-equal; goal 2: S6 byte-equal, S7 equal except `latency_ms`, S8/manifest/apply equal except run identity, hashes from the data root and apply paths; goal 3: **not met**: different review sample, caused by the run id in the sample key (F1); goal 4: S3 22.6 s vs 30.2 s, phase commits 1.81 s vs 11.45 s after `concept_text`, peaks 2974/3232/3388 MiB; goal 5: met.
- **What the next agent must do:** (PM) decide whether F1 needs a same-run-id review replay or a changed goal; file the S3 observability follow-up; delete `data/t-rcon-smoke/` (26 MB).
- **What must not be repeated:** do not rerun `score`/`decide` on `data/t-rcon-smoke/` expecting new numbers (resume no-op); do not run a second `review-export` on this root and compare it to T-ROOTFREE (the first export's items count as sent); do not read the 1003 keeps as verified (identity-map S7, smoke values).
