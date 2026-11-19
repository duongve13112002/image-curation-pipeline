# T-E2ELARGE live-run fix: calibration fits refuse the item-level dev/test split

Parent: `tasks/active/T-E2ELARGE.md` (decisions 358-364). Kind: code. R-IDs: R-001, R-004, R-006, R-007.

## Live evidence (PM, 2026-11-19, main `12bb1b8`)

- Procedure `tasks/active/T-E2ELARGE-cfg.md` step 3.4 (router fit, `--router --router-only`, scenarios `web-folders-cal`, `mixed-crawl-cal`, `root-files-cal`, `gold-copy-cal` on `data/e2elarge-cal`) exits 2 in 2 s: `refused: folder '006.basketball-hoop' of scenario web-folders-cal has images on both split sides; the builder never mixes sides` (`src/curation/fit/inputs.py:134-137`, `folder_items`, called from `load_inputs` line 452-460 for every `HEALTH_KINDS` scenario, before `run_experiments` sees `router_only`).
- Calibration key (`data/e2elarge/key/calibration/**/labels_gt.parquet`, PM read-only probe): `web-folders-cal` 2,375 rows, 100 folders, all 100 on both `dev` and `test`; folders joined by a shared `split_group` form 9 components, the largest 92 folders. `gold-copy-cal` 358 rows, 13 folders, 12 mixed, one component. So a folder-level dev/test split of the calibration side is not possible without changing the corpus (near-duplicate groups bridge folders).
- Step 3.7 (`--vlm-calls`, no `--router-only` allowed by `run.py:408-411`) would hit the same `load_inputs` refusal, and without a restriction it would also run the folder-health fit on these benchmark-labelled roots.

## Steps

### Step 0 (user-approved scope, decision 363; written before any fix)

Unknowns: none blocking. PM decision pending user review (kept from the brief): item-level calibration split stays; the honest test is the held-out side, the calibration test split only confirms a fit. Plan and finish line: (1) `load_inputs` builds only the families a run executes; (2) one restriction flag covers the router and VLM fits; (3) their own refusals stay; (4) the report records the restriction; (5) procedure and docs; (6) tests (fail before, pass after) and 3-10 mutants. Done when the tiny e2elarge test loads the restricted set and the unrestricted health load still refuses.

### Root cause (S31)

`run_fit` calls `load_inputs(store, config, scenario_ids)` unconditionally (run.py:415) and it builds every family whose scenario kind is present: `folder_items` for each `gold_baseline`/`merged_folders`/`wrong_folder` scenario (inputs.py:452-460), which refuses a folder with images on both split sides (inputs.py:134-137), and reads S3 health tables, the S4 audit and the S0 files of every such scenario. `--router-only` (run.py:314-339) only skipped the *experiments* after loading, so the loading refusal fires before `run_experiments` sees the flag. The calibration fits load their own inputs in `load_cal_inputs` (cal_inputs.py:222), which has no folder-side rule (`truth_of` splits per image, pairs.py:121-162) and keeps the rules that protect it: `one_build` and `content_splits` over its `CAL_KINDS` scenarios.

### Class audit: "a fit run that refuses or fits on inputs of a fit it does not run"

