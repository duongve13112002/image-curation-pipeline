# T-REFIT-KW: refit the router heads after T-KWLEAK (CPU)

Decisions 210, 223, 226; R-004, R-007. After T-KWLEAK (`5f2c6fb`) the fitted router values in `configs/curation.dev.fitted.yaml` come from the leaky fit `routerv1-fit-1`.

## Brief header
- **Goal:** rerun the router fit of `routerv1-fit-1` (same inputs, same labels) with the merged code: keyword head without `is_own`, wrong-folder own rows, refusal `no_own_population_negatives`; record the new values and evidence the way the fit tool writes them.
- **Done check:** the fit run ends with its documented exit code; its evidence under `evidence/fit/<run>/` and the generated block of `configs/curation.dev.fitted.yaml` are written by the tool (never by hand); a comparison table old vs new for `router.calibrator.*`, `router.keyword_present_p_min`, `router.present_p_min`, `router.candidate_p_min` and the new own-population negative counts; `concepts.health.min_coherence` stays 1.0 (PM decision pending user review).
- **Scope:** the fit command, `configs/curation.dev.fitted.yaml` (tool-written only), `evidence/fit/<new run>/`, `runs/fit/<new run>/`, this file; scratch under `.tmp/T-REFIT-KW/`.
- **Out of scope:** source edits; GPU; model or provider calls; any other fit key than the router keys.

## Step 0
**Read (no edit):** `evidence/fit/routerv1-fit-1/` (evidence + result), `tasks/active/T-ROUTERV1.md` (its command, labels, scratch profile chain), `src/curation/fit/{__main__,run,overlay,router}.py`, `python -m curation.fit --help`, `docs/implementation-notes.md` T-KWLEAK/T-HEALTHFIT.

**Command (the T-ROUTERV1 adopt command, same inputs and labels; PID recorded by a launcher):**
`PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src CUDA_VISIBLE_DEVICES=-1 TEMP=TMP=.tmp/T-REFIT-KW/tmp .venv/Scripts/python.exe -B -m curation.fit --profile .tmp/T-REFIT-KW/cell.yaml --project-root . --run-id routerv1-fit-2 --overlay configs/curation.dev.fitted.yaml --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <the same 14 ids>`
- Profile: scratch `.tmp/T-REFIT-KW/cell.yaml` (copy of `.tmp/T-ROUTERV1/{cell-adopt,score-adopt,base-adopt}.yaml`, scratch path moved, `extends` the committed `configs/curation.dev.fitted.yaml`, `storage.data_root: data/t022b-cal`). Not committed; no edit of `configs/`.
- Run id: `routerv1-fit-2` (new: `routerv1-fit-1` keeps its evidence; a reused id would strand the keys that cite it, `overlay.py:219`).
- Gate: `run_approval_gate.py check --run routerv1-fit-2 --profile <cell.yaml>`. The run guide does not mention it (no match in `docs/run-guide.md` or `docs/`); T-ROUTERV1 got `REFUSED: no approval manifest` and continued under decisions 172/220. I will NOT continue past a REFUSED on my own: I report it and wait.

**Which keys it writes:** `--router --router-only` runs the router shard alone (`run.py:282-306`: no technical, health, dedup shard). The overlay merge replaces only adopted keys and releases a key only when its own experiment ran again on the same scenarios and did not adopt it (`overlay.py:189-214`). `concepts.health.min_coherence` (1.0, owner health) is never touched: health does not run. Keys it may write: `router.calibrator.{kind,artifact}`, `router.keyword_present_p_min`, `router.candidate_p_min` (`router.present_p_min`, `absent_*` stay sentinels: decision 223). Also writes `data/t022b-cal/router_calibrator.json` (overwritten; old copy to `.tmp/T-REFIT-KW/pre/` first, with the overlay).
- **Risk:** a refusal (`no_own_population_negatives`, or an ECE miss) is a result, exit 0, not an error: the router experiment is then `not_run`/unconfirmed and the overlay RELEASES the old router keys (calibrator, candidate, keyword cut) back to sentinels. That is the tool's own, documented behaviour; I report it, never restore by hand (the pre copy lets the PM decide).

**Outputs:** `evidence/fit/routerv1-fit-2/{fit_evidence.md,fit_result.json}`, `runs/fit/routerv1-fit-2/` (Git-ignored tables), the generated block of `configs/curation.dev.fitted.yaml`, `data/t022b-cal/router_calibrator.json`. Exit 0 = finished, 2 = refusal.

