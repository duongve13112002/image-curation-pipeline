# Fit evidence, run t022b-p2-router-2

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:332409e5525986439fa1b235923fcd5e18f177506847de3e6653ad63ff6dd15a`; overlay target: `.tmp/worktrees/trun/configs/curation.dev.fitted.yaml`; bulky tables: `runs/fit/t022b-p2-router-2/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-098e622c3ce122e1` (merged_folders), `sc-21878ec1e5808fea` (merged_folders), `sc-6333676d054a2b1b` (wrong_folder), `sc-640e47d3d3744bee` (wrong_folder), `sc-87b82fc10f56b235` (composite_split_by_keyword), `sc-886f6f812b9be676` (wrong_folder), `sc-9915e4ddefdfa4da` (wrong_folder), `sc-9c6d1c82c4549097` (merged_folders), `sc-a5b968921837a27d` (wrong_folder), `sc-b1665be689982cf0` (composite_receives_single), `sc-c8f43171d7d7688b` (merged_folders), `sc-c9d9e2cd9a8ffbbd` (merged_folders), `sc-e7c102b2e78b8b79` (composite_receives_single), `sc-d0bc086ce2646b01` (gold_baseline)
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `technical.min_side` | start_retained | `filters.min_side.flag_below` = 256 |
| `technical.aspect` | start_retained | `filters.aspect.flag_above` = 3.0 |
| `technical.file_bytes` | start_retained | `filters.file_bytes.flag_below` = 5120 |
| `concepts.health` | fitted | `concepts.health.coherence_rank_fraction` = 0.4878048780487805, `concepts.health.min_coherence` = 1.0 |
| `dedup.near_dup` | not_run | sentinel stays |
| `dedup.possible_dup_band` | not_run | sentinel stays |
| `dedup.max_cluster_size` | not_run | sentinel stays |
| `dedup.medoid_cosine_min` | not_run | sentinel stays |
| `router.calibrator` | not_run | sentinel stays |
| `router.present` | not_run | sentinel stays |
| `router.absent` | not_run | sentinel stays |
| `router.candidate` | not_run | sentinel stays |
| `router.keyword_present` | not_run | sentinel stays |

## `technical.min_side`

- Status: **start_retained**
- Reason: not contradicted by gold: at the start value 256 gold flags no more than the allowed share; cap 346.0 px on dev (9 of 468 images may be flagged), start 256.0; flagged at 256: dev 0/468, test 0/458
- Chosen: `filters.min_side.flag_below` = 256
- Targets (from the profile): {"allowed_flagged_share": 0.020000000000000018, "confirm": "point_estimate", "recall_target": 0.98, "start": 256.0}
- Counts: {"dev": 468, "minimum_items_per_class": 30, "test": 458}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| min_side_retained | dev | 468 / 468 | 1.0000 | [0.9919, 1.0000] |
| min_side_retained | test | 458 / 458 | 1.0000 | [0.9917, 1.0000] |
- Candidate curve: `curve_technical.min_side.parquet` (248 rows)

## `technical.aspect`

- Status: **start_retained**
- Reason: not contradicted by gold: at the start value 3.0 gold flags no more than the allowed share; cap 2.110054347826087 ratio on dev (9 of 468 images may be flagged), start 3.0; flagged at 3.0: dev 2/468, test 1/458
- Chosen: `filters.aspect.flag_above` = 3.0
- Targets (from the profile): {"allowed_flagged_share": 0.020000000000000018, "confirm": "point_estimate", "recall_target": 0.98, "start": 3.0}
- Counts: {"dev": 468, "minimum_items_per_class": 30, "test": 458}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| aspect_retained | dev | 466 / 468 | 0.9957 | [0.9846, 0.9988] |
| aspect_retained | test | 457 / 458 | 0.9978 | [0.9877, 0.9996] |
- Candidate curve: `curve_technical.aspect.parquet` (281 rows)

## `technical.file_bytes`

- Status: **start_retained**
- Reason: not contradicted by gold: at the start value 5120 gold flags no more than the allowed share; cap 29286.0 bytes on dev (9 of 468 images may be flagged), start 5120.0; flagged at 5120: dev 0/468, test 0/458
- Chosen: `filters.file_bytes.flag_below` = 5120
- Targets (from the profile): {"allowed_flagged_share": 0.020000000000000018, "confirm": "point_estimate", "recall_target": 0.98, "start": 5120.0}
- Counts: {"dev": 468, "minimum_items_per_class": 30, "test": 458}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| file_bytes_retained | dev | 468 / 468 | 1.0000 | [0.9919, 1.0000] |
| file_bytes_retained | test | 458 / 458 | 1.0000 | [0.9917, 1.0000] |
- Candidate curve: `curve_technical.file_bytes.parquet` (468 rows)

## `concepts.health`

- Status: **fitted**
- Reason: coherence_rank_fraction 0.487805, min_coherence 1: dev clean healthy 170/170, mixed flagged 82/111; test clean healthy 97/97, mixed flagged 63/85
- Chosen: `concepts.health.coherence_rank_fraction` = 0.4878048780487805, `concepts.health.min_coherence` = 1.0
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "unit": "folder of one scenario"}
- Counts: {"dev_clean": 170, "dev_mixed": 111, "minimum_folders_per_class": 8, "test_clean": 97, "test_mixed": 85}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| clean_folders_healthy | dev | 170 / 170 | 1.0000 | [0.9779, 1.0000] |
| mixed_folders_flagged | dev | 82 / 111 | 0.7387 | [0.6500, 0.8115] |
| clean_folders_healthy | test | 97 / 97 | 1.0000 | [0.9619, 1.0000] |
| mixed_folders_flagged | test | 63 / 85 | 0.7412 | [0.6391, 0.8224] |
- Note: folders are few: read the intervals before trusting the value outside the dev machine
- Candidate curve: `curve_concepts.health.parquet` (3468 rows)

## `dedup.near_dup`

- Status: **not_run**
- Reason: no near_duplicates scenario was given

## `dedup.possible_dup_band`

- Status: **not_run**
- Reason: no near_duplicates scenario was given

## `dedup.max_cluster_size`

- Status: **not_run**
- Reason: no near_duplicates scenario was given

## `dedup.medoid_cosine_min`

- Status: **not_run**
- Reason: no near_duplicates scenario was given

## `router.calibrator`

- Status: **not_run**
- Reason: keyword head: test-split ECE 0.0736 (interval [0.0708, 0.0763]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule
- Targets (from the profile): {"bootstrap_resamples": 1000, "confirm": "point_estimate", "ece_max": 0.05, "min_items_per_class": 30, "reliability_bins": 10}
- Counts: {"concept": {"dev_absent": 55581, "dev_present": 7831, "test_absent": 57462, "test_ece": 0.01885705163134666, "test_ece_lower": 0.018251547823938202, "test_ece_upper": 0.01943995509921246, "test_present": 6377}, "keyword": {"dev_absent": 38465, "dev_present": 12046, "test_absent": 31741, "test_ece": 0.07364237830297737, "test_ece_lower": 0.07082808307860979, "test_ece_upper": 0.07633582285083469, "test_present": 6638}}
- Note: only the logistic family is built (no tree trainer, no scikit-learn in the project environment): no calibrator-family comparison ran; a gradient-boosted comparison is a listed follow-up
- Note: labels: gold present pairs and construction negatives (a concept of another gold folder, sharing no keyword with what the answer key supports or cannot judge for the image); gold never says 'absent', so a sibling topic that is in fact visible counts as a negative and the share is unmeasured (an audit sample for agent review is exported)
- Table `reliability_router_concept_test.parquet` (10 rows)
- Table `reliability_router_keyword_test.parquet` (10 rows)

## `router.present`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0736 (interval [0.0708, 0.0763]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.absent`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0736 (interval [0.0708, 0.0763]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.candidate`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0736 (interval [0.0708, 0.0763]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## `router.keyword_present`

- Status: **not_run**
- Reason: the calibrator was not fitted: keyword head: test-split ECE 0.0736 (interval [0.0708, 0.0763]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
- S6 and S7 fits (T-022b): present labels are gold; absent labels are construction negatives, an ASSUMPTION (a concept or keyword of another gold folder that the answer key neither supports nor cannot judge for the image): gold never says 'absent', so a visible-but-unlabelled sibling topic counts as a negative and that share is unmeasured. No teacher or silver label is used (R-007); the VLM fit reads the raw answers of the dev backend only, per answer mode, and the limits hold for that backend, prompt and image size alone.
- Calibrators are checked on the test split by reliability bins and an expected calibration error with a seeded bootstrap interval against the design bound `fit.calibration.ece_max` (a design value, not a measurement).
