# T-FITCV: cross-validated confirmation for the router fit

Kind: feature. R-IDs: R-004, R-007, R-031. Brief: `.tmp/pm-state/briefs/T-FITCV.md` (canonical checkout).

PM decision pending user review (2026-11-15): add a component-aware k-fold confirmation as a new option of the confirmation rule; `point_estimate` stays the default; the user chooses after the experiment whether the dev profile switches.

## Step 0

Source-verified (read this session): `router.py` `_fit_head` / `fit_router` / `_candidate` / `_absent` / `_keyword`; `cal_cuts.py` `precision_cut`, `recall_cut`; `result.py` `meets`; `pairs.py` `PairRow` (no group or folder field), `ImageTruth` (has `folder`, not the group); `labels_gt` rows already carry `split_group` (`ground_truth/build.py:305`) and `split.py` `components_of`/`assign_split` own the component logic; `fit.confirm` is read by `soft.py`, `dedup.py`, `health.py`, `silver.py` too (shared `CONFIRM_RULES`).

### 1. Unknowns and failure modes
- U1 What the written value is. Today head and cut come from dev only; a fold scheme confirms a *procedure*. Writing the dev value and confirming a different fit would confirm the wrong thing.
- U2 Whether rows of one (content, concept) are identical across scenarios. Merged-folder scenarios change concept ordinals, n and rank, so "once" needs a concept identity (keywords tuple), not the ordinal. Unmeasured; the experiment reports how many pairs differ.
- U3 Fold balance: 19 test folders cannot fill k folds when one component is large (G-ground-truth says one big component leaves a small side). A fold with no positives or no flagged rows cannot confirm.
- U4 `fit.confirm` is shared by four other fits; a new value there would reach code with no fold builder.
- U5 Which of dev, test and pooled are the fold universe (the diagnosis resplit was not component-aware, so 17/20 is optimistic).

### 2. Questions (ranked, with recommendation)
1. Fold universe and shipped value. Recommend pooled dev+test, k folds over `split_group`s; each fold refits head and cut on the other k-1 folds and scores the held-out fold; the shipped head and cut are refit on all pooled rows, the confirmation covers that procedure; the report states that no untouched split remains. Rejected: ship the dev value (the confirmation would not match what is written).
2. Pass rule across folds. Recommend two user-set integers/rules, no defaults: `min_confirming_folds` (diagnosis suggests k-1 of k; the user chooses) and the pooled out-of-fold point must also meet the target. A fold with n=0 counts as not confirming, never skipped.
3. Count replicated rows once? Recommend a separate key `fit.replicated_rows: every | once`, default `every` (byte-identical today). `once` keeps the first row in sorted scenario order per (head, content_id, concept keywords, keyword_index), applied before head training, cuts and confirmation; the report prints rows before/after and the pairs whose features differ. Experiment runs both; the user chooses.
4. Where the option lives. Recommend NOT a third value of the shared `fit.confirm` (statistic: point_estimate | ci_lower stays per fold). New `fit.confirm_scope: test_split | folds` with block `fit.folds {k, min_confirming_folds, seed_offset?}`; non-router fits refuse `folds` with the key path (no silent ignore). Alternative if you insist on the brief's wording: `fit.confirm: cross_validated`, same block, same refusal.
5. Dev profile switch: not made by this task; the experiment report gives both results and the user decides.

