# T-KWFIX: fix the keyword calibration map (decision 545)

## Brief header

- Kind: code. R-IDs: R-001, R-004, R-006, R-007, R-008, R-031. Decisions 514, 519, 535, 541, 545, 548.
- Worktree `.tmp/worktrees/kwfix` (branch kwfix from main `31cddcac`). Scope approved by decision 545: Step 0 written, then continued.
- Writes: this worktree, `runs/kwfix/` (main root), the c-cal copy `runs/kwfix/c-cal`. The H2 decide also writes its stage outputs in `data/e2elarge-h2-run` (S7 rebind, S8, S9) and one new calibration file there (S7 reads `vlm.stage.calibration_artifact` as a plain name in the data root, `stage_settings.py:130`); the file in place is not touched.

## Step 0

### Root cause (confirmed by reading; source-verified + experiment of decision 541)

- `fit_isotonic` (`src/curation/fit/calibration.py:138-163`) writes each pool-adjacent-violators (PAV) block as two knots (its lowest and highest raw) at the block mean. `apply_isotonic` is `np.interp` (`:172`).
- Two effects follow. (a) A block's level holds from its lowest row, even when that row is alone and far from the rest: the keyword top block [0.25, 1.0] has 537 rows but one row in [0.25, 0.65). (b) Between two blocks the map is a linear ramp across a raw range with no rows. The fit evidence shows neither the block counts nor the ranges.
- The keyword labels: every gold folder keyword counts present (`pairs.py:659-667`, `label_keyword`). The only negatives are 55 `own_wrong_folder` rows (51 at raw <= 0.05), because the collection ran with `vlm.stage.calibration_probes` both fractions 0.0 (resolved profile, `runs/kwfix/precount.log`). So raw 0.07-0.13 is 17/17 present on dev, and the map passes any raw >= 0.07.
- Tie: the cut `p_min` is an observed calibrated value (`cal_cuts.precision_cut` -> `soft.loosest_cut`), so with an isotonic map it always equals a knot level. S7 compares `calibrated >= p_min` (`vlm/stage.py:759`) on a value the reader recomputes. For Platt the reader's arithmetic differs from the fit's (`stage_calibration.Entry.apply` uses the exp form, `calibration.apply_platt` uses the tanh form), so a one-ulp difference can flip a row that the fit counted at the cut.

### Class audit (S31)

- Same fit code for every kind: `_fit_key` -> `choose_method` -> `fit_isotonic` serves own, candidate and keyword keys (`fit/vlm.py:189-200`). The block and gap rules therefore change every isotonic key, not only keyword.
- Every reader comparison against a cut fitted on S7-calibrated values: `vlm/stage.py:759` (keyword `p_min`), `decision/policy.py:373, 375` (candidate present/absent), `:401, 406` (own present/absent). All get the same guard.
- Router cuts (`policy.py:388, 409`; S6 head versus `predict_logistic`) are a different map family: listed under Noticed, not changed.

### Design

1. **Evidence.** Every isotonic map that is offered records its dev blocks (raw_lo, raw_hi, rows, present, level). They go in the key's numbers (`counts.keys.<key>.isotonic_blocks`) and in a new table `vlm_isotonic_blocks`.
2. **Minimum rows per block** (new key `fit.calibration.isotonic_min_block_rows`, integer >= 1). After PAV, a block with fewer rows is pooled into the neighbour whose level is closer (smaller squared-error increase; a tie goes to the lower neighbour). The pooled block is one step. Adjacent equal levels are pooled. Fewer than two levels left: the isotonic map is refused (Platt or identity takes over, as today).
3. **No ramp across an empty raw range.** Between two blocks the map keeps the lower block's level up to the upper block's lowest row. That is a step, written as an extra knot at `nextafter(lo_upper, 0)` (x stays strictly increasing; the reader is unchanged). Rows of the fit never lie in a gap, so the fit's own evidence is unchanged by this rule; only unseen raws in gaps move.
4. **Keyword negatives** (data, existing mechanism of decision 260; no code). `vlm.stage.calibration_probes.other_keyword_fraction` 0.095, source `top_candidate`: on a seeded share of clusters, ask one keyword of the top-ranked OTHER concept. The label is a construction negative from the gold answer key (`label_keyword`; R-007: gold mixes, never an AI label; the same assumption as candidate rows, stated in `CONSTRUCTION_NOTE`). Refit on the copy.
5. **Tie guard.** A shared `at_or_above(p, cut)` / `at_or_below(p, cut)` in `vlm/stage_calibration.py` with tolerance `CUT_TOLERANCE` 1e-9, used at the five comparisons above. Class: safety-bound numeric tolerance, the same value and meaning as `fit/result.py` `EPS`, not a threshold. Calibrated levels differ by at least 1/rows, far above 1e-9.

