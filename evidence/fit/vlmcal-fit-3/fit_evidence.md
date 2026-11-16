# Fit evidence, run vlmcal-fit-3

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:995f1ee2967bd5dbaa91ab53e0717b9625f71a4875a250e48175df12679d4971`; overlay target: `.tmp/T-VLMCAL/overlay.yaml`; bulky tables: `runs/fit/vlmcal-fit-3/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-098e622c3ce122e1` (merged_folders), `sc-21878ec1e5808fea` (merged_folders), `sc-6333676d054a2b1b` (wrong_folder), `sc-640e47d3d3744bee` (wrong_folder), `sc-87b82fc10f56b235` (composite_split_by_keyword), `sc-886f6f812b9be676` (wrong_folder), `sc-9915e4ddefdfa4da` (wrong_folder), `sc-9c6d1c82c4549097` (merged_folders), `sc-a5b968921837a27d` (wrong_folder), `sc-b1665be689982cf0` (composite_receives_single), `sc-c8f43171d7d7688b` (merged_folders), `sc-c9d9e2cd9a8ffbbd` (merged_folders), `sc-d0bc086ce2646b01` (gold_baseline), `sc-e7c102b2e78b8b79` (composite_receives_single)
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `technical.min_side` | start_retained | `filters.min_side.flag_below` = 256 |
| `technical.aspect` | start_retained | `filters.aspect.flag_above` = 3.0 |
| `technical.file_bytes` | start_retained | `filters.file_bytes.flag_below` = 5120 |
| `concepts.health` | unconfirmed | sentinel stays |
| `dedup.near_dup` | not_run | sentinel stays |
| `dedup.possible_dup_band` | not_run | sentinel stays |
| `dedup.max_cluster_size` | not_run | sentinel stays |
| `dedup.medoid_cosine_min` | not_run | sentinel stays |
| `vlm.calibration` | fitted | `vlm.stage.calibration_artifact` = "vlm_collect_haiku.json" |
| `vlm.keyword` | not_run | sentinel stays |
| `vlm.present` | unconfirmed | sentinel stays |
| `vlm.absent` | not_run | sentinel stays |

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

- Status: **unconfirmed**
- Reason: edge_value: the chosen min_coherence is the largest candidate of its fraction and every candidate of the chosen fraction keeps every clean dev folder healthy, so the clean-recall target never bound there; the value is a boundary of the candidate set, not a fit (R-004); the curve with the clean false-flag share (A) and the share of all folders flagged (B) is in the evidence for the user to choose an operating point; coherence_rank_fraction 0.487805, min_coherence 1: dev clean healthy 170/170, mixed flagged 82/111; test clean healthy 97/97, mixed flagged 63/85
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "review_budget_fraction": 0.05, "unit": "folder of one scenario; the interval sample size is the number of split-group components"}
- Counts: {"dev_clean": 170, "dev_clean_groups": 1, "dev_mixed": 111, "dev_mixed_groups": 1, "minimum_folders_per_class": 8, "test_clean": 97, "test_clean_groups": 1, "test_mixed": 85, "test_mixed_groups": 1}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| clean_folders_healthy | dev | 170 / 170 | 1.0000 | [0.2065, 1.0000] |
| mixed_folders_flagged | dev | 82 / 111 | 0.7387 | [0.0000, 0.7935] |
| clean_folders_healthy | test | 97 / 97 | 1.0000 | [0.2065, 1.0000] |
| mixed_folders_flagged | test | 63 / 85 | 0.7412 | [0.0000, 0.7935] |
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

## `vlm.calibration`

- Status: **fitted**
- Reason: 1 key(s) calibrated on dev, none worse than the raw probability on test; 1 key(s) without an entry (see the table)
- Chosen: `vlm.stage.calibration_artifact` = "vlm_collect_haiku.json"
- Targets (from the profile): {"confirm": "point_estimate", "cv_folds": 5, "isotonic_min_per_class": 50, "min_items_per_class": 30}
- Counts: {"keys": {"structured_answer | anthropic | claude-haiku-5-5 | null | concept_visibility_abcd_v0 | 1024 | original": {"cv_brier": {"isotonic": 0.03615463047748121, "platt": 0.07306911568321962}, "method": "isotonic", "skipped": {}, "test_brier_calibrated": 0.15020594668199336, "test_brier_raw": 0.17137079661071913, "test_ece": 0.13020762669165145, "test_ece_interval": [0.10682048499346658, 0.154144348936223]}}, "left_out": ["structured_answer | anthropic | claude-haiku-5-5 | null | keyword_visibility_abcd_v0 | 1024 | original: calibration, dev: 204 present and 0 absent labelled pairs, minimum ground_truth.min_items_per_class 30 for each class"]}
- Note: labels: gold present items and construction negatives (a concept or keyword the answer key neither supports nor cannot judge for the image); gold never says 'absent', so the share of visible-but-unlabelled items among the negatives is unmeasured (an audit sample for agent review is exported). No teacher or silver label is used (R-007)
- Table `vlm_calibration_keys.parquet` (2 rows)
- Table `reliability_vlm_test.parquet` (6 rows)

## `vlm.keyword`

- Status: **not_run**
- Reason: 0 calibrated keys for role 'keyword_scorer' in its configured mode 'structured_answer'; the limit needs exactly one (a limit is never fitted across modes, providers or models)

## `vlm.present`

- Status: **unconfirmed**
- Reason: cut 0.981651 reaches precision 0.99 on dev (267/269) but not on test (259/268) by the `point_estimate` rule
- Targets (from the profile): {"confirm": "point_estimate", "min_items_per_class": 30, "precision_min": 0.99}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| vlm_present_precision | dev | 267 / 269 | 0.9926 | [0.9733, 0.9980] |
| vlm_present_precision | test | 259 / 268 | 0.9664 | [0.9374, 0.9822] |
- Note: labels: gold present items and construction negatives (a concept or keyword the answer key neither supports nor cannot judge for the image); gold never says 'absent', so the share of visible-but-unlabelled items among the negatives is unmeasured (an audit sample for agent review is exported). No teacher or silver label is used (R-007)
- Candidate curve: `curve_vlm.present.parquet` (10 rows)

## `vlm.absent`

- Status: **not_run**
- Reason: vlm_present_p_min is not fitted (unconfirmed): vlm_absent_p_max is capped below it

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
- S6 and S7 fits (T-022b): present labels are gold; absent labels are construction negatives, an ASSUMPTION (a concept or keyword of another gold folder that the answer key neither supports nor cannot judge for the image): gold never says 'absent', so a visible-but-unlabelled sibling topic counts as a negative and that share is unmeasured. No teacher or silver label is used (R-007); the VLM fit reads the raw answers of the dev backend only, per answer mode, and the limits hold for that backend, prompt and image size alone.
- Calibrators are checked on the test split by reliability bins and an expected calibration error with a seeded bootstrap interval against the design bound `fit.calibration.ece_max` (a design value, not a measurement).
