# T-SEMODE: no modal error dialog from a crashing test child (Windows)

Requirements: R-040, AGENTS.md section 7, standing rule S07. Role: dev (code). Trivial: no.

## Step 0

### Unknowns and failure modes
1. Inheritance: `SetErrorMode` is per-process and, per docs, a child inherits it unless `CREATE_DEFAULT_ERROR_MODE` is passed. `subprocess` passes neither by default (to verify in the installed 3.12.10 `subprocess.py`, and on the machine with a child that reads its own mode).
2. Where to set it: calling `SetErrorMode` in `test_slot.py` itself changes the slot process too (harmless: it only waits and spawns) but is global to that process; alternative `preexec`-style hooks do not exist on Windows. Setting it once in `main` before `subprocess.call` is the smallest change.
3. `SEM_NOGPFAULTERRORBOX` (0x0002) suppresses the WER crash dialog; `SEM_FAILCRITICALERRORS` (0x0001) suppresses the critical-error box; `SEM_NOOPENFILEERRORBOX` (0x8000) the open-file box. Claims to verify on Microsoft Learn (SetErrorMode, SetThreadErrorMode, CreateProcess flags, WER settings). Caveat to check: WER can also be driven by registry (`DontShowUI`, `Disabled`) and a JIT debugger (AeDebug), which SEM flags may not override; Python 3.12 child may itself already set a mode (CRT `_set_abort_behavior`, `faulthandler`).
4. The child can reset its own mode (a test that calls `SetErrorMode(0)`); out of our control, documented only.
5. Test hazards: the crash probe must run in a subprocess with a timeout; if the dialog still appeared, the probe would hang until timeout (it is then killed by recorded PID). The probe runs only in the test, never in the dev loop.
6. Return value: ctypes `windll.kernel32.SetErrorMode` returns the previous mode as UINT; a read of the current mode needs `SetErrorMode(0)` then restore (no pure getter in the child); `SetThreadErrorMode(0, &old)` is a true getter for the thread and needs Win7+.

### Questions (ranked, with proposed answers)
1. Set the mode in the slot process (inherited) or pass `creationflags` to `subprocess.call`? Proposal: set in the slot process via `SetErrorMode(old | flags)` (OR with the existing value, never clear bits), restore in `finally`; no `CREATE_DEFAULT_ERROR_MODE`, which would undo it. 
2. Flags: `SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX` (0x8003). Proposal: yes, all three as the brief names.
3. Fixed invariant, not a setting? Proposal: yes, classified `safety-bound` (an unattended runner must never block on a dialog); no profile key, so Configuration audit rows are `not applicable` with that reason.
4. Does the crash still return a non-zero code on a machine whose registry enables a JIT debugger? Proposal: test only asserts non-zero within timeout; report the observation, no registry edits.
5. Linux: no change. Proposal: guard by the existing `NATIVE_WINDOWS`; the function is a no-op elsewhere, tested by a monkeypatched non-Windows path.

### Plan
1. Research: Microsoft Learn pages (SetErrorMode, SetThreadErrorMode, CreateProcess `CREATE_DEFAULT_ERROR_MODE`, WER `DontShowUI` note), install-version checks (`subprocess.py` creationflags; ctypes `windll.kernel32` signature) and a live child probe; record `docs/note/N186-windows-error-mode.md` + index row in `docs/note/README.md` with claim classes.
2. Complete the template `Configuration impact` here (expected: `None`, fixed safety-bound literal 0x8003 with reason; no model/path/device/timeout setting touched).
3. Edit `tools/agent-workflow/test_slot.py`: `_suppress_error_dialogs()` returning the previous mode; call in `main` before `subprocess.call`; restore in `finally`.
4. Tests in `tools/agent-workflow/tests/test_test_slot.py`: (a) Windows-only child reads its mode via `SetErrorMode` and asserts the three flags; (b) Windows-only crash child (`ctypes` write to address 0) returns non-zero within a timeout; (c) non-Windows no-op via monkeypatch. Skips carry a reason.
5. Checks, through `test_slot.py`, from the worktree root, pytest `-n` <= 2, scratch in `.tmp/sem/`: `test_test_slot.py`, `test_cli_worker_codex.py`, `test_guard_config.py`, `test_tool_guard.py`, `tools/ci/tests/test_workflow_and_assert.py`, `tests/gpu_pass` importers only if collectible (else `not_run` with reason); `ruff check`, `ruff format --check`, `python -m mypy`. Class sets (configs sweep, `test_config_key_effect`, digest pins): not applicable, no profile key or pinned digest changes (to re-confirm at the end).

Finish line (checkable): the new Windows tests pass, the crash probe returns non-zero within its timeout, the three lint commands are clean, the note and index row exist, and the task file has the Research evidence and audit rows.

### Configuration impact
`None`: the flags (0x8003) are a `safety-bound` invariant of an unattended runner; no profile key, path, device, timeout or lifecycle setting changes.

## Result (approved plan built)

- Code: `tools/agent-workflow/test_slot.py` (`ERROR_MODE_FLAGS`, `_suppress_error_dialogs`, `_restore_error_mode` around `subprocess.call`). Tests: 5 new in `tests/test_test_slot.py` (4 Windows-only with skip reason, 1 off-Windows no-op). The crash test runs the slot in its own subprocess, so it passes without an outer slot (CI).
- Note: `docs/note/N186-windows-error-mode.md` + index row.
- Checks: `test_test_slot.py` 11 passed; `test_cli_worker_codex.py` + `test_tool_guard.py::test_pm_pushing_alias_is_blocked` run alone: 348 passed, 1 skipped. One combined `-n 2` run of the four importer files gave 673 passed, 1 failed (`test_pm_pushing_alias_is_blocked`), 1 collection ImportError in `test_cli_worker_codex.py`; neither reproduced alone, not investigated. `ruff check`: "All checks passed!"; `ruff format --check`: "93 files already formatted" (after formatting my test file); `python -m mypy` last line: `Success: no issues found in 504 source files`.
- Not run: `tests/gpu_pass/*` (GPU/model), a mutant (the unprotected crash would open a dialog), crash probe with a JIT debugger/registry WER. Class sets (configs sweep, `test_config_key_effect`, digest pins): not applicable, no profile key or pinned digest changes.
- Audit: no operational value changed, so no override/refusal rows.
- Noticed, not done: the combined-run failure and ImportError above.
