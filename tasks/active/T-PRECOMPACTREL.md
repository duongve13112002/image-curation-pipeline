# T-PRECOMPACTREL: the worker PreCompact progress block writes no absolute paths

R-022, R-028 (location-agnostic code and repository text). Lesson of 2026-11-15 (T-ABSPATH: absolute checkout paths in tracked task files).

## Brief header

- **Goal:** the `AUTO PROGRESS` block that `tools/agent-workflow/hooks/worker_progress.py` writes into a worker's tracked task file never contains an absolute machine path: the git status cwd, the last changed files and the assistant excerpt name paths relative to the worker's root.
- **Done check:** new tests in `tools/agent-workflow/tests/test_worker_progress.py` fail on the current code and pass after the change (cwd line, a file inside the root, a file outside the root, a root prefix in the excerpt, Windows and POSIX separators); the existing worker_progress and guard config tests pass; `ruff check`, `ruff format --check` and bare `python -m mypy` pass in the worktree.
- **Scope:** `tools/agent-workflow/hooks/worker_progress.py`, `tools/agent-workflow/tests/test_worker_progress.py`, `tools/agent-workflow/guard_config.json` and its test only if a new setting is needed, `tools/agent-workflow/README.md` if it describes the block, this task file.
- **Out of scope:** `precompact_snapshot.py` (the PM note is Git-ignored), other hooks, existing task files.
- **Run limit:** about 40 minutes, CPU only, no network.

## Configuration impact

None expected: a path is shown relative to the worker's root (the event `cwd`, a fixed protocol of the hook); a path outside the root is shown by a fixed marker plus its file name. If a configurable choice appears, it goes into `guard_config.json` `worker_progress` with a validation test.

## Step 0 (pre-approved)

Unknowns: none. Plan: `display_path` (relpath of the lexically resolved path against the root; ValueError or `..` means outside, shown as `<outside-root>/<base name>`), `relativize_root` (literal root prefix, both separators, case-insensitive on Windows, not followed by a name character), cwd line `.`; tests, mutants, lint.

## Steps

1. Code in `worker_progress.py` (`display_path`, `relativize_root`, `OUTSIDE_MARKER`, three call sites). Block format and heading unchanged.
2. Tests added: `test_block_names_no_absolute_root_path`, `test_display_path_outside_cases`. The first run after the code change passed 166 and failed my new test only because the excerpt keeps the original separator after `.` (test fixed). New tests were written after the code, so "failing on old code" is shown by the mutants `old-cwd-line`, `no-display-path`, `no-excerpt-relativize`, which restore the old behaviour: all killed.
3. Mutants (scratch copy `.tmp/tprecomp/mutate.py`): old-cwd-line, no-display-path, no-excerpt-relativize, outside-as-inside, no-name-guard: 5/5 killed.

4. QA feedback: `relativize_root` also replaces the project root (`gc.ROOT`, `build_block(project_root=...)`) by `PROJECT_MARKER` (`<project-root>`), after the worker root (so cwd equal to the project root gives `.`). New test `test_excerpt_marks_the_project_root_from_a_worktree`; the older absolute-path test now passes an unrelated `project_root`. Mutants `no-project-marker` and `project-first`: killed. 168 passed; ruff check, ruff format --check and mypy clean.

## Completion report

Tests: `test_worker_progress.py` + `test_guard_config.py` 167 passed (via test_slot). `ruff check` passed; `mypy` passed (497 files); `ruff format --check` flagged one comment line, fixed (re-checked at handoff). `not_run`: POSIX run (Windows only here; Windows-only assertions are guarded by `os.name`).

### Research evidence

`os.path.relpath` raises ValueError across drives (Python docs, ntpath source): handled as outside; covered by the `Z:` case on Windows.

### Configuration audit

No user value added: root = event cwd, marker is a protocol constant of the hook (`protocol-bound`). No `guard_config.json` change.

## Handoff
