# T-REFFALLBACK

Decision 292: the no-reference fallback of the S6 router when reference features are on. R-001, R-004, R-006, R-031 (decisions 267, 288, 292). Branch `reffb` from main `93765a4`; cwd `.tmp/worktrees/reffb`.

## Task brief

- **Task name:** T-REFFALLBACK (kind: code).
- **Responsible role:** implementer (assigned agent).
- **Task difficulty and assigned model:** Claude Code, Opus 5.5 (as set by the PM; not changed by me).
- **Reasoning effort and reason:** as set by the PM.
- **Preloaded skills:** none (config-audit and handoff-report formats followed by hand).
- **Current status:** Step 0 written; waiting for PM approval. No code edited.
- **What was already done:** T-REFINFO B5 (single model, `has_references` flag and fill); E1d `runs/e1/scripts/arm292.py` (scratch arm: routing per pair, one cut set over the merged p).
- **Expected output:** brief's Goal and Done check.
- **Constraints and security cautions:** CPU only, synthetic fixtures, no `data/e1`, no commit.
- **What must not be repeated:** E1d runs; B5's pin probe (its pin test stays and guards the off path).
- **Ignored evidence paths:** None: the verdict rests on tracked code and tests only (no `runs/`, no `configs/**/*.local.yaml`).

### Research required before code

Project-owned code only, no external API (cited below in Step 0).

### Configuration impact

New optional block `router.reference` (absent = references off; present = every inner key required): `features`, `artifact`, `present_p_min`, `absent_p_max`, `absent_proto_cos_max`, `candidate_p_min` (cuts: `fit_from_gt` sentinels until the fit, decision 223 analogue when `present_auto_accept` is false). `router.calibrator.features` loses the reference names and `has_references`. `router.candidates.reference_ann: true` needs the block. Schemas: `profile.v0`, `router_calibrator.v0` (enum), new `router_reference_calibrator.v0`. Read rules: S6 + FIT.

## Step 0

### What exists (source-verified)

- One head scores every concept pair: `route_shard` predicts `cal.concept` on all own and candidate rows (`router/run.py:548-557`); B5 rows add `ref_*_z` and `has_references` (`run.py:376-398`, `_ref_values` `run.py:419-430`: presence = `ref_centroid` not null).
- `has_references` / reference names are allowed in `router.calibrator.features` (`profile/model.py:53-62, 964`; `settings.py:18-22, 182-189`), fill for the z values (`calibrator.py:26`).
- The calibrator artifact carries `identity.reference_ann` (`calibrator.py:129-145`; written `fit/router.py:396`; shape `fit/artifacts.py:40-48, 112`; external `fit/external.py:103`).
- Off path pins: stage hash adds `reference_ann` only when true (`run.py:121-122`); input digest adds `references:` only when `reads_references` (`run.py:205-208`, `settings.py:58-63`); fit view adds `reference_ann` only when true (`fit/cal_settings.py:211-215`); B5 `test_s6_refann.py::test_pin` pins main's bytes.
- Fit: rows from `router_pairs` (`fit/pairs.py:264-402`, via `cal_inputs.py:368-388`), one concept head and one cut set in `_fit_router_split` (`fit/router.py:345-437`); the same cut code runs per fold in `cv.py:124-168, 247-365`; `owned.py:26-32` maps cut keys to the artifact key; `combine.py:36` adopts `candidate_strong`; S8 reads `router.candidate_strong_p_min` (`decision/policy.py:186, 323-327`).
- E1d `arm292.py:42, 115-124, 203-211`: route per pair by `has_references`; reference head = A's features + the `ref_*` z, fitted on `has_references` 1 rows only; A's head on the rest; then ONE cut set on the merged p (`arm292.py:145-164`). Reused: the routing unit, the reference fit set and feature list. Not reused: the merged cuts (they move the no-reference cuts, against decision 292) and the scratch status.

### Answers (1)-(5)

