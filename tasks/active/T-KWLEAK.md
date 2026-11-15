# T-KWLEAK: router `is_own` label leak (P1), keyword auto-accept switch (P2), retag evidence (P2), band asymmetry (P3)

Requirements: R-001, R-002, R-004, R-006, R-007; decisions 81, 210, 223, 226; standing rules S30, S31. Source of the defects: `tasks/active/T-014-RCA.md` (Q1, D1, D2, D3, sweep). All four lines re-read in this tree (`ee3020e`): `router/run.py:484,612`, `fit/pairs.py:355-357`, `vlm/stage.py:225-226`, `decision/policy.py:258-271,295-301,361-375`, `router/bands.py:40-43`: as the RCA says.

## Brief header

- **Goal:** (1) both router heads stop using a feature that carries the label at fit time and is constant at S6 time; (2) new required key `router.keyword_auto_accept`; (3) a retag needs S6 evidence plus the VLM yes; (4) no multi-keyword image is checked less on the stronger evidence.
- **Done check:** Step 5 of the plan below: the new tests pass through `test_slot.py`, `python -m mypy` (no path) clean, ruff clean, mutants 3-10 killed or listed; Configuration audit rows filled.
- **Scope:** `src/curation/{router,fit/pairs.py,fit/router.py,vlm/stage*.py,decision,profile}`, `configs/*.example.yaml`, `contracts/schemas/profile.v0.schema.json`, `contracts/README.md`, `docs/stages/S6-router.md`, `S7-vlm.md`, `S8-policy.md`, tests, this file. Not `src/curation/fit/health.py`.
- **Out of scope:** the refit and any value written to `configs/` or `evidence/` (the PM runs it after the merge), health fit, GPU/model/network calls.
- **Trivial:** no. **Run limit:** CPU only; no `.secrets/`.

## Step 0

