"""The one validator for every duration of the profile that a platform call has to wait for (T-012c, N137).

A bound checked on part of its inputs is the defect this module closes: each time-valued key of the profile is listed
in `WAIT_KEYS` with where its value goes, and every key whose value reaches a platform wait is checked by the same two
functions, at profile load (rule `wait_limits`, `rules.py`) and again by the VLM loader for its own keys.

- `wait_problem`: a duration a wait can take. `threading.TIMEOUT_MAX` is the platform's bound for `Event.wait`,
  `Lock.acquire`, `Thread.join` and `threading.Timer` (an overflow raises `OverflowError`; inside a `Timer` the error
  stays in the timer thread and the deadline never fires). The same bound is applied to `time.sleep` and to a process
  join: one limit that every wait respects (on Windows `time.sleep` and `Process.join` accept more, read in N137, so
  this is never looser than a platform wait). A socket timeout has its own limit that no constant names (Windows:
  `INT_MAX` ms, half of `TIMEOUT_MAX`), so a key that reaches one is probed by asking the platform:
  `socket.settimeout` on an unconnected socket, no network.
- `retry_wait_problem`: the longest wait of a doubling retry chain, `backoff_s * 2 ** (retries - 1)`.

Keys that reach no wait are listed too, each with the reason, so the list is complete: a new time-valued key has to
be added to the table (a test compares the table with the schema)."""

from __future__ import annotations

import math
import socket
import threading
from dataclasses import dataclass

TIMEOUT_MAX: float = (
    threading.TIMEOUT_MAX
)  # the platform's bound of a wait, in seconds (documented by `threading`)


def wait_problem(seconds: float, *, socket_factor: float = 0.0) -> str | None:
    """Why a wait of `seconds` cannot be made on this platform, or `None` when it can.

    `socket_factor` above 0 means that `seconds * socket_factor` also goes to `socket.settimeout` (a connect or read
    timeout, or a backstop that is a multiple of the key); the platform decides by accepting or refusing it."""
    if not seconds <= TIMEOUT_MAX:  # also false for NaN
        return f"{seconds:g} s is more than a wait can take (limit {TIMEOUT_MAX:g} s on this platform)"
    if socket_factor > 0:
        value = seconds * socket_factor
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.settimeout(value)  # unconnected: asks the platform, sends nothing
        except OverflowError:
            return f"{value:g} s is more than a socket timeout can take on this platform"
        except OSError as exc:  # no socket could be made to ask: the value cannot be vouched for
            return f"cannot be checked against the socket timeout limit ({type(exc).__name__}: {exc})"
    return None


def retry_wait_problem(backoff_s: float, retries: int) -> str | None:
    """Why the longest wait of a chain that doubles from `backoff_s` cannot be made, or `None`. Retry `n` (from 1)
    waits `backoff_s * 2 ** (n - 1)`; `ldexp` is exact and never builds the huge integer `2 ** n`."""
    if retries < 1 or backoff_s == 0:
        return None  # nothing is retried, or the base is zero: nothing is waited, however often it doubles
    try:
        longest = math.ldexp(backoff_s, retries - 1)
    except OverflowError:  # a huge integer `retries`, or a result no float holds
        longest = math.inf
    problem = wait_problem(longest)
    if problem is None:
        return None
    return f"backoff_s {backoff_s:g} with {retries} retries waits {longest:g} s at the last one: {problem}"


@dataclass(frozen=True, slots=True)
class WaitKey:
    """One time-valued key. `check` is `wait`, `socket`, `chain`, `loader` or `none`."""

    path: str  # dotted; `<n>` stands for each backend name of `vlm.backends`
    check: str
    goes_to: str  # where the value goes (file and call), or why it reaches no wait
    factor: float = 1.0  # `socket`: the multiple of the key that reaches `socket.settimeout`
    retries: str = ""  # `chain`: the key of the retry count


