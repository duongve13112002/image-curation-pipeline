# T-014-RCA: why foreign images were kept with folder tags, and the folder-health cut of 1.0

Read-only scout after the T-014 pilot (`tasks/active/T-014-pilot.md`, Worker log and handoff). Standing rule S31: root cause and the full bug class before any fix. R-001, R-002, R-003, R-004, R-006; decisions 210, 223, 226.

## Brief header

- **Goal:** (1) for each of the 11 S8 `keep` rows of run `t014-decide-1` (data root `data/t014-pilot/work`), the exact chain of stored values and source lines that produced `keep` and its tags, and whether that chain matches the documented policy; (2) where `concepts.health.min_coherence: 1.0` in `configs/curation.dev.fitted.yaml` comes from (fit, evidence file, data) and whether it is a real fit or a degenerate result.
- **Done check:** a table of the 11 keeps (path, key truth, band, the S6 and S8 values read, the rule line that decided, tags and their source); a verdict per question: `defect` (with severity P0-P3, file:line, minimal fix proposal, tests to add) or `design` (with the doc line); the bug-class sweep (every other path that can keep or tag on one signal).
- **Scope:** reads of `src/`, `docs/`, `configs/`, `evidence/`, the stored tables under `data/t014-pilot/` and `data/t022b-cal/`; read-only scripts under `.tmp/T-014-RCA/`; this task file.
- **Out of scope:** any source, config or doc edit; any GPU, server or model call; reruns of stages.

## Findings

**Step 0 (read-only scout, continued without a stop).** Unknowns: none blocking. Plan: (1) trace the 11 keeps through stored tables and source; (2) trace the health fit; (3) sweep. Finish line: the table, two verdicts, the sweep. Labels: **SV** source-verified, **EXP** experiment (stored data), **ASM** assumption. Scripts and outputs: `.tmp/T-014-RCA/{trace,kwdist,health}.py` and `*.out.txt` (about 50 tool calls). No source, config, doc or Git write; no model, GPU, network call; `.secrets/` untouched.

## Q1. Why 11 keeps, 5 of them foreign

**Verdict: defect, P1** (D1), plus a **policy gap** (D2, needs a user decision) and a latent P3 (D3). Not a bug in the S8 rule as written: S8 did what S6 and the docs say; the signal it trusted is wrong.

### The 11 keeps (EXP: `trace.py`, run `t014-decide-1`; all `concepts` health `True`, band `partial`, `folder_review` false)
| # | Path (tail) | Key truth | S6 `keyword_p` (by score, cut 0.6349) | S7 rows | S8 tags, reason | Decided by |
|---|---|---|---|---|---|---|
| 1 | `Khan_man_tron…/203a031c…png` | foreign (`Áo bà ba`) | .9986 .9981 .9361: all 3 | 1 candidate, `unadjudicated` | 3 tags, none | keyword score alone |
| 2 | `…/2d6ff002…jpg` | own, 3 tags | .9979 .9359 .9994: all 3 | candidate `unadjudicated` | 3 tags (= key) | keyword score alone |
| 3 | `…/481b9a38…jpg` | foreign (`Làm gốm`) | .0182 **.9989** .0002: kw 1 | keyword kw0 `unadjudicated` | `Mấn tròn`, `KEYWORD_SUBSET` | one keyword score |
| 4 | `…/76776626…jpg` | own (copy row) | all 3 (.9985 .9486 .9998) | candidate `unadjudicated` | 3 tags (= key) | keyword score alone |
| 5 | `…/b064867c…jpg` | own | all 3 | candidate `unadjudicated` | 3 tags (= key) | keyword score alone |
| 6 | `…/b429bb6f…png` | foreign (Biên phòng) | **.945** .0012 .1926: kw 0 | keyword kw2 `unadjudicated` | `Áo ngũ thân`, `KEYWORD_SUBSET` | one keyword score |
| 7 | `…/b8bd5308…jpg` | own | all 3 | candidate `unadjudicated` | 3 tags (= key) | keyword score alone |
| 8 | `…/d4366170…jpg` | foreign (`Áo bà ba`) | .9992 .8421 .2626: kw 0,1 | keyword kw2 `unadjudicated` | 2 tags, `KEYWORD_SUBSET` | two keyword scores |
| 9 | `…/e3044d55…jpg` | own | all 3 | candidate `unadjudicated` | 3 tags (= key) | keyword score alone |
| 10 | `Ao_giao_linh_quai_thao/44bd5285…jpg` | own, 2 tags | .9982 .9971: both | candidate `unadjudicated` | 2 tags (= key) | keyword score alone |
| 11 | `Ao_giao_linh_quai_thao/d075fceb…jpg` | foreign (`Guốc mộc`) | .9967 .9893: both | candidate (concept 10 = Guốc mộc) `unadjudicated`, raw .99 | 2 tags, none | keyword score alone |

