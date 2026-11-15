# T-014 pilot rerun: route and decide after T-KWLEAK and T-REFITFIX (dev GPU smoke)

Decision 86 (T-014 covers the simulated crawl), decisions 210, 223, 226; R-001, R-006, R-034, R-040. First run: `tasks/active/T-014-pilot.md` (scenario `sc-f786b53b9e4a4cb3` under `data/t014-pilot/`, scratch profiles in `.tmp/T-014/`).

## Brief header
- **Goal:** rerun S6 route, S7 VLM and S8 decide on the same pilot scenario with the merged code (main `127d3bb`), the fit-3 calibrator and `router.keyword_auto_accept: false`, and compare with the first run: do foreign images still keep their folder's tags?
- **Done check:** S6, S7, S8 finish (or refuse with a recorded reason); a comparison table first run vs rerun (keep, review, no_match, duplicate, invalid counts; the 5 foreign keeps of run 1 traced one by one; keyword tags kept by score = 0); R-001 check (no key keep removed, forbidden hits 0); VRAM back to baseline, server stopped, port free.
- **Scope:** scratch profiles under `.tmp/T-014/` (new copies, `-rerun` suffix), `data/t014-pilot/` outputs for the new config hash, `runs/`, this file.
- **Out of scope:** `configs/`, source, tests; S1-S5 rescoring unless a stage hash forces it (say so first); any paid call; apply `--execute`.

## Step 0

**Status (2026-11-16): read-only so far** (reads, `--help`, three scratch profiles, `curation.profile` checks, the gate check, `nvidia-smi` read, a `sha256sum` of the three binaries). No stage, no server, no data written, no Git write. About 25 tool calls. `.secrets/` untouched.

**Unknowns and risks**
| Risk | Path |
|---|---|
| S1-S5 would rescore | `route` and `decide` run only S6/S7 and S8/S9 (`cli/compose.py:28-32`); S1-S5 are read from storage, not run. `git diff 9921b66 HEAD -- src` (9921b66 = the first-run commit) touches no `decode`, `gpu_pass`, `concepts`, `dedup`, `flags` file (22 files: `decision`, `fit`, `profile`, `router`, `vlm`). No `score` command is planned; I run none unless the PM asks (a no-op `score` with the rerun profile would show whether the S1-S5 hashes moved). |
| Fit-3 calibrator replaces the work copy: the fit-1 file exists only there (`data/t022b-cal/` now holds fit-3) | `copy_cal_rerun.py` renames it to `router_calibrator.fit1-first-run.json` (hash asserted `5b799616…`), then copies fit-3 (`f99c644d…` asserted); never overwrites. |
| S6/S7 reject the unconfirmed `candidate_p_min` or the sentinel keyword cut | `curation.profile --mode route/decide/review-export` on the rerun profile: exit 0, resolved hash `sha256:832b60f0…1a71` (route level); only informational sentinel line for route: `router.keyword_present_p_min` (tolerated with auto-accept false, T-REFITFIX). If S6 refuses at run time: stop, report. |
| More S7 calls than the first run (every keyword is asked, none kept by score) | cap 1200 unchanged; expected below |
| GPU peer / port | `nvidia-smi` now: RTX 5070 Laptop 0 of 8151 MiB, no compute app; port 8089 has no listener. Re-checked after the go. |

**Questions for the PM (ranked; proposal in brackets; I proceed on it)**
1. The fit-3 `candidate_p_min` 0.00867972 in the scratch profile is "PM decision pending user review" and never committed. [As briefed.]
2. First-run calibrator kept under a new name inside `data/t014-pilot/work/` (see above). [Yes.]
3. `router.keyword_present_p_min` stays the sentinel `fit_from_gt` (the committed dev chain value; tolerated with auto-accept off) instead of re-typing the first run's 0.6349, which T-KWLEAK found to be on the wrong scale. [Yes; the brief says "every other value as in the first run", this is the one exception, forced by the merged code.]

**Profile diffs vs the first run** (scratch, `.tmp/T-014/`; the first-run files stay untouched)
| New file | Extends | sha256 | Differences vs its first-run twin |
|---|---|---|---|
| `pilot-rerun.yaml` | smoke (`../../configs/curation.dev.smoke.yaml`) | `a0e0778e…ec0b0` | `router.keyword_auto_accept: false` added; `router.candidate_p_min` 0.008418984217515746 → **0.00867972**; `router.keyword_present_p_min` 0.6349206950070423 → **removed (sentinel)**; comments only otherwise |
| `pilot-route-rerun.yaml` | `pilot-rerun.yaml` | `8edd8695…a743` | `extends` and two comments only |
| `pilot-collect-rerun.yaml` | `pilot-route-rerun.yaml` | `dc70cf3a…ac50e` | `extends` and one comment only (identity map `vlm_collect.json` reused: no probability, as the first run) |

