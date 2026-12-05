# T-CIWAIT: CI-only failure of `test_timeout_stops_the_whole_process_tree` (ubuntu, Python 3.12)

Lane: small-fix. R-IDs: R-040; decisions 77, 702. Configuration impact: none (test-only; no runtime or profile value).

## Root cause (source-verified)

- CI run 47566721245: `assert not cw.pid_alive(child)` (`test_cli_worker_codex.py`) saw PID 3624 right after `run_turn` returned rc 1.
- `cw.pid_alive` (`cli_worker.py:521`) on POSIX is `os.kill(pid, 0)`: it reports a zombie (killed, not yet reaped) as existing.
- `child.pid` is **not** the direct child. `tests/fake_codex.py:136-138` (mode `hang`) spawns a sleeper with `subprocess.Popen` and records *its* PID, so it is a grandchild of `run_turn`. `run_turn` starts the fake codex with `start_new_session` (`cli_worker.py:1457`) and on timeout calls `stop_worker` -> `kill_tree` -> `os.killpg(pid, SIGKILL)` (`:751-766`), which returns at once.
- The grandchild is killed asynchronously, its parent dies with it, and it is reparented to init (or a container PID 1), which reaps it later. Until then it is a zombie. Production kills the whole group and nothing keeps running; only the test's instant check races with delivery and reaping. No production lifecycle change is needed, so this stays small-fix.

## Change (tests only)

- `tests/aw_helpers.py`: `is_zombie(pid)` (Linux `/proc/<pid>/stat` state `Z`, parsed after the last `)`), `wait_until_gone(pid, alive, deadline)` polling every 0.05 s up to `PROCESS_EXIT_DEADLINE_SECONDS = 10.0` (test-only constant); it passes when the PID is absent or a zombie.
- `test_timeout_stops_the_whole_process_tree` uses `wait_until_gone`; the assertion is not skipped on any platform. On Windows `is_zombie` is always False, so the wait ends only when `pid_alive` is False.
- New `test_zombie_aware_wait_accepts_an_unreaped_child_and_rejects_a_running_one` (POSIX-only, skipped on Windows: no zombies or `/proc`): a real child is first running (wait times out, False), then killed and left unreaped (wait True, `is_zombie` True, `pid_alive` still True), then reaped (neither).

## Evidence and checks

- Test file via `test_slot.py`, `-n 2`: 349 passed, 2 skipped (one is the new POSIX-only test).
- The changed test (plus the new test) 20 runs in a row on Windows: 20/20 passed.
- `ruff check` and `ruff format --check`: clean. mypy win32 and linux on the two changed files: no error on changed lines; 9 (win32) and 10 (linux) errors are pre-existing in untouched lines (e.g. `no-any-return`, `CreateJunction` attr on linux).
- `not_run`: Linux execution (CI covers it); the zombie unit test is therefore skipped here.
- Cost line: about 15 tool calls, no paid calls, CPU only.

## Four labels

- **Current status:** fix in the worktree, uncommitted; awaiting PM commit and a CI run on ubuntu.
- **What was already done:** root cause confirmed by reading; helper, test change and zombie unit test written; checks above.
- **What the next agent must do:** commit, push, confirm the ubuntu 3.12 CI run passes (the zombie unit test runs there for the first time).
- **What must not be repeated:** do not weaken the assertion or skip POSIX; do not change `kill_tree` (it already kills the whole group).
