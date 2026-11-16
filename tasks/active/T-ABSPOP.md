# T-ABSPOP: fit `router.absent_p_max` and its joint check on the S6 own population

R-001, R-004, R-007; decisions 223, 226; S30, S31. Root cause and numbers: `tasks/active/T-ABSPOP-RCA.md` (scripts in the canonical `.tmp/reports/T-ABSPOP-RCA/`).

## Brief header
- **Goal:** `_absent` in `fit/router.py` cuts `absent_p_max` and runs the joint check on the own roles (`own`, `own_wrong_folder`) that S6 applies them to, with dev/test confirmation unchanged; the dependency on `present_p_min` uses an own-population limit.
- **Done check:** tests pass in the worktree; a scratch CPU refit on copies of the `routerv1-fit-3` inputs reports the own-population absent cut, its R-001 loss and wrong-folder catch per split; Configuration audit complete; docs follow.
- **Scope:** `src/curation/fit/router.py` (and `fit/cv.py` if the folds path shares the code), tests, `docs/stages/S6-router.md`, fit docs, `docs/implementation-notes.md`, this file.
- **Out of scope:** S8 `_strong` (question 6 to the user); `absent_proto_cos_max` confirmation (separate); `configs/` values (the PM refits after the merge).

## Task brief (template sections)
- **Task name:** T-ABSPOP. **Role:** implementer (high-risk fit design; two reviewers of different families follow). **Model/effort:** as assigned by the PM (not self-set). **Status:** Step 0 written, waiting for PM approval; no runtime edit made.
- **Ignored evidence paths:** `.tmp/reports/T-ABSPOP-RCA/{abspop.py,abspop.out}` (canonical tree, read only), `evidence/fit/routerv1-fit-3/` (tracked), the scratch refit under `.tmp/ap/` (Git-ignored, deleted at handoff except a small cited report).

