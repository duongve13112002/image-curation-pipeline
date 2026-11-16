# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: [PM_POLICY](../../.agents/policy/PM_POLICY.md) section 4). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## T-VLMMAPTIE — Step 0 (2026-11-16, awaiting PM approval; nothing edited yet)

R-IDs: R-006, R-004, R-001; decisions 268, 269, 264. Settled points checked: decision 268 (verbatim), notes T-VLMFIT2 / T-VLMFITP3 (the current rule).

### 1. Unknowns and failure modes
- Resampler: the only bootstrap is inline in `calibration.py` `reliability()` (`np.random.default_rng(seed)`, `rng.integers(0, n, n)`, `np.quantile` at `(1-c)/2`). To add no second resampler I factor that loop into one helper used by both; the RNG stream must stay identical so every ECE interval byte (and all `reliability_*` pins) stays unchanged. Risk: a pin moves if the draw order changes. Mitigation: the test pins an ECE interval before/after.
- Interval level: **already a profile value** — `ground_truth.intervals.confidence` (`CalSettings.confidence`, validated in (0,1), `cal_settings.py:136`), the one `reliability()` already uses for the ECE interval. Seed = `ground_truth.seed` (`s.seed`); resamples = `fit.calibration.bootstrap_resamples` (`s.bootstrap_resamples`). No new key, no typed 95%. (The profile's confidence is 0.95 in the live run; a profile with another level gets that level.)
- "Not significantly worse" = interval `[lo, hi]` of (map Brier − raw Brier), paired, resampled on test rows, "contains 0 or lies below it" = `lo <= 0`. Like `reliability()` I widen the interval to include the point estimate (`lo=min(lo, point)`), so a map no worse at the point is never refused: the new rule is a strict superset of the old one.
- Failure modes: very small test sets give wide intervals and keep almost any map (R-001 direction, and the ECE bound still guards); degenerate identical probabilities give a zero difference and a point interval at 0 (kept); `bootstrap_resamples` 1 gives a degenerate interval (already allowed by the validator).
- Pins: the summary text of `fit_vlm` says "none worse than the raw probability" and the table `vlm_calibration_keys` gains columns, so `tests/fit/test_noise_other_pins.py` re-pins `fit_evidence.md`, `fit_result.json` and `vlm_calibration_keys.parquet`; I will name the exact bytes that moved. Other tables (`reliability_vlm_test`, curves) must not move.

### 2. Questions (ranked; proposed answers, none blocks)
1. Interval ends: widen with the point estimate as `reliability()` does? Proposed: yes (above). 
2. Rule labels in the table column `rule`: `map` (qualified: Brier not significantly worse, ECE within bound), `identity_map_brier_worse` (diff interval above 0), `identity_map_ece_over`, `identity_no_map` (map refused), `no_entry_raw_ece_over`, `no_entry_small`. Proposed: these.
3. A map whose point Brier is worse but not significantly keeps the status `fitted` with the reason text naming the difference and interval (so a reader sees it was kept inside the noise). Proposed: yes.
4. Decision 269 is not in DECISIONS_INDEX of this worktree (only 268 read); I apply 268 only and cite 269 as named in the brief.
5. `applied:` marker of row 268 is PM-owned (DECISIONS_INDEX); I do not edit it.

### 3. Plan
1. `calibration.py`: one helper `_bootstrap_stat(n, resamples, seed, confidence, stat)` (shared loop; `reliability()` calls it, stream unchanged) and `paired_brier_difference(p_map, p_raw, y, *, resamples, seed, confidence) -> BrierDifference(diff, lower, upper)`; `not_worse = lower <= 0` as a method.
2. `fit/vlm.py` `_fit_key`: replace `cal_brier > raw_brier + EPS` by the interval test; keep ECE check, identity, none (T-VLMFIT2 order). Record `brier_diff`, `brier_diff_lower`, `brier_diff_upper`, `rule` in the table row and the numbers; update the docstring, the module docstring and the calibration summary text.
3. Tests (`tests/fit/test_vlmmaptie.py`, tiny labelled fixtures, each fails on the old code): map slightly worse inside the interval kept; map clearly worse → identity; map over `ece_max` still refused; deterministic for a fixed seed (and a different seed / `bootstrap_resamples` / `confidence` override changes the interval; refusal of invalid confidence / resamples is the existing validator tests, re-run). Update `test_vlmfit2_identity` expectations only where the old "worse" text changes.
4. 3–10 mutants on the changed lines (`lower <= 0` → `< 0` / `<= hi`, swapped sign of the difference, unpaired resampling, seed ignored, widen dropped, rule order); scratch copies only.
5. Docs: `docs/rules/VLM_VERIFIER_RULES.md` rule 6, `docs/stages/S7-vlm.md` (the fitted-calibration bullet), `docs/implementation-notes.md` entry T-VLMMAPTIE. Re-pin `test_noise_other_pins`.
6. Live read-only: re-run the rule with the stored answers of `runs/vlmkinds-fit1` through the fit's own loader (no refit written, no provider), report own / candidate / keyword entries.
7. Run test sets via `test_slot.py` (`-n 2`, basetemp `.tmp/mt/bt`), `ruff check`, `ruff format --check`, `python -m mypy`.

Finish line (checkable): the four new tests fail on `main` code and pass on the change; mutants killed or explained; the listed suites green; lint and mypy clean; the read-only reading reported.

### Class sweep (map-versus-raw or map-versus-map by point estimate; filled before build)
| Place | file:line | What is compared | Action |
|---|---|---|---|
| VLM `_fit_key` fitted map vs raw | `src/curation/fit/vlm.py:208` (`cal_brier > raw_brier + EPS`) | map test Brier vs raw test Brier, point | **changed** (decision 268) |
| `choose_method` Platt vs isotonic | `src/curation/fit/calibration.py:258` (`min(scores, ...)`) | two maps' K-fold Brier on dev, point | Noticed, not done (map vs map; the tie-break prefers Platt) |
| Router head | `src/curation/fit/router.py:232` | `ece_confirms` only; no raw-Brier comparison | none (no Brier rule) |
| CV fit | `src/curation/fit/cv.py:272` | `ece_confirms` only | none |
| External cut | `src/curation/fit/external.py:124` | `within_ece_max` only | none |
Grep of `brier` in `src/` finds it only in `calibration.py` and `vlm.py`; the table is complete for Brier. (Final grep repeated at handoff.)

### Configuration impact
No new setting. Reused and read by the new code: `fit.calibration.bootstrap_resamples` (int ≥ 1), `ground_truth.seed` (int ≥ 0), `ground_truth.intervals.confidence` (0,1), `fit.calibration.ece_max`, `fit.confirm`. Profile source: `configs/curation.example.yaml:663` (calibration block), `ground_truth` block. Retained literals in the change: the `0` of "difference contains 0" is a **safety-bound** (the null difference, not a deployment choice); `EPS` is dropped from this comparison. No hidden default.

### Configuration audit (filled at handoff; rows planned)
| Value | Path | Validation | Example | Override test + refusal test | Class |
|---|---|---|---|---|---|
| bootstrap resamples of the Brier interval | `fit.calibration.bootstrap_resamples` | int ≥ 1 (`cal_settings.py:148`) | example yaml 1000 | new test overrides it (interval changes); refusal `tests/profile/test_validation.py:614` | configurable |
| seed of the resampling | `ground_truth.seed` | int ≥ 0 | example profile | new determinism test (fixed seed same, other seed differs); existing seed validation | configurable |
| interval level | `ground_truth.intervals.confidence` | (0,1) | example 0.95 | new test at 0.5 vs 0.95; refusal `tests/fit/test_fit_settings.py:46` | configurable |
| ECE bound | `fit.calibration.ece_max` | fraction | example `design_required` | new "over bound still refused" test; existing refusal in `test_vlmfit2_identity` | configurable |
| "contains 0" | none | n/a | n/a | n/a | safety-bound |

## Build report (2026-11-16)

### Steps
1. `calibration.py`: `_bootstrap_interval` (the loop of `reliability()` moved, same stream, widened to the point), `BrierDifference` (`not_worse` = `lower <= 0`), `brier_difference` (paired). `reliability()` calls the helper.
2. `fit/vlm.py` `_fit_key`: interval test instead of `cal_brier > raw_brier + EPS`; table columns `brier_diff`, `brier_diff_lower`, `brier_diff_upper`, `rule`; docstrings and summary text; `EPS` import dropped.
3. Tests: `tests/fit/test_vlmmaptie.py` (12 tests); `test_vlmfit2_identity.py` one reason substring ("significantly worse"); re-pin in `test_noise_other_pins.py`.
4. Mutants 11, docs (rule 6, S7 stage doc, implementation-notes entry), read-only live reading.

### Results (commands run through `test_slot.py`, `-n 2`, basetemp `.tmp/mt/bt`)
- Full set: `tests/fit tests/vlm tests/profile tests/cli/cli_helpers.py tests/export/test_s9_settings.py tests/ground_truth tests/router/test_s6_settings.py tests/review/test_noise_cli_settings.py tests/dedup/test_crop_off_path_pins.py tests/decision/test_s8_settings.py`: **4696 passed, 4 skipped** (921 s). It ran before `ruff format` touched `calibration.py` and `test_vlmmaptie.py` and before one test was added, so `tests/fit` plus `tests/profile/test_config_key_effect.py` was re-run on the final bytes: **1035 passed**. `rg -l "configs/" tests` files outside fit/vlm/profile are all in that set (cli_helpers, s9_settings, gt_profile via ground_truth, s6_settings).
- `ruff check`: `All checks passed!`. `ruff format --check`: `1 file would be reformatted, 1134 files already formatted`: the one file is `docs/dependencies-and-environments.md:72:44`, untouched by this task (`git status` does not list it): a pre-existing finding, not done. `python -m mypy`: `Success: no issues found in 539 source files`. `eol_check`: clean.
- `test_evidence_hash_scopes` and `test_json_depth`: **no such file is tracked in this worktree** (`git ls-files | grep` empty): `not_run`, nothing to run.
- Tests fail on the old code: the new file cannot even import on `main` (`brier_difference` missing); the behavioural proof is mutant m8 (old point rule restored): killed by the "slightly worse inside the interval is kept" test.
- **Pins:** only the three files of `test_soft_and_vlm_fit_report_match_prechange_bytes` in `tests/fit/test_noise_other_pins.py` moved; the other ten hashes (all curves, `reliability_vlm_test`, `vlm_kind_balance`) are byte-identical, so every ECE interval is unchanged.
  - `fit_evidence.md` b498ad65…a378 → 5c3f6d93…d368 (`5c3f6d9381170e53b44b7cde4e953939d0b86bb1ca09782406d535b45717d368`)
  - `fit_result.json` c48f3f6e…4441 → 659582e0…8981 (`659582e09e76a4b643e523ca60a457c2267332100b8c9b5de10ba971e6d68981`)
  - `vlm_calibration_keys.parquet` 122a0c34…f4463 → `94822f0b2359b1b9c7dbaa260cdce5f2a55ab2f839b9794fb9281117a2f4374f`. **Line 84** of `tests/fit/test_noise_other_pins.py` (the gitleaks generic-api-key line): same text shape, only the hash changed; the line number did not move (the re-pin note was added by extending comment line 71, no line added).
- **Mutants (11, scratch copy of `src/`, 3.5 MB; script `.tmp/mutants.py`, kept):** m1 `<= 0`→`< 0` killed; m2 upper end tested killed; m3 sign reversed killed; m4 interval not widened to the point **survived at first** (no test saw a skewed bootstrap), `test_the_interval_always_contains_the_point_estimate` added, then killed; m5 seed ignored killed; m6 confidence not passed killed; m7 resamples not passed killed; m8 old point rule restored killed; m9 ECE loss labelled as Brier loss killed; m10 kept-in-noise note dropped killed; m11 unpaired draws killed. 11 of 11 killed after the added test.

### Live reading, run `vlmkinds-fit1` (read-only; `.tmp/live/read.out`; fit's own loader on the stored answers, `fit.confirm: point_estimate`, `ece_max` 0.05, 1000 resamples, seed 0, 95%; CPU, no provider call)
| Kind | Rule | Entry | Test Brier map / raw | Difference [interval] | Test ECE map | Raw ECE |
|---|---|---|---|---|---|---|
| own | `map` | **isotonic map** | 0.0193 / 0.0189 | +0.0004 [-0.0045, +0.0052] contains 0 | 0.0239 (within 0.05) | n/a |
| candidate | `no_entry_raw_ece_over` | none | 0.0930 / 0.2994 | -0.2064 [-0.2423, -0.1719] | 0.0772 (over) | 0.3424 (over) |
| keyword | `no_entry_raw_ece_over` | none | 0.1480 / 0.1612 | -0.0132 [-0.0373, +0.0052] | 0.1554 (over) | 0.1686 (over) |
Own now has an entry (before: none), and `vlm.present` is fitted from it: cut 1 reaches precision 0.99 on dev (356/356) but not on test (400/405), `unconfirmed` (same 400 of 405 as the earlier offline reading). Candidate and keyword still have no entry (the bound), so S7 still refuses this artifact naming those two kinds; the cuts for them are `not_run`. Nothing was written as a fit result.
**Side effect to report:** `Storage.open(..., run_id "vlmkinds-fit1-t268")` registered one small capability-probe file in the main checkout: `data/t022b-cal/registry/storage/vlmkinds-fit1-t268/3c5786257b584065839b47a4b500f129.json` (an earlier reading, `vlmkinds-fit1-an`, did the same). I tried to delete it; the write guard denied it (outside `.tmp/`), so I did not retry. The PM may delete that file and its directory (my own artifact; no data).

### Class sweep (final)
| Place | file:line | Compared | Action |
|---|---|---|---|
| VLM fitted map vs raw | `fit/vlm.py` (was :208) | map vs raw test Brier | **changed** (decision 268) |
| `choose_method` | `fit/calibration.py` `min(scores, ...)` | Platt vs isotonic K-fold Brier, point | Noticed, not done |
| router head / CV fit / external cut | `router.py:232`, `cv.py:272`, `external.py:124` | `ece_confirms` only | none, no Brier rule |
`grep -i brier src` hits only `calibration.py` and `vlm.py`.

### Configuration audit
| Value | Path | Validation | Example | Override test + refusal test | Class |
|---|---|---|---|---|---|
| resamples | `fit.calibration.bootstrap_resamples` | int ≥ 1 | example yaml 1000; test profile 50 | `test_the_decision_is_deterministic_for_a_fixed_seed_and_follows_the_profile_values` (7 resamples); refusal `tests/profile/test_validation.py:614` and `test_brier_difference_refuses_bad_settings_and_shapes` | configurable |
| seed | `ground_truth.seed` | int ≥ 0 | test 3, live 0 | same test (seed 4); `brier_difference` refuses seed < 0 | configurable |
| level | `ground_truth.intervals.confidence` | (0,1) | 0.95 | same test (0.99 flips the decision, 0.5 narrows); refusal `tests/fit/test_fit_settings.py:46` and `brier_difference` refuses 0 and 1 | configurable |
| ECE bound | `fit.calibration.ece_max` | fraction | 0.05 / test 0.2 | `test_a_map_over_ece_max_is_still_refused_even_when_its_brier_is_not_worse`; refusal `test_vlmfit2_identity` (`test_the_ece_bound_is_a_validated_fraction…`) | configurable |
| `0` of "interval contains 0" | none | n/a | n/a | `test_brier_difference_is_paired_signed_and_contains_its_point` | safety-bound (null difference) |
| rule labels, `IDENTITY_MAP` | `fit/vlm.py` constants | n/a | n/a | table assertions in the new tests | protocol-bound |
No hidden default, no ignored field; `EPS` is no longer used in the VLM Brier comparison.

### Pre-mortem (what would make this wrong)
- Small test sets give wide intervals and keep almost any map: R-001-safe direction; the ECE bound is the guard, and the table shows the interval so a reviewer sees how wide it was. A key with few test rows is also stopped by `small_reason` first.
- The interval is a percentile bootstrap of 1000 resamples: its ends move in the 4th decimal with the seed; a map at the edge (`lower` near 0) can flip with the seed or level. The decision is deterministic per profile, and the row records the numbers; that is the price of using the noise.
- Own kept at a worse point estimate means its cuts are fitted on a map that is 0.0004 worse than raw on test: not worse in any measurable way, and the live own absent cut keeps far more own present rows (decision 268 evidence); the label noise of the negatives (4 of 5 wrong-side images were label errors) is unchanged by this rule.
- The identity/none paths are unchanged; the new label `no_entry_raw_refused` is outside the approved list (added deliberately, named above).
- The paired interval uses the same seed as the ECE interval, so the two share their resample indices; harmless (two statistics of one resample), noted.
- `choose_method` still compares two maps by point Brier (not done).

### Noticed, not done
- `choose_method` (`calibration.py`) compares Platt and isotonic by point K-fold Brier; no interval (map vs map).
- `docs/dependencies-and-environments.md:72` fails `ruff format --check` (pre-existing, not in this change).
- `test_evidence_hash_scopes` and `test_json_depth` named in the brief do not exist in this worktree.
- Decision 268's `applied:` marker and decision 269 are the PM's.

## Handoff

- **Current status:** built and verified, uncommitted in worktree `tvlmmaptie` (files: `src/curation/fit/calibration.py`, `src/curation/fit/vlm.py`, `tests/fit/test_vlmmaptie.py` (new), `tests/fit/test_vlmfit2_identity.py`, `tests/fit/test_noise_other_pins.py`, `docs/rules/VLM_VERIFIER_RULES.md`, `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`, this task file). 4696 + 1035 tests passed, ruff check and mypy clean, 11 of 11 mutants killed.
- **What was already done:** the rule, one shared resampler, the table columns, tests, docs, the three pins, the read-only reading.
- **What the next agent must do:** review once (PM_POLICY section 4); the PM deletes `data/t022b-cal/registry/storage/vlmkinds-fit1-t268/`, sets the `applied:` markers of 268/269, updates the gitleaks accept file for line 84 of `tests/fit/test_noise_other_pins.py`, decides what to do with the candidate and keyword kinds that stay over `ece_max`, and runs the refit (own now gets a map).
- **What must not be repeated:** no live refit, no provider call was made; do not re-pin the other ten hashes (they are identical); do not add a second resampler or a typed confidence level.