Full hashes: pilot-rerun `a0e0778e3aeeb5d2af15140e31dfb443f531a9847ed62cfb8e6b2e4be89ec0b0`, route-rerun `8edd86952ef53cbc591801179424dc8d1bd433c01b910acb563bbafdf120a743`, collect-rerun `dc70cf3ae9365e0f9338aed710a7d81681bde45689883162689a7af2d7dac50e`.
**Sentinels the first run overrode, and how:** (smoke-only typed values, unchanged in the rerun) `router.present_p_min` 1.0, `router.absent_p_max` 0.0, `router.absent_proto_cos_max` -1.0, `decision.vlm_present_p_min` 1.0, `decision.vlm_absent_p_max` 0.0, the five filters (`blur`, `compression`, `text_heavy`, `ai_detected` disabled with inert values; `watermark` disabled with `0.97/0.98/0.99`; `nsfw.nudenet_cuts` 1.0/1.0), `vlm.image_resample` LANCZOS, `vlm.keyword_verification` `per_keyword_calls` p_min 1.0, role seeds 0, `integrity.min_side_px` 1, `review.*` (batch 8, grid [2,4], thumb 256, cross-family 0.0), `ground_truth.min_items_per_class` 30 comes from the committed fitted header; plus deployment values (`base_urls`, `model.revision`, `budget_calls`, paths, `shard_size` 200). Fitted values the first run copied verbatim (health, dedup, filters, `calibrator`) are still in the committed fitted file; the first run's `candidate_p_min` and `keyword_present_p_min` copies were of the older fit-1 and are no longer committed values: the rerun overlays only `candidate_p_min` (new, smoke-only above) and drops the keyword cut.
**Calibrator:** fit-3 `data/t022b-cal/router_calibrator.json` (sha256 starts `f99c644d`) replaces the first run's `5b799616…` in `data/t014-pilot/work/`.

**Stage hashes:** S6 reruns (new calibrator, new `candidate_p_min`, auto-accept, `RULE_REVISIONS`); S7 reruns (queue from the new S6 rows; the S7 hash reads `keyword_auto_accept` and the keyword cut; `vlm/stage.py` changed); S8 reruns (policy salt `decisions.policy.v3`); S9 reruns after S8. S1-S5 not executed (see risks). First-run outputs stay in storage under their own hashes (run ids `t014-route-1`, `t014-decide-1`, `t014-review-1`); rerun ids `t014r-route-1`, `t014r-decide-1`, `t014r-review-1`. `exports/latest.json` will point to the rerun; the first run's `exports/t014-decide-1/` stays.

**Commands, in order (env: `.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`; `TEMP`/`TMP` under `.tmp/T-014/rerun/tmp`; logs, `pids.txt`, VRAM samples in `runs/t014-rerun-2026-11-16/`)**
1. Preflight (after the go): `nvidia-smi` memory and compute apps, port 8089 check, `run_approval_gate.py check --run t014-rerun --profile .tmp/T-014/pilot-collect-rerun.yaml` (known: `REFUSED: no approval manifest t014-rerun.json`; checked now, same refusal and no other reason), model artifact check by size and SHA-256 against the T-022a Hub record (done now: gguf 1940825248 B `79aa0b58…59463`, mmproj 672423616 B `cd88edcf…1f864`, both equal `T-ROW8SCOUT.md:32`; `llama-server.exe` `384981a0…13c1`, build b12329; no download).
2. `python -B .tmp/T-014/copy_cal_rerun.py`; `python -B .tmp/T-014/check_local_only.py .tmp/T-014/pilot-collect-rerun.yaml` (loopback, `main`, cap, cloud 0: must PASS).
3. Server as the first run (N171 flags, `--help` re-read): `models/llama.cpp-b12329-win-cuda/llama-server.exe -m models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf --mmproj models/qwen3.5-4b-gguf/mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`, `Start-Process -PassThru`, PID recorded; sampler on the route PID.
4. `python -B -m curation route --profile .tmp/T-014/pilot-collect-rerun.yaml --project-root . --run-id t014r-route-1`; stop the server by PID; confirm port free and VRAM at baseline.
5. `python -B -m curation decide --profile .tmp/T-014/pilot-collect-rerun.yaml --project-root . --run-id t014r-decide-1`.
6. `python -B -m curation review-export --profile .tmp/T-014/pilot-collect-rerun.yaml --project-root . --run-id t014r-review-1` (the first run did).
7. Read-only comparison: `compare_key14.py` adapted to a rerun copy (`.tmp/T-014/compare_rerun.py`), trace of the 5 foreign keeps, keyword-by-score count, R-001 check, 10 sampled keeps and 10 reviews opened.

