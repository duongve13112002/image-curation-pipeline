# T-P3BATCH1: six P3 follow-ups from T-VLMMAPTIE and T-LABELP3

## Brief header

- **Goal:** fix or disprove six reviewed P3 findings (decisions 268, 270, 277, 282; R-004, R-006, R-007), each proved by a failing test first.
- **Done check:** every item fixed with a test or reported `not reproduced` with its probe; every class-sweep site has a verdict; one mutant per fixed item is killed; ruff, ruff format, mypy (bare and `--platform linux`) clean; the named suites pass.
- **Scope:** `src/curation/fit/calibration.py`, `src/curation/fit/vlm.py`, `src/curation/ground_truth/user_verdicts.py` (and the class-sweep sites in `src/curation/fit/`, `src/curation/ground_truth/`), their tests, the import docs only for item 5 if it is documented.
- **Out of scope:** new configuration keys (stop and report if one seems needed), regenerating evidence, the full suite, commits.
- **Output:** reply about 10 lines; details here.
- **Step budget:** about 60 tool calls. **Run limit:** target 2026-11-17 09:00; no GPU, model, provider, network or paid call.
- **Trivial:** no.

## Task brief

- **Task name:** T-P3BATCH1
- **Responsible role:** dev (worktree `tp3b1`)
- **Assigned model / effort:** Claude Code, Sonnet 5.5 (as set by the host); effort not set by me.
- **Current status:** Step 0 written, waiting for PM approval. No runtime file edited.
- **What was already done:** read the code at the five sites (below), the template, decisions 268/270/277/282.
- **What must not be repeated:** nothing yet.
- **Ignored evidence paths:** None (no review or audit verdict depends on Git-ignored files).

### Research required before code

None for external APIs: pure fixes of project-owned code (numpy bootstrap, Markdown cell splitting already in the repo). Internal sources to re-read before each fix: decision 268 text, `docs/` import docs for item 5, the existing tests of each site.

### Configuration impact

None. No model, provider, path, device, resource, concurrency, inference, timeout or lifecycle setting is added or changed: items 1-3 fix a comparison, a row's columns and a pinned behaviour of existing fit code that already reads `fit.calibration.*` values; items 4-6 touch the verdict-file parser and a test. `keyword_separator` (item 5) is an existing profile value read by `separator_of`. Retained literals in the changed paths: `0.0` in `not_worse` (protocol-bound: the null difference of decision 268); `\|` and `|` in `_cells` (protocol-bound: Markdown table syntax). If a key looks needed, stop and report.

## Step 0

### 1. Unknowns and failure modes

- Item 1 (`calibration.py:307`): `lower <= 0.0` is inclusive, and `_bootstrap_interval` widens the interval to contain the point. Decision 268 says "contains 0" (closed interval), so an inclusive test looks right: at `lower == 0.0` the map is kept. I may not reproduce a defect. Risk: a float tie that is exactly 0 is hard to build; use identical map and raw (`gap == 0`, lower == upper == 0) and a hand-built `BrierDifference(lower=0.0)`. Likely verdict `not reproduced` plus an edge test that pins `lower == 0` keeps the map and `lower` just above 0 refuses.
- Item 2 (`vlm.py:269-287`): the identity branch updates `row` without touching `brier_diff*`, but `row` already holds them from line 222-232 when the map was fitted but refused (Brier or ECE). Reproducible by a refused-by-ECE map whose raw is confirmed.
- Item 3: `choose_method` (calibration.py:214, called vlm.py:190) selects Platt or isotonic by the K-fold CV point Brier on the dev split only. The decision-268 interval (paired bootstrap, map vs raw) is on the test split and runs afterwards on the chosen map only (vlm.py:203). So the point Brier picks which map is offered to the interval test; it never compares map with raw. It can change which map is tested, hence indirectly the outcome, but decision 268 does not cover method choice. Expected verdict: consistent with 268, no code change; add a pin test (tie goes to Platt, lower CV Brier wins) with the reason.
- Item 4 (`user_verdicts.py:189-192`): `_cells` strips a trailing `|` even when it is the escaped `\|` of the last cell, so `| a | b\|` loses its bar. Reproducible. Fix: strip the closing bar only when it is not preceded by an odd number of backslashes. Failure mode: `\\|` (escaped backslash) is not a Markdown escape here, since only `\|` is replaced; I will keep that rule (a bar preceded by a backslash is escaped).
- Item 5 (`user_verdicts.py:122`, `split_asked`): with a separator other than `|`, text `a | b` is one keyword and does not match a concept, so it falls into `named_concept_unmatched` (fit/user_verdicts.py:39, decision 277: unmatched text "is left out with the reason"). Refusing would contradict 277. Proposed: do not refuse; document the behaviour in the import docs (and pin it with a test).
- Item 6: LABELP3 F4 pin test lives in `tests/` (not yet located; I will grep `report_pin`/`user_verdicts` tests). Add comparisons of `target`, `data`, `tables`, `artifacts`, `counts`. Failure mode: a pinned value that moves because of an unrelated change; then stop and report.
- Hazards: a fit artifact hash or committed evidence value that moves stops the task (no regeneration). Item 2 changes only a row's columns in a branch where a map was refused, so a committed `vlmkinds-fit1` evidence row for an identity key could change; I will check committed evidence for an identity row with non-null `brier_diff` before deciding. `test_json_depth` and `test_evidence_hash_scopes` are absent from `tests/` listing (to be stated in the report); `test_config_key_effect` presence to be checked.

