"""Every time-valued key of the profile that reaches a platform wait is bounded at load by one shared validator
(`curation.profile.waits`, rule `wait_limits`; T-012c, N137).

The boundary rows are built from the platform itself (`threading.TIMEOUT_MAX` and the bisected limits of a socket
call and of a process wait), never from a typed-in number, so they hold on Windows and Linux alike: on Linux a process
join and a socket call stop at the `poll()` limit, far below `TIMEOUT_MAX`, and the refusal rows fail there when a key
is bounded by `TIMEOUT_MAX` alone (the defect of Opus F1). Each checked key gets an override row (the largest accepted
value loads and reaches the config), a refusal row (the next float, and a huge value, are refused naming the key) and a
primitive row (the largest accepted value really passes the primitive of its kind without waiting)."""

from __future__ import annotations

import math
import multiprocessing
import multiprocessing.connection
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from curation.profile import thaw
from curation.profile.waits import (
    POLL_MAX_S,
    WAIT_KEYS,
    WaitKey,
    retry_wait_problem,
    wait_problem,
)
from curation.vlm.transport import READ_BACKSTOP_FACTOR
from profile_helpers import (
    get_path,
    largest_process_wait_s,
    largest_socket_timeout_s,
    load_data,
    problems_of,
    ready_data,
    set_path,
    text_of,
)

CHECKED = [k for k in WAIT_KEYS if k.check in ("wait", "process", "socket", "chain")]
RETRIES_USED = 3  # a chain row sets the retry count to this; the longest wait is then `backoff_s * 4`


def concrete(key: WaitKey) -> str:
    return key.path.replace("<n>", "main")


def socket_limit_s() -> float:
    """The largest socket timeout of this platform: the bisected limit, never above the protocol limit (CPython clamps
    a larger value on some platforms and versions, which a probe on ready data cannot see)."""
    return min(largest_socket_timeout_s(), POLL_MAX_S)


def largest_accepted(key: WaitKey) -> float:
    """The largest value of `key` this platform can wait for."""
    if key.check == "chain":
        return float(threading.TIMEOUT_MAX / 2 ** (RETRIES_USED - 1))  # exact: a power of two
    if key.check == "socket":
        return min(threading.TIMEOUT_MAX, socket_limit_s() / key.factor)
    if key.check == "process":
        return min(threading.TIMEOUT_MAX, largest_process_wait_s())
    return threading.TIMEOUT_MAX


def prepare(data: dict[str, Any], key: WaitKey) -> None:
    if key.check == "chain":
        set_path(data, key.retries, RETRIES_USED)


@pytest.mark.parametrize("key", CHECKED, ids=[k.path for k in CHECKED])
def test_the_largest_wait_the_platform_can_take_loads_and_reaches_the_config(
    root: Path, key: WaitKey
) -> None:
    data = ready_data(root)
    prepare(data, key)
    value = largest_accepted(key)
    set_path(data, concrete(key), value)
    problems = problems_of(root, data)
    assert not [p for p in problems if p.path == concrete(key)], text_of(problems)
    if problems:
        # only another key's own cross-field rule may object to an extreme value (the claim's `wait_timeout_s` must
        # exceed `stale_s + poll_s`, which no wait can do at the limit)
        assert all(p.code == "cross" for p in problems), text_of(problems)
        return
    assert get_path(thaw(load_data(root, data).values), concrete(key)) == value


@pytest.mark.parametrize("key", CHECKED, ids=[k.path for k in CHECKED])
def test_a_wait_the_platform_cannot_take_is_refused_at_load_naming_the_key(root: Path, key: WaitKey) -> None:
    for value in (math.nextafter(largest_accepted(key), math.inf), 1e300):
        data = ready_data(root)
        prepare(data, key)
        set_path(data, concrete(key), value)
        problems = [p for p in problems_of(root, data) if p.path == concrete(key)]
        assert problems and problems[0].code == "cross", f"{concrete(key)} = {value!r} was not refused"


def pass_the_primitive_of(key: WaitKey, value: float) -> None:
    """Hand `value` to the real primitive `key` finally reaches, on an object that is already ready, so it returns at
    once. It must not raise: this is what the validator promises."""
    if key.primitive == "lock":
        assert threading.Lock().acquire(timeout=value)  # a free lock: acquired without waiting
        event = threading.Event()
        event.set()
        assert event.wait(value)
    elif key.primitive == "process":
        reader, writer = multiprocessing.Pipe(duplex=False)
        try:
            writer.send(1)
            assert multiprocessing.connection.wait([reader], timeout=value) == [reader]
        finally:
            reader.close()
            writer.close()
    elif key.primitive == "socket":
        first, second = socket.socketpair()
        with first, second:
            second.send(b"x")
            first.settimeout(value)
            assert first.recv(1) == b"x"
    else:
        assert key.primitive == "sleep", key.primitive
        # a sleep cannot be made ready: start it on a daemon thread and see that it is accepted (it would raise at once)
        failure: list[BaseException] = []

        def sleeper() -> None:
            try:
                time.sleep(value)
            except BaseException as exc:  # noqa: BLE001 - the test reports whatever the call raised
                failure.append(exc)

        thread = threading.Thread(target=sleeper, daemon=True)
        thread.start()
        thread.join(0.2)
        assert thread.is_alive() and not failure, failure


