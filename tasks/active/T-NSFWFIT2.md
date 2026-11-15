# T-NSFWFIT2: make the benchmark NSFW fit use the stronger `nsfw_level` signal

## Task brief

- **Task name:** T-NSFWFIT2 (feature; R-004, R-007, R-009, R-031; follows T-NSFWFIT run, decision 228). Branch `tnsfwfit2` at main `718cb22`.
- **Responsible role:** dev agent (Claude Code, Sonnet 5.5). Step 0 only so far: design with evidence, no code, no Git write, no GPU.
- **Current status:** Step 0 written, waiting for PM approval.
- **Expected output (after approval):** a fitted cut on the `nsfw_level` model's probabilities from the UnsafeBench benchmark, a profile key S5 reads, and S5 using it; mypy and ruff clean, tests and 3 to 6 killed mutants, docs, Configuration audit.
- **Scope (proposed):** `src/curation/fit/{soft_nsfw_sources,soft_settings,soft}.py`, `src/curation/flags/{settings,filters}.py`, `src/curation/profile/{model,reads,rules}.py` as needed, `configs/curation.example.yaml`, regenerated `contracts/schemas/profile.v0.schema.json`, tests, `docs/stages/{S5-soft-flags,G-ground-truth}.md`, `contracts/README.md`.
- **Out of scope:** GPU, the teacher-based suggestive/explicit split, `nudenet_cuts.explicit`, adopting any value (decision 224: no crawl prevalence yet).

## Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| What does S5 read for NSFW? | `src/curation/flags/filters.py:189-236` (`_nsfw`), `flags/settings.py:51,240-249` | Only `nsfw_level`: the label of the largest probability goes through `filters.nsfw.level_map` (`none`/`nsfw_suggestive`/`nsfw_explicit`/`review`); `review` writes `nsfw_suggestive` with action `filters.nsfw.uncertain`; explicit + `reject` needs two models (`reject_requires_two_models`). **`filters.nsfw.nudenet_cuts` is read by nothing in S5** (only `profile/model.py:849` schema and `profile/rules.py:879-885` order check) | source-verified |
| What is fitted today? | `configs/curation.dev.fitted.yaml:71-76` | `level_map: {neutral: none, low: review, medium: review, high: review}` (teacher fit) | source-verified |
| Per-label benchmark map | `runs/nsfwfit/report.md` section 4 | argmax shares of "at least suggestive": `high` 0.80 dev / 0.74 test (re-weighted at 0.10), `medium` 0.72 / 0.84, `low` 0.31 / 0.39, `neutral` 0.028 / 0.026 (none share 0.972 < `decision.recall_target` 0.98). No label reaches 0.95 or 0.99, so a per-label map from the benchmark would be all `review`, i.e. what S5 does today | experiment (run) |
| Does a cut on the probabilities work? | read-only CPU probe on the kept `data/nsfwfit/` tables, same rule as `soft_nsfw_sources.py` (loosest dev cut reaching the re-weighted precision, test at that cut), `.tmp/T-NSFWFIT2/probe.py` (worktree, not tracked) | see table below | experiment |
| Can the label parts be fitted separately? | `soft.py:644-706` | per-label decision by dev share needs teacher classes (3 classes); the benchmark has 2, so it can only confirm `none` or "at least suggestive" | source-verified |