**CPU estimate:** the same rows plus the wrong-folder own rows: T-ROUTERV1 took about 7 min per fit; expect 7-15 min, one job, CPU only. `gpu_preflight`: not applicable (CPU-only fit, no model loaded).

**Unknowns:** (1) whether `no_own_population_negatives` fires on the wrong-folder rows (the experiment says the counts should pass); (2) keyword ECE was 0.0497 vs bound 0.05 before: it can refuse the calibrator; (3) gate REFUSED.

**Questions (ranked):** 1. Gate: it will say REFUSED (no manifest, as in T-ROUTERV1). Proceed under decisions 172/220 as before, or will the PM record a manifest? Proposal: proceed as T-ROUTERV1 did, since the profile only extends the committed fitted file. 2. Accept that a refusal releases the old router keys (tool behaviour)? Proposal: yes, report; the pre copy stays.

**Plan:** (1) setup scratch profile, pre copies, hashes; (2) gate check; (3) the one fit job; (4) read `fit_result.json`, overlay diff, tables; (5) report old vs new, clean scratch.
**Finish line:** exit 0 with `fit_result.json`; overlay diff limited to router keys and `fitted.*`; `min_coherence` still 1.0; the comparison table in this file.

## Worker log
1. Setup: scratch profile chain `.tmp/T-REFIT-KW/{cell,score,base}.yaml`, `pre/` copies (overlay sha256 `23f4c6e4...`, `router_calibrator.json` `5b799616...`). Gate `check --run routerv1-fit-2`: `REFUSED: no approval manifest routerv1-fit-2.json: record it after the user approved the profile` (manifest only; proceeding per PM, PM decision pending user review). Launched the one fit job (launcher PID in `.tmp/T-REFIT-KW/fit.pid`).
2. Fit job `routerv1-fit-2` (PID 24376, CPU, one job) ended **exit 2** at the overlay write: `refused: the fitted values do not load back from curation.dev.fitted.yaml (file restored): ... configs/curation.dev.fitted.yaml:95: fitted.records[0].evidence: 'router.calibrator.artifact' was fitted but is not listed in fitted.keys [cross]`. The tool restored the overlay: sha256 of `configs/curation.dev.fitted.yaml` (`23f4c6e4...`) and of `data/t022b-cal/router_calibrator.json` (`5b799616...`) equal the `pre/` copies; `git diff --stat configs/` is empty; `concepts.health.min_coherence` still 1.0 (health did not run). The evidence `evidence/fit/routerv1-fit-2/{fit_evidence.md,fit_result.json}` and `runs/fit/routerv1-fit-2/` were written (untracked).

## Result (from `evidence/fit/routerv1-fit-2/fit_evidence.md`)

**Every router experiment is `not_run`**: `router.calibrator`: "keyword head: test-split ECE 0.0625 (interval [0.0600, 0.0651]) fails fit.calibration.ece_max 0.05 by the `point_estimate` rule"; present, absent, candidate, keyword_present: "the calibrator was not fitted: ..." (same reason). `no_own_population_negatives` did NOT fire.

| Key | Old (`routerv1-fit-1`) | New (`routerv1-fit-2`) |
|---|---|---|
| `router.calibrator.kind` / `.artifact` | logistic / `router_calibrator.json` | not_run (ECE gate) |
| `router.keyword_present_p_min` | 0.6349206950070423 | not_run |
| `router.candidate_p_min` | 0.008418984217515746 | not_run (was 425/433) |
| `router.present_p_min` | unconfirmed (sentinel; dev cut 0.37538, test 0.9688) | not_run (sentinel stays) |
| keyword test ECE (bound 0.05) | 0.0497 [0.0484, 0.0510] | **0.0625 [0.0600, 0.0651]** |
| concept test ECE | 0.0187 | 0.0184 [0.0180, 0.0191] |

Keyword test ECE by role (new): `keyword_cross` 0.0806, `keyword_own_gold` 0.3395 (5900 present), `keyword_own_agent` 0.3445 (14 present / 2 absent), `keyword_own_wrong_folder` 0.0570 (415 absent). Old: cross 0.0587, own_gold 0.0039, own_agent 0.0604.

**Own-population negatives** (`min_items_per_class` 30; label False; dev / test):

| Head | Rows counted | dev | test |
|---|---|---|---|
| keyword (all roles except `keyword_cross`) | `keyword_own_wrong_folder` 438 / 415, `keyword_own_agent` 1 / 2, `keyword_own_gold` 0 / 0 | **439** | **417** |
| concept (`own`, `own_wrong_folder`) | `own_wrong_folder`; own rows are all present | **302** | **374** (derived: concept absent 55841 vs 55539 dev, 57688 vs 57314 test; the evidence has no per-role concept counts) |