### 3. Design
- Keys (all validated in `profile/model.py`, `schema.json`, `configs/curation.example.yaml`, `CalSettings`): `fit.confirm_scope` (default `test_split`), `fit.folds.k` (int >= 2), `fit.folds.min_confirming_folds` (1..k), `fit.replicated_rows` (default `every`). `folds` block required when scope is `folds`, refused when it is set and scope is `test_split`; k above the number of groups refused with counts. Defaults leave every current output and the result digest byte-identical (new keys excluded from the settings view when default).
- Data: `ImageTruth.group` and `PairRow.group` (trailing field with no default use in tests updated; `split_of` reads `split_group`). New `fit/folds.py`: pure `build_folds(groups_with_weights, k, seed) -> dict[group, fold]`: a seeded shuffle of whole groups, greedy fill of the lightest fold by unique-content weight, so every group sits in exactly one fold; folds with zero positives are reported, not silently merged.
- Confirmation (`fit/cv.py`): per fold run today's `fit_head` + `precision_cut` / `recall_cut` on the training folds (dev role), score the held-out fold at that fold's own cut, `meets(k_f, n_f, target, confirm, ...)`; confirmed iff at least `min_confirming_folds` pass and the pooled out-of-fold counts pass. Held-out precision at the fold's own cut, never at the shipped cut. Applies to `router.present`, `router.candidate`, `router.absent`, `router.keyword_present` and the calibrator ECE (out-of-fold ECE by the same rule); the cut value comes from the full-pool refit.
- Evidence (`evidence.py`): a per-fold table (groups, unique and total rows, positives, fold cut, held-out k/n, interval, pass), the fold assignment digest, the pooled out-of-fold k/n, the replicated-rows counts, and the line "no untouched split remains".

### 4. Experiment (after build, CPU only, `data/t022b-cal`, 14 scenarios, no GPU or provider)
Run `fit --router` into a scratch run id under `.tmp/T-FITCV/` (the fitted file and evidence of the committed run are not touched): four cells = {test_split, folds k in {4, 5}} x {every, once}, same seed as `rebuild-cal-router-v1-1`, `min_confirming_folds` read both as k-1 and k. Compare: per-fold held-out precision of `router.present`, recall of `router.candidate`, which folds fail and whether they hold Pho_bo/Hu_tieu_nuoc, the shipped cuts against `rebuild-cal-router-v1-1`, and the replication/identical-feature counts. Report only; no profile edit.

### 5. Pre-mortem (three likeliest ways it confirms what it should not)
1. Leak across folds: a group split over folds (group missing or taken from folder name, which differs in merged scenarios) lets a keyword-sharing sibling train the head that scores its twin. Test: Hypothesis property: every group in exactly one fold for any weights/k/seed; a fixture with merged-name folders sharing a `split_group`; mutant: key folds by `folder`.
2. A fold with n_flagged=0 or no positives passes vacuously, or pooled counts hide a failing fold. Test: a fold with no flagged rows must not confirm (`meets` n==0 is False; add a cv-level test); mutant: skip empty folds, and `min_confirming_folds` off-by-one on a 3-of-4 fixture.
3. Confirming at the shipped cut on rows its own refit trained on (in-sample), or replicated rows inflating n so Wilson intervals look tight. Test: a planted overfit fixture where in-fold precision is 1.0 and held-out is 0.5 must fail; `once` test with 14x copies gives the same counts as one copy; mutant: evaluate held-out rows with the full-pool cut.

