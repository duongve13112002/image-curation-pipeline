# Fit evidence, run t-candext-voc-comb

Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71).

- Profile hash: `sha256:590668c50e705f1052e8b9ccf919a0ca110d61153fb868102c9536ea600bae34`; overlay target: `none: nothing adopted, the overlay is not written`; bulky tables: `runs/fit/t-candext-voc-comb/` (Git-ignored)
- Interval: wilson, confidence 0.95; confirmation rule `point_estimate`; recall target 0.98; false-flag budgets (fit.false_flag_budget): possible_dup_band 0.05, folder_health 0.05; S8/S9 doubt-rate budget (decision.review_budget_fraction) 0.05
- Gold fingerprint(s): none; split strategy: none
- Scenarios: none
- Embedding model of the S3 scores: `siglip2-so400m` (google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f)

| Experiment | Status | Values |
|---|---|---|
| `combine.candidate_strong` | not_run | sentinel stays |

## `combine.candidate_strong`

- Status: **not_run**
- Reason: no combined cut: router.candidate_strong is 'unconfirmed' in evidence/fit/routerv1-fit-4/fit_result.json: cut 0.445756 reaches precision 0.99 on dev (109/110) but not on test (214/379) by the `point_estimate` rule; external.candidate_strong is 'unconfirmed' in evidence/fit/t-candext-voc-ext/fit_result.json: the external cut is not confirmed: 1 of 5 folds confirm it at their own cut (needs 4); pooled held-out counts 12/14 against 0.99 by the `point_estimate` rule
- Note: router.candidate_strong_p_min keeps its sentinel (decision 256 needs both cuts)

## Limits

- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; `start_retained` means not contradicted by gold.
- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content the key does not name are excluded and counted.
- Class sizes are small: read each interval before trusting a value outside the dev machine.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.