Both pass the threshold (before the wrong-folder rows: keyword 1 / 2, concept 0 / 0).

## Findings (reported, nothing worked around)
1. **ECE miss, a result:** the keyword head fails the bound once `is_own` is gone and the wrong-folder rows are in; the whole router fit is then `not_run`. The own-gold rows alone have ECE 0.34 (the calibrated probability sits far from 1 on rows that are all present), in line with the T-KWLEAK experiment for the no-`is_own` head on the S6 population (0.314). Bound and target untouched (R-004).
2. **Overlay writer defect (P2, candidate):** with the calibrator `not_run` while the overlay holds `router.calibrator.{kind,artifact}`, the release merge leaves `fitted.records[0].evidence` listing `router.calibrator.artifact` without it in `fitted.keys`; the reload check refuses and the run exits 2 with nothing written to the overlay or the artifact. I read `overlay.py:184-228` only; no source edit (out of scope).
3. Consequence: the committed router values still come from the leaky `routerv1-fit-1`.

## Cleanup
Removed `.tmp/T-REFIT-KW/{tmp,scratch}`. Stays (about 32 KB): `.tmp/T-REFIT-KW/pre/{curation.dev.fitted.yaml,router_calibrator.json}`, `{cell,score,base}.yaml`, `launch.py`, `fit.{log,exit,pid}`. No process left. `evidence/fit/routerv1-fit-2/` and `runs/fit/routerv1-fit-2/` are tool-written and untracked.

## RCA (T-REFIT-RCA)

**Step 0 (read-only scout, continues without stopping).** Unknowns: (1) which population the ECE gate measures vs where S6/S7/S8 use the keyword probability; (2) why the release leaves `router.calibrator.artifact` cited. Plan: read `fit/router.py`, `router/run.py`, `vlm/stage.py`, `decision/policy.py`, `fit/overlay.py`, `profile/rules.py`; rebuild the fit-2 rows with the fit's own loader (`.tmp/T-REFIT-RCA/extract.py`, 213460 rows, equal to the evidence counts) and measure; reproduce B on a scratch overlay copy. Finish line: root cause with file:line and numbers for A and B, ranked options, class audit, fix and tests. No source, config or test edit. One disclosed write: `Storage.open` stores its small probe record `rca-readonly-1` under `data/t022b-cal/` (as every fit run does; the layer has no read-only open).

### Finding A: keyword head, ECE 0.0625 vs 0.05

**Bound.** `fit.calibration.ece_max` = 0.05: a profile value in the header of `configs/curation.dev.fitted.yaml:51` (comment: "Dev smoke value ... an acceptance bound, not a measurement", PM decision pending user review); the main example holds `design_required`; schema `profile/model.py:1015`. Not fitted, not protocol. Rule `fit.confirm` = `point_estimate`.

**Where the metric is taken.** `fit/router.py:284` fits the keyword head on every keyword row (`keyword` = own-gold, own-agent, own-wrong-folder AND cross), `router.py:174-189` takes the test-split ECE over all of those rows, `router.py:304-309` turns a miss into `not_run` for the whole shard (calibrator, present, absent, candidate and keyword cuts, `router.py:310-316`). S6 never scores a cross row: `router/run.py:598-624` scores only the own concept's keywords of an image in the partial band (`own=True`). S7 uses the probability only to order the keyword queue (`vlm/stage.py:227-228`; with `router.keyword_auto_accept: false` every keyword is asked); S8 reads `present_by_score` only when that switch is true (`decision/policy.py:316`; `router/bands.py:68-70`). So the deployed population is the own population (93% present on test), the gated population is 84% cross rows (1.3% present on test): **the pooled ECE mixes populations and is not the acceptance metric for the deployed use.**

**Root cause.** T-KWLEAK removed `is_own` from the keyword head (`configs/curation.example.yaml:432`, `keyword_features: [rank_fraction, z]`). With the flag, the head calibrated cross rows (`is_own` 0) and own rows (1) apart. Without it the single logistic over `rank_fraction` and `z` calibrates the mixture: it is calibrated on the pooled rows (dev ECE 0.0153) and 0.31 off on the S6 population. T-KWLEAK had measured exactly this (0.314 "no `is_own`, all rows", `docs/implementation-notes.md`); the refit then still gated on the pooled number. The pooled test miss itself is a prior shift of the cross class: cross present rate dev 7.34% (3047/41512) vs test 1.30% (419/32160) under the `keyword_components` split; bins 3-6 (p 0.35-0.65, 82-86% cross, rate 0.16-0.21) add 0.035 and bin 0 (p 0.014, rate 0.041) 0.019. Head fitted on test and evaluated on dev: pooled ECE 0.0254. Fix-2 is not underfitting: the features rank the own population well (AUC 0.97, table), the head is miscalibrated for the population it is used on.

