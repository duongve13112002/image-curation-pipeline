# T-KWREFIT: VLM label-exclusion table for the keyword map, then the decision-552 refit (decision 561)

## Brief header

- Kind: code. R-IDs: R-001, R-004, R-006, R-007, R-008, R-031. Decisions 398, 545, 552, 561 (user implementation command).
- Worktree `.tmp/worktrees/kwrefit` (branch kwrefit from main `8ab65c46`). Writes: this worktree, `runs/kwrefit/` (main root).
- Design: `tasks/active/T-KWFIX.md` "Decision 552 refit", option A (a row may name request kind `keyword` only).

## Step 0

- **Unknowns (resolved by reading):** (1) the import CSV `runs/kwfix/kwneg-both-present.csv` has no `decision`/`reason`
  columns, so a derived CSV `runs/kwrefit/kwrefit-exclusions.csv` is written (9 rows, verbatim paths and keywords, decision
  552, reason `gt_error_two_family_agreement`); the two judge files are hashed by the CLI (`--evidence`, repeatable), never
  typed. (2) "The test split is never corrected": a row matching a call on a `test` image is not applied, counted and
  reported unused (`test_split_never_corrected`). (3) The fold of `asked` uses `input.folder_mode.keyword_compare` (as the
  user verdicts), read when a file is named.
- **Questions:** none (design approved by decision 561).
- **Plan:** (1) this section, red-first tests; (2) build; (3) checks; (4) refit under `runs/kwrefit/`; (5) report.
- **Finish line:** the 11 tests green, the refit reports keyword dev rows 709 -> 700 (or measured), 9 excluded, 0 VLM calls.

### Configuration impact

| Value | Path | Class |
|---|---|---|
| exclusion table name | `fit.vlm_label_exclusions.file` (new, block required in the model, schema and example; plain filename or null = none; read for the VLM fit) | configurable |
| allowed request kind | `ALLOWED_KINDS = ("keyword",)` in `ground_truth/vlm_label_exclusions.py` (decision 561 option A) | protocol-bound |
| reason vocabulary | `REASONS = ("gt_error_two_family_agreement",)` | protocol-bound |
| table layout | `vlm_label_exclusions.v1`, stage `vlm_label_exclusions`, CSV header names | protocol-bound / artifact-bound |
| test rows never corrected | the `test` split (`fit/result.TEST`) is never excluded | safety-bound (R-007 evaluation integrity) |
| fit rule identity | `RULE_REVISIONS["vlm"]` 2 -> 3 | protocol-bound |
| refit run values | `runs/kwrefit/kr-cal.yaml`, `kr-fit.yaml` (budgets 0, scratch under the worktree `.tmp/`) | configurable (run layer) |

### Red-first tests (`tests/fit/test_kwrefit_exclusions.py`, `tests/ground_truth/test_vlm_label_exclusions.py`)

1 excluded keyword pair leaves the keyword key, counted; 2 a single-keyword concept row with the same text stays; 3 a user
verdict on the same pair wins; 4-7 refusals (unresolvable path, duplicate, kind other than keyword, empty decision); 8 a row
matching nothing is reported unused; 9 block left out refused, `null` = none; 10 the table report moves the VLM digest only;
11 Hypothesis property test of the CSV reader (`ci`). Plus: a test-split match is kept; `test_validation.py` override and
refusal.

## Progress

- Step 1: red run of the two new files failed at collection (`ModuleNotFoundError ... vlm_label_exclusions`), as expected.
- Step 2 built: `ground_truth/vlm_label_exclusions.py` (+ `_cli.py`, `__main__` `vlm-exclusions-import`), `fit/label_exclusions.py`,
  `pairs.vlm_rows(exclusions=)`, `cal_settings`/`cal_inputs`/`run.py` (digest, `RULE_REVISIONS["vlm"]` 3)/`evidence.py`, model,
  schema, example. New + neighbour files: 93 passed. Next: test_validation cases, importer sweep, pins.
- Step 3: 174-file set (`.tmp/T-KWREFIT/set2.txt`, 6 chunks). c00+c01: 1654 passed, 1 skipped. c02: 4 failed / 571 passed:
  `test_fit_round1` x2 (view invariant: block now enters `view()` when named, like `user_verdicts`), the probe pin (re-pinned,
  `pins.log`: key removed -> old values), and `test_kwfix_isotonic::...platt_cut...` (Hypothesis `nested_given` health
  check under `-n 2`; code untouched by this change; passed on the rerun). Rerun of the 4 files: 70 passed.
