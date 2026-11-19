# T-AESFLAG: per-candidate `flag_cut` fit for T-AESTHETIC (recall-first)

Kind: feature. R-IDs: R-001, R-003, R-004, R-030, R-031. Decisions: 301 (nothing adopted from the experiment), 335, 340, 342, 343.

## User decisions and state

- Decision 342 (2026-11-19): `flag_cut` is fitted per candidate on the tune split with a recall-first target: the cut is set so the flag catches a profile-set share of the images below `metrics.human_low_cut`; the flag keeps the image (R-001); the share is a profile value with an evidence report, never typed into source.
- State: candidates 1-3 are scored on the test split only (`evidence/aesthetic/cand1-e100.json`, `cand2-reuse.json`, `cand3-reuse.json`); every report uses the example `flag_cut` 4.12 (the 20th percentile of the train+tune human scores, a PM-chosen level, not fitted), so the flagged counts (27 vs 514) are not comparable. The embedding tables are reused by SHA-256 (decision 340; digests in `tasks/active/T-AESF16.md`); candidates 1-3 are never re-embedded.
- Candidate 4 (T-AESCAND4, worker `cand4`) is being built in parallel and changes `experiments/aesthetic/score_cli.py`, `fit_cli.py` and `vlm_scorer.py`.

## Step 0

Task brief: role dev (Step 0 only, no code); kind feature; Configuration impact below; Current status: Step 0 written, waiting for PM approval; What must not be repeated: no re-embedding, no typed cut.

### Research evidence (source-verified in this worktree, `654c463`)

| Claim | File:line | Class |
|---|---|---|
| `fit_cli.py` fits only the head (train rows, tune rows select the epoch); it does **not** fit `human_low_cut` or `flag_cut`. Both are plain numbers in `metrics`, validated finite (`profile.py:320-323`, so the sentinel `fit_from_gt` of `profile.example.json:36` is refused at load). No fit of either cut exists. | `fit_cli.py:17-80`, `profile.py:320-323` | source-verified |
| `flag_cut` semantics: flagged = predicted <= cut; low = human <= `human_low_cut`; recall = TP/low, precision = TP/flagged, both `None` when the denominator is 0. | `metrics.py:87-107` | source-verified |
| Scoring keeps only `split == "test"` rows; train/tune rows are read and the split value checked but not scored. Splits are checked disjoint only at build time (`splits.py:25-35`, `validate_splits`); `score_cli` checks unique identities and split values, not disjointness (identities are unique across the table, so a row has one split). | `score_cli.py:59-71`, `splits.py:25-35` | source-verified |
| Candidates 1-3 score from the embedding table by identity (`features` map), batch matmul/MLP, no images read. Candidate 1's head is bound to the **current profile file hash** (`record["profile_sha256"] != profile_hash` refuses), and `evaluate` refuses a score table whose `profile_sha256` differs from the current profile. | `score_cli.py:92-125, 199-232`, `evaluate_cli.py:46-47` | source-verified |
| Shard identity = (stage, shard, candidate, profile hash, artifacts, input, images); shard dir `paths.score_shards` and `paths.score_table` come from the profile. Run provenance has a fixed key set (`evaluate_cli.py:31-43`), so adding a key breaks every existing table. | `score_cli.py:146-160`, `evaluate_cli.py:31-43` | source-verified |
| Evidence already reports `flagged`, `human_low`, precision, recall on the test rows only. | `evidence.py:53-62`, `metrics.py:88-107` | source-verified |
| Existing tests touching these: `test_metrics.py` (cutoffs), `test_evidence.py`, `test_evaluate_cli.py`, `test_score_cli.py`, `test_splits.py`, `test_profile.py`, `test_config_audit.py`, `test_config_effect.py`, `test_config_stage_effect_io.py` (`metrics.flag_cut` effect, lines 58-78, 416-417), `test_embed_reuse.py:73`, `test_cli.py`, `test_bias.py`. No test covers a cut fit. | grep | source-verified |
| Tune split is 1,000 rows (train 51,248 / tune 1,000 / test 14,079); with `human_low_cut` 4.12 (train+tune 20th percentile) about 200 tune images are human-low (assumption, to be counted in run step 1). | `tasks/active/T-AESTHETIC.md:666`, `T-AESF16.md` | documented / assumption |

### 1. Unknowns and ranked questions

Unknowns: (a) the exact number of human-low tune images (sets the resolution of any recall target); (b) candidate 1's head used the tune split to pick its epoch, so tune scores of candidate 1 are optimistic (model selection leak, small); LAION/v2.5 heads may have seen TAD66K (`leak` field, unknown), which biases the tune fit the same way as test; (c) wall time and RAM of CPU scoring from the 465 MB `list<double>` tables (the old score stage peaked at 5.99 GB RSS on GPU); (d) candidate 4's scores may be discrete (`choice_scores`), so many ties.

