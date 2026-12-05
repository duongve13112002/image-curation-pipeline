# T-SPOOLUNLINK — R-029, R-031, R-040

**PM acceptance (2026-12-05 22:3x):** PM read the full diff (`Plan.table()` reads through a closed `pq.ParquetFile`; one regression test); no separate reviewer for this one-line change. Evidence is an experiment, not a proven handle owner: immediate unlink after the dataset reader failed 23 of 500, after an explicitly closed `ParquetFile` 0 of 500; test file loop 29/30 before, 30/30 after. PM run on main: `tests/apply` and top-level tests 260 passed, 3 skipped. Open: if an external scanner ever holds the file, `discard` still raises (no bounded retry added).

## Task brief

- **Goal:** Find the Windows spool sharing violation's owner and fix it; decisions 77, 523, 613.
- **Done check:** 30 Windows runs before and after, regression, specified test sets, mutations and static checks.
- **Scope:** apply spool defect and unlink/replace class audit, tests, this task file. No commit, GPU, network, installs or apply execution.
- **Current status:** Researching.

## Step 0

- **Unknowns and failure modes:** Arrow dataset reader lifetime, writer or external file handles; a retry could obscure real errors; Windows reproduction is intermittent.
- **Questions:** Which process owns the handle? Determine experimentally; do not infer from WinError 32 alone.
- **Plan:** Inspect CI and installed Arrow, reproduce in 30 runs, identify handle ownership, fix its owner, audit apply file operations and run requested checks. User approved Step 0 and implementation.

### Research required before code

CI log lines 111–160, apply/plan.py, installed pyarrow parquet/core.py, test_t_af_24_plan.py; determine reader and writer lifetimes.

### Configuration impact

The existing journal path and spool lifecycle are affected. No configuration change is proposed; any retry or timeout requires a further audit before implementation. Schema: curation.profile.approval; profiles: configs/curation.example.yaml and configs/curation.dev.example.yaml.

## Steps

- Read CI failure and plan implementation; ownership remains unknown. Next inspect Arrow and reproduce.
- Installed PyArrow 26.0.1 defaults `read_table` to a dataset, `memory_map=False`, `pre_buffer=True`. A 500-read Windows probe observed 23 sharing violations with `read_table` and 0 with a closed `ParquetFile`; process identity remains unproven. Baseline suite loop running.
- Baseline: 29/30 passes; one WinError 32 in the sibling spool test. Replaced dataset read with context-managed ParquetFile and added a test retaining the table while checking reader closure and discard.
- Windows combined apply and top-level tests: 260 passed, 3 skipped. Ruff: `All checks passed!`; format: `2 files already formatted`. Windows mypy passed; Linux mypy passed with `--follow-imports=silent` (unmodified `apply_helpers.py:223` otherwise errors on `os.CreateJunction`). Three scratch mutants killed: old reader, missing close, empty columns (third killed by existing schema test).
- Post-fix 30/30 Windows runs passed (`test_t_af_24_plan.py -n 2`, 11 tests per run). Precise operating-system handle owner remains unproven; do not claim the root-cause done check complete.

### Apply unlink/replace audit

| Location | Verdict |
|---|---|
| plan.py publish replace | Spool writer closed; fsync handle closed before replace; plan table reader now closed. |
| plan.py discard unlink | Writer and table reader closed; abandoned streaming generators require their caller to close them. |
| plan.py sweep unlink | Prior abandoned spool under journal lock; no current reader is opened by sweep; external sharing errors propagate. |
| journal.py write_atomic replace | Own temporary file is written and closed, never read before replacement; destination sharing errors propagate. |
| fsops.py remove unlink, callers execute.py and recover.py | Parts/tombs/captures: copying and hashing use context-managed handles; recovery records errors, execution propagates. |
| execute.py and undo.py stop report remove | Previously written reports removed without a fresh reader; errors propagate. |

## Completion report

- **Work completed:** `Plan.table()` uses an explicitly closed single-file reader; regression test checks closure with the returned table retained. Apply unlink/replace class audit above.
- **Result and evidence:** Windows Python 3.12.10, pyarrow 26.0.1; 30-run baseline 29 pass / 1 fail; post-fix 30 pass / 0 fail. Combined `test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 tests/apply <all top-level test_*.py> --basetemp .tmp/spoolunlink/all`: 260 passed, 3 skipped. Three scratch mutants killed. `ruff check` output `All checks passed!`; `ruff format --check` output `2 files already formatted`. Mypy win32 `Success: no issues found in 2 source files`; Linux with `--follow-imports=silent` same. Without suppression Linux reports unchanged `tests/apply/apply_helpers.py:223: Module has no attribute "CreateJunction"`.
- **Important changes and reasons:** Reader lifecycle is deterministic; no new settings. Dataset read is correlated with the failure, but its file-handle owner is not proven.
- **Problems, risks and remaining work:** Root-cause owner still requires direct evidence. External scanner contention remains possible and is not handled with retries. Native Linux tests, independent review and Python 3.11 Windows CI are not_run. No GPU, cloud, network or apply execution, per brief. Scratch `.tmp/spoolunlink/` remains: cleanup command was blocked by the `write_guard` hook; it contains test-created reparse points and must not be traversed. Scoped Git status: two modified files and this untracked task file; no commit.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| CI failure | CI 47531069688 log lines 111–160 | raw | WinError 32 immediately after table read; owner not identified | experiment |
| Reader lifetime | installed pyarrow 26.0.1 parquet/core.py lines 208–355, 437–443, 1903–1934 | raw | dataset read has no explicit close; ParquetFile context closes its reader; memory mapping defaults off; pre-buffer uses a background pool | source-verified |
| Reader comparison | .tmp/spoolunlink/test_probe.py | raw | Windows: dataset 23/500 sharing violations, explicitly closed ParquetFile 0/500 | experiment |
| Process handle probe | .tmp/spoolunlink/test_handles.py, Windows 3.12 | raw | 15 failures in 500; subsequent own-process snapshot found no matching handle. Snapshot races transient closure and cannot identify another process. | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Spool reader lifecycle | Existing journal path; curation.profile.approval | Existing settings validation; deterministic close, no new user value | Existing profiles | Not applicable: no configuration changed | safety-bound |

## Handoff

- **Current status:** TESTING; root-cause verification incomplete.
- **What was already done:** Patch, regression, Windows repetitions, audit, static checks and mutations above.
- **What the next agent must do:** Identify the actual holder at failure, assess whether external contention requires a bounded honest recovery path, and review the patch.
- **What must not be repeated:** Do not infer ownership from WinError text or the post-error handle snapshot; do not repeat the completed 30-run comparisons on unchanged bytes.

## Worker completion

- [x] **Changes:** Explicitly close the plan Parquet reader; add a reader-lifetime regression test and audit apply file removal and replacement sites.
- [x] **Checks:** Windows baseline 29/30, post-fix 30/30; broader selection 260 passed and 3 skipped; three mutants killed; Ruff and format passed; mypy results and Linux helper limitation recorded above.
- [x] **Cleanup:** No processes left running. Scratch `.tmp/spoolunlink/` remains because `write_guard` blocked cleanup; it contains reparse points and must not be traversed.
- [x] **Remaining:** Identify the actual handle holder and assess external contention; independent review and native Linux and Windows Python 3.11 CI remain unrun. No commit made.