- c03: 793 passed. c04: 10 failed / 1369 passed / 2 skipped: schema drift x5 (hand edit in another key order; now equal
  to the generator, `curation.profile.export --write` into `.tmp/T-KWREFIT/schemas`, diff empty), 4 shipped-profile hash
  pins and `E2E_CONFIG` (re-pinned below). Rerun of the 4 files (`test_validation` included): 1201 passed.
- Step 4 refit: copy, import, fit (below). Lint after `ruff check --fix` (2 x I001) and `ruff format` (8 files).
- c05: a first run gave 1 failed / 69 errors because my mutant runs shared its `--basetemp` (pytest clears it); the clean
  rerun on the formatted bytes: **1849 passed, 3 skipped**. All 6 chunks green.
- Mutants (`.tmp/T-KWREFIT/mutants.py`, `mutants.log`; scratch copies of `src/curation`, about 4 MB each, removed after
  each run): the first pass showed all 7 surviving in about 1 s, a harness defect (`pyproject` `pythonpath = ["src"]` put the
  worktree's source first); with `-o pythonpath=<copy>`, **6 of 7 killed** (m1 skip, m2 kind `own`, m3 precedence, m4 test
  split, m5 digest, m6 default). m7 (`decision` 0 accepted at parse) survives as an equivalent mutant: `check_rows` refuses
  decision < 1 again.

## Results (cal side, conditional development evidence; the fit read cal test once; held-out not read; no GPU, 0 VLM calls)

- **Copy** `runs/kwrefit/c-cal` (`.tmp/T-KWREFIT/copy_ccal.py`): registry, shards, ledger, `vlm_collect_haiku_e2e.json`;
  3,858 files, **0.180 GiB** written; left out the four earlier fitted artifacts and `timings` (`runs/kwrefit/c-cal.copy.txt`).
- **Overlays** `runs/kwrefit/kr-cal.yaml` (same t032 chain as `kw-cal.yaml`; plus the four T-GPUSTART worker keys at the
  worktree's dev values, required by today's model and absent from the t032 chain), `kr-fit.yaml` (probe fraction 0.095 as
  collected, all budgets 0), `overlay.yaml`. `runs/kwfix/` and `runs/t032d1/` not edited.
- **Import** (`runs/kwrefit/kwrefit-import.log`): derived CSV `runs/kwrefit/kwrefit-exclusions.csv` (the 9 pairs of
  `kwneg-both-present.csv`, verbatim), 9 rows `{'keyword': 9}`, evidence `kwneg-judge-claude.csv 3458fc25...fe4a`,
  `kwneg-judge-agy.reply.txt d9462c19...c73a`, table digest `sha256:2a446bed...e257`.
- **Fit** `kwrefit-vlmfit` (`--vlm-calls --calibration-only`, the 5 kwfix scenarios; free RAM 14.4 GiB, commit 23.5 GiB),
  exit 0, `runs/kwrefit/kwrefit-vlmfit.log`, evidence `runs/kwrefit/evidence/kwrefit-vlmfit/`. **Ledger 9,960 -> 9,960
  units** (`kwrefit-fit.ledger-{before,after}.txt`): 0 calls.
- **Keyword rows:** dev **709 -> 700**; `excluded_ground_truth_error` **9** (7 construction, 2 own_wrong_folder: the two
  `chó` own keywords); 0 test rows matched; table rows used 9, unused [].
- **Keyword map** (isotonic, dev blocks [raw] rows/present -> level): [0.01-0.03] 59/0 -> 0; [0.04-0.07] 44/4 -> 0.0909;
  [0.08-0.83] 50/24 -> 0.48; [0.85-0.95] 152/140 -> 0.9211; [0.9545-0.96] 93/91 -> 0.9785; [0.96-1.0] 302/302 -> 1.0
  (T-KWFIX: top block [0.97-1.0] 291/288 -> 0.9897). Test ECE **0.0172**, test Brier **0.0500** (raw 0.0537).
- **Keyword cut** `vlm.keyword`: **unconfirmed**. Cut 0.978495 (the 93-row level): dev precision 393/395 = 0.9949, Wilson
  [0.9817, 0.9986]; **test 613/623 = 0.9839 (Wilson [0.9707, 0.9913]): the point estimate is below 0.99** (`point_estimate`
  rule, `fit/result.py:173`; the Wilson upper bound 0.9913 is above 0.99 and is not what the rule tests): the sentinel stays.
