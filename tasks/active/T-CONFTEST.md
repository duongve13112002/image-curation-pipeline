# T-CONFTEST: tool-test `conftest` module-name collision (decisions 440, 442, 447, 449; R-031)

Step 0 (user-approved scope, decisions 442/447): unknown = none blocking. Plan: reproduce, find class, add uniquely named helper modules, repoint imports, verify. Finish line: both dirs pass in one session with the same counts as alone.

## Configuration impact
none, tooling tests only (no `src/`, profile or workflow change).

## Root cause and class (S31)
Root cause: pytest's default `prepend` import mode (no `--import-mode` in `pyproject.toml`) names a package-less `conftest.py` just `conftest`. `tools/agent-workflow/tests` and `tools/ci/tests` each own one; a test's bare `from conftest import X` resolves via `sys.modules["conftest"]`, i.e. whichever tree loaded last/first. Wrong tree: `ImportError` at collection or at a function-level import.
Class: test modules importing helpers from a bare `conftest`, in a session with a second `conftest`.
Members (before): 27 modules, all dispositions fixed (imports repointed): 20 under `tools/agent-workflow/tests` (e.g. `test_tool_guard.py:416` function-level import, the one failure) and 7 under `tools/ci/tests` (`test_ci_config.py:14`, `test_gh_ci.py:16`, `test_gitleaks.py:19`, `test_real_checkout.py:22`, `test_round1.py:20`, `test_session_hook.py:13`, `test_workflow_and_assert.py:18`). `tests/**`: 0 `import conftest` (grep over `tests`), its conftests are fixtures only; not members.
Fix: helpers moved into `tools/agent-workflow/tests/aw_helpers.py` and `tools/ci/tests/ci_helpers.py` (unique names); conftests keep fixtures and import them; tests import the helper modules. Global import mode untouched.

## Evidence
- Before (combined, `-n 2`): `.tmp/t442/before.txt`: 1 failed, 2511 passed, 3 skipped, 20 errors.
- Collect counts after: agent-workflow 3782, ci 286, combined 4068 (3782 + 286).
- After: `.tmp/t442/after.txt` (see report).
- ruff check and format --check on both dirs: clean.

## Configuration audit
No user value, setting or literal added or changed; rows not applicable.