### 2. Questions (ranked, with proposed answers)

1. Item 2: null the `brier_diff*` columns or rename them? Proposed: null them (`brier_diff`, `brier_diff_lower`, `brier_diff_upper` set to `None` in the identity row) and keep the refused map's numbers in the existing `reason` text, which already holds `compared`. Reason: the schema and column names stay stable.
2. Item 5: refuse or document? Proposed: document (decision 277 leaves unmatched text out with a reason).
3. Item 1: if no tie defect is found, report `not reproduced` and add only the pin test? Proposed: yes.
4. Item 3: no code change expected; proposed: pin test plus a docstring sentence stating why. OK?
5. Does the PM want the Step 0 stop honoured even though the brief is fully specified (footer rule)? I stopped as the footer says.

### 3. Plan (checkable finish line)

1. Read site tests and docs; locate the F4 pin test; check committed evidence for item 2 (read only).
2. Per item: failing test, fix, green. Order 4, 2, 1, 3, 5, 6.
3. Class sweep: grep `lower <=`/`not_worse`, `row.update(` in `fit/vlm.py`, `endswith("|")`/`_CELL_BREAK` and `split_keywords` in `ground_truth/` and `fit/`; a verdict per site below.
4. Run the test sets through `test_slot.py` with `-n 1`, basetemp `.tmp/p3/bt`; then ruff, ruff format, mypy bare and `--platform linux`.
5. One mutant per fixed item on a scratch copy; report.

Finish line = the Done check above.

## Class-sweep verdicts

| Pattern | Site | Verdict |
|---|---|---|
| closed/open interval test against 0 (`lower <=`, `not_worse`) | `calibration.py:309`, `vlm.py:237` (only user) | not a defect: closed interval = decision 268 "contains 0" |
| `EPS` tolerance (`>= target - EPS`, `<= budget + EPS`) | `technical.py:80`, `router.py:557`, `health.py:214,300`, `soft.py:114,187`, `cal_cuts.py:155`, `soft_sources.py:100-184`, `dedup.py:195,354-357,413,494`, `result.py:165-176` | not the same: a float tolerance of a share against a target (documented in `result.py:165`), not an interval-contains-0 test |
| a fallback row/numbers that keeps another method's numbers (`row.update`, `numbers.update`) | `vlm.py` identity branch, `numbers` dict (`brier_diff`, `brier_diff_interval`) | same defect: fixed with the row columns |
| same | `vlm.py` `numbers["cv_brier"]`, `["skipped"]` in an identity entry | not the same: keyed by method name, they describe the method choice; kept (noted in implementation-notes) |
| same | `router.py:243,297`, `dedup.py:196-205`, `overlay.py`, `evidence.py`, `run.py`, `inputs.py` | not the same: rows built fresh per key/role/sweep point with explicit null defaults, no refused candidate whose numbers survive |
| Markdown cell split / closing bar (`endswith("|")`, `_CELL_BREAK`, `.replace("\\|")`) | `ground_truth/user_verdicts.py:76,192,194,205` only; none in `fit/` | same defect at 192 (fixed); 194 and 205 correct; no other site |
| `split_keywords` / separator use | `ground_truth/user_verdicts.py:125`, `ground_truth/gold.py:188`, `concepts/discover.py:565,674,694` | not the same: folder/info-file text, not a pasted Markdown cell; the profile separator is the rule everywhere |

## Steps

