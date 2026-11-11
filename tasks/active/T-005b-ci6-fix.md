[NEW TASK: T-005b] Make CI green after the storage layer merge: fix the two test defects that CI window 6 revealed (CI-7 in a `tools/ci` test, CI-8 in a `tests/storage` test). Tests only; no runtime code changes.

Kind: code
R-IDs: R-040, R-031
Task file: tasks/active/T-005b-ci6-fix.md
Approach note: none: the failing lines are in `.tmp/ci-run-6/failed.log` in your worktree (copied there by the PM); both root causes below were read by the PM in `tools/ci/tests/test_workflow_and_assert.py` and `tests/storage/test_storage_scratch.py`
Test sets: not applicable: two test files are corrected; no class suite changes; run only the two files you change
Root cause: (CI-7) the PM added the step "Tests of tests/storage" to `.github/workflows/ci.yml` (commit `02185df`); `test_tests_run_through_the_slot_limiter` (`tools/ci/tests/test_workflow_and_assert.py:84-97`) pins the list of test trees the workflow runs and was not updated, so it fails on all four jobs. (CI-8) `test_property_the_used_size_never_passes_the_limit` (`tests/storage/test_storage_scratch.py:126-134`) creates its directory with `tempfile.TemporaryDirectory(dir=os.environ["TMP"])`; `TMP` exists on Windows only, so both Linux jobs fail with `KeyError: 'TMP'` (1 failed, 407 passed, 6 skipped); the Windows jobs pass.
Class sweep: before changing code, list under `## Step 0`: (a) every place in `tests/storage` and `tests/profile` (tests, helpers, conftest, child scripts) that reads an environment variable, the OS temp folder (`tempfile` without an explicit `dir`, `gettempdir`) or anything else that exists on one platform only or lies outside the project root; (b) every test in `tools/ci/tests` that pins a list taken from `.github/workflows/ci.yml`, and whether it matches the workflow now. Fix every row that is wrong on Linux or Windows or that writes outside the project root.

## Brief header

- **Goal:** the steps "Tests of tools/ci" and "Tests of tests/storage" pass on `ubuntu-latest` and `windows-latest` with Python 3.11 and 3.12.
- **Evidence (CI run 42930169510 on `02185df`):** all four jobs: `tools/ci/tests/test_workflow_and_assert.py::test_tests_run_through_the_slot_limiter` (1 failed, 209 passed). Both Linux jobs: `tests/storage/test_storage_scratch.py::test_property_the_used_size_never_passes_the_limit - KeyError: 'TMP'`. Every other step green on all four jobs (so the Linux `flock`, directory-sync and hard-link tests passed).
- **Required behaviour:**
  1. CI-7: the pinned list names `tests/storage` too (the list stays exact: each test tree once).
  2. CI-8: the property test gets its directory from pytest's base temp (the session `tmp_path_factory` fixture works with Hypothesis; a function-scoped `tmp_path` does not), one fresh directory per generated example, so nothing is written to the OS temp folder and no environment variable is read. Keep the property and its bounds unchanged.
  3. Every other row of the sweep lists that is wrong.
  4. In `## Step 0` also list the 6 tests skipped on Linux and the reason each skip gives, from the test source (the PM compares it with the CI log).
- **Scope:** `tools/ci/tests/test_workflow_and_assert.py`, `tests/storage/test_storage_scratch.py`, other files under `tests/storage` or `tests/profile` only for sweep rows, this task file.
- **Out of scope:** everything under `src/`, `.github/workflows/ci.yml`, other tools, documents, Git writes.
- **Done check:** (1) both sweep lists are in this file with every row fixed or justified; (2) the two changed test files pass on Windows through `test_slot.py`; (3) `ruff check` and `ruff format --check` pass on the changed files (root settings for `tests/`, the tool's `ruff.toml` for `tools/ci`); (4) Linux is marked "proven by next CI run".
- **Configuration impact:** none: no runtime code, no profile key, no literal in a runtime path. Configuration audit: not applicable (tests only); say so in the report.
- **Research required before code:** the installed Hypothesis and pytest behaviour you rely on (which fixtures a `@given` test may use), cited from the installed source or its health-check message, one row in a `Research evidence` table.
- **Output:** the sweep lists under `## Step 0`, then continue without waiting (the fix list is approved by the PM). Report under 12 lines in the ORCHESTRATION 8.4 format; details under `## Report`.
- **Step budget:** about 25 tool calls. **Run limit:** 40 minutes. CPU only, no network, no paid calls, no installs.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you are started in; never edit the main checkout. Run only the two test files you change, through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under your worktree's `.tmp/`.
- Python 3.11 and 3.12, Windows and Linux: nothing newer than 3.11.
- Before the report, remove what you created under `.tmp/` except small cited files.

## Step 0

## Report