**Measured (rows of `routerv1-fit-2`; scripts `.tmp/T-REFIT-RCA/analyze_{a,b,c}.py`, outputs `a.out`, `b.out`; equal-width 10 bins as the gate):**

| Population (head of fit-2: all dev rows, `rank_fraction`, `z`) | split | n | mean p | present rate | ECE |
|---|---|---|---|---|---|
| ALL rows (the gate) | dev / test | 47112 / 38491 | 0.174 / 0.179 | 0.174 / 0.165 | 0.0153 / **0.0625** |
| own all (the S6 population) | dev / test | 5600 / 6331 | 0.703 / 0.621 | 0.922 / 0.934 | 0.2185 / **0.3135** |
| own_gold (all present) | dev / test | 4881 / 5900 | 0.789 / 0.660 | 1.000 | 0.2105 / 0.3395 |
| own_agent | dev / test | 281 / 16 | 0.262 / 0.531 | 0.996 / 0.875 | 0.7347 / 0.3445 |
| own_wrong_folder (all absent) | dev / test | 438 / 415 | 0.024 / 0.057 | 0 | 0.0235 / 0.0570 |
| cross | dev / test | 41512 / 32160 | 0.103 / 0.092 | 0.073 / 0.013 | 0.0296 / 0.0806 |

Signal per feature on the own population (own present vs wrong-folder absent AUC): `-rank_fraction` 0.967, `z` 0.963, raw cosine `score` 0.983 (not a profile feature), the fit-2 head 0.971. `is_own` carried none of it: it is a population indicator (coef +5.19 in the old head on these rows).

