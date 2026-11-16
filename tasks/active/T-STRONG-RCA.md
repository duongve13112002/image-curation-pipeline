# T-STRONG-RCA: why `candidate_strong_p_min` holds on dev and fails on test

Kind: scout (read only). R-IDs: R-001, R-004, R-005, R-007. Decisions 242, 253, 256. Evidence: `evidence/fit/routerv1-fit-4/`, `runs/fit/routerv1-fit-4/`, `tasks/active/T-FIT4.md`.

## Step 0
**Unknowns:** none that block. Row-level data is not in the fit outputs (only curves), so the fit-4 pairs were rebuilt read-only with the fit's own loaders (`load_cal_inputs`, `_fit_head`). **Plan:** (1) rebuild rows, check the fit reproduces (test ECE 0.018404562695007978, identical to `fit_evidence.md`); (2) test causes (a) to (e); (3) one cheap experiment on a fix direction; (4) report. **Finish line:** cause named with counts, causes ruled out with evidence, one next step.

## Method (all CPU, no model, no network, no writes under `data/` or `runs/`)
Scratch profile chain `.tmp/T-STRONG-RCA/{cell,score,base,fitted-pre}.yaml`: fit-4's chain with the pre-fit-4 overlay (`.tmp/T-FIT4/pre/`), because fit-4 released two health keys after it ran and the S3 stage hash then differs. The store was opened with the probe-record write stubbed out. Reproduced: 213,460 pairs, concept head coef/ECE equal to the evidence, candidate rows dev 1586 present / 55,539 absent, test 433 / 57,314, above the cut 110 (109 present) dev, 379 (214 present) test. All three scratch scripts and rows were deleted after; the numbers below are the record.

## Result: the cause
**The test split holds two confusable concept pairs that dev does not; they supply the whole test false-positive mass, and replication across the 14 scenarios multiplies it.**

Test negatives above the cut 0.445756: 165 rows, but only **13 distinct (image, concept) pairs** and **2 candidate concepts**. Each pair repeats once per scenario (14 copies, `fit.replicated_rows: every`).

| Test group (`split_group`) | image folder | candidate concept | distinct images | rows above cut | p range |
|---|---|---|---|---|---|
| `kc-4dc7638d610f` | `Hu_tieu_nuoc` (tag "Hủ tiếu nước") | "Phở bò" | 11 | 151 (+1 `Đấu_vật` row) | 0.447 to 0.777 |
| `kc-350182c0a125` | `Ấm_tích` (tag "Ấm tích") | "Làm gốm" | 1 | 14 | 0.475 to 0.483 |

Dev has **1** negative above the cut (`Học_sinh…` image, candidate "Đấu vật", p 0.446, one scenario). Its next negatives sit at p 0.40 to 0.446 (39 rows, 6 distinct pairs). Dev's hard negatives are weaker than test's, so the loosest dev cut that reaches 0.99 lands exactly where dev's negatives start: 109/110 is a one-negative result.

Collapsing the scenario copies (distinct pairs, what `fit.replicated_rows: once` would count): dev 79/80 = 0.988, test 97/110 = 0.882. It still fails 0.99, so replication inflates the gap (about 3.4x of rows) but does not cause it. Removing only the 12 hủ tiếu/ấm tích images leaves test at 97/99 = 0.98, still below 0.99.

