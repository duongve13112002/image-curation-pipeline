# N137 What a platform accepts as a wait: `Timer`, `Event.wait`, `socket.settimeout`, a process join, `time.sleep` (Python 3.12.10)

- **Source:** probes run in scratch on this machine (T-012c, Step 0, build and fix round 1; scripts removed with the scratch, results quoted below); the installed CPython 3.12.10 `Lib` read raw (`selectors.py`, `subprocess.py`, `multiprocessing/connection.py`, `popen_fork.py`, `popen_spawn_win32.py`, `Lib/test/test_poll.py`, `Lib/test/test_socket.py`: line numbers in the table); `threading.TIMEOUT_MAX` is documented by the standard library as the maximum for the `timeout` of blocking functions. Only `Lib` and headers are installed: **the C sources (`Modules/selectmodule.c`, `Modules/socketmodule.c`, `Python/thread_nt.h`, `Modules/_winapi.c`) were not readable**, so what they do is read from the CPython tests that pin it, or stated as an assumption.
- **Class:** **source-verified** for the Python-level paths (which primitive a call finally reaches); **experiment** for the values (Windows 11, CPython 3.12.10, project `.venv`); **documented** for `TIMEOUT_MAX`. **Not verified:** Linux, Python 3.11, macOS. The code does not rely on a Linux number: the validator asks the platform with the real primitive (`multiprocessing.connection.wait` on a ready pipe; a blocking `recv` on a ready `socketpair`) and `threading.TIMEOUT_MAX`, so the same code gives the right bound on any platform; the one constant (`INT_MAX` ms for sockets) is protocol-bound. The figure for 64-bit Linux in older notes (about 9.2e9 s) is an unverified assumption.
- **Checked:** 2026-11-12
- **Used in:** src/curation/profile/waits.py, src/curation/profile/rules.py (`wait_limits`), src/curation/vlm/settings.py, tests/profile/test_wait_limits.py, tests/vlm/test_vlm_settings.py, contracts/README.md, contracts/vlm-request.md

## Results (Windows 11 experiments)

| Call | Value | Result |
| --- | --- | --- |
| `threading.TIMEOUT_MAX` | - | 4294967.0 |
| `threading.Timer(v).start()` | `TIMEOUT_MAX` | runs |
| `threading.Timer(v).start()` | above `TIMEOUT_MAX` (4295396, 1e10, 1e300, inf) | the timer thread raises `OverflowError` and the exception goes to `threading.excepthook`; nothing reaches the caller and the function never runs, so a request guarded by it has **no deadline** |
| `Event().wait(v)`, `Lock().acquire(timeout=v)` on an unset event / held lock | `TIMEOUT_MAX * 1.001` | `OverflowError: timeout value is too large` |
| `socket.settimeout(v)` (bisection, 200 steps, floats) | largest accepted 2147483.647 | exactly `TIMEOUT_MAX / 2` (the ratio is 0.5000000342): the limit is `INT_MAX` milliseconds; above it `OverflowError` |
| `socket.settimeout(v)` | `2 * TIMEOUT_MAX`, 1e10, 1e12, 1e300, inf | `OverflowError` |
| `settimeout(v)` then blocking `recv` on a ready `socketpair` (bisection) | 2147483.647 and the next float | accepted / `OverflowError`: the same limit; a probe that only calls `settimeout` and one that also blocks agree on Windows |
| `multiprocessing.connection.wait([ready_pipe_end], timeout=v)` | `TIMEOUT_MAX`, its next float, 4295000, 1e10, 1e12, 1e300 | returns the ready end at once, **no error at any value**: the Windows path cannot see a limit on a ready object |
| `time.sleep(v)` | 4299261.97 (above `TIMEOUT_MAX`) | accepted (it slept); 1e10 and 1e12 raise `OverflowError`. `time.sleep` is therefore more permissive than the wait functions on Windows |
| a negative `v` to `settimeout` | -1 | `ValueError` (found by review of `wait_problem(-1.0, socket_factor=1.0)`: `wait_problem` now answers a negative or NaN value with a problem string before any probe) |

## The primitive each wait finally reaches (read in the 3.12.10 `Lib`)