1. Read-only checks: no committed value moves (`rg brier_diff evidence configs` finds nothing; the `evidence/fit/vlmcal-*` runs predate the `brier_diff` columns); F4 test is `tests/fit/test_labelfix_verdicts.py` (`test_marking_wrong_folder_rows...`); `tests/profile/test_config_key_effect.py` exists; `test_evidence_hash_scopes` and `test_json_depth` are absent.
2. Item 4: failing test (case without closing bar, `1 failed`) -> `_cells` closes only on an unescaped bar; green.
3. Item 2: three failing tests (ECE refusal, Brier refusal, no-map identity: columns absent) -> identity row and numbers null `brier_diff*`, ECE-refusal reason now carries the difference and interval; existing pins that read the refused map's numbers from the identity row moved to the reason (a helper `shown`).
4. Item 1: not reproduced; edge test (lower 0.0 kept, next float above 0 refused, bootstrap lower == 0 kept).
5. Item 3: no code change beyond one docstring sentence; pin tests (dev CV choice, exact tie goes to Platt through a labelled `_cv` double, decision-268 interval is of the chosen map only).
6. Item 5: not refused (decision 277); pinned by a test and documented in `docs/stages/G-ground-truth.md`.
7. Item 6: pin extended with `target`, `data`, `tables`, `artifacts`, `counts`: equal, passes unchanged.
8. Checks and mutants below; scratch removed (kept: `.tmp/p3/mutants.py`, `mutants.log`, `suite.log`).

## Completion report

- **Work completed:** items 2 and 4 fixed (reproduced first); items 1, 3, 5, 6: `not reproduced` / no code change, pinned by tests.
- **Result and evidence:**
  - Item 1 probe: `BrierDifference(0.01, 0.0, 0.02).not_worse` is True, `nextafter(0.0, 1)` is False; `brier_difference(p, p, ...)` gives lower == 0.0 exactly, kept. Decision 268 says the interval "contains 0": closed, correct. Not reproduced.
  - Item 3: the point Brier is on dev (K-fold) and only chooses which map is offered; the interval is on test for that one map against raw. It can change which map is offered (a different map could pass or fail the interval), but decision 268 does not cover Platt vs isotonic and choosing by the test interval would select on the test split. No change; docstring sentence + pins.
  - Tests: `tests/fit tests/ground_truth tests/cli tests/profile` (includes `test_config_key_effect`), the configs-sweep files outside them (`export/test_s9_settings`, `vlm/test_vlm_secret`, `router/test_s6_settings`, `gpu_pass/test_gpu_smoke`, `gpu_pass/test_real_models`), importers (`vlm/test_s7s_calibration_and_prompts`, `concepts/test_s3t_review`, `test_s3t_tags`, `decision/test_s8_stage`, `review/test_rvw_import`), digest-pin suites (`vlm/test_answer_modes`, `concepts/test_s3_stage`, `decision/test_s8_settings`, `dedup/test_crop_off_path_pins`, `dedup/test_storage_inputs`): `4248 passed, 9 skipped in 1608.42s` (log `.tmp/p3/suite.log`). The three changed test files then re-run on their final bytes: `81 passed`.
  - ruff check: `All checks passed!`; `ruff format --check src tests`: `632 files already formatted` (ruff format had first rewrapped two lines of my new tests); mypy bare and `--platform linux`: `Success: no issues found in 547 source files`.
  - Mutants (scratch copy of `src`, 4 MB, via `-o pythonpath=`; a first run without it was invalid because the ini `pythonpath = src` won, all survived, discarded): M4 escaped bar, M2a/b/c identity row/numbers/ECE reason, M1 `<` edge, M3 tie to isotonic, M5 fixed bar separator: all 7 KILLED (M3 only after the tie test was added). Item 6: `not_run` (test-only extension, no code changed; the fields were already equal).
- **Important changes and reasons:** `src/curation/ground_truth/user_verdicts.py` (`_cells`), `src/curation/fit/vlm.py` (identity row/numbers null, ECE reason), `src/curation/fit/calibration.py` (docstring only), tests `tests/fit/test_vlmmaptie.py`, `tests/fit/test_labelfix_verdicts.py`, `tests/ground_truth/test_user_verdicts.py`, docs `docs/stages/G-ground-truth.md`, `docs/implementation-notes.md`.
- **Problems, risks and remaining work:**
  - The identity row's `reason` text changed for the ECE refusal (an added clause) and the Brier numbers moved from columns to the reason: any later fit run writes null columns; no committed artifact or evidence holds the old ones. A reader tool that took `brier_diff` from an identity row would now see null (none exists in `src/`).
  - `mypy tests/fit/test_vlmmaptie.py tests/fit/test_labelfix_verdicts.py` named directly reports 6 errors that already exist at HEAD (e.g. the `**kw` dict at the old `brier_difference` tests); both files are outside the project's mypy `files` list. Not touched.
  - `_cells` rule: a bar preceded by a backslash is never the closing bar, so a line ending in `\|` is read as unclosed and its last cell ends in a bar; `\| |` (a space before the closing bar) closes normally.
  - Noticed, not done: cells are `.strip()`ped (Markdown padding), so `user_words` is verbatim except surrounding whitespace.
  - No fit artifact hash or committed evidence value moved.

### Research evidence

