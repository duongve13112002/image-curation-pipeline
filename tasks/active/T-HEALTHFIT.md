# T-HEALTHFIT: the folder-health fit picks `min_coherence` at the domain maximum (P2)

## Brief header

- **Goal:** `fit_health` stops returning the domain maximum as a fit; the objective respects `decision.review_budget_fraction`; the intervals resample gold folders.
- **Done check:** new tests in `tests/fit/test_fit_health.py` (+ config tests) pass through `tools/agent-workflow/test_slot.py`; `python -m mypy` clean; ruff clean; the Hypothesis property "chosen setting never exceeds the review budget" passes.
- **Scope:** `src/curation/fit/health.py`, `fit/inputs.py` (only the `FolderItem` group field), `fit/settings.py` only if a key is added, the health fit docs (`docs/stages/S3-concept-scores.md` health paragraph, `docs/run-guide.md` fit section), `tests/fit/test_fit_health.py`, config tests.
- **Out of scope:** `src/curation/router/`, `fit/pairs.py`, `vlm/`, `decision/`; re-running the fit on real data (PM, after merge); editing `configs/curation.dev.fitted.yaml`.
- **Output:** report under 15 lines; details here.
- **Step budget:** Step 0 about 25 calls (used about 20); build about 45.
- **Run limit:** 40 minutes; no GPU, network, provider calls.
- **Trivial:** no.

## Research required before code (read; no external API involved)

Read in this tree: `fit/health.py`, `fit/settings.py:107-175`, `fit/inputs.py:93-146`, `concepts/health.py:66`, `router/inputs.py:262-273`, `decision/policy.py:340-343`, `configs/curation.dev.fitted.yaml:53-57`, `evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md:70-85`, `tasks/active/T-014-RCA.md` Q2, S3 health paragraph, run-guide `fit` text. No external API, library or model is involved. Every cited RCA line was verified in this tree: `health.py:9-12, 94-120` (rule, tie key `-m` at line 118), `curation.dev.fitted.yaml:53-57` (`min_coherence: 1.0`), and `settings.py:110,152` load `review_budget_fraction`, which `health.py` never reads (Grep: no reference).

## Step 0

### 1. Unknowns and failure modes

- **What "predicted review share" is.** The curve has folder counts only; the policy sends every routed cluster of an unhealthy folder to review (`policy.py:342-343`), so the true share depends on the real mixed-folder prevalence and folder sizes, which gold does not give. The dev composition is 111 mixed / 170 clean (40% mixed by construction of `merged_folders` and `wrong_folder`).
- **The curve cannot bind the clean side.** Clean share is exactly 1.0 for every clean folder at 1529 of 3468 candidate rows, and at every `min_coherence` up to 1.0 for the chosen fraction (SV, curve read-only). Gold is hand-sorted, so no gold-only fit can ever see a clean folder that is incoherent. A refusal at the edge therefore means this data can never produce `concepts.health.*`.
- **Sentinel effect on `route`.** `router/inputs.py:268-273` refuses a null `healthy`, so an unconfirmed fit stops `route` (hard stop, not a safe default). SV.
- **Interval grouping.** `FolderItem` carries no gold identity. The labels have `split_group` (keyword component or folder, `contracts/README.md:44`) but `folder_items` does not read it (Grep: only `_split_of` reads split). Whether `split_group` is present on every row the health fit sees is not yet checked (will check in step 1; a missing value is refused, not guessed).
- Changing `FolderItem` changes the shard's `health_data` hash, so a resumed health shard redoes: intended.

### 2. Questions (ranked, with proposed answers)

