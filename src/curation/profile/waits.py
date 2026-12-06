"""The one validator for every duration of the profile that a platform call has to wait for (T-012c, N137).

A bound taken from one primitive's limit and applied to waits that reach another is the defect this module closes. Each
time-valued key of the profile is listed in `WAIT_KEYS` with where its value goes and the primitive it finally reaches;
every key whose value reaches a platform wait is checked by `wait_problem` (or `retry_wait_problem`), at profile load
(rule `wait_limits`, `rules.py`) and again by the VLM loader for its own keys. The primitives, read in the installed
CPython 3.12.10 `Lib` (N137):

- **`lock`.** `threading.TIMEOUT_MAX` is the platform's bound for `Lock.acquire`, `Event.wait`, `Thread.join` and
  `threading.Timer` (an overflow raises `OverflowError`; inside a `Timer` the error stays in the timer thread and the
  deadline never fires).
- **`sleep`.** `time.sleep` is **not** held by `TIMEOUT_MAX` on POSIX: `pysleep` computes `deadline = monotonic +
  timeout` as a plain int64 of nanoseconds and sleeps to that absolute time with `clock_nanosleep` (`Modules/
  timemodule.c`, CPython 3.11.18 and 3.12.16 at `v3.11.18:2136` and `v3.12.16:2216`), so a timeout near `INT64_MAX` ns
  wraps and the call raises `OSError(EINVAL)` at once (found by CI, run 43133342297: `TIMEOUT_MAX` is 9.22e9 s there).
  The limit is `INT64_MAX - monotonic_now`, which shrinks as the uptime grows; `sleep_limit_s` reads the same clock and
  holds a value to half of the room left (a chain's earlier, shorter sleeps run first), so it is still startable when
  its turn comes. On Windows the clock is small and `TIMEOUT_MAX` binds.
- **`process`.** A process join and a captured `subprocess` wait are not thread waits. On POSIX both end in
  `selectors.PollSelector.select`, which gives `poll()` `math.ceil(timeout * 1e3)` as a C int (an overflow raises
  `OverflowError`: `Lib/test/test_poll.py`); on Windows a join reaches `WaitForSingleObject` with a DWORD of
  milliseconds that wraps silently above `TIMEOUT_MAX`. The key is therefore `TIMEOUT_MAX`-bounded and the platform is
  asked: `multiprocessing.connection.wait` on a pipe that already holds a message, so nothing waits and nothing is
  spawned.
- **`socket`.** A blocking socket call also waits through an int of milliseconds (`poll()` on POSIX; Windows
  `settimeout` raises `OverflowError` above `INT_MAX` ms). CPython clamps it only from gh-126876 on (3.12.x; its own
  `test_socket.testLargeTimeout`), so `INT_MAX` ms (`POLL_MAX_S`) is a protocol-bound limit on every platform, and
  the platform is asked as well: a blocking `recv` on a ready `socketpair` after `settimeout`.

The platform's answer for a value is kept for the process (`_ANSWERS`, only a definite answer): a probe opens a real
socket pair or pipe, and on Windows a socket pair is a loopback TCP connection that leaves a port in TIME_WAIT, so one
per profile load exhausted the ephemeral ports of a CI job (T-012c round 3). `sleep_limit_s` is never kept.

`retry_wait_problem` checks the longest wait of a doubling retry chain, `backoff_s * 2 ** (retries - 1)`. Keys that
reach no wait are listed too, each with the reason, so the list is complete: a new time-valued key has to be added to
the table (a test compares the table with the schema)."""

from __future__ import annotations

import math
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic_ns

TIMEOUT_MAX: float = (
    threading.TIMEOUT_MAX
)  # the platform's bound of a wait, in seconds (documented by `threading`)
INT_MAX_MS = 2**31 - 1  # protocol-bound: `poll(2)` and the Windows socket timeout take an int of milliseconds
POLL_MAX_S: float = INT_MAX_MS / 1000  # the same limit in seconds (2147483.647, exactly what Windows accepts)
INT64_MAX_NS = (
    2**63 - 1
)  # protocol-bound: CPython's `_PyTime_t` (`pytime.h`), the clock and the sleep deadline


