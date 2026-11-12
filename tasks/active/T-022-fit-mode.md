# T-022: `fit` mode for the T-014 pilot

## Task brief

- **Task name:** T-022 of [tasks/IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md), scoped by decision 135: the `fit` mode of [docs/execution.md](../../docs/execution.md) and the experiments that fit the `fit_from_*` values the T-014 pilot reads, each with a committed evidence report (data, metric, confidence interval, chosen value; decision 71). R-IDs: R-001, R-004, R-006, R-007, R-031, R-032, R-034.
- **Scope, in two pieces:**
  - **T-022a (now):** the `fit` framework (fit runs, evidence reports, a dev-only fitted overlay with `purpose: smoke`); the silver-label step of [G](../../docs/stages/G-ground-truth.md) step 3 (teacher first the dev VLM with swapped answer order, accepted only after its gold check; disagreements to agent review); fits of the filter cut points that have a model (`min_side`, `aspect`, `file_bytes`, `blur`, `compression`, `watermark`, `nsfw.level_map`), the S3 folder health values, and the S4 near-duplicate values (A7: `near_duplicates` scenario plus an agent audit sample).
  - **T-022b (after the S6 and S7 pieces of T-012 merge):** the router calibrator and band limits (S6), the VLM calibration per answer mode for the dev backend and `vlm.keyword_verification` (S7, A2 to A5 on the dev split).