1. **Budget definition (blocks the objective).** Options: (A) false-flag share on clean folders, `(n_clean - clean_ok) / n_clean`; (B) share of all dev folders flagged, `(mixed_flagged + clean_false_flag) / (n_clean + n_mixed)`. **Proposed: (A), image-weighted not needed.** Reason: B prices the correct flagging of a mixed folder as review cost and is set by the 40% prevalence of the composition; on the stored curve it picks `min_coherence` 0.68 at fraction 0.2683 (flags 14 of 111 mixed, 12.6%), a gate that is nearly off, chosen by the composition and not by data. A is prevalence-free but is already bounded by `1 - recall_target` (0.02 < 0.05), so the budget is vacuous at today's profile and only the edge refusal protects. I propose A plus a refusal (item 2), and the evidence prints both (A and B) for each candidate on the curve so the user can choose. Needs the PM/user to confirm: this is a product semantic.
2. **Edge refusal.** `unconfirmed`, reason `edge_value`, when the best setting's `min_coherence` equals the domain maximum (the largest candidate), or when the clean share is 1.0 for every candidate setting at the chosen fraction (plateau: the clean constraint never bound). Value stays the sentinel. **Proposed: yes, as in the brief.** The curve (with A and B shares) is written to the evidence.
3. **What the refusal does to `route`.** `route` refuses a null `healthy`; there is no conservative value I may type (R-004). **Proposed:** document it in S3 and the run-guide (an unconfirmed health fit stops `route` until the user picks an operating point from the evidence curve or provides clean folders that are not perfectly coherent); log "PM decision pending user review". Alternative to raise to the user: a user-chosen `min_coherence` recorded in DECISIONS_INDEX with the curve as evidence (not an agent value).
4. **Interval grouping.** Group dev/test folders by `split_group` (the unit that never straddles a split side); Wilson on groups where a group counts healthy only if all its folders do. **Proposed:** a `group` field on `FolderItem` read from the labels' `split_group` (a folder with several groups gets the sorted tuple; missing value refused). If PM prefers a different unit (the gold folder through `source_occurrence_id`), say so.
5. **Tie order.** Today ties go to the larger `min_coherence` (`health.py:118`). **Proposed:** ties go to the smaller one (the more permissive gate, R-001 recall first), after the larger flagged count and higher clean share.

### What the new rule picks on the stored curve (read only, `.tmp/hf/exp.py`, `exp2.py`)

- Chosen fraction 0.4878: `min_coherence` 0.80 flags 13/111, 0.90 flags 34, 0.9677 flags 81, 1.0 flags 82; clean 170/170 at all of them.
- Rule with budget A: still picks 1.0 (flags 82), because clean false flags are 0 everywhere; the edge refusal turns it into `unconfirmed` / `edge_value`. So **on this data no value is written**; the curve goes to the evidence.
- Rule with budget B (0.05 of 281 folders, at most 14 flagged): picks 0.68 at fraction 0.2683, flagging 14/111 (30 tied rows); I do not propose it (question 1).
- The finding the PM should read: gold alone cannot fit this gate. A fitted value needs data whose clean folders are not perfectly coherent (a real crawl with agent labels, T-014 style) or a user-chosen operating point.

### 3. Plan and finish line