## Causes tested
| Cause | Verdict | Evidence |
|---|---|---|
| (a) split puts different kinds into dev and test | **Supported (main)** | The two groups above are both in test (`pairs.py:139` `split_group`; `keyword_components`). Candidate groups with a negative at p >= 0.3: dev 4 of 19, test 5 of 15, so the counts are alike; the p of those negatives is not (dev max 0.446 above the cut: 1 row; test up to 0.78). Test pos/neg above cut by scenario kind: every scenario kind has 11 to 13 test negatives (same 13 images), dev none. |
| (b) label noise in candidate labels | **Ruled out for the false positives** | All 166 negatives above the cut (165 test + 1 dev) carry an agent verdict of `not_visible` in `t-noise-kw-1` (two judge families agree), so the hủ tiếu images really do not show "Phở bò" by two independent judges: they are true hard negatives, not mislabelled. The audit sample was drawn at high p, so dev and test were audited alike (dev 112 judged-absent rows, test 210). Side finding: 106 of the 214 test positives above the cut are agent-labelled (visible by two judges: 8 test pairs x scenario copies), against 13 of 109 on dev, so the test positives are not all gold. |
| (c) feature leaks split or folder | **Ruled out** | `cs.features` = `rank_fraction, z, margin, proto_cos, is_own`. Candidate rows have `is_own` = 0 and `proto_cos` null on all of them (filled with the dev median, a constant); the other three are score-derived. Candidate feature means: rank_fraction 0.140 dev / 0.139 test, z 1.03 / 0.90, margin 0.005 / 0.005. No identity feature. |
| (d) calibration drift on candidate rows | **Partly, not the cause** | The pooled concept ECE (0.018) hides a candidate-row shortfall in both splits: p in 0.30 to 0.446 observed rate 0.096 dev, 0.119 test against mean p 0.36 (over-confident the same way in both). Above the cut they differ only because of (a): band 0.446 to 0.7 observed 1.00 dev (76 rows) vs 0.56 test (308 rows). Low bands differ in base rate: candidate positive rate 2.8% dev vs 0.75% test (dev's three merged-folder groups `kc-3ee5…`, `kc-4a64…`, `kc-60d8…` hold 1424 of 1586 present rows), which the head cannot see. |
| (e) too few dev positives near the cut | **Contributing** | Dev has 110 rows / 80 distinct pairs above the cut, 14 groups: enough positives. What is missing is dev hard negatives: 1 above the cut, 6 distinct pairs in 0.40 to 0.446. The cut is a knife-edge selection (`loosest_cut` on dev), so its dev precision is optimistic by construction (Wilson lower bound 0.9503). |

Judged candidate rows in the fit: 442 (test absent 210, test present 106, dev absent 112, dev present 14).

## Experiment on a fix direction (data only, no refit)
Hypothesis: a candidate-versus-own-concept signal separates the siblings. Test on candidates with p >= 0.4458 and an own row (1138 of 1142 have one):

| Guard | dev (n, pos, precision) | test (n, pos, precision) |
|---|---|---|
| none | 110, 109, 0.991 | 379, 214, 0.565 |
| `z_cand - z_own >= 1` | 110, 109, 0.991 | 180, 159, 0.883 |
| own p < 0.9 | 93, 92, 0.989 | 128, 108, 0.844 |
| own p < 0.1 | 58, 57, 0.983 | 80, 73, 0.912 |

Own-concept p of the test false positives is median 1.0, but 106 test positive rows (12 distinct pairs, multi-tag gold images) have own p >= 0.9 too. No guard separates a **confusable sibling** (hủ tiếu image, "Phở bò") from a **genuine second concept** (image truly shows both). A tuned rule would only trade one for the other on a handful of images and would be fitted on the same 13 pairs: not a fix.

## Recommendation (one step)
Keep `router.candidate_strong_p_min` a sentinel on gold (S8 keeps sending such candidates to review, R-001), and do not tune the cut on gold again. Next step: **run the decision-253 validation on the external concept-labelled set with the candidate rows of the same head and report, per concept pair, the precision above the cut**, using `fit.replicated_rows: once` and the `folds` confirm scope (whole `split_group`s) so no single sibling pair decides the result; the strict-cut rule of decision 256 then applies. Expect the cut to land well above 0.78 (the highest test sibling p) or to stay unfitted; if it stays unfitted, the design answer is that a retag needs a second independent signal (the VLM verifier, R-006) rather than a score cut, which is a user decision.

**Should validation wait?** No. The gold result is already known to be non-transferable and an external set brings the sibling pairs gold lacks; waiting adds nothing. Run it once, with the two settings above, and give it a question this RCA could not answer: whether the sibling effect (hủ tiếu to "Phở bò") is rare or typical.

## Limits and not done
- No code edit, refit, GPU, model load or network call. The scratch store open stubbed the probe write; `data/` and `runs/` were not written (checked by the stub, not by a before/after listing).
- The fit's `router` scope still reads `fit.replicated_rows` from the profile; the rebuild used the profile default (`every`), as fit-4 did.
- Noticed, not done: (1) fit-4's calibrator file hash changed with identical ECE (T-FIT4 finding 2, still uninvestigated); (2) the candidate head has no feature that compares the candidate with the image's own concept (`rank_fraction` of the own pair is not given to candidate rows); the experiment above shows it would help but not suffice.
