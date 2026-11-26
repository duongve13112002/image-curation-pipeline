# N211: Linux parent death signal across `setsid`/`execve`, and a non-reaping exit wait

Class: **documented** for the Linux claims (man pages below, the sources already cited by [N170](N170-process-tree-ownership-job-objects-and-process-groups.md); not re-read in T-REVLINUX, which allowed no network) and **source-verified** for the project mechanism (`src/curation/cancel.py` `_PDEATHSIG_GUARD`, `external_argv`, `Children`). Linux behaviour **not run** on the Windows dev machine; the reproduction `tests/review/test_rvw_hard_exit.py` runs on CI `ubuntu-latest`.

Sources:
- Linux man-pages, `PR_SET_PDEATHSIG(2const)`: <https://man7.org/linux/man-pages/man2/PR_SET_PDEATHSIG.2const.html>.
- Linux man-pages, `waitid(2)`: <https://man7.org/linux/man-pages/man2/waitid.2.html>; `killpg(3)`.
- Python 3.12 `os.waitid`, `os.WNOWAIT`, `os.CLD_EXITED` (POSIX only; absent on the win32 build: `hasattr(os, "waitid")` is False on installed CPython 3.12.10 win32).

Claims used by T-REVLINUX (`src/curation/review/process.py` `_Group`, `_Custody`):
1. The death signal is sent when the **thread** that created the process ends (not the whole parent process); it is cleared in a child of `fork` and kept across `execve` except for set-user-ID, set-group-ID or file-capability executables. Consequence: the guard arms it in a fresh interpreter (no `preexec_fn` in a threaded parent) and `execv`s the agent with the same PID; the review call keeps its starting thread until the child is reaped, so the signal follows the call.
2. `setsid` (from `start_new_session`) does not clear the death signal (assumption from claim 1: the man page lists only `fork` and the credential cases as clearing it). The guard runs after the session is created.
3. The signal reaches the direct child only; descendants of a root killed this way stay (the residual of an abrupt launcher death; a forced exit instead kills the whole group through the registered `_Custody.kill`).
4. `waitid(..., WEXITED | WNOWAIT)` reports an exited child and leaves it waitable, so the PID (and the group id) stays reserved until the runner reaps it after its group sweep; on a reaped child it fails with `ECHILD` (`ChildProcessError`).
