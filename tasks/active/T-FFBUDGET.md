# T-FFBUDGET: own validated `false_flag_budget` for the dedup and folder-health fits (decision 298)

Brief: `.tmp/pm-briefs/ffbudget.md` (PM). The worker fills the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` below.

## Brief header

- **Goal:** `fit/dedup.py` (possible-dup band) and `fit/health.py` (folder health) read their own validated budget keys; `decision.review_budget_fraction` keeps only the doubt-rate meaning (decisions 291, 293 item 4, 298, 305; R-001, R-004).
- **Done check:** both fits read only their own key; example keeps today's values; schema, READ_RULES, docs updated; audit row by row; ruff, ruff format --check, mypy (win + linux) clean; `## Handoff`.
- **Scope:** `src/curation/fit/{settings,dedup,health,evidence}.py`, `src/curation/profile/model.py`, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json` (+ `contracts/README.md` if it names the key), `tests/fit/*`, `tests/profile/*` fixtures that need the key, `docs/stages/S3-concept-scores.md`, `docs/stages/S4-dedup.md`, `docs/implementation-notes.md`, this file.
- **Out of scope:** refits, threshold values, S8 doubt-rate logic, `src/curation/router/`, `src/curation/concepts/`.
- **Trivial:** no.

## Step 0

### Findings (source-verified, commit `e436acd`)

- `FitSettings` (`fit/settings.py:111, 157-159, 198`) reads `decision.review_budget_fraction` and puts it in `view()`, the stage-hash input of **every** FitSettings job (`fit/run.py:324`: dedup, health, filter cuts, near-dup all share one view).
- The two fits measure **different quantities**: dedup band (`dedup.py:331, 353-354, 413`) = share of dev/test *contents* placed in review by the flagged `possible` edges (true and false pairs alike, denominator = contents); health (`health.py:190, 213-214, 298-300`) = share of *clean folders* flagged (pure false flags, denominator = clean folders, unit = folder of a scenario). Different unit, numerator and denominator, so one key per fit (the brief's default) is justified.
- Only `configs/curation.example.yaml:659` sets `review_budget_fraction` (0.05); every other profile `extends` it and none overrides `decision` or the new keys' place.
- A third non-doubt reader exists, **outside the brief**: `ground_truth/silver.py:15, 132-136, 496-515` uses `decision.review_budget_fraction` as the maximum silver-pair `concept` disagreement share (also written to `silver_tables.py:101` and the silver record `silver.py:186, 645`).
- `READ_RULES`: `decision.review_budget_fraction -> (S8, S9, FIT)` (`reads.py:291`); `fit.** -> FIT` (`reads.py:307`) already owns any new `fit.*` leaf. `test_config_key_effect` derives stage inputs from READ_RULES over profile values, not from `FitSettings.view()`.

### Unknowns and failure modes

1. Test fixtures that build a full `fit` block by hand (`tests/fit/fit_helpers.py`, `tests/profile/test_validation.py`, `tests/fit/test_fit_profile.py`) break when the key becomes required: update them in the same change.
2. Removing `review_budget_fraction` from `view()` and adding the new keys changes the stage hash of every cached FitSettings fit shard under `data_root` (Git-ignored): the next fit run recomputes them; results are identical because the numbers are identical.
3. Committed schema `contracts/schemas/profile.v0.schema.json` must be regenerated from the model (exported-schema test compares them).
4. The evidence header (`evidence.py:148`) prints "review budget"; it must name the doubt rate and the two new budgets, or a reader mistakes which budget bound a fit.
5. `silver.py` keeps the old shared meaning unless the PM extends scope (Q1).

### Questions (ranked; proposed answer in bold)

1. `ground_truth/silver.py` also reads `review_budget_fraction` as a disagreement budget (not the doubt rate), which decision 298 forbids by implication. **Proposed: leave it untouched here (brief scope = dedup + health), list it under `Noticed, not done`, PM asks the user whether it gets its own key in a follow-up.**
2. Key placement and names. **Proposed: one sub-block mirroring `fit.precision_min` (one target per fit): `fit.false_flag_budget: {possible_dup_band: 0.05, folder_health: 0.05}`** (paths `fit.false_flag_budget.possible_dup_band`, `fit.false_flag_budget.folder_health`). Alternative: `fit.dedup.false_flag_budget` / `fit.health.false_flag_budget` (two new one-leaf blocks, no existing `fit.dedup`/`fit.health` block to host them). I recommend the first (existing convention, one place to read).
3. Validation. **Proposed: `fraction()` with no sentinel (number in [0, 1], bool refused), not in `fit._optional`, so absence is refused at load; `FitSettings.from_values` re-validates both leaves with `_number(..., 0 <= v <= 1)` and refuses a missing block or leaf with the key path.** A sentinel is not allowed because the value is copied, not pending a fit.
4. Example values. **Proposed: both 0.05, copied from `configs/curation.example.yaml:659` (`decision.review_budget_fraction: 0.05`), marked "PM decision pending user review (decision 298: copied from the doubt-rate value so behaviour is unchanged)".** No other profile needs an edit (all inherit).
5. Does `FitSettings` keep `review_budget_fraction`? **Proposed: keep it only for the evidence header text (labelled "doubt-rate budget (S8/S9, decision 291)") and drop it from `view()`, so changing it moves no fit result and no fit shard hash; `view()` gains `false_flag_budget: {possible_dup_band, folder_health}`. READ_RULES row `decision.review_budget_fraction` stays `(S8, S9, FIT)` because FIT still reads it (silver gate, header).**

### Stale-evidence assessment (no refit in this task)

- Fitted values in `configs/curation.dev.fitted.yaml` (`fitted.keys`: filters cuts, nsfw level map, router, `dedup.near_dup.*`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min`) do not depend on the budget (near-dup uses `fit.dup_merge_precision_min`); neither `dedup.possible_dup_band` nor `concepts.health` is adopted. **No adopted value must be re-derived.**
- Committed records that applied the budget to these two fits (their `target.review_budget_fraction` = 0.05, equal to the new keys, so the numbers stay true; only the key name in the record is old): band `not_run` within-budget in `t022b-A-fit-1`, `t022b-clrun-fit-1`; health `fitted` in `rebuild-cal-router-ctl-1`, `rebuild-cal-router-v1-1`, `t022b-A-fit-1`, `t022b-p2-router-2`; health `unconfirmed` in `t022b-p1-fit-1`, `t022b-p1-fit-2`, `vlmcal-fit-1..3`. They stay valid as history; their `config_hash` (whole profile) and the cached shard hashes no longer match a new run, so a rerun recomputes. Records are not rewritten (evidence is immutable).

### Plan

1. `profile/model.py`: add `fit.false_flag_budget = obj(possible_dup_band=fraction(), folder_health=fraction())`; regenerate the schema; example YAML gets the block with source comment.
2. `fit/settings.py`: `FitSettings.false_flag_budget_band`, `false_flag_budget_health` validated; `view()` swaps the key.
3. `dedup.py`, `health.py`: read their own key; targets, reasons, docstrings and `REVIEW_BUDGET` text name `fit.false_flag_budget.<fit>`; `evidence.py:148` header names all three budgets correctly.
4. Tests: override (non-default value changes the band/health outcome), refusal (absent block, absent leaf, out of range, bool, string, sentinel), `review_budget_fraction` alone moves neither fit nor `view()`, Hypothesis property test of the validator (`ci` profile); fixtures updated.
5. Docs (`S3`, `S4`, `implementation-notes.md`, `contracts/README.md` if it names the key); then the class test sets through `test_slot.py -n 2`, mutants 3-6, ruff, mypy, handoff.

Finish checks: Grep `review_budget_fraction` in `fit/dedup.py` and `fit/health.py` returns nothing; tests above pass; lint output quoted.

## Completion report

- **Work completed:** plan steps 1-5 (Step 0 approved, proposals 1-5).
- **Result and evidence:** see `## Checks` below.
- **Important changes and reasons:** `fit.false_flag_budget.{possible_dup_band, folder_health}` (model, example, schema); `FitSettings.band_false_flag_budget` / `health_false_flag_budget` validated and hashed in place of the doubt rate; the band and health fits, their `target` records and reasons name the new keys; the evidence header prints both budgets and the doubt rate as "S8/S9 doubt-rate budget"; docs S3, S4, run-guide, N150, implementation-notes.
- **Problems, risks and remaining work:** every cached FitSettings fit shard under a data root gets a new stage hash (recomputed on the next fit run, same numbers). Committed evidence keeps `target.review_budget_fraction` (0.05, equal value), not rewritten; no adopted fitted value depends on either budget, so no refit is needed for correctness.

### Checks

All pytest runs through `tools/agent-workflow/test_slot.py`, `-n 2`, basetemp `<root>/.tmp/ffbudget/bt` (created with `purge_tmp.py base-temp create`), `PYTHONPATH=<worktree>/src` (import origin asserted: `.tmp\worktrees\ffbudget\src\curation\__init__.py`).

- First targeted attempt invalid (passed relative test paths from the project root, so it collected the main checkout's tests: 576 failed); runner fixed to absolute worktree paths. Not counted as evidence.
- Targeted: `test_fit_settings.py test_fit_health.py test_fit_dup_band.py tests/profile/test_validation.py tests/profile/test_schema_export.py`: **1235 passed** (438.85s).
- Class sets (`tests/fit`, `tests/profile` incl. `test_config_key_effect.py`, every other importer of a changed module and the `configs/` sweep, digest pins `test_crop_off_path_pins`, `test_t020b_pins`, `test_report_pin`, `test_noise_other_pins`, `test_fit_cv_evidence`; the five targeted files ignored): **3 failed, 2786 passed, 4 skipped**. The 3 failures were the evidence byte pins (`fit_evidence.md` x3, `fit_result.json` x1).
- Pin probe (`.tmp/ffbudget/pin_probe.*`, e436acd `git archive` vs worktree): the diff is only the header budget line, `target.review_budget_fraction` -> `target.false_flag_budget` (health, band) and the band reason's key name; all bulk tables byte-identical. Re-pinned with comments; delta rerun (`test_noise_other_pins`, `test_fit_cv_evidence`, `test_fit_dup_band`, `test_fit_dedup`): **42 passed**.
- Mutants (scratch copies of `src/`, 23 MB total, `-o pythonpath=<copy>`): M1 open upper bound, M2 band reads health budget, M3 health reads doubt rate, M4 band test-confirm reads doubt rate, M5 view drops band budget, M6 health field reads band leaf: **6/6 KILLED**.
- `ruff check` (12 files): `All checks passed!`; `ruff format --check`: `10 files already formatted` + `2 files already formatted`; mypy win32 and `--platform linux` (5 source files): `Success: no issues found in 5 source files` (both).
- Cleanup: base temp `<root>/.tmp/ffbudget` purged (`purge-children`, 0.03 GB freed). `<worktree>/.tmp/ffbudget/mypy-cache` (about 44 MB) refused by `purge_tmp.py` ("busy worker cwd", this worker's worktree); it goes with the worktree when the PM removes it. Kept small scripts there: `statuses.py`, `mutants.py`, `pin_probe.*`, `run.sh`, `class.sh`, `lint.sh`. No process left running.
- `not_run`: `test_evidence_hash_scopes`, `test_json_depth` (do not exist); `tests/gpu_pass/*` (hardware-specific, no GPU authorized); full suite (brief: no full suite).

### Noticed, not done

- `src/curation/ground_truth/silver.py:15, 132-136, 186, 496-515` (and `silver_tables.py:101`) still use `decision.review_budget_fraction` as the silver-pair disagreement budget, a third meaning decision 298 rules out; the PM asks the user (approved proposal 1).
- `configs/curation.example.yaml:659` comment for `review_budget_fraction` already states the doubt-rate meaning; left as is.

### Pre-mortem (new code)

1. A profile written before this change has no `fit.false_flag_budget` and is refused at load: intended (required key), but a user's local `*.local.yaml` that replaces the `fit` block wholesale would need the block; `extends` deep-merges, so inherited profiles are fine.
2. Someone sets only one leaf in an overlay: deep merge keeps the other from the base; refused only if the base lacks it.
3. A future fit reads `settings.review_budget_fraction` again as a fit budget: the view test would not catch it (the field still exists for the header); M3/M4 mutants show the fit tests catch it for these two fits only.
4. Evidence readers that look for `target.review_budget_fraction` in new records find `false_flag_budget` instead: Grep shows no reader of that record key in `src/`.
5. Hypothesis floats near 1.0 (for example `1.0000000000000002`) are refused by both loader and settings: consistent, intended.

### Configuration impact

New keys `fit.false_flag_budget.possible_dup_band`, `fit.false_flag_budget.folder_health` (schema `profile/model.py` fit block, exported `contracts/schemas/profile.v0.schema.json`; profile `configs/curation.example.yaml` fit block, inherited by every other profile). Changed reader: `decision.review_budget_fraction` leaves `FitSettings.view()` (fit hash) and both fits; S8/S9/silver readers unchanged. No model, device, path, timeout or concurrency setting touched.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What the band budget measures | `src/curation/fit/dedup.py:331-361` @ e436acd | raw | contents of flagged `possible` edges / dev contents | source-verified |
| What the health budget measures | `src/curation/fit/health.py:190-214, 298-300` | raw | non-healthy clean folders / clean folders | source-verified |
| Which job hashes use `FitSettings.view()` | `src/curation/fit/run.py:324` | raw | every FitSettings job (dedup, health, cuts) | source-verified |
| Which profiles set the doubt rate | `configs/*.yaml` grep | raw | only `curation.example.yaml:659` (0.05); others `extends` | source-verified |
| How schemas are generated | `curation.profile.export --write/--check`, `tests/profile/test_schema_export.py:57-100` | raw | generated from the model; drift test | source-verified |
| Committed fit statuses | `evidence/fit/*/fit_result.json` via `.tmp/ffbudget/statuses.py` | raw | see Stale-evidence list; neither key adopted | experiment |

No external API.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Band false-flag budget | `fit.false_flag_budget.possible_dup_band` | loader `fraction()` [0, 1], no sentinel, required; `FitSettings._number` again | `curation.example.yaml` fit block: 0.05 (copied from line 659) | override: `test_fit_settings` OVERRIDES 0.03, `test_fit_dup_band` 0.21 FITTED vs 0.2 NOT_RUN, `test_validation` 0.0; refusal: BAD -0.01, 1.01, True, "0.05", missing, sentinel, property test, loader 1.1 and sentinel | configurable |
| Health false-flag budget | `fit.false_flag_budget.folder_health` | same | same: 0.05 | override: OVERRIDES 0.0, `test_fit_health` 0.05 / 0.3 / 0.0, loader 1.0; refusal: BAD 1.5, False, NaN, None, missing, sentinel, property test, loader -0.1, True, "0.05" | configurable |
| The whole block | `fit.false_flag_budget` | mapping required | as above | refusal: missing block, scalar block (`test_a_false_flag_block_that_is_not_a_mapping_is_refused`) | configurable |
| Doubt rate leaves the fits | `decision.review_budget_fraction` | unchanged (`fraction()`) | unchanged 0.05 | `view()` unchanged when only it moves (`test_the_view_changes_with_every_value_that_changes_a_result`); band and health outcome unchanged (`test_fit_dup_band` doubt 0.9, `test_the_doubt_rate_and_the_band_budget_do_not_move_the_health_fit`) | configurable |
| `EPS = 1e-9` in both budget comparisons | none | n/a | n/a | existing tests | protocol-bound (float guard, unchanged) |
| Reason/record text `fit.false_flag_budget.*` | none | n/a | n/a | `test_the_test_split_confirms_the_review_budget_too` asserts the key text | protocol-bound (key path names) |

## Steps

- Step 0 written (about 22 tool calls of research). Next: wait for PM approval.
- Steps 1-3 (approved 1-5): `fit.false_flag_budget` in `profile/model.py`, example YAML, regenerated `profile.v0.schema.json`; `FitSettings` fields + `view()`; `dedup.py`, `health.py`, `evidence.py:148` switched.
  Result: Grep finds no `review_budget_fraction` read in `fit/dedup.py` / `fit/health.py` (docstrings name it only as "not this budget"). Next: tests.
- Step 4-5: tests (settings override/refusal/sentinel/property, band and health independence, loader cases) and docs (S3, S4, run-guide, N150, implementation-notes) written.
  Result: targeted run queued behind two busy test slots. Next: run, class sets, mutants, lint.
- Step 6: targeted 1235 passed; class sets 2786 passed with 3 expected pin failures, verified by a before/after probe and re-pinned (delta 42 passed); mutants 6/6 killed; lint and mypy clean.
  Result: done check met. Next: handoff.

## Handoff

- **Current status:** implemented and checked; not committed (PM commits). Files: `src/curation/fit/{settings,dedup,health,evidence}.py`, `src/curation/profile/model.py`, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json`, `tests/fit/{fit_helpers,test_fit_settings,test_fit_health,test_fit_dup_band,test_noise_other_pins,test_fit_cv_evidence}.py`, `tests/profile/test_validation.py`, `docs/stages/S3-concept-scores.md`, `docs/stages/S4-dedup.md`, `docs/run-guide.md`, `docs/note/N150-fit-rules-and-confirmation.md`, `docs/implementation-notes.md`, this file.
- **What was already done:** Step 0 (approved 1-5); `fit.false_flag_budget.{possible_dup_band, folder_health}` = 0.05 each (copied from `decision.review_budget_fraction`, PM decision pending user review); both fits read only their own leaf; doubt rate out of the fit hash; schema regenerated; READ_RULES unchanged (`fit.**` covers the new keys; `decision.review_budget_fraction` still read by S8, S9, FIT via silver and the header); tests, mutants, pins, docs.
- **What the next agent must do:** review the delta; PM records decision 298 `applied:` and asks the user about `ground_truth/silver.py` (still uses the doubt rate as its disagreement budget). No refit needed: no adopted value depends on either budget; committed evidence keeps the old key name with the equal value 0.05.
- **What must not be repeated:** the Step 0 research and stale-evidence survey; the pin before/after probe (bytes unchanged since); the targeted and class runs on the same bytes.

## Review (Gemini Flash)

Reviewer: Gemini 3.8 Flash (high), read-only workspace on `e436acd..9a32c73`. Verdict: **PASS**, no P0-P2. Only observation: `ground_truth/silver.py` still reads `decision.review_budget_fraction` as its disagreement budget, the point deferred in Step 0 and put to the user. Full report: PM state `ffbudget-gem1-review.md`.

## Review (Codex)

Reviewer: Codex (codex-review profile), branch `ffbudget` HEAD `9a32c73`. Verdict: **PASS**, no P0-P3. 674 assigned tests passed; probes confirmed loader and `FitSettings` refusal, that each budget changes the fit hash and recomputes while the doubt rate alone resumes, and that the old and new evidence digests re-derive with byte-identical tables and curves (one string-compare assertion in its own probe failed on JSON key order; reviewer setup, not product). Full report: PM state `ffbudget-cdx-review.md`.