**Expected local calls (estimate, not a benchmark):** first run 76 (63 own, 8 candidate, 5 keyword). The folder-review rule is unchanged (921 of 1003 rows skip S7 while `min_coherence` is 1.0), so the base stays about 60 to 80; every keyword of a healthy `partial` row is now asked (about 13 healthy partial rows × 2 to 3 keywords, upper bound about 40, vs 5 before): **about 90 to 130, ceiling 1200** (cap trips only on a bug). The new calibrator moves the bands, so the range is wide. 0 paid calls (all roles `main`, cloud budgets 0, loopback).
**Time:** S6 plus S7 at about 0.46 s per request (first run 34.7 s for 76): about **1 to 2 min**; with server load, preflight and teardown, route about 5 min; decide and review-export about 1 min each; the whole job about **10 min**, then the comparison.
**VRAM baseline plan:** now 0 of 8151 MiB, no compute app; again after the PM's peer notice, immediately before the server start (written to `runs/…/baseline.txt`); server about 3.2 GB resident, sampled peak about 3.4 GB in the first run; after teardown: 0 MiB ±64 MiB, no process of mine on the GPU, port 8089 free; a difference is a defect, reported.
**Finish line:** route, decide and review-export end with exit 0 (or a refusal recorded with its reason); comparison table, five traces, keyword-by-score count, R-001 check, 20 items opened with verdicts; server stopped by PID, port free, VRAM at baseline; scratch removed except small cited reports and the three `-rerun` profiles.
**Awaiting the PM's go (after the GPU peer notices).**

## Worker log

**Go (2026-11-16): PM approved Step 0, questions 1-3 yes.** All results: smoke, uncalibrated (identity-map S7, no probability); nothing enters thresholds, calibration or evidence. Records in `runs/t014-rerun-2026-11-16/` (`baseline.txt`, `route.*.log`, `decide.*.log`, `review.*.log`, `route.vram.txt`, `compare_rerun.out.txt`, `sample_rerun.out.txt`, `server.*`, `pids.txt`).

**Preflight.** `nvidia-smi` 0 of 8151 MiB, no compute app, port 8089 no listener (twice: before `copy_cal_rerun.py` and again right before the server start). Gate `REFUSED: no approval manifest t014-rerun.json` only (same as the first run). Model files equal the T-022a Hub record (sizes, SHA-256 `79aa0b58…`, `cd88edcf…`). `copy_cal_rerun.py`: fit-1 file kept as `data/t014-pilot/work/router_calibrator.fit1-first-run.json` (`5b799616…`), fit-3 copied (815 bytes, sha256 `f99c644d2470b249a46bcadf7fc88298142f8f8eb772017491bd2cd618c33e58`). `check_local_only.py`: roles `main`, loopback, cap `{main 1200, cloud_claude 0, cloud_gemini 0}`: PASS.
**Server** (flags as the first run, `--help` re-read): PID **31172**, 127.0.0.1:8089 only, `/health` ok, 3232 MiB resident. Sampler PID 34000.
**route** `t014r-route-1` **exit 0**: S6 `done`, 7 shards, 1003 rows, bands **partial 80, uncertain 923** (identical to the first run), warning `RELATIONS_ABSENT`; S7 `done: 76 queued, 11 request(s) sent` (7.4 s), `CALIBRATION_MISSING x76`, all rows `unadjudicated`. 65 of the 76 answers were reused from the first run's answer store (the key `ask_key` is the exact request: same image, prompt, role, backend, so the same request needs no second call, `S7-vlm.md:42`); 11 were new. **Local calls this run: 11; 0 paid; cap 1200 not reached.** Request kinds over the 76 rows: own 63, keyword 13, candidate 0 (first run: own 63, candidate 8, keyword 5). **Server stopped** by `Stop-Process -Id 31172`: alive False, listeners on 8089 **0**, no `llama-server` image, sampler gone. **VRAM: sampled peak 3372 MiB** (1 s samples, not a measured peak; baseline 0), **end 0 MiB**, compute apps 0.
**decide** `t014r-decide-1` **exit 0**: S8 7 shards, bindings answered 76 / queued 76 / repeated 0; S9 `done`; `exports/t014r-decide-1/`, `exports/latest.json` now points to it (`exports/t014-decide-1/` stays). **review-export** `t014r-review-1` **exit 0**: 126 batch files, 1003 items, 0 unresolved. No GPU after the server stop; VRAM 0 MiB after both.