### Research required before code (done; no external API)
No external API, model, network or provider is involved: pure project code (`curation.fit`, `curation.router`, `curation.profile`). Read in this tree: `fit/router.py`, `fit/cv.py` (`_fold_run`, `fit_router_folds`), `fit/pairs.py` roles (`:48-66`), `fit/cal_cuts.py` (`recall_cut`, `precision_cut`), `router/bands.py`, `router/run.py:416-460`, `router/settings.py:66-100`, `decision/policy.py:281-312`, `profile/reads.py:395-436`, `profile/rules.py:518`, `fit/run.py:72-85`, `docs/stages/S6-router.md`, implementation-notes T-KWLEAK and T-REFITFIX, `tasks/active/T-ABSPOP-RCA.md`, the RCA script header. `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (`find tests` found only `tests/profile/test_config_key_effect.py`, `tests/fit/{report_pin,test_report_pin,test_noise_other_pins}.py`, `tests/dedup/test_crop_off_path_pins.py`, `tests/ground_truth/test_t020b_pins.py`).

### Configuration impact
No new key, no new user value. Keys read, all existing and validated: `decision.recall_target` (absent recall rule and the allowed loss of the joint check), `router.precision_target` (the own-population present cut used as the absent limit: already read by the present cut), `fit.confirm`/`fit.confidence`/interval method, `ground_truth.min_items_per_class`, `ground_truth.seed`. Keys written: `router.absent_p_max`, `router.absent_proto_cos_max` (only through the existing overlay). The own-population present cut is computed inside the fit and never written or typed. `RULE_REVISIONS["router"]` 3 to 4 is a protocol-bound counter. No retained literal in the changed path other than the existing `EPS`.

## Step 0

### Class sweep (every S6 band input; confirmed with the line)
| Input | Fit (population) | Applied at (population) | Verdict |
|---|---|---|---|
| `absent_p_max` | `router.py:395-396,418` all concept rows; joint `:397-412,426-436` all-row p cut on `own` pairs | `bands.py:44-52`, `run.py:441`: own pair (`p_own`); S8 `policy.py:306-310` own pair `r.p_present` | **mismatch: this task** |
| `absent_proto_cos_max` | `router.py:397-401,421` role `own` only | own pair `proto_cos_own` | matches (confirmation failure is out of scope) |
| `present_p_min` | `router.py:374-383` all concept rows | `bands.py:40` own pair AND `policy.py:286-290` a CANDIDATE `p_present` | mixed on both sides: own band = this population mismatch, S8 = question 6 to the user. Not changed here; its stored sentinel is untouched |
| `candidate_p_min` | `router.py:462-479` candidate rows | `run.py:517` candidate `pv` | matches |
| `keyword_present_p_min` | `router.py:482-497` own keyword roles | `bands.py:68-72` | matches (T-REFITFIX) |
| `RouterSettings.mid` / `priority()` | n/a (average of the two cuts, `settings.py:153-155`, `bands.py:56-65`) | VLM queue order | inherits both cuts; changes with the absent cut, ordering only |
Also found: the profile rule `router_bands` (`rules.py:518`, `router/settings.py:93-96`) refuses `absent_p_max >= present_p_min` whenever `present_p_min` is numeric.

### Unknowns and failure modes
1. **The RCA own-only number (0.8738) was cut without the `limit`.** `recall_cut(limit=...)` keeps the cut strictly below the present cut (`cal_cuts.py:147`). The own-population present cut was 0.6271 (RCA table), so the cap binds and the absent p cut becomes the largest observed own dev p below it (about 0.62). The RCA joint-check numbers (0.02-0.05% loss, 68-75% catch) are therefore for a cut the fit cannot return; they must be re-measured. Direction: a lower p cut never loses more present pairs, but the catch can only fall.
2. **The own-population present cut is unconfirmed on test** (6050/6126 = 0.9876 < 0.99), so `precision_cut` returns no value for it. The cap must be the dev-only loosest cut (`loosest_cut(cut_curve(dev_own), precision_target)`), the same stand-in `fit/cv.py:161-167` already uses per fold ("whether or not the held-out fold confirmed it"). If no dev cut reaches the precision on the own population: `not_run` with the reason, never a typed fallback.
3. **Cap vs the adopted mixed `present_p_min`.** If `present_p_min` is later adopted from the mixed population (0.6058) while the absent cut is about 0.62, the loader refuses (`rules.py:518`) and the overlay restores. Guard: limit = min(own-population dev present cut, `present.values["router.present_p_min"]` when that result is FITTED). Never looser than either.
4. **Two signals may become one in practice.** With the cap at the present cut, "p <= absent cut" is nearly "p is not present", so the prototype cosine does the work (as the RCA saw). R-001 is still met formally (two signals, each alone and jointly within `1 - recall_target`, jointly confirmed), and the cut VALUE rises from 0.0213 to about 0.6 by design; the guard (allowed loss, confirmation, joint check) is not loosened. I will state this in the report and the docs. Not a design change without the PM.
5. **Folds path** (`cv.py`): `_fold_run` builds a stand-in present result (`:161-168`) and `fit_router_folds` forces `absent` to `not_run` unless the pooled present is confirmed (`:363,378,418`). With the limit computed inside `_absent` both become dead and would block the absent measurement while `present_p_min` is a sentinel.
6. **Pins:** report-hash pins (`test_fit_cv_evidence`, `test_report_pin`) may move because the absent note text and counts change; I will re-pin only with an explained delta (T-REFITFIX did the same).
7. **Joint-check population:** present pairs are all `own` role, so the joint loss count is unchanged by the role set; the prototype cut stays fitted on `own` only (`absent_proto_cos_max` is out of scope and including `own_wrong_folder` proto values would change its observed-value set).
8. Hooks/CI: `RULE_REVISIONS` is read by `fit/run.py:127-129`; no CI file reads the router revision. Disk: the scratch data copy is large (see question 3).

### Questions (ranked, each with my proposed answer)
1. **Cap policy:** keep limit = min(own-population dev present cut, adopted `present_p_min`) as designed, and report in the experiment the uncapped cut next to it as a diagnostic only? **Proposed: yes.** If the capped p cut turns out to sit within a hair of the present cut (the p signal vacuous), I report it and adopt nothing different; dropping the cap is a follow-up for the PM/user (it needs the band overlap rule to hold when `present_p_min` becomes numeric).
2. **Folds path:** remove the stand-in and the `present_ok` gate, so the folds scope measures absent on the own population like the split scope? **Proposed: yes** (they encode the old dependency on a confirmed mixed present cut; `test_fit_cv.py` expectations on that gate change and are listed).
3. **Experiment data:** copy `data/t022b-cal` (2.9 GB: `registry`, `review`, `shards`, and the `ground_truth` scenarios of `.tmp/T-ROUTERV1/scenarios.txt`) to `.tmp/worktrees/tabspop/.tmp/ap/data/` as T-REFITFIX did (approved then), run the built `python -m curation.fit --router` with a scratch profile on a scratch project copy, delete the copy at handoff? **Proposed: yes**; if free disk is below 6 GB I stop and report.
4. **Prototype cut and `absent_*` adoption:** leave `absent_proto_cos_max` untouched; after the refit `absent` will likely stay `not_run` (test recall 0.9617 < 0.98), so the overlay writes no absent value. I report the per-split cut/loss/catch from the built function's inputs (a diagnostic call on the same rows, since a `not_run` result carries no metrics). **Proposed: yes.**
5. **No new key:** the own-population present limit is computed inside the fit and not written, so the brief's "new key => stop" does not trigger. Confirm that a derived, unwritten cut is acceptable. **Proposed: yes.**

### Pre-mortem (how this fails, and the guard)
| Failure | Guard / test |
|---|---|
| Candidate rows (115k, 97% absent) still move the absent cut (a leftover use of `concept`) | test: add 10k candidate rows with extreme p, cut identical (candidate immunity) |
| Joint check keeps the all-row p cut while the cut is own-only | test: the joint loss is computed with the returned own p cut (mutant: restore the all-row cut) |
| Cap lets absent overlap present, or a loader refusal after a mixed present is adopted | test: absent < own dev present cut; with `present.values` numeric and lower, absent < that |
| Present sentinel makes absent `not_run` again | test: `present` = `not_run`/`unconfirmed` result and absent still returns a cut |
| Absent adopted with p alone losing more than allowed | existing recall rule on own roles + joint check; test: loss per signal and jointly within `floor((1 - recall_target) * n + EPS)` on both splits |
| Resume replays the old cut | `RULE_REVISIONS["router"]` 4; test pins the integer and that the stage hash changes |
| Folds scope diverges from the split scope | one `_absent` for both; fold test with a sentinel present |
| `own_wrong_folder` rows lack a proto and are silently dropped from the p points | p points use ALL own roles (not filtered by proto); proto points keep the `own` + proto filter; test with a wrong-folder row without proto |
| Tiny own negative class (`< min_items_per_class`) | `small_reason` on the own points + existing `no_own_population_negatives`; test: refusal text |
| I "improve" the catch by loosening a bound | no change to `recall_target`, EPS, `confirm`; mutants check the guards bite |

### Plan and finish line
1. Tests first (red): own-roles cut, candidate immunity, joint with own p cut, cap (min with adopted present), sentinel-present measurability, small-class refusal, wrong-folder row without proto, revision bump, folds path (no gate), regression on the fit-2 row shape (own 6259/6050, wrong-folder 302/374, candidate 57k, synthetic scaled-down distribution with the same role mix).
2. Edit `fit/router.py` (`_absent`: own points, own-population dev present limit as a small pure helper, min with the adopted present; notes and counts report the role set and the joint catch), `fit/cv.py` (drop stand-in and gate), `fit/run.py` (`router` 4 + comment).
3. Docs: `docs/stages/S6-router.md` fit paragraph, fit docs (`rg` for `absent_p_max` in docs/), implementation-notes `T-ABSPOP` section.
4. Targeted mutants (3-10) on the changed lines, on a scratch copy.
5. Scratch CPU refit (questions 3, 4); report own-population absent cut (capped and uncapped), loss and wrong-folder catch per split, joint check, overlay writes and reload.
6. `ruff check`, `ruff format --check`, `python -m mypy` (no path), the tests listed in the brief (configs sweep `rg -l "configs/" tests`, `test_config_key_effect`, digest/pin suites, every test importing `curation.fit.router`, `fit.cv`, `fit.run`), all through `test_slot.py`.
**Finish line:** new tests fail on the base and pass on the change; mutants killed; mypy clean; the refit report as above; the Configuration audit table filled; the scratch data deleted; nothing in `configs/`, `evidence/`, `data/` touched.

## Steps
1. Code: `fit/router.py` gains `AbsentCuts`, `own_present_limit`, `_signal_counts`, `absent_cuts` (own roles, cap = min(own-population dev present cut, adopted present_p_min)); `_absent` wraps it. `fit/cv.py`: stand-in and `present_ok` gate removed; `fit/run.py` router 4. Module docstring updated.
2. Tests: new `tests/fit/test_abspop_fit.py` (19 tests); changed `test_fit_cv.py::test_absent_does_not_wait_for_a_confirmed_present...` and re-pinned `test_fit_cv_evidence.py::test_default_router_report_bytes_match_prechange_evidence` (verified before: old code gave `not_run` "present_p_min is not fitted" in that world; new code fits absent, so one new table file `curve_router.absent.parquet`, changed `fit_evidence.md`/`fit_result.json`, the other six files byte-equal).
3. Mutants (11, scratch copy via `pytest -o pythonpath=<scratch src>`; the first run used the wrong path and all 11 "survived": rerun is the valid one): all KILLED (list below). Docs: `docs/stages/S6-router.md`, `docs/implementation-notes.md` (T-ABSPOP).
4. Experiment: `.tmp/ap/diag.py` (rows rebuilt as `curation.fit` does, scratch data copy) and the real CLI refit `abspop-exp-1` on a scratch project copy; scratch project and data copy deleted.

## Experiment (scratch CPU, built code; reports kept: `.tmp/ap/{diag.out,abspop-exp-1.out,abspop-exp-1.fit_evidence.md,abspop-exp-1.fit_result.json}`)
Inputs: 14 scenarios of `.tmp/T-ROUTERV1/scenarios.txt`, keyword labels `t022d-kw-v1-20261114-1`, concept labels `t-noise-kw-1`, profile chain cell/score/base-adopt on the scratch copy of `data/t022b-cal` (2.9 GB, copied, deleted). recall 0.98, precision 0.99, `point_estimate`, Wilson 0.95. Concept head test ECE 0.0184 (ok). Own pairs: dev 6259 present + 302 wrong-folder, test 6050 + 374; candidates dev 57125, test 57747.
| | dev | test |
|---|---|---|
| own-population present limit (dev cut, no test confirmation asked) | 0.6271 | |
| `absent_p_max` (capped) 0.606281; p alone loses present own pairs | 28/6259 = 0.45% [0.31%, 0.65%] | 0/6050 [0, 0.06%] |
| `absent_proto_cos_max` 0.781114 (unchanged, not confirmed) present kept | 6138/6258 = 0.9808 | 5818/6050 = 0.9617 (< 0.98) |
| joint loss of present own pairs (R-001), allowed 125 / 121 | 0/6258 [0, 0.06%] | 0/6050 [0, 0.06%] |
| wrong-folder own pairs caught by p alone | 240/302 = 79% [75%, 84%] | 297/374 = 79% [75%, 83%] |
| ... by the prototype alone | 237/302 = 78% [74%, 83%] | 259/374 = 69% [64%, 74%] |
| ... by both (the joint check) | 212/302 = 70% [65%, 75%] | 234/374 = 63% [58%, 67%] |
| own pairs strictly between the cut and the cap | 0 of 6561 | 1 of 6424 (absent) |
| old all-row cut 0.0213: caught by both | 116/302 = 38% | 125/374 = 33% |
| uncapped own cut 0.8738 (diagnostic, not returned): by both / joint loss | 226/302 = 75% / 1 | 253/374 = 68% / 3 |
**Independence of p under the cap (stated plainly, as asked):** p is a real signal (79% of wrong-folder own pairs, 0.45% / 0% of correct ones lost) but not independent of the prototype (jointly 70% / 63% against 62% / 55% if independent), and under the cap its cut IS the own-population present edge: the band where p would add room beyond "not present" is empty (0 / 1 own pairs), so on the pairs in between the prototype alone decides. The cap, not the recall rule, sets the cut (0.6063 against the uncapped 0.8738). The p signal is not vacuous; the cap leaves it little room. Nothing was loosened.
**CLI refit `abspop-exp-1` (exit 0):** calibrator fitted; present unconfirmed (test 6151/6282); **absent `not_run`: "absent_proto_cos_max 0.781114 is not confirmed on test"** (before: "present_p_min is not fitted"); candidate and keyword_present unconfirmed (as in T-REFITFIX). Overlay: 2 values written (`router.calibrator.{kind,artifact}`), reloaded without a refusal; no `absent_*` value written.

## Mutants (targeted, on a scratch copy of `src`; command `.tmp/ap/mut.py`, tests `test_abspop_fit.py`, `test_fit_cv.py`, `test_fit_cal_fits.py`)
| id | change | result (first failing test) |
|---|---|---|
| m1 | candidate rows enter the own rows | KILLED (fit-2 shape) |
| m2 | cap = max instead of min of own and adopted present | KILLED |
| m3 | cap ignored (`limit=None`) | KILLED |
| m4 | joint check ignores the p cut | KILLED |
| m5 | own present limit at precision 0 | KILLED |
| m6 | prototype cut on both roles | KILLED (survived until the 0.535 wrong-folder-prototype test was added) |
| m7 | `between` count inclusive | KILLED |
| m8 | joint boundary `>` to `>=` | KILLED (survived until the joint-equals-allowed test was added) |
| m9 | `RULE_REVISIONS["router"]` back to 3 | KILLED |
| m10 | folds pass a placeholder present | KILLED (survived until the spy test was added) |
| m11 | p_cut reason ignored | KILLED (survived until the lowest-observed-limit test was added) |
The new tests cannot run on the base (`AbsentCuts` does not exist there): red by import.

## Commands and results (all pytest through `tools/agent-workflow/test_slot.py`, `-n 2`, base temp `.tmp/ap/tmp` made by `purge_tmp.py base-temp create`, now removed)
- `tests/fit` (before the new tests): 778 passed, 2 failed (the two expected, now updated). Final: the 48 files of the sweep (`rg -l "configs/" tests`, every test importing `curation.fit.router/cv/run`, `fit_router`, `RULE_REVISIONS`, plus `tests/profile/test_config_key_effect.py`, `tests/fit/{test_report_pin,test_noise_other_pins}.py`, `tests/ground_truth/test_t020b_pins.py`, `tests/dedup/test_crop_off_path_pins.py`; list in `.tmp/ap/testlist.txt`): **1576 passed, 6 skipped** (294 s). `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree.
- `ruff check src tests`: "All checks passed!". `ruff format --check src tests`: "579 files already formatted". `python -m mypy` (no path): "Success: no issues found in 505 source files".
- `not_run`: no GPU, model, server, provider or network call was made (none allowed); the canonical `configs/`, `evidence/`, `data/` were never written (git status: only the 8 files below).

## Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| absent recall rule population/allowance | `decision.recall_target` | existing `CalSettings` | `configs/curation.example.yaml` | override: `test_a_joint_loss_equal_to_the_allowed_count_passes_and_one_more_refuses` (0.9 vs the world, `cal_values`), fit-2 shape test uses 0.98; refusal: existing `tests/fit/test_fit_settings.py` | Configurable (unchanged) |
| own-population present limit (the cap) | `router.precision_target` | existing `CalSettings` (asserted non-null) | example profile | override: `test_the_absent_p_cut_is_the_recall_rule_on_the_own_pairs_...` (0.9), `test_a_fit_2_shaped...` (0.99), `test_a_limit_at_the_lowest_observed_value...` (0.85); refusal: `test_no_dev_cut_reaching_the_precision_target_refuses_with_the_reason`, existing settings tests | Configurable (unchanged); the limit is derived, never written |
| adopted `router.present_p_min` as a second cap | `router.present_p_min` (fit result value) | profile rule `router_bands` | sentinel in the example | override: `test_the_absent_cut_is_capped_by_an_adopted_present_cut...`; refusal: `test_absent_is_measured_while_present_stays_a_sentinel_or_unconfirmed` | Configurable (unchanged key) |
| min items per class for the own p points | `ground_truth.min_items_per_class` | existing | example | `test_too_few_own_absent_pairs_refuse_naming_the_cut` (5), existing no-own-negatives tests | Configurable (unchanged) |
| confirmation rule, interval | `fit.confirm`, `ground_truth.intervals.*` | existing | example | existing `test_fit_cv*`, `test_fit_soft_cuts` | Configurable (unchanged) |
| fit-rule revision | `RULE_REVISIONS["router"]` = 4 | `fit/run.py:127-129` | n/a | `test_the_rule_revision_is_bumped...`; existing stage-hash tests (`test_fit_cal_fits.py:422`) | protocol-bound |
| role set `CONCEPT_OWN_ROLES`, `KIND_OWN` for the prototype cut | `fit/pairs.py` | n/a | n/a | `test_candidate_rows_cannot_move...`, `test_the_prototype_cut_keeps_its_own_population...` | protocol-bound |
| literals added | `1 - recall_target` form and `EPS` reused; no numeric literal added; `own_present_limit` has none | | | | none |
Ignored settings: none; hidden defaults: none; no new key, so no example-profile edit.