@pytest.mark.parametrize("key", CHECKED, ids=[k.path for k in CHECKED])
def test_the_largest_accepted_value_really_passes_the_primitive_of_its_key(key: WaitKey) -> None:
    """Not the validator's opinion: the primitive itself, at the value the load rule accepts last. What reaches the
    primitive is the key times its factor (a socket), or the doubled last wait of a chain."""
    value = largest_accepted(key)
    if key.check == "chain":
        value *= 2 ** (RETRIES_USED - 1)
    elif key.check == "socket":
        value *= key.factor
    pass_the_primitive_of(key, value)


def test_the_first_float_above_the_largest_accepted_socket_timeout_is_refused_by_the_platform() -> None:
    """The bisection and the validator agree to the last float: the limit comes from the platform, not from us."""
    limit = socket_limit_s()
    assert wait_problem(limit, socket_factor=1.0) is None
    assert wait_problem(math.nextafter(limit, math.inf), socket_factor=1.0) is not None
    assert wait_problem(threading.TIMEOUT_MAX) is None
    assert wait_problem(math.nextafter(threading.TIMEOUT_MAX, math.inf)) is not None


def test_the_first_float_above_the_largest_accepted_process_wait_is_refused_where_the_platform_refuses_it() -> (
    None
):
    """Linux stops a process wait at the `poll()` limit, Windows takes up to `TIMEOUT_MAX`: the validator follows the
    platform to the last float, so a bound of `TIMEOUT_MAX` alone fails here on Linux."""
    limit = min(threading.TIMEOUT_MAX, largest_process_wait_s())
    assert wait_problem(limit, process=True) is None
    assert wait_problem(math.nextafter(limit, math.inf), process=True) is not None
    if (
        largest_process_wait_s() < threading.TIMEOUT_MAX
    ):  # a platform that refuses below the thread limit (POSIX)
        assert wait_problem(threading.TIMEOUT_MAX, process=True) is not None
        assert wait_problem(threading.TIMEOUT_MAX) is None  # the thread-wait check alone cannot see it


@pytest.fixture
def posix_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of the POSIX process wait, so the Linux behaviour is exercised on every platform (the real one runs
    on Linux only): `PollSelector.select` hands `poll()` `math.ceil(timeout * 1e3)` as a C int, and `poll()` raises
    `OverflowError` above `INT_MAX` (`Lib/test/test_poll.py`)."""

    def wait(ready: Any, timeout: float | None = None) -> list[Any]:
        if timeout is not None and math.ceil(timeout * 1e3) > 2**31 - 1:
            raise OverflowError("Python int too large to convert to C int")
        return list(ready)

    monkeypatch.setattr(multiprocessing.connection, "wait", wait)


def test_a_process_wait_above_what_poll_takes_is_refused_by_the_probe_not_by_a_typed_in_number(
    posix_poll: None,
) -> None:
    ok = (2**31 - 1) / 1000  # the largest whole number of milliseconds `poll()` takes, in seconds
    assert wait_problem(ok, process=True) is None
    problem = wait_problem(math.nextafter(ok, math.inf), process=True)
    assert problem is not None and "process join" in problem
    assert wait_problem(threading.TIMEOUT_MAX) is None  # as a thread wait alone the same value is fine


@pytest.mark.parametrize(
    "key",
    [k for k in WAIT_KEYS if k.check == "process"],
    ids=[k.path for k in WAIT_KEYS if k.check == "process"],
)
def test_a_process_key_above_what_poll_takes_is_refused_at_load_naming_the_key(
    root: Path, key: WaitKey, posix_poll: None
) -> None:
    """The load rule hands the process kind to the process probe: on a platform whose `poll()` stops at `INT_MAX` ms
    a value that `TIMEOUT_MAX` alone would accept is refused (Opus F1), and one it takes still loads."""
    above = [
        p for p in problems_of(root, ready_with(root, key, 3e6)) if p.path == key.path
    ]  # > 2147483.647 s
    assert above and above[0].code == "cross", text_of(above)
    assert not [p for p in problems_of(root, ready_with(root, key, 2e6)) if p.path == key.path]


def ready_with(root: Path, key: WaitKey, value: float) -> dict[str, Any]:
    data = ready_data(root)
    set_path(data, concrete(key), value)
    return data


@pytest.mark.parametrize("kwargs", [{}, {"socket_factor": 2.0}, {"process": True}])
@pytest.mark.parametrize("bad", [-1.0, -1e-9, -math.inf, math.nan])
def test_wait_problem_answers_a_negative_or_nan_wait_with_a_problem_and_never_an_exception(
    bad: float, kwargs: dict[str, Any]
) -> None:
    """A negative number is not a duration: it must never reach `settimeout` (a `ValueError`) or a probe (N1)."""
    problem = wait_problem(bad, **kwargs)
    assert isinstance(problem, str) and "not a wait" in problem


def test_a_platform_that_clamps_a_socket_timeout_silently_is_still_held_to_the_poll_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST DOUBLE of a CPython that takes any `settimeout` and clamps it inside the call (gh-126876): a probe on ready
    data sees nothing wrong, so the protocol limit alone must refuse, to the last float, on every platform."""

    class AcceptsAnything:
        def __enter__(self) -> AcceptsAnything:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def send(self, data: bytes) -> int:
            return len(data)

        def settimeout(self, value: float) -> None:
            return None

        def recv(self, size: int) -> bytes:
            return b"x"

    monkeypatch.setattr(socket, "socketpair", lambda: (AcceptsAnything(), AcceptsAnything()))
    assert wait_problem(POLL_MAX_S, socket_factor=1.0) is None
    problem = wait_problem(math.nextafter(POLL_MAX_S, math.inf), socket_factor=1.0)
    assert problem is not None and "poll()" in problem


