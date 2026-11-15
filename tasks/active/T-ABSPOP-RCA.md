# T-ABSPOP-RCA: population mismatch of `router.present_p_min` / `router.absent_p_max` (read-only scout, CPU)

Requirements: R-001, R-004, R-007 (decisions 223, 226; S31). Role: scout, no source/config/test edit.

## Step 0 (read-only: written, then continued)
- Unknowns: (1) does S6 apply the cuts to the own pair only? (2) what does S8 do with `absent`? (3) size of the effect on the stored rows. No question needs the user to proceed.
- Plan: read `router/bands.py`, `fit/router.py`, `decision/policy.py`; rebuild the concept rows with the fit's own loader (Storage built directly, no probe record); compute cuts on all rows vs own roles; propose fixes. Finish line: lines cited, numbers per split, ranked options.

## Result 1: the lead is confirmed (with two corrections)
- Fit: `fit/router.py:344-348` cuts `present_p_min` on every concept row; `_absent` (`:366-375`) cuts `absent_p_max` on `_points(concept, p, DEV/TEST)` = all rows (own, own_wrong_folder AND candidate), and the joint check (`:399-412`) on `own` pairs but with the all-row `p_cut`.
- S6: `router/bands.py:35-53` and `router/run.py:441` apply both cuts to `p_own` (own pair) only; candidates get `cand_p` against `candidate_p_min`.
- Corrections: (a) `present_p_min` is not inert: S8 `decision/policy.py:286-290` (`_strong`) compares a CANDIDATE's `p_present` to `router_present_p_min` (retag evidence) and `RouterSettings.mid` (`router/settings.py:139-143`, the VLM queue priority) uses both cuts; so the present cut serves two populations (own at S6 band, candidate at S8) and is cut on a mix. (b) `_absent` returns `not_run` while `present_p_min` is a sentinel (`:385-390`): with the pending sentinel absent_p_max cannot be (re)fitted at all.

## Result 2: what `absent` does downstream
- S6 band `absent` needs p_own <= `absent_p_max` AND proto_cos_own <= `absent_proto_cos_max`, one-keyword concepts only (two signals, R-001). Multi-keyword -> `partial`.
- S8 (`policy.py:297-298`, `:397-403`): band `absent` with no present candidate and no doubtful candidate -> `no_match` (tags empty, reason `NO_MATCH`), NEVER `reject` (docs/stages/S8: "Concept absence gives `no_match`, never `reject`"). With a present candidate and strong evidence -> `RETAGGED` keep; with a present candidate and no strong evidence or an unadjudicated one -> review. `no_match` is removed in the manifest only when `export.remove.no_match` is true (`export/manifest.py:70`). So a wrong `absent` loses the image's own tag, and is a removal only under that switch.
- Band `uncertain` also reaches `absent` (`policy.py:304-312`): VLM q <= `vlm_absent_p_max` AND `p_own <= router_absent_p_max`: the same cut is the second signal there, again on the own pair.

## Result 3: numbers (`.tmp/T-ABSPOP-RCA/abspop.py`, output `abspop.out`)
Rows rebuilt as `curation.fit` does for routerv1-fit-2 (14 scenarios, same keyword labels `t022d-kw-v1-20261114-1` and concept labels `t-noise-kw-1`, profile `.tmp/T-ROUTERV1/cell-adopt.yaml`, data root `data/t022b-cal`). Head = the committed concept head fitted on all concept rows (test ECE 0.0184, ok). Settings: recall_target 0.98, precision_target 0.99, confirm `point_estimate`, Wilson 0.95. Intervals are the fit's own `interval()`.
Concept rows: own present dev 6259 / test 6050; own_wrong_folder (absent) dev 302 / test 374; candidate dev 57125 (1586 present), test 57747 (433 present). The stored run kept only reliability tables (every router experiment was `not_run`), so cuts are recomputed by the same functions (`recall_cut`, `precision_cut`).

| cut on | absent_p_max | present own pairs under it (R-001 loss) dev / test | wrong-folder own pairs under it dev / test | precision of "under the cut" on own roles dev / test |
|---|---|---|---|---|
| all concept rows (today) | 0.0213 | 0/6259 [0, 0.0006] / 0/6050 [0, 0.0006] | 135/302 (45%) [39%,50%] / 139/374 (37%) [32%,42%] | 1.00 [0.972,1] / 1.00 [0.973,1] |
| own roles only (S6 population) | 0.8738 | 125/6259 (2.0%) [1.7%,2.4%] / 27/6050 (0.45%) [0.31%,0.65%] | 264/302 (87%) [83%,91%] / 322/374 (86%) [82%,89%] | 0.679 [0.631,0.723] / 0.923 [0.890,0.946] |