WAIT_KEYS: tuple[WaitKey, ...] = (
    # ---- a sleep, an event wait or a join: `wait_problem` ----------------------------------------------------------
    WaitKey(
        "runtime.vram_check.poll_s",
        "wait",
        "`time.sleep` between two looks at a busy GPU (gpu_pass/devices.py)",
    ),
    WaitKey(
        "runtime.vram_check.query_timeout_s",
        "wait",
        "`subprocess.run(timeout=)` of one nvidia-smi call: a process wait (gpu_pass/devices.py)",
    ),
    WaitKey(
        "storage.scratch.claim_stale_s",
        "wait",
        "heartbeat `Event.wait(claim_stale_s / 3)` (storage/scratch.py); also compared with a file age",
    ),
    WaitKey("storage.scratch.claim_poll_s", "wait", "`sleep` of a claim waiter (storage/scratch.py)"),
    WaitKey(
        "model_store.download.claim.stale_s",
        "wait",
        "heartbeat `Event.wait(stale_s / 4)` (gpu_pass/fetch.py); also compared with a file age",
    ),
    WaitKey("model_store.download.claim.poll_s", "wait", "`sleep` of a claim waiter (gpu_pass/fetch.py)"),
    WaitKey(
        "gpu_pass.worker_stop_s",
        "wait",
        "`Process.join(deadline - now)` at teardown, never longer than the key (gpu_pass/run.py)",
    ),
    WaitKey(
        "concepts.run.worker_stop_s", "wait", "the same teardown as gpu_pass.worker_stop_s (concepts/run.py)"
    ),
    # ---- a socket timeout: `wait_problem` and the platform's own socket limit --------------------------------------
    WaitKey(
        "storage.object.timeouts.connect_s",
        "socket",
        "botocore `Config(connect_timeout=)`, then urllib3 `Timeout`, then `socket.settimeout` (storage/object_store.py)",
    ),
    WaitKey(
        "storage.object.timeouts.read_s",
        "socket",
        "botocore `Config(read_timeout=)`, then `socket.settimeout` (storage/object_store.py)",
    ),
    WaitKey(
        "model_store.download.timeouts.connect_s",
        "socket",
        "`http.client` connection timeout, `socket.settimeout` (gpu_pass/fetch.py)",
    ),
    WaitKey("model_store.download.timeouts.read_s", "socket", "`conn.sock.settimeout` (gpu_pass/fetch.py)"),
    WaitKey(
        "vlm.backends.<n>.timeout_s",
        "socket",
        "`threading.Timer(timeout_s)`, urllib3 `Timeout(connect=timeout_s, read=2 * timeout_s)`: the read backstop "
        "`READ_BACKSTOP_FACTOR` is the factor (vlm/transport.py)",
        factor=2.0,
    ),
    # ---- a chain of doubling waits: `retry_wait_problem` -----------------------------------------------------------
    WaitKey(
        "storage.object.request_retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** attempt)` (storage/pool.py)",
        retries="storage.object.request_retries.max",
    ),
    WaitKey(
        "storage.posix.replace_retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** attempt)` (storage/pool.py)",
        retries="storage.posix.replace_retries.max",
    ),
    WaitKey(
        "model_store.download.retries.backoff_s",
        "chain",
        "`sleep(backoff_s * 2 ** (attempt - 1))` (gpu_pass/fetch.py)",
        retries="model_store.download.retries.max",
    ),
    # ---- checked by the VLM loader with `wait_problem` (its waits also depend on shape, jitter and Retry-After) -----
    WaitKey(
        "vlm.backends.<n>.retries.backoff_s",
        "loader",
        "`_check_longest_wait` with `retries.max`, `backoff_shape`, `max_retry_after_s` (vlm/settings.py)",
    ),
    WaitKey(
        "vlm.backends.<n>.retries.max_retry_after_s", "loader", "`_check_longest_wait` (vlm/settings.py)"
    ),
    WaitKey(
        "vlm.backends.<n>.admission.pause_s",
        "loader",
        "`_check_settle_wait`: `pause_s * (max_tries + 1)` (vlm/settings.py)",
    ),
    # ---- reach no wait --------------------------------------------------------------------------------------------
    WaitKey(
        "runtime.vram_check.wait_timeout_s",
        "none",
        "added to `clock()` and compared with it; every wait of that loop is `poll_s` (gpu_pass/devices.py)",
    ),
    WaitKey("gpu_pass.shard_timeout_s", "none", "compared with `clock() - since` (gpu_pass/run.py)"),
    WaitKey(
        "concepts.run.shard_timeout_s", "none", "compared with `clock() - since` (gpu_pass/run.py drive)"
    ),
    WaitKey("storage.write.orphan_min_age_s", "none", "compared with a file's age (storage/shards.py)"),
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