## Worker log
- Step 0 written (about 22 tool calls); approved by PM with two additions (independence statement, delete the copy): both done above.
- Built in 5 steps (code, tests, mutants, docs, experiment); one wrong turn recorded: the first mutant run all "survived" because pytest's `pythonpath = ["src"]` is rootdir-relative and loaded the worktree `src`; fixed with `-o pythonpath=<scratch src>` and rerun.
- Edge noticed while testing: if the own-population present limit equals the lowest observed dev p (a population with very high precision at its loosest cut), the p cut has no observed value below it and `absent` is `not_run` with that reason (`test_a_limit_at_the_lowest_observed_value...`), never a typed fallback.

## Handoff
- **Current status:** implementation, tests, mutants, docs and the scratch refit done in the worktree; uncommitted (workers never commit); two reviewers of different families are the next step.
- **What was already done:** `fit/router.py` (`absent_cuts`, `own_present_limit`), `fit/cv.py`, `fit/run.py` (router 4), `tests/fit/test_abspop_fit.py` (new), `test_fit_cv.py`, `test_fit_cv_evidence.py`, `docs/stages/S6-router.md`, `docs/implementation-notes.md`, this file; scratch data deleted.
- **What the next agent must do:** review (correctness of the cap = min(own dev present cut, adopted present_p_min), the folds change, the re-pin, the independence statement); the PM refits after the merge (expect `absent` `not_run` on `absent_proto_cos_max`) and decides questions 6 (S8 `_strong`/`present_p_min` population) and the prototype cut.
- **What must not be repeated:** the all-row `_points(concept, p, DEV/TEST)` in `_absent`; mutant runs with `pythonpath` left at the worktree `src`; copying the 2.9 GB data again (the numbers are in `.tmp/ap/diag.out`).
- **Noticed, not done:** `present_p_min` still cut on the mixed population and used at S8 `_strong`; `absent_proto_cos_max` test recall 0.9617 < 0.98 keeps `absent` `not_run`; `priority()`/`mid` shift with the new absent cut (queue order only); `ground_truth.silver.families` has no entry for the embedding model (warning only).
- **Changed files:** `src/curation/fit/{router,cv,run}.py`, `tests/fit/{test_abspop_fit,test_fit_cv,test_fit_cv_evidence}.py`, `docs/stages/S6-router.md`, `docs/implementation-notes.md`, `tasks/active/T-ABSPOP.md`.