- **Unchanged (class check):** own blocks 80/40/296/415 and candidate 7 blocks (top 43/16 -> 0.372) equal T-KWFIX;
  `vlm.present` 1017/1019, `vlm.absent` 1072/1075, candidate cuts as before. Overlay wrote the same 5 keys as T-KWFIX.

## Checks

- Tests (all through `test_slot.py`): new files 2 (+2 neighbours) 93 passed; 174-file set (tests of every changed file,
  every importer of the changed modules, configs sweep `test_canonical_and_cli`/`test_t_qwen8b_profile`/`test_fit_header`,
  `test_config_key_effect`, digest pins): c00-c04 as above; **c05: see Progress (last line)**.
- Re-pins (old -> new; each move is the new example key alone, `.tmp/T-KWREFIT/pins.log`, `pins2.log`: removing only
  `fit.vlm_label_exclusions` gives the old value): probe `PIN_CONFIG_HASH` 4034b272 -> 272a3a6b, `PIN_STAGE_INPUTS` c03998f3
  -> 44bc019e; `WITH_CLOCKS` example 39cb0283 -> 64b34ad6, dev.example c5f1cac2 -> f7cf4b06, server.proposal 3813344d ->
  7146a752, e2elarge e18b914c -> ec5e6b02; `E2E_CONFIG` e18b914c -> ec5e6b02. S8 `E2E_STAGE` d1fbd77f unchanged.
- `test_fit_cal_fits`: the T-KWFIX revision assert relaxed to `>= 2`; new `test_kwrefit_a_vlm_shard_stored_before_...`.
- ruff check "All checks passed!"; ruff format --check "19 files already formatted"; mypy win32 and linux "Success: no
  issues found in 10 source files".
- Mutants: see Progress (last line). `test_evidence_hash_scopes`, `test_json_depth`: absent from the repository (brief).

## Configuration audit

| Value | Path | Validation | Example/profile | Override / refusal test | Class |
|---|---|---|---|---|---|
| exclusion table | `fit.vlm_label_exclusions.file` | model `obj(file=Str(filename, nullable))` required; schema; `CalSettings._exclusions_file` (block exactly `file`, plain name) | example `{file: null}`; `runs/kwrefit/kr-cal.yaml` `kwrefit_exclusions` | override: `test_validation` "named exclusion table", test (9) NFKC; refusal: `test_validation` missing block / `../x` / extra key, test (9) | configurable |
| allowed kind | `ALLOWED_KINDS` | import and load (`check_rows`) | n/a | refusals own/candidate/router/concept at import, `own` at load (option A) | protocol-bound |
| reason, header, layout | `REASONS`, `CSV_HEADER`, `vlm_label_exclusions.v1` | import | n/a | bad reason, bad header refused | protocol-bound / artifact-bound |
| judge families | `MIN_JUDGE_DIGESTS = 2` (`vlm_label_exclusions.py:59`) | import (`build_rows`, `check_rows`) and load (`read_exclusions`, `VlmLabelExclusions`) | n/a | fewer than two distinct judge digests refused at import and at load (`test_vlm_label_exclusions.py:106-122`, `test_kwrefit_exclusions.py:298-301`) | protocol-bound (decision 552) |
| test split | `TEST` in `vlm_rows` | n/a | n/a | `test_the_test_split_is_never_corrected` | safety-bound |
| fit identity | `RULE_REVISIONS["vlm"]` 3; report in VLM job digest; block in `view()` when named | n/a | n/a | test (10), `test_kwrefit_a_vlm_shard...`, `test_fit_round1` key sweep | protocol-bound |
| keyword compare | `input.folder_mode.keyword_compare` (existing) read when a table is named | existing | existing | test (1) case fold, (9) | configurable |

## Labels

- **Current status:** built and refit. Keyword dev rows 709 -> 700 (9 excluded), 0 VLM calls; keyword cut 0.978495 has a dev
  point estimate of 0.9949 (393/395; Wilson lower bound 0.9817, itself below 0.99) and a test point estimate of 0.9839
  (613/623) below 0.99: `unconfirmed` under the `point_estimate` rule, sentinel stays.
- **What was already done:** design of decision 561 (option A) built with 11+ tests; 174-file set; re-pins; lint; copy,
  import, one fit.
- **What the next agent must do:** review the delta (fresh reviewer). PM/user: the keyword cut still misses 0.99 on test
  (10 false accepts in 623); decide the route (the test split is not corrected). Docs at acceptance: `contracts/README.md`
  (table `vlm_label_exclusions.v1`), `docs/rules/VLM_VERIFIER_RULES.md`, `docs/implementation-notes.md`.
