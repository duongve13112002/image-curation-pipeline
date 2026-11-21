# T-TOOLP3 review 2 (delta re-review of fix round 1, `478048d..2224a63`)

Reviewer: Claude Code, model claude-opus-5-5 (effort not stated by the PM). Role: fresh reviewer, read only except this file and `.tmp/r2/`. R-008; decisions 60, 403.

**Step 0 (review role, continued without stopping).** Unknowns: the live Codex elevated sandbox's read rights (no live call allowed); whether the summarised N205 fragments match the raw file. Plan: (1) read the delta, the Fix round 1 section, the first review and the Codex grant/read code; (2) probe the real Windows liveness, the worktree resolution and the mixed lock layouts on a scratch slot directory; (3) run the two delta test files and 3 own mutants through the canonical limiter; (4) re-read the 0.171.0 schema; (5) write findings and a verdict. Finish line: this file ends with a verdict.

## Checks against the brief

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | P2 fixed at every stale-lock site | **Fixed.** `_windows_alive` (`test_slot.py:150-160`): only `ERROR_INVALID_PARAMETER` (87) after a failed `OpenProcess`, or an exit code other than 259, is dead; a failed `GetExitCodeProcess` is alive. POSIX `_alive` (`:172-176`): only `ProcessLookupError` is dead, `EPERM`/other `OSError` alive. `_acquire` (`:230-243`) unlinks only when `_alive` is False; an unparseable lock is skipped, never removed. `_legacy_live` (`:205-220`) unlinks only a dead owner and ignores a refused unlink. `main()` `finally` (`:289-291`) unlinks only the caller's own slot. | Probe B (real Windows, this machine): own pid True; a waited child False; pid 4, `lsass.exe`, `csrss.exe`, `wininit.exe` True. Mutant m1 (POSIX `except ProcessLookupError` widened to `OSError` = dead) killed by 3 tests. |
| 2 | `main_checkout` hardening | **Fixed.** `lstat` + `S_ISLNK`/reparse refusal (`:80`); back-pointer resolved relative to the admin dir, as git writes relative pointers (`:97-99`); project marker in `slots_dir` (`:125`); `_first_line` reads `utf-8-sig`. | Probe A: the worktree copy resolves `D:\...\image-curation-pipeline\.tmp\pm-state\test-slots` and `...\locks` (back-pointer `D:/.../.tmp/worktrees/toolp3/.git` matches). Mutant m2 (marker check removed) killed. |
| 3 | `locks/` layout, single grant, `max` from parent, legacy counted | **Fixed, one P3 below.** `codex_backend.LOCK_PARTS` (`codex_backend.py:29`) = `test_slot.LOCKS_PARTS`; `slot_grant` returns only `.tmp/pm-state/test-slots/locks` (`:533-546`), merged into `write_paths` (`:620-622`); `_limit` reads `max` from `slots_dir()`. Legacy live locks reduce the range (`:230`), but see F1. | Probe C; tests below. |
| 4 | Pre-mortem: can a Codex worker in `.tmp/worktrees/<name>` read `<main>/.git/worktrees/<name>/gitdir`? | **Yes (not blocking), with the reasons labelled.** (a) Policy, source-verified: the profile `extends=":workspace"` (`codex_backend.py:777`) and denies only `auth.json`, `.secrets` of every protected root and `extra_deny_paths` (tracked `[]`, `codex_profiles.json:8`); nothing denies `.git` or the main checkout. (b) ACL, measured with `icacls`: `.git/worktrees/toolp3/gitdir` carries exactly the same inherited ACL as `tools/agent-workflow/test_slot.py` (`BUILTIN\Users:(I)(RX)`, `Authenticated Users:(I)(M)`), a file Codex workers already read when they run the canonical limiter (the round-0 failure was errno 13 at the lock **write**, after the script and `max` were read: task file row `:19`). (c) Assumption: the elevated sandbox restricts writes (write-restricted token / capability ACEs), not ordinary reads; not live-checked. (d) A worker that runs the canonical script (as every brief footer says) never reads the back-pointer: the main `.git` is a directory. | Live Codex sandbox read: `not_run` (no live call allowed). |
| 5 | README and N205 match code and source | **Match.** README `test_slot.py` row and the Codex grant paragraph match the code; the `input_tokens` rule matches `codex_guard.py:452-455`. Decision 403 (`DECISIONS_INDEX.md:147`) says "at most one pytest command per project at a time", matching "1 under decision 403". N205 `TokenUsage`, `error`, `token_usage` fragments re-read today from the raw `rust-v0.171.0` schema URL (WebFetch, quoted fragments, so still not byte-compared): identical to N205. The 0.169.0 URL was not re-read (`not_run`, the implementer's reading stands). | |

## Findings

**F1 (P3) mixed-layout count can exceed the limit during migration.** `test_slot.py:230`: `range(max(0, _limit() - _legacy_live()))` shrinks the set of **indexes** tried, but it does not count live new-layout locks at higher indexes. Reproduction (probe C, scratch `SLOTS`): `max` = 2, live `locks/slot-1.lock` (own pid) and live flat `slot-0.lock` (own pid), i.e. 2 runners already; `_acquire()` returns `locks/slot-0.lock`, a third runner. Observed: 3 concurrent under limit 2. Expected: wait. Reach: only while an old-layout lock is live and `max` ≥ 2 (or `max` lowered while a runner holds a high index); with `max` = 1 (decision 403) only index 0 exists, so not reachable today. Minimal fix: count live locks in `locks/` (same `_alive` rule, unreadable = live) plus `_legacy_live()`, and take a free index of `range(_limit())` only while that sum is below the limit; a test with the probe C layout.

**F2 (P3) untested branch: an unreadable legacy lock counts as live.** `test_slot.py:210-213`. Reproduction: mutant m3 (drop `live += 1` before `continue` in the unreadable branch) survives `test_test_slot.py` (41 passed, same as baseline m0). Expected: a test that writes an empty or garbage `test-slots/slot-0.lock` with `max` = 1 and asserts the runner waits. Minimal fix: add that test.

No P0-P2 finding.

## Noticed, not done (pre-existing, outside the delta)

- A lock holding a pid outside the C `DWORD`/`pid_t` range crashes the limiter: probe D (`locks/slot-0.lock` = `99999999999999`, `max` = 1) raises `ctypes.ArgumentError: argument 3: OverflowError` from `OpenProcess` (`:150`; the same call existed at `478048d`); the lock is kept (fail-safe), but every runner exits with a traceback while it exists. POSIX `os.kill` raises `OverflowError` likewise. Any Codex worker can write such a file (accepted risk of the grant). Fix later: treat an out-of-range or non-positive pid as an unparseable lock (skip, never delete).

## Tests and mutants (actual)

- Canonical limiter, `-n 2`, `--basetemp .tmp/b`: `tests/test_test_slot.py` + `tests/test_cli_worker_codex.py`: **390 passed, 1 skipped in 52.24s**.
- Own mutants on scratch copies (`.tmp/r2/mut/m*`, limiter, serial): baseline m0 41 passed, 1 error (`test_off_windows_the_error_mode_is_left_alone`, copy-layout fixture error, the same one the implementer reported); m1 killed (3 failed); m2 killed (1 failed); m3 **survived** (F2).
- Probes: `.tmp/r2/probe.py` through the canonical limiter (A-D above). Scratch removed after this review.
- `not_run`: live Codex sandbox (read of the back-pointer, lock create in `locks/`, unlink of a PM-created dead lock from inside the sandbox); POSIX real-process liveness (Windows host only); the 0.169.0 schema re-read.

## Handoff labels

- **Current status:** review done; P2 and the four P3s of review 1 fixed; two new P3s (F1, F2), one pre-existing P3 noted.
- **What was already done:** delta read, 4 probes, 390 delta tests, 3 mutants, N205 re-read at 0.171.0.
- **What the next agent must do:** PM decides whether F1/F2 are fixed now or logged; the live Codex slot check stays with the PM.
- **What must not be repeated:** probes A-D, mutants m1-m3, the ACL comparison of check 4.

Verdict: PASS