def sleep_limit_s() -> float:
    """The longest `time.sleep` this platform can start now, in seconds (see the module docstring, `sleep`).

    `pysleep` adds the monotonic clock to the timeout in an int64 of nanoseconds, so the room is `INT64_MAX_NS` minus the
    clock, read with the function `time.sleep` itself reads. The clock keeps running: a sleep that starts later (after
    the shorter sleeps of its chain, which total less than it) needs room for them too, hence half of what is left
    (safety-bound, derived above). The limit only falls with time, so a value refused now is refused later. Windows
    reads a small clock here and `TIMEOUT_MAX` binds; so it does on any platform with a smaller room than that."""
    room_s = max(0.0, (INT64_MAX_NS - monotonic_ns()) / 1e9)
    return min(TIMEOUT_MAX, room_s / 2)


def wait_problem(
    seconds: float, *, socket_factor: float = 0.0, process: bool = False, sleep: bool = False
) -> str | None:
    """Why a wait of `seconds` cannot be made on this platform, or `None` when it can. Never raises for a number.

    `socket_factor` above 0 means that `seconds * socket_factor` also goes to a blocking socket call (a connect or
    read timeout, or a backstop that is a multiple of the key); `process` means that `seconds` also goes to a process
    join or a subprocess wait. In both cases the platform decides, by running the real primitive on a ready object.
    `sleep` means that `seconds` goes to `time.sleep`: it is held to `sleep_limit_s()`, never above `TIMEOUT_MAX`."""
    if not seconds >= 0:  # negative or NaN: not a duration, and no primitive may be asked about it
        return f"{seconds:g} s is not a wait (a duration is zero or more seconds)"
    if not seconds <= TIMEOUT_MAX:
        return f"{seconds:g} s is more than a wait can take (limit {TIMEOUT_MAX:g} s on this platform)"
    if sleep:
        limit = sleep_limit_s()
        if seconds > limit:
            return f"{seconds:g} s is more than a sleep can start on this platform (limit {limit:g} s now)"
    if process:
        problem = _process_probe(seconds)
        if problem is not None:
            return problem
    if socket_factor > 0:
        return _socket_probe(seconds * socket_factor)
    return None


# What the platform answered, per value (T-012c round 3). A platform's socket and process wait limits cannot change while
# the process runs, so a value is asked once; asking again opens a real resource each time (on Windows `socketpair` is a
# loopback TCP connection that leaves a port in TIME_WAIT: thousands of profile loads in a test run exhausted the
# ephemeral range). Only a definite answer is kept (accepted, or refused with `OverflowError`); a failure to ask (no
# resource could be made, an `OSError`) is transient and is asked again. `sleep_limit_s` is never kept: it falls with the
# clock. The cache is bounded by the number of distinct values a process validates, which a profile fixes (about 30).
_ANSWERS: dict[tuple[str, float], str | None] = {}


def clear_probe_cache() -> None:
    """Forget every kept answer (for a test that replaces the primitive a probe calls; no production caller)."""
    _ANSWERS.clear()


def _answered(kind: str, value: float, probe: Callable[[float], tuple[str | None, bool]]) -> str | None:
    """The kept answer for (`kind`, `value`), or ask `probe` (answer, definite) and keep a definite answer."""
    key = (kind, value)
    if key in _ANSWERS:
        return _ANSWERS[key]
    answer, definite = probe(value)
    if definite:
        _ANSWERS[key] = answer
    return answer


def _process_probe(seconds: float) -> str | None:
    """Whether a process join accepts `seconds`: the answer of the platform, asked once per value (`_ANSWERS`)."""
    return _answered("process", seconds, _ask_process)


def _ask_process(seconds: float) -> tuple[str | None, bool]:
    """Run the wait a process join uses on a pipe that is already readable: it returns at once or raises."""
    from multiprocessing import Pipe
    from multiprocessing.connection import wait

    try:
        reader, writer = Pipe(duplex=False)
    except OSError as exc:  # no pipe could be made to ask: the value cannot be vouched for
        return f"cannot be checked against the process wait limit ({type(exc).__name__}: {exc})", False
    try:
        writer.send(1)
        wait([reader], timeout=seconds)
    except OverflowError:  # `poll()` takes an int of milliseconds
        return f"{seconds:g} s is more than a process join or subprocess wait can take on this platform", True
    except OSError as exc:
        return f"cannot be checked against the process wait limit ({type(exc).__name__}: {exc})", False
    finally:
        reader.close()
        writer.close()
    return None, True