def test_the_factor_of_a_socket_key_is_applied_before_the_protocol_limit() -> None:
    """The key times its factor, not the key, is what a socket call takes (the VLM read backstop is twice the key)."""
    half = POLL_MAX_S / 2
    assert wait_problem(half, socket_factor=2.0) is None
    assert wait_problem(math.nextafter(half, math.inf), socket_factor=2.0) is not None
    assert wait_problem(math.nextafter(half, math.inf)) is None  # as a thread wait alone it is fine


@pytest.mark.parametrize("bad", [math.nan, math.inf, 1e300])
def test_wait_problem_refuses_what_is_not_a_finite_wait(bad: float) -> None:
    assert wait_problem(bad) is not None and wait_problem(bad, socket_factor=2.0) is not None


def test_a_wait_of_zero_and_a_small_wait_are_fine() -> None:
    assert wait_problem(0.0) is None and wait_problem(0.5, socket_factor=2.0) is None


def test_the_longest_wait_of_a_retry_chain_is_checked_with_its_exact_exponent() -> None:
    m = threading.TIMEOUT_MAX
    assert retry_wait_problem(m, 1) is None  # one retry waits `backoff_s`
    assert retry_wait_problem(m, 2) is not None  # the second waits twice as long
    assert retry_wait_problem(m / 2, 2) is None
    assert retry_wait_problem(m / 2, 3) is not None
    assert retry_wait_problem(1e300, 0) is None  # nothing is retried, nothing is waited
    assert (
        retry_wait_problem(1.0, 10**400) is not None
    )  # an integer no float holds: refused, not an OverflowError
    assert retry_wait_problem(0.0, 10**400) is None  # a zero base waits nothing however often it doubles


def test_every_time_valued_key_of_the_profile_is_in_the_table_and_every_table_row_is_a_key(
    root: Path,
) -> None:
    """A new `*_s` key has to be classified; a stale row fails here too."""
    data = ready_data(root)
    found: set[str] = set()

    def walk(node: Any, prefix: str) -> None:
        if not isinstance(node, dict):
            return
        for name, child in node.items():
            path = f"{prefix}.{name}" if prefix else str(name)
            if prefix == "vlm.backends":
                path = f"{prefix}.<n>"
            if name.endswith("_s") and not isinstance(child, dict):
                found.add(path)
            walk(child, path)

    walk(data, "")
    listed = {k.path for k in WAIT_KEYS}
    assert found <= listed, f"time-valued keys with no row in waits.WAIT_KEYS: {sorted(found - listed)}"
    assert listed <= found, f"rows of waits.WAIT_KEYS that name no key: {sorted(listed - found)}"


def test_the_table_is_consistent() -> None:
    assert len({k.path for k in WAIT_KEYS}) == len(WAIT_KEYS)
    assert all(k.check in ("wait", "process", "socket", "chain", "loader", "none") for k in WAIT_KEYS)
    assert all(k.primitive in ("sleep", "lock", "process", "socket") for k in WAIT_KEYS if k.check != "none")
    assert all(k.primitive == "" for k in WAIT_KEYS if k.check == "none")
    assert all(k.primitive == "process" for k in WAIT_KEYS if k.check == "process")
    assert all(k.primitive == "socket" for k in WAIT_KEYS if k.check == "socket")
    assert all(k.goes_to.strip() for k in WAIT_KEYS), (
        "every key says where its value goes or why it reaches no wait"
    )
    assert all(k.retries for k in WAIT_KEYS if k.check == "chain")
    vlm_timeout = next(k for k in WAIT_KEYS if k.path == "vlm.backends.<n>.timeout_s")
    assert vlm_timeout.factor == READ_BACKSTOP_FACTOR  # the table and the transport name the same backstop