Reading: the all-row cut is dominated by 114,872 candidate rows (97% absent) so it lands at 0.0213: 100% precise and losing no correct own pair, but it catches only 37-45% of the wrong-folder own pairs: the mismatch costs absent benefit (recall of the absent band), not R-001 recall. The own-only cut (0.874) is far higher; on its own it would hit 2.0% (dev) / 0.45% (test) of correct own pairs and its own-roles precision is 0.68 dev: p alone is not enough, which is why S6 needs the prototype signal. A head trained on all rows is also the head T-REFITFIX replaces (own-population head), so the own-only p scale will change: these are indicative, to be re-measured on the new head.

Joint check (p and prototype cosine, `_absent` lines 399-412; proto cut 0.7811, from `own` role only):
| p cut | correct own pairs lost dev / test (allowed 125 / 121) | wrong-folder pairs caught dev / test |
|---|---|---|
| 0.0213 (all rows) | 0/6258 / 0/6050 | 116/302 (38%) / 125/374 (33%) |
| 0.8738 (own roles) | 1/6258 (0.02%) [0,0.09%] / 3/6050 (0.05%) [0.02%,0.15%] | 226/302 (75%) / 253/374 (68%) |
Joint check passes on both populations; the proto signal does the work in the own-only variant (p alone loses up to 2%).
**Finding beyond the lead:** the proto cut itself is not confirmed on test: kept 5818/6050 = 0.9617 < recall 0.98 (`confirmed False`), so `_absent` returns `not_run` at `fit/router.py:430-431` whichever p cut is used: with today's data `absent_*` cannot be adopted on either population until the prototype signal is fixed (its dev recall 6138/6258 = 0.981 passes by a hair).

present_p_min by population (same `precision_cut`): all rows 0.6058 (dev 6290/6353, test 6151/6282, unconfirmed); own roles 0.6271 (dev 6231/6293, test 6050/6126 = 0.9876 < 0.99, unconfirmed); candidate only: unconfirmed too. The sentinel stays on every population, so S8 `_strong` has no present cut today either; the choice of population for it is not urgent but must be made before `present_p_min` is adopted.

## Result 4: the rest of the band function
- `assign_band` first test is `p >= present_p_min` on `p_own`: consistent with an own-population cut. `n_keywords > 1 -> partial` is a structural rule. `priority()`/`mid` average the two cuts: inherits the mismatch.
- `candidate_p_min`: fitted on candidate rows only (`_candidate`, `:435-452`), applied at S6 to candidate pairs: matches.
- `keyword_present_p_min`: already fixed to the own population by T-KWLEAK (`:455-470`).
- `present_p_min` at S8 `_strong` (candidate p): mismatch the other way: cut on the mix (mostly candidates), applied to candidates; with own-only fit it would be wrong for candidates. Needs a separate key or a candidate-population cut.

## Fix options (ranked R-001 first, then precision)
1. Cut `absent_p_max` and its joint check on the own roles (`own`, `own_wrong_folder`) in `_absent`, `limit` = own-population `present_p_min`; keep dev/test confirmation; fit the head first (T-REFITFIX). R-001: loss capped by `decision.recall_target` by construction on the S6 population, joint 0.02-0.05%. Needs no user decision (R-001/R-004 already require the S6 population; T-KWLEAK precedent for the keyword cut).
2. Fit `present_p_min` on own roles for the S6 band; give S8 `_strong` its own key (`router.candidate_strong_p_min`, candidate-population precision cut) or reuse `candidate_p_min`. New config key => needs a user decision (decision 223 pattern: sentinel only while `present_auto_accept` false). Alternative without a key: `_strong` uses `candidate_p_min` (recall cut, weaker evidence): needs a user decision, reduces retag precision.
3. Keep today's mix (zero change): zero R-001 loss, absent catches only 33-45% of wrong-folder pairs; safe but wastes the second signal. Dropped as the design target; acceptable fallback.
4. Prototype signal: decide separately (unconfirmed on test, 0.9617). Needs a user decision only if the recall target or the signal changes.

## Not run / limits
- Numbers use the all-rows head, not the T-REFITFIX own-population head; re-measure after the merge. Rows rebuilt, not read from a stored table (none stored). No tests, no mutants, no GPU, no network; Storage built without probe so `data/` got no probe record.

Noticed, not done: `absent_proto_cos_max` confirmation failure (above); `ground_truth.silver.families` has no entry for the embedding model (warning only).
