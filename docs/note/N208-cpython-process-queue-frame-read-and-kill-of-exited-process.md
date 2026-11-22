# N208: CPython process queue: an unbounded frame read behind `get_nowait`; the kill of an exited process

- **Date:** 2026-11-22 (T-030PP fix round after review 1, findings R2 and R4).
- **Source:** the installed CPython 3.12.10 standard library (`Lib/multiprocessing/`, read raw on the dev machine, win32). Every claim cites file and line.
- **Class:** source-verified, except where a row says `unmeasured`.
- **Used by:** `src/curation/gpu_pass/run.py` (`teardown`: the late-message read), `src/curation/gpu_pass/launch.py` (`end_of_stream`), `src/curation/decode/pool.py` (`_reap_started`).

## `Queue.get_nowait` can wait for the rest of a message

| Claim | Where | Class |
|---|---|---|
| A process queue is one pipe; the creating process keeps both ends (`_reader`, `_writer`) | `queues.py:42` | source-verified |
| `get_nowait()` is `get(False)` | `queues.py:134-135` | source-verified |
| `get(False)` takes the reader lock, polls once, and when the poll says "data" reads one whole message with no bound | `queues.py:108-117` (`_poll()` at `:115`, `_recv_bytes()` at `:117`) | source-verified |
| POSIX: a message is a 4-byte length, then the payload; the read loops on `os.read` until the announced size arrived; end of file inside a message raises `OSError("got end of file during message")`, at its first byte `EOFError` | `connection.py:429-437`, `:390-404` | source-verified |
| POSIX: a payload above 16,384 bytes is sent as two writes (length, then payload); any write can be partial and is continued in a loop | `connection.py:416-421`, `:381-388` | source-verified |
| So a writer killed between or inside those writes leaves a message cut short: the poll answers true, the read blocks for as long as any write end of the pipe is open, and the reading process itself holds one | from the rows above | source-verified (derived); native run `unmeasured` on this machine |
| `Queue.close()` does not close the reading or the writing end of the creating process (it only ends the feeder thread, when one was started by a `put`) | `queues.py:140-145`, `:175-188` | source-verified |
| `Connection.close()` is idempotent | `connection.py:174-180` | source-verified |
| win32: a queue is a message-mode named pipe (`PipeConnection`); the read is one overlapped `ReadFile` waited for without a bound, and a broken pipe is `EOFError` | `connection.py:268-361` (`:310-340`, `:335-337`) | source-verified |
| win32: whether a writer killed part-way can leave a message cut short | no source line found that decides it | `unmeasured`; no measurement planned (the fix does not depend on the platform) |

**Consequence in this repository.** The late-message read of the GPU pass teardown runs on a thread the teardown owns, waited for `max(worker_stop_s, cancel.POLL_S)`. A read still running after the queue was closed and every worker stopped gets its end of file by closing this process's own write end of the result queue (the parent never puts on it, so no feeder thread needs that end); `EOFError` and `OSError` both end the read.

**Planned measurement.** `tests/gpu_pass/test_t030pp.py::test_r4_posix_a_frame_cut_short_in_a_real_process_queue_cannot_hold_the_teardown` writes the 5 bytes `struct.pack("!i", 16385) + b"x"` into a real spawn-context queue and runs the teardown; it is skipped on win32 and runs in CI on `ubuntu-latest`. Until that run, the POSIX behaviour is source-verified only.

## The kill of a process that has exited is a no-op

| Claim | Where | Class |
|---|---|---|
| win32: `terminate` (and `kill`, the same function, `:142`) does nothing once the exit code is stored; a `PermissionError` from `TerminateProcess` is swallowed when the process has exited (it is re-raised only while `GetExitCodeProcess` says `STILL_ACTIVE`); the exit code is stored by `wait` only | `popen_spawn_win32.py:124-142` | source-verified |
| POSIX: the signal is sent only while no exit code is stored; `ProcessLookupError` is ignored; another `OSError` is re-raised only when a 0.1 s wait finds no exit code | `popen_fork.py:46-60` | source-verified |
| win32: an exit code is read through `poll` = `wait(0)`: `WaitForSingleObject(handle, 0)`, then `GetExitCodeProcess`, neither guarded, so an `OSError` of either reaches the caller; a zero wait does not block | `popen_spawn_win32.py:103-122` | source-verified |
| POSIX: `poll` is `os.waitpid(pid, WNOHANG)`; its `OSError` is caught and read as "no exit code yet" | `popen_fork.py:24-34` | source-verified |

**Consequence in this repository.** `DecodePool._reap_started` sends every kill before the first read of an exit code, also to a worker that exited by itself, and reads exit codes only inside each worker's settlement record.
