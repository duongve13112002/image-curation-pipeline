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
3. Config: no new key. `decision.review_budget_fraction` was already validated (`fit/settings.py:152`, override and refusal rows in `test_fit_settings.py`); the health fit now reads it, and `test_fit_health_respects_review_budget_fraction` shows a non-default value changes the outcome (0.2 gives `edge_value`, 0.05 gives `fitted`). `test_config_key_effect`, `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (`ls tests | grep`: no match).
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
