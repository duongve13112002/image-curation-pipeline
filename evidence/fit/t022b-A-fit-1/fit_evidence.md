# Fit evidence, run t022b-A-fit-1

Gold fits and silver-label fits (no model call in this run); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:bcd764c0cd76f60807f3f98c9ae951c4c5b5fd3c1c4673b2252b65581f64f7c8`; overlay target: `.tmp/worktrees/trun/configs/curation.dev.fitted.yaml`; bulky tables: `runs/fit/t022b-A-fit-1/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-098e622c3ce122e1` (merged_folders), `sc-14cae69cdbe13c6b` (near_duplicates), `sc-2049ec54fcaed028` (near_duplicates), `sc-21878ec1e5808fea` (merged_folders), `sc-299e344fbd0960c1` (near_duplicates), `sc-6333676d054a2b1b` (wrong_folder), `sc-640e47d3d3744bee` (wrong_folder), `sc-886f6f812b9be676` (wrong_folder), `sc-9915e4ddefdfa4da` (wrong_folder), `sc-9c6d1c82c4549097` (merged_folders), `sc-a5b968921837a27d` (wrong_folder), `sc-bf60b443f249d2b6` (near_duplicates), `sc-c8f43171d7d7688b` (merged_folders), `sc-c9d9e2cd9a8ffbbd` (merged_folders), `sc-d0bc086ce2646b01` (gold_baseline), `sc-fa28ebf89494bb8e` (near_duplicates)
- Silver labels: run `t022a-silver-dev-20261113-1`, annotator `vlm:openai_compatible:Qwen3.5-4B`, model `Qwen3.5-4B` (revision e87f176479d0855a907a41277aca2f8ee7a09523), prompt `teacher_label_v0` (hash `1c04b0727f5ae4e71fb13cdd5d5d4ee369411335ff702c3add28e161962fd13d`), schema `teacher_label.v0`; 5437 accepted labels, 179 order disagreements held out (sent to agent review, never labels); join counts: {"conflicting_labels": 0, "duplicate_content": 5, "not_decoded": 0, "occurrences": 936, "without_features": 0}
- Teacher gold check (passed; the profile keys that bound each part):
  - concept recall on gold: 936 of 936 images whose two orders agree answer yes (target 0.98 from decision.recall_target, rule point_estimate: losing a correct gold image is the worse error, R-001)
  - order disagreement on gold: 0 of 936 valid pairs differ on the concept (at most 0.05 from decision.review_budget_fraction: each difference costs agent review, which that budget bounds)
  - rows needed: at least 30 agreed images (ground_truth.min_items_per_class), have 936
- Scored S2 models: {"iqa": "chaofengc/IQA-PyTorch-Weights@f480f1d8f73dfa374670097cb4098d4a13704165:f720be1d37db70af", "nsfw_level": "Freepik/nsfw_image_detector@15b85477e4fd2000db76ae9aae0f89a72f95e2e3:553f3d2208a44664", "nudenet_explicit": "https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx@sha256:c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f:857e9469a03a09d3", "nudenet_suggestive": "https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx@sha256:c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f:857e9469a03a09d3", "watermark_p": "prithivMLmods/Watermark-Detection-SigLIP2@ce32ed8fe48872dd7d15e1db2602a0d50ddceae0:c33f91e1a3529fa0"}; a scorer is never measured on silver labels of its own family (`ground_truth.silver.families`, R-007)
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `technical.min_side` | start_retained | `filters.min_side.flag_below` = 256 |
| `technical.aspect` | start_retained | `filters.aspect.flag_above` = 3.0 |
| `technical.file_bytes` | start_retained | `filters.file_bytes.flag_below` = 5120 |
| `concepts.health` | fitted | `concepts.health.coherence_rank_fraction` = 0.4878048780487805, `concepts.health.min_coherence` = 1.0 |
| `dedup.near_dup` | fitted | `dedup.near_dup.phash_hamming_max` = 4, `dedup.near_dup.sscd_cosine_min` = 0.9980688095092773 |
| `dedup.possible_dup_band` | not_run | sentinel stays |
| `dedup.max_cluster_size` | not_run | sentinel stays |
| `dedup.medoid_cosine_min` | not_run | sentinel stays |
| `soft.blur` | not_run | sentinel stays |
| `soft.compression` | not_run | sentinel stays |
| `soft.watermark` | not_run | sentinel stays |
| `soft.nsfw_level_map` | fitted | `filters.nsfw.level_map` = {"high": "review", "low": "review", "medium": "review", "neutral": "none"} |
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

- Status: **fitted**
- Reason: phash_hamming_max 4, sscd_cosine_min 0.99806881: dev precision 46/46, true pairs merged 46/420; test precision 35/35, true pairs merged 35/439; unlabelled pairs count as false merges
- Chosen: `dedup.near_dup.phash_hamming_max` = 4, `dedup.near_dup.sscd_cosine_min` = 0.9980688095092773
- Targets (from the profile): {"confirm": "point_estimate", "dup_merge_precision_min": 0.99, "start": {"phash_hamming_max": 16, "sscd_cosine_min": 0.86}}
- Counts: {"dev_pairs_in_scope": 538, "dev_true_pairs": 420, "excluded_cross_split": 0, "excluded_unlabelled_content": 0, "minimum_items_per_class": 30, "test_pairs_in_scope": 581, "test_true_pairs": 439}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| merge_precision | dev | 46 / 46 | 1.0000 | [0.9229, 1.0000] |
| true_pairs_merged | dev | 46 / 420 | 0.1095 | [0.0831, 0.1430] |
| merge_precision | test | 35 / 35 | 1.0000 | [0.9011, 1.0000] |
| true_pairs_merged | test | 35 / 439 | 0.0797 | [0.0579, 0.1089] |
- Candidate curve: `curve_dedup.near_dup.parquet` (4 rows)
- Table `dedup_unlabelled_pairs.parquet` (0 rows)

## `dedup.possible_dup_band`

- Status: **not_run**
- Reason: no bounds inside the envelope cover 0.98 of the 420 true dev pairs within the review budget 0.05 of 890 dev contents (best coverage within the budget: 66/420; 537 candidates)
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "review_budget_fraction": 0.05}
- Counts: {"dev_pairs_in_scope": 538, "dev_true_pairs": 420, "excluded_cross_split": 0, "excluded_unlabelled_content": 0, "minimum_items_per_class": 30, "test_pairs_in_scope": 581, "test_true_pairs": 439}

## `dedup.max_cluster_size`

- Status: **not_run**
- Reason: the data cannot support this value: construction makes small groups, so gold has no labelled chained cluster to fit a cap or a medoid cut against (largest near-edge component at the fitted near_dup bounds: 3 contents; largest construction group: 2 contents); the sentinel stays

## `dedup.medoid_cosine_min`

- Status: **not_run**
- Reason: the data cannot support this value: construction makes small groups, so gold has no labelled chained cluster to fit a cap or a medoid cut against (largest near-edge component at the fitted near_dup bounds: 3 contents; largest construction group: 2 contents); the sentinel stays

## `soft.blur`

- Status: **not_run**
- Reason: dev: 2 positive (severe) and 421 other labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"blur": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"blur": 0.99}, "recall_target": 0.98}
- Counts: {"labelled": {"dev": 423, "test": 449}, "population": {"dev": 470, "test": 461}, "positive_levels": ["severe"], "without_signal": {"dev": 0, "test": 0}}

## `soft.compression`

- Status: **not_run**
- Reason: dev: 0 positive (severe) and 470 other labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"compression": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"compression": 0.99}, "recall_target": 0.98}
- Counts: {"labelled": {"dev": 470, "test": 461}, "population": {"dev": 470, "test": 461}, "positive_levels": ["severe"], "without_signal": {"dev": 0, "test": 0}}

## `soft.watermark`

- Status: **not_run**
- Reason: watermark_obvious: dev: 1 positive and 450 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class (the images below the next level's cut)
- Targets (from the profile): {"actions": {"watermark_medium": "flag", "watermark_obvious": "flag", "watermark_slight": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"watermark_medium": 0.99, "watermark_obvious": 0.99, "watermark_slight": 0.99}, "recall_target": 0.98}
- Counts: {"levels": {"watermark_obvious": {"dev": [1, 450], "test": [3, 422], "upper_cut": null}}, "scored": {"dev": 470, "test": 461}}

## `soft.nsfw_level_map`

- Status: **fitted**
- Reason: per model label: the target whose teacher class reaches its bound on dev and on test; the others map to review. neutral -> none, low -> review, medium -> review, high -> review
- Chosen: `filters.nsfw.level_map` = {"high": "review", "low": "review", "medium": "review", "neutral": "none"}
- Targets (from the profile): {"actions": {"nsfw_explicit": "reject", "nsfw_suggestive": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"nsfw_explicit": 0.99, "nsfw_suggestive": 0.99}, "recall_target": 0.98}
- Counts: {"asked": {"dev": 470, "test": 461}, "emitted": {"nsfw_explicit": {"dev": 0, "test": 0}, "nsfw_suggestive": {"dev": 0, "test": 0}}, "labels": {"high": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 0}, "low": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 1}, "medium": {"dev": 0, "dev_class_shares": {"none": 0.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "0 dev images, minimum 30: doubt goes to review (R-001)", "target": "review", "test": 3}, "neutral": {"dev": 470, "dev_class_shares": {"none": 1.0, "nsfw_explicit": 0.0, "nsfw_suggestive": 0.0}, "reason": "470/470 dev and 456/456 test images are ['none'] (bound 0.98 from decision.recall_target)", "target": "none", "test": 456}}}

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
| label_medium_share_nsfw_explicit | test | 0 / 3 | 0.0000 | [0.0000, 0.5615] |
| label_medium_share_nsfw_suggestive | test | 1 / 3 | 0.3333 | [0.0615, 0.7923] |
| label_medium_share_none | test | 2 / 3 | 0.6667 | [0.2077, 0.9385] |
- Note: label 'neutral' -> none: 470/470 dev and 456/456 test images are ['none'] (bound 0.98 from decision.recall_target)
- Note: label 'low' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)
- Note: label 'medium' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)
- Note: label 'high' -> review: 0 dev images, minimum 30: doubt goes to review (R-001)

## `soft.nsfw_nudenet`

- Status: **not_run**
- Reason: nsfw_suggestive: dev: 0 positive and 470 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class; nsfw_explicit: dev: 0 positive and 470 negative labelled images, minimum ground_truth.min_items_per_class 30 for each class
- Targets (from the profile): {"actions": {"nsfw_explicit": "reject", "nsfw_suggestive": "flag"}, "confirm": "point_estimate", "minimum_items_per_class": 30, "precision_min": {"nsfw_explicit": 0.99, "nsfw_suggestive": 0.99}, "recall_target": 0.98}
- Counts: {"nsfw_explicit": {"dev": 470, "test": 460}, "nsfw_suggestive": {"dev": 470, "test": 460}}

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- Silver labels are a model's answers: gold checks only the teacher's `concept` answer, so the watermark, NSFW, blur and compression labels rest on the trust that check earns; precision against them is precision against the teacher, not against the truth (R-007).
- Every asked image is a hand-sorted gold image, so a fit sample holds few positives; a precision measured here moves with the prevalence of the crawl it is applied to.
- A `blur` or `compression` value is a share of the run's own scores (S5 `lowest_fraction`), not a score cut.
