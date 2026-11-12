# N139 CPython `time.sleep` on POSIX sleeps to an absolute deadline `monotonic + timeout` in an int64, so `TIMEOUT_MAX` overflows it

- **Source:** CPython at the tags the CI used (Linux Python 3.11.18 and 3.12.16, read from the run log), fetched raw from `raw.githubusercontent.com/python/cpython/<tag>/` and read: `Modules/timemodule.c` (`time_sleep`, `pysleep`, `get_monotonic`, `time_monotonic_ns`), `Include/cpython/pytime.h` (3.11.18) and `Python/pytime.c` (3.11.18, 3.12.16); the CI log of run 43133342297 (T-012c window 20, `.tmp/ci20/failed.log`, not kept in Git). `man 2 clock_nanosleep` for the error is from memory (documented, not re-read here).
- **Class:** **source-verified** for the arithmetic and the call; **experiment** (CI, Linux 3.11.18 and 3.12.16) for the failure: `time.sleep(<the largest value the rule accepted, threading.TIMEOUT_MAX>)` raised `OSError(22, 'Invalid argument')` at once, six of six sleep keys. **assumption** for the wrap (signed overflow is undefined in C; the observed `EINVAL` is what a wrapped negative `tv_sec` gives). **Not verified:** Linux execution of the fix here (`not_run`), macOS, the thread headers (`PY_TIMEOUT_MAX`) and the lock code, which were not read.
- **Checked:** 2026-11-12
- **Used in:** src/curation/profile/waits.py (`sleep_limit_s`, `wait_problem(sleep=True)`), src/curation/profile/rules.py, src/curation/vlm/settings.py, tests/profile/test_wait_limits.py, tests/vlm/test_vlm_settings.py

## Facts (3.12.16 line numbers; 3.11.18 has the same code at `pysleep` 2118 and `deadline = monotonic + timeout` 2136)

| Item | Result |
| --- | --- |
| The time type | `_PyTime_t` is `int64_t` nanoseconds; `_PyTime_MAX` is `INT64_MAX`, "around +292.3 years" (`pytime.h:59-63`, 3.11.18) |
| What `time.sleep(t)` does on POSIX | `time_sleep` converts `t` to `_PyTime_t` (`timemodule.c:418`) and calls `pysleep` (`:425`); `pysleep` reads `get_monotonic` (`:2213`; the clock of `time.monotonic_ns`, `:1215-1244`), then **`deadline = monotonic + timeout;` (`:2216`), a plain addition**, then `_PyTime_AsTimespec(deadline)` (`:2218`) and `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &timeout_abs, NULL)` (`:2239`); a return other than 0 or `EINTR` is raised as `OSError` (`:2254-2257`). The clamping `_PyTime_Add` exists (`pytime.h:221-222`) and is **not** used here |
| The limit | the call works while `timeout_ns + monotonic_ns <= INT64_MAX`: `TIMEOUT_MAX` on Linux (9.22337e+09 s in the CI log, about `INT64_MAX` ns) leaves no room for any clock, so it fails; the longest sleep is `INT64_MAX - monotonic_now` and **falls with the machine's uptime** |
| Windows | `pysleep` (`:2278-2299`) converts to 100 ns units for a waitable timer; no clock is added; the limit stays `TIMEOUT_MAX` (4294967 s; the Windows 3.12 job passed the same rows) |

## Consequence in this repository

`curation.profile.waits.sleep_limit_s()` is `min(TIMEOUT_MAX, (INT64_MAX_NS - monotonic_ns()) / 1e9 / 2)`: the platform's own clock, and half of the room because the clock keeps running (a doubling chain starts its longest sleep after shorter ones whose total is below it). Every key that ends in `time.sleep` (3 `poll_s` keys, 3 retry chains, 3 VLM loader keys) is checked against it; lock and `Timer` keys keep `TIMEOUT_MAX`. Residual: a run whose uptime grows by more than the half left is not covered (about 146 years from boot, or a value picked at that scale). The tests double the Linux clock and thread limit (labelled) so the Windows run exercises the Linux limit, and one test starts the real `time.sleep` on a daemon thread and requires the validator to refuse whatever the platform refuses at once.
