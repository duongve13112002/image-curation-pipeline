# N206: CPython `subprocess` reader threads, `Thread.start`, executor shutdown and spawn order

Task T-030PP (N-5). Installed CPython 3.12.10 (`tags/v3.12.10:0cc8128`, the interpreter of the project `.venv`), files under its `Lib/`, read raw on 2026-11-22. Line numbers are of that version; re-read them after a Python upgrade.

| Claim | Class | Source |
| --- | --- | --- |
| On win32 `Popen.communicate` starts one daemon thread per pipe (stdout, stderr), each only once per `Popen` (`hasattr(self, "_stdout_buff")`) | source-verified | `subprocess.py:1603-1619` |
| A reader thread runs `buffer.append(fh.read()); fh.close()`: it reads to the end of the stream and closes the pipe itself | source-verified | `subprocess.py:1598-1600` |
| `communicate(timeout=...)` joins each reader for the remaining time and raises `TimeoutExpired` while a reader is alive; "the threads remain reading and the fds left open in case the user calls communicate again" | source-verified | `subprocess.py:1624-1634` |
| The parent closes `stdout` and `stderr` in `_communicate` only after both readers were joined | source-verified | `subprocess.py:1636-1645` |
| Consequence used by `teardown.ProcessEnd`: after a timed-out `communicate` a reader can still be blocked in `fh.read()`, so a close of that pipe by another thread can wait behind it; the close runs on a thread of its own, under a bound, after the exit code is known | source-verified (the two rows above), experiment (`tests/gpu_pass/test_fix7_children.py`) | local |
| The POSIX `_communicate` (`subprocess.py:2062`) uses no reader thread | assumption (its body was not re-read for this note) | - |
| `Thread.start` raises `RuntimeError("threads can only be started once")` on a second call | source-verified | `threading.py:988-989` |
| `Thread.start` lists the thread in `_limbo`, calls `_start_new_thread`, and on an `Exception` from it removes the entry and re-raises: the thread never ran. Only `Exception` is caught there | source-verified | `threading.py:991-998` |
| `Thread.start` then waits without a bound for the new thread to set `_started` (set at the top of `_bootstrap_inner`, before `run`) | source-verified | `threading.py:999`, `threading.py:1064` |
| `Thread.join` on the calling thread raises `RuntimeError("cannot join current thread")` | source-verified | `threading.py:1146` |
| `ThreadPoolExecutor.shutdown` sets `_shutdown`, cancels the queued futures (`cancel_futures`), wakes the workers with `put(None)`, and only then joins `self._threads` in one loop with no error handling: a join that raises skips the later joins | source-verified | `concurrent/futures/thread.py:220-239` |
| win32 spawn: `CreateProcess` runs before the process object is pickled to the child, so a pickling error leaves an OS process no `Process` object names; it gets no bootstrap data and ends by itself (measured: ended after 0.06 s, non-zero exit code) | source-verified, experiment (`tests/gpu_pass/test_t030pp.py`, win32 only) | `multiprocessing/popen_spawn_win32.py:75`, `:94-95` |
| POSIX spawn: the process object is pickled into a buffer before the child is spawned, so a pickling error creates no process | source-verified | `multiprocessing/popen_spawn_posix.py:46-47`, `:58` |
| win32: `multiprocessing` `kill` is the same call as `terminate` | source-verified | `multiprocessing/popen_spawn_win32.py:142` |
