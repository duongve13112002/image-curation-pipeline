# N137 What a platform accepts as a wait: `Timer`, `Event.wait`, `socket.settimeout`, `time.sleep` (Windows 11, Python 3.12.10)

- **Source:** probes run in scratch on this machine (T-012c, Step 0 and build; scripts removed with the scratch, results quoted below); `threading.TIMEOUT_MAX` is documented by the standard library as the maximum for the `timeout` of blocking functions. No documentation page is quoted.
- **Class:** **experiment** (Windows 11, CPython 3.12.10, project `.venv`). **Not verified:** Linux, Python 3.11, macOS. The code does not rely on a Linux number: the validator asks the platform (`threading.TIMEOUT_MAX` and `socket.settimeout` on an unconnected socket), so the same code gives the right bound on any platform. The figure for 64-bit Linux in older notes (about 9.2e9 s) is an unverified assumption.
- **Checked:** 2026-11-12
- **Used in:** src/curation/profile/waits.py, src/curation/profile/rules.py (`wait_limits`), src/curation/vlm/settings.py, tests/profile/test_wait_limits.py, tests/vlm/test_vlm_settings.py, contracts/README.md, contracts/vlm-request.md

## Results

| Call | Value | Result |
| --- | --- | --- |
| `threading.TIMEOUT_MAX` | - | 4294967.0 |
| `threading.Timer(v).start()` | `TIMEOUT_MAX` | runs |
| `threading.Timer(v).start()` | above `TIMEOUT_MAX` (4295396, 1e10, 1e300, inf) | the timer thread raises `OverflowError` and the exception goes to `threading.excepthook`; nothing reaches the caller and the function never runs, so a request guarded by it has **no deadline** |
| `Event().wait(v)`, `Lock().acquire(timeout=v)` on an unset event / held lock | `TIMEOUT_MAX * 1.001` | `OverflowError: timeout value is too large` |
| `socket.settimeout(v)` (bisection, 200 steps, floats) | largest accepted 2147483.647 | exactly `TIMEOUT_MAX / 2` (the ratio is 0.5000000342): the limit is `INT_MAX` milliseconds; above it `OverflowError` |
| `socket.settimeout(v)` | `2 * TIMEOUT_MAX`, 1e10, 1e12, 1e300, inf | `OverflowError` |
| `time.sleep(v)` | 4299261.97 (above `TIMEOUT_MAX`) | accepted (it slept); 1e10 and 1e12 raise `OverflowError`. `time.sleep` is therefore more permissive than the wait functions on Windows |
| `subprocess.run(timeout=v)`, `Process.join(v)` against a child that ends in 1 s | `TIMEOUT_MAX` and `TIMEOUT_MAX * 1.001` | both returned when the child ended; no `OverflowError` seen. Not conclusive for a long wait (the conversion to milliseconds may wrap instead of raising); `TIMEOUT_MAX` is used as the bound for them because no wait is known to take more |

## Consequences in this repository

- `urllib3.Timeout(connect=timeout_s, read=2 * timeout_s)` ends in `socket.settimeout`, so on Windows a VLM `timeout_s` above 1073741.8 s would fail at the first request with an `OverflowError` that `Transport` reports as `unexpected`, long before the `TIMEOUT_MAX` bound of the other waits. A bound on `TIMEOUT_MAX` alone would have been a bound checked on part of its inputs.
- `curation.profile.waits.wait_problem(seconds, socket_factor=...)` checks `seconds <= TIMEOUT_MAX` and, when a socket timeout `seconds * factor` is involved, asks `socket.settimeout` on an unconnected socket (no network). `retry_wait_problem` checks the longest wait of a doubling chain with `math.ldexp`.
- The tests find the boundary with the platform's own calls (bisection of `settimeout`, `TIMEOUT_MAX`), never a typed-in number.