- **Responsible role:** dev (Claude Code workers through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`) per piece.
- **Reasoning effort and reason:** `high`: statistics with confidence intervals on a small gold set, circularity rules (R-007), dev-GPU runs.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** piece 1 built and verified on labelled doubles (see the Completion report and Handoff); waiting for the PM's review.
- **What was already done:** the ground-truth scenario builder with dev/test split (T-003b); S0 to S4 (T-006 to T-011); the S7 client (T-012a to T-012c); the concept tree (T-010, in review); S5 to S8 in progress (T-012).
- **Expected output:** `curate fit` (or the module entry point the plan names) that runs each experiment on the dev split, confirms on the test split, writes the evidence report under `runs/` and proposes the profile change; dev-only fitted values in a separate overlay, never in the production example profile; CPU tests with tiny synthetic tables; dev-GPU runs only through the `gpu-live-run` procedure with the VRAM check before and after.
- **Constraints and security cautions:** fitted values from the dev machine serve dev runs only (`purpose: smoke`, decisions 55 and 61); a value whose data cannot support a fit stays a sentinel and its stage reports `not_run`, never a typed value; a model never scores labels it produced and an agent never judges items whose key rows it wrote (R-007); paid calls only to the Anthropic model of decision 88, at most 800 for this task (decision 139), counted in the run record, with the expected count reported to the PM before any call; never touch `.secrets/`.
- **What must not be repeated:** a typed threshold; a fit scored on the same split it was fitted on; changing the T-012 or T-010 files.
- **Ignored evidence paths:** None.

## Piece 1 progress (written for context safety; read this first after a compaction)

PM answers to Step 0 (each "PM decision pending user review"): 1. `ground_truth.min_items_per_class: 30` and `fit.min_folders_per_class: 8` in `configs/curation.dev.fitted.yaml` only, main example keeps `design_required`; the why (Wilson widths) is in that file's comments and in N149 (design choice, not a measurement); 2. technical cut `min(start, cap)`, wording "not contradicted by gold" when `cap >= start`, folded aspect; 3. `fit.dup_merge_precision_min` (S4 doc's 0.99 cited in the comment), band = loosest inside `start`, unlabelled pairs counted false and reported; 4. `fitted: {origin, evidence, keys}` + cross rule + load-time refusal test, name the hand-copy limit in the implementation note; 5. `possible_dup_band` is exactly `{phash_hamming_max, sscd_cosine_min}`, T-012 piece 1 merges first, PM resolves `model.py`, no S5 logic; 6. source id: `ground_truth/tables.py` docstring says the pilot profile names the input source after the scenario id, so source id = scenario id, label join on `(scenario_id, relative_path)`.

Done so far (files): profile (`model.py` blocks `fit`, `fitted`, `possible_dup_band` object; `rules.py` `possible_dup_band_bounds`, `fitted_origin`; `reads.py` owners; `configs/curation.example.yaml` `fit:` block; `configs/curation.dev.fitted.yaml`; regenerated `contracts/schemas/profile.v0.schema.json`; `tests/profile/profile_helpers.py` + `test_reserved_words.py` adapted); package `src/curation/fit/` (errors, intervals, settings, result, technical, health, dedup, inputs, evidence, overlay, run, `__main__`, `__init__`); tests written: `tests/fit/{conftest,fit_helpers,test_fit_intervals,test_fit_settings,test_fit_technical,test_fit_health,test_fit_dedup}.py`; all run, see the Completion report.
Update 3: every remaining step of Update 2 is done (pyproject, ruff, mypy, tests, 10 mutants, N149 to N151, audit); the results are in the Completion report below.
Findings to report: `runs/` is Git-ignored (`.gitignore`), so the evidence reports under `fit.report_root: runs/fit` need `git add -f` or another root; the `fit` mode needs a profile with `storage.*` and `runtime.retry_limit` set (design_required in all examples), the user's local profile provides them.

## Piece 1 (T-022a-1) Step 0, 2026-11-12 (all PM answers below are "PM decision pending user review")

Scope of piece 1: the `fit` framework and the fits that need no silver labels (`filters.min_side/aspect/file_bytes`, `concepts.health`, `dedup.near_dup`, `dedup.possible_dup_band`). R-IDs R-001, R-004, R-007, R-031, R-032. The silver flow and `blur/compression/watermark/nsfw` are piece 2.

### 1. Unknowns and failure modes

- **Gold is clean, so technical fits only cap.** Gold holds no too-small or extreme images; a recall-only fit gives the most aggressive cut that still keeps recall, never a cut that is "right". See Q2.
- **`features.aspect` is `width / height`, not `max/min`** (`src/curation/decode/features.py:282`); a naive `flag_above` fit would miss tall images. The fit must fold it to `max(a, 1/a)`.
- **Health is a folder-level fact, and folders are few.** Gold has 43 folders (about 21 per split side); `mixed_folder` is the only truth (image-level truth is `unknown_tags`, R-007). Mixed folders per side are about 2-6 (2 instances of `merged_folders`, 2 of `wrong_folder`), so the health fit will likely be `not_run` with counts. See Q1.
- **S4 is global.** All scenarios in one `data_root` share one corpus; gold bytes copied into several scenarios are one node. Positives must be mapped through `content_id` (labels `occurrence_id.source_id` = scenario id, `build.py:286`, joined to S0 `files`), never through paths of one scenario.
- **Unlabelled pairs are not negatives.** Gold folders may hold real near-duplicates that no key row names; counting them as false merges understates precision (conservative, R-001 safe) and the count must be reported.
- **Dev/test leakage:** a copy inherits the side of its original; pairs and folders must be assigned by the label's `split`, never re-split. The cut may not sit on one dev image (overfit): candidates are the observed values, the choice is confirmed on `test`.
- **Stale inputs:** `read_audit` already raises `DedupStale`; the other stage readers must refuse a missing or mismatching stage output with the stage name (PM answer 4).
- **Float round trip:** a fitted cosine or ratio written to YAML must reload to the same number and stay inside the `dedup.near_dup.start` envelope (existing rule `dedup_envelope`).
- **Windows path length (259):** tests use short ids under `.tmp/b/`.
- **Hooks/CI:** `tests/profile/test_config_key_effect.py` fails on any profile key without an owner stage in `reads.py`; every new key needs a read rule, a key-effect row and both example profiles.

### 2. Questions (ranked; each with my proposal)

1. **Minimum items.** `ground_truth.min_items_per_class` is the sentinel `design_required` in both examples and `require_min_items_for_fit` refuses it. Folder-level health cannot reach 30 per class (43 folders). *Proposal:* set `ground_truth.min_items_per_class: 30` in `curation.dev.fitted.yaml` (scout derivation, a lead: Wald half-width near p = 0.98 is about 0.05 at n = 30; I re-derive it in N149) for image-level fits, and add `fit.min_folders_per_class` (example value 8, you may change it) for the health fit; below it `not_run` with the counts. Side effect: the key is in the `ground_truth` stage hash, so a scenario rebuild under the fitted profile gets a new hash (fit itself finds scenarios by id and is unaffected).
2. **Technical cut semantics.** *Proposal:* `chosen = min(start, cap)` where `cap` is the most aggressive cut on `dev` whose flagged share of kept gold images (`status ok`, `expected_outcome keep`, `gold_exact`) is at most `1 - decision.recall_target`; the target is read from the profile; the confirmation passes when the `test` point estimate meets the same bound, with the Wilson interval shown (`fit.confirm: point_estimate | ci_lower`, example `point_estimate`; a lower-bound rule would never pass at a few hundred items). If `cap >= start`, the value is `start` and the report says "not contradicted by gold", not "fitted". If the confirmation fails the sentinel stays (`not_run: unconfirmed`).
3. **Duplicate targets.** S4 doc names a merge precision of 0.99 [A] that is not in any profile. *Proposal:* new key `fit.dup_merge_precision_min: 0.99` (a design value, PM to confirm). `near_dup`: loosest pair of bounds inside `start` whose dev merge precision (positives = `near_dup_group` pairs, unlabelled pairs counted as false) meets it, confirmed on `test`. `possible_dup_band`: loosest bounds inside `start` such that near plus band cover at least `decision.recall_target` of positive pairs and the possible-pair count stays within `decision.review_budget_fraction` of the nodes. The borderline unlabelled pairs are exported as a Parquet audit sample for the agent audit (A7); piece 1 does not call agents.
4. **Production refusal.** `purpose` today is only an enum. *Proposal:* new top-level block `fitted: {origin, evidence: [paths], keys: [dotted paths]}` written by `fit`; cross rule: `fitted.origin: dev` requires `purpose: smoke`, every listed key is non-sentinel and every evidence path exists below the project root. A production profile that extends `curation.dev.fitted.yaml` inherits the block and is refused at load by every mode; `fit` also refuses to write into a profile with `purpose: production`. Limit: values copied by hand without the block are not detectable (their evidence report is the only trace). Test: `tests/profile` loads such a profile and checks the refusal and the exact message.
5. **`possible_dup_band` schema.** It is `Opaque` in `model.py:522` and T-012 piece 1 owns its use in S5. *Proposal:* I replace it with `obj(phash_hamming_max, sscd_cosine_min)` (sentinel `fit_from_audit` allowed as a whole) plus a rule that the band is looser than `near_dup` and inside `start`; one hunk in `model.py`, `rules.py`, `reads.py` and both examples. If T-012 piece 1 already changed the same hunk, you resolve the merge; tell me the merge order if you want me to rebase my side.

Also pending from your side: confirm that the pilot runs use `source id = scenario id` (labels join on it; assumption until the T-014 run guide says so).

### 3. Plan (steps; finish line)

1. **Profile (tests/profile):** blocks `fit` (`dup_merge_precision_min`, `min_folders_per_class`, `confirm`) and `fitted`; `possible_dup_band` object; rules; `reads.py` owners (stage `FIT`); both example profiles; key-effect, override and refusal tests.
2. **`src/curation/fit/`:** `intervals.py` (Wilson default, `normal` as the profile allows; z from the standard library `NormalDist`), `inputs.py` (committed S0, S1, S3, S4 tables per scenario through the existing readers; a refusal naming the missing stage), `technical.py`, `health.py`, `dedup.py`, `evidence.py` (report `runs/fit/<run_id>/<value>.md` plus a Parquet table of the candidate curve and a JSON summary; metric, n per split, interval, chosen value, split strategy, scenario ids, gold fingerprint), `overlay.py` (writes `configs/curation.dev.fitted.yaml`), `run.py` and `__main__.py` (`python -m curation.fit --profile --project-root --run-id`, mode `fit`, one resumable shard per value, state written last, stage hash = scenario ids, label fingerprint, upstream stage hashes, `fit` block). No model, GPU, network or paid call.
3. **Not fitted, reported `not_run` with the reason:** `dedup.max_cluster_size` and `dedup.medoid_cosine_min` (construction makes copy groups of at most `copies_per_image + 1`, so no chaining component exists to fit against; the report lists the observed largest component and leaves the sentinels); any value below the minimum counts.
4. **Tests `tests/fit/test_fit_*.py`** (tiny synthetic tables, labelled doubles): Wilson closed forms at k = 0 and k = n and a Hypothesis property (interval inside [0, 1], contains the point estimate, shrinks with n); each fit on a synthetic world with a known optimum; dev/test confirmation pass and fail; below-minimum leaves the sentinel; missing stage output refused by name; overlay round trip and envelope; resume skips a finished shard; production refusal. Mutation probes on about 3-10 changed lines (scratch copy).
5. **Checks once after the last edit, through `test_slot.py`:** `tests/fit`, `tests/profile`, `tests/ground_truth` and `tests/dedup` if their modules change; `ruff check` and `ruff format --check`; then the Configuration audit and the handoff.

**Finish line:** `python -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest tests/fit tests/profile -n 2 -q --basetemp .tmp/b/t022` passes; the synthetic fit writes a report whose interval equals the closed form; the production-refusal test passes; the sentinel-retention test passes; ruff clean.

`not_run` by design: any stage run on the dev GPU and any fit on the real gold (the PM runs S0-S4 on the scenarios first); the confirmation of fitted values on a larger sample (G doc limits).

### Research required before code

| # | Question | Status |
|---|---|---|
| R1 | Wilson score interval and `normal` formulas; closed forms at k = 0 and k = n; `statistics.NormalDist.inv_cdf` in the installed Python | planned: derive and test in code; the primary paper is not re-read (no network), so the note N149 is class `assumption` for the citation and `experiment` for the closed-form test |
| R2 | `features.aspect` orientation | answered, source-verified: width / height, `decode/features.py:282` |
| R3 | label to stage-table join (`occurrence_id.source_id` = scenario id; `files.source_id`, `relative_path`, `content_id`) | answered, source-verified: `ground_truth/build.py:286`, `decode/tables.py:20` |
| R4 | S3 own rank is 1-based among all concepts; health is recomputable for any fraction from `concept_scores.own_rank` | answered, source-verified: `concepts/health.py`, `concepts/tables.py:114`; concept ordinal to folder through the `concepts` table (read raw in step 2) |
| R5 | S4 audit columns, centered cosine, `via`, envelope, staleness | answered, source-verified: `dedup/audit.py`, `docs/stages/S4-dedup.md` |
| R6 | profile machinery: `extends` merge, cross rules, read owners, key-effect test | answered, source-verified: `profile/load.py`, `rules.py:304-325`, `reads.py:205,212`; `yamlio.py` writer to be checked in step 1 |
| R7 | split inheritance of copies, `keyword_components` | documented (G doc, "Split"); source read in step 2 (`ground_truth/split.py`) |
| R8 | scenario sizes in the real gold run (copy counts per split, mixed folders per split) | planned: counted from `labels_gt` on the dev machine by the PM run; synthetic here |

### Configuration impact

Affected values and sources (all validated at load, in both example profiles, one override and one refusal test each):

- `fit.dup_merge_precision_min` (0.99, design value, Q3), `fit.min_folders_per_class` (Q1), `fit.confirm` (`point_estimate | ci_lower`, Q2); new block, owner stage `FIT`.
- `fitted.{origin, evidence, keys}` (Q4); cross rules; owner `CORE`.
- `dedup.possible_dup_band.{phash_hamming_max, sscd_cosine_min}` (Q5), bounds inside `dedup.near_dup.start`.
- `ground_truth.min_items_per_class` (number in `curation.dev.fitted.yaml`, sentinel kept in `curation.example.yaml`), `ground_truth.intervals.*`, `ground_truth.split.*`, `decision.recall_target`, `decision.review_budget_fraction`: read, not changed.
- Fitted outputs: `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below`, `concepts.health.{coherence_rank_fraction, min_coherence}`, `dedup.near_dup.{phash_hamming_max, sscd_cosine_min}`, `dedup.possible_dup_band`; written only to `configs/curation.dev.fitted.yaml` (`extends: curation.dev.example.yaml`, `purpose: smoke`).
- Paths: report dir `runs/fit/<run_id>/` and fit state under `data_root` (containment validated like `ground_truth.output.root`); worker count for reading tables from `runtime.*`; no model, device, endpoint, timeout or credential is touched.
- Literals to classify at handoff: Wilson `z` (computed from `intervals.confidence`, not typed), report file names (protocol-bound), candidate grids (derived from observed data, not typed).

## Completion report (piece 1, 2026-11-12)

- **Work completed:** the `fit` mode (`python -m curation.fit --profile --project-root --run-id --overlay --scenario ...`): interval layer (Wilson default, normal on request), validated settings, technical fits (`filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below`), folder-health fit (`concepts.health.{coherence_rank_fraction, min_coherence}`), `dedup.near_dup` and `dedup.possible_dup_band` fits, evidence report (markdown, JSON, Parquet curves and audit samples) under `fit.report_root/<run_id>/`, resumable shards (one per experiment, state last), and the dev-fitted overlay `configs/curation.dev.fitted.yaml` with the `fitted` provenance block. Profile: `fit` block, `fitted` block, `possible_dup_band` object, cross rules `possible_dup_band_bounds` and `fitted_origin`, read owners, regenerated JSON schema. `dedup.max_cluster_size` and `dedup.medoid_cosine_min` stay sentinels: `not_run` with the component sizes (they need silver labels).
- **Result and evidence:** `tests/fit`: 206 passed (CPU, labelled doubles, no stage ran). `tests/profile`: first full run 1180 passed, 2 skipped, 2 failed (`test_every_read_rule_matches_some_key_of_the_profile`: the `fitted.**` row had no key in the variant; `test_every_block_has_an_override_and_a_refusal_row`: no rows for `fit`/`fitted`). Fixed in `test_config_key_effect.py` (the variant carries a `fitted` block with a real evidence file) and `test_validation.py` (4 override and 4 refusal rows for `fit`; `fitted` is excluded like `pvc`, covered by `tests/fit/test_fit_profile.py`). Rerun of those two files' affected tests: 25 passed. The full `tests/profile` suite was not rerun after the fix (27 minutes). `ruff check`, `ruff format --check` and `mypy` (164 files) are clean. Mutants: 10 on changed lines, scratch copy `.tmp/t022/mut` (deleted): 8 killed at once; M4 (S3 rank `<` for `<=`) and M9 (review budget equality) survived, I added `test_a_rank_on_the_boundary_counts_as_inside_like_s3` and `test_the_review_budget_boundary_is_inclusive`, then both were killed (M9 rerun as `share >= budget`, since `>= budget + EPS` differs only inside the float tolerance, an equivalent mutant).
- **Important changes and reasons:** `possible_dup_band` changed from an opaque list to an object, so `tests/profile/profile_helpers.py` and `test_reserved_words.py` changed (it was listed as opaque data). `pyproject.toml`: isort first-party names, `tests/fit` in `mypy_path` and `files`. Decisions (all "PM decision pending user review"): min items 30 and min folders 8 only in the dev-fitted file (a design choice from Wilson widths, N149); technical cut `min(start, cap)`; precision 0.99 from the S4 doc; `fitted` block with a load-time refusal; band object; source id = scenario id.
- **Problems, risks and remaining work:**
  - **Hand-copy limit:** the production refusal works through the `fitted` block; a value copied by hand into a production profile has no block and the loader cannot tell (test `test_a_production_profile_without_the_block_loads_which_is_the_documented_hand_copy_limit`). Review must compare production numbers with their evidence reports.
  - `runs/` is Git-ignored, so evidence under `fit.report_root: runs/fit` needs `git add -f` or another root.
  - The `fit` mode needs a run profile with `storage.*` and `runtime.retry_limit` set (`design_required` in the examples).
  - A rerun that no longer adopts a value drops it from the overlay (the generated region is rewritten whole).
  - Pairs across split sides and pairs with an unlabelled content are excluded and counted; other unlabelled pairs count as false merges (conservative, R-001).
  - `ground_truth.min_items_per_class` is in the `ground_truth` stage hash: a scenario rebuilt under the fitted profile gets a new hash.
  - The real S0/S1, S3 and S4 table readers ran only against refusal paths and doubles; the first real run is the PM's (`not_run` below).
  - Merge: `model.py` overlaps T-012 piece 1 (`possible_dup_band`); the PM resolves it.
  - Notes: N149 to N151 (`docs/note/`); implementation-note text for `docs/implementation-notes.md` is the "Important changes" and "hand-copy" lines above, added at acceptance (docs once).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| R1 Wilson and normal intervals, closed forms | Wilson 1927 (not re-read, no network); `statistics.NormalDist` of the project `.venv` Python 3.12.10; `tests/fit/test_fit_intervals.py` | derived and tested | k=0 gives [0, z²/(n+z²)], k=n gives [n/(n+z²), 1]; bounds solve the score equation; widths 29/30 0.161, 14/15 0.286 (N149) | experiment; citation assumption |
| R2 `features.aspect` orientation | `src/curation/decode/features.py:282` | raw | width / height, so the fit folds it | source-verified |
| R3 label to stage-table join | `ground_truth/build.py:286`, `ground_truth/tables.py` docstring, `decode/tables.py:20` | raw | source id = scenario id; join on `(scenario_id, relative_path)`; test `test_files_are_indexed_by_source_and_path` | source-verified |
| R4 S3 own rank and health test | `concepts/health.py`, `concepts/tables.py:114` | raw | 1-based rank among all concepts, `rank <= fraction * n_concepts`; reused in `fit/health.py` | source-verified |
| R5 S4 audit columns, envelope, staleness | `dedup/audit.py`, `docs/stages/S4-dedup.md` | raw | audit rows carry both signals; `DedupStale` on a stale audit; precision 0.99 is the doc's figure | source-verified |
| R6 profile machinery | `profile/load.py`, `rules.py`, `reads.py`, `yamlio.py` | raw | `extends` merge, cross rules, owner stages; the two profile tests that broke were found by the old suite | source-verified, experiment |
| R7 split inheritance | `docs/stages/G-ground-truth.md` "Split", `ground_truth/split.py` | raw | a copy inherits its original's side; the fit never re-splits and refuses a group or content on both sides | source-verified |
| R8 real gold sizes | not available here | not read | counts come from the PM's run; synthetic here | assumption (`not_run`) |

### Configuration audit

Literal classes: C configurable, P protocol-bound, A artifact-bound, S safety-bound, T test-only. Settings validation: `src/curation/fit/settings.py` (second check from a plain mapping) and `profile/model.py`; override and refusal tests in `tests/fit/test_fit_settings.py` (parametrized `OVERRIDES`, `BAD`, missing and sentinel tests), profile ones in `tests/fit/test_fit_profile.py` and `tests/profile/test_validation.py` (rows for `fit.*`).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Recall target of every fit and its confirmation | `decision.recall_target` | number in (0, 1] | both examples (0.98) | `test_a_non_default_value_reaches_the_settings` (0.75), `test_the_recall_target_comes_from_the_profile`; refusal `test_an_out_of_range_value_is_refused_with_its_key` (0, 1.2) | C |
| Review budget of the band | `decision.review_budget_fraction` | number in [0, 1] | both examples (0.05) | override 0.0 in `test_fit_settings`, `test_the_review_budget_and_recall_target_come_from_the_profile`; refusal -0.1 | C |
| Interval method and confidence | `ground_truth.intervals.{method, confidence}` | `wilson`/`normal`; (0, 1) | both examples | `test_a_non_default_value_reaches_the_settings` (normal, 0.8); refusal "bayes", 1.0; closed forms in `test_fit_intervals` | C (z computed, never typed) |
| Class-size minimum (images) | `ground_truth.min_items_per_class` | integer ≥ 1, sentinel refused by `fit` | main example `design_required`; `curation.dev.fitted.yaml` 30 | override 17; refusal 0, true, sentinel (`test_a_sentinel_is_refused_and_names_it`), `test_the_fit_mode_refuses_the_design_sentinels_it_reads`; `test_the_minimum_comes_from_the_profile` | C |
| Class-size minimum (folders) | `fit.min_folders_per_class` | integer ≥ 1 | main example `design_required`; dev-fitted 8 | override 9 and profile row; refusal 0, sentinel; `test_the_folder_minimum_comes_from_the_profile` | C |
| Duplicate merge precision | `fit.dup_merge_precision_min` | number in (0, 1] | both examples (0.99, S4 doc) | override 0.97/0.95; refusal 0, 1.5; `test_the_precision_target_comes_from_the_profile` | C |
| Confirmation rule | `fit.confirm` | `point_estimate` or `ci_lower` | both examples | override `ci_lower`; refusal "always"; `test_ci_lower_rule_needs_the_interval_not_the_point` | C (the two names are P) |
| Report root | `fit.report_root` | relative, below the root | both examples (`runs/fit`) | override `runs/other`; refusal absolute, `..`, `C:/x`; `test_the_report_directory_stays_below_the_project_root` | C |
| Start bound of each technical cut | `filters.{min_side,aspect,file_bytes}.{enabled, start}` | number > 0 / bool | both examples | `test_filter_start_and_enabled_reach_the_settings`, `test_start_values_come_from_the_profile`, `test_a_disabled_filter_is_not_run`; refusal 0, "yes" | C |
| Near-duplicate search envelope | `dedup.near_dup.start.{phash_hamming_max, sscd_cosine_min}` | integer ≥ 0 / [-1, 1] | both examples | override 10 / 0.7, `test_the_start_envelope_from_the_profile_bounds_the_search`; refusal -1, 1.5 | C |
| Band bounds | `dedup.possible_dup_band.{phash_hamming_max, sscd_cosine_min}` | object, inside `start`, not tighter than `near_dup`; sentinel `fit_from_audit` as a whole | both examples (sentinel) | `test_the_band_is_an_object_with_two_bounds`; refusals in `test_a_band_outside_the_envelope_or_range_is_refused`, `test_a_band_tighter_than_near_dup_is_refused`, `test_the_old_list_shape_and_partial_bands_are_refused` | C |
| Folder-health values | `concepts.health.{coherence_rank_fraction, min_coherence}` | existing S3 keys, written by the fit | both examples (sentinels) | `test_fit_run.py` overlay round trip; the S3 reader refusal tests unchanged | C |
| Provenance of fitted values | `fitted.{origin, evidence, keys}` | enum; existing relative files; existing non-sentinel keys; origin needs matching `purpose` | absent from both examples by design | `test_a_fitted_block_with_existing_evidence_and_real_keys_loads`; refusals `test_a_bad_fitted_block_is_refused`, `test_a_production_profile_that_inherits_dev_fitted_values_is_refused`, `test_origin_production_needs_a_production_purpose` | C |
| Candidate grids (observed distinct values) | derived from data, no key | n/a | n/a | `brute_*` independent searches in the tests | derived, not typed |
| `EPS = 1e-9` | `fit/result.py` | float representation tolerance of a share against a target, not a threshold | n/a | `test_the_allowed_share_survives_float_rounding` | P |
| Marker line, `ORIGIN = "dev"`, report file names, `FORMAT_VERSION = "fit-1"`, `STAGE = "fit"`, status names | `fit/overlay.py`, `evidence.py`, `run.py`, `result.py` | wire/schema constants | n/a | round-trip tests in `test_fit_run.py` | P |
| Concurrency of the experiments | none: `run.py` starts one thread per experiment job (at most three jobs: technical, health, dedup; the count is the experiment list, not a deployment choice); the experiments are CPU work on tables already read | n/a | n/a | `test_a_rerun_on_the_same_bytes_resumes_and_a_change_recomputes` | P (no worker key exists; a limit is not imposed) |

## Handoff

- **Current status:** piece 1 built and verified on labelled doubles; waiting for the PM's review and for the real S0 to S4 run on the pilot scenarios; nothing committed (the orchestrator does that).
- **What was already done:** profile blocks and rules; `src/curation/fit/`; `tests/fit/` (206 tests); the dev-fitted file with its header; notes N149 to N151; 10 mutants (all killed after two added tests); ruff and mypy clean; `tests/profile` run in full once (2 failures fixed, affected tests rerun).
- **What the next agent must do:** merge with T-012 piece 1 (`model.py` `possible_dup_band`); run S0 to S4 on the gold scenarios, then `python -m curation.fit` on the dev machine and read the first evidence report; piece 2 (silver labels, blur, compression, watermark, nsfw) and S5 use of the band; at acceptance update `docs/execution.md` (fit mode entry point), `docs/implementation-notes.md` (hand-copy limit, decisions) and the decisions index.
- **What must not be repeated:** typing a threshold; fitting and confirming on one split; rerunning the 27-minute `tests/profile` suite for a test-only fix (run the affected files); adding `fit`/`fitted` rows to the old profile tests by guessing (they need the variant `fitted` block and the override and refusal rows now present).

## Fix round 1 (QA feedback on `c38565f`, review `.tmp/r3/review.md`)

Status: F1 to F5 fixed in the worktree, nothing committed. Checks: `tests/fit` 228 passed (once, last bytes); narrowed `tests/profile` (`test_config_key_effect`, `test_schema_export`, `test_examples_and_modes`, `test_reserved_words`, `test_validation`, filtered by `schema|owner|read_rule|reserved|opaque|fit|override_and_a_refusal|example|mode|key_effect|changing|stage`) 740 passed in 104 s, run after the schema regeneration and the new rows; `ruff check`, `ruff format --check` and `mypy` (164 files) clean. There is no `test_evidence_hash_scopes` or `test_json_depth` module in this tree and no pinned digest changed, so none was run (`not_run`: they do not exist here).

### Root cause of F1 (the missing shared invariant)

Every fit relies on one invariant: *each decoded content has one split side, across every scenario the fit reads, and all those scenarios come from one ground-truth build.* Inside one build it holds by construction (a copy inherits its original's side, folder-level split groups). Across builds it does not: `scenario_id_for` hashes the seed, kind, instance and gold fingerprint, so a rebuild (other `ground_truth.seed`, or changed gold) writes new scenarios beside the old ones, `load_scenario` reads any finished one, and the split assignment differs between builds. The invariant was written only inside `dup_data` (a local `content_split` map over the scenarios of that one function), so the technical (`gold_images`) and health (`folder_items`) builders, which look at one scenario at a time, never saw a second build. The fix makes the invariant a property of `load_inputs`, checked before any fit: `one_build` (one `gold_fingerprint` and one `config_hash` over the live scenarios) and `content_splits` (one side per content over all live scenarios; `dup_data` now calls the same function). Tests, one per fit kind: baseline+baseline (technical and health), baseline+merged (health), near_duplicates+baseline (duplicate); a content on both sides with agreeing build fields; a fingerprint-only and a config-hash-only difference.

### Class sweep (every fit input path and every content-to-split mapping)

| Place | Verdict |
|---|---|
| `inputs.load_inputs` scenario loop (technical, health, dup branches) | was open for technical and health; now `one_build` and `content_splits` run before any branch |
| `inputs.gold_images` (split per label row) | per-row `_split_of`; unknown value refused; cross-scenario side now guarded by `content_splits` |
| `inputs.folder_items` (`split` per folder) | refuses a folder on both sides inside a scenario; across scenarios guarded by `content_splits`; the same folder appearing in a baseline and a merged scenario of one build is two items by design (different scenario worlds, same side) |
| `inputs.dup_data` (`content_split`) | had the check; now uses `content_splits`; group members on different sides still refused |
| `inputs._read_audit` rows mapped to a side | pairs across sides and with an unlabelled content are excluded and counted, never mixed into a side; OK |
| `inputs._read_files`, `_read_health_tables` | read per scenario source, no side mapping; OK |
| `technical.fit_technical`, `health.fit_health`, `dedup.fit_near/fit_band` | consume the `split` field only; choose from `dev`, confirm on `test` (reviewer verdict 3, unchanged) |
| two instances of one kind inside one build (for example two `merged_folders`) | same fingerprint and config hash, consistent sides: accepted; a duplicate listing of the same id is refused by the existing check |
| open residual | two scenarios of the same kind and instance from two builds with identical fingerprint, config hash and splits cannot exist (the config hash covers the seed), so no further guard is possible or needed |

### F2 (scope: done in full, (a) and (b); (c) not taken)

`origin: production` is refused until a production fit exists (rule `fitted_origin`, text "no production fit exists yet"). `fit_result.json` now carries `origin` and the adopted `values`; `fitted_origin` reads the record beside each cited evidence file and refuses a missing or unreadable record, a different origin, a value that differs from the profile, a fitted value not listed in `fitted.keys`, and a listed key the record never adopted. Option (c), requiring a production profile to list every `fit_from_*` key in a production block, is larger than this round (it needs the production fit writer and a rule over every sentinel key) and is left to the production-fit task; N151 states that the block is a guard against accidents and one-line edits, not proof.

### F3 (PM decision pending user review, R-004)

New key `fit.evidence_root` (example `evidence/fit`, tracked; `evidence/` is not in `.gitignore`) holds `fit_evidence.md` and `fit_result.json`; `fit.report_root` (`runs/fit`) holds the bulky Parquet. Validated (relative, below the root) in `model.py` and `settings.py`, in the main example (the dev example inherits), schema regenerated, owner `FIT` through `fit.**`, override and refusal tests in `test_fit_settings.py`, `test_fit_profile.py` and `test_validation.py`. `test_fit_profile.py` now checks that the header never claims provenance and that every evidence path an overlay cites exists in the repository (the `configs` fixture copies `evidence/` when present). Nothing was written under `evidence/` (no real fit ran).

### F4

`write_report` removes, before writing, the plain files it owns: `*.parquet` and `*.part` of the bulky directory (non-recursive, links and directories left alone) and the two evidence names. The report says "overlay target", not "overlay written". A resumed result gets the current `info` as `data`. Tests: `test_a_rerun_removes_the_stale_tables_it_owns_and_nothing_else`, `test_a_resumed_result_carries_the_current_data_not_the_earlier_runs`, the assertion on the report text.

### F5

N150 and `fit/dedup.py` now give one reason for the two unfitted guard values (construction makes small groups; gold has no labelled chained cluster). The audit row on concurrency says at most three jobs (technical, health, dedup). `docs/stages/S5-soft-flags.md` states that `flag_below` is `x < cut`, `flag_above` is `x > cut`, the aspect is folded to `max(w/h, h/w)`, and the band object's meaning.

### Mutants (6, changed lines, scratch copy `.tmp/mut`, deleted)

M1 `one_build` never refuses, M2 `content_splits` accepts a content on both sides, M3 record value comparison inverted, M4 `origin: production` not refused, M5 stale bulky files kept, M6 resumed result keeps the earlier `data`: all 6 killed (M1 needed the fingerprint-only test, added before the run, because the content-split message also names the builds).

### Audit delta

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Evidence root (small, tracked) | `fit.evidence_root` | relative, below the root, resolved links | main example `evidence/fit`; dev inherits | override `ev/other` (`test_fit_settings`, `test_fit_profile`, `test_validation` row); refusal absolute, `..`, missing (`test_a_missing_fit_key_is_refused`) | configurable |
| Fit record name and size cap | none (wire constants in `rules.py`) | `fit_result.json`, 4 MiB parser bound | n/a | `test_a_missing_or_foreign_origin_record_is_refused` | protocol-bound |
| Files a rerun may remove | none (`OWNED_SUFFIXES`) | `.parquet`, `.part` of the run's own bulky directory | n/a | `test_a_rerun_removes_the_stale_tables_it_owns_and_nothing_else` | protocol-bound |
| One build per fit | read from `labels` scenario rows (`gold_fingerprint`, `config_hash`) | `one_build`, `content_splits` | n/a | the six `test_fit_inputs.py` build tests | safety-bound (R-007) |
| Origin allowed in `fitted` | `fitted.origin` (enum kept) | `dev` only until a production fit exists | n/a | `test_origin_production_is_refused_until_a_production_fit_exists` | safety-bound |
| Concurrency of the experiments | none | one thread per job, at most three (corrected from "five") | n/a | `test_a_rerun_on_the_same_bytes_resumes_and_a_change_recomputes` | protocol-bound |

### Handoff (round 1)

- **Current status:** F1 to F5 fixed and verified as above; uncommitted; ready for re-review of the delta (`inputs.py`, `evidence.py`, `run.py`, `rules.py`, `fit.evidence_root`, the tests and docs named above).
- **What was already done:** the root cause, class sweep, six mutants (all killed), the narrowed profile run and `tests/fit`.
- **What the next agent must do:** commit the change; at the first real fit, `git add` the files under `evidence/fit/<run_id>/` with the overlay (the evidence is small; the bulky tables stay in `runs/fit/`); add the `tests/fit` step to CI; update `docs/execution.md` and `docs/implementation-notes.md` at acceptance; option F2 (c) with the production fit task.
- **What must not be repeated:** fitting on scenarios of two builds; citing evidence that is Git-ignored; relabelling `fitted.origin` to pass the profile rule.

## AUTO PROGRESS 2026-11-12T07:29:56+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022):
  - `## t022`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M src/curation/profile/model.py`
  - `M src/curation/profile/reads.py`
  - `M src/curation/profile/rules.py`
  - `M tasks/active/T-022-fit-mode.md`
  - `M tests/profile/profile_helpers.py`
  - `M tests/profile/test_reserved_words.py`
  - `?? configs/curation.dev.fitted.yaml`
  - `?? src/curation/fit/`
  - `?? tests/fit/`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tasks\active\T-022-fit-mode.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_run.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_profile.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\conftest.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\src\curation\fit\evidence.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_inputs.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\src\curation\fit\inputs.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_dedup.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_health.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t022\tests\fit\test_fit_technical.py`
- last assistant text: Now the profile-level tests (new keys, band, 'fitted' block, production refusal).
