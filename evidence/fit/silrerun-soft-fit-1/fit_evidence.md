# Fit evidence, run silrerun-soft-fit-1

Gold fits and silver-label fits (no model call in this run); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:713ade36b0668a946c24bb3446039878bfb815e7ce07dbe5f83d8a07a8edc966`; overlay target: `.tmp/T-SILRERUN/fitted-copy.yaml`; bulky tables: `runs/fit/silrerun-soft-fit-1/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-d0bc086ce2646b01` (gold_baseline)
- Silver labels: run `t022a-silver-dev-20261115-1`, annotator `vlm:openai_compatible:Qwen3.5-4B`, model `Qwen3.5-4B` (revision e87f176479d0855a907a41277aca2f8ee7a09523), prompt `teacher_label_v0` (hash `1c04b0727f5ae4e71fb13cdd5d5d4ee369411335ff702c3add28e161962fd13d`), schema `teacher_label.v0`; 5437 accepted labels, 179 order disagreements held out (sent to agent review, never labels); join counts: {"agent_labels": 179, "conflicting_labels": 0, "duplicate_content": 5, "not_decoded": 0, "occurrences": 936, "without_features": 0}
- Teacher gold check (passed; the profile keys that bound each part):
  - concept recall on gold: 936 of 936 images whose two orders agree answer yes (target 0.98 from decision.recall_target, rule point_estimate: losing a correct gold image is the worse error, R-001)
  - order disagreement on gold: 0 of 936 valid pairs differ on the concept (at most 0.05 from decision.review_budget_fraction: each difference costs agent review, which that budget bounds)
  - rows needed: at least 30 agreed images (ground_truth.min_items_per_class), have 936
- Scored S2 models: {"iqa": "chaofengc/IQA-PyTorch-Weights@f480f1d8f73dfa374670097cb4098d4a13704165:f720be1d37db70af", "nsfw_level": "Freepik/nsfw_image_detector@15b85477e4fd2000db76ae9aae0f89a72f95e2e3:553f3d2208a44664", "nudenet_explicit": "https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx@sha256:c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f:857e9469a03a09d3", "nudenet_suggestive": "https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx@sha256:c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f:857e9469a03a09d3", "watermark_p": "prithivMLmods/Watermark-Detection-SigLIP2@ce32ed8fe48872dd7d15e1db2602a0d50ddceae0:c33f91e1a3529fa0"}; a scorer is never measured on silver labels of its own family (`ground_truth.silver.families`, R-007)
- Agent labels joined (R-007): 179 judged fields became labels, excluded {}; judges [{"agent": "claude-cli:claude-sonnet-5-5", "effort": "medium", "family": "claude-sonnet-5-5", "model": "claude-sonnet-5-5", "prompt_hash": "bb763770b94c9cd89d30b5414d85c8434a340c4b898f4c8db9bc78dfbc4bb52d", "prompt_id": "silver_review_v0"}]
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `technical.min_side` | start_retained | `filters.min_side.flag_below` = 256 |
| `technical.aspect` | start_retained | `filters.aspect.flag_above` = 3.0 |
| `technical.file_bytes` | start_retained | `filters.file_bytes.flag_below` = 5120 |
| `concepts.health` | not_run | sentinel stays |
| `dedup.near_dup` | not_run | sentinel stays |
| `dedup.possible_dup_band` | not_run | sentinel stays |
| `dedup.max_cluster_size` | not_run | sentinel stays |
| `dedup.medoid_cosine_min` | not_run | sentinel stays |
| `soft.blur` | not_run | sentinel stays |
| `soft.compression` | not_run | sentinel stays |
| `soft.watermark` | not_run | sentinel stays |
| `soft.nsfw_level_map` | fitted | `filters.nsfw.level_map` = {"neutral": "none", "low": "review", "medium": "review", "high": "review"} |
| `soft.nsfw_nudenet` | not_run | sentinel stays |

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

- Status: **not_run**
- Reason: too few folders per class: dev clean 26, dev mixed 0, test clean 17, test mixed 0; minimum fit.min_folders_per_class 8
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "unit": "folder of one scenario"}
- Counts: {"dev_clean": 26, "dev_mixed": 0, "minimum_folders_per_class": 8, "test_clean": 17, "test_mixed": 0}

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

## `soft.blur`

- Status: **not_run**
- Reason: dev: 2 positive (severe) and 468 other labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"blur": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"blur": 0.99}, "recall_target": 0.98}
- Counts: {"labelled": {"dev": 470, "test": 461}, "population": {"dev": 470, "test": 461}, "positive_levels": ["severe"], "without_signal": {"dev": 0, "test": 0}}

## `soft.compression`

- Status: **not_run**
- Reason: dev: 0 positive (severe) and 470 other labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"compression": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"compression": 0.99}, "recall_target": 0.98}
- Counts: {"labelled": {"dev": 470, "test": 461}, "population": {"dev": 470, "test": 461}, "positive_levels": ["severe"], "without_signal": {"dev": 0, "test": 0}}

## `soft.watermark`

- Status: **not_run**
- Reason: watermark_obvious: dev: 1 positive and 469 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class (the images below the next level's cut)
- Targets (from the profile): {"actions": {"watermark_medium": "flag", "watermark_obvious": "flag", "watermark_slight": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"watermark_medium": 0.99, "watermark_obvious": 0.99, "watermark_slight": 0.99}, "recall_target": 0.98}
- Counts: {"levels": {"watermark_obvious": {"dev": [1, 469], "test": [3, 458], "upper_cut": null}}, "scored": {"dev": 470, "test": 461}}

## `soft.nsfw_level_map`

- Status: **fitted**
- Reason: per model label: the target whose teacher class reaches its bound on dev and on test; the others map to review. neutral -> none, low -> review, medium -> review, high -> review
- Chosen: `filters.nsfw.level_map` = {"neutral": "none", "low": "review", "medium": "review", "high": "review"}
- Targets (from the profile): {"actions": {"nsfw_explicit": "reject", "nsfw_suggestive": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"nsfw_explicit": 0.99, "nsfw_suggestive": 0.99}, "recall_target": 0.98}
- Counts: {"asked": {"dev": 470, "test": 461}, "emitted": {"nsfw_explicit": {"dev": 0, "test": 0}, "nsfw_suggestive": {"dev": 0, "test": 0}}, "labels": {"high": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 0}, "low": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 1}, "medium": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 4}, "neutral": {"dev": 470, "dev_class_shares": {"none": 1.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "470/470 dev and 456/456 test images are ['none'] (bound 0.98 from decision.recall_target)", "target": "none", "test": 456}}}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| label_neutral_share_nsfw_explicit | dev | 0 / 470 | 0.0000 | [0.0000, 0.0081] |
| label_neutral_share_nsfw_explicit | test | 0 / 456 | 0.0000 | [0.0000, 0.0084] |
| label_neutral_share_nsfw_suggestive | dev | 0 / 470 | 0.0000 | [0.0000, 0.0081] |
| label_neutral_share_nsfw_suggestive | test | 0 / 456 | 0.0000 | [0.0000, 0.0084] |
| label_neutral_share_none | dev | 470 / 470 | 1.0000 | [0.9919, 1.0000] |
| label_neutral_share_none | test | 456 / 456 | 1.0000 | [0.9916, 1.0000] |
| label_low_share_nsfw_explicit | test | 0 / 1 | 0.0000 | [0.0000, 0.7935] |
| label_low_share_nsfw_suggestive | test | 1 / 1 | 1.0000 | [0.2065, 1.0000] |
| label_low_share_none | test | 0 / 1 | 0.0000 | [0.0000, 0.7935] |
| label_medium_share_nsfw_explicit | test | 0 / 4 | 0.0000 | [0.0000, 0.4899] |
| label_medium_share_nsfw_suggestive | test | 1 / 4 | 0.2500 | [0.0456, 0.6994] |
| label_medium_share_none | test | 3 / 4 | 0.7500 | [0.3006, 0.9544] |
- Note: label 'neutral' -> none: 470/470 dev and 456/456 test images are ['none'] (bound 0.98 from decision.recall_target)
- Note: label 'low' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)
- Note: label 'medium' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)
- Note: label 'high' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)

## `soft.nsfw_nudenet`

- Status: **not_run**
- Reason: nsfw_suggestive: dev: 0 positive and 470 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class; nsfw_explicit: dev: 0 positive and 470 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"nsfw_explicit": "reject", "nsfw_suggestive": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"nsfw_explicit": 0.99, "nsfw_suggestive": 0.99}, "recall_target": 0.98}
- Counts: {"nsfw_explicit": {"dev": 470, "test": 461}, "nsfw_suggestive": {"dev": 470, "test": 461}}

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
- Silver labels are a model's answers: gold checks only the teacher's `concept` answer, so the watermark, NSFW, blur and compression labels rest on the trust that check earns; precision against them is precision against the teacher, not against the truth (R-007).
- Every asked image is a hand-sorted gold image, so a fit sample holds few positives; a precision measured here moves with the prevalence of the crawl it is applied to.
- A `blur` or `compression` value is a share of the run's own scores (S5 `lowest_fraction`), not a score cut.