### 6. Configuration impact
| Value | Path (validated in) | Example profile | Override and refusal tests |
|---|---|---|---|
| confirmation scope | `fit.confirm_scope` (`profile/model.py`, `CalSettings`) | `test_split` | `folds` run; unknown value refused; soft/dedup/health/vlm fits refuse `folds` |
| folds | `fit.folds.k`, `fit.folds.min_confirming_folds` | `design_required` (user's choice, like `ece_max`) | k=3, m=2 run; k<2, m>k, k>groups refused; block missing under `folds` refused |
| replicated rows | `fit.replicated_rows` | `every` | `once` run; unknown refused |
| fold seed | reuse `ground_truth.seed` (no new key) | existing | a different seed changes the assignment |
Retained literals: `CONFIRM_SCOPES`, `REPLICATED_ROWS` tuples = protocol-bound; no thresholds typed (R-004). Tests: `tests/fit` (new `test_fit_folds.py`, `test_fit_cv.py`, router-fit cases), `tests/profile` (key-effect, configs sweep, digest pins), `test_evidence_hash_scopes`, `test_json_depth`, importers of `pairs`, `router`, `settings`; the tests write no fitted file or evidence. Docs: `docs/stages/S6-router.md`, `docs/note/N150`, `docs/implementation-notes.md`.

Progress: Step 0 written after reading 8 files; next, stop for approval.

## Steps (build, approved 2026-11-15)
- Progress 1: added `PairRow.group/concept_key`, `ImageTruth.group`, `fit/cv_settings.py`, `fit/folds.py`, `fit/replicas.py`, `fit/cv.py`; `router.py` split into `_fill_and_fit` and `_fit_router_split` (the default path is unchanged). Next: profile keys, rule and schema, run.py wiring and refusals, evidence, docs, tests.
- Progress 2: profile keys `fit.confirm_scope`, `fit.replicated_rows`, `fit.folds` (optional, rule `fit_confirm_scope`, schema regenerated), refusals in `SoftSettings`, `SilverSettings`, `run_experiments` (health/dedup/soft/vlm), `--router-only`, evidence fold table. Existing `tests/fit` 539 passed and `tests/profile` 1872 passed with the code in place; `test_fit_folds.py` 26 passed. Executor used for the folds: a `ThreadPoolExecutor(max_workers=fit.folds.k)` in `fit/cv.py`, the same one-thread-per-independent-job pattern as `run_experiments` (that pool has no profile setting; the fold pool size is the profile value k). Next: `test_fit_cv.py` (aggregation, pre-mortem, concurrency, identity), profile tests, docs, mutants.
- Progress 3: tests written (`tests/fit/test_fit_folds.py` 26, `tests/fit/test_fit_cv.py` 20, `tests/profile/test_t_fitcv_profile.py` 13), docs (`S6-router.md`, `execution.md`, `implementation-notes.md`, example comment), 11 mutants all killed, ruff and mypy clean. Next: the final confirmation run and this report.

## Build report (2026-11-15)

**Built:** `fit.confirm_scope: test_split | folds` (default `test_split`), `fit.folds {k, min_confirming_folds}` (no default; required under `folds`, refused otherwise), `fit.replicated_rows: every | once` (default `every`). New modules `fit/folds.py` (seeded, weighted whole-group folds), `fit/cv.py` (per-fold refit and held-out scoring at the fold's own cut, one worker per fold, confirmation by `min_confirming_folds` and pooled out-of-fold counts, shipped values refit on all pooled rows), `fit/replicas.py` (count a replayed pair once, with the pairs whose features differ listed), `fit/cv_settings.py`. `PairRow.group/concept_key` and `ImageTruth.group` carry the data; `router.py` gained `_fill_and_fit` and `_fit_router_split` (default path unchanged); `run.py` passes the new arguments only when they differ from the defaults; `--router-only` runs the router shard alone (needed because `fit --router` always also runs health and dedup on the same scenarios, which refuse `folds`); `evidence.py` prints the scope, the assignment digest, the per-fold table and "no untouched split remains". The soft, silver, health, dedup and VLM fits refuse `folds` with the key path.

**Default byte-identity:** `CvSettings.view()` is `{}` at the defaults (stage hash unchanged), the router digest rows omit the two new fields, `run_fit` calls `run_experiments` as before, and `fit_router` returns the same `to_json(full=True)` with or without the new arguments and fields (tests `test_a_default_run_keeps_its_stage_hash_view_and_digest_rows`, `test_the_default_scope_gives_the_result_of_the_single_split...`); the existing digest-pin, configs-sweep and key-effect suites pass unchanged (see Checks).

**Executor (AGENTS.md section 8):** `fit/cv.py` uses `ThreadPoolExecutor(max_workers=fit.folds.k)`, the same one-thread-per-independent-job pattern as `run_experiments`; that pool has no profile setting, so the pool size is the profile value `k`. `test_the_folds_run_concurrently_one_worker_per_fold` proves all k folds run at once (a barrier of k breaks otherwise).

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How the single split confirms and cuts | `fit/router.py`, `fit/cal_cuts.py`, `fit/result.py` `meets` (this worktree) | raw | the fold code reuses `_fit_head`, `precision_cut`, `_absent`, `_candidate`, `_keyword` with the other folds as `dev` and the held-out fold as `test` | source-verified |
| Where the group lives | `ground_truth/build.py:305`, `ground_truth/split.py` | raw | `labels_gt` rows carry `split_group` (a keyword component) | source-verified |
| Replay across scenarios | diagnosis in `tasks/active/T-022d-keyword-judging.md` ("Router diagnosis") | raw | 322 test false positives = 93 unique pairs; scores of one pair can differ across scenarios, so `once` reports differing pairs | experiment (read-only, other task) |
| Fold results independent of thread timing | `tests/fit/test_fit_cv.py::test_a_rerun_gives_the_same_results...` | n/a | `pool.map` keeps fold order and the folds share nothing; two runs are equal | experiment (this task) |
No external library API, model or benchmark is relied on beyond the standard library (`concurrent.futures`, `threading`) and numpy already used by the fit; grouped k-fold is a standard technique implemented here, not imported, so no `docs/note/` entry was added.

### Configuration audit
| Value or behavior | Validated path | Validation | Example/profile | Override test and refusal test | Class |
|---|---|---|---|---|---|
| confirmation scope | `fit.confirm_scope` | enum in `profile/model.py`, rule `fit_confirm_scope`, `CvSettings`, `FitSettings.confirm_scope` | optional; documented in a comment of `configs/curation.example.yaml` (a `fit.folds` block is refused under the default scope, so the example cannot carry it) | `test_non_default_values_load_and_reach_their_readers`, `test_folds_and_once_load...`; refusals `cross_validated`, soft/silver/health/dedup/VLM/`run_fit` without `--router` | configurable (default = today's rule, PM-approved) |
| number of folds | `fit.folds.k` | `integer(min=2)`, `CvSettings`, `build_folds` (at most the group count) | comment | k=4 loads; k=1, `"five"`, missing, `True`, 8 folds over 6 groups refused; Hypothesis range property | configurable, no default |
| folds that must confirm | `fit.folds.min_confirming_folds` | `integer(min=1)`, rule `<= k` | comment | 3 loads and reaches the rule across folds (`need` 2 vs 3 boundary test); 0 and 4 > 3 refused | configurable, no default |
| replicated rows | `fit.replicated_rows` | enum, `CvSettings` | comment | `once` loads and collapses 3 replays to 1 (`test_once_counts...`); `twice` refused | configurable (default `every`) |
| fold seed | `ground_truth.seed` (existing key) | existing | existing | `test_the_seed_changes_the_assignment...`; seed in the settings view | configurable (existing) |
| fold worker count | `fit.folds.k` | as above | as above | `test_the_folds_run_concurrently...` | configurable (derived) |
| router-only run | CLI `--router-only` | `run_fit` refusals | n/a | `test_the_folds_scope_refuses...router_only_skips_them`, `test_run_fit_refuses...` | configurable (CLI flag) |
Retained literals: `CONFIRM_SCOPES`, `REPLICATED_ROWS`, `SCOPE_*` (protocol-bound: the key's values), `FOLD_STREAM = "fit.folds"` (protocol-bound: stream label), `OUT_OF_FOLD`, `CONFIRMED/FAILED/NOT_FITTED`, `FOLDS_TABLE` (protocol-bound: evidence words and file name), `EXAMPLES = 10` (protocol-bound: how many differing pairs a report names, not a result). No threshold, bound or cut was typed (R-004); `fit.folds.*` carry no default.

### Mutants (11, on a scratch copy `.tmp/T-FITCV/m/src` with the tests of the worktree; all KILLED by a failing test)
M1 `>=`->`>` confirming count (`test_a_value_needs_the_confirming_count...`); M2 pooled counts ignored (`test_the_pooled_out_of_fold_counts_must_confirm_too`); M3 train and held-out swapped (`test_a_group_the_other_folds_cannot_predict...`); M4 heaviest group to the fullest fold (`test_no_split_group_is_in_the_training_part...`); M5 `k == groups` refused (`test_a_fold_that_holds_no_present_rows...`); M6 `need >= k` refused (`test_k_and_the_confirming_count_are_accepted_exactly_inside_their_ranges`); M7 replicated key ignores the role (`test_collapse_keeps_the_first_scenario...`); M8 digest always carries the new fields (`test_a_default_run_keeps_its_stage_hash...`); M9 absent not tied to a confirmed present (`test_absent_needs_a_confirmed_present...`); M10 a `fit.folds` block accepted under `test_split` (`test_a_bad_missing_or_ignored_value_is_refused_with_its_key[...fit.folds-cross0]`); M11 an empty pooled count confirms (`test_a_fold_without_counts_fails...`). Runner `.tmp/T-FITCV/mutate.py`.

### Checks (exact)
- Full set on the near-final bytes (`tests/fit tests/profile tests/cli tests/ground_truth tests/review tests/decision/test_s8_policy.py`, `-n 2`, short basetemp): `3364 passed, 6 skipped in 522.95s` (log `.tmp/T-FITCV/final_run.txt`). Small typing edits (mypy fixes, no behaviour change) came after it, so on the final bytes I reran `tests/fit tests/profile/test_t_fitcv_profile.py test_schema_export.py test_examples_and_modes.py`: `1165 passed in 112.07s`. New tests: 26 + 20 + 13 = 59 (`tests/fit/test_fit_folds.py`, `tests/fit/test_fit_cv.py`, `tests/profile/test_t_fitcv_profile.py`).
- `ruff format --check src tests/fit tests/profile`: `326 files already formatted`; `ruff check src tests`: `All checks passed!`; `mypy` on the changed source and new tests: `Success: no issues found in 36 source files`; `eol_check`: clean.
- `test_evidence_hash_scopes` and `test_json_depth` named in the brief are not files in this tree (a search of `tests/` and `src/` found no such name); the suites that guard the same areas (`tests/fit`, `tests/profile` digest pins) pass. Reported as not found, not as run.
- `not_run`: the comparison experiment on `data/t022b-cal` (next turn, by brief); GPU, provider and paid calls (none made); a real `python -m curation.fit --router --router-only` run on the store, so the evidence file of a folds run and the overlay loader with it are untested on real data; Hypothesis `explore` profile (only the derandomized `ci` profile ran); `tests/gpu_pass`, `tests/vlm`, `tests/storage` and the other directories that do not import a changed module.
- Cleanup: scratch trees removed; `.tmp/T-FITCV/` keeps `env.sh`, `mutate.py`, `final_run.txt`. No process left running.

### Handoff
- **Current status:** built and checked; ready for review and for the experiment turn. Nothing committed (the PM commits); the canonical fitted file, evidence and profile are untouched.
- **What was already done:** the design of Step 0 as approved (fold builder, fold confirmation, replicated-row option, profile keys with rule and schema, refusals, `--router-only`, evidence table, docs), 59 new tests, 11 killed mutants.
- **What the next agent must do:** run the experiment on `data/t022b-cal` (CPU only): `python -m curation.fit --router --router-only` with a scratch profile that sets `fit.confirm_scope: folds` and `fit.folds` (k in {4, 5}, `min_confirming_folds` k-1 and k) and `fit.replicated_rows` every and once, same seed as `rebuild-cal-router-v1-1`, run ids and the overlay under `.tmp/T-FITCV/`; compare per-fold held-out precision and recall, the failing folds against the Pho_bo / Hu_tieu_nuoc pair, the shipped cuts against `rebuild-cal-router-v1-1`, and `counts.replicated_rows`; a profile must stay `purpose: smoke` and the overlay a scratch file; the user decides whether the dev profile switches.
- **What must not be repeated:** do not re-derive the design or re-run the mutants; do not change `fit.calibration.ece_max`, `router.precision_target`, `decision.recall_target` or a cut to make a fit pass; do not use a long `--basetemp` (the review tests need a project root of at most 93 characters); do not mutate in place.

### Noticed, not done
- The overlay and evidence loader were not changed: a folds run writes the same `router.*` keys; whether the committed evidence of a folds run binds the profile hash with `fit.confirm_scope` in it is untested here (no run was made).
- `tests/review` and others that need a project root of at most 93 characters fail with a long `--basetemp` (path limit, not a code defect); use a short basetemp.
- I wrote several tracked source edits with short Python scripts under `.tmp/T-FITCV/` (the shell guard allowed it) instead of `Edit`; the content was reviewed by ruff, mypy and the suites, and later edits used `Edit`.