1. `FolderItem.group` + `folder_items` read `split_group` (refuse missing). Test: `test_fit_health_intervals_group_scenario_copies_of_one_folder`, input refusal test.
2. `health.py`: candidate rows carry both shares; budget constraint A from `settings.review_budget_fraction`; tie key smaller `min_coherence`; edge/plateau refusal; grouped metric intervals; the reason names the refusal. Tests: `test_fit_health_refuses_min_coherence_at_domain_maximum`, `test_fit_health_plateau_all_clean_perfect_is_not_a_fit`, `test_fit_health_respects_review_budget_fraction` (override: a smaller `recall_target`/larger budget case), Hypothesis property (budget never exceeded for any ranks), existing tests updated.
3. Config: no new key (review budget already validated in `fit/settings.py:152`); add the override test and refusal test for `decision.review_budget_fraction` as the health fit reads it in `test_config_key_effect` (check the file exists in this tree).
4. Docs: S3 health paragraph, run-guide fit text, evidence writer note if the curve columns change (check the writer's column list); one-line `docs/implementation-notes.md` entry.
5. Checks: test_slot pytest on `tests/fit/test_fit_health.py`, the configs sweep, `report_pin.py` suites, every test importing a changed module; 3-10 mutants on a scratch copy; `python -m mypy`; ruff check and format.

Finish line = the Done check above. No code before PM approval.

### Configuration impact (complete; PM answers 1-5 of Step 0 approved)

- `decision.review_budget_fraction`: schema `fit/settings.py:152` (number in [0,1], missing refused), profile `configs/curation.example.yaml:623` (0.05); now read by the health fit as the bound of the clean false-flag share (budget A). Override test (`test_fit_health_respects_review_budget_fraction`) and refusal test (`test_fit_settings.py` already refuses -0.1; add the health fit's missing-key refusal through `FitSettings.from_values`).
- `decision.recall_target`, `ground_truth.intervals.{method,confidence}`, `fit.confirm`, `fit.min_folders_per_class`: unchanged, already read (the intervals now use the group count as the sample size).
- New keys: none. New literals: the edge and plateau tests are structural (largest candidate; all clean shares equal 1 of 1), derived from the candidate set: `protocol-bound`. Reason codes `edge_value` and `review_budget` are wire constants (`protocol-bound`). Union of split groups is structure, not a number.
- New data field `FolderItem.groups` (from the labels' `split_group`; missing refused). It changes the health shard's data hash on purpose.

## Steps

PM answers 1-5 approved (PM decisions pending user review).

1. `FolderItem.groups` (`health.py`), `folder_items` reads `split_group` per image row and refuses a missing one (`inputs.py`). Tests: `test_a_labelled_image_without_a_split_group_is_refused_by_the_health_inputs`, `test_a_folder_without_a_split_group_is_refused`; helper `fit_label(split_group=)`.
2. `health.py`: budget A in the selection (`within_review_budget`), curve columns `dev_clean_false_flag_share` (A) and `dev_flagged_share_all_folders` (B), tie key (flagged, clean share, boundary, fraction, min_coherence), refusal `edge_value` (largest candidate or plateau) and `review_budget`, intervals on split-group components (union over the groups of a folder), `target` and `counts` carry the budget and the group counts.
   - Found while testing: with the smaller-fraction tie-break alone, a degenerate fraction (largest candidate 0.6 at fraction 0.05) won ties against an interior setting of equal detection and clean share. The key now puts "interior over boundary" before the fraction, so the fit refuses only when every best setting is a boundary one.
3. Config: no new key. `decision.review_budget_fraction` was already validated (`fit/settings.py:152`, override and refusal rows in `test_fit_settings.py`); the health fit now reads it, and `test_fit_health_respects_review_budget_fraction` shows a non-default value changes the outcome (0.2 gives `edge_value`, 0.05 gives `fitted`). CORRECTED in fix round 1: `tests/profile/test_config_key_effect.py` exists (my `ls tests | grep` searched only the top level); `test_evidence_hash_scopes` and `test_json_depth` match no file under `tests/` (`find tests -name`).
4. Docs: S3 "Folder health" (fit rule, refusals, effect on `route`), run-guide subsection "`fit` and folder health", `docs/implementation-notes.md` T-HEALTHFIT.
5. Pins: `tests/fit/test_noise_other_pins.py` health curve, `fit_evidence.md` and `fit_result.json` hashes updated on purpose (new curve columns, new `target` and `counts` keys, `health_world` now has 2 stray clean folders); the five other pinned files are unchanged.

## Checks (actual)

- `test_slot.py -- python -m pytest tests/fit -q -n 2`: 737 passed (final run; 22 in `test_fit_health.py`, which include the Hypothesis property `test_for_any_ranks_the_chosen_setting_never_exceeds_the_review_budget`, derandomized `ci` profile, 60 examples).
- `python -m mypy` (no path): `Success: no issues found in 504 source files`. `ruff check src tests`: `All checks passed!`. `ruff format --check src tests`: `573 files already formatted`.
- Configs sweep: `configs/` files untouched, so the sweep (`tests/profile`, `test_s9_settings`, ...) was not re-run: `not_run`, no config change. Digest pins: `test_noise_other_pins`, `test_report_pin` (in `tests/fit`) pass.
- Mutants (scratch copy of `src`, `tests`, `pyproject.toml` under `.tmp/hf/mut`, runner `.tmp/hf/mutate.py`), 10 on changed lines: 8 killed; 2 survive and are equivalent: (3) `f, m` to `f, -m` in the tie key: every share candidate is a folder's own share, so two settings of one fraction with equal flagged and clean counts cannot exist (the folder at the lower candidate is flagged or unhealthy at the higher one); (4) dropping `or plateau` from the final refusal test: at a plateau fraction the best setting is always the largest candidate (`on_edge`), so the two tests coincide there; `plateau` still acts in the tie key.
  - A first mutant run showed all survivors because `pythonpath = ["src"]` in `pyproject.toml` loads the real `src`; the runner now uses a scratch root with its own `pyproject.toml` and passes the baseline (50 tests) before mutating.

## Research evidence

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Why 1.0 and which lines | `health.py` (base `ee3020e`), `configs/curation.dev.fitted.yaml:53-57`, RCA Q2 | raw | clean share is 1.0 for all clean folders, objective at the domain maximum, ties to the larger value | source-verified, experiment (stored curve, read only) |
| `route` on a null `healthy` | `router/inputs.py:262-273` | raw | refused | source-verified |
| `split_group` in the answer key | `contracts/README.md:44`, `fit/folds.py:56-66`, `embedding_eval/compare.py` | raw | a keyword component of gold folders; refused when missing in the folds code | source-verified |
| Wilson interval on k of n | `fit/intervals.py:30-49` | raw | needs 0 <= k <= n; n = 0 gives (0, 1) | source-verified |
| External API | none | n/a | no external API, model or network is involved | n/a |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Review budget bound on the clean false-flag share | `decision.review_budget_fraction` | `fit/settings.py:152`: number in [0, 1], missing refused | `configs/curation.example.yaml:623` (0.05) | override: `test_fit_health_respects_review_budget_fraction` (0.2 vs 0.05), `test_fit_settings.py` OVERRIDES row (0.0); refusal: BAD row (-0.1) and a new missing-key row for `decision.review_budget_fraction` in `test_fit_settings.py` (53 passed) | configurable |
| Clean recall target | `decision.recall_target` | `settings.py:149` (0, 1] | example profile | `test_fit_health_respects_review_budget_fraction` (0.7), existing OVERRIDES and BAD rows | configurable |
| Interval method, confidence, confirm rule | `ground_truth.intervals.*`, `fit.confirm` | `settings.py` | example profile | `test_ci_lower_rule_...` (0.9 recall, groups as sample size), `test_fit_health_intervals_group_...`, existing rows | configurable |
| Folder minimum per class | `fit.min_folders_per_class` | `settings.py:160` | example profile | `test_the_folder_minimum_comes_from_the_profile`, existing rows | configurable |
| Edge and plateau tests | none (derived from the candidate set) | structural: largest candidate, all clean healthy | n/a | `test_fit_health_refuses_min_coherence_at_domain_maximum`, `test_fit_health_plateau_all_clean_perfect_is_not_a_fit` | protocol-bound |
| Reason codes `edge_value`, `review_budget` | none | wire constants | docs S3, run guide | the same tests, `test_no_setting_within_the_review_budget_is_unconfirmed_with_the_curve` | protocol-bound |
| `split_group` per image | answer key column | refused when missing (`inputs.py`, `health.py`) | `fit_label(split_group=)` | refusal tests above; grouping test with a union | artifact-bound |
| Effective k `round(k * groups / n)` | none | arithmetic | n/a | `test_fit_health_intervals_group_scenario_copies_of_one_folder` | protocol-bound (interval arithmetic) |

No operational value is hard-coded; no new key was added, so no example-profile edit.

## Handoff

- **Current status:** built and checked; not committed (workers never commit). Files: `src/curation/fit/{health,inputs}.py`, `tests/fit/{test_fit_health,test_fit_inputs,test_noise_other_pins,fit_helpers}.py`, `docs/{implementation-notes.md,run-guide.md,stages/S3-concept-scores.md}`, this file.
- **What was already done:** the fit no longer returns a boundary value; with the stored curve's data the new rule gives `unconfirmed` / `edge_value` (all clean folders perfect, plateau), so the sentinel would be kept. The existing `min_coherence: 1.0` in `configs/curation.dev.fitted.yaml` is untouched (PM's business).
- **What the next agent must do:** PM re-runs `fit` on real data after the merge (the real run needs `split_group` in the answer keys, else `FitInputError`; resumed health shards redo because `FolderItem` changed) and asks the user for an operating point from the curve; `route` stays refused on a null `healthy` until then. Pre-existing runs' `fit_result.json` are not read by the new code.
- **What must not be repeated:** do not hand-type `min_coherence`; do not use budget B as the bound (set by the composition's 40% mixed share); do not read `.secrets/`; do not edit this task's pins without checking the five unchanged files.
- **Noticed, not done:** the pin test name says "prechange bytes" but now pins the new bytes of the health files only; `tests/fit/test_fit_health.py` world helper `folders` changed default (`strays=2`) and the shared `health_world` in `test_fit_run.py`/`test_fit_cv.py` use it (both pass).
- **not_run:** configs sweep (no config change); a real-data fit (PM); GPU, models, network (none involved).

## Review (Opus)

Step 0 (read-only reviewer): unknowns were whether the interior tie step can mis-select, and whether the budget reaches confirmation; plan: read the diff, run the delta tests once, 3 mutants, 1 probe. Range `ee3020e..924bdd8`, read only apart from this section.

**Checks:** import origin `.tmp/worktrees/thealth/src/curation/__init__.py`. `test_slot.py -- python -m pytest -q tests/fit/test_fit_health.py tests/fit/test_fit_inputs.py tests/fit/test_fit_settings.py tests/fit/test_noise_other_pins.py`: `105 passed in 1.45s`. Mutants (scratch copy `.tmp/hrv/mut`, baseline `50 passed`): M1 drop the interior step from the tie key: KILLED; M2 `_effective` returns `k, n` (no grouping): KILLED; M3 budget test `<= budget + EPS` to `< budget - EPS`: KILLED. The mutant script ran twice on the same bytes (the first output cut the baseline line). Not rerun: ruff, mypy, the configs sweep, the pin suites (builder ran them).

**Findings**

1. **P2 `src/curation/fit/health.py:281`: the test split does not check the review budget.** Confirmation checks only `recall_target` on the test clean share. Budget A binds only on dev, so a setting `fitted` on dev can send more clean test folders to review than `decision.review_budget_fraction` allows. The sibling fit already checks the budget on test (`fit/dedup.py:411-414`: `and t_share <= settings.review_budget_fraction + EPS`). Repro (`.tmp/hrv/probe_test_budget.py`, deleted after the run): `recall_target 0.5`, `review_budget_fraction 0.05`, dev `folders("dev",10,4,strays=1)`, test 10 clean of which 3 have two images ranked 19, plus 4 mixed. Observed: `fitted`, `coherence_rank_fraction 0.1`, `min_coherence 0.8`, test clean 7/10 (false-flag share 0.30). Expected: `unconfirmed`, because the held-out share is 0.30 against a budget of 0.05. The defect is reachable with a validated non-default profile (any `recall_target < 1 - review_budget_fraction`). At the example defaults (0.98 / 0.05) it has no effect. Minimal fix: add `and (n[TEST][0] - t_clean_ok) / n[TEST][0] <= budget + EPS` to `confirmed`, name the budget in the reason, add a test like the probe, and add one clause to the S3 paragraph and the module docstring.
2. **P3 `health.py:276`: the reason text is wrong when the setting is on the edge but not on a plateau.** It says "the clean-recall target did not bind". In `test_fit_health_refuses_min_coherence_at_domain_maximum`, 8 of 10 clean folders are healthy at `min_coherence` 1.0, so the target did bind (along the fraction axis). The refusal itself is the semantics the PM approved (answer 2), so only the text is wrong. Fix: say "the value is the largest candidate of its fraction" without claiming the target did not bind.
3. **P3 `health.py:126`: `round(k * g / n)` can report a perfect rate when it is not.** For example, 169/170 clean on 20 groups becomes 20/20, so the interval describes a perfect rate. Rounding is conservative under `ci_lower` (Wilson(20,20) has lower bound 0.84), but the reported bounds can hide a failure. Possible fix: floor the success count, or report the unrounded effective n.
4. **P3 task file Step 3 / handoff: `test_config_key_effect` does exist**, at `tests/profile/test_config_key_effect.py`; the builder searched only the top level of `tests`. There is no gap: `decision.review_budget_fraction` is already owned by `FIT` (`profile/reads.py:272`). I did not check `test_evidence_hash_scopes` or `test_json_depth` beyond the same `find` (no match).

**Verified sound**
- **Interior step:** it sits after `(flagged, clean share)`, so it only reorders exact ties. It can turn an edge refusal into a fit only when an interior setting of equal detection and clean share exists, and it can never turn a fit into a refusal. Within one fraction it has no effect: candidates are folder shares, so the builder's equivalence argument for mutants 3 and 4 holds. M1 shows a test depends on it.
- **Refusals:** `edge_value` requires the largest candidate or a plateau, and the plateau check equals "every clean folder healthy at the top candidate". `review_budget` applies only when a target-meeting, detecting setting exists and every such setting is over the budget. Empty curves (no fractions) give `not_run`, and `n_clean >= 1` is guaranteed by `fit.min_folders_per_class >= 1` (`settings.py:160`).
- **Groups:** `inputs.py:121-128` refuses an empty or missing `split_group`, and that path is reachable. A folder with several groups gets the sorted set, which `_components` unions. The `_components` empty-groups refusal is defensive: `folder_items` never builds an empty tuple.
- **Pins:** only `curve_concepts.health.parquet`, `fit_evidence.md` and `fit_result.json` changed. The five other hashes are byte-identical, which is justified by the new curve columns and the new `target`/`counts` keys.
- **Docs:** the S3 paragraph, the run-guide subsection and the implementation notes match the code, including the confirmation rule as written; finding 1 changes it.

**Verdict:** FAIL (one proven P2: finding 1). Scratch `.tmp/hrv/` removed after this section.

## Fix round 1

**Root cause and bug class (S31).** The fit chose under two constraints on dev (clean recall and the review budget) and confirmed only one of them on test: a constraint that selects but is not re-checked on the held-out split. Reachable with any validated profile where `1 - recall_target` exceeds `decision.review_budget_fraction`. I added the budget as a second term of `confirmed` (point estimate, like `dedup.py:411-414`).

**Sweep: every confirmation step in `src/curation/fit/` against its dev constraints (fix only health; the rest is Noticed).**

| Confirmation step | Dev constraints | Test checks | Result |
|---|---|---|---|
| `health.py` (this task) | clean recall, review budget | recall only | **defect, fixed** |
| `dedup.py:411-414` near-dup | recall, review budget | both | sound |
| `dedup.py:247` merge precision | precision (`dup_merge_precision_min`) | the same | sound (read) |
| `dedup.py:588, 708, 771` | one target each | the same target | sound (read at the `meets` line; the dev selection of 708 and 771 was not read in full) |
| `technical.py:110`, `cal_cuts.py:85, 176`, `soft.py:157, 604` | one target (recall or precision) | the same | sound (read) |
| `soft_sources.py:432`, `cv.py:275, 368`, `router.py:138`, `calibration.py:334` (ECE rules) | not read beyond the grep line | the same rule name | not checked in detail: `not_run`, no defect claimed |

Noticed, not done: the two last rows above (grep-level only); no other step with a second dev constraint was found in the lines read.

**Changes.**
1. `health.py`: `confirmed` now needs `recall_ok and budget_ok and t_flagged > 0` with `budget_ok = (n_test_clean - t_clean_ok) / n_test_clean <= budget + EPS`; the reason prints the test false-flag share against the budget. Module docstring, S3 paragraph and implementation notes state the rule.
2. `health.py`: the `edge_value` reason lists the case that fired ("largest candidate of its fraction" and/or "every candidate ... keeps every clean dev folder healthy, so the clean-recall target never bound there"); the false claim in the non-plateau case is gone.
3. `health.py` `_effective`: the rounded count is clamped into `[1, g - 1]` when `0 < k < n` (one group with a partial rate: 0), so 169/170 on 20 groups is 19/20 and 1/170 stays 1/20. I chose a clamp over a plain floor because a floor would turn a rare success (1 of 170) into 0 of 20, the mirror error. Documented in the docstring and implementation notes.
4. This file: statement corrected in Step 3. `decision.review_budget_fraction` is covered in `tests/profile/test_config_key_effect.py` through `test_every_leaf_of_the_profile_has_an_owner_stage` and the per-stage hash checks: `profile/reads.py:272` gives it the owners `S8, S9, FIT`, so changing it changes the `fit` stage hash input. It passes.

**Tests added** (`tests/fit/test_fit_health.py`): `test_the_test_split_confirms_the_review_budget_too` (the reviewer's probe: `recall_target 0.5`, budget 0.05, dev strays=1, test 3 of 10 clean folders with two images ranked 19; must be `unconfirmed` with the share and budget in the reason; with budget 0.3 the same data is `fitted`), `test_the_edge_reason_names_the_case_that_fired`, `test_a_rate_that_is_not_perfect_never_becomes_perfect_on_the_groups`; the Hypothesis property now also asserts the test clean false-flag share of any fitted value is within the budget.

**Checks.** `test_slot.py -- pytest tests/fit tests/profile/test_config_key_effect.py -q -n 2`: 765 passed (the fit dir holds every test importing `fit/health.py`: `test_fit_health`, `test_fit_run`, `test_fit_cv`, `test_noise_other_pins`; the pins are unchanged, their world has no budget-binding test split). `python -m mypy`: `Success: no issues found in 504 source files`. `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `573 files already formatted`. Mutants on the fixed lines (scratch root, baseline 53 passed), 4 of 4 killed: `budget_ok = True`; `budget_ok = t_false_flag < budget - EPS`; clamp removed (`if 0 < k < n` to `if False`); `if plateau` to `if True` (message case).

**Handoff.** Current status: fix round 1 built and checked, not committed. Already done: P2 fixed with a regression test from the probe; P3 2, 3 and 4 done. Next agent: re-review the delta (`health.py` confirmation and `_effective`), then the PM runs the real fit after the merge. Must not be repeated: do not drop the budget term from the test confirmation, and do not search only the top level of `tests/` for a test name.

## Re-review 1 (Opus)

This re-review covers only the delta `924bdd8..7b35c22` (read only apart from this section).

**Checks.** `test_slot.py -- python -m pytest -q tests/fit/test_fit_health.py`: `25 passed in 0.52s`. Two mutants on a scratch copy (`.tmp/hrv/mut`, baseline 25 passed, deleted afterwards), both killed:
- R1 drops `budget_ok` from the confirmation condition: KILLED.
- R2 makes the clamp floor-only, `ke = max(0, min(ke, g - 1))`, so a rare success can round to 0: KILLED.

**Delta verified**
- **P2 (fixed), `health.py:293-296`:** test confirmation now needs `recall_ok and budget_ok and t_flagged > 0`. `budget_ok` is the point-estimate test clean false-flag share, at most `budget + EPS`, the same as `dedup.py`. `n[TEST][0] >= 1` is guaranteed by the folder minimum (at least 1), so there is no division by zero. The reason names the share and the budget. `test_the_test_split_confirms_the_review_budget_too` reproduces my probe as `unconfirmed`, and passes as `fitted` with a budget of 0.3. The Hypothesis property also asserts the test share for fitted results.
- **P3 2 (fixed):** the message names only the case that fired (edge, plateau, or both joined by "and"). "never bound" appears only for the plateau case, which `test_the_edge_reason_names_the_case_that_fired` checks.
- **P3 3 (fixed), `_effective`:** for `0 < k < n` the effective count stays in `[1, g-1]`, and one group with a partial rate gives 0 of 1. A perfect or empty rate is left unchanged. The tests cover 169/170 on 20 groups, 1/170, 170/170, 0/170, 1/2 on 1 group and 0/0, plus the metric interval.
- **Docs:** the S3 paragraph, the module docstring and the implementation notes describe the budget check on the test split and the clamp, and they match the code.

**Findings:** none at P0-P3.

**Verdict:** PASS.
