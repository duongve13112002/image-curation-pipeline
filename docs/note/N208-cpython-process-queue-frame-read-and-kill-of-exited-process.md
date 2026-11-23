# N208: CPython process queue: an unbounded frame read behind `get_nowait`; the kill of an exited process

- **Date:** 2026-11-22 (T-030PP fix round after review 1, findings R2 and R4; fix round after re-review 1, RR1-RR4; fix round after re-review 2, RRR1-RRR2).
- **Source:** the installed CPython 3.12.10 standard library (`Lib/multiprocessing/`, read raw on the dev machine, win32). Every claim cites file and line.
- **Class:** source-verified, except where a row says `unmeasured`.
- **Used by** `gpu_pass/channel.py` (`ResultChannel`), `gpu_pass/run.py` (`_finish_stage`), `gpu_pass/launch.py` (`end_of_stream`), `decode/generation.py` (`retire`) and `cancel.py` (`Child`).

## `Queue.get_nowait` can wait for the rest of a message

| Claim | Where | Class |
|---|---|---|
| A process queue is one pipe; the creating process keeps both ends (`_reader`, `_writer`) | `queues.py:42` | source-verified |
| `get_nowait()` is `get(False)` | `queues.py:134-135` | source-verified |
| `get(False)` takes the reader lock, polls once, and when the poll says "data" reads one whole message with no bound | `queues.py:108-117` (`_poll()` at `:115`, `_recv_bytes()` at `:117`) | source-verified |
| POSIX: a message is a 4-byte length, then the payload; the read loops on `os.read` until the announced size arrived; end of file inside a message raises `OSError("got end of file during message")`, at its first byte `EOFError` | `connection.py:429-437`, `:390-404` | source-verified |
| POSIX: a payload above 16,384 bytes is sent as two writes (length, then payload); any write can be partial and is continued in a loop | `connection.py:416-421`, `:381-388` | source-verified |
| So a writer killed between or inside those writes leaves a message cut short: the poll answers true, the read blocks for as long as any write end of the pipe is open, and the reading process itself holds one | from the rows above | source-verified (derived); native run `unmeasured` on this machine |
| A queue this process never put on has no feeder thread (`_thread` is None), and `Queue.close()` then closes neither end: it only sets `_closed` | `queues.py:77`, `:140-145` | source-verified |
| The first `put` of a process starts its feeder thread; `Queue.close()` then hands the feeder a sentinel, and the feeder closes the read end and the write end itself, then ends | `queues.py:92-94`, `:175-212`, `:225-229`, `:257-260` | source-verified; measured on win32 2026-11-22 (`test_rr4_native_the_feeder_of_a_closed_queue_closes_both_ends_itself`: feeder ended, both ends closed) |
| `Connection.close()` is idempotent when called again after it returned; two closes at the same time are not guarded (the handle is read, closed, then cleared) | `connection.py:174-180` | source-verified; a concurrent double close `unmeasured` (avoided: see below) |
| After a close, `get` raises `ValueError` before any read | `queues.py:99-100` | source-verified |
| The decode of a received frame runs after the read, outside the reader lock; its error (`pickle.UnpicklingError`, `ValueError`, any other) leaves `get` as it is | `queues.py:117-122` | source-verified; measured on win32 2026-11-22 (`test_rr2_native_a_whole_frame_that_does_not_decode_is_an_error_of_the_read`: the 1-byte frame `!` gives `UnpicklingError`) |
| The plain `OSError`s (one text argument, no error number) of the read path: `handle is closed` and `connection is write-only` before the read, `got end of file during message` inside a frame; every other `OSError` there comes from the operating system | `connection.py:135-141`, `:208-219`, `:390-404` | source-verified |
| win32: a queue is a message-mode named pipe (`PipeConnection`); the read is one overlapped `ReadFile` waited for without a bound, and a broken pipe is `EOFError` | `connection.py:268-361` (`:310-340`, `:335-337`) | source-verified |
| win32: whether a writer killed part-way can leave a message cut short | no source line found that decides it | `unmeasured`; no measurement planned (the fix does not depend on the platform) |

**Current result channel (T-030PP, decisions 432 and 437).** One registered reader owns the cursor through active delivery, death observation and final drain. It projects complete frames onto a local FIFO. The stage owner consumes each admitted frame once. It records completed shards and worker exit diagnostics even if the next frame remains partial at cutoff. S3 posts parent completion notifications through a local condition, so the parent has no result-queue feeder to wake. A separate release operation owns the writer end. The reader closes its read end after its own receive returns. Both operations share the absolute teardown deadline.

The same native exception may originate in the queue, transport or decoder. During the final drain an ordinary read failure becomes one secondary diagnostic. The reader performs foreign type and text conversion and publishes a detached result. A genuine terminal or release failure participates in teardown ranking. A reader still held at cutoff leaves an explicit unsettled record. The owner can return while the original fault remains held. The Win32 controls for these cases are in `tests/gpu_pass/test_t030pp.py` and `tests/gpu_pass/test_cr1_lifecycle.py`.

**Planned measurements (CI, `ubuntu-latest`; both skipped on win32, never run so far).** `tests/gpu_pass/test_t030pp.py::test_r4_posix_a_frame_cut_short_in_a_real_process_queue_cannot_hold_the_teardown` writes the 5 bytes `struct.pack("!i", 16385) + b"x"` into a real spawn-context queue and runs the teardown. `::test_rr4_posix_a_frame_cut_short_behind_a_parent_feeder_cannot_hold_the_teardown` adds one parent `put` behind those bytes (a compatibility fixture with a parent feeder): the feeder's close of the read end under the blocked read, and of the write end, is the interaction measured. Until those runs, the POSIX behaviour is source-verified only. win32 with a parent feeder and a read blocked inside a frame: `unmeasured` (the feeder closes the read end under a pending overlapped read; whatever it raises is one diagnostic line); no way to write a cut frame on win32 was found.

## The kill of a process that has exited is a no-op

| Claim | Where | Class |
|---|---|---|
| win32: `terminate` (and `kill`, the same function, `:142`) does nothing once the exit code is stored; a `PermissionError` from `TerminateProcess` is swallowed when the process has exited (it is re-raised only while `GetExitCodeProcess` says `STILL_ACTIVE`); the exit code is stored by `wait` only | `popen_spawn_win32.py:124-142` | source-verified |
| POSIX: the signal is sent only while no exit code is stored; `ProcessLookupError` is ignored; another `OSError` is re-raised only when a 0.1 s wait finds no exit code | `popen_fork.py:46-60` | source-verified |
| win32: an exit code is read through `poll` = `wait(0)`: `WaitForSingleObject(handle, 0)`, then `GetExitCodeProcess`, neither guarded, so an `OSError` of either reaches the caller; a zero wait does not block | `popen_spawn_win32.py:103-122` | source-verified |
| POSIX: `poll` is `os.waitpid(pid, WNOHANG)`; its `OSError` is caught and read as "no exit code yet" | `popen_fork.py:24-34` | source-verified |

**Current signal custody.** Each decode generation shares one recorded child and one signal ticket with the command registry. Retirement uses that ticket. Native status observation runs independently of signal delivery. A confirmed exit therefore has a recorded code even when a previously issued signal call remains pending. The Win32 result-channel and signal controls distinguish these two observations. Linux runtime evidence for this change is `not_run` on the Win32 development host.