Questions (recommended default first):
1. **Profile-hash lineage (blocks the design).** Writing a fitted cut into the profile changes its hash, which invalidates candidate 1's head and every existing test score table. Recommend: the cut is **not** stored in the profile; the profile holds the target and the report path (new block `metrics.flag_fit`), the fitted cut lives in a digest-bound evidence report that `evaluate` reads. The three candidate profiles are regenerated once (new hash) and test is rescored from the same embedding tables (no re-embed, decision 340), candidate 1's head is refitted from its table (CPU, minutes; result may differ slightly from `cand1-e100.json`, so it is labelled a new run). Alternative: relax hash binding (touches `score_cli`/`evaluate_cli`/`fit_cli`, collides with candidate 4): rejected.
2. **Target recall share.** Recommend **0.90** as the profile value, reason: with about 200 low tune images the 90th-percentile order statistic (rank 180) is stable (binomial sd of the tune recall about 2 points), while 0.95 or higher sits in the sparse tail, where the test recall drifts more. Mark it "PM decision pending user review"; the report also lists an informational sensitivity row for 0.80 and 0.95 (profile list `sensitivity_targets`, may be empty).
3. **Reporting.** Yes: the fit report and the evaluate evidence both carry recall, precision and flag rate (flagged / scored) on tune **and** test, plus tune and test low counts and a Wilson 95 % interval on recall; test recall minus target is shown as the generalisation gap. Test never influences the cut.
4. **Flag-rate ceiling.** Recommend an optional-but-explicit profile value `max_flag_rate` (default proposal 0.60; refuse the fit when the fitted cut flags more of the tune rows): a cut that flags nearly everything keeps recall by being useless, and a silent fallback is forbidden. Refused fit means "this candidate cannot reach the target usefully", reported, not guessed.
5. **Unscored images** (candidate 4 may return none): refuse the fit if any tune row is unscored (no silent drop, no assumed flag). Recommend refuse; revisit only after candidate 4 shows its unscored rate.

### 2. Design

**Profile (`metrics`)**: `human_low_cut` unchanged; `flag_cut` is either a finite number (explicit, old profiles keep working) or the sentinel `fit_from_tune`, which requires `flag_fit` and forbids a number. `flag_fit` = `{target_recall: float in (0,1], fit_split: "tune", report: <path under evidence dir>, max_flag_rate: float in (0,1], sensitivity_targets: [floats in (0,1]]}`; unknown keys, a `flag_fit` next to a numeric cut, and a sentinel without `flag_fit` are refused. `fit_split` is validated against `{"tune"}` set membership of the allowed splits {train, tune} minus test; `test` is refused (leak).

**Pure rule** (`flag_fit.py`, no I/O): input human[], predicted[] of tune rows, `human_low_cut`, target, `max_flag_rate`. Let L = sorted predicted values of rows with human <= `human_low_cut`, n = |L|. Refuse (ValueError) when: n == 0; any value is None/non-finite; target not in (0,1]; lengths differ; ties in `identity`. k = ceil(target * n) (integer arithmetic on a `Fraction` of the profile float, no float drift); cut = L[k-1] (the smallest cut whose tune recall >= target, since flag is `<=`). **Ties:** the cut is a tied value, all tied rows are flagged, so achieved recall can exceed target; the report states `achieved_recall` and `tied_at_cut`. **Unreachable:** only n == 0, n too small for the target resolution (k > n cannot happen for target <= 1; target 1 gives the max, allowed), or flag rate > `max_flag_rate` refuse, with the numbers in the message. Result dataclass: cut, k, n_low, achieved_recall, precision, flag_rate, flagged, scored, tied_at_cut, wilson interval.

**Tune scores (cheapest correct path):** add `--split {test,tune}` to `score` (default `test`, byte-identical behaviour). With `tune`: select tune rows, write `<score_table stem>.tune.parquet` and shard dir `<score_shards>.tune` (siblings of the profile paths, same containment check), add `"split": "tune"` to the shard identity **only when not test** (existing test shards and the strict run-provenance key set stay valid). The profile file is unchanged, so candidate 1's head hash binding holds and nothing is re-embedded. This is the only edit in `score_cli.py` (about 10 lines in one selection and one path block).

**`fit-flag` command** (`flag_fit_cli.py`, new; `__main__.py` one new subcommand): read the tune score table, run the same lineage checks as evaluate (profile hash, artifact pins, run keys), read the dataset table and assert every score identity has `split == "tune"` and the set equals the whole tune split (disjoint from test by construction, asserted), call the pure rule, write `evidence/aesthetic/flagfit-<candidate>.json` through `write_run_evidence` with: cut, target, achieved/tune metrics, sensitivity rows, `profile_sha256`, `score_table_sha256`, `dataset_sha256`, `human_low_cut`, `leak`, warnings (candidate 1 tune used for epoch selection).