def _socket_probe(value: float) -> str | None:
    """`value` seconds as a socket timeout: the protocol limit, then the platform's answer, asked once per value."""
    if value > POLL_MAX_S:  # a pure comparison: nothing is opened, nothing is kept
        return (
            f"{value:g} s is more than a socket timeout can take (limit {POLL_MAX_S:g} s: poll() takes an int of "
            "milliseconds)"
        )
    return _answered("socket", value, _ask_socket)


def _ask_socket(value: float) -> tuple[str | None, bool]:
    """A blocking `recv` on ready data after `settimeout(value)` (no network): (answer, whether it is definite)."""
    try:
        first, second = socket.socketpair()
    except OSError as exc:  # no socket could be made to ask: the value cannot be vouched for
        return f"cannot be checked against the socket timeout limit ({type(exc).__name__}: {exc})", False
    with first, second:
        try:
            second.send(b"x")
            first.settimeout(value)
            first.recv(1)  # ready: returns at once, but goes through the same timed wait as any blocking call
        except OverflowError:
            return f"{value:g} s is more than a socket timeout can take on this platform", True
        except OSError as exc:
            return f"cannot be checked against the socket timeout limit ({type(exc).__name__}: {exc})", False
    return None, True


def retry_wait_problem(backoff_s: float, retries: int) -> str | None:
    """Why the longest wait of a chain that doubles from `backoff_s` cannot be made, or `None`. Retry `n` (from 1)
    waits `backoff_s * 2 ** (n - 1)`; `ldexp` is exact and never builds the huge integer `2 ** n`."""
    if retries < 1 or backoff_s == 0:
        return None  # nothing is retried, or the base is zero: nothing is waited, however often it doubles
    try:
        longest = math.ldexp(backoff_s, retries - 1)
    except OverflowError:  # a huge integer `retries`, or a result no float holds
        longest = math.inf
    problem = wait_problem(longest, sleep=True)  # every chain of the profile sleeps between its tries
    if problem is None:
        return None
    return f"backoff_s {backoff_s:g} with {retries} retries waits {longest:g} s at the last one: {problem}"


@dataclass(frozen=True, slots=True)
class WaitKey:
    """One time-valued key. `check` is `wait`, `process`, `socket`, `chain`, `loader` or `none`; `primitive` is what
    the value finally reaches (`sleep`, `lock`, `process`, `socket`; empty for `none`)."""

    path: str  # dotted; `<n>` stands for each name of the map before it (`vlm.backends`, `review.agents.providers`)
    check: str
    goes_to: str  # where the value goes (file and call), or why it reaches no wait
    factor: float = 1.0  # `socket`: the multiple of the key that reaches the blocking socket call
    retries: str = ""  # `chain`: the key of the retry count
    primitive: str = ""


