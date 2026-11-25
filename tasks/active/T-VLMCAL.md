# T-VLMCAL: VLM calibration collection on gold with Haiku (decisions 88, 188-190, 237, 243, 251)

## Brief header

- **Kind:** run (no source edit). R-006, R-007, R-004, R-001.
- **Goal:** collect Haiku answers on the gold-derived calibration set, then run the VLM fit (`--vlm-calls`) so the `vlm.*` sentinels are fitted or reported unconfirmed.
- **Done check:** ledger and run record count every request; 20-request shard read and judged; full collection finished or stopped at the cap; fit evidence report written (or `not_run` with reason); nothing running; scratch removed except cited reports.
- **Out of scope:** `apply --execute`, source edits, GPU, any request above the cap, `.secrets/` access.

## Step 0 (2026-11-16; read-only: task files, ledger folder object counts, stage/fit source reads; no paid call, no model, no GPU, no `.secrets/` access)

Read: T-ANTHFIX, T-ROW8B, VLM_VERIFIER_RULES, `fit/vlm.py`, `fit/pairs.py` docstring, `vlm/stage.py` `build_queue`, `fit --help`, `collect-artifact` source, decisions 237, 243, 251.

**Scratch profile chain.** `.tmp/T-VLMCAL/vlmcal.yaml` `extends: ../T-ROW8B/row8b.yaml` (which extends `.tmp/T-ROW8A/row8a.yaml`, which extends `configs/curation.dev.fitted.yaml`, which extends `configs/curation.dev.example.yaml`). Inherited and already exercised: all 14 scenario sources, `data_root data/t022b-cal`, `cloud_claude` backend, roles bound to it, `image_max_side 1024`, `thinking_off_wire disabled`, `structured_max_tokens 128`, `max_calls_per_cluster 1` (dev example line 171), calibration file `vlm_collect_haiku.json` (identity map, exists). Overridden here only: `vlm.budget_calls.cloud_claude`, `vlm.stage.chunk_requests`, `vlm.backends.cloud_claude.max_concurrency`. No tracked file changes.