## Review (Opus)
Step 0 (read-only, continued): unknowns: does any path feed candidates or a stale cap into `_absent`; are the signals independent; do the tests bite. Plan: read the diff, `cal_cuts`, `cv.py` folds loop, `overlay.merge`, `rules.py:518`; one probe, 3 mutants, 2 old-code spot checks on scratch copies. Finish line: findings with evidence and a verdict.

**Verdict: FAIL** (one proven P2, F1).

| id | sev | file:line | finding |
|---|---|---|---|
| F1 | P2 | `src/curation/fit/router.py:478-481` (with `fit/overlay.py:208-218`, `profile/rules.py:518-522`) | The cap ignores a `router.present_p_min` that the profile already holds from an earlier run. `merge` keeps an old key when its owner ran on other scenarios. This run's `present` is unconfirmed (`values` is `{}`), so the cap is only the own cut, `absent` is adopted above the stale present value, and on reload `router_bands` refuses and restores. On the base this could not happen: `absent` was `not_run` without this run's present. **Repro:** `.tmp/tabspop-review/test_probe_stale_present.py`: `own_world()` with `NO_PRESENT`, then `Previous(present_p_min=0.25` from scenario A`)`, then `merge(..., ["scenario-B"])`. **Observed:** merged `{present_p_min 0.25, absent_p_max 0.3}`, nothing released. **Expected:** absent stays below every `present_p_min` the merged profile will hold, or it is `not_run` with a reason. **Minimal fix:** when this run does not adopt present, pass the profile's current numeric `router.present_p_min` into `_absent` as a third cap (limit = min of the three, name it in `limit_source`). Otherwise return `not_run` naming the stale key. Add the probe as a test. The folds path has the same gap. |
| F2 | P3 (user decision, not blocking) | `configs/curation.example.yaml:432`, `router/run.py:365`, `fit/pairs.py:341` | The signals are not independent by construction. The concept head's features include `proto_cos`, which for an own pair is the same `proto_cos_own` that `absent_proto_cos_max` thresholds. So p is partly a function of the second signal. This is older than this diff (T-022b), and the measured correlation (70%/63% joint against 62%/55% if independent) agrees. The joint check bounds the joint loss empirically (0/6258, 0/6050), but R-001's literal "two independent signals" is not met. The task file's independence statement leaves out the shared feature. Impact today is limited: `absent` maps to `no_match`, not `reject`, and `absent` stays `not_run` on the proto confirmation. **Needs a user decision:** either accept "two signals with a confirmed joint-loss bound" as R-001 for `absent`, or take the absent p signal from a head without `proto_cos`. |
| F3 | P3 | `tests/fit/test_abspop_fit.py` (cap source `router.py:471`) | Mutant x1 (`own_present_limit(s, test)` in place of `dev`) SURVIVED all 85 tests of `test_abspop_fit`, `test_fit_cv` and `test_fit_cal_fits`. No test pins that the cap is dev-only (test leakage, R-004). **Fix:** add a world whose test own points have a different loosest cut than dev, and assert that `got.limit` is the dev one. |
| F4 | P3 | `docs/stages/S6-router.md:31` | "it caught 33-45% of the wrong-folder own pairs" mixes two numbers: p alone caught 37-45% and the joint check 33-38% (RCA). State which one. |

