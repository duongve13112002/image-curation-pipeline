# Fit evidence, run routerv1-fit-2

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:500535258a64df9780904ddd89b7223a3f5f9e52b71621f2fb55d7cde86b24fd`; overlay target: `configs/curation.dev.fitted.yaml`; bulky tables: `runs/fit/routerv1-fit-2/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-098e622c3ce122e1` (merged_folders), `sc-21878ec1e5808fea` (merged_folders), `sc-6333676d054a2b1b` (wrong_folder), `sc-640e47d3d3744bee` (wrong_folder), `sc-87b82fc10f56b235` (composite_split_by_keyword), `sc-886f6f812b9be676` (wrong_folder), `sc-9915e4ddefdfa4da` (wrong_folder), `sc-9c6d1c82c4549097` (merged_folders), `sc-a5b968921837a27d` (wrong_folder), `sc-b1665be689982cf0` (composite_receives_single), `sc-c8f43171d7d7688b` (merged_folders), `sc-c9d9e2cd9a8ffbbd` (merged_folders), `sc-e7c102b2e78b8b79` (composite_receives_single), `sc-d0bc086ce2646b01` (gold_baseline)
- Agent keyword labels joined (R-007) from keyword run `t022d-kw-v1-20261114-1`: 297 labels {"not_visible": 3, "visible": 294}, excluded {"judges_disagree": 14, "unsure": 7}; at least 2 judge(s) agreed on each; judges [{"agent": "claude_example", "effort": "medium", "family": "claude-sonnet-5-5", "model": "claude-sonnet-5-5", "prompt_hash": "ee48f8e5cdf448254b84f93242c80b9908d225b71c7cb7694b1bc12368fd7c73", "prompt_id": "keyword_visibility_v1"}, {"agent": "codex_example", "effort": "medium", "family": "gpt-6.1-sol", "model": "gpt-6.1-sol", "prompt_hash": "ee48f8e5cdf448254b84f93242c80b9908d225b71c7cb7694b1bc12368fd7c73", "prompt_id": "keyword_visibility_v1"}]; import digest `sha256:bfd629e54edef7f31eb35adfc87d89985daa711f578a548370975fd86a572428`; keyword rows of other concepts: `keep`. On the own-folder rows the agents labelled, the test ECE measures agreement with the agents, not with ground truth
- Agent concept labels joined (R-007): {"by_role": {"candidate": {"judges_disagree": 2, "not_visible": 23, "unsure": 3, "visible": 9}, "control_negative": {"judges_disagree": 2, "mixed": 1, "not_visible": 19, "unsure": 1, "visible": 7}, "control_positive": {"judges_disagree": 3, "visible": 27}}, "input_digest": "sha256:217649c4cb4acce135904c9e1dea81002fdda94c8d15cc61890a0ce6a58ffc38", "judges": [{"agent": "codex_example", "family": "gpt-6.1-sol", "model": "gpt-6.1-sol"}, {"agent": "claude_example", "family": "claude-sonnet-5-5", "model": "claude-sonnet-5-5"}], "min_judges": 2, "not_judged": 0, "run_id": "t-noise-kw-1"}
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `router.calibrator` | not_run | sentinel stays |
| `router.present` | not_run | sentinel stays |
| `router.absent` | not_run | sentinel stays |
| `router.candidate` | not_run | sentinel stays |
| `router.keyword_present` | not_run | sentinel stays |

## `router.calibrator`

- Status: **not_run**
- Reason: keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule
- Targets (from the profile): {"bootstrap_resamples": 1000, "confirm": "point_estimate", "ece_max": 0.05, "min_items_per_class": 30, "reliability_bins": 10}
- Counts: {"concept": {"dev_absent": 55841, "dev_present": 7845, "test_absent": 57688, "test_ece": 0.018404562695007978, "test_ece_lower": 0.01795050967875322, "test_ece_upper": 0.01909439143317323, "test_present": 6483}, "keyword": {"by_role": {"keyword_cross": {"dev_absent": 38465, "dev_present": 3047, "test_absent": 31741, "test_ece": 0.08056169964637132, "test_ece_lower": 0.07869799585446288, "test_ece_upper": 0.08252539079022396, "test_present": 419}, "keyword_own_agent": {"dev_absent": 1, "dev_present": 280, "test_absent": 2, "test_ece": 0.344473675492838, "test_ece_lower": 0.22638095131656, "test_ece_upper": 0.49750691274663916, "test_present": 14}, "keyword_own_gold": {"dev_absent": 0, "dev_present": 4881, "test_absent": 0, "test_ece": 0.33950030515850516, "test_ece_lower": 0.3296203613572539, "test_ece_upper": 0.3493191941831004, "test_present": 5900}, "keyword_own_wrong_folder": {"dev_absent": 438, "dev_present": 0, "test_absent": 415, "test_ece": 0.05702950909220474, "test_ece_lower": 0.03815887356726179, "test_ece_upper": 0.07761689298142983, "test_present": 0}}, "dev_absent": 38904, "dev_present": 8208, "test_absent": 32158, "test_ece": 0.062488218662724956, "test_ece_lower": 0.06002597416404353, "test_ece_upper": 0.06506493506516393, "test_present": 6333}}
- Note: only the logistic family is built (no tree trainer, no scikit-learn in the project environment): no calibrator-family comparison ran; a gradient-boosted comparison is a listed follow-up
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Note: keyword head with agent labels (T-022d, decision 182): rows of `keyword_own_agent` are own-folder keywords of multi-keyword folders labelled visible or not visible by the agent judges, so on those rows the test ECE measures agreement with the agents, not with ground truth; `keyword_own_gold` rows keep gold's label; `keyword_cross` rows are construction negatives. `counts.keyword.by_role` gives the class counts and the test ECE of each role apart
- Note: own-folder rows of an image the key places in another folder (`own_wrong_folder`, `keyword_own_wrong_folder`) are labelled absent under a pessimistic assumption: the key lists the sitting folder's other keywords as unknown, not absent, so an unknown tag counts as not visible here. A sibling topic that is in fact visible is counted wrong, so a false-accept rate measured on these rows is an upper bound
- Table `reliability_router_concept_test.parquet` (10 rows)
- Table `reliability_router_keyword_test.parquet` (10 rows)

## `router.present`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.absent`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.candidate`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.keyword_present`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
- S6 and S7 fits (T-022b): present labels are gold; absent labels are construction negatives, an ASSUMPTION (a concept or keyword of another gold folder that the answer key neither supports nor cannot judge for the image): gold never says 'absent', so a visible-but-unlabelled sibling topic counts as a negative and that share is unmeasured. No teacher or silver label is used (R-007); the VLM fit reads the raw answers of the dev backend only, per answer mode, and the limits hold for that backend, prompt and image size alone.
- Calibrators are checked on the test split by reliability bins and an expected calibration error with a seeded bootstrap interval against the design bound `fit.calibration.ece_max` (a design value, not a measurement).