**Options (own population = own_gold + own_agent + own_wrong_folder; negatives 439 dev / 417 test, positives 5161 / 5914; cut = loosest dev cut with own precision >= 0.99, the fit's rule; recall = present own rows kept on test):**

| # | Option | own-test ECE | pooled-test ECE | cut | test precision | recall of correct own tags | wrong-folder rows accepted | Needs |
|---|---|---|---|---|---|---|---|---|
| 0 | fit-2 (no flag, pooled fit, pooled gate) | 0.3135 | 0.0625 (fails) | 0.0587 | 0.9925 | 0.8703 (5147/5914) | 39/417 | the refusal as seen |
| a | **head fitted on own rows only, gated on own rows** (cross rows leave the fit) | **0.0475** [0.0440, 0.0520] (swap dev/test: 0.0231) | 0.4017 (not the deployed metric) | 0.6724 | 0.9888 (misses 0.99 on test) | **0.9391** (5554/5914) | 63/417 | user decision: the gate population |
| d | `is_own` back in the keyword head, pooled fit and gate, wrong-folder rows now give the flag both labels | 0.0426 | 0.0463 (passes) | 0.8886 | 0.9924 | 0.8619 (5097/5914) | 39/417 | user decision (undoes the D1 choice of T-KWLEAK; its leak, no own negative and a pooled cut, is closed by the new rows and the own cut) |
| c | (a) plus the image's own-concept rank (`own_rank_fraction`, available at S6: `own_rank` of the same image) | 0.0410 | n/a | 0.6525 | 0.9890 | 0.9549 (5647/5914) | 63/417 | new feature name, artifact and profile enum change; gain over (a) is +1.6 points of recall on 439/417 negatives: not recommended first |
| b | other calibrator kind | Platt over the pooled head 0.0645, isotonic 0.0504 (fitted on dev own rows) | | | | | | `router/calibrator.py:168,189` reads `logistic` and a gbm kind; `fit/router.py:58` builds only logistic (no trainer); Platt and isotonic exist for S7 only (`fit/calibration.py:127,137`), the S6 artifact has no field for them: code change, and no better than (a) |

Queue order, the one S7 use under the current switch: share of test images whose highest-p own keyword is present is 0.9386 (of 6299) for both the fit-2 head and (a): the choice between them does not change which keyword is asked first.

**Ranking.** By R-001 (recall at the cut), then calibration: (c) 0.9549 / 0.0410, (a) 0.9391 / 0.0475, (0) 0.8703 / 0.3135 (not calibrated where used), (d) 0.8619 / 0.0426. By simplicity and no new feature: (a). My recommendation: (a), because it is the only option where the fitted population, the gated population and the cut population are the S6 population, and its ECE point estimate passes with `ece_max` untouched. Caveats: ECE 0.0475 is close to 0.05 (upper interval end 0.0520 would fail `ci_lower`; the profile uses `point_estimate`); own negatives are the pessimistic wrong-folder rows (`WRONG_FOLDER_NOTE`), 439 / 417; test precision 0.9888 misses the 0.99 target, so `keyword_present_p_min` would be `unconfirmed` under `point_estimate`. That last cut is unused while `router.keyword_auto_accept: false`, but `router/settings.py:119` requires it: a sentinel is refused at `route` unless a decision like 223 allows it for the keyword cut when the switch is false (user decision). R-004: all options keep `ece_max` and the 0.99 target; none types a threshold; (a), (c), (d) change the acceptance population or features, which is the user's design call. A secondary coupling (user decision, optional): one failing head makes the concept calibrator and `candidate_p_min` (concept ECE 0.0184, passing) `not_run`, because both heads share one shard and one artifact (`router.py:310-316`).

### Finding B: reload refusal on release

**Mechanism (reproduced on a scratch copy, `.tmp/T-REFIT-RCA/repro_b.py`, the real overlay untouched):** `merge` (`overlay.py:183-227`) is correct: all four router keys are released ("ran again on the same scenarios and did not adopt it"), the ten other keys stay. The generated block then still cites `evidence/fit/rebuild-cal-router-v1-1/` (it owns `concepts.health.*` and `filters.*`). That older run's `fit_result.json` `values` also holds `router.calibrator.artifact = "router_calibrator.json"` (and kind, keyword cut). The loader rule `profile/rules.py:679` (`elif equal and key not in all_keys`) refuses a key an older cited record adopted that "still stands unchanged and is listed nowhere": it is meant to catch a key dropped from `fitted.keys` by hand. After the release the profile still holds `router.calibrator.artifact = "router_calibrator.json"`, not from the overlay but as the concrete default at `configs/curation.example.yaml:432`, so it equals the old record and the rule fires. `kind`, the cuts are sentinels (`fit_from_gt`) in the root profile, so after release they differ from the old record and pass. Message: `fitted.records[0].evidence: 'router.calibrator.artifact' was fitted but is not listed in fitted.keys`.

**Intended path or defect.** The reload-and-restore (`overlay.py:9-10`, `run.py:490-502`) is the documented fail-closed net and worked (overlay and artifact byte-identical, new run's evidence kept as "the evidence of the fit that failed", `run.py:497-499`). The refusal itself is a defect: a legitimate all-`not_run` router result cannot be written, so a refit that must retire fitted values can never do it, and the stale (leaky) values stay in force. `check_overlay` (`run.py:477`) is pure and does not load the profile, so the refusal comes after the report and artifacts were written.

**Class audit** (`.tmp/T-REFIT-RCA/audit_b.py`, `audit_b2.py`: every dotted key literal in `src/curation/fit/*.py` against the profile at the root of the `extends` chain). The rule fires when all of: a record still cited by at least one other key lists key K in its `values`; K's profile value is a concrete (non-sentinel) value equal to that record's; K is not in `fitted.keys` (released, or never rebound). Fit-written keys: sentinels (safe: after a release or partial release they fall back to `fit_from_gt`/`fit_from_audit`, which never equals a value): `concepts.health.{coherence_rank_fraction,min_coherence}`, `dedup.*` (6 keys), `filters.{aspect,file_bytes,min_side}`, `filters.blur.threshold`, `filters.compression.threshold`, `filters.nsfw.*`, `router.{present_p_min,absent_p_max,absent_proto_cos_max,candidate_p_min,keyword_present_p_min}`, `router.calibrator.kind`, `decision.vlm_*`, `vlm.keyword_verification.{form,p_min}`. **Non-sentinel, affected (the class): `router.calibrator.artifact` (reproduced) and `vlm.stage.calibration_artifact` (written by `fit/vlm.py`; same rule by code reading, not reproduced; not yet in the overlay).** `decision.recall_target` and `filters.blur.signals` have concrete defaults but appear in the fit only as inputs (assumption from the grep, not from reading every writer). Multi-key records (health two keys, nsfw, dedup four keys): a partial release leaves a record cited by its remaining keys; safe because every key is a sentinel. A record cited by no remaining key is not checked. Adopt, rebind and adopt-again of an artifact name pass (key listed).

**Fix design (minimal, complete).**
1. `profile/rules.py` `_fitted_record_problems` (lines 677-680): apply "was fitted but is not listed in fitted.keys" only to keys the fit mode writes as sentinels at the root of the chain (`overlay.FIT_WRITTEN_SENTINELS`, `overlay.fit_written_sections` already derives this from the root profile). A key with a concrete inherited value (an artifact file name, a profile setting) can neither be dropped nor hand-edited into a fitted result. Tested hypothesis in-process, no edit: with this restriction the scratch file from the real merge LOADS (`repro_b.py` line B), while a hand-dropped sentinel key (`router.candidate_p_min`) is still refused (line C, the same message the unpatched check gives, C'). The loader has no provenance of the extends root today: the fix author reads how `Ctx`/`load_profile` can hand it the root's fit-written sentinel paths (not verified here).
2. Optional but cheap: `check_overlay` loads the planned text before the report and artifacts are written (a pure dry run on a scratch name beside the overlay), so any future loader refusal comes before evidence is written.
3. Tests: (a) unit, per fit-written key kind (sentinel and non-sentinel such as the artifact names) x {adopt, release with an older record still cited, partial release, rebind to a newer record, adopt again}: the merged block loads; (b) the refusal stays: a hand-dropped sentinel key, a hand-edited value, a relabelled origin; (c) regression with the real shape: an older record that adopted `router.calibrator.artifact`, a later run adopting it, then an all-`not_run` run; (d) Hypothesis property over sequences of runs (random scenario sets, each experiment adopt / not_run / unconfirmed) on `merge` and `generated_block` (both pure, `overlay.py:183,230`): every listed key has exactly one source, a released key is absent, a kept key keeps value and source unless adopted, and the block always passes a pure model of the loader rule (needs that rule split into a pure function of values and records; the file reads stay outside). Derandomized `ci` profile, reviewers hunt with `explore`.

### What needs a user decision
1. The keyword head's acceptance population and design: (a) own-only (recommended), (d) `is_own` back, or (c) with an own-concept feature (A).
2. `keyword_present_p_min` as a sentinel while `router.keyword_auto_accept: false` (decision-223 analogue), since its fitted precision cut misses 0.99 on test under (a) and the cut is unused (A).
3. Optional: decouple the concept calibrator and `candidate_p_min` from the keyword head's gate (A).
B needs no decision (a defect fix); the user's `concepts.health.min_coherence` operating point stays untouched.

### Noticed, not done
- `evidence/fit/routerv1-fit-2/` (untracked) documents a refused overlay write; the PM decides whether to keep it.
- Header of fit evidence says "gold only" while agent labels are joined (known P3, STATUS).

## Run 2 (routerv1-fit-3)

Requirements R-004, R-007, R-001; decisions 210, 223, 226. Code: main `3f912ac` (T-REFITFIX). Run task, no source edit.

### Step 0
**Unknowns:** (1) the own-population keyword ECE is 0.0475 on the scratch refit vs bound 0.05 (`point_estimate`); a miss refuses the whole router shard as in fit-2; (2) keyword cut precision 0.9888 on test misses 0.99, so `keyword_present_p_min` is expected `unconfirmed` (sentinel, allowed with `keyword_auto_accept: false`); (3) gate REFUSED for the missing manifest only (checked: `REFUSED: no approval manifest routerv1-fit-3.json: record it after the user approved the profile`); proceed as fit-2 did, PM decision pending user review. No question needs an answer first.

**Command (one job, CPU only; launcher records the PID in `.tmp/T-REFIT-KW/fit3.pid`, exit in `fit3.exit`, log `fit3.log`):**
`PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<root>/src CUDA_VISIBLE_DEVICES=-1 TEMP=TMP=.tmp/T-REFIT-KW/tmp .venv/Scripts/python.exe -B .tmp/T-REFIT-KW/launch.py fit3 -- -m curation.fit --profile .tmp/T-REFIT-KW/cell.yaml --project-root . --run-id routerv1-fit-3 --overlay configs/curation.dev.fitted.yaml --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <14 ids of .tmp/T-ROUTERV1/scenarios.txt>`

**Scratch profile:** `.tmp/T-REFIT-KW/{cell,score,base}.yaml`, rebuilt from `.tmp/T-ROUTERV1/{cell,score,base}-adopt.yaml` (same text; only the scratch path moved to `.tmp/T-REFIT-KW/scratch`, the `extends` names renamed). Chain: cell -> score (the 14 sources under `data/t022b-cal/ground_truth/`) -> base (`extends ../../configs/curation.dev.fitted.yaml`, `storage.data_root: data/t022b-cal`, the smoke fills). Not committed.

**Keys it may write:** only the router shard runs (`--router-only`): `router.calibrator.{kind,artifact}`, `router.keyword_present_p_min`, `router.candidate_p_min`; `present_p_min` and `absent_*` stay sentinels (decision 223 and T-ABSPOP-RCA). Keys of other owners (`concepts.health.min_coherence`, `dedup.*`, `filters.*`) are never touched. Also overwrites `data/t022b-cal/router_calibrator.json` and writes `evidence/fit/routerv1-fit-3/`, `runs/fit/routerv1-fit-3/`.

**Pre copies (done):** `.tmp/T-REFIT-KW/pre/{curation.dev.fitted.yaml,router_calibrator.json}` (sha256 `23f4c6e4...`, `5b799616...`, equal to the current files).

**Expected:** exit 0 with `fit_result.json`; calibrator adopted; concept test ECE about 0.018; keyword own-population test ECE about 0.0475; keyword cut `unconfirmed` (key released to the sentinel); `candidate_p_min` released/`unconfirmed` (0.9791 precision on the scratch refit). Exit 2 = a refusal: reported, never worked around. **CPU time:** 7-15 min (fit-1/fit-2 about 7 min). `gpu_preflight`: not applicable (CPU-only fit, no model loaded).

**Plan (Step 0, run 2):** (1) gate, the one job; (2) read `fit_result.json`, `git diff --stat configs/`, overlay diff; (3) report old vs new; (4) clean scratch, keep `pre/` and small reports. **Finish line:** exit code reported, overlay diff limited to router keys and `fitted.*`, `min_coherence` still 1.0.

### Result (run 2, `routerv1-fit-3`, exit 0; evidence `evidence/fit/routerv1-fit-3/`)
Gate REFUSED for the missing manifest only (PM decision pending user review, logged in STATUS). One job, CPU, no GPU (`gpu_preflight` not applicable). `git diff --stat configs/`: `curation.dev.fitted.yaml` 2 insertions, 8 deletions: the evidence path `fit-1` -> `fit-3` (2 lines) and the removal of `router.candidate_p_min` (0.008418984217515746) and `router.keyword_present_p_min` (0.6349206950070423) from `fitted.keys`, the cited record and the values. `router.calibrator.{kind,artifact}` unchanged (logistic, `router_calibrator.json`), now cited to `fit-3`; the artifact file is rewritten (sha256 `5b799616...` -> `f99c644d...`). `concepts.health.min_coherence` still 1.0.

| Key | fit-1 (committed before) | fit-3 |
|---|---|---|
| `router.calibrator.*` | adopted (leaky heads) | fitted (own-population keyword head) |
| `router.keyword_present_p_min` | 0.6349 | unconfirmed: cut 0.672419, dev 5097/5148, test 5554/5617 = 0.9888 < 0.99; released to sentinel |
| `router.candidate_p_min` | 0.008419 | unconfirmed: cut 0.00867972, dev recall 1556/1586, test 424/433 = 0.9792 < 0.98; released |
| `router.present_p_min` | sentinel | unconfirmed: cut 0.605836, dev 6290/6353, test 6151/6282 = 0.9791 |
| `router.absent_*` | sentinel | not_run (present_p_min not fitted) |

Test ECE: concept 0.0184 [0.0180, 0.0191]; keyword (own population) 0.0475 [0.0440, 0.0520] (bound 0.05, `point_estimate`: passes). Keyword `by_role` test ECE: `keyword_own_gold` 0.0645 [0.0608, 0.0682] (5900 present), `keyword_own_agent` 0.0908 [0.0022, 0.2370] (14 present / 2 absent), `keyword_own_wrong_folder` 0.2170 [0.1879, 0.2484] (415 absent). Own counts dev 439 absent / 5161 present, test 417 / 5914. `cross_rows_not_fitted` dev 41512, test 32160.

**Profile check** (`python -m curation.profile`, on the scratch chain over the new overlay; the overlay alone is not a run profile): inspect accepted. `--mode route` refused, 6 problems: `router.candidate_p_min` (sentinel, the released key), `vlm.image_resample`, `vlm.keyword_verification.form`, `vlm.keyword_verification.p_min`, `vlm.roles.scorer.sampling.seed`, `vlm.roles.keyword_scorer.sampling.seed` (the last five predate this run). `router.keyword_present_p_min`, `present_p_min` and `absent_*` do not refuse `route`. `--mode decide` refused, 13 problems: `router.candidate_p_min`, `decision.vlm_{present_p_min,absent_p_max}`, `integrity.min_side_px`, filters thresholds (10 keys, PENDING PM stage-mode note); only `router.candidate_p_min` is new from this run.

Cleanup: scratch removed; kept `.tmp/T-REFIT-KW/{pre/,fit3.log,fit3.exit}`. No process left.

## Run 3 (routerv1-folds-exp-1, experiment only; R-004, R-007, R-001; decisions 202, 226)
**Plan (3 lines):** (1) scratch tree `.tmp/T-REFIT-KW/exp/`: overlay copy of the committed `configs/curation.dev.fitted.yaml` (`extends` re-pointed to `../../../configs/`), profile chain with `fit.confirm_scope: folds`, `folds: {k: 4, min_confirming_folds: 3}`, `replicated_rows: once`, `fit.evidence_root` and `fit.report_root` under the scratch tree, scratch artifact name (as the T-NOISE cell-k4); (2) gate check, the one job (`--router --router-only`, same labels and 14 scenarios, `--overlay` the scratch copy), CPU only; (3) read `fit_result.json`, compare per cut with fit-3 (`test_split`), confirm `configs/` and `evidence/` unchanged, clean scratch except `pre/` and the report. Disclosed write: `Storage.open` leaves its probe record under `data/t022b-cal/` (as every fit run).

### Result (run 3, `routerv1-folds-exp-1`, exit 0; report `.tmp/T-REFIT-KW/exp/evidence/routerv1-folds-exp-1/`)
Deviation: a scratch artifact name is refused by the loader (`router.calibrator.artifact` is 'x' but the fit record adopted 'router_calibrator.json'), so the run kept the default name; the folds run wrote no artifact (not adopted): sha256 of `data/t022b-cal/router_calibrator.json` (`f99c644d...`) and of `configs/curation.dev.fitted.yaml` (`6468f5cb...`) unchanged; `evidence/` did not get the run (`fit.evidence_root` in the scratch profile). Gate: REFUSED for the missing manifest only.

**Outcome: every `router.*` is `not_run`**: "only 0 of 4 folds confirm the calibration, 3 are needed". Per-fold held-out ECE concept / keyword: 0.0289 / 0.1285, 0.0203 / 0.1069, 0.0245 / 0.0681, 0.0123 / 0.0758 (bound 0.05: the keyword head fails every fold, the concept head passes every fold). Pooled out-of-fold ECE (point only, no interval in the evidence): concept 0.0067, keyword 0.0347. The scratch overlay: 0 values written, `router.calibrator.{kind,artifact}` released.

Per-fold cut confirmation (`point_estimate`; the tool does not pool when the calibrator is `not_run`, so the pooled column is my sum of the fold counts, not a tool result):

| Cut | Fold 0 | Fold 1 | Fold 2 | Fold 3 | Folds ok | Pooled (derived) | fit-3 `test_split` |
|---|---|---|---|---|---|---|---|
| keyword_present (prec >= 0.99) | 39/39 ok | 218/240 no (cut 0.961438) | 35/35 ok | 92/92 ok | 3 of 4 | 384/406 = 0.9458 | 5554/5617 = 0.9888 unconfirmed |
| candidate (recall >= 0.98) | 202/204 ok | 115/117 ok | 110/111 ok | 109/114 no (cut 0.0119373) | 3 of 4 | 536/546 = 0.9817 | 424/433 = 0.9792 unconfirmed |
| present (prec >= 0.99) | 72/72 ok | 239/262 no (cut 0.8839) | 98/98 ok | 112/112 ok | 3 of 4 | 521/544 = 0.9577 | 6151/6282 = 0.9791 unconfirmed |
| absent (recall >= 0.98) | 434/445 no (cut 0.0173502) | not_run (proto cut) | 337/341 ok | 333/345 no (cut 0.0210419) | 1 of 4 | 1104/1131 = 0.9761 | not_run |

The cut value of a confirmed fold is not recorded in the evidence or `cv_folds_router.parquet`. fit-3 side: calibrator fitted, test ECE concept 0.0184 [0.0180, 0.0191], keyword 0.0475 [0.0440, 0.0520]; cuts keyword 0.672419, candidate 0.00867972, present 0.605836.
If the per-head ECE gate did not veto the others (the coupling noted in the RCA, option 3): keyword, candidate and present reach 3 of 4 folds, but only the candidate (0.9817) also passes the pooled count; keyword and present fail it; absent fails folds. Nothing is adopted under either scope today.