| Input family | Built by | Refusals it raises | Run by | Hit on the e2elarge calibration key shape (item-level dev/test, folders on both sides, `split_group`, one fingerprint, unique contents per side) |
|---|---|---|---|---|
| technical | `gold_images` | S0 row missing; ok row without sides | `gold_baseline` only | none (no such scenario: `images=None`); would be refused if it existed, and the brief forbids the fit on benchmark labels |
| folder health | `folder_items` + `_read_health_tables` + `embedding_identity` | missing `split_group`; **folder on both sides**; missing S3 tables | `wrong_folder` here | **refused** (live evidence); also loads S3 tables by a second reader |
| dedup | `dup_data`, `_read_audit`, `_group_cosines` | group across sides; missing audit/descriptors | `near_duplicates` | none (kind absent), but a listed near-dup scenario would read the S4 audit for a fit a calibration run does not run |
| shared guards in `load_inputs` | `one_build`, `content_splits`, `_read_files` over `USED_KINDS` | gold fingerprints differ; content on both sides; S0 `files` missing | every fit | duplicated by `load_cal_inputs` over `CAL_KINDS`; the `USED_KINDS` copy checks scenarios the calibration fits never read (near-dup) |
| silver / soft | `run_fit` (`load_soft_inputs`) | teacher/family, silver tables | `--silver-run` | refused today with `--router-only`; stays refused under the restriction |
| label sources (defect, benchmark) | `run_fit` block after the router load (`load_defect_inputs`) | profile block missing, benchmark not listed | `fit.label_sources` + a `defect_positives` scenario or `--benchmark-source` | **latent defect of the same class**: under `--router-only` a listed `defect_positives` scenario (or `--benchmark-source`) still built the label-source fits and ran their blur/compression/watermark shards. Not hit by the e2elarge scenario list; closed here |
| router pairs | `load_cal_inputs` (`router_pairs`, `s3_references`, keyword/concept/user joins) | no embedding / one model; reference leak; keyword-label join; `top_k`/`reference_ann` missing | `--router` | none by the key shape (per-image split) |
| VLM pairs | `load_cal_inputs` (`vlm_rows`, `_vlm_calls`, `merge_runs`) | calibrated rows, prompt, mode, ask_key, chunk/hash mixes | `--vlm-calls` | none by the key shape; but `--vlm-calls` without a restriction also ran `load_inputs` (health refusal) and would have run the health fit on benchmark-labelled roots |

Inputs of the restricted run are therefore: `load_cal_inputs` alone (plus the cheap `load_inputs` scenario-exists/duplicate-id checks). The refusals kept for the router and VLM fits: `content_splits` and `one_build` (in `load_cal_inputs`), every `pairs.py` check, the `folds` scope refusals, `--silver-run`.

### Decision

One flag: `--calibration-only` (the existing `--router-only` stays as an accepted spelling of it, so earlier commands and the `cv_settings` message keep working). It restricts the run to the calibration fits named by `--router` and/or `--vlm-calls`; it needs at least one of them and refuses `--silver-run` and `--benchmark-source` (the fits it would skip). `load_inputs` takes `families` (`technical`, `health`, `dedup`); the restricted run passes none.

### Fix (one attempt) and checks

1. `inputs.py`: `load_inputs(..., families=FAMILIES)`; kinds a family reads come from `KINDS_OF_FAMILY`; a family not named builds nothing and its scenarios are not listed, read or checked; an unknown family is refused. Default unchanged (`wanted` equals `USED_KINDS`).
2. `run.py`: `router_only` renamed `calibration_only` (run_fit and run_experiments); needs `--router` or `--vlm-calls`; refuses `--silver-run` and `--benchmark-source`; passes `families=()` to `load_inputs` only when restricted (existing `load_inputs` doubles keep working); no label-source input is built under it (closes the latent same-class defect); `info["calibration_only"]` records the restriction and `evidence.py` prints "Calibration-only run" (the brief said `router_only` was recorded at run.py:496-497; it was only passed to `run_experiments`, the report never said it).
3. `__main__.py`: one flag `--calibration-only`, `--router-only` kept as the same flag (dest `calibration_only`). `cv_settings.py` and the folds message name the new flag.
4. Kept refusals: `folds` scope with VLM/silver; `content_splits` and `one_build` in `load_cal_inputs` (tested: both refuse); every `pairs.py` check untouched; the unrestricted health guard (tested).
5. Docs: `docs/execution.md` fit row; procedure `T-E2ELARGE-cfg.md` steps 3.3b (new), 3.4, 3.7; `experiments/e2elarge/coverage.py` labels. `docs/run-guide.md`, S3 and S6 stage docs still say `--router-only` (the alias works; left).

Hash answer: the router shard's stage hash is `(fit-1, "router", rule revision 6, cal_settings.view() + cv.view())` and its input digest the pair rows, `embedding_model_id` and the label provenance (`run.py` `_experiment`, `run_experiments`). `load_inputs` output (technical, health, dedup, S0 rows, `ignored_scenarios`) is in neither; `info` is not hashed (refreshed on resume). Tested: identical view and digest with and without gold inputs. So no gold-fitted value changes, an earlier `--router-only` run resumes under `--calibration-only`, and no pinned digest changed (`RULE_REVISIONS` and `FORMAT_VERSION` untouched, evidence text unchanged unless restricted): the digest-pin suites were not run (`not_run`, no pinned input changed). No profile key changed: configs sweep and `test_config_key_effect.py` not_run.