Common to all 11: S6 composite `p_present` .885 to .999 but never used (band `partial` is entered because `n_keywords > 1`); `present_p_min` 1.0 and `present_auto_accept: false` played no part; **every S7 row is `unadjudicated` with `p_present` null (identity calibration), so the VLM contributed nothing**, and an unadjudicated candidate (`doubtful`) is ignored once a keyword is present by score. Own: 6 of 11, foreign: 5 of 11, as the key says.

### Chain (SV)
1. `router/bands.py:40-43`: `p >= present_p_min` gives `UNCERTAIN` when `present_auto_accept` is false; else `n_keywords > 1` gives `PARTIAL` unconditionally (also for a sentinel `present_p_min`, `settings.py:62-68`). All 80 multi-keyword representatives are `partial` (48 with 3 keywords, 32 with 2).
2. `router/run.py:597-623` and `bands.py:68-70`: per keyword `present_by_score = p >= keyword_present_p_min` (0.6349), `p` from the keyword head with `is_own = 1.0` (`run.py:612`).
3. `vlm/stage.py:225-226`: only keywords **not** present by score are queued. A by-score keyword is never asked.
4. `decision/policy.py:295-301` (`_own_state`): `present = {present_by_score keywords} | {S7 verified keywords}`; `policy.py:361-371`: `PARTIAL` with any index gives `KEEP`, tags = those keywords, `KEYWORD_SUBSET` when fewer than all. `doubtful` is read only at `policy.py:376`, so it never blocks this branch.
5. S8 does not read `raw_p_present` or the composite for this branch.

