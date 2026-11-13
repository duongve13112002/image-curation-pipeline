# Fit evidence, run t022b-clrun-fit-1

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:d08b9a8ef1846be32053adb9e9382b2de03a456787bbe23e01d9b3da20d45fac`; overlay target: `.tmp/worktrees/trun/configs/curation.dev.fitted.yaml`; bulky tables: `runs/fit/t022b-clrun-fit-1/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98, review budget 0.05
- Gold fingerprint(s): `sha256:65a7f1cd91601150f2545eaee0c05868f7535fed9c0c09f5b560f8d15aa8c1c7`; split strategy: keyword_components
- Scenarios: `sc-299e344fbd0960c1` (near_duplicates), `sc-fa28ebf89494bb8e` (near_duplicates), `sc-2049ec54fcaed028` (near_duplicates), `sc-bf60b443f249d2b6` (near_duplicates), `sc-14cae69cdbe13c6b` (near_duplicates), `sc-db595f09d76cf25d` (near_duplicates), `sc-5fecde0e63d58659` (near_duplicates), `sc-909fe5e2f141c6d9` (near_duplicates)

| Experiment | Status | Values |
|---|---|---|
| `technical.min_side` | not_run | sentinel stays |
| `technical.aspect` | not_run | sentinel stays |
| `technical.file_bytes` | not_run | sentinel stays |
| `concepts.health` | not_run | sentinel stays |
| `dedup.near_dup` | fitted | `dedup.near_dup.phash_hamming_max` = 6, `dedup.near_dup.sscd_cosine_min` = 0.9932936429977417 |
| `dedup.possible_dup_band` | not_run | sentinel stays |
| `dedup.max_cluster_size` | fitted | `dedup.max_cluster_size` = 11 |
| `dedup.medoid_cosine_min` | fitted | `dedup.medoid_cosine_min` = 0.783653199672699 |

## `technical.min_side`

- Status: **not_run**
- Reason: no gold_baseline scenario was given

## `technical.aspect`

- Status: **not_run**
- Reason: no gold_baseline scenario was given

## `technical.file_bytes`

- Status: **not_run**
- Reason: no gold_baseline scenario was given

## `concepts.health`

- Status: **not_run**
- Reason: no gold_baseline, merged_folders or wrong_folder scenario was given

## `dedup.near_dup`

- Status: **fitted**
- Reason: phash_hamming_max 6, sscd_cosine_min 0.993293643: dev precision 2106/2127, true pairs merged 2106/3977; test precision 1971/1988, true pairs merged 1971/4012; unlabelled pairs count as false merges
- Chosen: `dedup.near_dup.phash_hamming_max` = 6, `dedup.near_dup.sscd_cosine_min` = 0.9932936429977417
- Targets (from the profile): {"confirm": "point_estimate", "dup_merge_precision_min": 0.99, "start": {"phash_hamming_max": 16, "sscd_cosine_min": 0.86}}
- Counts: {"dev_pairs_in_scope": 4512, "dev_true_pairs": 3977, "excluded_cross_split": 0, "excluded_unlabelled_content": 0, "minimum_items_per_class": 30, "test_pairs_in_scope": 4709, "test_true_pairs": 4012}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| merge_precision | dev | 2106 / 2127 | 0.9901 | [0.9850, 0.9935] |
| true_pairs_merged | dev | 2106 / 3977 | 0.5295 | [0.5140, 0.5450] |
| merge_precision | test | 1971 / 1988 | 0.9914 | [0.9863, 0.9947] |
| true_pairs_merged | test | 1971 / 4012 | 0.4913 | [0.4758, 0.5067] |
- Candidate curve: `curve_dedup.near_dup.parquet` (6 rows)
- Table `dedup_unlabelled_pairs.parquet` (38 rows)

## `dedup.possible_dup_band`

- Status: **not_run**
- Reason: no bounds inside the envelope cover 0.98 of the 3977 true dev pairs within the review budget 0.05 of 1897 dev contents (best coverage within the budget: 2156/3977; 1732 candidates)
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "review_budget_fraction": 0.05}
- Counts: {"dev_pairs_in_scope": 4512, "dev_true_pairs": 3977, "excluded_cross_split": 0, "excluded_unlabelled_content": 0, "minimum_items_per_class": 30, "test_pairs_in_scope": 4709, "test_true_pairs": 4012}

## `dedup.max_cluster_size`

- Status: **fitted**
- Reason: max_cluster_size 11: legitimate groups kept whole dev 397/397, test 389/389; largest near-edge component at the fitted near_dup bounds: 7 contents
- Chosen: `dedup.max_cluster_size` = 11
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "unit": "legitimate near-duplicate group (contents sharing a near_dup_group)"}
- Counts: {"dev_group_sizes": {"10": 8, "11": 1, "2": 121, "3": 68, "4": 34, "5": 48, "6": 30, "7": 4, "8": 44, "9": 39}, "dev_groups": 397, "largest_construction_group": 8, "minimum_groups_per_split": 30, "test_group_sizes": {"10": 14, "2": 109, "3": 79, "4": 24, "5": 47, "6": 28, "7": 3, "8": 56, "9": 29}, "test_groups": 389}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| groups_kept_whole | dev | 397 / 397 | 1.0000 | [0.9904, 1.0000] |
| groups_kept_whole | test | 389 / 389 | 1.0000 | [0.9902, 1.0000] |
- Note: Gold labels legitimate groups only, so this cap is a lower bound taken from them: the tightest guard the data allows (more components become suspect), safe under R-001 only because a dissolved component keeps all its images as singletons; no labelled chained component bounds it from above.

## `dedup.medoid_cosine_min`

- Status: **fitted**
- Reason: medoid_cosine_min 0.7836532: legitimate members kept dev 1824/1824, test 1824/1824; largest near-edge component at the fitted near_dup bounds: 7 contents
- Chosen: `dedup.medoid_cosine_min` = 0.783653199672699
- Targets (from the profile): {"confirm": "point_estimate", "recall_target": 0.98, "unit": "member of a legitimate near-duplicate group (its smallest cosine to another member)"}
- Counts: {"dev_groups_with_descriptors": 397, "dev_members": 1824, "members_without_descriptor": 0, "minimum_groups_per_split": 30, "test_groups_with_descriptors": 389, "test_members": 1824}

| Metric | Split | k / n | Rate | wilson 95% interval |
|---|---|---|---|---|
| members_kept | dev | 1824 / 1824 | 1.0000 | [0.9979, 1.0000] |
| members_kept | test | 1824 / 1824 | 1.0000 | [0.9979, 1.0000] |
- Note: The cut is the smallest cosine between two members of one legitimate dev group: it keeps every member while the component's medoid is a member of its group. A component chained to strangers can have its medoid outside the group, and gold labels legitimate groups only, so no label bounds that case.

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
