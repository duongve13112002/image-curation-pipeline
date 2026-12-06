# Fit evidence, run routerv1-clipfit-2026-12-06

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:e90e35816d2c975d5482e770e09b0057e27d075dfab74c4066be8052f55dcdb9`; overlay target: `.tmp/worktrees/clipfit/.tmp/T-CLIPFIT/clipstral.fitted.yaml`; bulky tables: `runs/fit/routerv1-clipfit-2026-12-06/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98; false-flag budgets (fit.false_flag_budget): possible_dup_band 0.05, folder_health 0.05; S8/S9 doubt-rate budget (decision.review_budget_fraction) 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-098e622c3ce122e1` (merged_folders), `sc-21878ec1e5808fea` (merged_folders), `sc-6333676d054a2b1b` (wrong_folder), `sc-640e47d3d3744bee` (wrong_folder), `sc-87b82fc10f56b235` (composite_split_by_keyword), `sc-886f6f812b9be676` (wrong_folder), `sc-9915e4ddefdfa4da` (wrong_folder), `sc-9c6d1c82c4549097` (merged_folders), `sc-a5b968921837a27d` (wrong_folder), `sc-b1665be689982cf0` (composite_receives_single), `sc-c8f43171d7d7688b` (merged_folders), `sc-c9d9e2cd9a8ffbbd` (merged_folders), `sc-e7c102b2e78b8b79` (composite_receives_single), `sc-d0bc086ce2646b01` (gold_baseline)
- Agent keyword labels joined (R-007) from keyword run `t022d-kw-v1-20261114-1`: 297 labels {"not_visible": 3, "visible": 294}, excluded {"judges_disagree": 14, "unsure": 7}; at least 2 judge(s) agreed on each; judges [{"agent": "claude_example", "effort": "medium", "family": "claude-sonnet-5-5", "model": "claude-sonnet-5-5", "prompt_hash": "ee48f8e5cdf448254b84f93242c80b9908d225b71c7cb7694b1bc12368fd7c73", "prompt_id": "keyword_visibility_v1"}, {"agent": "codex_example", "effort": "medium", "family": "gpt-6.1-sol", "model": "gpt-6.1-sol", "prompt_hash": "ee48f8e5cdf448254b84f93242c80b9908d225b71c7cb7694b1bc12368fd7c73", "prompt_id": "keyword_visibility_v1"}]; import digest `sha256:bfd629e54edef7f31eb35adfc87d89985daa711f578a548370975fd86a572428`; keyword rows of other concepts: `keep`. On the own-folder rows the agents labelled, the test ECE measures agreement with the agents, not with ground truth
- Agent concept labels joined (R-007): {"by_role": {"candidate": {"judges_disagree": 2, "not_visible": 23, "unsure": 3, "visible": 9}, "control_negative": {"judges_disagree": 2, "mixed": 1, "not_visible": 19, "unsure": 1, "visible": 7}, "control_positive": {"judges_disagree": 3, "visible": 27}}, "input_digest": "sha256:217649c4cb4acce135904c9e1dea81002fdda94c8d15cc61890a0ce6a58ffc38", "judges": [{"agent": "codex_example", "family": "gpt-6.1-sol", "model": "gpt-6.1-sol"}, {"agent": "claude_example", "family": "claude-sonnet-5-5", "model": "claude-sonnet-5-5"}], "min_judges": 2, "not_judged": 0, "run_id": "t-noise-kw-1"}
- Calibration-only run: only the `router` calibration fit(s) ran; the `technical`, `health`, `dedup`, `soft` fits did not run and their inputs were not built or checked, so this record says nothing about them and the overlay keeps their values
- Embedding model of the S3 scores: `mistral-multimodal-embed-1b` (mistralai/Mistral-Multimodal-Embed-1B@bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff)

| Experiment | Status | Values |
|---|---|---|
| `router.calibrator` | fitted | `router.calibrator.kind` = "logistic", `router.calibrator.artifact` = "router_calibrator.json" |
| `router.present` | unconfirmed | sentinel stays |
| `router.absent` | fitted | `router.absent_p_max` = 0.020380737067097643, `router.absent_proto_cos_max` = 0.7355774641036987 |
| `router.candidate` | unconfirmed | sentinel stays |
| `router.keyword_present` | fitted | `router.keyword_present_p_min` = 0.566334150105308 |
| `router.candidate_strong` | evidence_only | sentinel stays |

## `router.calibrator`

- Status: **fitted**
- Reason: ridge logistic regression per head fitted on dev; calibration on test within the ECE bound
- Chosen: `router.calibrator.kind` = "logistic", `router.calibrator.artifact` = "router_calibrator.json"
- Targets (from the profile): {"bootstrap_resamples": 1000, "confirm": "point_estimate", "ece_max": 0.05, "min_items_per_class": 30, "reliability_bins": 10}
- Counts: {"concept": {"dev_absent": 55539, "dev_present": 7857, "test_absent": 57558, "test_ece": 0.018147015882487284, "test_ece_lower": 0.017492473423468047, "test_ece_upper": 0.01880935973845248, "test_present": 6485}, "keyword": {"by_role": {"keyword_own_agent": {"dev_absent": 1, "dev_present": 280, "test_absent": 2, "test_ece": 0.10712007250247654, "test_ece_lower": 0.003950320902740798, "test_ece_upper": 0.25820657415776416, "test_present": 14}, "keyword_own_gold": {"dev_absent": 0, "dev_present": 4881, "test_absent": 0, "test_ece": 0.024922922620845264, "test_ece_lower": 0.02325721615363245, "test_ece_upper": 0.026590634628918388, "test_present": 5900}, "keyword_own_wrong_folder": {"dev_absent": 438, "dev_present": 0, "test_absent": 415, "test_ece": 0.16571448643865877, "test_ece_lower": 0.13953800606791436, "test_ece_upper": 0.19159559205308566, "test_present": 0}}, "cross_rows_not_fitted": {"dev": 70879, "test": 55660}, "dev_absent": 439, "dev_present": 5161, "test_absent": 417, "test_ece": 0.01837370419937264, "test_ece_lower": 0.01606504022522191, "test_ece_upper": 0.020933660086932825, "test_present": 5914}}
- Note: only the logistic family is built (no tree trainer, no scikit-learn in the project environment): no calibrator-family comparison ran; a gradient-boosted comparison is a listed follow-up
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Note: keyword head (T-REFITFIX): trained, calibrated and gated on the own-concept keywords S6 scores; the `keyword_cross` rows are not fitted (counted in `cross_rows_not_fitted`). That population is mostly present, so the pooled ECE is carried by the present rows: read the per-role ECE in `counts.keyword.by_role` (the absent own-folder rows are the weak spot) before trusting the probability of a low-ranked keyword
- Note: keyword head with agent labels (T-022d, decision 182): rows of `keyword_own_agent` are own-folder keywords of multi-keyword folders labelled visible or not visible by the agent judges, so on those rows the test ECE measures agreement with the agents, not with ground truth; `keyword_own_gold` rows keep gold's label; `keyword_cross` rows (construction negatives) are not fitted since T-REFITFIX. `counts.keyword.by_role` gives the class counts and the test ECE of each role apart
- Note: own-folder rows of an image the key places in another folder (`own_wrong_folder`, `keyword_own_wrong_folder`) are labelled absent under a pessimistic assumption: the key lists the sitting folder's other keywords as unknown, not absent, so an unknown tag counts as not visible here. A sibling topic that is in fact visible is counted wrong, so a false-accept rate measured on these rows is an upper bound
- Note: test ECE concept 0.0181 [0.0175, 0.0188], keyword 0.0184 [0.0161, 0.0209]; bound 0.05 is a design value (`fit.calibration.ece_max`, not a measurement)
- Table `reliability_router_concept_test.parquet` (10 rows)
- Table `reliability_router_keyword_test.parquet` (10 rows)

## `router.present`

- Status: **unconfirmed**
- Reason: cut 0.60577 reaches precision 0.99 on dev (6466/6531) but not on test (6113/6249) by the `point_estimate` rule
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "precision_min": 0.99}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| router_present_precision | dev | 6466 / 6531 | 0.9900 | [0.9873, 0.9922] |
| router_present_precision | test | 6113 / 6249 | 0.9782 | [0.9743, 0.9816] |
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Candidate curve: `curve_router.present.parquet` (40541 rows)

## `router.absent`

- Status: **fitted**
- Reason: extreme dev cut that keeps recall >= 0.98, confirmed on test (6050/6050)
- Chosen: `router.absent_p_max` = 0.020380737067097643, `router.absent_proto_cos_max` = 0.7355774641036987
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "recall_target": 0.98}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| router_absent_p_max_recall | dev | 6259 / 6259 | 1.0000 | [0.9994, 1.0000] |
| router_absent_p_max_recall | test | 6050 / 6050 | 1.0000 | [0.9994, 1.0000] |
| router_absent_p_max_absent_past_cut | dev | 239 / 302 | 0.7914 | [0.7420, 0.8334] |
| router_absent_p_max_absent_past_cut | test | 259 / 374 | 0.6925 | [0.6440, 0.7371] |
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Note: absent_p_max 0.0203807 is cut on the own pairs S6 scores (roles own, own_wrong_folder; candidate rows excluded), capped below 0.0206707 (own-population dev present cut)
- Note: absent_proto_cos_max 0.735577: present own pairs kept on dev 6133/6258, on test 5949/6050, confirmed True; both signals together lose 0/6258 (dev) and 0/6050 (test) present own pairs. Gold has no absent own pair, so the benefit of the prototype signal is not measured, only its guard
- Note: signals on the own pairs, dev {'own_pairs': 6561, 'absent_pairs': 302, 'caught_by_p': 239, 'caught_by_prototype': 218, 'caught_by_both': 180, 'between_cut_and_limit': 0, 'between_present': 0, 'between_absent': 0}, test {'own_pairs': 6424, 'absent_pairs': 374, 'caught_by_p': 259, 'caught_by_prototype': 228, 'caught_by_both': 175, 'between_cut_and_limit': 0, 'between_present': 0, 'between_absent': 0}: own pairs between the absent cut and the cap are separated by the prototype signal alone
- Candidate curve: `curve_router.absent.parquet` (239 rows)

## `router.candidate`

- Status: **unconfirmed**
- Reason: cut 0.00830502 keeps recall >= 0.975 on dev but not on test (417/435) by the `point_estimate` rule
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "recall_target": 0.975, "recall_target_key": "router.candidate_recall_target"}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| router_candidate_p_min_recall | dev | 1559 / 1598 | 0.9756 | [0.9668, 0.9821] |
| router_candidate_p_min_recall | test | 417 / 435 | 0.9586 | [0.9355, 0.9737] |
| router_candidate_p_min_absent_past_cut | dev | 18116 / 55237 | 0.3280 | [0.3241, 0.3319] |
| router_candidate_p_min_absent_past_cut | test | 19660 / 57184 | 0.3438 | [0.3399, 0.3477] |
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Candidate curve: `curve_router.candidate.parquet` (35785 rows)

## `router.keyword_present`

- Status: **fitted**
- Reason: loosest dev cut with precision >= 0.99, confirmed on test (5871/5921)
- Chosen: `router.keyword_present_p_min` = 0.566334150105308
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "precision_min": 0.99}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| router_keyword_present_precision | dev | 5131 / 5182 | 0.9902 | [0.9871, 0.9925] |
| router_keyword_present_precision | test | 5871 / 5921 | 0.9916 | [0.9889, 0.9936] |
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Note: own-folder rows of an image the key places in another folder (`own_wrong_folder`, `keyword_own_wrong_folder`) are labelled absent under a pessimistic assumption: the key lists the sitting folder's other keywords as unknown, not absent, so an unknown tag counts as not visible here. A sibling topic that is in fact visible is counted wrong, so a false-accept rate measured on these rows is an upper bound
- Candidate curve: `curve_router.keyword_present.parquet` (3314 rows)

## `router.candidate_strong`

- Status: **evidence_only**
- Reason: the cut is fitted and confirmed, but router.candidate_strong_p_min is adopted only by `combine.candidate_strong` (decisions 253 and 256), so this fit keeps the value as evidence and writes nothing to the overlay; loosest dev cut with precision >= 0.99, confirmed on test (116/116)
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "precision_min": 0.99}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| router_candidate_strong_precision | dev | 101 / 102 | 0.9902 | [0.9465, 0.9983] |
| router_candidate_strong_precision | test | 116 / 116 | 1.0000 | [0.9679, 1.0000] |
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Note: candidate_strong_p_min (T-CANDKEYS, decision 242): cut on the candidate pairs only (mostly absent: see the counts), the population whose probability S8 compares to it, never on the own-concept pairs `present_p_min` is cut on; the precision is `router.precision_target`, and when no cut reaches it the key stays a sentinel and S8 sends the candidates that need score evidence to review
- Candidate curve: `curve_router.candidate_strong.parquet` (35785 rows)

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
- S6 and S7 fits (T-022b): present labels are gold; absent labels are construction negatives, an ASSUMPTION (a concept or keyword of another gold folder that the answer key neither supports nor cannot judge for the image): gold never says 'absent', so a visible-but-unlabelled sibling topic counts as a negative and that share is unmeasured. No teacher or silver label is used (R-007); the VLM fit reads the raw answers of the dev backend only, per answer mode, and the limits hold for that backend, prompt and image size alone.
- Calibrators are checked on the test split by reliability bins and an expected calibration error with a seeded bootstrap interval against the design bound `fit.calibration.ece_max` (a design value, not a measurement).