### Is a keep on one signal allowed? (documents)
- `S6-router.md:14`: "a keyword with `p_present >= router.keyword_present_p_min` is present, and the image is routed with that verified-by-score subset ... the keywords present by score keep that evidence and are not re-asked". `S8-policy.md:20`: "partial ... per-keyword evidence (S6 scores, S7 verifier) | `keep`, tags = the keywords verified present, `KEYWORD_SUBSET`". So **one embedding-score signal is documented as enough for a keyword tag**. No document counts signals for a keep (R-001's two-signal rule is for auto-reject).
- But decision 210 (user: "Tắt auto-accept"): "route runs with the present head's auto-accept off: those pairs go to the VLM verifier or review", and `S6-router.md:10`: "When the switch is false, a pair above that cut is `uncertain` and goes to the VLM or review, including multi-keyword concepts". The same file's line 14 contradicts that intent for keywords (D2).

### Does `router.keyword_present_p_min` bypass `present_auto_accept: false`?
**Yes (SV).** `present_auto_accept` is read only at `bands.py:41` (and hashed at `run.py:105`); `keyword_present_p_min` has no switch (`settings.py:36-44`), the VLM skips by-score keywords (`stage.py:225`), and S8 keeps on them (`policy.py:361`). It is an un-switchable per-keyword auto-accept with no second signal, so decision 210 is honoured for the composite only.

### D1 (P1, defect): the keyword head's `is_own` feature is a label proxy; the fitted precision does not measure wrong-folder images
- **Where:** `router/run.py:612` (`own=True` literal for every S6 keyword), `fit/pairs.py:355-357` (training sets `is_own` true for own-folder rows, false for cross rows), `router/settings.py:18` (`KEYWORD_FEATURES`), artifact `data/t022b-cal/router_calibrator.json` keyword head: intercept -2.3966, `is_own` coef **+9.2107**, `rank_fraction` -19.279, `z` +0.891 (EXP, the file read as data).
- **Why:** in training own rows are almost all positive (`keyword_own_gold` dev present 4881, absent 0; `keyword_own_agent` 280 present, 1 absent; `evidence/fit/routerv1-fit-1/fit_evidence.md:27`) and cross rows all negative, so `is_own` separates the classes. At inference S6 passes 1 for every own keyword, so logit = 6.81 + 0.891 z - 19.28 rank_fraction; the cut 0.6349 (logit .55) passes whenever the folder's keyword is in roughly the top third of the keyword texts. The image being in the wrong folder is invisible to it. `docs/implementation-notes.md:484` already names this ("a separable, meaningless feature") and rejected the honest alternative; the agent-label join only fixed ECE. The fit's precision (dev 0.9900, test 0.9998, `fit_evidence.md:78-79`) is therefore on a population where `is_own` decides; it says nothing about the case S6 meets.
- **Reproduction (EXP, `.tmp/T-014-RCA/kwdist.py`, 80 `partial` rows):** keywords listed in the key's `known_present_tags`: 153 of 154 present by score. Keywords **not** listed: 25 of 54 present by score (upper bound of false positives: the key lists supported tags only). 14 of 20 foreign `partial` rows have at least one keyword present by score (healthy folders: 5 of 7). Observed 0.46 false-positive share vs the fitted claim of 0.99 precision; expected: a foreign image gets no own tag by score.
- **Same pattern, concept head (SV, ASM on effect):** `own=True` at `run.py:484` and coef `is_own` +9.93 in the concept head give foreign rows `p_own` .946 to .999 (rows 1, 11). With `present_auto_accept: true` the `present` band would auto-keep them; T-NOISE measured test precision 0.9688 on the same leaky labels. Not exercised in the pilot.
- **Minimal fix proposal (needs PM / user decision, R-004):** (a) remove `is_own` from both heads' feature sets (S6 and fit agree) or train it on the S6 distribution: own-folder keyword rows of an image placed in the wrong folder, labelled absent from the key's `known_present_tags` of the `wrong_folder` and `merged_folders` scenarios, `is_own` true on all, so the feature carries no label; (b) refit, refit `keyword_present_p_min` from the new curve; (c) a refusal when a head's feature separates the classes (single-feature AUC of 1.0 on dev). Dropped narrow option: raise `keyword_present_p_min` by hand (violates R-004).
- **Tests to add:** `test_keyword_head_refuses_separable_is_own_feature`, `test_pairs_wrong_folder_rows_label_own_keyword_absent`, `test_router_keyword_p_equal_for_own_and_foreign_when_features_equal` (override), `test_fit_router_rejects_feature_with_perfect_class_separation` (refusal). Mutants on the changed lines of `pairs.py` and `run.py:612`.

### D2 (P2, policy gap; the user decides)
Decision 210 and `S6-router.md:10` vs `S6-router.md:14` / `S8-policy.md:20` disagree for multi-keyword concepts, and the code follows line 14. Proposal (to ask): add `router.keyword_auto_accept` (validated bool, refused when missing; example profile, override and refusal tests) and, when false, send by-score keywords to S7 as well (`stage.py:225` takes all keywords) so a keep needs score plus a calibrated VLM yes, as for the composite. Tests: `test_partial_keyword_by_score_alone_goes_to_review_when_auto_accept_off`, `test_partial_keyword_by_score_and_vlm_yes_keeps`, `test_keyword_auto_accept_missing_refused`. **Fix D1 before relaxing the health gate (Q2): today 67 of the 80 `partial` rows are held back by `FOLDER_UNHEALTHY`, which hides the same exposure.**

### D3 (P3, latent, SV)
`bands.py:40-43`: a multi-keyword image whose composite is **above** `present_p_min` goes `uncertain` (VLM), one **below** goes `partial` and can be kept by keyword score alone; the stronger evidence is checked harder. Not hit in the pilot (`present_p_min` 1.0, smoke). Test: `test_band_multi_keyword_above_present_cut_is_not_less_checked_than_below`.

## Q2. `concepts.health.min_coherence: 1.0`

**Verdict: defect, P2, in the fit rule (`fit/health.py`); the value is not a fit result in the R-004 sense.** It is the rule's argmax at the domain maximum, not "no mixed folders".

- **Which fit (SV):** `configs/curation.dev.fitted.yaml:53-57` (block under "written by `python -m curation.fit`"), record `fitted.records[0]`: `evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md:70-85`, run `rebuild-cal-router-v1-1`, code `src/curation/fit/health.py` (`fit_health`), curve `runs/fit/rebuild-cal-router-v1-1/curve_concepts.health.parquet` (3468 rows, Git-ignored).
- **Data it saw (SV, evidence):** gold only, 14 composed scenarios (5 `merged_folders`, 5 `wrong_folder`, others), unit = folder of one scenario: dev 170 clean + 111 mixed, test 97 clean + 85 mixed. Result: clean healthy 170/170 (dev), 97/97 (test), mixed flagged 82/111 (dev), 63/85 (test). Mixed folders existed (111 and 85), so the "no mixed folders" hypothesis is false.
- **Why 1.0 (SV rule `health.py:9-12, 94-120`; EXP curve, `health.py` output):** the share of a clean folder's images ranked within the fraction is exactly 1.0 for all 170 clean folders (gold is hand-sorted). The clean-recall constraint (≥0.98) therefore never binds, and the objective "flag the most mixed folders" grows with `min_coherence` to the maximum possible value 1.0; ties also go to the larger value (`health.py:118`). At the chosen fraction 0.4878: m=0.90 flags 34/111, 0.96 flags 74, 0.9677 flags 81, **1.0 flags 82**, clean 170/170 at all. The final step 0.9677 to 1.0 is one extra mixed folder out of 111. 36 of 56 candidate fractions also pick m = 1.0. This is a boundary solution (every image of a folder must be coherent), identified by no data point.
- **Other defects in the same rule:** the objective ignores review cost: `fit/settings.py:110,152` loads `decision.review_budget_fraction` (0.05) but `health.py` never uses it (SV: no reference). Folders are not independent: 170 "clean folders" are at most 43 gold folders repeated over 14 scenarios (`curation.dev.fitted.yaml:25`: "gold has 43 folders"), so the Wilson intervals are too narrow (SV for the 43; ASM for the effect).
- **Effect in the pilot (EXP, `health.py`, `report.json`):** 5 of 35 folders healthy (the five have n = 2, 7, 11, 27, 37 images); 30 unhealthy: 14 of them have coherence ≥ 0.90 (e.g. `Non_la_ao_ba_ba` 23/24); the 35th row is the root concept (224 images, coherence 0.027). 921 of 1003 routed clusters are `folder_review`; **S7 queued 76 (7.6%)**; review share 992/1127 = 88% against `decision.review_budget_fraction` 0.05 (`REVIEW_BUDGET_EXCEEDED` is in `exports/t014-decide-1/report.json`). **Recall (R-001): no image lost**: key `keep` 661: review 656, keep 5, removed 0. The cost is review and VLM coverage, not loss: the gate trades auto-keep (5 of 661) for human work. The key marks every folder `mixed_folder` (34 of 34 concept folders have mixed rows), so the pilot cannot say which of the 30 are truly mixed.
- **Minimal fix proposal:** (a) `fit_health` refuses (`unconfirmed`, reason `edge_value`) when the chosen `min_coherence` is the domain maximum or the clean share equals 1.0 on a plateau of candidates; (b) add the review-budget term: among settings keeping clean recall ≥ target, take the one with the best mixed-flag rate **subject to** the predicted review share ≤ `decision.review_budget_fraction`, or report the trade-off curve and leave the point to the user; (c) group folders by gold folder for the interval (resample folders, not scenario copies). Do not hand-set 0.9 (R-004).
- **Tests:** `test_fit_health_refuses_min_coherence_at_domain_maximum`, `test_fit_health_plateau_all_clean_perfect_is_not_a_fit` (refusal), `test_fit_health_respects_review_budget_fraction` (override with a non-default budget), `test_fit_health_intervals_group_scenario_copies_of_one_folder`; Hypothesis property: for any ranks the chosen setting never exceeds the review budget.

## Bug-class sweep
**Paths that keep or tag on one signal (SV, `policy.py`):**
| Path | Signal | Verdict |
|---|---|---|
| `policy.py:361-371` partial, keyword by score | S6 keyword head only | D1, D2 |
| `policy.py:276-277` band `present` (`auto_accept: true`) | S6 composite only; concept head has the `is_own` +9.93 coef | latent P1 with D1; off in the pilot |
| `policy.py:281-283` `uncertain` + VLM q ≥ `vlm_present_p_min` | VLM only | documented (`S8-policy.md:19`); design |
| `policy.py:299` keyword `verified` from S7 | VLM only | documented (`S8-policy.md:20`); design |
| `policy.py:258-271`, `372-375` candidate `present` gives `RETAGGED` tags | **VLM only**; the candidate cut 0.0084 is only the queue gate | **P2 defect, latent**: `S8-policy.md:19` table row says "strong evidence and VLM yes"; code checks no S6 evidence. Test: `test_retagged_candidate_needs_router_evidence_and_vlm_yes` |
| `policy.py:234-235` free-style | no tags | fine |
| `policy.py:388-393` agent `keep` | final evidence by design | fine |

**Fitted cuts at an edge (SV evidence):** `min_coherence` 1.0 (Q2). `dedup.max_cluster_size` 11 and `medoid_cosine_min` 0.7837 are the data extreme by construction, documented in `routerv1-fit-1/fit_evidence.md:88` (Limits): not degenerate. `router.candidate_p_min` 0.0084 is the loosest cut at recall 0.98 (1557/1586), binds, documented. `near_dup` 6 / 0.9933 binds at precision 0.990 (2106/2127). `keyword_present_p_min` 0.6349 binds at 0.9900 but on leaky labels (D1). `filters.{aspect,file_bytes,min_side}` are `start_retained` (gold flags 0 to 2 of 468): start values, not fits. `filters.nsfw.level_map` (all levels `review`): **not read** (`not_run`, ASM).

**Noticed, not done:** (1) `S6-router.md:10` vs `:14` contradiction (D2). (2) `router.present` is `unconfirmed` (test 0.9688), unaffected here. (3) 70 unmerged near-duplicate groups: out of scope. (4) the pilot key flags every folder mixed: it cannot test the health gate.

**Open questions for the user (ranked):** (1) D2: should by-score keywords also go through the VLM when auto-accept is off (recommended: yes, `router.keyword_auto_accept` key)? (2) D1: approve a refit of both heads without `is_own` (or with wrong-folder own rows) before any further route run? (3) Q2: should the health cut be bound by the review budget, or reported as a curve for the user to choose? PM decision pending user review: none taken here.

**Scratch:** kept `.tmp/T-014-RCA/{trace,kwdist,health}.py` and their `*.out.txt` (small, cited); removed `cols.py`.