Tests: new `tests/fit/test_fit_calibration_only.py` (9) and `experiments/e2elarge/test_fit_restriction.py` (3: tiny e2elarge build, real `install_key_tables`, premise "a folder on both sides" asserted, unrestricted `load_inputs` refuses, `families=()` reads nothing); `tests/fit/test_fit_cv.py` updated. Fail-before: the restricted call is a `TypeError` on the old `load_inputs` and the old health guard is the live refusal (not re-run on the old tree: no git writes). Run (test_slot, `-n 2`, free RAM 16.6 GB, commit 28.6 GB, no peer flag): `tests/fit experiments/e2elarge tests/profile/test_e2elarge_profiles.py tests/ground_truth/test_noise_cli_audit.py`: **1466 passed, 1 skipped, 126 s**. Basetemp must be short (`.tmp/b`): the corpus key path exceeds the Windows 259-character limit under the long worktree path with a longer basetemp (tiny corpus, pre-existing storage rule).
Mutants (scratch copy of `src/`, 4 MB, never in place): 11, **11 killed** (health guard dropped, technical guard dropped, `wanted` = all kinds, dedup family emptied, no `families` passed, `--vlm-calls` alone refused, benchmark source allowed, label sources still built, record names the wrong fits, report line never written, unknown family accepted). One more (dedup guard) was equivalent by construction and the guard was removed. `ruff check`: All checks passed (after one import-sort fix); `ruff format --check`: 9 files already formatted; `mypy` (9 files): Success, no issues; `eol_check --fix`: clean.

## Configuration audit

| # | Item | Class | Config / example | Override test | Refusal test |
|---|---|---|---|---|---|
| 1 | `--calibration-only` (CLI flag, no profile key) | configurable (run option) | `docs/execution.md`, procedure 3.4/3.7 | `test_run_fit_names_no_input_family_...[True]`, `test_a_calibration_only_run_reads_no_label_source_...` | needs `--router` or `--vlm-calls`; no `--silver-run`/`--benchmark-source` (`test_fit_cv`) |
| 2 | `FAMILIES`, `KINDS_OF_FAMILY`, `FAMILY_*` strings | protocol-bound (scenario kinds of G, inputs of the three gold fits) | n/a | `test_one_family_builds_only_its_own_inputs` | unknown family refused |
| 3 | `"not_run": [...]` list in the report record | protocol-bound text of the fits this flag skips | report line | `test_the_report_records_the_restriction_and_only_then` | n/a |
| 4 | Pipeline values (thresholds, models, paths) | none added or moved | no profile key changed | n/a | n/a |

No hidden default, ignored setting or unclassified literal in the changed path.

## Handoff

- **Current status:** done, awaiting review. Nothing committed.
- **What was already done:** root cause and class audit; fix in `inputs.py`, `run.py`, `__main__.py`, `evidence.py`, `cv_settings.py`; tests; docs; procedure; checks above.
- **What the next agent must do:** review (a fresh agent; the fix touches the fit entry and the live procedure); the PM merges, then runs steps 3.4 and 3.7 live (not run here: no data, GPU or paid call; the live inputs of `load_cal_inputs` on the e2elarge key were exercised only through the tiny build and doubles).
- **What must not be repeated:** do not split the calibration key by folder; do not run the health, technical or silver fits on `data/e2elarge-cal`; do not read `data/` of the main checkout from the worktree.
- **Open questions:** (1) the brief's "fit-input probe below" was not in the message; step 3.3b is the minimal form the code supports (a re-read of `fit-coverage` plus the statement that a refusal writes nothing). Send the probe text, or ask for a small read-only probe command. (2) Keep `--router-only` as an alias, or remove it and update the run-guide/S3/S6 mentions? (3) Noticed, not done: `docs/run-guide.md`, S3 and S6 docs still name `--router-only`; `tests/fit/test_fit_cv.py` function name still says `router_only`.