| Wait | POSIX (Linux) | Windows |
| --- | --- | --- |
| `Process.join(t)` (`process.py:142-149`) | `popen_fork.Popen.wait` (`popen_fork.py:36-44`) -> `multiprocessing.connection.wait([sentinel], t)` -> `_WaitSelector = selectors.PollSelector` (`connection.py:1117-1128`) -> `PollSelector.select`: `timeout = math.ceil(timeout * 1e3)` then `self._selector.poll(timeout)` (`selectors.py:412-415`) | `popen_spawn_win32.Popen.wait` (`popen_spawn_win32.py:103-112`): `msecs = max(0, int(timeout * 1000 + 0.5))`, `_winapi.WaitForSingleObject(handle, msecs)` |
| `subprocess.run(capture_output=True, timeout=t)` | `Popen._communicate` -> `_PopenSelector = selectors.PollSelector` (`subprocess.py:242-245`) -> `selector.select(timeout)` (`subprocess.py:2097, 2115`): the same `poll()` | `_communicate` joins two reader threads with `Thread.join(remaining)` (`subprocess.py:1628, 1632`: a lock wait, `TIMEOUT_MAX`) and `_wait` calls `WaitForSingleObject(handle, int(timeout * 1000))` (`subprocess.py:1583-1591`) |
| a blocking socket call after `settimeout(t)` | `poll()` with an int of milliseconds; CPython's own test says a timeout above `INT_MAX` ms "is replaced with INT_MAX in the poll() code path" (gh-126876, `test_socket.py:5068-5071`, present in 3.12.10): before that fix an overflow was possible; whether 3.11 has it is not read (assumption: no) | `settimeout` raises `OverflowError` above `INT_MAX` ms (experiment above) |
| `Lock.acquire`, `Event.wait`, `Thread.join`, `Timer` | `TIMEOUT_MAX` (documented) | `TIMEOUT_MAX` (4294967.0, experiment) |
| `time.sleep(t)` | not readable (C); assumed to take at least `TIMEOUT_MAX` | experiment above |

The POSIX `poll()` limit: `Lib/test/test_poll.py:182` asserts `pollster.poll(INT_MAX + 1)` raises `OverflowError` (and `UINT_MAX + 1` at 183). With the `math.ceil(timeout * 1e3)` conversion, the largest timeout a POSIX process wait takes is therefore `INT_MAX / 1000 = 2147483.647` s; one millisecond more raises `OverflowError` from `PollSelector.select` (source-verified for the Python code, test-verified for the C code; the C text of the error is not quoted). On Windows the `WaitForSingleObject` argument is a DWORD of milliseconds: an argument above `TIMEOUT_MAX` *s* wraps or truncates **silently** (assumption: the clinic converter of `_winapi` was not readable), which a probe on a ready object cannot see; the thread-wait bound `TIMEOUT_MAX` is therefore kept for process keys on every platform, and on POSIX the probe adds the poll limit.

## Consequences in this repository

- `urllib3.Timeout(connect=timeout_s, read=2 * timeout_s)` ends in `socket.settimeout`, so on Windows a VLM `timeout_s` above 1073741.8 s would fail at the first request with an `OverflowError` that `Transport` reports as `unexpected`, long before the `TIMEOUT_MAX` bound of the other waits. A bound on `TIMEOUT_MAX` alone would have been a bound checked on part of its inputs.
- The same is true of the three keys that reach a process wait (`runtime.vram_check.query_timeout_s`, `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s`): on Linux a value above 2147483.647 s passes a `TIMEOUT_MAX` check and raises `OverflowError` inside `join` or `subprocess.run` (review finding F1).
- `curation.profile.waits.wait_problem(seconds, socket_factor=..., process=...)`: a negative or NaN value is refused first; then `seconds <= TIMEOUT_MAX`; with `process` the platform is asked by `multiprocessing.connection.wait` on a pipe that already holds a message (nothing waits, nothing is spawned); with a socket factor the value `seconds * factor` is held to `INT_MAX` ms (protocol-bound, because a clamping CPython hides the limit from a probe) and the platform is asked with a blocking `recv` on a ready `socketpair` (loopback, no network). `retry_wait_problem` checks the longest wait of a doubling chain with `math.ldexp`.
- The tests find the boundary with the platform's own calls (bisection of the same primitives, `TIMEOUT_MAX`), never a typed-in number, and run each primitive at the largest accepted value; labelled doubles emulate the POSIX `poll()` limit and a clamping CPython so those paths run on Windows too. A Linux run of the suite (CI) remains the only check of the real Linux values (`not_run` here).
