# T-ROOTFREE-SMOKE

End-to-end GPU smoke of main `ccb25fb` (merges of T-ROOTFREE and T-FFBUDGET) on the T-014 scenario, compared with T-E2E-SMOKE-3 (decision 309). Smoke only, uncalibrated: nothing here enters thresholds, calibration or evidence.

## Brief header

- Kind: run. R-IDs: R-001, R-011, R-013, R-031, R-040 (decisions 85, 88, 298, 307, 308, 309).
- **Goal:** rerun the E2E-3 chain (rows b to i) on `ccb25fb` into a new data root; show root-level files of `folder_src` are free-style end to end (decision 307); subfolder concepts unchanged; full E2E-3 table compared, every difference explained; no-op resume of `score` and `decide`.
- **Done check:** every row run or `not_run` with a reason; VRAM at baseline (quoted); no process left (PIDs); comparison table explained; GB written; scratch removed except cited reports; `## Handoff`.
- **Scope:** scratch `.tmp/T-ROOTFREE-SMOKE/`, outputs `data/t-rootfree-smoke/`, logs `runs/t-rootfree-smoke-2026-11-18/`, this file. No source, `configs/` or Git write.
- **Run limit:** local VLM only, 0 paid calls, `route` cap 1200; one GPU job at a time, stop after `score`.
- **Trivial:** no.

## Configuration impact
None in tracked files. Scratch profiles only: verbatim copies of the E2E-3 profiles (decision 308 accepted their smoke-only values) with only `storage.data_root` and the three `apply.*` roots changed.

## Step 0 (2026-11-18; read-only so far: reads, profile copies, `curation.profile` checks, gate check, `nvidia-smi` read. No stage run, no GPU job, no data written)

**Profiles** (`.tmp/T-ROOTFREE-SMOKE/`, written by `copy_profiles.py`: string replace `data/t-e2e-smoke-3/` -> `data/t-rootfree-smoke/`, `extends: e2e3` -> `extends: rf`, one header line added; E2E-3 files untouched)
| File | E2E-3 source | Use | Resolved hash (`curation.profile`, exit 0) | File sha256 |
|---|---|---|---|---|
| `rf.yaml` | `e2e3.yaml` | `score` | `sha256:459b13aa9e1929294b6cc92f0d754b3d815b19ffedd898e63f96abd71c762219` | `0bb93ce41433dbba9534c3628309c4235f9634555ac32fd10b412ec5c5c06c2a` |
| `rf-route.yaml` | `e2e3-route.yaml` | base | n/a | `54f51966056fd294c0b8a80c0f5355ce0264d5561b8057e74d5babe9ff1acfa9` |
| `rf-collect.yaml` | `e2e3-collect.yaml` | route, decide, review-export, apply (all four accepted) | `sha256:d45edc19c5e731b1674add66b73ad8878f84af2b7af62f3c46bc6d31f5a0e5a7` | `b07ba16b163ae1b46c7fcdf031293db174569f330a87776565d4382c4f318a4c` |
| `rf-collect-fit.yaml` | `e2e3-collect-fit.yaml` | `fit collect-artifact` | `sha256:3d7269c449e77079b27cfadfb7e7a6d5fa7013fe3e0d30cc4dc6231bc5c9c484` | `c057bd512679937b2eeb38b93a5e0210ae90e3c968528a4df1eda93d5971739b` |

**Profile diff vs E2E-3:** `storage.data_root` `data/t-e2e-smoke-3/work` -> `data/t-rootfree-smoke/work`; `apply.{output_root,quarantine_root,journal}` -> `data/t-rootfree-smoke/…`. Nothing else. **New keys: none needed.** Every mode check passed without an edit; `fit.false_flag_budget {possible_dup_band: 0.05, folder_health: 0.05}` is inherited through `extends` from `configs/curation.example.yaml:670` (decision 298), and no stage here runs the dedup or health fit. Helpers copied verbatim: `vram_sampler.py`, `check_local_only.py`, `hash_tree.py`; `copy_cal_rf.py` = `copy_cal_e2e3.py` with the target root replaced (fit-4 calibrator, hash asserted).