Checks 1-5: (1) **pass.** Every list in `absent_cuts` derives from `own` (`CONCEPT_OWN_ROLES` = own, own_wrong_folder, `pairs.py:64`), the joint check uses `has_proto` with `p_cut.value`, and folds call the same function (`cv.py:161`). (2) **pass**, except F2. `recall_target`, `EPS`, `confirm`, the joint allowance and the proto confirmation are unchanged, and nothing is loosened. (3) **fail, F1.** Within one run the cap holds, because `UNCONFIRMED` present carries no values (`cal_cuts.py:88-97`). The derived limit is never written, and each uncomputable case returns a `not_run` text. (4) **pass.** Each fold's `_absent` still needs proto, joint and test confirmation. The shipped absent is capped below the shipped present, and that is the only present value folds can write. The pooled out-of-fold check covers p recall only, as before this diff. (5) **pass.** Spot checks on scratch copies: base `cv.py` fails `test_the_folds_scope_needs_no_confirmed_present_for_absent`, and base `router/cv/run.py` fails `test_default_router_report_bytes_match_prechange_evidence` and `test_absent_does_not_wait_for_a_confirmed_present...`. The re-pin is justified (new table file and report bytes, six files unchanged). The diff has no out-of-scope or script-made edit, and the docs match the code apart from F4.
Review mutants (scratch `src` copies, `-o pythonpath=<scratch>`, verified by the kills): x1 cap from test points: SURVIVED (F3); x2 joint `<=` to `<`: KILLED (`test_the_joint_check_counts_present_losses_with_the_own_p_cut`); x3 test p points from every concept row: KILLED (`test_candidate_rows_cannot_move...`). `not_run`: full suite (not allowed), lint and mypy (not re-run: same bytes). Kept: `.tmp/tabspop-review/{test_probe_stale_present.py,mkmut.py,runmut.sh}`; scratch copies deleted.