**Comparison** (`compare_rerun.py`, read only; key = 1124 `labels_gt` rows of `sc-f786b53b9e4a4cb3`, all found in both manifests):
| | first run (`t014-decide-1`) | rerun (`t014r-decide-1`) |
|---|---|---|
| keep | 11 | **0** |
| review | 992 | 1003 |
| duplicate | 122 | 122 |
| invalid | 2 | 2 |
| no_match | 0 | 0 |
| tagged rows | 11 | 0 |
| review reasons | `FOLDER_UNHEALTHY` 921, `UNCERTAIN_CONCEPT` 65, `NSFW` 6 | 921, 76, 6 |
| removed reasons | NEAR_DUP 115, EXACT_DUP 7, ANIMATED 1, TRUNCATED 1 | identical |
| key `keep` (661) | review 656, keep 5 | review 661 |
| key `None` (463) | review 336, duplicate 121, keep 6 | review 342, duplicate 121 |
| near-dup groups merged | 118 of 188 | 118 of 188 |

- **Keyword tags kept by score alone: 0** (the rerun has no keep row and no tag; `present_by_score` is False for all keywords: the cut is the sentinel).
- **R-001: no key `keep` removed; forbidden-outcome hits 0; removed rows without a reason code 0.**
- **The 5 foreign keeps of the first run** (all 5 now `review`, reason `UNCERTAIN_CONCEPT`, tags none; band `partial`, 3 or 2 keywords, folder healthy, none by score; S7 asks one keyword per cluster, `max_calls_per_cluster 1`):
  | Image (folder `Khan_man_tron_ao_ngu_than_non_quai_thao` unless noted) | Key | Rerun S7 (keyword asked, raw p; `unadjudicated`) | Decision |
  |---|---|---|---|
  | `203a031c…png` (pink áo dài) | Áo bà ba | kw 1, raw 0.79 | review |
  | `481b9a38…jpg` (pottery wheel) | Làm gốm | kw 1, raw 0.24 | review |
  | `b429bb6f…png` (soldiers in a field) | Biên phòng | kw 0, raw 0.81 | review |
  | `d4366170…jpg` (green blouse) | Áo bà ba | kw 0, raw 0.96 | review |
  | `Ao_giao_linh_quai_thao/d075fceb…jpg` (wooden clogs) | Guốc mộc | kw 1, raw 0.89 | review |
- **Why keep is 0, stated plainly:** S8 keeps a keyword only on a calibrated S7 yes. The identity map gives every S7 row `p_present` null (`unadjudicated`), so no keyword can be verified and every partial row goes to review, **own images included**: the 6 own first-run keeps are `review` too. That 0 is the switch working as designed on an uncalibrated run; it does **not** show that the VLM would reject the foreign images. The raw first-token answers of the 4B Q2 model say "present" for 4 of the 5 foreign images (0.79 to 0.96) and for 69 of 76 rows overall (`raw_p_present` > 0.5). With a calibrated yes at a normal cut, those 4 would likely be kept again: the failure moved from the S6 score to the VLM, as expected by T-KWLEAK ("score alone cannot verify").
- **Band counts did not move** (partial 80, uncertain 923) although the calibrator and `candidate_p_min` changed; the folder-review block (921 `FOLDER_UNHEALTHY`, `concepts.health.min_coherence: 1.0`) is unchanged, so only 82 of 1003 rows can reach S7.

