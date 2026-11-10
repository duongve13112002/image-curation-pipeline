# G Ground truth

**Purpose.** Measure and fit the pipeline on labels it did not produce (R-007). Tables: [contracts](../../contracts/README.md#tables) (`labels_gt`, `ground_truth_scenarios`); profile block `ground_truth`.

**Source.** The user supplies a small labelled subset, `dataset/real_dataset/<concept folder>/` (Git-ignored): many folders, each already classified by the user, in total under about 1,000 images. These labels are **gold**. A folder may carry several keywords (decisions 79, 81); the gold label of every image is the **full keyword list of its folder**, because the user sorted the images by hand and every image shows all of that folder's keywords (decision 81). Gold says nothing about keywords of other folders that an image might also show. Agents read the folders as they are; they never edit them.

## Vocabulary

For a gold folder F: `K(F)` its keywords (S3 loading rules; compared after NFC and case folding), `I(F)` its images. Every answer-key row separates three tag sets, so a key never claims more than gold knows:

| Column | Meaning |
| --- | --- |
| `expected_tags[]` | tags the pipeline should produce when it keeps the image (recall target) |
| `known_present_tags[]` | tags gold supports; an extra tag from this set is correct |
| `unknown_tags[]` | tags gold cannot judge (keywords of the receiving folder an image was moved into); an extra tag here is reported as an unverified addition, neither right nor wrong |

`expected_outcome` is set only when gold supports one exactly (otherwise null); `forbidden_outcomes[]` lists outcomes gold rules out. `label_certainty`: `gold_exact` (untouched gold image in its own folder), `gold_partial` (the image is gold but its new place is not), `construction_only` (true only by construction, for example a copy). Tag precision beyond `known_present_tags` cannot be measured from gold at all; it comes only from silver (agent-review verdicts, tier `silver`).

## Scenario builder

Scenarios are **seeded** (`ground_truth.seed`; the seed of one scenario instance is derived from the base seed, the scenario name and the instance index, recorded in `ground_truth_scenarios.seed`), so the same profile and gold listing reproduce byte-identical files and keys. The builder uses only gold structure (folder layout, `info.txt` text, file bytes and their SHA-256); it never runs a model and never reads model output, so no key row can come from the pipeline's own family (independence, R-007). Scenarios are written under `data_root/<ground_truth.output.root>/<scenario_id>/` as real copies (never links) or, when `output.materialise` is `manifests`, as key and file list only. Nothing under `dataset/` changes. Selection of folders is by seed and by structure (keyword-set relations from the `info.txt` files), never by keyword text rules (S36, R-032); keyword-to-folder indexes are hash maps, never all pairs.

Evaluation rule common to all scenarios: rows the pipeline marks with a hard technical reason (`files.status` not `ok`) are reported separately and not scored against the concept key (the builder does not decode images).

| Scenario | Inputs and construction | Known from gold / not known | Key columns that differ | Feeds |
| --- | --- | --- | --- | --- |
| `gold_baseline` (always built; the untouched set) | every gold folder and its `info.txt`, copied as is; SHA-256 equal files get one `dup_group` | every image shows all of `K(F)` | `expected_outcome=keep` where `dup_group` is null; `expected_tags=K(F)`; `known_present_tags=K(F)`; `gold_exact`; the 438 `*.ideogram.json` side files: `expected_outcome=non_image` | A6, S6 calibrator and S8 thresholds, tag recall per keyword |
| `merged_folders` | pick `folders_per_merge` folders of the same split side, move all images of B into A (A keeps its `info.txt`; B disappears) | B images show `K(B)`; whether they show `K(A)` is unknown unless `K(A) ∩ K(B)` is non-empty | B images: `known_present_tags=K(B)`, `unknown_tags=K(A)∖K(B)`, `gold_partial`; `forbidden_outcomes=[reject,no_match]` only when `K(A) ∩ K(B)` is non-empty, else none; folder-level column `mixed_folder=true` | folder health (S3 separation of merged from clean folders), S6 and S8 fit, A6 |
| `wrong_folder` | move `images_moved_fraction` of images from folders B into other folders A of the same split side; B stays and keeps its remaining images | as above, plus B still exists as a candidate concept | `expected_tags=K(B)` (retag recall), `known_present_tags=K(B)`, `unknown_tags=K(A)∖K(B)`, `source_occurrence_id`; `forbidden_outcomes` as in `merged_folders` | A6 and S6/S8 threshold fit (candidate concepts, retag recall `RETAGGED`, the no-silent-reject check) |
| `split_folder` | split one folder F into `parts` folders by seeded assignment; each part keeps F's `info.txt` | each image still shows `K(F)` | `expected_outcome=keep`, `expected_tags=K(F)`, `gold_exact` | A6 and S6/S8 threshold fit on parts of one concept; A1, A4, A5 (S3 scores on small parts); `same` relation reporting, one tag per keyword |
| `near_duplicates` | for `copies_fraction` of the images add `copies_per_image` transformed copies (each configured transform in turn) in the same or another folder of the same side; copies get new unique names | a copy carries the original's label by construction | copy: `label_certainty=construction_only`, `source_occurrence_id` = original, `near_dup_group` = the original's group (`dup_group` stays for equal bytes only); non-representative members expected `duplicate` (the representative is the pipeline's choice, so the check is "exactly one non-`duplicate` per `near_dup_group`") | A7 (duplicate precision and recall), A6, label-invariance pairs for A10 |
| `no_text_file` | remove `info.txt` from `folders_fraction` of the folders in the copy | the concept falls back to the folder name as one keyword (R-013) | `expected_tags=[folder name]`, `known_present_tags=K(F)`; the metric is that the images are kept, not agreement with gold keywords | A6 (folder-name fallback path); S3 fallback check |
| `csv_mapping` | write one mapping CSV (folder, keywords joined with `input.folder_mode.keyword_separator`, description) for `folders_fraction` of the folders, with no `info.txt` for them (`write_text_files=false`) | identical keywords and descriptions as `gold_baseline` | same key as the baseline | A6 on the CSV path (no new fit); equivalence test: decisions equal those of `gold_baseline` for the same images |
| `free_style_mix` | all images of the selected folders in one flat root with unique seeded names, no folder names, no concept files | only integrity and duplicates are known | `expected_tags=[]`; `expected_outcome` as in the baseline for non-concept outcomes | A6 on the free-style path (general filters only); A7 (duplicates across a flat set); S5 flag checks |
| `composite_receives_single` | composite folder C (two or more keywords) and a single-keyword folder S with `K(S) ⊆ C`'s keywords (structural selection): move `images_moved_fraction` of S's images into C | each moved image shows `K(S)`; whether it shows the other keywords of C is unknown (decision 81 states all-keywords only for images the user placed in C) | `expected_tags=K(S)`, `known_present_tags=K(S)`, `unknown_tags=K(C)∖K(S)`, `forbidden_outcomes=[reject,no_match]` (the intersection is non-empty by construction) | partial band, A16, S6 `keyword_present_p_min` |
| `composite_split_by_keyword` | composite folder C with keywords k1..kn split into n folders, each `info.txt` line 1 = one keyword and the description copied verbatim; every image goes to exactly one folder by seeded assignment | every image shows all of `K(C)` (gold) | `expected_tags=[the folder's keyword]` (the folder is the only evidence the pipeline has), `known_present_tags=K(C)`, `gold_exact`, `expected_outcome=keep` | keyword-level S6 and S7 evidence, one tag per keyword, A16 recall |
| `shared_keyword_folders` | no construction: the gold folders whose keyword sets share a keyword (NFC, case folded), found through a keyword index | every image shows its folder's keywords | baseline key; extra column check: distinct tags in the manifest equal distinct keyword texts | A6 and A1 (S3 concept scores with shared keywords); one tag per shared keyword across folders (decision 81) |

If the gold set holds no structure for an instance (no single-keyword folder inside a composite's keywords, for example), the instance is skipped and listed in the scenario report; that is not a failure. Scenario files keep the original extension and bytes except where a transform is the point.

## Split (PM proposal pending the user's review)

`ground_truth.split.strategy` has two validated options: `keyword_components` (default) puts folders that share a keyword into one connected component (union-find over a keyword index, never all pairs) and assigns whole components to `dev` or `test` by a seeded shuffle that approximates `split.dev_fraction` by image count; `per_folder` assigns each folder alone, so a keyword may sit on both sides. Every scenario operation combines only folders of the same side, and a copy inherits the side of its original. Thresholds are fitted on `dev` and confirmed on `test`; every reported number states its `split_strategy` (a column of `labels_gt`). The report lists component sizes and the image share per side; one large component leaves a small side, in which case the user chooses `per_folder` and the report says the numbers can leak shared-keyword evidence.

## Use, metrics and intervals

| Step | Content |
| --- | --- |
| 1. Build | A build mode (its command name is set by the code part of T-003) writes scenarios, `labels_gt` and `ground_truth_scenarios` on the dev machine; resumable per scenario instance (stage hash: gold fingerprint, profile block, seed) |
| 2. Run | The pipeline runs on every scenario (decision 61); results are compared with `labels_gt` |
| 3. Silver labels | For signals the subset does not label (watermark, text, NSFW, blur, image type, extra tags), a teacher labels images: first the test model (decision 55), with swapped answer order; accepted only if its labels meet the target against gold per class, otherwise a configured cloud model after the user supplies a key and a call budget. Agreement goes to silver; disagreement goes to agent review. From the scenarios, experiment A10 needs only: gold rows as the concept reference, `source_occurrence_id` pairs (original and copy) for label invariance, and the `split` column |
| 4. Measure | Per scenario and per outcome, with confidence intervals (`ground_truth.intervals`); the interval is reported, never only the point value; a class with fewer than `min_items_per_class` items is reported without a threshold fit |
| 5. Avoid circularity | A model never scores labels it produced; a teacher counts only after its labels are measured against gold; agent reviewers never judge items whose key rows they wrote |
| 6. AI-generated labels | Only from generation metadata or images generated here by a known generator; never "looks synthetic" |
| 7. Later rounds | Agent-review verdicts become silver labels; those the user confirms become gold |

**Metrics (R-001 to R-007).** Recall retained (no gold image rejected where `forbidden_outcomes` says so), auto-keep precision, review rate, removal precision, duplicate precision and recall, tag recall (share of `expected_tags` produced on kept images, per keyword for multi-keyword folders), unverified additions (tags from `unknown_tags`), retag recall in `wrong_folder` and `composite_receives_single`, and the equivalence rate of `csv_mapping` against the baseline. Thresholds are chosen for the smallest review rate with recall retained at or above `decision.recall_target`. The interval of a rate is computed with the method in the profile (`wilson`, the default, or `normal`: about 1.96 x sqrt(p(1 - p) / n)); a small set gives wide intervals, so results are ranges, and thresholds fitted here are confirmed on a larger sample before a production run.

**Experiments fed.** A6 (middle-band share, all scenarios, per scenario); S6 and S8 thresholds (`gold_baseline`, `merged_folders`, `wrong_folder`, `split_folder`, fitted on `dev`); A10 (what it needs is stated in step 3); A16 (`composite_receives_single`, `composite_split_by_keyword`: recall of gold keywords at the precision target on gold, specificity only on silver).

## Configuration (`ground_truth` block, validated at load; example profile)

This table is the one owner of the per-key tests (the test plan and the implementation notes link here). Each override test sets a non-default value and checks the built output changes accordingly; each refusal test checks a clear error before any file is written.

| Key | Validation | Override test | Refusal test |
| --- | --- | --- | --- |
| `gold_source.root`, `layout`, `exclude` | an existing directory under the project root after resolving links, read only; `layout` is `folder`; `exclude` is a list of folder names | `test_gt_gold_root_override`, `test_gt_exclude_skips_folder` | `test_gt_gold_root_outside_project_refused`, `test_gt_layout_unknown_refused` |
| `output.root` | a relative path below `data_root`; containment after resolving links | `test_gt_output_root_override` | `test_gt_output_root_outside_data_root_refused` |
| `output.materialise` | `copies` or `manifests` | `test_gt_materialise_manifests_writes_no_images` | `test_gt_materialise_unknown_refused`, `test_gt_pilot_requires_copies` |
| `seed` | integer, 0 or more | `test_gt_seed_override_changes_output` (same seed byte-identical) | `test_gt_seed_missing_refused`, `test_gt_seed_negative_refused` |
| `scenarios.<name>` | `name` is one of the table above; unknown name refused; `enabled` boolean; `instances` integer, 1 or more | `test_gt_instances_override`, `test_gt_scenario_disabled` | `test_gt_scenario_unknown_name_refused`, `test_gt_instances_zero_refused` |
| `*_fraction` values | number in (0, 1]; `images_moved_fraction` and `copies_fraction` of 0 refused | `test_gt_fraction_override` | `test_gt_fraction_zero_refused`, `test_gt_fraction_above_one_refused` |
| `csv_mapping.write_text_files` | boolean | `test_gt_csv_write_text_files_true` | `test_gt_csv_write_text_files_not_bool_refused` |
| `folders_per_merge`, `parts`, `copies_per_image` | integer, 2 or more for the first two, 1 or more for the last | `test_gt_merge_parts_copies_override` | `test_gt_merge_parts_below_two_refused`, `test_gt_copies_per_image_zero_refused` |
| `near_duplicates.transforms[]` | each has `op` in `resize`, `reencode`, `crop` and its parameters (`scale` in (0, 1), `format` and `quality`, `keep_fraction` in (0, 1)); the image library is chosen by the code task | `test_gt_transform_params_override` | `test_gt_transform_op_unknown_refused`, `test_gt_transform_scale_out_of_range_refused` |
| `split.strategy`, `split.dev_fraction` | `keyword_components` or `per_folder`; `dev_fraction` in (0, 1) | `test_gt_split_per_folder_override`, `test_gt_dev_fraction_override` | `test_gt_split_strategy_unknown_refused`, `test_gt_dev_fraction_out_of_range_refused` |
| `min_items_per_class` | integer, 1 or more, or the sentinel `design_required` (refused by modes that fit) | `test_gt_min_items_override` | `test_gt_min_items_zero_refused`, `test_gt_min_items_sentinel_refused_by_fit` |
| `intervals.method`, `intervals.confidence` | `wilson` or `normal`; confidence in (0, 1) | `test_gt_interval_normal_override`, `test_gt_confidence_override` | `test_gt_interval_method_unknown_refused`, `test_gt_confidence_out_of_range_refused` |

## Pilot input (T-014, decision 86)

The T-014 pilot never reads the gold folders as its input; they stay read only. It runs on a simulated crawl: a shuffled copy of the gold set built by the scenarios under `data_root/<ground_truth.output.root>/`, with the answer key beside it. The pilot input is the union of these scenarios: `merged_folders` and `wrong_folder` (mixed and merged folders, injected wrong images), `split_folder`, `near_duplicates` (duplicates and transformed copies, the augmentation), and `free_style_mix` for the flat case, each enabled in the profile with its own seed. Because the pipeline reads files, `output.materialise` must be `copies` for the pilot; `manifests` is refused for a pilot run. The pilot reports against the same `labels_gt` rows as any scenario run.

## Labelling instructions for agent reviewers

You judge a review batch (contact sheet of numbered thumbnails plus a Parquet of candidates; [execution](../execution.md#agent-review-hand-off-decision-72)). You do not see scenario names, answer keys or other reviewers' verdicts.
1. **Look at the image first.** For every candidate keyword with its description, decide whether it is clearly visible to a person looking at the image. Folder names, file names and flags are context, not evidence.
2. **Verdicts** (vocabulary of [contracts](../../contracts/README.md#enums)): `keep` with `tags` copied verbatim from the candidate keywords that are visible (all, or a subset; never a keyword that is not in the list, never translated); `reject` only when none of the candidates is visible, or the queue reason is a flag whose condition you can see (for example an obvious watermark) and the image is unusable; `unsure` when you cannot tell; `refused` when your provider declines the image.
3. **When unsure, say `unsure`.** Losing a correct image is worse than keeping a wrong one (R-001); never guess to finish a batch.
4. **A keyword shown only partly or as a very small detail** is not visible to a person: leave it out of `tags` (the user's rule); another visible keyword still gives `keep`.
5. **One line `reason` in English**, naming what you saw (for example "no candidate subject visible"); keywords stay verbatim.
6. Never judge an item whose answer key you wrote.

**Limits.** A subset under about 1,000 images cannot fit every threshold tightly; rare outcomes need targeted scenarios; gold has positives only for keywords, so keyword precision rests on silver; label quality depends on how the "visible to the eye" rule is worded, so the user reviews the labelling instructions first.