## Fix round 1 (fresh builder after the machine restart)
Step 0: unknowns: does the stopped builder's partial diff cover F1 (split and folds) and the class sweep. Plan: keep the code hunks that verify, add the missing tests (F3, wiring), write F4 and decision 247 in the docs, run the sets, 5 mutants. Finish line: probe test bites (mutant x2 = the `a383c5b` behaviour killed), x1 killed, sets green, lint clean.

**Partial diff, per hunk:** `cal_settings.py` (`held_present_p_min`, `held_absent_p_max`, their `*_problem` texts, `_held_cut`; read from the router block of the merged profile): **kept**, verified. `router.py` `absent_cuts` (third cap, `min(caps)`, an unreadable held value gives a `not_run` text): **kept**. `router.py` `keep_bands_ordered` and its call in `fit_router`: **kept** (the class sweep); one missing test added. `tests/fit/test_abspop_fit.py` (+120): **kept**, finished (import order, `/` in `cuts` for mypy, the wiring test). Docs: written this round.

**F1:** split and folds both reach `absent_cuts` through `_absent` (`cv.py:161`), so one change covers both; `test_the_folds_scope_caps_every_fold_by_the_held_present_cut` pins the folds path. Probe test `test_the_probe_a_held_present_cut_survives_the_merge_and_absent_stays_below_it` (the merge keeps 0.25, absent must be below it; it was 0.3 on `a383c5b`). **F3:** `test_the_cap_is_computed_from_dev_points_only`. **F4 and decision 247:** `docs/stages/S6-router.md` (separate rates, held cap, shared-input statement citing decision 247) and `docs/implementation-notes.md` (Fix round 1 bullet); no code for 247.

