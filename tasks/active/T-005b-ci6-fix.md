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

Unknowns: none blocking. Plan: (1) add `tests/storage` to the pinned list; (2) use `tmp_path_factory.mktemp` in the property test; (3) run the two files; (4) ruff. Finish line: Done check 1-4.

### Research evidence

| Claim | Class | Source |
|---|---|---|
| A `@given` test may use the session-scoped `tmp_path_factory`; a function-scoped fixture (`tmp_path`) raises `HealthCheck.function_scoped_fixture` because it resets once per test, not per example | source-verified | installed `hypothesis` 6.170.15 `_settings.py:247-251` (health-check text); pytest 9.2.0 `_pytest/tmpdir.py:314` (`tmp_path_factory` fixture), `:122` (`mktemp`, numbered, unique per call) |

### Sweep (a): `tests/storage` and `tests/profile`, environment / OS temp / one-platform-only / outside root

| Place | What it does | Verdict |
|---|---|---|
| `storage/test_storage_scratch.py:128-130` | `tempfile.TemporaryDirectory(dir=os.environ["TMP"])` | defect (CI-8): fixed with `tmp_path_factory.mktemp` |
| `storage/storage_helpers.py:134` `child_env()` | copies `os.environ` for child processes, sets `PYTHONPATH` | ok: only inherits; no variable required; children write under paths the test passes |
| `storage/test_storage_crash_process.py:34` | `{**os.environ, ...}` for the crash child | ok: same |
| `profile/test_canonical_and_cli.py:48` | `{**os.environ, ...}` for the CLI child | ok: same |
| `storage/test_real_store.py:19` | `os.environ.get("CURATION_REAL_STORE_PROFILE")`, optional; absent means skip | ok: optional opt-in, never `[]`-indexed |
| `storage/test_storage_object.py` (39, 69, 94, 138, 440-482) | `monkeypatch.setenv` decoys; `HOME` set to a tmp dir | ok: set under the test, restored by monkeypatch, paths under `tmp_path` |
| `storage/storage_helpers.py:119`, `profile/test_paths.py:92,166`, `profile/test_reserved_words.py:311` | skip when no symlink/junction can be made | ok: Linux always can; Windows uses a junction fallback (`cmd /c mklink`, guarded by `os.name == "nt"`) |
| `tempfile` without `dir`, `gettempdir`, `mkdtemp`, `expanduser`, `Path.home`, `/tmp` in both trees | grep: no other hit | none |
| conftest files in both trees | none exist | none |

### Sweep (b): tests in `tools/ci/tests` that pin a list from `ci.yml`

| Test | Pins | Matches workflow now |
|---|---|---|
| `test_workflow_and_assert.py::test_tests_run_through_the_slot_limiter` | test trees of the pytest steps | was wrong (no `tests/storage`): fixed |
| same test, basetemps | `.tmp/ci/` prefix, all distinct | yes (`agent-workflow`, `ci`, `profile`, `storage`) |
| `test_pipeline_checks_use_the_root_settings` | single commands present (`ruff check src tests`, `ruff format --check src tests`, `python -m mypy`, export `--check`, `pip install -r requirements-cpu.txt`) | yes: all present in `ci.yml` lines 59-109 |
| `test_ci_config.py`, `test_gh_ci.py` | only the file name `ci.yml` / `.github/workflows/ci.yml` and the dispatch ref | yes |
| other tests in the file (shell, order, permissions) | no list of test trees | not list pins |

### The 6 tests skipped on Linux (from test source; the CI log shows only the count, "6 skipped")

| # | Test | Reason given |
|---|---|---|
| 1 | `test_real_store.py::test_commit_resume_two_writers_verify_and_sweep_on_the_configured_store` | "not_run: set CURATION_REAL_STORE_PROFILE to a ready profile file to check a real store" |
| 2 | `test_storage_keys.py:114` test | "the path limit is applied on Windows only" |
| 3-5 | three tests marked `WINDOWS_ONLY` (`test_storage_paths_race.py:44,53,81`) | "the extended-length prefix is a Windows form" |
| 6 | `test_storage_posix.py:104` test | "Python's open() omits delete sharing only on Windows" |

Sum 1+1+3+1 = 6, equal to the CI count. All are legitimate platform or opt-in skips; no `pytest.skip` call applies on Linux.

## Report

- Changed: `tools/ci/tests/test_workflow_and_assert.py` (pinned list gains `tests/storage`, still each tree once); `tests/storage/test_storage_scratch.py` (property test takes `tmp_path_factory`, one `mktemp("used-size")` per example; property and bounds unchanged; no env var, no OS temp).
- Tests (Windows, through `test_slot.py`, basetemp `.tmp/T-005b/a`): the two files, 33 passed.
- Lint: `ruff check` and `ruff format --check` pass on both (root settings for `tests/`; `tools/ci` run from `tools/ci` with its `ruff.toml`): "All checks passed!", "1 file already formatted" each.
- Linux: proven by next CI run (not_run here).
- Configuration audit: not applicable (tests only; no runtime code, profile key or literal).
- Noticed, not done: none.

## Review record (PM, 2026-11-11)

Ordinary risk (two test files, 12 changed lines): one reviewer that did not write the change, plus the PM's read of the diff.

- **Review of `eb55cef..8510087`: PASS** (Gemini 3.8 Flash high, reading only): the pinned list equals the four test trees of the workflow; the property and its bounds are unchanged and it reads no environment variable and no OS temp folder; the six Linux skips match the skip conditions in the test source. Two non-blocking findings on this file only: F1 P3 (sweep row "conftest files: none exist" is wrong: `tests/storage/conftest.py` and `tests/profile/conftest.py` exist; the PM checked that neither reads the environment or the OS temp folder) and F2 P4 (the sweep list omits the legitimate platform skips and branches). Corrected here by this record; no code change follows.
- **Accepted.** `not_run`: Linux (proven by the next CI run).