def local_interval(value: object, path: str, error: type[Exception] = ValueError) -> float:
    """Validate a project-local notification interval without opening a pipe or process."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= TIMEOUT_MAX:
        raise error(f"{path} must be a positive finite wait of at most {TIMEOUT_MAX:g} seconds")
    return float(value)


WAIT_KEYS: tuple[WaitKey, ...] = (
    WaitKey("decision.run.timeout_s", "wait", "S8 decision and replay pools", primitive="lock"),
    WaitKey("fit.timeout_s", "wait", "fit experiment and router fold pools", primitive="lock"),
    WaitKey("review.run.timeout_s", "wait", "review export thumbnail readers", primitive="lock"),
    WaitKey(
        "ground_truth.voc_import.timeout_s",
        "process",
        "VOC import supervised child deadline",
        primitive="process",
    ),
    WaitKey(
        "runtime.teardown_timeout_s",
        "wait",
        "local stop or close notification; owner joins, executor settles and heartbeat joins"
        " (`teardown.await_settled`), the hard-entry sweep (`cli/main.py` `_hard_end`)",
        primitive="lock",
    ),
    WaitKey(
        "apply.teardown_timeout_s",
        "wait",
        "apply script stop: running chunks settle from the first stop or a failed chunk (`teardown.await_settled` in"
        " apply/drive.py), then the process ends itself (T-APPLYSTOP)",
        primitive="lock",
    ),
    WaitKey(
        "apply.spool_unlink_timeout_s", "none", "spool unlink deadline; each sleep is capped in apply/plan.py"
    ),
    WaitKey(
        "storage.map_timeout_s",
        "wait",
        "local ordered map, prefetch and read-ahead notification, per unit (decision 468): one item or load from its"
        " start (fixed), one source step from its call, or queued work from its admission, renewed by a same-pool"
        " worker start or end only while still live (an expired queue is latched); never the whole map",
        primitive="lock",
    ),
    # ---- a sleep (`wait_problem(sleep=True)`, `sleep_limit_s`) or an event wait (`TIMEOUT_MAX`) --------------------
    WaitKey(
        "runtime.vram_check.poll_s",
        "wait",
        "`time.sleep` between two looks at a busy GPU (gpu_pass/devices.py)",
        primitive="sleep",
    ),
    WaitKey(
        "storage.scratch.claim_stale_s",
        "wait",
        "heartbeat `Event.wait(claim_stale_s / 3)` (storage/scratch.py); also compared with a file age",
        primitive="lock",
    ),
    WaitKey(
        "storage.scratch.claim_poll_s",
        "wait",
        "`sleep` of a claim waiter (storage/scratch.py)",
        primitive="sleep",
    ),
    WaitKey(
        "model_store.download.claim.stale_s",
        "wait",
        "heartbeat `Event.wait(stale_s / 4)` (gpu_pass/fetch.py); also compared with a file age",
        primitive="lock",
    ),
    WaitKey(
        "model_store.download.claim.poll_s",
        "wait",
        "`sleep` of a claim waiter (gpu_pass/fetch.py)",
        primitive="sleep",
    ),
    # ---- a process join or a captured subprocess wait: `wait_problem(process=True)` --------------------------------
    WaitKey(
        "runtime.vram_check.query_timeout_s",
        "process",
        "`subprocess.run(capture_output=True, timeout=)` of one nvidia-smi call (gpu_pass/devices.py:66): POSIX "
        "`PollSelector.select`, Windows `Thread.join` and `WaitForSingleObject`",
        primitive="process",
    ),
    WaitKey(
        "gpu_pass.worker_stop_s",
        "process",
        "`Process.join(<= key)` at teardown, three joins (`deadline - now`, then the key twice: POSIX "
        "`connection.wait` on the sentinel, Windows `WaitForSingleObject`; gpu_pass/run.py)",
        primitive="process",
    ),
    WaitKey(
        "concepts.run.worker_stop_s",
        "process",
        "the same teardown as gpu_pass.worker_stop_s (concepts/run.py)",
        primitive="process",
    ),
    WaitKey(
        "gpu_pass.worker_start_timeout_s",
        "process",
        "worker admission to adoption (`WorkerLane.start`, gpu_pass/custody.py) and the sampler spawn"
        " (`ExternalCommand.wait_started`); T-GPUSTART",
        primitive="process",
    ),
    WaitKey(
        "gpu_pass.worker_exit_timeout_s",
        "process",
        "kill or exit to reaped, result relay drained and queue released (`_finish_stage`, gpu_pass/run.py), then"
        " the VRAM return check (S2 and S4 `dedup/vram.py`); T-GPUSTART",
        primitive="process",
    ),
    WaitKey(
        "concepts.run.worker_start_timeout_s",
        "process",
        "the same start as gpu_pass.worker_start_timeout_s (concepts/schedule.py)",
        primitive="process",
    ),
    WaitKey(
        "concepts.run.worker_exit_timeout_s",
        "process",
        "the same exit and VRAM return as gpu_pass.worker_exit_timeout_s (concepts/schedule.py)",
        primitive="process",
    ),
    WaitKey(
        "review.agents.providers.<n>.timeout_s",
        "process",
        "`Popen.wait(timeout=)` of one agent CLI job (review/process.py)",
        primitive="process",
    ),
    WaitKey(
        "review.agents.kill_wait_s",
        "process",
        "`Popen.wait(timeout=)` after a stopped job's process tree was killed (review/process.py)",
        primitive="process",
    ),
    # ---- a socket timeout: `wait_problem` and the blocking-call probe ------------------------------------------------
    WaitKey(
        "storage.object.timeouts.connect_s",
        "socket",
        "botocore `Config(connect_timeout=)`, then urllib3 `Timeout`, then `socket.settimeout` (storage/object_store.py)",
        primitive="socket",
    ),
    WaitKey(
        "storage.object.timeouts.read_s",
        "socket",
        "botocore `Config(read_timeout=)`, then `socket.settimeout` (storage/object_store.py)",
        primitive="socket",
    ),
    WaitKey(
        "model_store.download.timeouts.connect_s",
        "socket",
        "`http.client` connection timeout, `socket.settimeout` (gpu_pass/fetch.py)",
        primitive="socket",
    ),
    WaitKey(
        "model_store.download.timeouts.read_s",
        "socket",
        "`conn.sock.settimeout` (gpu_pass/fetch.py)",
        primitive="socket",
    ),
    WaitKey(
        "vlm.backends.<n>.timeout_s",
        "socket",
        "`threading.Timer(timeout_s)` (a lock wait), urllib3 `Timeout(connect=timeout_s, read=2 * timeout_s)`: the "
        "read backstop `READ_BACKSTOP_FACTOR` is the factor (vlm/transport.py)",
        factor=2.0,
        primitive="socket",
    ),
    # ---- a chain of doubling waits: `retry_wait_problem` -----------------------------------------------------------
    WaitKey(
        "storage.object.request_retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** attempt)` (storage/pool.py)",
        retries="storage.object.request_retries.max",
        primitive="sleep",
    ),
    WaitKey(
        "storage.posix.replace_retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** attempt)` (storage/pool.py)",
        retries="storage.posix.replace_retries.max",
        primitive="sleep",
    ),
    WaitKey(
        "model_store.download.retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** (attempt - 1))` (gpu_pass/fetch.py)",
        retries="model_store.download.retries.max",
        primitive="sleep",
    ),
    # ---- checked by the VLM loader with `wait_problem` (its waits also depend on shape, jitter and Retry-After) -----
    WaitKey(
        "vlm.backends.<n>.retries.backoff_s",
        "loader",
        "`_check_longest_wait` with `retries.max`, `backoff_shape`, `max_retry_after_s` (vlm/settings.py)",
        primitive="sleep",
    ),
    WaitKey(
        "vlm.backends.<n>.retries.max_retry_after_s",
        "loader",
        "`_check_longest_wait` (vlm/settings.py)",
        primitive="sleep",
    ),
    WaitKey(
        "vlm.backends.<n>.admission.pause_s",
        "loader",
        "`_check_settle_wait`: `pause_s * (max_tries + 1)` (vlm/settings.py)",
        primitive="sleep",
    ),
    # ---- reach no wait --------------------------------------------------------------------------------------------
    WaitKey(
        "runtime.vram_check.wait_timeout_s",
        "none",
        "added to `clock()` and compared with it; every wait of that loop is `poll_s` (gpu_pass/devices.py)",
    ),
    WaitKey("gpu_pass.shard_timeout_s", "none", "compared with `clock() - since` (gpu_pass/run.py)"),
    WaitKey(
        "gpu_pass.profiling.sample_s",
        "none",
        "the `-lms` milliseconds of the `nvidia-smi` sampler's own loop; this process only reads its output (timing.py)",
    ),
    WaitKey(
        "concepts.run.shard_timeout_s", "none", "compared with `clock() - since` (gpu_pass/run.py drive)"
    ),
    WaitKey("storage.write.orphan_min_age_s", "none", "compared with a file's age (storage/shards.py)"),
    WaitKey(
        "storage.claim_lease_s",
        "none",
        "compared with `time.time()` minus a writer claim's recorded creation time (storage/authority.py)",
    ),
    WaitKey(
        "integrity.decode_time_limit_s",
        "none",
        "added to `clock()` and compared; the wait itself is cut to 0.5 s (decode/pool.py)",
    ),
    WaitKey(
        "integrity.worker_start_timeout_s",
        "none",
        "added to `clock()` and compared; the wait itself is cut to 0.5 s (decode/pool.py)",
    ),
    WaitKey(
        "model_store.download.claim.wait_timeout_s",
        "none",
        "added to `started` and compared; every wait of that loop is `claim.poll_s` (gpu_pass/fetch.py)",
    ),
)