**Gate:** `run_approval_gate.py check --run t-rootfree-smoke --profile .tmp/T-ROOTFREE-SMOKE/rf-collect.yaml` -> `REFUSED: no approval manifest t-rootfree-smoke.json: record it after the user approved the profile` (exit 1; known for scratch profiles; not bypassed). File hashes above stand in.
**Preflight read (now):** RTX 5070 Laptop `0 MiB, 8151 MiB`, no compute app; port 8089 no listener; input `crawl-folder` 227 root files + 34 folders, `crawl-free` present; `data/t-rootfree-smoke` does not exist; D: 152 GB free. Model SHA-256 recomputed at the go (row d), against the E2E-3 d1 record.

**E2E-3 numbers to compare against** (`tasks/active/T-E2E-SMOKE-3.md` rows b to i): S0/S1 2249 (7); S2 10098 (7); S3 7977 rows (11), keyword sources text_file 34 + **folder_name 1 (the root concept `crawl-folder`)**; S4 2976 (8); S5 1237 (2), flags min_side 9, aspect 3, nsfw 6, ai_metadata 94; S6 1003 rows, partial 80 / uncertain 923, `folder_review` 639; S7 364 sent (own 330, keyword 34, candidate 0); S8 keep 1003 (all `uncertain`), duplicate 122, invalid 2; removed reasons NEAR_DUP 115, EXACT_DUP 7, ANIMATED 1, TRUNCATED 1; review-export 20 items; apply copy 1003 / quarantine 124; key `keep` 661 of 661 kept; tags: equal 636, subset 1, empty 121, other 366; root items 5-7 kept `FOLDER_UNHEALTHY` + `UNCERTAIN_CONCEPT`, tag `crawl-folder`, no S7.

**Unknowns and risks**
| Risk | Path |
|---|---|
| **E2E-3's data root `data/t-e2e-smoke-3/` no longer exists** (only its logs in `runs/t-e2e-smoke-3-2026-11-17/`), so goal 1's per-file "kept in E2E-3" and goal 2's row-level equality cannot read E2E-3 rows | Q1 proxy: the pilot rerun `data/t014-pilot/work` (`t014r-decide-1`) is intact, and E2E-3 recorded S1-S5 counts equal to it, S2 byte-equal, and exact transitions rerun -> E2E-3 `review->keep` 1003, `duplicate` 122, `invalid` 2 (row i). So E2E-3's kept set = the rerun's `review` set, row for row |
| Root files lose the root concept: S3 rows and S6 rows change; candidate S7 requests for root files may appear (decision 307 allows candidates) | expected; counted and explained |
| Removing a 227-file concept may change other folders' S3 stats if any stat is source-wide | compared per concept against the pilot S3 tables; any change reported |
| Source defect at a stage | stop, record command, exit code, traceback tail, repro |