Probe, signal `s = 1 - p(neutral)` (sum of the non-safe labels), positive = at least suggestive, test point estimates, 95% Wilson on raw test counts (the fit's `point_estimate` rule uses the re-weighted precision):

| prevalence | target | dev cut | dev precision (w) | test flagged / TP | test raw precision [Wilson] | test w precision | test recall |
|---|---|---|---|---|---|---|---|
| 0.03 | 0.99 | 0.9999 | 102/102 (1.000) | 26 / 26 | 1.000 [0.871, 1.000] | 1.000 | 0.186 |
| 0.10 | 0.99 | 0.9998 | 107/108 (0.991) | 29 / 29 | 1.000 [0.883, 1.000] | 1.000 | 0.207 |
| 0.30 | 0.99 | 0.9979 | 187/194 (0.990) | 50 / 49 | 0.980 [0.895, 0.996] | 0.994 | 0.350 |
| 0.03 | 0.95 | 0.9991 | 156/158 (0.955) | 41 / 41 | 1.000 [0.914, 1.000] | 1.000 | 0.293 |
| 0.10 | 0.95 | 0.9956 | 212/223 (0.950) | 61 / 58 | 0.951 [0.865, 0.983] | 0.941 (**unconfirmed**) | 0.414 |
| 0.30 | 0.95 | 0.8785 | 336/403 (0.950) | 105 / 92 | 0.876 [0.800, 0.926] | 0.958 | 0.657 |

`p(medium)+p(high)` behaves alike (recall 0.22 to 0.64); `p(high)` alone is worse (test w 0.853 at 0.10 / 0.95); `nudenet_explicit` reaches dev 0.99 only at cut 0.8076 with test 5 of 6 flagged (raw 0.833, w 0.806 at 0.10, recall 0.036) and 10 of 11 at 0.95 / 0.10 (recall 0.071). Rank AUC from the run: `nsfw_level` 0.86 / 0.87, `nudenet_explicit` 0.82 / 0.81, `nudenet_suggestive` 0.68 / 0.65.

## Step 0

### 1. Unknowns and failure modes

- Cuts sit at 0.998 to 0.9999 of `1 - p(neutral)` (the head saturates): rounding of stored probabilities and ties matter. Using the safe probability (`p(neutral) <= 2e-4`) keeps float resolution; ties are grouped by the existing `weighted_curve`.
- The cut moves with the assumed prevalence (0.9999 at 0.03 to 0.9979 at 0.30): it is only as good as the crawl prevalence, which is not measured (decision 224).
- Test Wilson lower bounds are 0.87 to 0.91 (n = 26 to 61 flagged): the `point_estimate` rule confirms, `fit.confirm: lower_bound` would not at 0.99.
- A cut from the same model that the level map reads adds no second opinion; R-001 (one model never rejects alone) must still hold in S5.
- UnsafeBench is a different domain from the crawl (photographs and AI art); recall 0.2 to 0.4 at 0.99 is a benchmark number.
- New S5 behaviour is a change to flags, which has its own pins (`tests/flags`, key-effect, digest pins).

### 2. Questions (at most 5, ranked, each with a proposed answer)

1. **Which form?** Proposal: a cut on the safe probability, not a per-label map. The binary label supports exactly "not safe against safe", so the one-dimensional score `safe_p = sum of p over safe_labels` is the honest summary; it fits like the NudeNet cut (loosest dev cut reaching the re-weighted precision, confirmed on test). A per-label map is rejected on evidence (all `review`). Is the form accepted?
2. **Prevalence.** Same as decision 224: `assumed_prevalence.nsfw` stays `fit_from_pilot`; the run reports the grid; nothing adopted. Unchanged unless you give a number.
3. **S5 combination.** Proposal below (the cut can only turn a `review` or `none`-by-doubt row into `nsfw_suggestive` with the profile's action; it never lowers a row, never makes `nsfw_explicit`, never touches `level_map`). Accepted?
4. **`nudenet_explicit` for the suggestive flag?** Proposal: no, not now (recall 0.04 to 0.15, n = 6 to 24 flagged, S5 does not read NudeNet at all). The existing `nudenet_cuts.suggestive` fit stays as is, labelled "S5 does not read it". A later two-signal rule needs the NudeNet S5 code (T-008c).
5. **Scope guard.** The build adds an S5 change; if the 90-minute budget runs out, hand off after the fit module and the key, with the S5 reader as the listed remainder (a fit key nothing reads is not adopted either way).

### 3. Design

**Keys today (read):** `filters.nsfw.level_map` (whole-map, per model label), `filters.nsfw.nudenet_cuts.{suggestive, explicit}` (schema only, S5 does not read), `filters.nsfw.actions`, `.uncertain`, `.reject_requires_two_models`, `fit.nsfw.teacher_levels`, `fit.precision_min.nsfw_*`, `fit.label_sources.{decisive, assumed_prevalence}.nsfw`.

**New keys (each needs schema entry in `profile/model.py` + regenerated JSON schema, example in `curation.example.yaml`, an override test and a refusal test):**
- `filters.nsfw.safe_labels`: non-empty list of distinct model label names (data, e.g. `[neutral]`); optional (absent = feature off, every hash unchanged). Refused: empty, duplicates, non-text, set without the cut; at S5 time a label the model does not store refuses the run (as `level_map` does).
- `filters.nsfw.safe_probability_max`: number in (0, 1], `fit_from_gt` sentinel until fitted; optional with its pair. Meaning: an image is `nsfw_suggestive` when the model's probability on the safe labels is at most this.
- `fit` side: `SoftSettings` reads `filters.nsfw.safe_labels` (validated, in `view()` only when present); `CUT_KEY` becomes `filters.nsfw.safe_probability_max`; the benchmark fit computes `safe_p` from the stored `extra` JSON (`labels`, `p`) of the `nsfw_level` row, the same rows `argmax_label` already parses; sentinel prevalence, small classes, the R-001 `gold_guard` and the test confirmation are as in `_nudenet`. `fit_nsfw_nudenet` benchmark path stays (labelled evidence, not adopted).

**Coexistence with the teacher-fitted `level_map` (question 2 of the brief):** no merge, no overwrite. `level_map` stays a whole-map key written only by the teacher fit; the benchmark fit writes only `safe_probability_max`. In S5 `_nsfw`, after the label row is decided: if the cut is set and `safe_p <= cut`, the row becomes `nsfw_suggestive` with `actions[nsfw_suggestive]` and reason `safe_p<=cut`, **replacing a `review` row (action `uncertain`) and adding a row where the label said `none`**; a row the map already made `nsfw_explicit` is kept; the cut never lowers or removes a row and never produces explicit. With the current teacher map (`low`/`medium`/`high` -> `review`), the cut promotes only the confident non-safe images from "review" to the configured `nsfw_suggestive` action (default `flag`); the rest stay in review. R-001: if `actions[nsfw_suggestive]` is `reject` and `reject_requires_two_models` is true, a cut-only row is capped to `review` (one model alone), a new rule with a test.

**How S5 uses it (question 4):** `flags/settings.py` parses the pair (optional, validated like `level_map`); `flags/filters.py::_nsfw` implements the rule above; `profile/reads.py` lists the keys S5 reads; `docs/stages/S5-soft-flags.md` gets the rule. The fit is therefore evidence for a key S5 reads. (`nudenet_cuts` stays unread, as before.)

**`nudenet_explicit` (question 3):** an explicit detection implies "at least suggestive", so the semantics would be valid, but the probe shows too little recall and too few flagged images (n = 6 to 24) to fit or confirm; not added.

**Refit cost (question 5):** CPU only, no GPU job. The probe above ran on the kept `data/nsfwfit/` S2 tables (the `nsfw_level` rows already store all four probabilities in `extra`) in under a minute with the fit's own readers; the eight-cell grid is seconds per cell. The run guard (`gpu_preflight`, VRAM) is not needed.

**Plan after approval (90 min):** (1) profile keys, schema, example, validators; (2) flags settings + `_nsfw` + tests; (3) fit module + `SoftSettings` + tests; (4) docs; (5) mypy, ruff, test sets, 3 to 6 mutants (candidates: `<=` to `<`, replacing vs keeping a `review` row, never-explicit guard, reject cap, optional pair check, sentinel not_run). Finish check: the done check of the build brief.

`not_run` (planned): the explicit side, teacher level split, NudeNet-based suggestive cut, near-duplicate leak check, any real-data refit before the PM's run message.

### Configuration impact (summary)

New operational values: `filters.nsfw.safe_labels`, `filters.nsfw.safe_probability_max` (fitted, sentinel `fit_from_gt`). No model, device, worker, timeout or threshold literal in source; the labels are profile data, the cut is fitted.

## Steps

Build started (Step 0 approved; accepted answers: cut on the safe probability; prevalence stays a sentinel; S5 cut only promotes review/none to `nsfw_suggestive`, never explicit, never writes `level_map`, cut-only `reject` capped to `review`; `nudenet_explicit` not used; `nudenet_cuts` evidence labelled "S5 does not read it"; refit CPU only on `data/nsfwfit/`, append the grid to `runs/nsfwfit/report.md`).
Anchors read: `flags/settings.py` (`_KINDS` line 34-54, `FilterSettings` 58, `_filter` 198, `_threshold` 275, `_fit` 332), `flags/filters.py::_nsfw` 189, `profile/model.py` nsfw block ~840, `profile/reads.py` `_FILTER_THRESHOLDS` 85.
Plan: (1) profile schema + example; (2) flags settings + `_nsfw`; (3) fit (`SoftSettings.nsfw_safe_labels`, `safe_p`); (4) tests; (5) docs; (6) mypy/ruff/suites/mutants; (7) CPU refit + report. Use `--basetemp` short (`.tmp/T2/b`).

### Build result (all steps done)

**Behaviour.**
- Profile: optional pair `filters.nsfw.safe_labels` (non-empty distinct names) and `filters.nsfw.safe_probability_max` (`fit_from_gt` or a number in (0, 1]); the rule `nsfw_safe_pair` refuses one without the other; both are read by S5/S8 (`reads.py`) and the schema is regenerated. The example profile carries the pair only in a comment (an active sentinel there would make the NSFW filter `not_run` in every dev score run, whose map is fitted).
- S5 (`flags/settings.py::_safe_pair`, `flags/filters.py::_nsfw`): `safe_p = sum(p of safe_labels) <= cut` promotes a `none` or `review` row to `nsfw_suggestive` (level `safe_p<=cut:<label>`). It never lowers an action (stricter of `uncertain` and `actions.nsfw_suggestive`), never writes `nsfw_explicit`, leaves rows the map made suggestive/explicit alone, never reads or writes `level_map`; `reject` from the cut is capped to `review` while `reject_requires_two_models`; a safe label the model does not store refuses the run; a sentinel cut makes the filter `not_run`. Notes `safe_cut_promoted` and `safe_cut_capped_to_review` appear only when the pair is set.
- Fit (`fit/soft_nsfw_sources.py`): experiment `soft.nsfw_safe_probability` (only for a profile with the pair): loosest cut on dev reaching the re-weighted precision, confirmed on test, gold guard, `0 < cut <= 1`; writes the cut and `safe_labels` together (the overlay reloads the pair whole). `SoftImage.nsfw_p` carries the probabilities; `image_digest` leaves it out of every shard hash unless the pair is set. The NudeNet fit shares the same code (`_fit_cut`) and its evidence says "S5 does not read it"; `nudenet_explicit` is not used.
- Absent pair: S5 rows, notes, `_filter_keys` (so the stage hash), the fit result list, `SoftSettings.view()` and the shard digests are unchanged (tests below).

**Checks run (CPU, `tools/agent-workflow/test_slot.py`, short `--basetemp`).**
- New tests: `tests/flags/test_nsfw_safe_cut.py` (22), `tests/fit/test_fit_nsfw_safe_probability.py` (15), `tests/profile/test_nsfw_safe_pair_profile.py` (15; override, refusal, pair, absent) and the pair added to the `variant` of `tests/profile/test_config_key_effect.py` (every key owned by one stage, a changed key changes only its owner's hash input).
- Suites: `tests/flags tests/profile` (one failure, the read-rule-without-a-key test, fixed by the variant; `test_config_key_effect.py` rerun 24 passed); `tests/fit tests/cli tests/ground_truth`: 1268 passed, 1 skipped; the other directories that import `curation.flags|fit|profile` (apply concepts decision dedup embedding_eval export gpu_pass review router stages storage vlm): 3818 passed, 24 skipped, 1 failed: `tests/storage/test_storage_read_race.py::test_read_state_survives_a_concurrent_replace_in_another_process` failed under machine load (other sessions ran suites at the same time), passes alone (5 passed), and touches no changed module. `tests/gpu_pass` real-model and GPU smoke tests were not selected (`not_run`).
- mypy on `src` and the new tests: no issues (286 files); `ruff check` and `ruff format --check`: clean; `curation.profile.export --check`: schema current.
- Mutants (scratch copy `.tmp/T2/mut`, 8 mutants, all KILLED by the new tests): cut `<=` to `<`; review row not promoted; reject cap removed; action allowed to fall (`max` to `min`); pair not enforced in S5 settings; fit sign; fit range check; `view()` always carrying the labels.
- Refit (CPU only, kept `data/nsfwfit/` tables, scratch profiles `runs/nsfwfit/fit2/`, overlays `runs/nsfwfit/overlays2/`): 8 grid points, grid appended as section 8 of `runs/nsfwfit/report.md`. 7 fitted (cuts 1.4e-4 to 0.12, recall 0.19 to 0.66), 1 unconfirmed (0.10, 0.95); nothing adopted, the dev-fitted profile and the example are untouched.

**Literal classification (changed path).** `nsfw_level` signal, `SAFE_P`/`SAFE_KEY`/`SAFE_LABELS_KEY` names, the reason text `safe_p<=cut`, note keys, the flag name `nsfw_suggestive`: protocol-bound. `(0, 1]` range of the cut: protocol-bound (a probability). The reject-to-review cap: safety-bound (R-001). No `defect`.

**Configuration audit.**

| Key | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| `filters.nsfw.safe_labels` | `profile/model.py` `names(text())`; `flags/settings.py::_safe_pair`; `fit/soft_settings.py::_safe_labels`; run-time check against the stored labels | commented in `configs/curation.example.yaml` (absent by design); set in the `variant` of `test_config_key_effect.py` and in `runs/nsfwfit/fit2/*.yaml` | `test_a_non_default_pair_is_accepted_and_reaches_the_config` (neutral+low), `test_the_cut_is_inclusive_and_sums_every_listed_label`, `test_the_safe_probability_is_the_sum_over_the_listed_labels`, `test_each_key_of_the_pair_is_in_the_stage_hash` | `test_a_bad_pair_value_is_refused_at_its_key`, `test_a_bad_value_of_the_pair_is_refused` (empty, duplicate, empty name, non-text), `test_a_bad_safe_labels_list_is_refused`, `test_a_safe_label_the_model_does_not_store_is_refused_at_run_time` |
| `filters.nsfw.safe_probability_max` | `profile/model.py` `number(FG, min=0, max=1, min_open=True)`; `_safe_pair` kind `unit_above_0`; sentinel makes the filter `not_run` | same as above | accepted 0.0002, 0.3, 1.0, `fit_from_gt`; hash test with 0.3; fit overrides via precision target and prevalence tests | 0, 1.5, -0.1, "0.2", "high", True refused (profile and S5); `test_one_of_the_pair_without_the_other_is_refused` (profile, S5, fit); `test_a_cut_of_zero_is_refused...` (fit) |
| `fit.precision_min.nsfw_suggestive`, `fit.label_sources.assumed_prevalence.nsfw`, `fit.confirm` (existing, read by the new fit) | unchanged | unchanged | `test_a_looser_precision_target_never_gives_a_lower_cut_and_a_rarer_positive_a_lower_one`; `test_the_run_fits_the_cut_resumes_...` | sentinel prevalence: `test_a_sentinel_prevalence_writes_nothing` |

No hidden default, no ignored setting, no unclassified literal.

**not_run / open.** GPU: not used. `tests/gpu_pass` real-model and smoke tests: not selected (markers). Near-duplicate leakage of the benchmark and the teacher-based explicit split: still not run. The prevalence stays a sentinel (decision 224, PM decision pending user review): no value adopted. The "always cap `reject` from the cut" choice (also when a second NSFW signal exists) is a PM decision pending user review. Fit shards resume across code changes (the shard hash holds no code version): noted in the report; a pre-existing property, not changed.

**Handoff labels.**
- **Current status:** built, tested, refit done; no Git writes (all changes are uncommitted in the worktree `tnsfwfit`).
- **What was already done:** profile keys, S5 reader, fit experiment, tests, docs (S5, G, implementation notes), schema, example comment, mutants, CPU refit and `runs/nsfwfit/report.md` section 8.
- **What the next agent must do:** review once (fresh agent), then the orchestrator commits and pushes; decide the prevalence and adopt a cut only after a measured crawl sample (decision 224); if the cut is adopted, set the pair in a profile and run S5 on a real run to see the promoted share.
- **What must not be repeated:** the pair-less overlay write (the fit must write `safe_labels` with the cut); re-running the refit under the same run id after a code change without moving a hashed setting (shards resume); a cut fitted on the argmax label or on `1 - p(neutral)` (saturates near 0.9998).

## Review 2

**Step 0 (read-only, continued).** Unknowns: none blocking. Plan: (1) byte-identity of the absent pair against a base copy (718cb22), (2) S5 and fit edge probes, (3) R-031 shard identity, (4) three mutants, (5) the named test sets. Finish line: every hunt item answered with a probe or a source line.

**Verdict: PASS. No proven P0-P2 defect.**

Evidence (scratch `.tmp/T-NSFWFIT2-r2/`, probes on copies, worktree untouched):
- **Absent pair is byte-identical.** `flags_hash`, `_filter_keys(nsfw)`, S5 rows and notes, `SoftSettings.view()` (+ sha) and the `image_digest` of a `SoftImage` match base 718cb22 exactly (`diff dump_new.json dump_base.json` differs only in the import-origin line I added; origin checked as base/new `src`).
- **Pair loads whole or not at all:** profile rule `nsfw_safe_pair`, `_safe_pair` and fit `_safe_labels` each refuse a half pair; a sentinel cut is `None` and listed by `unfitted()` (filter `not_run`), never a number; `True`, `0`, `1.5`, `"0.2"` refused. Source read plus the suite.
- **Cut semantics:** `filters.py:231-248` only fires on `none`/`review` targets, writes only `nsfw_suggestive`, action is `max(map action, uncertain)` so it never lowers; the cap to `review` applies with `reject_requires_two_models`; `<=` matches the fit's `score >= -cut` (exact negation). Safe labels not stored: refused at run time (`filters.py:217-221`) and `not_run` in the fit.
- **Stale resume:** the S5 hash and the fit view both hold `safe_labels` (and S5 the cut), the benchmark digest holds `nsfw_p` and `nsfw_labels`; changing the pair recomputes (suite + `M2`). Overlay release is symmetrical (both keys share one owner in the fit record).
- **R-031 / the worker's nudge:** not a defect of this change. `_experiment` (`fit/run.py:127`) hashes `FORMAT_VERSION`, name, `RULE_REVISIONS[name]` and the settings view by design; code identity is the manual revision (documented at `run.py:62-71`, tested by `test_fit_soft_run.py:377`). The nudge is the documented workaround; the proper lever is bumping `RULE_REVISIONS`. Not bumped here on purpose (brief: digests byte-identical).
- **Schema/model/docs:** schema entries match `model.py` (min/max open, minItems, uniqueItems); the `schema_export` test was still running when I wrote this (see below); docs (S5, G, implementation-notes, example comment) match the code. The example profile holds the pair only in a comment (as the audit says).
- **Tests:** `tests/flags`, `test_fit_nsfw_safe_probability.py`, `test_nsfw_safe_pair_profile.py`: 280 passed serially. Under `-n 2` 7 `test_s5_storage_inputs.py` tests failed once and passed alone and serially: an xdist race in my run (not investigated, not caused by this change: it does not touch that file).
- **Mutants (3, all killed):** M1 `<=` to `<` in `filters.py:234` (`test_nsfw_safe_cut.py`); M2 `nsfw_safe_labels` always in the view (`test_fit_nsfw_safe_probability.py`); M3 profile rule `!=` to `has_labels and not has_cut` (`test_nsfw_safe_pair_profile.py`).

**P3 notes (not blocking, not fixed):**
1. `fit/soft_nsfw_sources.py:55-60` and `fit/soft_inputs.py`: the fit sums the safe probabilities in `safe_labels` order, S5 (`filters.py:234`) in the model's label order; for 3+ labels listed out of model order the sums can differ by 1 ULP (probe: p=[0.2091,0.3159,0.1924,0.1322], safe [c,a,b]: 0.7174150378266979 vs 0.7174150378266978), so an image exactly on the cut can fall either side. Fix: sum in model order in the fit (`sorted(at)`).
2. A profile with the pair on a silver-decisive NSFW run gets no `soft.nsfw_safe_probability` result and no reason (`fit/run.py:249-262`); the cut stays a sentinel silently.
3. The fit note says "never rejects alone", true only while `reject_requires_two_models` is true (S5 test and doc say so).
4. The nudenet result gains `counts.recall` and new note text without a `RULE_REVISIONS["soft.nsfw"]` bump, so a shard committed before resumes with the old text (same values). Consistent with the brief; flagged because the revision comment asks for a bump when evidence changes.

`tests/profile -k schema` (includes `test_schema_export.py`): 555 passed, 1380 deselected, in 253 s (it exceeded the 120 s foreground limit and finished in the background after the verdict was written); the committed schema is in sync with the model.