**Ten first-run keeps, rerun records** (`.tmp/T-014/rerun/keeps_sample.png`; original opened, thumbnail uniform scale): outcome of the rerun is `review` for all ten.
| # | Image | Verdict |
|---|---|---|
| 1 | `Ao_giao_linh_quai_thao/44bd5285…` (conical hat, orange áo giao lĩnh; key own) | partial (correct image waits in review; raw 1.00) |
| 2 | `d075fceb…` (wooden clogs; key Guốc mộc) | meets target (no longer kept with foreign tags; the VLM raw 0.89 would have said yes) |
| 3 | `203a031c…` (pink áo dài in a field) | meets target (outcome); VLM raw 0.79 wrong |
| 4 | `2d6ff002…` (woman in red, conical hat; key own, 3 tags) | partial (correct, now review) |
| 5 | `481b9a38…` (pottery) | meets target; raw 0.24 also correct |
| 6 | `76776626…` (blue robe, hat; key own) | partial |
| 7 | `b064867c…` (green robe, hat; key own) | partial |
| 8 | `b429bb6f…` (soldiers; key Biên phòng) | meets target (outcome); VLM raw 0.81 wrong |
| 9 | `b8bd5308…` (red robe, hat; key own) | partial |
| 10 | `d4366170…` (green blouse; key Áo bà ba) | meets target (outcome); VLM raw 0.96 wrong |
**Ten rerun reviews with a VLM answer** (`reviews_sample.png`; the first 10 by content id per kind: 4 own-folder pairs, 3 keyword, 3 more own):
| # | Image (asked concept, raw p) | Verdict |
|---|---|---|
| 1 | `Hầu_đồng/0e3f2971…` ritual performer, key keep (own, 1.00) | partial (correct; review only because the answer is uncalibrated) |
| 2 | `Áo_bà_ba/ff396aa3…` woman in teal robe and conical hat, key `None` (own, 0.84) | partial (a plausible áo dài image; key has no expected outcome) |
| 3 | `Áo_bà_ba/b6827331…` pink robe, fan, key keep (own, 0.94) | partial |
| 4 | `Áo_bà_ba/7ca26f44…` classroom of pupils, key `None` (own, 0.05) | meets target (review, and the VLM correctly says no) |
| 5 | `…non_quai_thao/be85d2c2…` rice-paper rolls (keyword 1, 0.45) | meets target (review; the VLM leans no) |
| 6 | `…/2b0263b0…` party flags (keyword 1, 0.37) | meets target (review; the VLM leans no) |
| 7 | `Áo_bà_ba/c35ce384…` blue blouse woman, key keep (own, 0.83) | partial |
| 8 | `Hầu_đồng/5d912a36…` fire ritual, key keep (own, 0.99) | partial |
| 9 | `Hầu_đồng/698436ad…` shrine, key keep (own, 0.99) | partial |
| 10 | `Hầu_đồng/07c94b1a…` ceremony, key keep (own, 0.99) | partial |
No item `misses`. Every `partial` is the same cause: a correct image held in review because no calibrated VLM probability exists.

**Teardown (whole run):** server 31172, sampler 34000 gone; no route/decide process left; port 8089 free; VRAM **0 MiB** = baseline (0), compute apps 0; no `llama-server` running. Written only under `data/t014-pilot/` and `runs/t014-rerun-2026-11-16/`; `.secrets/` never opened, listed or searched; no source, `configs/` or Git write (`git status`: this task file only). Scratch: removed `.tmp/T-014/rerun/tmp` and the three `prof_*.txt`; kept the three `-rerun` profiles (hashes in Step 0, unchanged), `copy_cal_rerun.py`, `compare_rerun.py`, `sample_rerun.py` and the two sheets.
**Configuration audit (summary; no tracked change):** no source or `configs/` edit. Values: the three scratch profiles only (Step 0 table). Retained literals in the run path: none added. Override and refusal tests are the repository's (no code changed); refusal met: the approval gate (scratch profile, known). Local-only gate PASS (negative case not run).
**`not_run`:** apply (not in this brief), agent judging of the review batches, the negative case of the local-only gate, any calibrated S7 (needs `fit --vlm-calls`), a no-op `score` with the rerun profile (S1-S5 argued unchanged from the source diff, not measured).
**Noticed, not done:** (1) with the identity map every partial row goes to review: a calibrated S7 file is needed before the keep path can be judged. (2) The 4B Q2 VLM answers "present" for 4 of 5 foreign keeps: a verifier check on the wrong-folder rows is a separate experiment. (3) `FOLDER_UNHEALTHY` 921 of 1003 rows is unchanged (`min_coherence` 1.0): the fit that wrote it is still the open question of T-014-RCA Q2.

## Handoff
- **Current status:** rerun done and torn down: route, decide and review-export exit 0; 11 local calls, 0 paid; keep 11 → 0; foreign keeps 5 → 0; R-001 holds; VRAM peak (sampled) 3372 MiB, end 0 MiB.
- **What was already done:** everything above; first-run outputs stay under their own run ids; fit-1 calibrator kept beside the fit-3 copy.
- **What the next agent must do:** (PM) send "GPU free"; decide whether to fit a VLM calibration (S7) so the keep path can be exercised; do not read keep 0 as a verifier result.
- **What must not be repeated:** do not copy the fit-3 calibrator over the renamed fit-1 file again (the script asserts); do not treat the `-rerun` `candidate_p_min` as adopted (PM decision pending user review, never committed); do not use the identity map as a calibration.
