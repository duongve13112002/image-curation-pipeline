# N150 How the fit mode chooses and confirms a value

- **Source:** this repository (`src/curation/fit/`, `docs/stages/S3-concept-scores.md`, `docs/stages/S4-dedup.md`, `docs/stages/G-ground-truth.md` read by the implementer); no external source
- **Class:** source-verified (repository code and docs); assumption for the design choices marked below (PM decisions pending user review)
- **Verified by:** T-022a piece 1 implementer, tests in `tests/fit/test_fit_{technical,health,dedup,run}.py`
- **Checked:** 2026-11-12
- **Used in:** `src/curation/fit/`, `tasks/active/T-022-fit-mode.md`

## Rules

- **Dev fits, test confirms.** A value is fitted on `dev` rows and confirmed on `test` by `fit.confirm`: `point_estimate` (the share reaches the target) or `ci_lower` (the lower interval bound does). A value the test split does not confirm is `unconfirmed` and not written.
- **Targets are profile values:** `decision.recall_target` (kept share), `fit.false_flag_budget.{possible_dup_band, folder_health, silver}` (each fit's review load, T-FFBUDGET; `silver` is the silver teacher's order-disagreement budget, T-SILVERKEY, decision 313; `decision.review_budget_fraction` is the S8/S9 doubt rate only, decision 298), `fit.dup_merge_precision_min` (0.99, the S4 doc's value; design choice). `EPS = 1e-9` guards float rounding only: `1 - 0.9 = 0.09999999999999998`, and `50 *` that is `4.999999999999999`, which must still allow five images.
- **Technical cuts** (`min_side`, `aspect`, `file_bytes`): cap = the (allowed + 1)-th image on dev, `value = min(start, cap)` (`flag_below`) or `max(start, cap)` (`flag_above`); `start` is the loosest value the profile allows. When `cap >= start` gold does not contradict `start`: status `start_retained`, wording "not contradicted by gold", never "fitted". Aspect is folded to `max(a, 1/a)` (`features.aspect` is width / height).
- **Folder health:** the unit is a folder of one scenario; truth is `mixed_folder`. S3's own test `rank <= fraction * n_concepts` is reused so a fitted value reproduces. The chosen setting flags the most mixed folders while the clean healthy share stays at the recall target; settings that flag no mixed folder are never adopted. Below `fit.min_folders_per_class` the fit is `not_run` with the counts.
- **Dedup:** true pairs come from `near_dup_group`; pairs across split sides or with an unlabelled content are excluded and counted; every other audit pair that is not a true pair is a false merge. Near search keeps the most merged true pairs with precision at least `fit.dup_merge_precision_min`, ties to the tighter bounds. The band is the loosest pair of bounds inside `start` that meets the recall target within the review budget (contents in non-near pairs over dev contents), ties to the fewest contents to review.
- **Not fitted here:** `dedup.max_cluster_size` and `dedup.medoid_cosine_min`: construction makes small groups, so gold has no labelled chained cluster to fit a cap or a medoid cut against (the reason in `fit/dedup.py`); they stay sentinels, reported `not_run` with the component sizes seen.
- **One build:** every fit reads scenarios of one ground-truth build only (one `gold_fingerprint`; the scenario rows' `config_hash` is not compared since T-FUP-C: it hashes the whole `ground_truth` block, so editing one scenario's block and rebuilding only it would refuse siblings whose splits agree), and a content is on one split side across all of them (`inputs.py` `one_build`, `content_splits`: another seed or split setting that moves a content is refused there); otherwise one image would be counted on `dev` and on `test`.

## Limits

- Real S0/S1, S3 and S4 tables were not read in this task (no stage ran); the readers are exercised through labelled doubles and the refusal paths that name the missing stage.
- Source id equals scenario id (`ground_truth/tables.py` docstring), so labels join on `(scenario_id, relative_path)`; a profile that names sources differently breaks the join, and a kept gold image with no `files` row is refused naming the occurrence (never skipped).