**`evaluate`**: when `flag_cut == "fit_from_tune"`, load the report named by `metrics.flag_fit.report`, refuse unless its `profile_sha256` equals the current profile hash, its candidate and `human_low_cut`/target match, then use its cut; the evidence gains a `flag_fit` section (cut, target, tune stats from the report, test stats from `evaluate`, flag rate = flagged/scored, gap, Wilson interval, report digest). Numeric `flag_cut` path unchanged.

**Candidate 4:** needs no code in the fit: `fit-flag` is candidate-agnostic over any score table. After T-AESCAND4 merges, run `score --split tune` for candidate 4 (1,000 VLM calls inside its call budget: a paid/GPU run, separately authorised), then `fit-flag`. Discrete scores are handled by the tie rule.

**Overlap with candidate 4:** new files `flag_fit.py`, `flag_fit_cli.py`, tests; small edits in `profile.py`, `evaluate_cli.py`, `evidence.py`, `__main__.py`; the only shared file is `score_cli.py` (`--split`). Plan: build the pure rule, tests and profile schema now; edit `score_cli.py` after T-AESCAND4 merges (rebase, re-read the changed regions, then add the split block).

### 3. Run plan, candidates 1-3 on CPU (after build and acceptance; no GPU)

Inputs bound by digest: embedding tables (cand1 `9786430c...585e6d`, cand2 `564812657a...ecc0`, cand3 `085d4029...a358eb`, re-hashed before use), `dataset.parquet`, the new profile hash, pinned artifact digests. Profiles: copies of `runs/t-aesthetic/profiles/cand1-e100.json`, `cand2-reuse.json`, `cand3-reuse.json` with `device: cpu`, `metrics.flag_cut: fit_from_tune` and the `flag_fit` block.
1. Count tune human-low rows from `dataset.parquet` (seconds; confirms the resolution).
2. cand1 only: `fit-head` on CPU (51,248 x 768, 100 epochs; expected minutes, to be measured) then `score` (test) and `score --split tune`.
3. cand2, cand3: `score` (test, rescore under the new hash) and `score --split tune`.
4. `fit-flag` per candidate, then `evaluate` per candidate.
Expected cost (estimates, not measured): each score pass 1-10 min CPU, peak RSS about 6 GB per pass (table `to_pylist`), run one pass at a time; whole plan under 1 h wall. Report cuts, flag rates and recall for all three side by side in `evidence/aesthetic/flagfit-summary.md`. Nothing adopted (decision 301).

### 4. Configuration impact

| Value | Source | Validation | Example profile | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|---|
| `metrics.flag_cut` (number or `fit_from_tune`) | profile | finite number or sentinel with `flag_fit` | sentinel in example | sentinel run uses the report cut, numeric run unchanged | sentinel without `flag_fit`, number with `flag_fit`, report hash mismatch | configurable |
| `metrics.flag_fit.target_recall` | profile | float in (0,1] | 0.90 (pending user review) | 0.8 vs 0.9 gives a different cut on a fixed table | 0, 1.5, NaN, bool | configurable |
| `metrics.flag_fit.fit_split` | profile | member of {tune}; test refused | `tune` | n/a for a single allowed value, tested via rejection of `test`/`train` | `test` | configurable (restricted by leak rule) |
| `metrics.flag_fit.report` | profile | path inside the evidence dir, regular file, no link | path | different path read | missing/linked/outside path | configurable |
| `metrics.flag_fit.max_flag_rate` | profile | float in (0,1] | 0.60 (pending user review) | lowering it turns an accepted fit into a refusal | 0, >1, NaN | configurable |
| `metrics.flag_fit.sensitivity_targets` | profile | list of floats in (0,1] | `[0.8, 0.95]` | report rows follow the list | out-of-range entry | configurable |
| `score --split` | CLI | `test` or `tune` | n/a | tune table differs from test | `train`, other | protocol-bound |
| `.tune` sibling suffix | source | fixed suffix | n/a | n/a | existing linked path refused | protocol-bound |
| Wilson z 1.96 | source | fixed | n/a | n/a | n/a | protocol-bound (95 % descriptive interval, not a decision) |

No pipeline profile key changes; `configs` sweep and `tests/profile/test_config_key_effect.py` not needed. No pinned digest changes except new experiment profile copies (digest-pin suites not needed).

### 5. Test sets for the build

- Every test importing a changed module: `test_profile.py`, `test_config_audit.py`, `test_config_effect.py`, `test_config_stage_effect_io.py`, `test_evaluate_cli.py`, `test_evidence.py`, `test_score_cli.py`, `test_cli.py`, `test_embed_reuse.py`, `test_metrics.py`, `test_splits.py` plus new `test_flag_fit.py`, `test_flag_fit_cli.py`.
- Hypothesis (derandomized `ci` profile) on the cut rule: achieved tune recall >= target; no smaller predicted value of a low row also reaches the target (minimality); the cut is a member of the low predicted values; invariant under input permutation; monotone in target; refusals for empty, NaN and `None`.
- Targeted mutants (3-10): `ceil` to `floor`, `L[k-1]` to `L[k]`, `<=` to `<` in recall, flag-rate ceiling `>` to `>=`, split filter `tune` to `test`, report hash check removed, `human_low_cut` comparison `<=` to `<`, sentinel and numeric both accepted.
- Run through `tools/agent-workflow/test_slot.py`, `-n` at most 2, one run on final bytes.