**Class sweep (cuts ordered against another key):** `router_bands` (`profile/rules.py:518`) is the one such rule I found in the router and fit scope. (1) `absent_p_max` < `present_p_min`, absent side: bound = adopted this run, else held, plus own limit; split and folds: **fixed** (`absent_cuts`). (2) same pair, present side (a new present at or below a held absent): **fixed**, `keep_bands_ordered` returns `not_run` with the reason. (3) a new absent at or above a held present when present is not adopted: covered by (1) and re-checked in `keep_bands_ordered`. (4) `candidate_p_min`, `keyword_present_p_min`, `absent_proto_cos_max`, `vlm_*`: no ordering rule against another key found by grep in `profile/rules.py`, so nothing to bound. Not checked: profile rules outside fit/router.py and fit/cv.py beyond that grep.

**Tests (all through test_slot, `-n 2`, base temp `.tmp/T-ABSPOP/`):** `tests/fit tests/profile tests/router`, run on the code before the last test additions: `2974 passed, 2 skipped in 635.72s`. After the additions: `test_abspop_fit.py test_fit_cv.py test_fit_cv_evidence.py`: `62 passed`. `test_config_key_effect` is `tests/profile/test_config_key_effect.py` (inside the profile set). No test named digest-pin, `test_evidence_hash_scopes`, `test_json_depth` or a configs sweep exists (find over `tests/`). `ruff check`: `All checks passed!`; `ruff format --check`: `33 files already formatted` (`src/curation/fit`, `tests/fit/test_abspop_fit.py`). `mypy src/curation/fit tests/fit/test_abspop_fit.py`: 1 error, `Module "curation.fit.cv" does not explicitly export attribute "_absent"`, from `cv_module._absent`, which is already in `a383c5b` (line 242 there); left.

**Mutants (scratch: `router.py` plus a loader `mutplug.py` and `runner.py`, kilobytes; tests `test_abspop_fit.py`):** x1 cap from test points: KILLED (`test_the_cap_is_computed_from_dev_points_only`); x2 held present cap ignored: KILLED; x3 `held_absent_p_max >= new_present` to `>`: KILLED; x4 `new_absent >= held_present_p_min` to `>`: KILLED; x5 `keep_bands_ordered` not called: SURVIVED the first test set, then KILLED by `test_the_router_fit_applies_the_band_order_guard_to_its_results` (a labelled double replaces the guard with a marker).

**Configuration audit:** no new key and no literal added; the held values are read from the existing `router.present_p_min` and `router.absent_p_max`; the override tests (held 0.25 against none) and the refusal test (unreadable held value) are in `test_abspop_fit.py`. **Disk (decision 250):** no copy of `data/`, `models/` or a worktree; no copy over 50 MB; mutant scratch is kilobytes; the round's total scratch was 843 MB, almost all pytest base temps of the 2974-test run under `.tmp/T-ABSPOP/` (not copies), all deleted, as are the stopped builder's `.tmp/ap/{mut,tmp}` (3.7 MB) are deleted; kept `.tmp/ap/{diag.out,abspop-exp-1.*}`. **not_run:** scratch refit (not allowed this round). **Noticed, not done:** the mypy error above.