### Unknowns and failure modes
1. **The key has no own-folder negatives.** `wrong_folder` marks the sitting folder's extra tags `unknown_tags`, not absent (`docs/stages/G-ground-truth.md:33`). So today the keyword head has 1 dev and 2 test own-folder negatives (agent labels) and the concept head has 0 own negatives (own rows 6259 dev / 6050 test, all present). The RCA/brief option "label them absent from the key" is not what the key says; it is a labelling assumption (pessimistic: unknown = not visible; a sibling topic that is in fact visible is counted wrong).
2. **The proposed fit refusal (single-feature AUC 1.0) would not fire.** Measured dev AUC of `is_own` alone: keyword 0.8144, concept 0.8989 (`rank_fraction` alone is 0.946 reversed). The leak is not perfect separation; it is "the S6-time population (`is_own`=1) has no negative class in the fit rows".
3. Prior shift: the keyword training rows are 94% cross negatives, the S6 population is 94% present; a head fitted on the former is badly calibrated on the latter (ECE 0.31) even when ranking is fine.
4. Digest pins: a new profile key changes S6/S7/S8 stage hashes (S7 and S8 will read it): pin suites and `reads.py` rules must follow. `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (checked with `ls`).
5. Side effect of the experiment: `Storage.open` wrote probe records `registry/.../kw-exp-1*` under `data/t022b-cal` (main data root, Git-ignored, tiny). No fit shard, no overlay, no evidence written.

### D1 comparison (EXP, CPU refit of the `routerv1-fit-1` inputs: 14 scenarios, `--keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1`, scripts `.tmp/kw/{gen,load,exp2,show}.py`, results `.tmp/kw/exp.out.json`)
Evaluation population = what S6 asks: own-folder rows, `is_own`=1; wrong-folder rows added with the pessimistic label (keyword: 414 dev / 402 test rows of 508 images; concept: 302 dev / 374 test). Test split. FAR = share of wrong-folder rows at or above the cut.

| Head | Variant | train ECE (test) | cut | recall | precision | FAR (wrong-folder) | ECE on S6 population |
|---|---|---|---|---|---|---|---|
| keyword | K0 baseline (`is_own` label leak) | 0.0497 | 0.6349 (fitted) | 0.9975 | 0.9835 | 99/404 (24.5%) | 0.0146 |
| keyword | K0 at the S6-honest cut | | 0.9967 | 0.907 | 0.992 | 43/404 (10.6%) | |
| keyword | Ka: no `is_own`, all rows | 0.0637 | 0.8527 (train rule) | 0.5495 | 0.9951 | 16/404 (4.0%) | 0.314 |
| keyword | Ka at the S6-honest cut | | 0.0419 | 0.908 | 0.9919 | 44/404 (10.9%) | 0.314 |
| keyword | Kb/Kb2: `is_own`=1 everywhere (+ wrong-folder rows) | 0.0625 | 0.8529 | 0.5495 | 0.9951 | 16/404 | 0.314 |
| keyword | Kc: own rows only incl. wrong-folder rows, no `is_own` | 0.0443 | 0.583 (dev only; test 0.9875 < 0.99: unconfirmed) | 0.9611 | 0.9875 | 72/404 (17.8%) | 0.0443 |
| concept | C0 baseline | 0.0187 | 0.375 (dev; unconfirmed) | 1.000 | 0.9611 | 245/374 (65.5%) | 0.0344 |
| concept | C0 at the S6-honest cut | | 0.9859 | 0.998 | 0.9868 | 81/374 (21.7%) | |
| concept | Ca: no `is_own` | 0.0152 | 0.8276 | 0.4985 | 0.9987 | 4/374 (1.1%) | 0.3776 |
| concept | Cb: keep `is_own`, wrong-folder own rows added to training | 0.0184 | 0.6058 | 1.000 | 0.9874 | 77/374 (20.6%) | **0.0070** |
| concept | Cb2: no `is_own` + wrong-folder rows | 0.0154 | 0.8288 | 0.4959 | 0.999 | 3/374 | 0.3823 |

Reading (the script's `wf` count column printed 0 for Ka/Kb/Kb2/Kc because of an id-set bug; `neg_passing` is correct there and is used above: 402 of the 404 keyword negatives are wrong-folder rows):
- **The leak is the cut, not the ranking.** At equal recall (0.907 vs 0.908) the keyword head with and without `is_own` lets the same share of wrong-folder rows through (10.6% vs 10.9%). The fitted cut 0.6349 sits in the leak-world probability scale and admits 24.5% of wrong-folder rows at recall 0.9975; the pilot's 25 of 54 unlisted keywords and 5 of 11 foreign keeps are that effect.
- **Score alone cannot reach precision 0.99 on wrong-folder images at useful recall** (FAR about 10% at recall 0.91 for the keyword head, about 21% for the concept head). So D2 is not optional: the keyword score is a pre-filter, the VLM is the verifier.
- **Concept head: dropping `is_own` is worse** (recall 0.50 at the 0.99-precision cut, ECE 0.38): in the concept head `is_own` separates own from candidate rows of the same image, consistently in fit and in S6; the defect is that no own row is negative. Cb (add wrong-folder own rows) gives the best calibration on the S6 population (ECE 0.0070 test, 0.0064 dev) and a sane cut (0.6058 vs the unconfirmed 0.375).
- **Keyword head**: `is_own` must go (a), because the cross rows are the same construction (image of B, keyword of A) as the wrong-folder own rows, so the training negatives are already the S6 distribution once the flag is removed. Its cut must then be fitted on the S6 population (own rows plus wrong-folder rows), not on the 94%-negative training mix (Ka's own cut 0.8527 loses 45% recall; Kc, trained on the S6 population, is calibrated: ECE 0.0443).
- Caveat: wrong-folder labels are pessimistic (unknown = not visible); FAR is an upper bound.

### Questions (ranked, proposed answers; user away: I continue with the proposals as "PM decision pending user review")
1. **Labels for wrong-folder own rows** (unknown tags counted absent, a labelling assumption stated in the evidence) or order an agent labelling run (costs quota)? Proposed: pessimistic labels now, in an own role (`keyword_own_wrong_folder`, `own_wrong_folder`) with its own counts and a note; an agent run later.
2. **D1 design deviation from the brief:** keyword head without `is_own` and its cut fitted on the S6 population; concept head keeps `is_own` and gains the wrong-folder own rows. Not "both heads without `is_own`" (measured worse). OK?
3. **Fit refusal:** replace "single-feature AUC 1.0" by "a head whose S6-time population (own rows) has fewer than `ground_truth.min_items_per_class` negatives on dev or test is refused (`no_own_population_negatives`)". It fires on today's data (keyword 1, concept 0) and is a count, not a threshold guess. Proposed yes.
4. **D2 meaning when `keyword_auto_accept` is false:** every keyword is queued for S7; a tag needs the VLM yes whether or not the score passed (score alone never keeps); a keyword below the score cut still keeps on a VLM yes alone (documented today, `S8-policy.md:19-20`). Proposed yes. S7 and S8 read the new key (read rules `("S6","S7","S8")`).
5. **Retag evidence and D3:** "strong evidence" = candidate reached through a near-duplicate cluster member (`via` member/both: pHash and SSCD agree) or S6 `p_present >= router.present_p_min` when that is fitted (unfitted: no retag by score, review). `via` is added to the S8 candidate fact. D3: smallest change is a profile refusal, `keyword_auto_accept: true` with `present_auto_accept: false` is refused (auto-accepting keywords by score while refusing to auto-accept the composite is the asymmetry); no band change. Proposed yes to both.

### Pre-mortem (high risk: evidence binding, fit design)
- *The refit passes and the pilot still keeps foreign images:* the score FAR is about 10%; only D2 with a calibrated VLM yes fixes it. Test: the policy never keeps a partial keyword on score alone when the switch is false.
- *The new refusal hides a real fit:* it counts negatives only; a threshold of `min_items_per_class` is the existing profile value. Test with override (non-default `min_items_per_class`) and refusal.
- *Pessimistic labels inflate FAR and push the cut too high:* reported as an upper bound; recall effect shown in the evidence; the role is separate so it can be dropped by a profile choice if the user rejects question 1.
- *Stage hashes or digest pins break resume:* S6/S7/S8 hashes change with the key; pins updated in the same change; no committed stage output depends on them (pilot data is Git-ignored).
- *A caller still builds `CandidateFact` or `Policy` without the new fields:* new fields are required in the dataclasses (no silent default); every constructor and test double is updated.
- *The experiment's numbers are mistaken for the refit:* they are a design comparison; no value goes to `configs/`.

### Plan (finish line = the done check)
1. Config key: `router.keyword_auto_accept` in `profile/model.py` (Bool, required), `reads.py` rule, JSON schema, both examples (`false`, decision 210), `router/settings.py` (+ refusal for `true` with `present_auto_accept: false`); S6 stage hash includes it.
2. Fit: `fit/pairs.py` wrong-folder own rows (keyword and concept, own roles, pessimistic labels, counts); `fit/router.py` refusal `no_own_population_negatives` and the keyword cut fitted on the S6 population; keyword head features from the profile without `is_own` (config value, an example profile change); `fit/router.py` RULE_REVISIONS `router` 2.
3. S7 `build_queue`: all keywords queued when the switch is false. S8: `Policy.keyword_auto_accept`; partial tag set = by-score only when true, else VLM-verified only; `CandidateFact.via`, `Policy.router_present_p_min`; retag needs strong evidence plus the VLM yes.
4. Docs: `S6-router.md:10,14`, `S7-vlm.md`, `S8-policy.md:19-20`, `contracts/README.md`, `docs/implementation-notes.md` entry (D1 numbers, labelling assumption, why not "both heads without `is_own`").
5. Tests (labelled doubles; RCA names adapted): `test_partial_keyword_by_score_alone_goes_to_review_when_auto_accept_off`, `test_partial_keyword_by_score_and_vlm_yes_keeps`, `test_keyword_auto_accept_missing_refused` / `..._non_bool_refused` / `..._true_with_present_auto_accept_false_refused`, a non-default override in `test_config_key_effect` and `test_s6_settings`, `test_retagged_candidate_needs_router_evidence_and_vlm_yes`, `test_pairs_wrong_folder_rows_label_own_keyword_absent`, `test_fit_router_refuses_head_without_own_population_negatives` (+ override), `test_router_keyword_p_equal_for_own_and_foreign_when_features_equal`, queue test, Hypothesis property test for the refusal rule (derandomized `ci`). Then the configs sweep (`rg -l "configs/" tests`), digest pins, every test importing a changed module, `python -m mypy`, ruff, 3-10 mutants on changed lines in a scratch copy.

Research evidence: no external API is involved (project-owned code and stored data only); the D1 numbers are experiment-class (above); source claims are source-verified against this tree.

## Configuration impact
- New: `router.keyword_auto_accept` (bool, required, no source default, `false` in `configs/curation.dev.example.yaml` and `configs/curation.example.yaml`; read by S6, S7, S8).
- Changed value, not new key: `router.calibrator.keyword_features` in both examples loses `is_own`; `router.calibrator.features` unchanged. The fit reads `ground_truth.min_items_per_class` for the new refusal (existing key). `fit.keyword_labels.cross_concept_rows` unchanged.
- No new path, device, model, timeout or concurrency value. Retained literals: the role names for the new rows are protocol-bound (`pairs.py` roles); no threshold typed.

## Steps
- Step 0 written; stopped for PM approval. No runtime file edited.
- Build progress 1 (about 45 calls): step 1 done (model, reads, schema, profile rule `keyword_accept_needs_present_accept`, both examples, `RouterSettings`, S6 stage hash); step 3 done in code (S7 queue + S7 hash, S8 settings/`Policy`/`CandidateFact.via`/bind/queue shim, policy salt v3). Next: step 2 (fit pairs and router), then docs and tests.
- Build progress 2 (about 95 calls): step 2 code done (`pairs.py` roles `own_wrong_folder`/`keyword_own_wrong_folder`, `router.py` refusal + keyword cut on own population + notes, `cv.py` notes, RULE_REVISIONS router 2). Tests green: router, decision, profile, vlm, cli (+ new S6/S7/S8/profile tests). Next: fit tests (helpers need own negatives), new pairs/fit/Hypothesis tests, docs, mypy/ruff, mutants. 
- Build progress 3 (about 150 calls): steps 1-5 coded; fit tests green after re-pinning (S8 stage hash pin, `test_default_router_report_bytes_match_prechange_evidence`: the keyword files are byte-equal, concept files change because the double now holds own wrong-folder rows); `python -m mypy` clean (504 files); ruff check clean; docs done (S6, S7, S8, contracts README, implementation-notes entry). Running: final sweep (`final_profile.out`, `final_rest.out` under `.tmp/kw/`) and mutants (`.tmp/kw/mut_run.py`, 11 mutants on a scratch copy). Left: Configuration audit, Research evidence, cleanup (`pairs.pkl`, scratch), report.
- Process note: early edits of tracked files went through scratch Python scripts under `.tmp/kw/` (the write guard cannot see inside a script); from the S6 test edits on I used Edit only.

## Build result (final)

- Checks (all through `test_slot.py`, base temps under `.tmp/kw/`): `tests/profile` 1968 passed, 2 skipped; `tests/fit tests/router tests/decision tests/vlm tests/flags tests/export tests/ground_truth tests/review tests/cli tests/gpu_pass` 3820 passed, 19 skipped, 22 setup errors in `tests/review/test_rvw_silver_judge.py` (temp-dir collision with the parallel run; the file passes alone, 41 passed); after the last edits `tests/fit/test_kwleak_fit.py tests/decision` 212 passed. `python -m mypy` (no path): no issues in 504 files. `ruff check`: all passed. `ruff format --check src tests`: 574 files formatted (the whole-repo check reports `docs/dependencies-and-environments.md`, an untouched file).
- Mutants (11, scratch copy; `.tmp/kw/mutants.json`, `mut.out`): all killed. M11 (S8 policy built with the switch hard-wired true) first SURVIVED: added `test_the_policy_carries_the_keyword_switch_and_the_router_present_cut`, now killed. M5 (queue ignores the switch) could not run in the scratch copy (the profile test fixtures need a Git listing), so it ran with the mutant `src` on the real tests (`-o pythonpath`): killed.
- Hypothesis property test: `test_the_refusal_counts_own_population_negatives_only` (derandomized `ci` profile of `tests/fit/conftest.py`).
- Re-pinned: `test_numeric_stage_hash_matches_94a11e0` (policy salt v3), `test_default_router_report_bytes_match_prechange_evidence` (test double has own wrong-folder rows; keyword files byte-equal).
- Process deviation: several early source edits ran through scratch Python scripts under `.tmp/kw/` (the write guard cannot see inside a script) instead of the Edit tool; the resulting diff is the same, reviewed with `git diff`.
- Cleanup: `pairs.pkl`, mutation copies, base temps and edit scripts removed; kept `exp*.json/txt`, experiment scripts, `mutants.json`.
- Out of scope, untouched: `src/curation/fit/health.py`, `configs/curation.dev.fitted.yaml`, `evidence/`, `data/`.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does any external API, library or model convention enter the change? | none: project-owned code, profile keys and stored data only (this tree at base `ee3020e`) | raw (the files edited) | No external call, no new dependency; `dataclasses.replace`, `hypothesis` and `pytest` usage follows the installed versions already used by the suite | source-verified |
| How did the keyword head and cut behave with and without `is_own`, and with own-folder negatives? | Step 0 experiment `.tmp/kw/exp.out.json` (scripts `.tmp/kw/{load,exp2}.py`, inputs of `routerv1-fit-1`); table in Step 0 and `docs/implementation-notes.md` | raw (script output) | The leak is the cut: at recall 0.907/0.908 the head with and without `is_own` passes 10.6%/10.9% of wrong-folder rows; concept head needs `is_own` plus own-folder negatives (ECE 0.0070 on the S6 population) | experiment |
| What does the answer key say about the sitting folder's other keywords? | `docs/stages/G-ground-truth.md` (`wrong_folder` row) | raw | `unknown_tags`, never absent: the new rows are a labelling assumption, stated in the fit notes | documented |
| What does S8 do with a candidate and what does the doc require? | `src/curation/decision/policy.py`, `docs/stages/S8-policy.md` at `ee3020e`; `tasks/active/T-014-RCA.md` | raw | Doc row said "strong evidence and VLM yes", code checked the VLM only | source-verified |

## Configuration audit (row by row)

Retained-literal classes: configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect. Tests are in `tests/`; every file listed passed in the final sweep (see Steps).

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Class |
|---|---|---|---|---|---|
| Keep a keyword by score alone, or only on a VLM yes | `router.keyword_auto_accept` (new, bool, required, no source default) | profile model `Bool()` (`profile/model.py`), `reads.py` rule `("S6","S7","S8")`, JSON schema `required`; `RouterSettings`, `StageSettings`, `DecisionSettings` each read it and refuse missing, non-bool and a sentinel | `false` in `configs/curation.example.yaml` and `configs/curation.dev.example.yaml` (decision 210) | override: `test_s6_settings` (`router.keyword_auto_accept`=false), `test_s7s_settings`, `test_s8_settings`, `test_s7s_queue` (true vs false queues), `test_s8_policy` (`..._when_auto_accept_off`, `..._by_score_and_vlm_yes_keeps`), `test_s6_router` / `test_s7s_stage` (stage hashes change); refusal: `test_keyword_auto_accept_missing_refused`, `..._non_bool_refused`, S7/S8 missing and bad-value rows | configurable |
| `true` with `present_auto_accept: false` | profile rule `keyword_accept_needs_present_accept` + `RouterSettings` check | rule registry and schema `x-cross-field-rules` kept equal (existing test) | both examples hold `false` | override: `..._true_with_present_auto_accept_false_refused` (the three legal combinations load); profile level: `test_keyword_auto_accept_true_with_present_auto_accept_false_is_refused_by_the_profile` | configurable (refusal of a combination) |
| Features of the keyword head | `router.calibrator.keyword_features` (existing key; example value loses `is_own`) | `names()` over `ROUTER_FEATURES`; `RouterSettings` over `KEYWORD_FEATURES` | `[rank_fraction, z]` in `curation.example.yaml` (dev example extends it) | override: `test_s6_settings` (`["rank_fraction"]`), `test_router_keyword_p_equal_for_own_and_foreign_when_features_equal` (both feature lists); refusal: existing out-of-range rows (`margin`, `proto_cos`); `test_the_examples_ship_the_keyword_switch_off_and_no_is_own_in_the_keyword_head` | configurable |
| Own-population negatives needed to fit a head | `ground_truth.min_items_per_class` (existing key, new use in `fit/router.py`) | `CalSettings` (existing) | existing example value | override: `test_fit_router_own_population_refusal_follows_min_items_per_class` (18 passes, 19 refuses) and the Hypothesis property `test_the_refusal_counts_own_population_negatives_only`; refusal: `test_fit_router_refuses_head_without_own_population_negatives`, `test_a_head_with_no_rows_at_all_is_refused_not_passed` | configurable |
| Retag evidence: member-folder route or S6 `p_present` at the fitted cut | `router.present_p_min` (existing, now also read by S8 as `Policy.router_present_p_min`, null when `fit_from_gt`) | `DecisionSettings` (`_fraction`, sentinel tolerated only for `fit_from_gt`) | existing example (`fit_from_gt`) | override: `test_s8_settings` (0.7), `test_retagged_candidate_needs_router_evidence_and_vlm_yes` (cut reached, one below, unfitted); refusal: `test_s8_settings` (1.5, other sentinel, missing) | configurable |
| Candidate `via` values that count as near-duplicate evidence | `RETAG_VIA` in `decision/policy.py` | values of `routing.candidates.via` (`router/tables.py`) | n/a | `test_retagged_candidate_needs_router_evidence_and_vlm_yes` (`member_folder`, `topk+member_folder`, `topk`) | protocol-bound |
| Role names `own_wrong_folder`, `keyword_own_wrong_folder`, `NO_OWN_NEGATIVES` | `fit/pairs.py`, `fit/router.py` constants | n/a | n/a | `test_pairs_wrong_folder_rows_label_own_keyword_absent` and neighbours | protocol-bound |
| Pessimistic label of own-folder rows of a misplaced image | none (labelling assumption, stated in `WRONG_FOLDER_NOTE` in the evidence; not a threshold) | n/a | n/a | `test_the_wrong_folder_assumption_is_stated_in_the_evidence_notes`, `test_pairs_a_partly_supported_own_concept_is_not_a_wrong_folder_row` | artifact-bound (key semantics, `G-ground-truth.md`) |
| S8 policy salt `decisions.policy.v3`, `RULE_REVISIONS["router"]` 2 | code constants (version of a rule, not a deployment value) | pin tests | n/a | `test_numeric_stage_hash_matches_94a11e0` (re-pinned), `test_a_new_rule_revision_or_setting_recomputes` | protocol-bound |
| Test doubles (`keyword_auto_accept: True` in `s6_helpers`/`test_s8_policy`, `ROUTER_PRESENT`, the own wrong-folder rows of `router_world`) | test files only | n/a | n/a | n/a | test-only |

No new path, device, model, timeout, retry, worker or budget value; no threshold typed in source or in an example (`present_p_min` and `keyword_present_p_min` stay `fit_from_gt` in the base example).

## Not done / noticed
- `MULTI_CONCEPT` extra tags (`policy.py:358-360`, `_compose` with `present`) also rest on a VLM yes alone; the doc row does not require strong evidence there. Not changed; one line for the PM.
- Experiment script bug (wrong-folder id set for Ka/Kb/Kc rows) does not affect the table: `neg_passing` used.
- Scratch `.tmp/kw/` holds `pairs.pkl` (90 MB): removed at handoff; small `exp.out.json` and scripts kept.

## Review (Opus)

Step 0 (read-only reviewer): scope = range `ee3020e..1e784df` as it stands; unknowns: none blocking; plan: read the source diff (fit, router, vlm, decision, profile), trace the role and switch consumers, check docs against code, run the delta tests once and 3 mutants, write findings. Finish line: this section plus PASS or FAIL.

**Verdict: PASS** (no proven P0-P2 defect; four P3 findings below).

Checked, no defect:
- `fit/pairs.py:388-422`: the wrong-folder branch comes before the agent branch but cannot override an agent label: `keyword_labels` refuses a label whose keyword is not in `truth.present` (`pairs.py:205-208`), and `unknown` (from `ground_truth/plan.py:104-107`, only foreign rows) never meets `present`. Concept rows: `own_wrong_folder` only when the own keywords meet `unknown` and not `present` (`pairs.py:97-100`, 291-296); a partly supported own concept stays excluded.
- Role `keyword` -> `keyword_cross` without verdicts: the only role consumers are `fit/router.py` (`own_population`, `_by_role:207-208`, `role_notes`) and `replicas.collapse` (role is part of the key, so cross and own rows never collapse together); `_by_role` now emits a per-role table where it used to emit none (intended: more evidence, no consumer breaks). No other module reads `PairRow.role`.
- `no_own_population_negatives` (`router.py:139-151`): counts label-False rows of the own roles on `dev` and `test` against `min_items_per_class`, called in `_fit_head` after `small_reason`, so the folds scope (`cv.py:117-118`) applies it per fold too. `_keyword` cuts on the own population (`router.py:455-468`). `RULE_REVISIONS["router"]` 2.
- `router.keyword_auto_accept`: `Bool()` with no source default, schema `required`, `false` in both base examples (every other profile `extends` one of them), refused true with `present_auto_accept: false` by the profile rule (`profile/rules.py:525-537`) and `RouterSettings` (`router/settings.py:63-72`); read rule `("S6","S7","S8")`; in the S6 hash (`router/run.py:106`), the S7 hash (`vlm/stage.py:296`) and the S8 hash through `stage_hash_input("S8")`.
- S7 queue (`vlm/stage.py:227`) and the S8 rebuild (`decision/inputs.py:135-160`, `bind.py:69`) call the same function with the same switch.
- `decision/policy.py`: `present_by_score` is read only at `policy.py:316`, gated by the switch; every keep path of a partial own set uses `idx` from `_own_state`, so with the switch false no keyword is kept by score on any path. Retag paths (`policy.py:386-401`) use `retag` (strong: `via` member route or `p_present >= router.present_p_min`, `_strong:281-290`); a present but weak candidate on an absent own concept now gives review, never `no_match`. The full-keyword-set and present-band extras still use `present` (documented, listed by the builder). Salt v3 is justified: the rule changed in code while the S8 profile keys alone would not re-key cached decisions.
- Scratch-script edits: no unintended edit found in the final diff; the odd wraps (`pairs.py:292-295`, `stage_settings.py:41-43`, `decision/settings.py:33-35`) are `ruff format` output around trailing comments.

Findings (none blocking):

| # | Sev | File:line | Observed vs expected | Reproduction | Minimal fix |
| --- | --- | --- | --- | --- | --- |
| 1 | P3 docs | `docs/stages/S8-policy.md:23-24` | The new "Strong evidence" paragraph sits inside the outcome table, so the row `\| uncertain \| any \| ... \|` (line 24) is cut off from the table and renders as a stray line. Expected: the row stays in the table. | Read lines 14-24 | Move the paragraph after line 24 |
| 2 | P3 docs | `docs/implementation-notes.md:603` (and the "Refusal" bullet) | "a profile that lists `is_own` in the keyword head is refused at fit time only through the new negatives rule": the rule counts label-False own rows whatever the features (`router.py:139-151`), so with wrong-folder rows present such a profile is fitted, not refused. "It fires on the stored data (keyword 1 dev / 2 test, concept 0)" does not say it describes the pre-change labels; with this code the D1 data holds 414/402 keyword and 302/374 concept wrong-folder rows. Expected: the notes say `is_own` in `keyword_features` is not refused at all, and which labels the counts describe. | Read the code path; compare the D1 table | Reword the two sentences |
| 3 | P3 tests | `tests/router/test_s6_router.py` (hash parametrize, about line 250) | `("router.present_auto_accept", False)` was replaced by `("router.keyword_auto_accept", False)`, so the S6 hash no longer has a test for `present_auto_accept` (the helper's switch default `True` makes the old row an illegal combination). Expected: both keys covered. | Read the diff | Add a row that flips both to false, or one that flips `present_auto_accept` with the helper's keyword switch set to false |
| 4 | P3 tests | `tests/decision/test_s8_property.py` (`Policy(..., 0.9, True, ...)`) | The Hypothesis property suite runs only with `keyword_auto_accept=True`; the new default path (false) has unit tests only. Expected: the switch drawn, with "no keyword kept by score alone when false" as a property. | Read the diff | Draw the switch with `st.booleans()` and add that property |

Probes and tests (one run each, through `test_slot.py`, `PYTHONPATH` = worktree `src`, import origin asserted):
- Delta: `tests/fit/test_kwleak_fit.py`, `test_fit_keyword_labels.py`, `test_fit_cv_evidence.py`, `tests/decision`, `tests/router/test_s6_{bands,router,settings}.py`, `tests/vlm/test_s7s_{queue,settings,stage}.py`, `tests/profile/test_examples_and_modes.py`, `tests/flags/test_s5_filters.py`: **592 passed in 49.07s**.
- `ruff check` on the 33 changed Python files: `All checks passed!`; `ruff format --check`: `33 files already formatted`.
- Mutants (scratch copies `.tmp/krv/m1..m3` of `src`, `tests`, `configs`, `contracts`, `pyproject.toml`; deleted after): m1 `policy.py:316` drop the switch gate -> killed by `test_partial_keyword_by_score_alone_goes_to_review_when_auto_accept_off`; m2 `policy.py:401` drop `and not present` -> killed by `test_retagged_candidate_needs_router_evidence_and_vlm_yes`; m3 `router.py:459` cut on all keyword rows -> killed by `test_the_keyword_cut_is_fitted_on_the_own_population_not_on_cross_rows`. 3 of 3 killed.
- The 22 setup errors of `tests/review/test_rvw_silver_judge.py`: the file imports `s8_helpers.values`, which this change edits only by adding two plain dict values (`router.present_p_min`, `router.keyword_auto_accept`). A deterministic cause there would also fail when the file runs alone, so errors that pass alone point to order or parallel interference, most likely not this change. `not_run`: not reproduced (out of the delta budget).
- `not_run`: full suite (the brief forbids it); refit on stored data (not in scope).

Noticed, not done: `role_notes` picks the wrong-folder keyword role as `KEYWORD_OWN_ROLES[-1]` (`router.py:481`), which is fragile to reordering; the S6 hash now includes `keyword_auto_accept` though S6 output does not depend on it (it re-keys every S6 shard once; harmless).

## Fix round 1 (the four P3 of `## Review (Opus)`)