### 6. Finish line (checkable)

1. `python -m experiments.aesthetic fit-flag --profile P` on a tiny synthetic tune table writes a report whose cut equals the brute-force smallest cut reaching the target (test), and refuses empty low set, unscored rows, flag rate above ceiling, test-split rows.
2. `evaluate` on a profile with `fit_from_tune` prints test recall, precision, flag rate, tune counterparts, gap, interval; a report from another profile hash is refused.
3. `score --split test` output is byte-identical to before (existing score tests unchanged and green).
4. Configuration audit rows above each have an override and a refusal test.
5. For candidates 1-3: three `flagfit-candN.json` reports plus `flagfit-summary.md` in `evidence/aesthetic/` (after authorised run), each cut digest-bound to its tune table.
6. Docs updated once at acceptance (`docs/test-plan.md` aesthetic section, `docs/implementation-notes.md`, decision 342 `applied:` marker by the PM).

Noticed, not done: `score_cli` loads all 66,327 embedding rows with `to_pylist` to score 1,000 to 14,079 (filtering by split before `to_pylist` would cut RAM, but it is a candidate-4-overlapping refactor); `fit_cli` and `score_cli` duplicate digest and table checks.

## Build part 1 (decision 342 as the build command; PM decisions pending user review: Q1 report-bound cut, Q2 target 0.90 with sensitivity 0.80/0.95, Q4 `max_flag_rate` 0.60 required, Q5 refuse unscored)

### Steps
- Step 1: `flag_fit.py` (pure rule, Wilson interval, `FIT_FROM_TUNE`), `score_table.py` (provenance reader extracted from `evaluate_cli.py`, same messages and order), `_metrics` helper in `profile.py` placed before `load_profile` with one call in the metrics block (no `vlm.*` touched).
- Step 2: `flag_fit_cli.py` (`fit-flag`, report reader, tune-vs-test section, coverage assert isolated in `assert_scores_cover_tune_split`), `evaluate_cli.py` sentinel path, `__main__.py` subcommand, example profile block.
- Step 3: tests (`test_flag_fit.py`, `test_flag_fit_cli.py`, `test_flag_fit_profile.py`), ruff and mypy, one affected-set run, 10 mutants.