None required: project-owned code, no external API.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| none added or changed | n/a | n/a | n/a | n/a (existing `fit.calibration.*`, `ground_truth.*` and `keyword_separator` rows keep their tests; `test_config_key_effect` passed) | `0.0` in `not_worse`: protocol-bound (the null difference of decision 268); `\|` in `_cells`: protocol-bound (Markdown); `0.125`/test values: test-only |

## Handoff

- **Current status:** done and checked; nothing committed (PM commits); worktree has 8 modified files plus this task file.
- **What was already done:** items 2 and 4 fixed with tests; items 1, 3, 5, 6 pinned or documented; class sweep with verdicts; suites, lint, mypy and 7 mutants green.
- **What the next agent must do:** review the delta once (identity row nulls, `_cells`), then the PM commits and updates STATUS and DECISIONS_INDEX (decision 282 `applied:` marker for `fit/vlm.py`, `calibration.py`).
- **What must not be repeated:** the 27-minute suite run (the delta test files were re-run on their final bytes); mutants without `-o pythonpath=`.

## Review (Claude)

**Step 0 (read-only):** unknowns: whether `_cells` keeps user words verbatim for every bar/backslash/space layout; whether any reader of the identity row or `numbers` breaks on null `brier_diff*`; whether the new tests kill plausible wrong changes. Plan: probe `_cells` (13 layouts), grep every `brier_diff`/`numbers` reader in `src/`, `tools/`, `scripts/`, probe the Parquet write, run 3 mutants of mine on a scratch `src` copy (`-o pythonpath=`, `-n 1`). Finish line: findings + verdict. No suite run, nothing committed, scratch `.tmp/rv` deleted.

**Checked (evidence):**
1. `_cells` probe (via test_slot, `-n 1`): escaped bar in first/middle/last cell -> `['|a','b','c']`, `['a','b | c','d']`, `['a','b','c|']`; last cell `c\|` with and without a closing bar (` |` or `|`) -> same `c|`; no closing bar at all -> last cell kept; spaces outside the row and around cells stripped, inner spaces kept (`x  \| y` -> `x  | y`); `|` alone -> `['']`; `| a | b |` -> `['a','b']`. Words stay verbatim except the documented outer strip and the `\|` -> `|` unescape (decisions 270, 282).
2. Readers: `brier_diff*` occurs only in `src/curation/fit/vlm.py` and `calibration.py` (writers, no reader) and the new tests; nothing in `tools/`, `scripts/`, `configs/`; `numbers` is dumped as JSON (None is fine); the table goes to Parquet through `evidence.py:83`. No committed evidence or pinned hash holds the old columns.
3. My mutants (scratch copy, the 3 changed test files, `-o pythonpath=`): B `_pessimistic` drops `not r.label_source` -> KILLED (`test_by_role_and_the_notes_count_a_confirmed_wrong_folder_row_apart`); C `not_worse` with tolerance `<= 1e-9` -> KILLED (edge test); A2 parity rule for the closing bar (an even run of backslashes before the bar closes the row) -> SURVIVED (33 passed): see F1. A whitespace-insensitive variant of the item-4 guard was an equivalent mutant (discarded).

**Findings:**
- **F1 (P3, test gap)** `tests/ground_truth/test_user_verdicts.py:299-308` vs `src/curation/ground_truth/user_verdicts.py:192`. Repro: `| a | b | c\\|` (two backslashes, then the bar) is read as an escaped bar (last cell `c\|`, row unclosed); a CommonMark-style parity rule (`\\` is an escaped backslash, the bar closes) passes all 33 tests. Observed: the rule "a bar preceded by a backslash is never the closing bar" is pinned only for one backslash. Expected: a test (or doc line) for the doubled backslash. Fix: add a parametrised case `c\\|` -> `c\|` (current behaviour) to the test.
- **F2 (P3, pre-existing, not this diff)** `src/curation/fit/evidence.py:83`: `pa.Table.from_pylist` takes its columns from the FIRST row only (probe: a later row's extra key was dropped). `vlm_calibration_keys` rows differ by status (a `no_entry` first row has only the base keys), so later columns, `brier_diff*` included, can vanish from the Parquet. Item 2 helps only when an identity row is first. Fix (separate task): build the schema from the union of keys or give every row the same keys.
- **F3 (P3, note)** `vlm.py:267-270` (`unconfirmed`, no entry) still carries the refused map's `brier_diff*` and `method=<map>`: consistent with "the row describes the map that was tried", unlike the identity row; a convention choice, no change needed.
- Informational: for an identity row the refused map's Brier difference is now machine-readable nowhere, only as 4-decimal text in `reason` (the builder's Step 0 question 1).

No P0-P2 finding. Not-reproduced items 1, 3, 6 agree with decisions 268 and 277; docs match the code.

**Verdict: PASS**