- **Value class of the new key:** configurable (a statistical design setting of the fit, like `isotonic_min_per_class`; never fitted, so no `fit_from_*` sentinel). Example and run value 30 = `ground_truth.min_items_per_class`, the smallest sample the project already accepts as evidence for a rate. It was chosen before the refit and not tuned on its result.
- **Narrow option dropped:** raising `vlm.keyword_verification.p_min` (it only moves the step to raw 0.25 on one-row support).

### S7 calls (pre-count, `runs/kwfix/precount.log`, read only on the copy)

- Routed queue 9,396, all with stored answers (0 new).
- Probe requests not stored: 144 at fraction 0.05, 270 at 0.09, **282 at 0.095**, 301 at 0.1. Chosen: 0.095, so 282 new paid calls, under the 300 limit.
- Ledger already spent: copy `vlm-budget-e2elarge` 9,678 units (the original collection); H2 root 1,226 units (decision 519 cap 10,000). Budget set to 9,960 = 9,678 + 282, a hard cap.

### Unknowns and questions

- Unknown: the raw distribution of the new negatives. If few land in raw 0.07-0.30, the map at 0.10 stays above the cut. This gets reported as is; no rule is tuned on the result.
- No question needed; scope approved (decision 545).

### Plan and finish line

1. S7 collection on the copy (282 calls).
2. Red-first tests: the one-row 0.25-1.0 block, an empty-range step, a block below the minimum, the tie at the cut.
3. Build: key, schema, example, model; fit; evidence; guard.
4. Refit on the copy (cal test read once by the fit). H2 rebind and decide; held-out numbers labelled "re-mixed held-out (seen images)".
5. Tests, configs sweep, digest pins, `test_config_key_effect`, about 8 mutants, ruff/format/mypy; audit; labels; STOP.

- **Finish line:** tests green; the fit evidence lists per-block counts; H2 keyword kept/removed counts and the 7 low-raw cases re-read.

### Configuration impact

| Value | Path | Class |
|---|---|---|
| minimum rows per isotonic block | `fit.calibration.isotonic_min_block_rows` (new, required, integer >= 1) | configurable |
| tolerance at a calibrated cut | `CUT_TOLERANCE` in `vlm/stage_calibration.py` | safety-bound (float rounding, not a threshold) |
| probe fraction and budget of this run | `vlm.stage.calibration_probes.other_keyword_fraction`, `vlm.budget_calls.cloud_claude` (existing) | configurable (run layer `runs/kwfix/kw-collect.yaml`) |

## Progress

- Step 1: copy `runs/kwfix/c-cal` made (3,649 files, 0.19 GB, listing `runs/kwfix/c-cal.listing.txt`). Pre-count done. S7 collection `kwfix-collect` started (282 calls). Next: red-first tests.
- Step 1 done: `kwfix-collect` exit 0, "9678 queued, 282 request(s) sent". Ledger 9,678 → 9,960 units (`runs/kwfix/kwfix-collect.ledger-{before,after}.txt`). **Paid calls this task: 282.**
- Step 2: the red run of `tests/fit/test_kwfix_isotonic.py` failed at collection (ImportError `CUT_TOLERANCE`), as expected. Built (below). Then 157 tests passed in 5 fit files, and a later `test_fit_calibration.py` run exited 0.
- Step 3: refit `kwfix-vlmfit` exit 0 (`runs/kwfix/kwfix-vlmfit.log`; free RAM 13.7 GiB, commit 20.4 GiB). **Keyword cut `not_run`** (below). **STOP at budget (about 110 tool calls spent).**

## Part 2 (fix round, decision 545)