**Questions (ranked; proposal in brackets)**
1. Compare against the pilot rerun `data/t014-pilot/work` as the row-level E2E-3 proxy (justified by E2E-3 row b equalities and row i exact transitions; S3 per-concept stats compared to the pilot's S3 tables; label every such comparison "proxy"), and against E2E-3's recorded aggregates for S6/S7/apply. [Approve.]
2. No new profile keys (none refused). [Approve.]

**Rows** (env `.venv`, `PYTHONPATH=src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` `.tmp/T-ROOTFREE-SMOKE/tmp`; logs, PIDs, VRAM samples in `runs/t-rootfree-smoke-2026-11-18/`; `--help` read before each command)
- b. `nvidia-smi` baseline; `python -B -m curation score --profile .tmp/T-ROOTFREE-SMOKE/rf.yaml --project-root . --run-id rf-score-1` with `vram_sampler.py`; **STOP and report**; then the resume probe (same command, every shard `resumed`).
- c. `copy_cal_rf.py`; `python -B -m curation.fit collect-artifact --profile .tmp/T-ROOTFREE-SMOKE/rf-collect-fit.yaml --project-root . --run-id rf-collect-1 --name vlm_collect.json`; `check_local_only.py` PASS.
- d/e. `llama-server` with the N171 flags (E2E-3 d2, port 8089, loopback), PID recorded; `route --run-id rf-route-1`; stop by PID; port free; VRAM at baseline.
- f. `decide --run-id rf-decide-1`, then the `decide` no-op resume probe; g. `review-export --run-id rf-review-1`; h. `python -m curation.apply run` without `--execute`, listings hashed before and after.
- i. Comparison script (read only): root files (`tags == []`, general-filter reasons, no own S7, kept set ⊇ proxy kept set), subfolder concepts and manifest rows vs proxy, the full E2E-3 table; 10 sampled items (at least 5 root files) with verdicts; GB written; teardown; scratch cleanup (`purge_tmp.py` for `data/t-rootfree-smoke/` if it allows).

**Finish line:** PM go on Q1-Q2, then b (stop), then c to i.

## Steps
**Go (2026-11-18): PM approved Step 0, Q1 (pilot rerun as labelled proxy) and Q2 (no new keys); peers told. Row b only.**
- b1. Preflight: `verify_models.py` (project `inspect_files` deep, no download) on `rf.yaml`: 7 S2 models, every file size and SHA-256 equal to the registry, **PASS** (`runs/…/verify_models.txt`). `score --help` read. Baseline `runs/t-rootfree-smoke-2026-11-18/baseline.txt`: `0 MiB`, compute apps none. `score --run-id rf-score-1` PID 24508, sampler PID 24340 (`pids.txt`).
- b2. `python -B -m curation score --profile .tmp/T-ROOTFREE-SMOKE/rf.yaml --project-root . --run-id rf-score-1` **exit 4** (`not_run` only, no failure; `score1.out.log`; err log 8 lines: weight-loading progress bars, a `torch.jit.load` FutureWarning, two transformers token-id config notices; 0 error/traceback lines). Smoke, uncalibrated.

| Stage | Result | Rows (shards) | Elapsed | E2E-3 row b | Sampled peak VRAM |
|---|---|---|---|---|---|
| S0/S1 decode | done | 2249 (7) | 9.8 s | 2249 (7), 10.2 s | **2974 MiB** over the whole run (`score1.vram.txt`; 1 s samples, not a measured peak; E2E-3 2974) |
| S2 gpu_pass | done | 10098 (7) | 208.5 s | 10098 (7), 178.3 s | (in the run peak) |
| S3 concepts | done; **keywords from text_file 34** (no `folder_name` source) | **6422** (11) | 30.2 s | 7977 (11), text_file 34 + folder_name 1 | |
| S4 center/pairs/clusters | done | 2976 (8) | 8.8 s | 2976 (8) | |
| S5 flags | done; min_side 9, aspect 3, file_bytes 0, nsfw 6, ai_metadata 94; `not_run` blur, compression, watermark, text_heavy, ai_detected, possible_dup (sentinels) | 1237 (2) | 1.1 s | identical | |
| S5 dedup_rep | done | | | done | |
S0-S2, S4, S5 counts equal E2E-3. The S2 time is +30 s vs E2E-3 (one run each, not a benchmark). **S3 per table** (`s3_counts.py`, read only, `runs/…/s3_counts.txt`; vs the pilot rerun root, **proxy** per Q1): concept_health 35 -> 34 (-1), concepts 70 -> 68 (-2), concept_stats 71 -> 69 (-2), concept_text 106 -> 103 (-3), concept_scores 7695 -> 6148 (-1547). The -1 health row and the missing `folder_name` source are the root concept `crawl-folder` gone (decision 307). The -1547 score rows are more than the 227 root files: the row grain of `concept_scores` (image x concept pairs) is not yet traced; row i compares per concept.
- b3. Resume probe (same command and run id; PID 29532; `score2.out.log`): **exit 4; every stage `resumed`**: S0/S1 7 of 7 already committed, S2 0 written / 7 committed, S3 ran nothing, S4 and S5 resumed, every filter `resumed`; 0.2 to 0.3 s per stage; err log 0 lines.
- b4. Teardown: `nvidia-smi --query-gpu=memory.used` -> `0 MiB` (baseline `0 MiB`), compute apps none; PIDs 24508, 24340, 29532 not running (`tasklist`: "No tasks are running"). Written: `data/t-rootfree-smoke/` 23 MB. **Stopped before row c (PM go needed).**
**Go (2026-11-18): rows c to i; explain the `concept_scores` drop from its grain.**
- c. `copy_cal_rf.py`: fit-4 `router_calibrator.json` 815 bytes, sha256 `8064a39e…7592` asserted on source and copy. `python -B -m curation.fit collect-artifact --profile .tmp/T-ROOTFREE-SMOKE/rf-collect-fit.yaml --project-root . --run-id rf-collect-1 --name vlm_collect.json` **exit 0** ("3 key(s); S7 keeps raw answers and gives no probability"), sha256 `19e313678aca8c3c3427ad0fcb074557ac01c7bfb537d3648562b96fa5d74ebb` = E2E-3's file. `check_local_only.py .tmp/T-ROOTFREE-SMOKE/rf-collect.yaml`: every role -> `main`, `base_urls ('http://127.0.0.1:8089/v1',)`, budget `{main 1200, cloud_claude 0, cloud_gemini 0}`: **PASS**.
- d1. Preflight: SHA-256 gguf `79aa0b58…9463`, mmproj `cd88edcf…f864`, `llama-server.exe` `384981a0…13c1`, sizes 1940825248 / 672423616 B: all equal the E2E-3 d1 record. `--help`: the ten flags present (`--no-webui` at help line 599). Baseline `0 MiB`, no compute app, port 8089 no listener.
- d2. Server, N171 command of E2E-3 d2: **PID 17512**, `/health` 200 after 6 s, listener `127.0.0.1` only (PID 17512), 3232 MiB resident (E2E-3 3232). `route --run-id rf-route-1` PID 22960, sampler PID 11352.
- e. `python -B -m curation route --profile .tmp/T-ROOTFREE-SMOKE/rf-collect.yaml --project-root . --run-id rf-route-1` **exit 0**: S6 `done`, 7 shards, 1003 rows, bands **general_only 176, partial 85, uncertain 742** (E2E-3: partial 80, uncertain 923, no general_only), warning `RELATIONS_ABSENT`, 0.9 s. S7 `done: 351 queued, 351 request(s) sent` (E2E-3 364), `CALIBRATION_MISSING x351`, 702 rows in 28 shards, 164.7 s. **Local calls 351 of the 1200 cap; 0 paid.** Sampled peak 3388 MiB (E2E-3 3388). err log 0 lines.
- e-stop. `Stop-Process -Id 17512`: alive False, children 0, listeners on 8089 **0**; route 22960 and sampler 11352 gone; `nvidia-smi` **`0 MiB`** (baseline `0 MiB`), compute apps none.
- f. `decide --run-id rf-decide-1` **exit 0**: S8 7 shards, 1954 rows (E2E-3 2130); binding answered 351 / queued 351 / repeated 0; outcomes **keep 1003, duplicate 122, invalid 2**, `doubt:uncertain` **827** (E2E-3 1003); S9 `done`. `report.json`: `REVIEW_BUDGET_EXCEEDED: 1`, `uncertain_fraction` 0.7338 (E2E-3 0.8900). err 0 lines. **Resume probe** (same command and run id): exit 0, S8 `resumed` 7 of 7 already committed, S9 `resumed`; err 0.
- g. `review-export --run-id rf-review-1` **exit 0**: 3 batch files, **20 items** (= `review.monitor_sample_max`), 0 unresolved (E2E-3 identical).
- h. `python -B -m curation.apply run --profile .tmp/T-ROOTFREE-SMOKE/rf-collect.yaml --project-root .` (no `--execute`) **exit 0**: plan `sha256:253bd2008a11c7c45a29d1638827bcaf7462e971a6bdb4822bb3d26944218827` (dry run); copy **1003**, quarantine **124**, move/delete/skip 0; checks a, b, c passed, d `not_run` (known T-013a limit). Listings (`hash_tree.py`) before and after **identical**: `crawl-folder` 1160 `1fef30c1…`, `crawl-free` 1 `2eaae382…`, `gt` 2586 `3ed1f48a…` (same digests as E2E-3).

**i. Comparison** (read-only scripts in `.tmp/T-ROOTFREE-SMOKE/`: `compare_rf.py`, `swap_health.py`, `scores_grain.py`; outputs `runs/…/compare_rf.out.txt`, `swap_health.out.txt`, `scores_grain.txt`). "proxy" = pilot rerun `t014r-decide-1` (Q1). **Proxy check:** E2E-3's `folder_review` rebuilt from proxy S3 coherence with 0.90 (`health.py:66`) and proxy S6 rows (one per cluster; the proxy root holds two identical router commits, 1003 clusters, 0 disagreeing) = **639 = E2E-3's recorded 639**.

| | E2E-3 | this run | explained by |
|---|---|---|---|
| S3 concepts / keyword sources | 35 / text_file 34 + folder_name 1 | **34 / text_file 34** | 307 (root concept gone) |
| S3 `concept_scores` stage rows | 7695 (proxy) | 6148 | 307, decomposition below |
| S3 subfolder concept set | 34 | 34, same folders | none |
| S3 `concept_stats` | proxy | **34 of 34 differ** (e.g. Ao_giao_linh median 0.06026 -> 0.05754) | 307: population without root contents (`inputs.py:158-166`) |
| S3 folder health (n_scored, coherence) | proxy | 4 differ, n_scored equal: Chợ_Bến_Thành 0.9167->**0.875**, Hu_tieu_nuoc 0.6129->0.5806, Luc_quan_xuan_he 0.9322->0.9153, Mu_coi… 0.8077->0.7308 | 307 via concept count: coherent = `own_rank <= fraction * n_concepts` (`health.py:34`); 0.4878x35 = 17.07 -> 0.4878x34 = 16.59, cut rank 17 -> 16 |
| S6 rows / bands | 1003 / partial 80, uncertain 923 | 1003 / **general_only 176**, partial 85, uncertain 742 | per cluster: 806 subfolder clusters keep their band (80 partial, 726 uncertain); 197 root clusters -> general_only 176 + 21 moved to subfolder concepts (uncertain 16, **partial 5**) |
| S6 `folder_review` | 639 = root 197 + subfolder 442 | **476** = 442 + 11 (moved clusters landing in unhealthy folders) + 23 (Chợ_Bến_Thành now unhealthy) | 307 + rep swap + health cut |
| S7 requests | 364 (own 330, kw 34, cand 0) | **351** (own 315, kw 36, cand 0) | 364 + 10 (moved clusters in healthy folders) − 23 (Chợ_Bến_Thành) = 351; local, 0 paid |
| raw_p_present (n, median, >0.5) | 364, 0.968, 313 | 351, 0.965, 302 | follows the request set |
| S8 keep / dup / invalid | 1003 / 122 / 2 | 1003 / 122 / 2 | equal totals |
| removed reasons | NEAR_DUP 115, EXACT_DUP 7, ANIMATED 1, TRUNCATED 1 | NEAR_DUP **116**, EXACT_DUP **6**, ANIMATED 1, TRUNCATED 1 | rep swap: one member is EXACT_DUP of the old representative and NEAR_DUP of the new one |
| `doubt:uncertain` | 1003 | **827** = 1003 − 176 | 176 root keeps are general-only, not uncertain |
| kept reasons | (FOLDER_UNHEALTHY on 639) | FOLDER_UNHEALTHY+UNCERTAIN 476 (1 also NSFW), UNCERTAIN 346 (5 also NSFW), **`[]` 176** | as S6 |
| review-export | 20 | 20 | equal |
| apply copy / quarantine | 1003 / 124 | 1003 / 124 | equal; inputs untouched |
| key `keep` (661) | keep 661 | keep 661, 0 removed, forbidden hits 0, removed without reason 0 | R-001 holds on the key |
| key `None` (463) | keep 342, dup 121 | keep 342, dup 121 | equal |
| near-dup groups merged | 118 of 188 | 118 of 188 | equal |
| tags vs key | equal 636, subset 1, empty 121, other 366 | root: **empty 225**; sub: equal 641, subset 1, empty 72, other 185 | root files carry no `crawl-folder` tag (307); swapped twins add folder tags |

**Goal 1, root files of `folder_src`** (227 files, 225 contents): outcome keep 176, duplicate 49, invalid 2; **`tags == []` on all 227**; reasons `[]` on 176 keeps (general filters only; no NSFW/size flag fired on them), NEAR_DUP 47, EXACT_DUP 2, ANIMATED 1, TRUNCATED 1. S6: 176 `general_only` rows; **no own S7 request for a root representative**. One S7 `own` row sits on a root content: `sha256:b1407d1a…`, which also lies in a subfolder (proxy own concepts `[0]` root and `[18]`); its S6 row is `uncertain` on the subfolder concept, so the request is for that concept. **Difference to the brief's expectation: 21 root files that E2E-3 kept (proxy `review`) are now `duplicate` NEAR_DUP.** Each sits in an S4 near-dup cluster with exactly one subfolder file that went `duplicate -> keep` (21 clusters, same set, one lost and one won each). Cause: `flags/run.py:44-46` (flags.v4, T-ROOTFREE): a root file ranks as free-style in `dedup.representative_order: [folder_mode_first, …]` (`configs/curation.example.yaml:425`), so the subfolder twin wins the election. By content: 1003 kept in both; 20 contents swapped (the 21st is an exact-dup pair, same content). Every cluster keeps one image (R-005), but **20 root images that E2E-3 kept are now removed as near-dups of a kept subfolder image**. This follows decision 307 and the reviewed T-ROOTFREE code. Whether it meets R-001's "every root file kept" is for the PM/user.
**Goal 2, subfolders:** concept set equal (34 folders); n_scored equal for all 34; concept_stats differ on all 34 and coherence on 4, both from the smaller population and concept count (above). Manifest: 900 subfolder rows, proxy-kept and now removed **0**; transitions review->keep 806, duplicate->duplicate 73, **duplicate->keep 21** (the swap).
**`concept_scores` drop (−1547), from its grain:** the stage commits two files (`compute.py:391-394`): `concept_scores.parquet`, one row per population content per S2 shard (`compute.py:367-384`; `reader.py:86`: a content in several shards has a row in each), and `keyword_scores.parquet`, one row per (content, wanted concept, keyword index), where wanted = own concepts + top-K concepts with more than one keyword (`compute.py:417-426, 443-470`). The population excludes root-only contents (`inputs.py:158-160`). Decomposition (`scores_grain.txt`): 222 root-only contents gone, with **223** score rows (one sits in 2 shards) and **1328** keyword rows; content `b1407d1a…` loses its root-shard row (score **−1**, keyword 18 -> 9); 5 other remaining contents gain keyword rows (net keyword change on remaining contents **+5**, by `_wanted_concepts`: the root concept leaves the top-K and a multi-keyword concept can enter; not traced per content). **−223 − 1 − 1328 + 5 = −1547: adds up.** The root concept's own keyword rows (224) are inside those terms.
**Goal 4:** `score` and `decide` no-op reruns: every shard `resumed` (b3, f).

**Ten sampled items** (`.tmp/T-ROOTFREE-SMOKE/sample_rf.png`, originals; 6 root files)
| # | Item (size) | Key | Pipeline record | Verdict |
|---|---|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…jpg` (1534x2048) woman in orange robe, conical hat | keep, Nón quai thao + Áo giao lĩnh | keep `UNCERTAIN_CONCEPT`, both tags; S6 partial; S7 keyword raw 1.00 | meets target (= E2E-3) |
| 2 | `Ao_nhat_binh_5day/9a5abfb9…jpg` (1536x1770) pink robe with fan | keep, Áo Nhật Bình | keep `UNCERTAIN_CONCEPT`, tag Áo Nhật Bình; S6 uncertain; S7 own raw 0.90 | meets target (= E2E-3) |
| 3 | `Ao_nhat_binh_5day/96af27c1…jpg` (1280x853) yellow apricot blossom | None (Hoa mai) | keep, tag **Áo Nhật Bình**; S7 own raw 0.14 | misses (= E2E-3: uncalibrated answer cannot act) |
| 4 | `02a6328e…jpg` (1080x1555, root) two people in red robes | None | `duplicate` NEAR_DUP, tags [] | meets target (= E2E-3) |
| 5 | `004397d6…png` (922x619, root) pottery wheel | None (Làm gốm) | keep, reasons `[]`, tags `[]`; S6 general_only; no S7 | meets target (E2E-3: tag `crawl-folder`) |
| 6 | `012a25ed…jpg` (1307x3382, root) Landmark 81 tower | keep, Vincom Landmark 81 | keep, `[]`, tags `[]`; general_only | meets target for 307 (kept, no root tag); key tag not recovered (no candidate request) |
| 7 | `02d8e401…jpg` (1024x688, root) hands shaping a clay pot | keep, Làm gốm | keep, `[]`, tags `[]`; general_only | meets target for 307; key tag not recovered |
| 8 | `t014_animated.gif` (320x240, root) | — | `invalid` ANIMATED | meets target |
| 9 | `0522955e…jpg` (541x544, root) officer in uniform | None (Lục quân… xuân, hè) | **`duplicate` NEAR_DUP** (E2E-3 kept it); its twin in `Luc_quan_xuan_he` now kept with the folder tag | partial: the content survives through the twin, the root file is removed (rep swap) |
| 10 | `036a4d96…jpg` (854x1280, root) man in blue robe, woman in Nhật Bình | keep, 4 tags | keep, `[]`, tags `[]`; general_only | meets target for 307; key tags not recovered |
8 meet, 1 partial, 1 miss.

**GB written:** `data/t-rootfree-smoke/` 26 MB; `runs/t-rootfree-smoke-2026-11-18/` 0.6 MB; scratch 0.8 MB. Total about **0.03 GB**.
**Teardown (whole task):** PIDs 24508 (score), 24340 (sampler), 29532 (score probe), 17512 (llama-server), 22960 (route), 11352 (sampler): none alive (`tasklist`: "No tasks are running"); `decide`, probe, `review-export`, `apply` ran in the foreground and exited. Port 8089 no listener. `nvidia-smi --query-gpu=memory.used --format=csv` -> `memory.used [MiB]` / `0 MiB`, baseline `0 MiB`; compute apps none. `.secrets/` never touched; no source, `configs/` or Git write (`git status --short`: `?? tasks/active/T-ROOTFREE-SMOKE.md` plus the PM's own edits).
**Scratch:** `tmp/` removed. Kept (cited, 0.8 MB): profiles `rf*.yaml`, `copy_profiles.py`, `copy_cal_rf.py`, `verify_models.py`, `check_local_only.py`, `hash_tree.py`, `vram_sampler.py`, `s3_counts.py`, `scores_grain.py`, `compare_rf.py`, `swap_health.py`, `sample_rf.png`. `data/t-rootfree-smoke/` (26 MB) **left for the PM**: `purge_tmp.py` is a PM cleanup tool (`archive-remove` / `purge-children`), not run by me.

## Completion report
- **Work completed:** rows b to i on main `ccb25fb`; no stage failed; no source defect found.
- **Result and evidence:** Steps above; logs `runs/t-rootfree-smoke-2026-11-18/`.
- **Important changes and reasons:** none in tracked files.
- **Problems, risks and remaining work:** the representative swap (21 root files removed as near-dups); the health cut moving with the concept count; under Noticed.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| `concept_scores` grain | `src/curation/concepts/compute.py:367-394, 417-470`, `reader.py:86`, `inputs.py:158-166` at `ccb25fb` | raw | 1 row per population content per shard + keyword rows per (content, wanted concept, keyword) | source-verified + experiment (sums to −1547) |
| Why root files lose clusters | `src/curation/flags/run.py:44-46`, `configs/curation.example.yaml:425`, `docs/stages/S5-soft-flags.md:29` | raw | root file ranks as free-style in `folder_mode_first` | source-verified + experiment (21 paired clusters) |
| Why coherence fell | `src/curation/concepts/health.py:34,63-66` | raw | rank cut = fraction x concept count | source-verified + experiment |
| llama-server flags | `llama-server.exe --help` (b12329) | raw | ten flags present | source-verified |

### Configuration audit (summary; no tracked change)
No source, `configs/` or tracked file edit. Scratch profiles are E2E-3 copies with only `storage.data_root` and `apply.*` roots changed (Step 0 table); smoke-only values accepted by decision 308. No refusal met; `fit.false_flag_budget` inherited (0.05/0.05). The approval gate refused the scratch profile (known; not bypassed). No retained literal added; the scripts' `ROOT_CONCEPT_NAME` and `MIN_COH` are test-only literals in read-only analysis scripts.

**`not_run`:** `apply` check d (T-013a limit); `apply --execute` (out of scope); agent judging of the 20 monitoring items; calibrated S7; deleting `data/t-rootfree-smoke/` (PM tool); per-content trace of the +5 keyword rows; a kill-probe resume (no-op probes only).

**Noticed, not done**
1. `concepts.health.coherence_rank_fraction` scales with the concept count (`health.py:34`). Removing one concept moved the rank cut from 17 to 16 and flipped Chợ_Bến_Thành to unhealthy. A fraction fitted (0.4878) on one concept count acts differently on another.
2. The representative swap removes root files that have a subfolder near-dup twin. Recall is kept per cluster, but the root occurrence and its path are lost from the kept set (20 contents).
3. Root keeps get no tag and no candidate S7 request here (candidate 0, as in E2E-3), so key tags such as Làm gốm or Vincom Landmark 81 are not recovered for root files.
4. The `decide` console still omits `REVIEW_BUDGET_EXCEEDED` (as E2E-3).

## Handoff
- **Current status:** T-ROOTFREE-SMOKE done and torn down on main `ccb25fb`. Every row ran: `score` exit 4 (`not_run` only), its probe all `resumed`; `collect-artifact` 0; local-only PASS; `route` 0 (351 local calls, 0 paid); `decide` 0 (keep 1003, of which 176 general-only root keeps and 827 `uncertain`; dup 122; invalid 2), its probe all `resumed`; `review-export` 0 (20); apply dry run 0 (1003/124, inputs untouched). Root files: no concept, `tags == []`, no own S7. VRAM `0 MiB` = baseline, no process left.
- **What was already done:** every E2E-3 difference explained: decision 307 (root concept gone, population and concept count smaller), the flags.v4 representative swap (21 clusters), and the health rank cut. The proxy was validated (rebuilt 639 = recorded 639). The `concept_scores` −1547 decomposed exactly. Decision 298 shows no effect: its keys are read only by the dedup and health fits, which did not run.
- **What the next agent must do:** (PM) decide whether the 21 root files removed in favour of their subfolder twins are acceptable under R-001 or need a rule change; decide whether `coherence_rank_fraction` should be refit or made count-independent (Noticed 1); delete `data/t-rootfree-smoke/` (26 MB); push decision 309 once satisfied.
- **What must not be repeated:** do not rerun `score`/`decide` on `data/t-rootfree-smoke/` expecting new numbers (resume no-op); do not read the 1003 keeps as verified (identity-map S7, smoke values); do not use the smoke extremes or `vlm_collect.json` as fitted values; do not re-copy the calibrator (script asserts the target is absent).