- **What must not be repeated:** the copy, the import, the refit (the fit read cal test once), the pin probes.
- **Noticed, not done:** `test_kwfix_isotonic::test_the_reader_value_at_a_platt_cut...` raised Hypothesis `nested_given`
  once under `-n 2` (passed serially); the t032 profile chain lacks the T-GPUSTART keys (any reuse needs them).

## Review fixes (round 1: four P3 findings, PASS review)

Root cause (S31): the tests stopped at the helper boundary (`vlm_rows`, a hand-made report) instead of the public loader,
the job digest, the evidence line and the command. Audit of the change's other entry points found two more gaps (the
`render_markdown` line and the `vlm-exclusions-import` success path through `main`); both closed.

- **F1 wording:** this file now says the test **point estimate** 0.9839 is below 0.99 (`point_estimate` rule,
  `fit/result.py:173`; Wilson upper bound 0.9913 is above 0.99 and is not tested) and that dev 0.9949 is a point estimate
  (Wilson lower bound 0.9817). The evidence report `runs/kwrefit/evidence/kwrefit-vlmfit/fit_evidence.md` only lists the numbers
  (line 45), so it needed no edit.
- **F2:** `test_the_loader_reads_the_named_table_and_leaves_its_rows_out` (real store, `load_cal_inputs` with a named table:
  row left out, `info["vlm_label_exclusions"]` file/digest/rows/used/unused, count `excluded_ground_truth_error`) and
  `test_a_table_name_never_imported_is_a_fit_input_error_naming_the_setting` (the `ExclusionError` -> `FitInputError` mapping).
  `_load_vlm` (`test_fit_keyword_labels.py`) gained optional `store` and `settings`.
- **F3 (red first, 3 tests failed before the fix):** `MIN_JUDGE_DIGESTS = 2` (protocol-bound, decision 552):
  `build_rows` refuses fewer than two distinct digests (one file, or one file given twice), `check_rows` refuses them in a
  stored table (load and the `VlmLabelExclusions` wrapper). The old one-file import test now uses two digests.
- **F4:** `test_another_stored_table_digest_changes_the_vlm_job_digest_end_to_end`: import, `load_cal_inputs`,
  `run_experiments` (job runner `_experiment` a labelled double); same bytes give the same VLM digest, the same rows
  re-imported under other evidence digests move it.
- **Audit additions:** `test_the_evidence_report_states_the_exclusions_and_stays_silent_without_them`,
  `test_the_import_command_commits_the_table_with_hashed_evidence_and_refuses_one_judge` (real parser `main`, real store;
  profile loader and scenario readers doubles; digests equal the SHA-256 of the files' bytes).
- **Checks** (through `test_slot.py`, free RAM 13.7 GiB, commit 23.2 GiB): `tests/fit` 1383 passed 1 skipped;
  `tests/ground_truth` + `tests/profile/test_validation.py` 1304 passed 1 skipped (both before the import-order and format
  edits of the new test file); the three changed test files again after them: 72 passed, then the new file alone 14 passed.
  No pinned hash moved (no config, profile or example edit; digest-pin tests inside `tests/fit` passed); the configs sweep and
  `test_config_key_effect` were therefore not run (`not_run`, by the brief's condition). ruff check "All checks passed!";
  ruff format --check "4 files already formatted"; mypy win32 and linux (`vlm_label_exclusions.py`, `label_exclusions.py`,
  `cal_inputs.py`) "Success: no issues found in 3 source files".
- **Mutants** (scratch copy of `src`, `-o pythonpath`; all killed): M3 `None` for `exclusions` in the loader -> loader test
  fails; M4 `MIN_JUDGE_DIGESTS = 1` -> 3 tests fail; M5 `len(digests)` instead of `len(set(digests))` at import -> F3 test
  fails; M6 the `ExclusionError` re-raised unmapped -> mapping test fails; M7 constant digest in the wrapper -> loader and
  job-digest tests fail; M8 report left out of the VLM job digest -> digest tests fail.
- **Current status:** four P3 findings fixed, two audit gaps closed; uncommitted in the worktree.
- **What was already done:** the build, the refit and the review (PASS); this round's tests, fix, checks and mutants.
- **What the next agent must do:** PM: commit; the keyword cut route decision (test point estimate 0.9839 < 0.99) is open;
  docs at acceptance as listed above (add: at least two distinct judge digests, `contracts/README.md`).
- **What must not be repeated:** the refit and the import of the real table (its two evidence digests satisfy the new rule);
  the three test sets above.