- Part 1 left: ruff 1 error and 4 unformatted files; no `test_validation.py` case for `fit.calibration.isotonic_min_block_rows`; importers, configs sweep, digest pins, `test_config_key_effect` and mutants `not_run`; H2 decide `not_run`.
- Keyword cut at its sentinel (source-verified): S7 runs in mode `route` (`profile/reads.py:49`), and `ReadRule("vlm.keyword_verification.**", ("S7",))` (`:285`) makes the profile load refuse a `fit_from_*` there, so S7 refuses the run (no skip path). `decide` (S8, S9) does not read the key and runs, but S8 consumes S7's stored `p_present` and `verified` (`decision/bind.py:81`), i.e. the old map's values: the new own cut cannot be applied without an S7 rebind.
- Step 2 done: ruff B023 fixed (`cost` binds `i` as a default), the 4 files formatted by hand (Edit); `ruff check` "All checks passed!", `ruff format --check` "12 files already formatted". `test_validation.py`: override case (5 rows) and refusal cases (0, 1.5).
- Step 3: 115 test files listed (`.tmp/T-KWFIX/tests.txt`). First run never got the slot (1 slot, held by PID 21712, another worker's pytest since 22:33), killed at the background limit. Mutant runner (10 mutants, meta-path loader, scratch copies) and the read-only negatives listing written; both wait for the slot.
- Step 3 result (one slot, 23:57-00:23, `.tmp/T-KWFIX/run1.log`): **24 failed, 4185 passed, 7 skipped** over 115 files. All 24 are pin or byte-equality checks that the change moves; none is a logic failure, but none is re-pinned yet (budget): `test_fit_vlmheld.py` 17 (fit output byte-equal to the base commit: the new `vlm_isotonic_blocks` table and `isotonic_blocks` numbers are new bytes, and `fit_result.json`/`fit_evidence.md` digests move); `test_noise_other_pins.py` 1 (report digests plus the new table file); `test_probe_confirm_pins.py` 1; `test_t030p3_schedule_profile.py` 4 (shipped profile hashes: the new key in `fit.calibration`); `test_t032_fix1_identity.py` 1 (decision-settings identity `sha256:e809b17f...` -> `sha256:2316a344...`; it must be checked why a fit-only key reaches the S8 settings view before re-pinning). Old/new values are in `run1.log`.
- Step 4 (mutants, `.tmp/T-KWFIX/mut/run.out`): 8 of 10 killed. **Survived:** m6 (equal-level pooling `>=` -> `>` in `_pool_small`: no test produces equal neighbours after pooling); m10 (`CalSettings` reads the key -> hard-coded 1: no test loads a non-default value through `CalSettings.from_config`). Both need one test each.
- Step 5 H2 decide: `not_run`. S8 can run but reads S7's stored `p_present`/`verified` from the old map; the S7 rebind that would apply the new own map is refused while `vlm.keyword_verification.p_min` holds its sentinel (above).
- Step 6: the 23 dev keyword rows labelled absent at raw >= 0.85 are in `runs/kwfix/kw-negatives-dev.csv` (read from the fit's own rows through `.tmp/T-KWFIX/neglist.py`, which stops before the fit; dev split only, cal test not read again; no image opened). 2 are `own_wrong_folder` (`chó/55f31645f746.gif` asked `dog` 1.00 and `chó` 0.98); 21 are construction negatives, e.g. `cá voi sát thủ/*` asked `057.dolphin-101` (0.95, 0.94, 0.85) and the reverse, `helicopter/` asked `airplanes` 0.95, `swiss-army-knife/` asked `180.screwdriver` 0.85, `043/` asked `011` 0.96 x2. The own-folder keywords come from the same image's own-kind row (blank where the image has none).
- Step 7: mypy win32 and linux, 8 changed source files: `Success: no issues found in 8 source files` (both).
- Cleanup: `bt1` (pytest basetemp) and the mutant copies were removed with `rm -rf`; the basetemp held test-made symlinks (`.../data/alias`, `.../elsewhere/view`), which `rm -rf` unlinks without following them.

### Part 2 turn 2: root cause of the identity move (S31, source-verified)

- The moving value is `DecisionSettings.config_hash` (tuple index 1), not the S8 identity: `stage_hash` stayed `sha256:e4025a53...` and `test_a_probe_off_profile_keeps_the_e1300ca5_s8_input` (S8 view) passed for all 4 profiles. `config_hash` is `Config.config_hash()`, the sha256 of the WHOLE profile's canonical JSON (`profile/config.py:221`); the new required key `fit.calibration.isotonic_min_block_rows` in `configs/curation.example.yaml` (inherited by `curation.dev.e2elarge.yaml`) changes it by design.
- Intended, not a leak: `fit.**` is read by stage `FIT` only (`profile/reads.py:382`), so no S0-S9 stage view or stage hash moves. S8 resume keys on `stage_hash` (`decision/run.py:353, 444, 466`); `config_hash` is a provenance column of every decision row (`decision/run.py:330`, `decision/tables.py:37`).
- Class audit, every other place the whole-profile hash reaches (all provenance, all move with any profile edit): fit run records (`fit/run.py:586`, `fit/combine.py:252`, `fit/external_run.py:87`), the ground-truth build record (`ground_truth/build.py:413`), the shipped-profile hash pins (`test_t030p3_schedule_profile.py`). The FIT stage view moves (it reads the key), so fit-side digests move too.

### Part 2 turn 2: re-pins (each move explained above; values measured by `.tmp/T-KWFIX/pins.py` and `run1.log`)

| Pin | Old -> new | Reason |
|---|---|---|
| `test_t032_fix1_identity.py` `E2E_CONFIG` | `e809b17f...` -> `2316a344...` | whole-profile hash, new key; `E2E_STAGE` (S8) unchanged |
| `test_t030p3_schedule_profile.py` `WITH_CLOCKS` | example `132f058a`->`e82979e4`, dev `d0bb897d`->`7966cb9a`, server `f893c56e`->`8c3e1bc9`, e2elarge `e809b17f`->`2316a344` | whole-profile hash, new key |
| same, `PINNED` (legacy) | unchanged | the new key is deleted from the legacy view like the T-VLMCAL keys, so any other change still moves it |
| `test_probe_confirm_pins.py` | config `27c5ab30`->`e1bbb953`; stage inputs `3f5bc741`->`c03998f3` | whole-profile hash; the FIT view (`fit.**`) |
| `test_fit_vlmheld.py` `VIEW_DIGEST` | vlm `4b0d51fa`->`f214a38f`, router `e5eb58b9`->`0faecd24`, both `cf07f4bb`->`7eb3c8a1`; `CALIBRATION_TABLES` + `vlm_isotonic_blocks` | new `CalSettings` field, in every view like `isotonic_min_per_class`; the new evidence table |
| `test_noise_other_pins.py` | `fit_result.json` `659582e0`->`2b373b69`, `fit_evidence.md` `bb6d546e`->`50986f5a`, + `vlm_isotonic_blocks.parquet` `d85ed606` | block evidence; every curve file byte-equal |

- m6 was an equivalent mutant: PAV leaves strictly increasing levels and pooling adjacent blocks keeps them strict, so the equal-level loop in `_pool_small` was dead. Removed; the Hypothesis property test now asserts strictly increasing block levels. m10 killed by the new `CalSettings` override (7) and refusal (missing, 0) tests.
- Checks (through `test_slot.py`): the 5 failing files plus the 5 fit files of the changed module: `4 failed, 261 passed` (the 4: the `PINNED` legacy check, fixed as above); rerun `test_t030p3_schedule_profile.py`: `22 passed`. Mutant m10: killed (`.tmp/T-KWFIX/mut/run2.out`). ruff: "All checks passed!"; format: "8 files already formatted"; mypy win32 and linux on `fit/calibration.py`: "Success: no issues found in 1 source file". Free RAM 13.4 GiB, commit 22.5 GiB.

### Part 2 Configuration audit delta

| Value | Change in part 2 | Test |
|---|---|---|
| `fit.calibration.isotonic_min_block_rows` | `test_validation.py` override case (5) and refusal cases (0, 1.5) added | ran in step 3, passed |
| same, `CalSettings` read | turn 2: override test (7) and refusal tests (missing, 0) through `CalSettings.from_values` | passed; m10 killed |

### Part 2 labels (turn 2)

- **Current status:** green checkpoint: every turn-1 failure fixed or re-pinned with its reason, mutants 9 of 9 applicable killed (m6 equivalent, code removed), lint/format/mypy clean. H2 decide stays `not_run` (keyword sentinel); the 23 negatives wait for the two-family judging (decision 552).
- **What was already done:** turn 1 below plus the root cause, the re-pins, the m6/m10 fixes and their checks.
- **What the next agent must do:** the decision 552 judging of `runs/kwfix/kw-negatives-dev.csv`, then refit; review of this branch.
- **What must not be repeated:** the 115-file run; the turn-2 runs above; the identity root-cause analysis.

### Part 2 labels (turn 1, superseded)

- **Current status:** not green. Lint, format and mypy are clean; 24 pin/byte-equality failures are open (expected moves, not re-pinned); mutants m6 and m10 survived; H2 decide `not_run` (keyword sentinel blocks the S7 rebind); negatives table delivered.
- **What was already done:** ruff and format fixes, `test_validation.py` cases, one run of the 115-file importer, configs-sweep and pin set, 10 mutants, negatives listing, mypy.
- **What the next agent must do:** explain the `test_t032_fix1_identity` move (a fit key in the S8 identity?) before touching that pin; re-pin the other 23 with old -> new recorded; add tests that kill m6 and m10; rerun only the 5 failing files and the two mutants.
- **What must not be repeated:** the full 115-file run (25 min plus a 70-minute slot wait), the 8 killed mutants, the negatives listing, the 282 probe calls.

## Fix round 1 (review 1, `.tmp/T-KWFIX/review1-sonnet.md`; decisions 541, 545, 552)

### Step 0: root cause and class audit (S31, source-verified)

- **Root cause P2-1:** the change moved two code rules (S7 `verified`, S8 present cuts through `at_or_above`) and one fit algorithm (block pooling, gap rule, evidence) without advancing the identities that stand for code rules. Each stage keys resume on a hash of profile keys plus a code version; a code-only rule is invisible to the keys.
- **Class audit, every identity a rule of this change reaches:** (1) S7 `CODE_VERSION` `vlm/stage.py:127` (reads `cuts.at_or_above` at `:761`): bump v5 -> v6. (2) S8 `POLICY_SALT` `decision/settings.py:22` (`policy.py:374, 402`): bump v9 -> v10. (3) FIT `RULE_REVISIONS["vlm"]` `fit/run.py:91` (`fit_isotonic` pooling and gap rule; the view moved only through the new key, so a profile at `min_block_rows` 1 would resume a result of the old map): bump 1 -> 2. Checked and unaffected: `cuts.py` has no other importer (`stage_calibration` re-exports it for S7 only); `fit_isotonic`/`choose_method` are used by the VLM fit only (`fit/vlm.py`); the router, probe, flags and dedup code versions read neither; the S7 calibration reader (`np.interp` on stored knots) is unchanged, and a new map reaches S7 through the artifact digest already in its hash.
- **Root cause P3-1:** fitted cuts are block levels (`precision_cut`/`recall_cut` pick dev calibrated values, which an isotonic map sends to levels). For a gap between levels L_k < L_k+1, a value strictly between them is reached by no cut fitted at either level beyond what monotonicity already forces; the ramp and the step both differ from that: the step equals L_k, so an absent cut at L_k (own: 0.0125) takes the whole gap; the ramp touches both levels at the gap ends. Plan: the gap holds the pooled level of its two neighbours, (s_k + s_k+1) / (n_k + n_k+1), strictly between them (doubt: kept, R-001), far from both levels for rounding.
- **P3-2 plan:** (progress below) restore the continuous fixture (`i / 99`) as its own test of the real logprob case; keep `STEP_RAW` for the repeated (verbal) case; record choice counts on the dev rows of the refit for base ramp, step and the new gap rule.

### Fix round 1 progress

- P3-2 counts (`.tmp/T-KWFIX/choice.py`, dev rows only, stops before the fit; `runs/kwfix/kwfix-choice.txt`): own (831 dev, 37 raws), candidate (1948, 55), keyword (709, 44): isotonic under base ramp, step and pooled gap level, 3 of 3 each. CV Brier isotonic own 0.01241 / 0.0115 / 0.01161, keyword 0.05594 / 0.0578 / 0.05729 (Platt 0.02264, 0.06571).
- Built: gap rule (`fit/calibration.py`), the three bumps, tests (S7 `test_s7s_stage.py`, S8 `test_t032_fix1_identity.py` with `E2E_STAGE` `e4025a53...` (v9, kept as `E2E_STAGE_V9`) -> `d1fbd77f...` (v10, `.tmp/T-KWFIX/s8pin.py`), FIT `test_fit_cal_fits.py`), continuous fixture restored, docs (VLM_VERIFIER_RULES item 6, S7-vlm, implementation-notes). First run of the 4 core files: 123 passed. Next: the 167-file set in 6 chunks.
- Checks (all through `test_slot.py`, 1 slot; free RAM 10.3-15.9 GiB, commit 18.6-26.2 GiB): the 167 files (115 of Part 2 plus every importer of `fit.run`, `fit.calibration`, `decision`, `vlm.stage`; `.tmp/T-KWFIX/fr1-all.txt`, 13 chunks, logs `c00`-`c11.log`): 2 failures, both expected pins, re-pinned, then the 2 files rerun `100 passed`; every other chunk passed (first full pass: 5,456 passed, 2 failed, 8 skipped). Re-pins: `test_s8_settings.py` S8 numeric hash `04a3776b...` -> `a1a56861...` (salt v10); `test_noise_other_pins.py` `fit_result.json` `2b373b69...` -> `ca29cbb4...`, `fit_evidence.md` `50986f5a...` -> `09566ebf...` (the isotonic `cv_brier`; probe `rev1plug.py`: with `RULE_REVISIONS["vlm"]` back at 1 the same two digests move, so the gap rule, not the revision, moves them; all 12 tables and curves byte-equal). Two runs were killed by my 590 s bound after a slot wait (`c00` of the 6-chunk split, `c05`), rerun in smaller chunks; nothing left running.
- Mutants (`.tmp/T-KWFIX/mut/run_mutants.py`, scratch copies, `mutants.log`): **8 of 8 killed**: reviewer mA, mB, mC; m11 gap back to the step, m12 gap at the upper level, m13 `CODE_VERSION` v5, m14 `POLICY_SALT` v9, m15 `RULE_REVISIONS["vlm"]` 1 (m13-m15 are also the red runs of the three identity tests).
- ruff check: "All checks passed!"; ruff format --check: "11 files already formatted" (after 4 hand fixes); mypy win32 and linux, 4 changed source files: "Success: no issues found in 4 source files" (both).
- Cleanup: `bt`, `t`, `mypyc` and the mutant copies removed (the reviewer's `mut/mA-mC` copies too, rebuilt and rerun above). Kept: `choice.py`, `s8pin.py`, `rev1plug.py`, `fr1.sh`, `lint.sh`, logs. Not mine: `scr/` (27 MB, earlier turns).

### Fix round 1 Configuration audit delta

| Value | Change | Test | Class |
|---|---|---|---|
| gap level of the isotonic map | pooled level of the two neighbour blocks (was the lower level) | `test_an_unseen_raw_in_a_gap_clears_neither...`, `test_a_raw_range_without_rows_holds...`, Hypothesis gap check; m11, m12 killed | protocol-bound (map form, no setting) |
| S7 / S8 / FIT identities | `vlm_stage.v6`, `decisions.policy.v10`, `RULE_REVISIONS["vlm"]` 2 | three identity tests; m13-m15 killed | protocol-bound / artifact-bound |
| `fit.calibration.isotonic_min_block_rows` | none (rows above corrected) | continuous fixture at 1 and 30 | configurable |

### Fix round 1 labels

- **Current status:** review 1 findings fixed: P2-1 (three identities bumped, red-first via m13-m15, re-pinned with old/new), P3-1 (gap holds the pooled neighbour level: no gap raw is absent- or present-eligible beyond monotonicity), P3-2 (continuous fixture restored at min rows 1 and 30; choice counts 3/3 isotonic under all three rules on dev rows), P3-3 (stale rows corrected), P3-4 (VLM_VERIFIER_RULES item 6, S7-vlm, implementation-notes). Tests, mutants, lint, mypy green.
- **What was already done:** this round's checks above; Part 1 and Part 2 below.
- **What the next agent must do:** re-review the delta only. PM: the refit evidence `runs/kwfix/evidence/kwfix-vlmfit` was made with the step map; test rows can fall in gaps, so its test numbers under the new rule are `not_run` (a refit reads cal test again: PM decision); the decision 552 judging of `runs/kwfix/kw-negatives-dev.csv` is still open.
- **What must not be repeated:** the 167-file run, the 8 mutants, the choice-count probe, the pin probes.

## Decision 552 refit (R-001, R-004, R-006, R-007, R-008; decisions 541, 545, 549, 552)

### Step 0 (read only; nothing copied, run or written outside this file)

- **How the fit labels a VLM keyword row (source-verified):** `fit/cal_inputs.py:536` calls `pairs.vlm_rows(calls, truth, keywords_of, roles, kind_groups, scoped)`. In `pairs.py:659-694` a keyword row takes `label_keyword(keyword, item)` from the gold answer key (`ground_truth/`); an unknown own keyword becomes absent `own_wrong_folder`. The only override is `scoped.lookup(content_id, [keyword])` (`:676`), the user-verdict table `fit.user_verdicts.file` (`fit/user_verdicts.py`, `ground_truth/user_verdicts.py`); a verdict `unsure` drops the row (`:688-690`). `fit.keyword_labels` (agent keyword labels) feeds the router fit only (`cal_inputs.py:422-454`), never `vlm_rows`.
- **Is there a valid no-code way to drop the 9 pairs? No.** The user-verdict table is the only one `vlm_rows` reads, and it is wrong for this, for two reasons:
  1. Provenance (R-007; decision 398): the table holds the user's sight verdicts (`ground_truth/user_verdicts.py:1-3`). Its import needs a `User answer (verbatim)` cell. Decision 398 accepts user verdicts only through the user's own path. An agent writing the two families' judgements there would turn silver labels into user evidence.
  2. Scope spill: verdicts are keyed on (content, folded text), with no request kind (`user_verdicts.py:59-61`). Items 10, 13 (`159.people`) and 21 (`goat`) are single-keyword concepts (`kw-negatives-dev.csv`), so the same row would also drop the own/candidate concept rows of those images (`pairs.py:676`, `words`) and the router pairs (`pairs.py:320, 441`). Decision 552 scopes the drop to the keyword map.
- **Also found:** `runs/kwfix/kw-cal.yaml` sets `storage.scratch.path` inside the removed `.tmp/worktrees/kwfix`. It extends `.tmp/worktrees/t032/.tmp/T-032D1/d1-cal.yaml`, which still exists (data root `.tmp/worktrees/t032/runs/t032d1/c-cal`). The refit overlays would go under `runs/kwrefit/` and would not edit those files.
- **Unknowns / questions (ranked):** (1) PM: approve the design below (a `src/` and profile-schema change, so a code task under its own implementation command), or choose another route? (2) Does the exclusion also cover the other kinds when both families judged a pair? Decision 552 names the keyword map only, so the design keys on the kind and the PM chooses per row.
- **Plan and finish line (after the design is built and merged):** copy `runs/kwfix/c-cal` to `runs/kwrefit/c-cal`, copying only what the fit reads and stating the GB written; overlays `runs/kwrefit/kr-cal.yaml` and `kr-fit.yaml` (scratch `.tmp/kwrefit/scr`, budgets 0); import the 9 rows; refit once in `fit` mode, counting the ledger before and after (0 calls). Done when: keyword dev rows 709 -> 700 with the excluded count at 9, ECE and Brier, the map, and the keyword cut with its test precision, Wilson interval and verdict against 0.99 are recorded; the test split is measured once; own and candidate rows are unchanged.

### Minimal design: `fit.vlm_label_exclusions` (STOP for PM; not built)

- **Key:** `fit.vlm_label_exclusions: {file: <plain name> | null}`. It is required in the example profile (`file: null`), and a block left out is refused, never defaulted (AGENTS section 5). Classed `configurable`.
- **Table** `vlm_label_exclusions.v1` (Parquet under the data root, R-030). It is imported by `python -m curation.ground_truth vlm-exclusions-import --profile P --project-root R --run-id RID --scenario SID ... --from CSV`, which reads a CSV by header. Row columns: `source_id`, `relative_path` (resolved to `content_id` through the S0 `files`, as in `user_verdicts_cli.py`), `request_kind` (`keyword` | `own` | `candidate`, fixed vocabulary), `asked` (verbatim text split with the profile separator), `decision` (for example `552`), `reason` (`gt_error_two_family_agreement`, a protocol-bound code), and `evidence_sha256` (the judge files). Each row keeps the source file's digest and row number.
- **Read:** `vlm_rows` skips a call whose (source_id, content_id, request_kind, folded asked) matches a row, counted as `excluded_ground_truth_error`. A user verdict on the same pair wins over the exclusion (the user's sight outranks agents). Router pairs and other kinds are not touched.
- **Validation and refusal:** these refuse the import, naming the row: an unresolvable path, a duplicate key, an unknown kind, an empty `asked`, `decision` or `reason`, and a missing `.parquet` for a named file. Rows that match no built row are reported as unused, with a reason, in the fit evidence (`info["vlm_label_exclusions"]`: file, digest, rows, used, unused).
- **Identity:** the table digest enters the FIT resume key. `RULE_REVISIONS["vlm"]` goes 2 -> 3, and the S7 and S8 identities do not change. Digest pins move only through the new key, and are re-pinned with old and new values.
- **Tests:** (1) an excluded keyword pair leaves the keyword key and is counted; (2) a single-keyword concept row with the same text stays (the spill case); (3) a user verdict on the same pair wins; (4)-(7) refusals: unresolvable path, duplicate, bad kind, empty decision; (8) a row matching nothing is reported unused; (9) block left out is refused and `null` means none; (10) the table digest moves the fit identity; (11) a Hypothesis property test of the CSV reader (`ci` profile); config sweep, `test_config_key_effect`, override and refusal in `test_validation.py`; mutants on the skip, the kind match and the precedence.
- **Alternative rejected:** a new origin `agent_agreement` in `user_verdicts`. It mixes agent provenance into the user table (decision 398) and keeps the kind-less key that causes the spill.

### Decision 552 refit labels

- **Current status:** STOPPED at Step 0 for the PM. No existing mechanism can drop the 9 keyword pairs without either making agent labels look like user verdicts (decision 398, R-007) or also dropping concept and router pairs for 3 of the 9. The minimal design is above.
- **What was already done:** read `pairs.vlm_rows`, `cal_inputs.load_cal_inputs`, `fit/user_verdicts.py`, `ground_truth/user_verdicts.py` and its CLI, the `kw-*.yaml` chain, and the judge and negatives files. Nothing copied, run or called (0 VLM calls; the ledger was not read).
- **What the next agent must do:** PM: approve the design (code task, `BẮT ĐẦU IMPLEMENTATION`) or choose another route; then run the plan above.
- **What must not be repeated:** this read-through; the two-family judging (`runs/kwfix/kwneg-both-present.csv` is final for decision 552).

## Results (cal side, conditional development evidence; the fit read cal test once; held-out not read; no GPU)

## Results (cal side, conditional development evidence; the fit read cal test once; held-out not read; no GPU)

Built: `fit_isotonic(..., min_block_rows)` with block pooling, gap steps and `blocks` evidence; `choose_method(..., isotonic_min_block_rows)`; new key `fit.calibration.isotonic_min_block_rows` (model, schema, example 30, `CalSettings`); fit evidence `counts.keys.<key>.isotonic_blocks` plus table `vlm_isotonic_blocks`; new module `curation/cuts.py` `at_or_above` (CUT_TOLERANCE 1e-9), used at `vlm/stage.py` keyword `verified` and at `decision/policy.py` own and candidate present cuts. Absent cuts stay exact `<=` (R-001: a tolerance there would add removals).

Refit blocks (dev; `runs/kwfix/evidence/kwfix-vlmfit/fit_result.json`; `.tmp/T-KWFIX/show.py`):

| Key | Blocks [raw range] rows/present → level |
|---|---|
| keyword (isotonic) | [0.01-0.03] 59/0 → 0; [0.04-0.07] 44/4 → 0.091; **[0.08-0.83] 50/24 → 0.48**; [0.85-0.95] 155/140 → 0.903; [0.9545-0.97] 110/105 → 0.955; [0.97-1.0] 291/288 → **0.9897** |
| own (isotonic) | [0.01-0.07] 80/1 → 0.0125; [0.1-0.9] 40/33 → 0.825; [0.9-0.96] 296/294 → 0.9932; [0.97-1.0] 415/415 → 1.0 |
| candidate (isotonic) | 7 blocks, top [0.98-1.0] 43/16 → 0.372 |

- **Keyword:** with the 282 probe negatives, raw 0.08-0.83 is 24/50 present. Each of the 7 low-raw H2 cases (raw 0.10 x5, 0.18, 0.30) now maps to 0.48 instead of 0.9048-0.9963. But even the top level, 288/291 = 0.9897, is below `fit.vlm_precision_min.keyword` 0.99, so **no dev cut reaches 0.99**: `vlm.keyword` `not_run`, and the overlay released `vlm.keyword_verification.{form,p_min}`. Most of the new absents at raw >= 0.85 (about 20) are construction negatives the model calls visible. They are probably visible sibling keywords (the pessimistic label of `CONSTRUCTION_NOTE`; assumption, no image opened).
- **Own (class effect):** the old present cut 0.8333 = 5/6 rested on a 6-row block. Pooled to 30 rows, it becomes `decision.vlm_present_p_min` **0.9932** (test 1017/1019) and `vlm_absent_p_max` 0.0125 (test recall 1072/1075). Candidate is unchanged (`not_run` / unconfirmed as in D1).
- **H2 decide `not_run`.** S7 reads `vlm.keyword_verification.p_min` as a number (`stage_settings.py:134`), and the old 0.9048 sits on the old map's scale. Without a fitted keyword cut there is no valid S7 rebind, so H2 keyword kept/removed counts were not measured. The 7 low-raw cases come from the map above, not from a run.

## Checks

- pytest (through `test_slot.py`): `test_kwfix_isotonic.py`, `test_fit_calibration.py`, `test_vlmmaptie.py`, `test_fit_cal_fits.py`, `test_vlmfit2_identity.py`: 155 passed and 2 failed, then the 2 fixtures were fixed (`STEP_RAW`, repeated raws: with 100 distinct raws every CV hold-out at the step edge fell in a gap) and `test_fit_calibration.py` exited 0.
- Part 1 state, closed in Part 2 (step 3: importers, configs sweep, digest pins, `test_config_key_effect`, `test_validation.py` ran; mutants 9 of 9 applicable killed; ruff and format clean) and re-run in Fix round 1 (below).

## Configuration audit

| Value | Path | Validation | Example/profile | Override / refusal test | Class |
|---|---|---|---|---|---|
| minimum rows per isotonic block | `fit.calibration.isotonic_min_block_rows` | `integer(min=1)` (model), schema, `_int(...,1)`, `fit_isotonic` refuses < 1 / bool / float | example 30; `runs/kwfix/kw-cal.yaml`, `kw-fit.yaml` 30 | override: `test_a_block_below_the_minimum...` (1 vs 30); refusal: `test_the_minimum_block_rows_must_be_a_positive_integer`; profile refusal seen live (`missing key`); `test_validation.py` override (5) and refusal (0, 1.5), passed (Part 2); `CalSettings` override (7) and refusal (missing, 0) | configurable |
| gap level | pooled level of the two neighbour blocks in `fit_isotonic` (Fix round 1) | n/a | n/a | `test_an_unseen_raw_in_a_gap_clears_neither...`, `test_a_raw_range_without_rows_holds_the_pooled_level...`, Hypothesis gap check | protocol-bound (map form) |
| identities | S7 `CODE_VERSION` v6, S8 `POLICY_SALT` v10, FIT `RULE_REVISIONS["vlm"]` 2 (Fix round 1) | n/a | n/a | `test_kwfix_the_verified_rule_change_moves_the_s7_stage_hash`, `test_kwfix_the_present_cut_rule_change_moves_the_s8_stage_hash`, `test_kwfix_a_vlm_shard_stored_under_the_old_isotonic_rule_is_recomputed` | protocol-bound / artifact-bound |
| cut tolerance | `curation/cuts.py` `CUT_TOLERANCE` 1e-9 | n/a | n/a | `test_a_value_one_rounding_error_below_the_cut...`, Hypothesis Platt test | safety-bound |
| gap knots | `np.nextafter(hi, +inf)` and `np.nextafter(lo, -inf)` in `fit_isotonic` (Fix round 1; was the step knot) | n/a | n/a | `test_isotonic_pools_adjacent_violators_to_their_mean` | protocol-bound (map form) |
| probe fraction, budget | existing keys | existing | `runs/kwfix/kw-collect.yaml` 0.095 / 9,960 | live: 282 sent, ledger at 9,960 | configurable |

## Labels (Part 1, superseded by Part 2 and Fix round 1)

- **Current status:** code built; the fit tests named above are green; lint/format open; refit done; keyword cut `not_run` (top level 0.9897 < 0.99); H2 decide `not_run`. STOP at the step budget.
- **What was already done:** copy, pre-count, 282 paid probe calls, red-first tests, build, refit with block evidence.
- **What the next agent must do:** fix the ruff error and format the 4 files; add the `test_validation.py` case; run the importers, configs sweep, digest pins, `test_config_key_effect` and mutants. PM/user: choose how keyword verification proceeds: (a) agent sight review of the about 20 high-raw construction negatives (R-034 `user_verdicts`), then refit; (b) a keyword precision target the user sets; (c) keep keyword verification without a fitted cut (R-004 sentinel). The own present cut also moved to 0.9932.
- **What must not be repeated:** the 282 probe calls (stored in `runs/kwfix/c-cal`; a rerun sends 0); the copy; the pre-count.
- **Noticed, not done:** router cut comparisons (`policy.py:388, 409`) have the same rounding class (S6 head versus `predict_logistic`); `fit/soft.at_cut` counts exactly; the isotonic blocks are not written into the `vlm_calibration.v1` artifact (evidence only); the main-root `configs/` lack the new key, so any profile chain that extends them is refused until merge.