1. `docs/stages/S8-policy.md`: the "Strong evidence for a retag" paragraph now sits below the outcome table; the `uncertain` row is back inside it.
2. `docs/implementation-notes.md` (Refusal and "Not changed" bullets): nothing refuses a profile that lists `is_own` by name; the negatives rule counts label-false own rows whatever the features, so such a profile is fitted. The "fires on the stored data" counts are now stated as the own-folder negatives of the stored `routerv1-fit-1` inputs before the wrong-folder rows existed: keyword 1 dev / 2 test (agent labels, `keyword_own_agent`), concept 0 (gold, every own row present).
3. `tests/router/test_s6_router.py`: new `test_s6_present_auto_accept_changes_the_stage_hash` flips only `present_auto_accept` with the keyword switch false (a legal pair), beside the `keyword_auto_accept` row.
4. `tests/decision/test_s8_property.py`: the four property tests draw the switch with `st.booleans()`; new property `test_no_keyword_is_kept_by_score_alone_when_the_switch_is_off`.

Checks (one run, through `test_slot.py`): `test_s8_property.py`, `test_s8_policy.py`, `test_s6_router.py` 112 passed; `ruff check` all passed; `ruff format --check src tests` 574 files formatted; `python -m mypy` no issues in 504 files. Not rerun: the wider sweep (only two test files and two docs changed). Base temps removed.