**Population (Step 1 of the plan measures it exactly).** The S7 queue is the pure function `build_queue` over the stored S6 routing of the 14 `sc-*` scenarios of `data/t022b-cal/ground_truth` (copies/mixes of the user's gold `dataset/`, R-007): per cluster, with `max_calls_per_cluster 1`, one request: `own` (uncertain band, concept prompt), else `keyword` (partial band, the highest-p keyword, keyword prompt), else `candidate` (a candidate concept). Labels come only from gold and construction negatives (`fit/pairs.py`; own-folder negatives of `wrong_folder` / `merged_folders` under the stated pessimistic assumption); no silver, no Claude-judged label (decision 190, `fit/vlm.py` docstring); `--keyword-labels` (agent labels) is NOT passed. Size, from the earlier runs' chunk counts (chunk 20): about 920 to 940 queued pairs (row8b-route-2: 46 chunks not run + 1 run; route-4: 45 not run + 1 run); every request seen so far was `own`; `keyword` and `candidate` counts are unknown until measured (the stale route-1 rows showed 50 `candidate` rows with `IMAGE_READ_FAILED`, a one-source artifact). **Unknown, measured in Step 1:** exact N and the split by kind and scenario.

**Paid request count and cap.**
- Ledger now (folder object counts only): `data/t022b-cal/vlm-budget/calls/anthropic/26f6cf65acbd6086` **40** (20 rejected in `row8b-route-2` + 20 answered), `gemini` 2, local 50 (not Anthropic). Against the 5000 (decision 237 counts answered): **20 answered used, 4980 left**; 40 ledger objects.
- Remaining to ask: N − 20 (the 20 answered pairs resume; answers are stored per `call_id`). Expected about **900 to 920** requests, 1 per pair, first attempt (the last Haiku run answered 18 of 18 first try). Arithmetic: 940 max queue − 20 already answered = 920.
- Caps (decision 237: objects present + this run's requests): smoke shard `budget_calls.cloud_claude = 40 + 20 = 60`; full run `= 40 + (N − 20) + 5 % retry headroom`, at most **40 + 920 + 46 = 1006**, set after Step 1 gives N. Worst-case answered total after the run: 20 + 920 = **940 of 5000**. The PM states the final count in chat before the go.

**Concurrency, timeout, retries.** Smoke shard: the T-ANTHFIX / T-ROW8B smoke values (`max_concurrency 1`, `timeout_s 60`, `retries {max 1, backoff_s 1.0, max_retry_after_s 30, jitter 0.25}`; T-ROW8B Step 0 a., borrowed from the T-ROW8A local run, not measured). Full run: proposal `max_concurrency 4` (PM decision pending user review; the Anthropic rate limit of this key is unknown; the ledger admits before every send, so the cap stays exact), same timeout and retries (a retry is a counted ledger object). Measured: 18 requests in 29.2 s at concurrency 1 (`runs/row8b-route-4/route.out`), about 1.6 s each.

**Resume.** S7 is chunked (`chunk_requests`); each finished chunk commits a shard keyed by (stage hash, chunk); answers are stored per `call_id`. A stop (budget, error, kill) leaves committed chunks; rerunning the same command with a new `--run-id` resumes at the first unfinished chunk and never re-asks an answered `call_id`; the ledger objects persist, so the cap value must be raised by the same rule (present objects + new requests) for a continuation. Changing `chunk_requests` may change the stage hash (to be verified in the smoke; if it does, the 20 answered pairs would be asked again, 20 requests at most, stated before the go).

**Runtime and disk.** Concurrency 1: about 920 × 1.6 s = 25 min; concurrency 4: about 7 to 10 min (estimate, unmeasured). Run time 60 min limit. Disk: `vlm_answers` / `vlm_calls` Parquet shards plus about 1000 small ledger objects: far under 0.1 GB (estimate); no image copies (images read in place, S41); scratch under `.tmp/T-VLMCAL/`.

**Gates.** `run_approval_gate.py check --run <id> --profile .tmp/T-VLMCAL/vlmcal.yaml`: must pass, or refuse only for the missing approval manifest (reported; earlier T-ROW8B runs refused this way). `gpu_preflight`: **not applicable** (cloud backend; no local model, no GPU, no server). `nvidia-smi` not needed.

**Commands** (`PY=.venv/Scripts/python.exe`, env `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src`, `TEMP`/`TMP` under `.tmp/T-VLMCAL/`):
1. Profile check: `$PY -B -m curation.profile .tmp/T-VLMCAL/vlmcal.yaml --project-root . --mode route`.
2. Free pre-count (no paid call): `budget_calls.cloud_claude = 40` (zero new requests allowed), `chunk_requests 1`: `$PY -B -m curation route --profile .tmp/T-VLMCAL/vlmcal.yaml --project-root . --run-id vlmcal-count-1` prints `N chunk(s) not run`; plus a read-only script `.tmp/T-VLMCAL/count.py` for the kind/scenario split. Alternative if this writes unwanted stage rows: compute `build_queue` in a read-only script.
3. Smoke shard (at most 20 requests): cap 60, chunk 20: `$PY -B -m curation route --profile .tmp/T-VLMCAL/vlmcal.yaml --project-root . --run-id vlmcal-route-1`; read and judge `vlm_calls` (status, `attempts_sent`, `reason_detail`, usage tokens, warnings) and open about 10 pairs; stop if any rejection or a split by kind that the fit cannot use.
4. Full collection: new cap and concurrency in the profile, same command with `--run-id vlmcal-route-2`.
5. Fit: `$PY -B -m curation.fit --profile .tmp/T-VLMCAL/vlmcal.yaml --project-root . --run-id vlmcal-fit-1 --overlay .tmp/T-VLMCAL/overlay.yaml --scenario <the 14 sc- ids> --vlm-calls` (overlay must be `purpose: smoke`; a scratch copy of `configs/curation.dev.fitted.yaml`, so the tracked overlay is not edited; the PM merges). `fit.vlm_precision_min` is already set (present 0.99, keyword 0.99). Assumption: the fit reads the committed S7 rows under this profile's stage hash (to verify in the smoke from `fit/inputs.py` before step 5).

**What the fit writes** (`fit/vlm.py` docstring): per key (mode `structured_answer`, provider `anthropic`, `claude-haiku-5-5`, prompt, `image_max_side 1024`, image source) a `vlm_calibration.v0` artifact (Platt or isotonic by dev K-fold Brier, confirmed on test, test ECE with interval; a key with classes too small gets no entry and S7 gives `CALIBRATION_MISSING`); `vlm.keyword_verification.{form, p_min}`, `decision.vlm_present_p_min` (precision rule, 0.99) and `decision.vlm_absent_p_max` (recall rule, R-001) into the scratch overlay; an evidence report under `fit.evidence_root` (small, tracked) and bulky tables under `fit.report_root`. A fit that cannot meet a target is `not_run` or unconfirmed, reported as such, never a guessed value (R-004). Caveat: Haiku gives few distinct confidence values (T-ROW8B), so the isotonic map may have few steps.

**Configuration impact.** Scratch-only profile values: `vlm.budget_calls.cloud_claude`, `vlm.stage.chunk_requests`, `vlm.backends.cloud_claude.max_concurrency` (all `configurable`, existing validated keys, override and refusal tests exist). No new literal, no tracked change.

**Questions (ranked).** 1. Approve `max_concurrency 4` for the full run (default stays 1)? 2. Approve the free pre-count run (step 2) writing stage rows under `data/t022b-cal`? 3. Approve the scratch overlay (PM merges) instead of writing `configs/curation.dev.fitted.yaml`?

**Finish line.** Step 0 replied; no run until the PM's go.

## Run log (2026-11-16, after QA feedback)

- Gate: `REFUSED: no approval manifest vlmcal-count-1.json` (accepted by the brief). `gpu_preflight` not applicable. Profile `.tmp/T-VLMCAL/vlmcal-count.yaml` (extends row8b, cap 40, chunk 1) accepted at route level.
- (a) Pre-count `vlmcal-count-1`: exit 3, `S6 router: failed: RouterInputError: S3 is not current for source 'sc-098e622c3ce122e1': concept_health shard 44d1c4a3...: stage_hash_mismatch`; S7 skipped; 0 requests (ledger still 40 anthropic objects). Control `vlmcal-count-2` with the unchanged `.tmp/T-ROW8B/row8b.yaml`: same failure, so it is drift, not my overrides. Last good route (`row8b-route-4`) was 2026-11-15 22:26; since then T-CANDKEYS merged (71203a9, e9de689, 04d47e0 of 2026-11-16: `candidate_*`, `fit.operating_points`, refit overlay), the likely cause of the changed concept_health (S3) stage hash (not proven). Fixing needs an S3 recompute over the 14 scenarios (GPU job), outside this task. No smoke run, cap not set. Nothing running.

## Unblock and smoke (2026-11-16, QA feedback 2)

- S3 code: `concepts/plan.py:61-82` (`stage_hash`), `concepts/settings.py:197-221`: `health_view` = `scores_view` + `concepts.health.coherence_rank_fraction` + `min_coherence`; text/concepts/stats/scores views do not read them. The health step is a parent CPU step (`concepts/run.py:458-470`, `folder_counts_of` over score shards); GPU only for pending text/stats/scores tasks (`run.py:405-455`). No dry-run flag in `score --help`; proof = the run: `python -m curation score` (`vlmcal-score-1`, profile `.tmp/T-VLMCAL/vlmcal-count.yaml`): 23 s, S3 line `ran concept_health, committed before concept_text, concepts, concept_stats, concept_scores` for the sources, S0-S2, S4, S5 resumed, exit 4 (not_run filters, expected). nvidia-smi 0 MiB before and after, no GPU process.
- Health effective values (configs/curation.dev.example.yaml:82-83): `coherence_rank_fraction 0.4878`, `min_coherence 0.90`. Healthy folders (all 14 sources, `concept_health` tables): new hash 534 of 595 (89.7%); the two earlier hashes 900 of 1190 (75.6%) (older settings; T-014 pilot 5 of 35 is another data root).
- Pre-count `vlmcal-count-3` (cap 40, chunk 1): S6 bands partial 108, uncertain 823; S7 `930 chunk(s) not run, 0 request(s) sent`. Split from the S6 tables (`.tmp/T-VLMCAL/split.py`): own 823, keyword 108, candidate 0 (max_calls_per_cluster 1), all 931 under representative source sc-098e622c3ce122e1 (the 14 scenarios are copies; clusters are cross-scenario).
- Smoke `vlmcal-route-1` (`vlmcal-smoke.yaml`, cap 60, chunk 20, concurrency 1): gate REFUSED for missing manifest only; 20 requests sent, 20 answered, 0 rejected, attempts 1 each; ledger anthropic 60 objects (40+20). Rows: own, `structured_answer`, raw p 0.96 (5) / 0.98 (15), status `unadjudicated/CALIBRATION_MISSING` (collection file, expected), warnings PARAM_UNSUPPORTED, SCORING_FALLBACK (+IMAGE_FORMAT_CHANGED once: transparency, sent as PNG).
- Full run `vlmcal-route-2` (`vlmcal-full.yaml`: cap 1038, concurrency 4, chunk 20; gate REFUSED for missing manifest only): `S7 vlm: done: 931 queued, 911 request(s) sent` (20 smoke answers reused), exit 0. Ledger anthropic 60 -> 971 objects (911 new, no retry, no resend). 931 rows answered, attempts_sent 1 each, 0 rejected, 0 rate-limit or server errors. Haiku answered requests: 20 (route-4) + 20 (smoke, same pairs re-asked) + 911 = 951 objects answered of 5000 (931 distinct pairs). Queue 931 (823 own + 108 keyword) is right; the earlier "46 chunks" was the not-run count of a stopped run (chunk size 20, 931 = 46 full chunks + 11).
- Raw p: own 0.02 x10, 0.04, 0.7, 0.85 x37, 0.87 x3, 0.88 x3, 0.89, 0.90 x10, 0.92 x45, 0.93 x18, 0.94 x3, 0.95 x174, 0.955 x20, 0.96 x192, 0.963, 0.97 x38, 0.98 x246, 1.0 x20; keyword 0.90 x6, 0.92 x19, 0.93 x7, 0.94, 0.95 x49, 0.955, 0.96 x20, 0.97, 0.98 x4.
- Fit `vlmcal-fit-1` (exit 0, scratch overlay `.tmp/T-VLMCAL/overlay.yaml`, evidence `evidence/fit/vlmcal-fit-1/fit_evidence.md` + `fit_result.json`): `vlm.calibration`, `.keyword`, `.present`, `.absent` all `not_run`: dev 358 present and 0 absent labelled pairs (concept key), 102 present and 0 absent (keyword key); minimum 30 per class.
- **PM lesson:** Step 0 counted the queue but not its label balance, so 911 requests produced no calibration.
- **Negatives count (free, stored data only; `.tmp/T-VLMCAL/neg2.py`, `neg3.py`; no request):** the S6 table holds 931 clusters, all band uncertain (823) or partial (108), all with representative source `sc-098e622c3ce122e1` (kind `merged_folders`, own folder = gold folder, so every own pair is present by construction); wrong_folder copies are non-representative cluster members and enter only as candidates, which `max_calls_per_cluster 1` never queues (`vlm/stage.py:218-235`). Labels `fit/pairs.py:87-94,517-528`. Fit rows: 920 labelled (all present), `unknown_or_partial` 10, `without_label` 1 (`fit_result.json`). Minimum 30 per class: `ground_truth.min_items_per_class` (`cal_settings.py:34,122`, profile value, `design_required` in `curation.example.yaml:733`; its value in this chain is whatever `fit` printed: 30).
- Re-collection by `max_calls_per_cluster` M (new requests = requests of M minus the 931 already answered): M=2: 931 new (823 candidate + 108 keyword); concept-key labels then candidate absent dev 341 / test 429, candidate present dev 9 / test 23, own present dev 358 / test 454; keyword key stays dev 204 / test 12 present, 0 absent. M=3: 1862 new; M=5: 3724 new; M=8: 6517; M=34: 16695 (candidates present dominate). Keyword absent is 0 at every M (build_queue asks only the own concept's keywords) and keyword test present is at most 12: the keyword key cannot reach 30 per class by configuration.
- The 11 own rows at p 0.02-0.04: 10 at 0.02 are `Hầu_đồng/` images (98b0f141…, b7badc76…, ae3b9aed…, ac7c7e90…, 3fd709f4…, f5a43c57…, cda833cf…, 789eca3a….jpg; ac5f7c20…, f93ecdcc….webp), split dev, gold present `Bún đậu mắm tôm`, `Hầu đồng` unknown: foreign to the folder, label None in `label_concept` (`pairs.py:90`) so dropped as `unknown_or_partial`; `own_wrong_folder` (`pairs.py:97`) exists but `vlm_rows` does not use it. 1 at 0.04 is `Chợ_Bến_Thành/49aec708eafb8378716d.jpg`, dev, gold present `Chợ Bến Thành`: a Haiku miss on a present image.
- **M=2 smoke `vlmcal-route-3`** (`vlmcal-m2-smoke.yaml`: `max_calls_per_cluster 2`, cap 991 = 971 + 20, concurrency 1, chunk 20; gate REFUSED for missing manifest only): `S7 vlm: not_run: stopped: BUDGET_EXHAUSTED; 91 chunk(s) not run, 20 request(s) sent` (expected stop at the cap). Ledger 971 -> 991. 20 sent, 20 answered, 0 rejected, attempts 1. No re-ask: the 20 sent call_ids are all candidate kind and none is among the 931 earlier call_ids; the 30 own rows of the new stage hash were rebuilt from the answer store (the ledger grew by exactly 20). Labels (`sm.py`): 20 candidate rows, all gold absent (14 dev, 6 test); raw p: 0.02 x5, 0.04 x4, 0.06, 0.1, 0.8, 0.85, 0.9, 0.92 x7. 9 of 20 candidate rows have raw p 0.8-0.92 although gold says absent (Landmark_81 vs HCMC skyline images, Ấm_tích vs Làm_gốm 0.8, Hu_tieu_nuoc vs Pho_bo 0.92). **PM visual check (assumption, not verified by me):** in `58930c27…` and `03b87e5f…` the tall stepped tower is the Vietcombank Tower by the Me Linh square, not Landmark 81; my "label looks wrong" reading of those images was mistaken. The gold-absent labels hold; these rows are Haiku false positives, which is what the absent class must teach the calibrator. Construction negatives stay as documented in `fit/pairs.py:13-14`; the earlier "contaminated" claim is withdrawn.
- **Full M=2 run `vlmcal-route-4`** (`vlmcal-m2-full.yaml`, cap 1949, concurrency 4, chunk 20; gate REFUSED for missing manifest only): `S7 vlm: done: 1862 queued, 879 request(s) sent`, exit 0; ledger 991 -> 1870; 0 failed, 0 rejected, 0 rate-limit/5xx. 1862 distinct call_ids answered (823 own, 823 candidate, 216 keyword). Expected 911 new requests, 879 sent: 32 fewer, reason not established. Answered (decision 237 counts) 1850 of the 3000 of decision 259 (1870 objects minus the 20 rejected).
- **Fits:** `vlmcal-fit-2` (profile roles still `score_first_token`): calibration fitted, limits `not_run` ("0 calibrated keys ... in its configured mode"); `vlmcal-fit-3` (`vlmcal-m2-fit.yaml`: both roles `mode: structured_answer` with `output.format: json_schema`, scratch only): calibration fitted (concept key, isotonic; keyword key left out: 204 present, 0 absent), `vlm.present` unconfirmed (cut 0.981651, precision dev 267/269 = 0.9926, test 259/268 = 0.9664 < 0.99), `vlm.absent` not_run (capped below present), `vlm.keyword` not_run. Test ECE 0.1302 [0.1068, 0.1541], Brier raw 0.1714 -> calibrated 0.1502. Evidence `evidence/fit/vlmcal-fit-3/fit_evidence.md`, `fit_result.json`; curve `runs/fit/vlmcal-fit-3/curve_vlm.present.parquet`; scratch overlay `.tmp/T-VLMCAL/overlay.yaml`.
- **Side effect (to decide):** the fit writes its fitted calibration to the profile's `vlm.stage.calibration_artifact`, which was `vlm_collect_haiku.json`, so `data/t022b-cal/vlm_collect_haiku.json` (the collection identity map) was overwritten by the fitted isotonic map (copy: `.tmp/T-VLMCAL/fitted_calibration_fit3.json`). A further S7 run on these profiles would now give calibrated p instead of raw rows.
- **Artifact restore and root cause (2026-11-16):** `vlm.stage.calibration_artifact` is one key that S7 reads as the collection identity map and the fit writes as its fitted map; my fit profile `vlmcal-m2-full.yaml` (the collection profile) set it to `vlm_collect_haiku.json`, so `vlmcal-fit-3` overwrote the collection file. The tracked example has the same single shared key (`configs/curation.example.yaml:516`, `vlm_calibration.json`) and nothing refuses a fit run with the collection profile (collect-artifact only refuses its own `--name`); not edited. Restored with `collect-artifact --profile .tmp/T-VLMCAL/vlmcal-collect.yaml --run-id vlmcal-collect-2 --name vlm_collect_haiku.json` (the old `row8b-collect.yaml` is stale after T-ANTHFIX and was refused at load): `fit_id collect-identity`, 2 keys (`score_first_token`), sha `94b4c8ad…17d8` = the original artifact's. A load of it (`.tmp/T-VLMCAL/dry.py`, no request) reports `collect: True`. Fit profile `vlmcal-m2-fit.yaml` now writes `vlm_fitted_haiku_scratch.json`. Fitted map kept at `.tmp/T-VLMCAL/fitted_calibration_fit3.json`.
- **Per-role effect** (`.tmp/T-VLMCAL/role.py`, fit's `apply_isotonic` (= `np.interp`, `calibration.py:171-173`, so my earlier `np.interp` samples were the fit's own apply), `reliability`, `brier`): own present dev n 358 raw bins [1,0,0,0,357], calibrated <0.5: 12, <0.2: 3, recall at cut 0.981651: 259/358 = 0.724; test n 454 raw [0,0,0,1,453], <0.5: 89, <0.2: 58, recall 238/454 = 0.524. ECE/Brier raw -> calibrated: own dev 0.0385/0.0042 -> 0.0634/0.0225; own test 0.0513/0.0041 -> 0.2039/0.1440; candidate dev (9 present of 350) 0.2157/0.1610 -> 0.0648/0.0436; candidate test (23 of 452) 0.3912/0.3394 -> 0.1991/0.1564.
- **Per-role calibration by configuration:** not possible: the key is `KEY_FIELDS` (mode, provider, model, revision, prompt_id, image_max_side, image_source) (`vlm/stage_calibration.py:25-33`, `fit/pairs.py:475-483`), no request kind; own and candidate items both use the SCORER role and prompt (`vlm/stage.py:224,234`), the fit pools by role (`fit/vlm.py:228-229`).
- **879 vs 911:** answers are keyed by `ask_key` (prompt text, content id, preparation: `vlm/stage.py:343-355`). The answer store holds 1850 distinct Anthropic ask_keys (971 written up to the smoke end, 879 during the full run; `.tmp/T-VLMCAL/ans.py`); 971 = 951 queue answers + 20 older answers (route-4, not part of this queue; inferred from the arithmetic), so the 1862 queue items map to 1830 ask_keys: 32 items share an ask_key with another item and were answered once. Which items collide was not listed.
- Fit reader: `fit/cal_inputs.py:118-131` `_vlm_calls` reads `store.read_state(STAGE, shard_id_for("vlm", index))` for index 0,1,... until a state is missing, no stage-hash comparison in that function; so chunk indices must be contiguous and `chunk_requests` must stay 20 in the full run.

---

# T-VLMCAL (2026-11-25): why every S7 answer is `CALIBRATION_MISSING` (Step 0 only)

Appended, not overwritten: the section above is the closed 2026-11-16 collection task of the same id. Kind: feature. R-001, R-004, R-006, R-007, R-008, R-031, R-040; decisions 358-364, 507. Head `b40a405c`. CPU only, 0 VLM calls, no held-out label read, nothing written to any store. Script `.tmp/T-VLMCAL/repro.py`, output `.tmp/T-VLMCAL/repro.out` (69 lines).

## 1. Root cause on current bytes (reproduced)

**It is not a key mismatch.** The fitted file has an exact entry for every stored row. The cause is which file the profile names, plus a stage that accepts the collection identity map in any run without complaint.

- **Writer.** `fit/vlm.py:397-401` builds the doc (`schema vlm_calibration.v1`, one entry per fitted key). Each key comes from `fit/pairs.py:583-597` `calibration_key_of`: mode, provider, model id, revision, prompt id, `image_max_side`, `IMAGE_SOURCE_ORIGINAL`, group. A test already pins it equal to the S7 key. The doc is written under `fit.vlm_artifact` (`fit/cal_settings.py:143`, refused when it equals the collection name, `:145`; `vlm.py:470`). The fit adopts `vlm.stage.calibration_artifact: <fit.vlm_artifact>` as an overlay value (`vlm.py:461`, `fit/owned.py:32`). Identity is `{fit_id, evidence_report}`, and `sha256` is `body_sha256` (`router/artifact.py`). When a kind is blocked, nothing is adopted (`vlm.py:404-435`, T-E2ESRC). So the T-E2ELARGE open item "VLM fit adopts a file S7 refuses" is **already closed in code**.
- **Lookup.** `vlm/stage.py:779` calls `load_calibration(store, settings.calibration_artifact)`. The start check at `stage.py:780-794` only asks `calibration.has(key)` for each kind. The collection identity file (`fit_id collect-identity`, written by `fit/artifacts.py:216`) has an entry for every kind, so **S7 starts**. Then `row_from_answer` (`stage.py:703-708`) calls `Calibration.calibrate`. That returns `None` whenever `collect` is true (`stage_calibration.py:80-84`), so every row gets `unadjudicated`/`CALIBRATION_MISSING`. The same reason code is used for "no entry for this key" and for "collection file by design".
- **Reproduction, root `.tmp/worktrees/t032/runs/t032p3/c-cal`** (profile `.tmp/worktrees/t032/.tmp/T-032P3/c-cal.yaml`; run with the t032 worktree's `src`, because the profile uses probe keys main does not have. `git diff e0ca667f b40a405c` is empty for `vlm/stage*.py`, `fit/vlm.py`, `fit/pairs.py`, `fit/artifacts.py` and `fit/collect.py`, and `router/artifact.py` only differs by a refactor):
  - The effective `vlm.stage.calibration_artifact` is `vlm_collect_haiku_e2e.json` (`collect=True`). The chain is c-cal → `T-032X/a-cal` → `T-032/t032-cal` → `calxb-layer` → `overlay.router.yaml` → `configs/curation.dev.e2elarge.cal.yaml` → `configs/curation.dev.e2elarge.yaml:108`. The VLM fit overlay (`T-032/overlay.vlm2.yaml:139`, fit `e2e-cal-vlm2b`) sits only on the held-out chain (`held2-layer.yaml:6`).
  - `vlm_calibration_fitted.json` (`fit_id e2e-cal-vlm2b`, `sha256:a7569f43aca7…`) is in the same root with 3 entries: own, candidate, keyword, all `structured_answer`/`anthropic`/`claude-haiku-5-5`, 1024 px.
  - `vlm_calls`: 9,398 own, 6,780 keyword and 22,006 candidate rows, all under stage hash `12d65a4c…` (= `stage_hash` with the collect file), all `CALIBRATION_MISSING`. Under this profile, **38,184 of 38,184** rows find an exact entry in the fitted file and 0 a usable one in the collect file.
- **Contrast, root `c-run` (held-out; only status counts read, no label).** The profile names the fitted file. Its current stage hash `d63add50…` holds 6,726 own, 5,310 keyword and 15,720 candidate rows, all `ok`. The 9,252 `CALIBRATION_MISSING` rows are an older version (`12d65a4c…`) left in the store. T-032N `vlm_status.py` globs every stored version, so its "same holds on held-out" is wrong for the current version. T-E2ELARGE's 14,118-call finding is the same mechanism: the held-out S7 ran before the fit, on the collect file.

## 2. The bug class

Every place where the `fit` mode writes a file that a stage later reads through a profile-named filename:

| Artifact | Writer | Lookup | Pre-fit guard | Bound to the fit that made it? | Shares the defect? |
|---|---|---|---|---|---|
| VLM calibration | `fit/vlm.py:397-470` | `vlm/stage.py:779` | none: the pre-fit value is a real file (the collect map) | no (only the sha in the stage hash, `stage.py:437`) | **yes, observed** |
| Router calibrator | `fit/router.py:440` | `router/calibrator.py:110` | `router.calibrator.kind: fit_from_gt` sentinel | partly: kind and `embedding_model_id` (`calibrator.py:116-137`); any file of the same kind and model from another fit is accepted | latent (stale or foreign file) |
| Router reference | `fit/router.py:535` | `router/calibrator.py:177` | `router.reference` absent | as the router calibrator | latent |
| External-validation calibrator | none (frozen input) | `fit/external.py:104` | profile path | shape check | latent, low |
| Probe calibrator (t032 worktree only) | `fit/probe.py` | concepts probe | sentinel | sha bound by T-032 RR2-1 (`parse_json`) | binds; merge risk |

Fitted cut values (thresholds) are not part of the class: their pre-fit value is a `fit_from_*` sentinel, and `Config.check_mode` (`profile/config.py:197-207`) refuses it.

## 3. Fix design (one mechanism, R-004 kept)

**Fit-bound artifact identity.** Each artifact key gets a sibling identity value. The fit adopts the identity together with the name, from the bytes it wrote (`<key>_sha256`: `vlm.stage.calibration_sha256`, `router.calibrator.artifact_sha256`, `router.reference.artifact_sha256`). Its pre-fit value is a `fit_from_gt` sentinel, so the existing `check_mode` refusal makes a profile without the fit overlay fail loudly at load. Every loader hashes the bytes it parsed (one read, as RR2-1's `parse_json`) and refuses a mismatch, naming the key, the expected and actual sha, and the file's `fit_id`. No value is typed by hand.

**VLM collection made explicit.** A required `vlm.stage.calibration_use: collect | adjudicate` (enum, no default):
- `collect` takes only a `collect-identity` file, with its sha printed by `collect-artifact` and set as artifact identity. Its rows get a distinct reason `CALIBRATION_COLLECT`.
- `adjudicate` refuses a `collect-identity` file outright.
- `CALIBRATION_MISSING` then means only "no entry for this exact key", and the start check already refuses that per kind.

Narrow alternative dropped: only re-pointing the c-cal profile chain at the fitted file. It fixes one root and leaves the silent-inert path.

**Configuration impact**

| Value | Path | Validation | Example | Tests (override / refusal) | Literal class |
|---|---|---|---|---|---|
| VLM calibration identity | `vlm.stage.calibration_sha256` (new) | `sha256:` + 64 hex, or sentinel | `fit_from_gt` in `curation.example.yaml`; set by the fit overlay | fitted sha loads / mismatch and sentinel refused | artifact-bound |
| Collection or adjudication | `vlm.stage.calibration_use` (new) | enum, required | `adjudicate` in example; `collect` in the dev collection profiles | collect run keeps raw / collect file under `adjudicate` refused | configurable |
| Router calibrator identity | `router.calibrator.artifact_sha256` (new) | as above | sentinel; fit overlay | as above | artifact-bound |
| Router reference identity | `router.reference.artifact_sha256` (new) | as above | sentinel; fit overlay | as above | artifact-bound |
| Artifact names | existing `*.artifact`, `fit.vlm_artifact` | existing | existing | existing | configurable |

Retained literals:
- `COLLECT_FIT_ID`: artifact-bound.
- `IMAGE_SOURCE_ORIGINAL`, `SCHEMA_ID`, `VLM_ARTIFACT_KEY`, the new reason `CALIBRATION_COLLECT` and the new `*_sha256` key paths in `fit/owned.py`: protocol-bound.

## 4. Tests that fail on main first, and offline re-adjudication

1. **VLM round trip:** `fit_vlm` on synthetic rows, then write the artifact, apply the adopted overlay, `run_adjudication` with a send-refusing client double. Every row `ok` with `p_present`, 0 sends.
2. **Same profile without the overlay:** refused at load. Today it passes silently with `CALIBRATION_MISSING`, so the test fails on main.
3. **Collect file under `adjudicate`:** refused. Fails on main (it starts).
4. **VLM sha mismatch** (a valid fitted file from another fit): refused, naming the key. Fails on main.
5. **Router calibrator and reference:** round trip, then a same-kind, same-model file from another fit is refused. Fails on main.
6. **Hypothesis property test on the sha and enum validator** (`ci` profile).
7. **Existing pins:** `calibration_key_of` == `calibration_key`, and the T-E2ESRC not-adopted test.

**Re-adjudication without new calls: yes.** Calibration is applied at read time (`stage.py:666`) and answers are stored by `ask_key`. A route run with the fitted file gives a new stage hash, and its chunks are rebuilt from the answer store. `c-run` already shows this: the version `d63add50` exists, and T-E2ELARGE's follow-up made 0 new held-out calls. Safety net: `vlm.budget_calls` = the ledger objects present (decision 237), so nothing can be sent.

Keys are exact per mode and model: all rows are `structured_answer`/Haiku, and the map is the fitted isotonic map with its ECE gate, never 0.5. Caveat: on c-cal, the map `e2e-cal-vlm2b` was fitted on these same cal answers. Any D1 cut fitted there is conditional development evidence (decision 505).

## 5. Pre-mortem, questions, finish line

**Pre-mortem (ranked)**
1. Every existing overlay and dev profile lacks the new sha keys, so loads fail after the change. Migration: rerun the fits (CPU, stored answers), or add a `fit bind-artifact` sub-mode that hashes an existing file and records which fit it came from. Never hand-typed.
2. The stage hash changes, so S7, S6 and S8 versions are rebuilt. 0 calls if the budget cap is held; R-031 resume holds.
3. Merge conflict with the t032 worktree's `parse_json` and probe binding: land T-VLMCAL after or on top of it.
4. Decide or replay on a `collect` profile (T-032P3's C fit replays on the cal profile) could be refused if S8 refuses `collect`. That depends on Q2.

**Questions (ranked, each with a recommendation)**
- **Q1. Where does the binding live?**
  - **Recommended:** sibling `*_sha256` fitted values, which reuse the sentinel machinery.
  - Alternative: a sha field inside `fitted.records`, which needs a new overlay-format check.
- **Q2. Should `decide` on a `calibration_use: collect` profile refuse?**
  - **Recommended:** `decide` refuses. Read-only replays (fit) are allowed and report the VLM as inert.
- **Q3. For D1, re-adjudicate c-cal with the existing `e2e-cal-vlm2b` map, or refit first?**
  - **Recommended:** reuse it, labelled as conditional development evidence, with 0 calls.

**Finish line:** tests 1-5 fail on `b40a405c` and pass after the change. A rebind of c-cal with the fitted file gives 38,184 rows with `p_present` and the ledger file count unchanged. Ruff and mypy clean on win32 and linux. Docs updated: S7, fit, contracts, implementation-notes.

**Step budget:** about 70 tool calls (code about 35, tests about 20, rebind and docs about 15).

**Current status:** Step 0 written; no production code.

**Noticed, not done:**
- T-032N `vlm_status.py` counts superseded stage versions.
- 2,242 vs 6,726 own rows under one stage hash on c-run (repeated committed versions, not examined).

## 6. Step 0 revision 1 (2026-11-25, Codex read SOUND WITH CHANGES; decision 513: build)

Scope split, stated once: this build binds the **VLM** artifact (the observed defect) and adds the F6 name-collision check for every artifact. The router calibrator and router reference digest siblings (section 3 rows 3-4) follow the same design but are **not built here**: they add a required key to every router profile and to `router/calibrator.py`, a second migration; listed under `Noticed, not done` for a follow-up task. Their latent defect stays as section 2 says.

- **F1 (P3, record fix).** Section 1, last bullet, corrected: T-E2ELARGE's 14,118 is the total of calls; the 9,252 held-out `CALIBRATION_MISSING` rows came from the first, incomplete fit (no candidate and keyword maps), so that route ran on the collection map. No code change.
- **F2 (P2) profile transition.** `vlm.stage.calibration_use: collect | adjudicate` (enum, required, no default). The collection profile (`configs/curation.example.yaml`, `curation.dev.e2elarge.yaml`) is `collect`, names the identity file and holds `calibration_sha256: fit_from_gt`. When the VLM fit adopts a file it adopts **three values together** in its overlay: `vlm.stage.calibration_artifact` (name), `vlm.stage.calibration_sha256` (digest), `vlm.stage.calibration_use: adjudicate`. The parent stays the collection profile for refits and read-only replay (the refit guard `cal_settings.py:145` is kept). The digest sentinel is refused only in consuming modes: `profile/reads.py` skips `vlm.stage.calibration_sha256` while `calibration_use` is `collect`; S7 refuses a sentinel digest under `adjudicate`. `calibration_use` enters the S7 stage hash, so resumed chunks are rebuilt when it changes. Collect rows get the reason `CALIBRATION_COLLECT`; `CALIBRATION_MISSING` keeps only "no entry for this exact key".
- **F3 (P2) digest.** The digest is the canonical-body hash fit already publishes (`fit/artifacts.py:11`, `planned_artifact_hashes`, the file's `sha256` member, `info.calibrator_artifacts`). S7 compares it with the loaded file's verified `sha256` member and refuses a mismatch naming the key, expected, actual and the file's `fit_id`. `fit/overlay.py` `_replaced_scale` also releases a held scale-bound cut when the held or adopted digest of the named artifact differs from the hash its record cites (renamed or copied artifacts), not only when this run rewrites that name. Migration is evidence-backed: a digest comes from a fit record's `info.calibrator_artifacts` (by script for the replay below), never typed.
- **F4 (P2) deciding readers.** S7 writes `hash_parts` on each chunk state: `calibration` (file sha) and `calibration_use` (digest of the token). `StorageDecisionInputs` gets the active VLM binding (`vlm_binding`, built by `cli/compose.decision_inputs`) and refuses any committed chunk whose parts are absent or differ, eager and lazy alike (`_chunk_states` is the one chunk reader of S8 and of its digest). `decision_inputs` refuses a `collect` profile (`decide`, the review chains and the apply check consume decisions); fit replays do not go through it.
- **F5 (P2) modes.** Under `adjudicate`, S7 requires an exact entry for **every** mode `expected_modes_of` allows per kind (was `any`); a `probe` backend needs both maps or a resolved `vlm.backends.<n>.logprobs`. Under `collect` the `any` check stays (nothing is consumed). Keys stay per mode and per model.
- **F6 (P2) collisions.** `write_artifacts` refuses, before writing anything, two adopted artifacts of one name and any artifact named like the collection file (`vlm_collection_artifact`).

**Configuration impact (revised)**

| Value | Path | Validation | Example | Tests (override / refusal) | Literal class |
|---|---|---|---|---|---|
| Collection or adjudication | `vlm.stage.calibration_use` (new) | enum `collect`/`adjudicate`, required | `collect` in `curation.example.yaml`, `curation.dev.e2elarge.yaml`; `adjudicate` from the fit overlay | round trip from a collect parent / collect file under adjudicate refused; missing key refused | configurable |
| VLM calibration digest | `vlm.stage.calibration_sha256` (new) | `sha256:` + 64 lowercase hex, or `fit_from_gt` | `fit_from_gt`; fit overlay value | fitted digest loads / mismatch refused; sentinel under adjudicate refused at load and in S7 | artifact-bound |
| Artifact names | `vlm.stage.calibration_artifact`, `fit.vlm_artifact` (existing) | existing + F6 collision | existing | F6 regression | configurable |

Retained literals: `CALIBRATION_COLLECT`, `USE_COLLECT`/`USE_ADJUDICATE`, `VLM_DIGEST_KEY`, `VLM_USE_KEY`, hash-part names `calibration`/`calibration_use`: protocol-bound. `COLLECT_FIT_ID`: artifact-bound.

**Tests (extended).** T1 round trip from a collection parent: real `fit_vlm`-shaped result through `bind_artifact_values` and the overlay merge; adopted values hold name, digest and `adjudicate`; S7 on those settings gives `ok` rows with `p_present`, 0 sends. T2 adjudicate profile without the overlay (sentinel digest): refused by `check_mode('route')` and by S7 settings. T3 collect file under adjudicate: refused. T4 digest mismatch (valid fitted file of another fit): refused naming the key and `fit_id`. T5 (F3) a held VLM cut whose record cites another hash than the held digest is released. T6 (F4) S8 refuses a chunk committed under another binding; `decision_inputs` refuses `collect`. T7 (F5) probe backend with one mode's map refused under adjudicate. T8 (F6) colliding names refused before any write. T9 collect rows carry `CALIBRATION_COLLECT`. T10 Hypothesis property on the digest validator. Pins kept: `calibration_key_of` == `calibration_key`; T-E2ESRC not-adopted.

**Re-adjudication (step 7).** Offline, 0 calls: a script under `.tmp/T-VLMCAL/` reads c-cal's committed `vlm_calls` (read-only), loads `vlm_calibration_fitted.json` through the new bound loader with the digest from fit `e2e-cal-vlm2b`'s record, applies the S7 calibration rule per row (the stage's own `calibration_key` and `Calibration.calibrate`), checks unique call IDs, and writes a Parquet plus counts by kind and mode under `runs/vlmcal-readj/`. Conditional development evidence (decision 505); the D1 cache-miss gate belongs to the later D1 run.

**Progress.**
- Step 1 done: revision written; next tests T1-T10.
- Steps 2-3: code in `vlm/stage_calibration.py`, `stage_settings.py`, `stage.py`, `stage_tables.py`, `profile/model.py`, `profile/reads.py`, `decision/inputs.py`, `cli/compose.py`, `fit/artifacts.py`, `fit/run.py`, `fit/overlay.py`, `fit/owned.py`, `configs/curation.example.yaml`; new `tests/vlm/test_vlmcal_binding.py` 10 passed; `tests/vlm` 9 expected failures (custom docs unbound, F5 semantics), fixed; the three files 91 passed. Next: fit/decision/profile/cli sets.
- Step 7: `.tmp/T-VLMCAL/readj.py` (read-only on c-cal, 0 calls): digest from `runs/e2elarge/evidence/e2e-cal-vlm2b/fit_result.json` `info.calibrator_artifacts` = file `sha256:a7569f43…1181`, bound under `adjudicate`; 147 committed `vlm_calls` chunk states (all stage hash `12d65a4c…`), 9,396 rows = 9,396 unique call IDs; re-adjudicated `ok`: own 2,234, candidate 5,326, keyword 1,836, all `structured_answer`, 0 `CALIBRATION_MISSING`. Output `runs/vlmcal-readj/{vlm_calls_readj.parquet,counts.tsv}`. The Step 0 figure 38,184 was a physical file scan counting superseded versions.
- Step 6: mypy win32 and linux on the 12 changed src files: `Success: no issues found in 12 source files` (both). Ruff: 4 I001 and 4 format findings fixed by Edit; the recheck is in the handoff.
- Step 8: docs `docs/stages/S7-vlm.md`, `docs/rules/VLM_VERIFIER_RULES.md` rule 6, `contracts/README.md` (reason code), `docs/implementation-notes.md` (T-VLMCAL section).

## 6b. QA feedback round (2026-11-26): root cause of the folder failures

Root-cause runs (`-x --tb=short`, logs `.tmp/T-VLMCAL/logs/rc-*.log`, launcher PIDs recorded in `*.pid`, each checked gone): `tests/decision` 328 passed; `tests/fit` 1307 passed, 1 skipped; `tests/cli` first failure class A; `tests/profile` first failure class A; full `tests/profile` (`-n 2 --tb=line`, `full-profile.log`): 257 failed, 2176 passed, 4 errors (PID 95900 gone after the time limit). The PM lead (keys missing) is not the cause: every profile inherits both keys from `curation.example.yaml`.

| Class | Cause | Sites | Fix |
|---|---|---|---|
| B (214+9) | generated `contracts/schemas/profile.v0.schema.json` lacked the two keys (`additionalProperties: false`) | 1 file | the generator's own render (`.tmp/T-VLMCAL/schemadiff.py`, scratch output) applied by Edit |
| A | `decide` refuses the `fit_from_gt` digest of a `collect` profile (decision 513, by design) | test ready profile `tests/profile/profile_helpers.py` `READY_VALUES` (used by 48 test files); shipped collection profiles in `tests/profile/test_e2elarge_profiles.py` (decide mode); `tests/cli` fixtures over shipped/ready profiles (list after rerun) | ready profile = `adjudicate` + test-only digest; shipped collection profiles stay `collect` and the decide case asserts the refusal |
| C | config-hash pins of the 4 shipped profiles move (2 new keys) | `tests/profile/test_t030p3_schedule_profile.py` `WITH_CLOCKS`, legacy `PINNED` view | new hashes from `.tmp/T-VLMCAL/pins.py`; the legacy view drops the two keys |
| D (4 errors) | `git ls-files failed` in `test_wait_limits.py` | worktree git environment | checked against base below |

Class A in `tests/cli` (23 failed, `full-cli.log`): `tests/cli/cli_helpers.py` `write_ready` filled only sentinels, so its "state after fit" kept `collect` and `decide` refused it (`DecisionInputError: ... is 'collect'`); it now sets `adjudicate` with the digest, as the fit overlay does. Rerun `full-cli2.log`: 231 passed, 1 skipped. Profile rerun of the 8 failing files (`p-fix1.log`): 1005 passed, 1 failed (`test_a_fit_overlay_that_adopts_nothing_changes_no_value`, class A by design: decide now asserted refused). The 4 `git ls-files` errors did not recur (`test_wait_limits.py` passed in `p-fix1`).

Rerun after the schema and e2elarge fixes (`p-fix2.log`): `test_schema_export.py` + `test_e2elarge_profiles.py` 644 passed. Every recorded launcher PID (12, `logs/*.pid`) checked gone, including the time-limit kill (95900).

**Round status (QA feedback 1).** Green per folder: `tests/cli` 231 passed, 1 skipped (after fix); `tests/decision` 328 passed and `tests/fit` 1307 passed, 1 skipped (before the `READY_VALUES` and `write_ready` changes: **rerun not_run**, budget); `tests/profile`: the 9 failing files rerun green (1005 + 644), the full folder not rerun (20 min). `tests/vlm`: 91 + 10 earlier, not rerun after helper changes. **not_run:** red-on-base proof (`git archive` denied by the worker git policy; a base copy built with `git show` (5.2 MB, `.tmp/T-VLMCAL/mkbase.sh`) with the behaviour-only probe `.tmp/T-VLMCAL/test_probe_red.py` (no new symbols, so base fails at the assertion) could not collect: the root `tests/conftest.py` chain needs `protected_names`, `checkout_guard` and more; next step: a minimal scratch conftest that only puts `tests/vlm` and `tests/profile` on `sys.path`); mutants (budget); ruff/mypy recheck on `tests/cli/cli_helpers.py`, `tests/profile/*` edits.
**Expected pin moves (premerge):** `WITH_CLOCKS` config hashes of the 4 shipped profiles (updated here); S7 and S8 stage hashes (S7 adds `calibration_use`; S8 reads the two keys); S7 chunk states v2 with `hash_parts`; `profile.v0.schema.json` (updated); `test_config_key_effect` gains two keys; the configs sweep: every shipped profile is `collect` and refused by `decide` at load.

Shipped configs: all 15 under `configs/` extend `curation.example.yaml` and are collection profiles (no fitted VLM file exists for any): `collect` + `fit_from_gt` is the value their role needs; none is changed.

## 7. Handoff (2026-11-25)

**Configuration audit**

| Value | Validated config | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `vlm.stage.calibration_use` | `profile/model.py` enum; `stage_settings.vlm_binding_of` | `collect` in `curation.example.yaml` (inherited by every dev profile) | T1 (fit overlay sets `adjudicate`), T3 (collect rows) | T2 (missing key), T3 (collect file under adjudicate, fitted file under collect), T6 (`decide` refuses collect) | configurable |
| `vlm.stage.calibration_sha256` | `model.py` pattern + `fit_from_gt`; `vlm_binding_of`; `reads.refusals` exception for collect | `fit_from_gt` | T1 (adopted digest), T10 (Hypothesis) | T2 (sentinel under adjudicate at load and in settings), T4 (mismatch) | artifact-bound |
| `vlm.stage.calibration_artifact`, `fit.vlm_artifact` | existing + `artifacts.check_names` | existing | existing | T8 (collision, collection name) | configurable |

Literals: `USE_COLLECT`/`USE_ADJUDICATE`, `DIGEST_PATTERN`, `VLM_USE_KEY`, `VLM_DIGEST_KEY`, `PART_CALIBRATION`/`PART_USE`, `CALIBRATION_COLLECT`, `DIGEST_OF`: protocol-bound; `PLACEHOLDER_SHA` (tests): test-only.

**Expected pin moves at premerge:** S7 stage hash (adds `calibration_use`); S7 chunk states become state v2 (`hash_parts`); profile schema export and `test_config_key_effect` gain the two keys; S8 read rules gain two paths; the configs sweep sees `collect` + `fit_from_gt` in every profile that extends the example; `contracts/schemas` profile export if generated.

**Verification of checkpoint 1 (fresh worker, 2026-11-25; CPU only, 0 VLM calls; every run through `test_slot.py`, one folder at a time, memory checked before each; logs `.tmp/T-VLMCAL/logs/`).**

| Check | Result | Log / PID |
|---|---|---|
| `tests/decision` | 328 passed | `v-decision2.log`, 18384 |
| `tests/fit` | 1307 passed, 1 skipped | `v-fit2.log`, 68860 |
| `tests/vlm` | 938 passed, 1 skipped | `v-vlm.log`, 46300 |
| `tests/profile` (full folder) | 2437 passed, 2 skipped in 1340 s | `v-profile.log`, 101848 |
| `tests/cli` | 231 passed, 1 skipped (QA round 1, `full-cli2.log`); since then only a comment line moved in `cli_helpers.py` | not rerun |
| Red on `18e9fa56` | behaviour probe `.tmp/T-VLMCAL/test_probe_red.py` (6 tests, only APIs present on base): base 6 failed at the intended assertion (lines 45, 56, 79, 105 `DID NOT RAISE`; 68 `{'CALIBRATION_MISSING'} == {'CALIBRATION_COLLECT'}`; 94 held cut kept); head 6 passed with `test_vlmcal_binding.py` (16 passed) | `red-base4.log` 26832, `green-head2.log` 37768 |
| Mutants (10, scratch `head` copy, `-o pythonpath=<head>/src`) | 10/10 killed by `test_vlmcal_binding.py`: M1 digest mismatch, M2 collect file under adjudicate, M3 F5 any-not-every, M4 collect reason, M5 S8 binding compare, M6 held-cut digest, M7 name collision, M8 bound use, M9 sentinel under adjudicate, M10 use in stage hash (1-3 failures each) | `mutants.tsv`, `mut-*.log` |
| Lint (21 changed `.py`) | `All checks passed!`; `21 files already formatted` (after 1 fix); mypy win32 and linux `Success: no issues found in 21 source files` | `lint2.log` |

Red-on-base harness: `.tmp/T-VLMCAL/mkcopy.sh <name> <rev>` copies src, `tests/{vlm,profile,storage}`, configs, `contracts/schemas`, pyproject (6.5 MB) and restores the changed files by `git show 18e9fa56:<path>`. It adds a scratch root conftest (the real one imports `protected_names`/`checkout_guard`; it guards the checkout, not behaviour) and a scratch `tracked_copy.py` that walks the copy, because the copy is not a Git repository. The first probe run showed a probe defect, not a code defect: the ready test profile carries a placeholder digest, and S7 rightly refused a collection file of another digest under `collect`. The probe now binds the file's own digest.
**Tests with no base-compatible form** (`test_vlmcal_binding.py` fails at import on base: `s7s_bind`, `check_names`, `vlm_binding_of` and the binding constants do not exist there): T1 (the round trip asserts adopted digest and use keys that base never writes; the closest behaviour, a collect file used for adjudication, is probe F2), T2 (sentinel under adjudicate: base refuses the unknown key, not the sentinel), T6 (S8 compares `hash_parts` that base chunks do not carry), T10 (the digest validator does not exist on base), the stage-hash test (no `calibration_use` key on base). The rewritten `test_s7s_stage.py` and `test_answer_modes.py` cases assert the new behaviour through the same paths as probes F2/F5.
Root cause fixed this round (scratch only): `.tmp/T-VLMCAL/run.sh` ran pytest from the main checkout, so tests that resolve `configs/...` against the cwd read main's profiles without the new keys (fit: 25 failed, 36 errors). The runner now runs from the worktree root and calls `test_slot.py` by absolute path. Tracked change this round: `tests/cli/cli_helpers.py` comment moved above line 48 (format).

**not_run:** `tests/cli` rerun after the comment-only edit (no behaviour change; PM premerge sweep covers it); premerge pin suites, `test_evidence_hash_scopes`, `test_json_depth`, the configs sweep, `test_config_key_effect` (PM at premerge; expected pin moves above and in 6b); the router calibrator/reference digest siblings (scope split, section 6).

**Current status:** checkpoint 1 verified: the named folders are green, red-on-base evidence holds for every behaviour that has a base-compatible form, 10/10 mutants are killed and lint is clean. The one tracked edit (format) is uncommitted; ready for review.
**What was already done:** sections 6-7, the code and tests of commit `d473198c`, `runs/vlmcal-readj/` (9,396 unique call IDs, 0 `CALIBRATION_MISSING`), this verification.
**What the next agent must do:** the fresh review (high risk: evidence binding, two reviewers per section 13); PM premerge pin sets (section 6b list); a follow-up task for the router digest siblings.
**What must not be repeated:** the Step 0 physical-scan count (use committed chunk states); any VLM request for re-adjudication (stored answers suffice); running pytest from the main checkout for this worktree (cwd-relative `configs/` reads main's profiles); bare `bash` from Python on Windows (resolves to WSL).

**Verify progress (fresh worker, 2026-11-25).**
- Step 1: `.tmp/T-VLMCAL/run.sh` changed into the main checkout, so tests that resolve `configs/...` against the cwd read main's profiles (first fit rerun: 25 failed, 36 errors, `calibration_use` missing); the runner now runs from the worktree root (scratch fix, no tracked change). Green: `tests/decision` 328 passed (PID 18384), `tests/fit` 1307 passed 1 skipped (PID 68860), `tests/vlm` 938 passed 1 skipped (PID 46300), logs `v-*.log`. Next: full `tests/profile`.
- Step 4 (lint, `.tmp/T-VLMCAL/lint.sh`, every `.py` changed since `18e9fa56`, 21 files): first run 1 format finding (`tests/cli/cli_helpers.py:48`, the comment pushed the line past the limit; comment moved above it by Edit); recheck `All checks passed!`, `21 files already formatted`, mypy win32 and linux `Success: no issues found in 21 source files`. Scratch copies `base` (18e9fa56 bytes) and `head` built by `.tmp/T-VLMCAL/mkcopy.sh`, 6.5 MB each; next red-on-base and mutants.

**Noticed, not done:** router calibrator/reference digest siblings (latent defect, section 2); T-032N `vlm_status.py` counts superseded versions; `StorageDecisionInputs(vlm_binding=None)` default kept for unit doubles.