1. **Artifact shape: two artifacts.** `router.calibrator.artifact` keeps today's `router_calibrator.v0` file, byte-identical to the references-off fit (same rows, same head, no `reference_ann` mark). `router.reference.artifact` names a new file `router_reference_calibrator.v0`: one `concept` head (features = `router.reference.features`, fill for its nullable names), identity `embedding_model_id`, `fit_id`, `evidence_report`, `reference_ann` (bool, always written). The keyword head stays in the old file only (keyword features hold no reference name). Rejected: one file with two heads (its bytes and hash would change whenever references are on, and the old artifact would no longer be the references-off artifact).
2. **Fit side.** `load_cal_inputs` builds the no-reference rows exactly as today (`router_pairs(..., reference_rows=None, reference_ann=False)`, old features), so `_fit_router_split` sees today's rows and writes today's head and cuts. When `router.reference` is present it builds a second row set with `router.reference.features` and the reference rows, and keeps only pairs whose concept has references (`RefValues.present`, carried as a row attribute, not a feature); the reference head and the reference cuts (present, absent, candidate) are fitted on that set only, as new results `router.reference.calibrator|present|absent|candidate` with owned keys `router.reference.*`.
3. **Profile keys.** `router.reference` optional block (absent: off, nothing new needed in any existing profile); when present every inner key is required and refused when absent; `features` must hold at least one `ref_*_z`; `has_references` leaves the enum (it is constant 1 on the reference set, and the branch is chosen by presence); `router.calibrator.features` refuses a reference name ("decision 292: they belong to router.reference.features"); `reference_ann: true` without the block is refused (ANN-only candidates are concepts with references).
4. **Identity.** Off (block absent): S6 stage hash, input digests, S6 rows, fit view, fit stage hash and the calibrator file all unchanged (differential test against main's fixtures plus B5's `test_pin`). On: the S6 stage hash gains `reference` (features, artifact, cuts) and the reference artifact's sha256; the S6 input digest keeps B5's `references:<attempt>` part; the fit view gains `reference` (features, artifact); the old artifact bytes stay those of the references-off fit. `reference_ann` identity moves from the old artifact to the reference artifact; an old artifact carrying `reference_ann` (only E1's B5 files in `data/e1`) is refused with a refit message.
5. **`data/e1`: not needed.** Synthetic CPU fixtures only; the PM can remove the `trefinfo` worktree (E1d scripts live in the main checkout's `runs/e1/scripts/`, not in it).

### Unknowns and failure modes

- Byte identity of a no-reference p when its batch differs (refs on removes the reference pairs from the old head's batch): `x @ coef` is per-row with 5 columns; E1d saw byte-equal p across different batches (`T-REFINFO.md:1408, 1415`). Assumption, guarded by the mixed-concepts test.
- An ANN-only candidate whose `ref_centroid` is null (its only reference is the image itself): routed to the old head (margin null, the old fill); it does not exist with references off, so identity holds.
- Scope size: per-branch cuts touch `cv.py` (folds), `combine.py`, `external.py`, `owned.py` and S8 `candidate_strong_p_min`. That does not fit about 80 calls (question 1).
- Schema export and digest pins move with the enum change (`profile.v0`, `router_calibrator.v0`).

### Questions (ranked; proposed answers)

1. **Cuts of the reference branch.** Decision 292 fixes the old cuts for no-reference pairs only. Proposed (ambitious, R-004): the reference branch has its own fitted cuts (present, absent, candidate) on the reference pairs. Narrow option dropped: one shared cut set applied to both heads (the old cuts were never measured on the reference head's p). Confirm?
2. **Phase split.** Proposed: this task builds the split scope (`confirm_scope: test_split`): profile, two artifacts, S6 routing, fit. A reference block with `confirm_scope: folds`, an external fit, or the `combine` mode is refused with a clear message until phase 2 (T-REFFALLBACK-2: folds, combine, and S8 `candidate_strong_p_min` per branch). Until then S8 uses the one existing `candidate_strong_p_min` with the reference block on, and that is logged as a known limit. Accept, or require all of it here (about 150+ calls)?
3. **`has_references` removed from the profile and artifact enums** (proposed: yes; B5 profiles that list it are refused with a decision-292 message). Keep it as a deprecated name instead?
4. **`reference_ann: true` without `router.reference`**: proposed refused. Today B5 allows it with the old head.
5. **Reference head features**: proposed a free list from the enum with at least one `ref_*_z` (E1d used the old 5 + 3 z); no default.

### Sweep: readers of `has_references`, `reference_ann`, `reference` in `src/curation/router` and `src/curation/fit`

| Reader (file:line) | What | Verdict |
|---|---|---|
| `router/settings.py:18-22` `REFERENCE_FEATURES`, `HAS_REFERENCES` | names | keep the z names; `HAS_REFERENCES` remove |
| `router/settings.py:55-63, 76-83, 159` `reference_ann`, `reads_references` | toggle, read gate | change: `reads_references` = block present; `reference_ann` needs the block |
| `router/settings.py:182-189` `check_reference_features` | indicator rule | remove; replace by "no reference name in `router.calibrator.features`" |
| `router/calibrator.py:21-26` `NULLABLE` | fill names | keep |
| `router/calibrator.py:129-145` identity `reference_ann` | old artifact | change: refused on the old artifact; checked on the reference artifact |
| `router/run.py:102-129` `stage_hash` | identity | change: `reference` part only when on |
| `router/run.py:201-209` input digest | identity | keep (gate from `reads_references`) |
| `router/run.py:360-430` `RefValues`, `_feature_row`, `_ref_values` | features | keep; drop the `has_references` entry |
| `router/run.py:433-489` `concept_pairs` | one code path | change: per pair branch (presence) and the row for its head |
| `router/run.py:536-557, 597-630` `route_shard`, `_reference_rows`, `_own_features` | scoring | change: two heads, per-branch cuts for the own band and `candidate_p_min` |
| `router/inputs.py:100-105, 213-245` reference reads | inputs | keep |
| `router/tables.py:20` `VIA_REFERENCE*` | candidate route | keep |
| `fit/cal_settings.py:20, 48, 134-141, 174, 211-215` | fit view | change: `reference` view (only when present); drop `check_reference_features` |
| `fit/cal_inputs.py:85-111, 368-388` | fit rows | change: old rows as today plus reference rows when the block is present |
| `fit/pairs.py:278-402` `router_pairs` | fit rows | change: row carries presence; leak guard keep |
| `fit/router.py:388-437` artifact doc, `reference_ann` mark | fit | change: old doc never marked; reference doc and results added |
| `fit/artifacts.py:40-48, 112` `_Shape` | write check | change: route the reference schema to its reader |
| `fit/external.py:103` | external fit | change: refuse with the reference block (phase 2) |
| `fit/inputs.py:22, 74` `concept_reference_rows` | GT rows | keep |

### Plan

1. Settings and profile (`profile/model.py`, `router/settings.py`, `fit/cal_settings.py`, schemas, example comment, read rules).
2. Reference artifact reader (`router/calibrator.py`): `parse_reference_calibrator`; old artifact refuses `reference_ann`.
3. S6: `concept_pairs` branch per pair, `route_shard` two heads and branch cuts, stage hash.
4. Fit: rows, reference head and cuts, artifacts writer, refusals of folds/external/combine (per question 2).
5. Tests, docs (`docs/stages/S6-router.md`, `docs/implementation-notes.md`, the fit doc of the router fit), lint, mypy, 4-8 mutants, audit, handoff.

### Test plan (through `test_slot.py`, `-n 2`, basetemp `<root>/.tmp/reffb/bt`)

- `test_ref292.py` (new): off path byte-identical to main (S6 rows, stage hash, calibrator artifact sha256 on main's fixtures, beside B5's `test_pin`); a concept without references with the block on gets exactly the no-reference p and band (`float.hex`); the reference fit set holds only pairs with references; the old artifact with the block on equals the references-off artifact; override and refusal tests for each new key; `has_references` and reference names in `router.calibrator.features` refused; `reference_ann` without the block refused; folds/external/combine refused with the block.
- Class sets: `tests/router`, `tests/fit`, every test importing a changed module, the configs sweep (`rg -l "configs/" tests`), `test_config_key_effect.py`, the digest-pin suites, `tests/profile/test_schema_export.py`. `test_evidence_hash_scopes`, `test_json_depth`: `not_run` (do not exist).
- Mutants 4-8 on the changed lines (scratch copy, `-o pythonpath=<copy>`).

## Steps

- Steps 1-3 (profile, settings, calibrator, S6) built: `router.reference` optional block + read rule + route-mode decision-223 tolerance; `Enum.retired` refuses `has_references` with the decision-292 reason; `RouterSettings.reference`/`branch()`; `_cuts` shared; `parse_reference_calibrator`; old artifact refuses `reference_ann` in any form (CD1); `concept_pairs(ref_features=)` per-pair branch; `route_shard` two heads, branch cuts for band, priority, `candidate_p_min`; stage hash parts only when on. One rule slip: a `sed -i` on a tracked file was blocked by the hook, nothing written; redone with Edit.
- Step 4 (fit) built: `CalSettings.reference_features/_artifact` (router fit only; view `reference` only when present); `cal_inputs` builds the no-reference rows with references off (no reference rows, no ANN) and, with the block, a second `router_pairs` call whose `REFERENCE_HEAD` rows are kept; `fit_router` fits the split scope on the non-reference rows (old artifact never carries `reference_ann`) and appends `_fit_reference` (head + present/absent/candidate via the shared cut code, held old cuts dropped from its bounds, results `router.reference.*`); `SCALE_BOUND` gains the three reference probability cuts; artifact writer routes `router_reference_calibrator.v0` to its reader; folds scope, external fit, `combine` refuse with `REFERENCE_PHASE2` (names T-REFFALLBACK-2).
- Schemas: `router_calibrator.v0` (no `reference_ann`, no reference names), new `router_reference_calibrator.v0` (identity `reference_ann` boolean, required), `profile.v0` from a scratch export (`cmp` SAME, `export --check` exit 0).
- **Stopped at the step budget (about 95 of about 80 calls).** Checks on these bytes: `mypy src` and `mypy --platform linux src`: "Success: no issues found in 309 source files"; `ruff check src`: "All checks passed!"; `ruff format --check src`: "8 files would be reformatted, 301 files already formatted" (my edited files; layout not applied yet). No test run yet.

### Remaining (not done; needs a budget extension)

1. `ruff format` layout of the 8 files, applied by Edit.
2. Existing tests that pin B5 behaviour and must change: `tests/router/{test_s6_refann.py, test_s6_calibrator_ann.py, test_s6_schemas.py, s6_helpers.py, s6_pin_case.py}`, `tests/fit/{test_fit_refann.py, test_fit_round1.py, test_fit_cal_fits.py, cal_helpers.py}`, `tests/profile/{test_validation.py, test_config_key_effect.py}` (they use `has_references`, the old-artifact `reference_ann` mark, or `check_reference_features`).
3. New `tests/router/test_ref292.py`: off path byte-identical (B5 `test_pin` + calibrator sha256), mixed concepts (no-reference pair p and band equal to references off by `float.hex`), reference fit set = `REFERENCE_HEAD` rows only, CD1 (old artifact refuses `reference_ann` true/false; reference artifact refuses missing / "true" / 1), override and refusal per new key, `has_references` retired message, `reference_ann` without the block, phase-2 refusals.
4. Class test sets via `test_slot.py`; 4-8 mutants; example profile comment (`configs/curation.example.yaml:442`); docs (`docs/stages/S6-router.md`, `docs/implementation-notes.md`, fit doc); Configuration audit; pre-mortem; Handoff.
5. CD1 sweep of the other readers: `fit/artifacts.py` uses the real readers (same checks); `router/calibrator.py` `_head` and `_tree` check member sets exactly; to verify during step 3.

### Extension (about 60 calls, PM approved)

- Format applied by Edit (20 hunks): `ruff format --check src`: "309 files already formatted".
- B5-pinning tests changed, one reason each (decision 292 only): `s6_helpers.py` (the old double no longer writes `reference_ann`; new `S6_REFERENCE` and `s6_reference_doc` doubles); `test_s6_refann.py` (`FULL` loses `has_references`; ANN tests take the block; `test_null`/`test_merge` check per-branch features; `test_fill` moves to the reference reader; `test_indicator_required` checks the new refusal; `test_pin` and `MAIN_PIN` unchanged); `test_s6_calibrator_ann.py` (the mark moves to the reference artifact; CD1 cases); `test_s6_schemas.py` (both schemas; the old one refuses the member in any form); `test_fit_refann.py` (the toggle needs the block; the indicator rule replaced; plus a fit-set test and phase-2 refusals); `test_fit_round1.py` (the toggle leaf takes a block; two new optional view fields); `test_fit_cal_fits.py` (the old artifact never carries the mark and equals the references-off document); `test_validation.py` (B5 indicator override replaced by a block override; two refusals; the retired-name message); `test_config_key_effect.py` (new: the block moves S6 and FIT only). `cal_helpers.py` and `s6_pin_case.py` unchanged (they still hold `reference_ann: false`, valid).
- New `tests/router/test_ref292.py`: mixed concepts (`float.hex` equality of the no-reference pair's p, band, priority, prototype, candidates), branch cuts, half-configured refusal, override and refusal of every key, missing key, toggle without the block, reference fit set.
- Targeted run (new and changed files): 1337 passed, 2 failed, both wrong expectations in my new test (double coefficients; a plain string is not a sentinel), fixed; rerun 36 passed, 1 failed (my threshold: sigmoid(-3) = 0.047), fixed. The S6 pair of files is not rerun on its own; the class run below covers it.
- Docs: `docs/stages/S6-router.md` (reference branch, both limits), `docs/implementation-notes.md` (T-REFFALLBACK (1)-(6)), `configs/curation.example.yaml:442` comment. The fit doc of the router fit is the same S6 paragraph (fit rows and results); there is no separate router-fit doc to edit (assumption from `rg`: no other doc names `router_pairs` beside it).

### Configuration audit

| Value | Key | Validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| Reference branch on/off | `router.reference` (optional block) | `model.py` `_optional`; `RouterSettings.from_values`; `CalSettings` | comment, absent | `test_ref292::test_every_reference_key_reaches_the_settings`, `test_validation` block override | `test_a_missing_reference_key_is_refused` (6), `test_validation` incomplete block | configurable |
| Reference head features | `router.reference.features` | enum + `check_reference_head_features` (S6, fit) | comment | same test (`z, ref_topm_z`) | `at least one`, retired `has_references` (S6, fit) | configurable |
| Reference artifact | `router.reference.artifact` | `_filename`; differs from the calibrator's | comment | same test (`ref2.json`) | separator, `must differ` (S6, fit) | configurable |
| Reference present / absent / proto / candidate cuts | `router.reference.*_p_min/_max` | `_cuts` (decision 223 sentinel rule, band order), `_fraction` | `fit_from_gt` | same test (0.8 / 0.2 / -0.5 / 0.4), `test_the_reference_cuts_apply_only_to_pairs_with_references` | 1.5, 0.99 (order), 2, text | configurable (fitted, R-004) |
| ANN toggle needs the block | `router.candidates.reference_ann` | `REFERENCE_ANN_NEEDS_BLOCK` (S6, fit) | `false` | `test_s6_refann` ON | `test_the_ann_toggle_needs_the_block`, `test_fit_refann::test_indicator` | configurable |
| No reference name in the old head | `router.calibrator.features` | `check_calibrator_features` | unchanged | unchanged list | `test_indicator_required`, `test_fit_refann::test_indicator` | configurable |
| `has_references` | retired enum value | `Enum.retired` | removed | n/a | `test_the_retired_indicator_is_refused_with_the_decision_292_reason` | protocol-bound |
| Schema ids, head name, cut-key names | `REFERENCE_SCHEMA_ID`, `REFERENCE_HEAD`, `REFERENCE_NAMES`, `REFERENCE_CUT_KEYS` | schema files | n/a | `test_s6_schemas` | `test_s6_schemas` | protocol-bound |
| Phase-2 refusal text | `REFERENCE_PHASE2` | folds, external, combine | n/a | n/a | `test_the_phase_2_scopes_refuse_the_reference_block` | safety-bound (not built) |

### Pre-mortem (own new code)

- A no-reference pair moves when the block is on (batch, order or feature mix-up): `test_ref292` compares `float.hex` of p, band, priority with a run without the block.
- A reference cut applied to a no-reference pair or the reverse (`branch()` keyed by the wrong set): `test_the_reference_cuts_apply_only_to_pairs_with_references` (cut 1.0 vs 0.0).
- The old artifact changes with the block on (fit rows include ANN or reference rows): `test_fit_cal_fits` and `test_the_reference_head_is_fitted_on_reference_rows_only_and_the_old_artifact_stays` (every no-reference result equal).
- An overlay keeps a reference cut after the reference head is refitted: `SCALE_BOUND` entries for the three probability cuts (no dedicated test: not_run, see below).
- Held reference cuts from an earlier overlay are not read when bounding a new reference cut, so a merged profile could hold absent ≥ present; S6 refuses it at load (`_cuts` band order), so the failure is loud, not silent (noticed, not done).

### Class-set run (`.tmp/reffb/class_sets.sh`, one pytest run, `-n 2`, through `test_slot.py`)

- Result: **18 failed, 2494 passed in 652.97 s.** The log keeps only the last 40 lines (`run_tests.sh` ends in `tail -40`), so only one failure cause is visible.
- `tests/profile/test_config_key_effect.py::test_every_read_rule_matches_some_key_of_the_profile`: "rows matching no key (stale after a schema change): ['router.reference.**']". Cause: the new read rule matches no key of the example profile, which leaves the optional block out. Fix still open: either the example ships the block, or that test learns about optional blocks.
- `tests/fit/test_external_cut.py`: 17 failures (combine, external and scale-bound tests). Cause not read (the log is truncated). Suspects, unverified: the `combine` refusal's `thaw(config.values)` meeting a test double, and `test_the_owned_key_is_scale_bound_and_the_table_names_only_pointer_keys` meeting the new `SCALE_BOUND` pointer `router.reference.artifact`.
- The example-profile comment edit landed while this run was going; the configs sweep may have read either version.
- not_run: mutants (budget spent); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); base temp `<project root>/.tmp/reffb/bt` measured afterwards: 721 MB (about 0.70 GB; `du -sh`, the background `du` exited 0, nothing left running); not purged yet.

## Handoff

- **Current status:** build complete; lint, format and mypy clean (`ruff format --check src`: "309 files already formatted"; mypy was last run before the test-only edits). Class sets: 18 failed, 2494 passed. **Not done:** the 18 failures, mutants, the final mypy/ruff rerun, the purge of `.tmp/reffb/bt` and the cleanup of `<worktree>/.tmp/reffb`. Budget spent again (about 63 of 60), so stopped per the brief.
- **What was already done:** everything in `## Steps` and `### Extension`: code, schemas, the 11 B5-pinning tests changed with reasons, `test_ref292.py`, docs, audit, pre-mortem. `test_s6_refann.py::test_pin` is unchanged and green.
- **What the next agent must do:** (1) change `run_tests.sh` to keep the full log, then rerun `tests/fit/test_external_cut.py` and `tests/profile/test_config_key_effect.py` and fix their causes; (2) rerun the class sets once; (3) run 4-8 mutants (branch choice in `concept_pairs`, `RouterSettings.branch`, the `cand_p` head filter, `_as_reference`, the reference row filter in `cal_inputs`, the old-artifact `reference_ann` refusal); (4) rerun ruff and mypy x2, purge `bt` with `purge_tmp.py purge-children .tmp/reffb bt`, remove `<worktree>/.tmp/reffb`.
- **What must not be repeated:** the Step 0 research; the format edits; the B5 test rewrites (listed above); the E1 runs.

### Known limit (PM answer 2)

S8 applies the one `router.candidate_strong_p_min` and `router.absent_p_max` to every pair, including reference-branch pairs, until T-REFFALLBACK-2. `router.absent_p_max` (S8's own-concept rejection signal, `decision/settings.py:87`) is a second instance beyond the brief's `candidate_strong_p_min`.

## Finish round

### Step 0 (finish round)

- **Research (pytest 9.2.0, installed `--help`):** `--tb=short`, `-rfE`, output redirected to a file, no `tail`. Runner `<worktree>/.tmp/reffb/run_full.sh`; full log `<root>/.tmp/reffb/two.log` (the two files: 18 failed, 62 passed, the same 18 as the class run).
- **Old `bt` not purged:** `purge-children .tmp/reffb bt` refused it ("protected tree ...\bt\popen-gw0\f16\p\runs", a test fixture named `runs`; freed ~0.00 GB). Only a marked base temp may hold protected names, and `adopt` is PM only. Conservative choice (PM decision pending): new marked base temp `base-temp create .tmp/reffb/fin` (nonce 8c839eb9...), pytest `--basetemp <root>/.tmp/reffb/fin/bt`, purged with `purge-children .tmp/reffb fin`. The old `bt` (about 0.70 GB) needs `base-temp list` + `adopt` by the PM, then the purge.

| # | Failures | Traceback (full log) | Cause class | Cause | Fix |
|---|---|---|---|---|---|
| F1 | `test_external_cut.py`: 16 (overlay stricter cut x3, two-confirmed-cuts x3, all combine and gold-refit tests, `run_fit_hands_the_hash...`) | `combine.py:216 in run_combine: AttributeError: '_Config' object has no attribute 'values'` | new refusal on a shared code path that other scopes reach | the decision-292 `combine` refusal reads `config.values`; the labelled double `_Config` (`test_external_cut.py:446`) models only `config_hash()`. The real caller (`fit/__main__.py:173-181`) passes a loaded `Config` (`profile/config.py:98-99`, `values: FrozenDict`): not a product defect | test: `_Config` gains `values` = an empty map (a profile without `router.reference`, references off, which these tests mean). The builder's lead confirmed |
| F2 | `test_external_cut.py::test_the_owned_key_is_scale_bound_and_the_table_names_only_pointer_keys` | `:802` set equality: extra `router.reference.present_p_min`, `.absent_p_max`, `.candidate_p_min` | new table entry in a protocol table pinned by a test | `owned.py:39-42` adds the reference head's cuts; the readers handle them generically (`overlay.py:202, 283`; reference result names its artifact `fit/router.py:527, 535`, hashed by `artifacts.py:172-183`); `test_every_scale_bound_key_goes_when...` (`:779`, parametrized over `SCALE_BOUND`) passed for the 3 new keys. Stale pin | test: the pin adds the 3 keys and `router.reference.artifact` in `SCALE_BOUND.values()` (decision 292: a second head, a second scale). The builder's lead confirmed |
| F3 | `test_config_key_effect.py::test_every_read_rule_matches_some_key_of_the_profile` | `['router.reference.**']` matches no key | optional block the profile-wide checks do not know | the `variant` fixture (`:24-59`) holds no `router.reference`, so the rule `reads.py:232` matches nothing; `test_every_leaf...` (`:136`) and `test_changing_a_key...` (`:155`) also never see the reference leaves | test: the `variant` fixture gives the block whole (the existing pattern for optional pairs, `:41` T-NSFWFIT2), cuts copied from the profile's router cuts; `test_reference_block_moves_s6_and_fit_only` (`:182`) takes its baseline from the variant without the block |

**F3 choice:** the fixture carries the block, so the stale-rule check, the every-leaf owner check and the per-leaf hash-move check cover all 6 reference keys. Rejected: shipping the block in the example profiles (against decision 292, references stay off); an allowlist of optional patterns in the stale check (a stale optional rule would then never be caught, which defeats the check).

#### RCA class sweep

| Check or caller (file:line) | Iterates / reaches | Reference block or refusal reaches it correctly? |
|---|---|---|
| `profile/reads.py:232` rule `router.reference.**` -> S6, FIT | read rules | yes; matched only when a profile holds the block (F3) |
| `profile/reads.py:440-461` decision-223 tolerance for the reference cuts | sentinel leaves | yes; covered by `test_ref292` (green in the class run) |
| `profile/reads.py:365, 378, 392-403, 420, 483, 489` (`readers`, `matching_rules`, `iter_leaves`, stage inputs) | every leaf | yes, generic; `test_config_key_effect` sees the reference leaves only after the F3 fix |
| `tests/profile/test_config_key_effect.py:136, 145, 155, 173, 182, 203` | leaves of `variant` | F3 fix; `:173` (`reference_ann` true) stays valid with the block present |
| `profile/load.py:168, 215` `flat_values` | every leaf | generic; no reference special case needed |
| `fit/owned.py:33-46` `SCALE_BOUND` -> `overlay.py:202` `_replaced_scale`, `:283` merge | scale-bound keys | yes (pointer `router.reference.artifact` adopted at `fit/router.py:527`); F2 is the pin only |
| `fit/owned.py:18, 57` `OWNED_KEYS`, `release_to_owner`; `overlay.py:251, 278` | owned keys | not reached: no reference key is owned (combine refuses with the block, phase 2) |
| schema export `tests/profile/test_schema_export.py` (`profile.v0`) | schema keys | yes; green in the class run (`export --check` exit 0 earlier) |
| configs sweep (`rg -l "configs/" tests`) | example profiles | yes; no example holds the block; green in the class run |
| `fit/combine.py:216` refusal <- `fit/__main__.py:181` (real `Config`) | combine | yes; `test_fit_refann.py:98-117` (double with `values`); F1 is the other doubles |
| `fit/external.py:99-102` refusal <- `fit/external_run.py:54` | external fit | yes; reads `CalSettings.reference_features`, so doubles without the block pass (no failure) |
| `fit/router.py:345-347` folds refusal <- `fit/run.py:222`; `fit_router_folds` direct calls only in tests (`test_fit_cv.py`, `test_abspop_fit.py`) | folds | yes; the direct test calls use settings without the block |

**Fix plan:** test-only edits (F1 `_Config.values`; F2 the pin set; F3 fixture + baseline), no `src/` change (none of the 18 is a product defect). Then the two files, then the class sets once (runner kept, full log), 4-8 mutants on scratch copies, ruff + format + mypy x2 on `src` and `tests`, purge `fin`, remove `<worktree>/.tmp/reffb`, the four labels.

### Finish-round steps

- Fixes (tests only, one reason each): F1 `test_external_cut.py` `_Config.__init__` sets `values = {}` (decision 292: `combine` reads the router block to refuse it; the double is a profile without it); F2 the `SCALE_BOUND` pin adds the 3 reference cuts and the pointer `router.reference.artifact` (decision 292: the reference head is a second scale); F3 `test_config_key_effect.py` `variant` gives `router.reference` whole (cuts copied from the router cuts) and `test_reference_block_moves_s6_and_fit_only` compares with the variant without the block.
- The two files (`two2.log`): **80 passed in 97.89 s**. Next: the class sets once.
- **Finding on the builder's class run:** `class_sets.sh` built its list with `rg`, which is not on Git Bash's PATH, so `targets.txt` held only 5 entries (`tests/router`, `tests/fit`, 3 profile files): the configs sweep, the pin suites and the importers outside router/fit never ran. New list `targets2.txt` (54 entries) from the Grep tool: the configs sweep (20 files), importers of `curation.(router|fit|profile)` and of the changed modules (92 files), the pin suites (`tests/dedup/test_crop_off_path_pins.py`, `tests/ground_truth/test_t020b_pins.py`, `tests/fit/test_noise_other_pins.py`, `tests/fit/test_report_pin.py`); `real_models`/`gpu_smoke` tests are opt-in by `-m` (`tests/gpu_pass/conftest.py:49-53`), so they deselect. Run `class2.sh` started.
- Lint while it ran: 6 changed test files needed layout (8 hunks, applied by Edit); mypy (pyproject `files`, as CI `python -m mypy`) showed 10 errors in my task's tests: `test_s6_refann.py` `route()` (the profile-override `**dict` matched `ref_coef`: now positional-only, `test_ref292.py:50` passes it by position) and `test_s6_schemas.py:101` (loop variable reused with another type: renamed). These three files changed after the class run collected: delta rerun planned.
- Class sets (`class2.log`, one run, `-n 2`, through `test_slot.py`): **4094 passed, 15 skipped in 692.39 s** (skip reasons not listed: `-rfE` reports failures and errors only). Delta on the three files changed after collection (`delta.log`): **66 passed in 17.25 s**.
- Mutants (`mut/run_mutants.sh`, one changed file copied per mutant, loaded through a `sitecustomize` meta-path hook on `PYTHONPATH`, so only that module comes from the copy, workers included; `.loaded` marker proves the copy was imported. Deviation from `-o pythonpath=<copy>`: a one-file copy on `pythonpath` cannot shadow a module inside the regular package `curation`). M1 branch choice in `concept_pairs`: killed (`test_ref292.py:167`); M2 `RouterSettings.branch` ignores presence: killed (`test_ref292.py:76`); M3 `cand_p` head filter dropped: killed (ValueError, mixed feature widths at `run.py:621`); M4 `_as_reference` keeps `router.*` names: killed (`test_fit_refann.py:97`); M5 reference row filter in `cal_inputs` dropped: **survived** first (no test drove `load_cal_inputs` with the block), killed after the new test `test_load_cal_inputs_keeps_only_the_reference_head_rows_of_the_reference_call` (`test_fit_refann.py`, labelled doubles: `_loaded` harness and a `router_pairs` double; also checks the first call is references-off); M6 old-artifact refusal only for `true`: killed (`test_s6_calibrator_ann.py:36`, the `False` case). 6/6 killed.
- Final checks on the final bytes: `ruff check src tests`: "All checks passed!"; `ruff format --check src tests`: "664 files already formatted"; `python -m mypy` (pyproject `files`) `--platform win32` and `--platform linux`: "Found 8 errors in 2 files (checked 570 source files)", all 8 in `tests/vlm/test_resopt_vlm.py:405` and `tests/vlm/test_resopt_fix1.py` (98, 114, 286-295): unchanged since base `93765a4` (commit `dc26b46`) and importing only `curation.vlm`/`curation.storage`, which this task does not change; 0 errors elsewhere. `test_fit_refann.py` reran after its last edit: 9 passed; M5 rerun killed.
- Cleanup: `purge-children .tmp/reffb fin`: "removed fin (0.00 GB)" (51 KB at purge; pytest recreates the base temp each run, peak not measured). `purge-children .tmp/worktrees/reffb/.tmp reffb` **refused** ("busy worker cwd": my own session), not retried; 133 MB (scripts, logs, mypy cache, mutant copies) for the PM to remove after this session. Full logs kept: `<root>/.tmp/reffb/{two,two2,class2,delta,m5test}.log`. Nothing left running (every run was foreground or finished; the two background tasks exited).

### Pre-mortem (finish-round code, tests only)

- The `variant` block could hide a reference key that loses its read rule: the every-leaf owner check now fails for it (the block is in the fixture).
- `_Config.values = {}` could hide a combine refusal regression: `test_fit_refann::test_the_phase_2_scopes_refuse_the_reference_block` keeps the block-on case.
- The M5 test's `router_pairs` double could drift from the real signature: it records keyword names only and asserts the off call carries none of the reference arguments, the same contract `test_ref292` checks on the real function.

### Noticed, not done

- 8 mypy errors in `tests/vlm/test_resopt_vlm.py`, `tests/vlm/test_resopt_fix1.py` on base (`python -m mypy` as CI runs it): CI's mypy step would be red independently of this task.
- `class_sets.sh` silently ran 5 targets because `rg` is missing from Git Bash: any brief that builds test lists with `rg` in `sh` scripts shares the gap.

### Finish-round handoff

- **Current status:** done check met except the worktree scratch removal (refused by policy, PM action). F1-F3 fixed in tests (no `src/` change); class sets green on one run (4094 passed, 15 skipped) plus a 66-test delta; 6/6 mutants killed; ruff, format clean; mypy clean outside 8 base errors; `fin` purged. Not committed.
- **What was already done:** Step 0 RCA and sweep tables; the three fixes with one reason each; the target list rebuilt (54 entries) and the class sets run once; layout of 6 test files; mypy fixes in `test_s6_refann.py` (`route` `ref_coef` positional-only) and `test_s6_schemas.py` (loop name); new M5-killing test in `test_fit_refann.py`.
- **What the next agent must do:** PM: remove `<worktree>/.tmp/reffb` (133 MB) after this session ends; review the change (high-risk routing per decision 292: two reviewers per AGENTS 13); decide the base mypy errors in `tests/vlm/test_resopt_*`; T-REFFALLBACK-2 (folds, external, combine, S8 per-branch cuts).
- **What must not be repeated:** the RCA sweep; the class-set run on these bytes; mutants M1-M6; the format and mypy fixes; the builder's earlier work listed under "What must not be repeated" above.

*Finish line:* the tests above green; ruff, `ruff format --check`, mypy (Windows and `--platform linux`) clean with quoted output; docs updated; audit rows; `## Handoff` with the four labels.