### Handoff report
**Current status:** part 1 built and green; `score_cli.py` untouched; no run on real tables, no GPU, no network; nothing committed.
**What was already done:** pure rule k = ceil(target * n_low) on the exact decimal of the profile float (`Fraction(repr(x))`: 0.9 * 200 is 180, not 181), cut = k-th smallest low prediction, flagged = predicted <= cut; ties flag every tied row (`tied_at_cut`, achieved recall reported). Refusals: empty or mismatched input, no human-low row, unscored or non-finite value, target or ceiling outside (0, 1], flag rate above `max_flag_rate` (`FlagFitRefused`, no report written). `fit-flag` reads `<score_table stem>.tune<suffix>` (`tune_score_table`), checks lineage like evaluate, asserts the scored identities equal the whole tune split and that human scores equal the dataset table, and writes a profile- and pin-bound report at `metrics.flag_fit.report` with tune figures, Wilson 95 %, sensitivity rows (a refused sensitivity target is recorded, not fatal), digests of tune table and dataset, and caveats. `evaluate` with `flag_cut: fit_from_tune` reads that report, refuses any mismatch (profile hash, pins, candidate, `human_low_cut`, target, ceiling, split, shape, invalid cut or non-finite constant) and adds `flag_fit` (tune figures, held-out test recall, precision, flag rate, Wilson interval, gap to target, report digest). Numeric `flag_cut` profiles behave as before.
**What the next agent must do (part 2, after T-AESCAND4 merges):** add `score --split {test,tune}` in `score_cli.py` writing `tune_score_table(paths.score_table)` (import it from `flag_fit_cli`) and a `.tune` shard-directory sibling, with `"split": "tune"` in the shard identity only when not test; then the candidate 1-3 run plan of Step 0 section 3 (profiles with `fit_from_tune`, `device: cpu`, candidate 1 head refit, test rescore, tune score, `fit-flag`, `evaluate`). Rebase first: my `profile.py` change is the `_metrics` helper plus one call in the metrics block.
**What must not be repeated:** no re-embedding (decision 340); no typed cut; never store the fitted cut in the profile (it changes the hash and invalidates candidate 1's head and the score tables).

### Tests (exact)
- Affected set, one run on final bytes through `test_slot.py`, `-n 2`: `test_profile, test_config_audit, test_config_effect, test_config_stage_effect_io, test_evaluate_cli, test_evidence, test_cli, test_metrics, test_embed_reuse, test_bias` plus the new `test_flag_fit, test_flag_fit_cli, test_flag_fit_profile`: **353 passed in 53.20 s** (run after the last code edit; an earlier new-files-only run had 60 passed, 2 failed from my own test key name `flag_cut` vs `cut`, fixed).
- Hypothesis uses `derandomize=True` per test, as the neighbouring experiment tests (no registered `ci` profile exists in `experiments/aesthetic`): minimality and target reach (200 examples), monotone in target and permutation invariance (100 examples).
- `ruff format --check`: `9 files already formatted`; `ruff check` clean after `--fix` (2 import-order and format findings fixed); `mypy`: `Success: no issues found in 9 source files` (the 9 changed or new source and test files).
- Mutants (10; scratch copy of `experiments/` sources, about 1 MB, deleted afterwards; the temp-sweep `conftest.py` removed in the copy): ceil to floor, `low[rank-1]` to `low[min(rank, n-1)]`, low `<=` to `<`, ceiling `>` to `>=`, flag count `<=` to `<`, `Fraction(repr(x))` to `Fraction(x)`, report profile-hash check removed, coverage equality to subset, `fit_split` accepts `test`, sentinel check disabled: **10/10 killed**, each by a real assertion failure (other tests in that run passed).
- `not_run`: `test_score_cli`, `test_splits` (modules unchanged), configs sweep, `tests/profile/test_config_key_effect.py`, digest-pin suites (no pipeline key or pinned digest changed: confirmed), any real-table run, GPU, finish-line item 3 (part 2).

### Configuration audit
| Value | Validation | Example | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `metrics.flag_cut` (number or `fit_from_tune`) | `profile._metrics` | `fit_from_tune` | `test_fit_then_evaluate_reports_tune_and_test_figures` (sentinel path); existing numeric tests | `missing_flag_fit`, `numeric_cut_with_block`, `fit_from_gt_sentinel`, `human_low_sentinel`; `test_fit_refuses_stale_lineage_missing_table_and_fixed_cut_profile` | configurable; sentinel protocol-bound |
| `metrics.flag_fit.target_recall` | (0,1], not bool | 0.9 | `test_target_override_changes_the_cut` (0.4, 0.8, 1.0); `test_flag_fit_overrides_are_accepted` | `target_zero`, `target_above_one`, `target_bool`, `target_text`, `missing_target`; rule tests | configurable |
| `metrics.flag_fit.fit_split` | member of {tune} | tune | none (one allowed value); rejection tested | `split_test`, `split_train`, `missing_split` | configurable, restricted by the leak rule |
| `metrics.flag_fit.report` | project-relative, directly under `evidence/aesthetic`, differs from `paths.evidence_report` | `evidence/aesthetic/flag-fit.json` | `test_report_path_override_is_written_and_read` | `report_outside_evidence`, `report_nested`, `report_absolute`, `report_is_evaluate_output`, `missing_report`; missing or mismatching report at evaluate | configurable |
| `metrics.flag_fit.max_flag_rate` | (0,1], required | 0.6 | `test_ceiling_override_turns_an_accepted_fit_into_a_refusal`, `test_sensitivity_row_records_a_refusal_without_failing_the_fit` | `ceiling_zero`, `ceiling_above_one`, `missing_ceiling`; rule test | configurable |
| `metrics.flag_fit.sensitivity_targets` | list of (0,1], no duplicates, may be empty | [0.8, 0.95] | `test_flag_fit_overrides_are_accepted`; CLI rows follow the list | `sensitivity_out_of_range`, `sensitivity_duplicate`, `sensitivity_not_list`, `missing_sensitivity` | configurable |
| `TUNE_SUFFIX` `.tune` | fixed | n/a | n/a | missing or stale tune table refused | protocol-bound |
| `WILSON_Z` 1.96 | fixed | n/a | interval bounds test | n/a | protocol-bound (descriptive, not a decision) |
| `fit_from_tune` | fixed string | n/a | n/a | other strings refused | protocol-bound |

### Research evidence (cited regions re-read on current bytes before editing)
| Claim | Where | Class |
|---|---|---|
| Lineage and provenance checks moved unchanged from `evaluate_cli.py` into `score_table.py`; `test_evaluate_cli.py` (matches `counters`, `lineage`, `provenance`) still passes | `score_table.py`, test run | source-verified, test |
| `load_profile` metrics block replaced by `_metrics`; existing `fit_from_gt` refusals (`test_config_stage_effect_io.py:416-417`) unchanged | `profile.py`, test run | source-verified, test |
| The fitted cut must stay out of the profile (hash binding of the head and of score tables) | `score_cli.py` head check, `evaluate_cli.py` lineage | source-verified |
| 0.9 * 200 exceeds 180 in binary floating point; decimal repr gives k = 180 | `test_decimal_target_is_not_inflated_by_binary_float_error` | experiment (unit test) |

### Pre-mortem (own code)
- A re-fit onto an existing report fails with `FileExistsError` (exclusive create, like the other writers): by design; the user renames or deletes the report.
- Part 2 must name the tune table through `tune_score_table`; any other name makes `fit-flag` report a missing table, not a silent fallback.
- Score-table provenance has no split marker (a new key would break every existing table), so split identity rests on the identity-set check; a test table copied to the `.tune` path is refused (tested).
- Tune scores of candidate 1 are optimistic (the head used tune for epoch selection) and the heads of candidates 2-3 may have seen TAD66K: recorded in report `caveats` and `leak`; the held-out test recall and the gap to target are in the evaluate section.
- Discrete scores (candidate 4 choices) give large ties; handled and reported, and may overshoot the target and trip `max_flag_rate`, which then refuses.
- The sample mode for candidate 4 replaces only `assert_scores_cover_tune_split`; the rule and report schema stay (the report already carries `scored`).

Noticed, not done: `experiments/aesthetic` has no registered Hypothesis `ci` profile (tests set `derandomize=True` each); `score_cli` still loads all embedding rows with `to_pylist` (part 2 or later); `profile.py` and `flag_fit.py` each hold a small share validator (kept apart to avoid a circular import).

## Build part 2 (`score --split {test,tune}`)

### Research evidence
| Claim | Class | Source |
|---|---|---|
| Rows are selected in one place; candidate 4 samples through `split_sample(profile, rows, split)`, which already accepts `tune` (`tune_items`) | source-verified | `score_cli.py` selection; `vlm_pipeline.py:191-198` |
| Shard identity is a dict compared to `pending` and `state`; a key added only for tune leaves test shards and provenance untouched (run provenance has no split key, none added) | source-verified | `score_cli.py` identity block |
| `tune_score_table` is `<stem>.tune<suffix>` (`flag_fit_cli.py:47-48`); `fit-flag` reads exactly it (`flag_fit_cli.py:88`) | source-verified | current bytes |
| `shard_lock(dir)` locks `<name>.lock` beside the directory (`locking.py:145-148`), so the tune directory needs its own lock | source-verified | `locking.py` |
| `splits.py` only builds and validates splits; unchanged | source-verified | `splits.py:1-35` |
| The Gemini P3 filter is at `evaluate_cli.py:49` on current bytes (line 144 does not exist; the file has 64 lines) | source-verified | `evaluate_cli.py` |

### Steps
- Step 1: `score_cli.py`: `SPLITS`, `_shard_root`, `split` argument on `score_profile`, `_score_profile`, `score_with_profile` (default `test`; other values refused before locking). Selection, `split_sample`, error text, shard root, output table (`tune_score_table`) and lock follow the split; `"split": "tune"` joins the identity only when not test; VLM diagnostics and partial files are `<split>-<shard>.parquet` (test keeps `test-`); tune paths colliding with another stage path are refused. `__main__.py`: `--split {test,tune}`, default `test`; argparse refuses `train`.
- Step 2: `evaluate_cli.py`: one pass builds `(human, predicted)` pairs, so the redundant `is not None` filter is gone (Gemini P3).
- Step 3: `test_score_split.py` (11 tests), whole-directory run, ruff, mypy, 10 mutants.

### Tests (exact)
- New `test_score_split.py` (11 collected): default split keeps shard identity unchanged; tune writes the `.tune` table and shard dir and `fit_flag_profile` reads it (real candidate 2 synthetic head); `train`, `TEST`, empty and `all` refused (4 cases); CLI passes the split and refuses `train`; linked tune shard dir, linked tune table (labelled `is_symlink` double, since Windows cannot create links unprivileged) and path collision refused; interrupted tune score resumes and a state without `split` is refused; candidate 4 VLM route with `--split tune` on a test double (and test split after it); diagnostics and lock names follow the split (labelled doubles).
- Whole `experiments/aesthetic` once on final bytes through `test_slot.py`, `-n 2` (free RAM 17.2 GB, free virtual memory 28.2 GB before): **653 passed, 5 skipped, 1 warning in 95.62 s**. It covers `test_score_cli` (untouched, passes: `--split test` behaviour unchanged), `test_splits`, `test_flag_fit_cli`, `test_evaluate_cli`, `test_vlm_score_stage`, `test_config_audit`, `test_config_effect`.
- `ruff check`: `All checks passed!`; `ruff format --check`: `4 files already formatted`; `mypy` on the 4 changed files: 2 errors, `score_cli.py:387` and `:451` (`stream` typed as text and binary), in lines I did not change; no new error.
- Mutants (10, scratch copy of `experiments/`, deleted afterwards): selection ignores split, `split_sample` fixed to test, identity key dropped, shard root ignores split, output table ignores split, `train` accepted, collision check off, partial name fixed to `test-`, empty split accepted, lock on the test directory: **10/10 killed**. Two survived the first run (partial names, lock); I added `test_vlm_diagnostics_and_locks_follow_the_split` and re-ran all 10.
- `not_run`: configs sweep, `tests/profile/test_config_key_effect.py`, digest-pin suites (no pipeline key or pinned digest changed: confirmed; no profile key added), any real-table run, GPU, network, paid call.

### Configuration audit delta
| Value | Validation | Example | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `score --split` (CLI) | `choices=("test","tune")` and `SPLITS` check in `score_profile` | default `test` (omitted) | CLI test (`tune`), tune scoring tests | `train`, `TEST`, empty, `all`; CLI `train` | configurable CLI value; `SPLITS` protocol-bound (train is never scored: leak rule) |
| tune shard dir `<score_shards>.tune`, table `tune_score_table(score_table)` | derived from validated `paths`; same parent and link checks; collision with another stage path refused | none new (derived) | tune tests | linked dir, linked table, collision | protocol-bound (`.tune` shared with `fit-flag`) |
| `"split"` identity key | only when not test | n/a | resume test | state without `split` refused | protocol-bound |
| `flag_fit.target_recall` 0.90, `max_flag_rate` 0.60 | unchanged (part 1) | decision 344: example values only | part 1 tests | part 1 tests | configurable |
No new profile key, hidden default or unclassified literal; `vlm.sample.tune_items` stays the tune sample size.

### Pre-mortem (own code)
- Test and tune runs share `vlm.work_dir` and its lock, so they run one after the other; partial and diagnostic files cannot collide (`test-` vs `tune-`).
- A candidate 4 tune table from a sample covers fewer rows than the tune split, so `fit-flag` refuses it (`assert_scores_cover_tune_split`, the one place a sample mode changes); until then set `vlm.sample.tune_items` to the tune row count.
- Candidates 1-3 need embedding rows for the tune identities: the existing coverage check refuses missing ones.
- An existing `.tune` table that differs makes the run refuse (`existing score output differs`), as for test.
- Run provenance has no split marker (unchanged); a test table copied to the `.tune` path is still refused by `fit-flag`'s identity check.

### Handoff report
**Current status:** part 2 built and green; no real-table run, no GPU, no network; nothing committed.
**What was already done:** `score --split {test,tune}` (default `test`, shard state and table unchanged for test), `.tune` table and shard dir with their own lock and checks, `split` in the identity for tune only, VLM route for both splits, Gemini P3 folded, 11 new tests, 10/10 mutants.
**What the next agent must do:** the candidate 1-3 run plan of Step 0 section 3 as its own job: profiles with `fit_from_tune`, `device: cpu`, `score --split tune`, `fit-flag`, test `score`, `evaluate`. Candidate 1 needs its head refit first.
**What must not be repeated:** no new embedding run (decision 340); no typed cut; do not store the fitted cut in the profile; do not rewrite part 1.

Noticed, not done: the two pre-existing `mypy` errors in `score_cli.py` (`stream` typed twice); `score_cli` still reads all embedding rows with `to_pylist`.

## Docs at acceptance
- `docs/implementation-notes.md`: one T-AESFLAG paragraph (rule, ties, refusals, report binding, sentinel path, `--split`, rejected alternatives, caveats, the four open Opus P3s with their minimal fixes). `docs/test-plan.md`: one short paragraph (commands, the four test modules; it had no aesthetic section). Facts stated once; details link here.
- Budget check: `tools/agent-workflow/doc_budgets.py` does not exist (only `doc_budgets.json`, checked by session hooks); neither edited file has an entry in it, so no budget applies. Sizes: `implementation-notes.md` about 273 KB before, +about 3.4 KB. `not_run`: the hook check.
- No code changed; nothing committed.

## Run (candidates 1-3)

**Stage A (prepare and check only), 2026-11-19.** Nothing scored, fitted or evaluated. No source edit, GPU, network or paid call; `nvidia-smi` lists no compute process.

- Profiles: `runs/t-aesthetic/profiles/flag-cand{1,2,3}.json`, copies of `cand1-e100`, `cand2-reuse`, `cand3-reuse`: `device: cpu`, `metrics.flag_cut: fit_from_tune`, `flag_fit` (target 0.90, `max_flag_rate` 0.60, sensitivity 0.80/0.95, tune split, report `evidence/aesthetic/flagfit-candN.json`), `vlm` block copied from `pilot.json` (unused values, paths under the new state dir), new state dirs `runs/t-aesthetic/state/flag-candN/`, new head/score/evidence names (`head-flag`, `scores-flag`, `flag-candN.json`). `embedding.storage_dtype` (float16) and `scoring.embedding_table_sha256` were already present in the sources; no other schema change was needed.
- The embedding table and `dataset.parquet` are inputs under `paths.state`, so each was copied (about 0.8 GB per candidate at most) into the new state dir and re-hashed there.
- `check-profile` OK (prints the hash) with `--sha256`:
  - cand1 `875b10099fd24f99b8ff50f26fb31866c38770edac9ca1ec362ce8e6bc22f10f`
  - cand2 `902d1afee4618894caf8805dbca915c3776532819118ca23122fc4c63a724e51`
  - cand3 `932cdd11502191f1b069dd84d07e12af5d4976549bf73f82a085146aced3412c`
- Digests: embedding tables cand1 `9786430c...585e6d`, cand2 `564812657a...ecc0`, cand3 `085d4029...a358eb` match `T-AESF16.md` (originals and copies). `dataset.parquet` is `1da6faab244f70ec2d3dbd22559669dbc8e70561cdffdc0dacfc65d23c7b2cce` in all three (matches `T-AESTHETIC.md`).
- Tune human-low rows (`flag_fit` uses `human <= human_low_cut` 4.12): **211** of 1,000 (204 with strict `<`). Train 51,248; test 14,079 (2,947 `<=`).
- `run_approval_gate.py check`: not applicable; it takes `--run`/`--profile` and loads pipeline runtime settings (`load_runtime_settings`), not experiment JSON profiles. `gpu_preflight`: not applicable (CPU).

**Stage B commands** (project root, `$env:PYTHONPATH='src'`, one pass at a time; `python -B -m experiments.aesthetic --project-root . <sub> --profile runs/t-aesthetic/profiles/flag-candN.json --sha256 <hash above>`; `--split` only on `score`). Minutes and RSS are estimates, not measurements:
1. `score --split tune` cand2 alone (one-job smoke; 1-3 min, about 4-6 GB).
2. `score --split tune` cand3.
3. `score` (test) cand2, then cand3 (1-10 min each, about 6 GB).
4. cand1: `fit-head` (51,248 x 768, 100 epochs; unmeasured, expect 2-15 min), then `score --split tune`, then `score`.
5. `fit-flag` cand2, cand3, cand1 (seconds each).
6. `evaluate` cand2, cand3, cand1 (seconds to 1 min each).
Then `evidence/aesthetic/flagfit-summary.md`. Whole plan about 30-60 min wall. Nothing adopted (decision 301).

**Stage B result (2026-11-19): stopped at the first failure, step 5 (`fit-flag` cand2).** Driver `.tmp/T-AESFLAG/driver.py` (log `runs/t-aesthetic/state/flag-stageB-log.jsonl`); `check-profile` re-run with the recorded hashes: OK for all three. Free memory before each pass 24.7-26.1 GB virtual, 15.9-16.3 GB physical (gate 6 GB, no wait). All passes were far faster than estimated; peak RSS is the process peak working set.

| Pass | Wall s | Peak RSS GB | Output SHA-256 |
|---|---|---|---|
| cand2 score tune (smoke) | 6.5 | 3.93 | `7d06619c...724516` (`scores-flag.tune.parquet`) |
| cand3 score tune | 8.2 | 5.73 | `c069fcf5...780ba8` |
| cand2 score test | 9.4 | 3.93 | `a828d7b5...9a02ede` |
| cand3 score test | 13.0 | 5.74 | `5234bc4f...e3eeac` |
| cand1 fit-head | 45.6 | 6.04 | `05247035...363bee` (`head-flag.parquet`) |
| cand1 score tune | 7.5 | 5.72 | `2726c4b9...afc4a` |
| cand1 score test | 11.3 | 5.71 | `3a5a92ad...c1dd3cf9` (full digests in the log) |
| cand2 fit-flag | 0.7 | 0.12 | FAILED, no report |

Failure (exact): `FlagFitRefused: cut 5.737001419067383 for target recall 0.9 flags 802 of 1000 rows, above max_flag_rate 0.6`. This is the pre-registered refusal (decision 344), not a defect: cand2 cannot reach tune recall 0.90 within a 60% flag rate. Per the brief, `fit-flag` cand3 and cand1, all `evaluate` runs and the summary were not run (`not_run`). No profile or source edited.

**Continuation (PM call: refusal is a valid outcome, cap unchanged).** Driver `.tmp/T-AESFLAG/driver2.py`, same gate and records, log `flag-stageB-log.jsonl`.

| Pass | Wall s | Peak RSS GB | Result |
|---|---|---|---|
| cand3 fit-flag | 0.7 | 0.12 | refused: cut 6.28125 flags 792 of 1000 (cap 600) |
| cand3 evaluate | - | - | skipped (no report) |
| cand1 fit-flag | 0.6 | 0.12 | refused: cut 5.863307952880859 flags 749 of 1000 |
| cand1 evaluate | - | - | skipped (no report) |

All three candidates are refused at 0.90 target / 0.60 cap; no `fit-flag` or `evaluate` evidence file exists. Summary: `evidence/aesthetic/flagfit-summary.md` (Spearman computed read-only from the score tables: cand1 0.4752, cand2 0.3703, cand3 0.3291; cand1 vs earlier 0.4736: +0.0016). Written: about 1.2 GB under `flag-cand*/` (input copies) plus under 2 MB outputs. `nvidia-smi`: no compute process.
