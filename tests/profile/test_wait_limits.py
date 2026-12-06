"""Every time-valued key of the profile that reaches a platform wait is bounded at load by one shared validator
(`curation.profile.waits`, rule `wait_limits`; T-012c, N137).

The boundary rows are built from the platform itself (`threading.TIMEOUT_MAX`, the bisected limits of a socket call and
of a process wait, and `waits.sleep_limit_s` for a sleep), never from a typed-in number, so they hold on Windows and
Linux alike: on Linux a process join and a socket call stop at the `poll()` limit, far below `TIMEOUT_MAX`, and a
`time.sleep` stops where the deadline `monotonic + timeout` leaves the int64 of nanoseconds (about half of `TIMEOUT_MAX`
and falling with the uptime, N139). The refusal rows fail there when a key is bounded by `TIMEOUT_MAX` alone (the
defects of Opus F1 and of CI window 20). A boundary the source no longer uses must not stay in a helper: every row
takes it from the same functions the rule uses. Each checked key gets an override row (the largest accepted
value loads and reaches the config), a refusal row (the next float, and a huge value, are refused naming the key) and a
primitive row (the largest accepted value really passes the primitive of its kind without waiting)."""

from __future__ import annotations

import math
import multiprocessing
import multiprocessing.connection
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from curation.profile import thaw
from curation.profile import waits as waits_module
from curation.profile.waits import (
    INT64_MAX_NS,
    POLL_MAX_S,
    WAIT_KEYS,
    WaitKey,
    clear_probe_cache,
    retry_wait_problem,
    sleep_limit_s,
    wait_problem,
)
from curation.vlm.transport import READ_BACKSTOP_FACTOR
from profile_helpers import (
    LINUX_TIMEOUT_MAX,
    START_NS,
    get_path,
    largest_accepted_socket_s,
    largest_process_wait_s,
    largest_socket_timeout_s,
    load_data,
    patch_linux_sleep_limits,
    problems_of,
    ready_data,
    set_path,
    startable_sleep_s,
    text_of,
    unstartable_sleep_s,
)

CHECKED = [k for k in WAIT_KEYS if k.check in ("wait", "process", "socket", "chain")]
RETRIES_USED = 3  # a chain row sets the retry count to this; the longest wait is then `backoff_s * 4`


MAP_ENTRY = {
    "vlm.backends": "main",
    "review.agents.providers": "claude_example",
}  # a name the example profile has


def concrete(key: WaitKey) -> str:
    """The row's path with `<n>` replaced by an entry that exists in the example profile, so the rest of that entry's
    required keys are present and only the wait under test is changed."""
    prefix = key.path.partition(".<n>")[0]
    return key.path.replace("<n>", MAP_ENTRY.get(prefix, "main"))


def largest_accepted(key: WaitKey) -> float:
    """The largest value of `key` this platform can wait for (a sleep: the limit minus the test slack, because the
    limit falls with the clock)."""
    if key.check == "chain":
        return math.ldexp(startable_sleep_s(), -(RETRIES_USED - 1))  # exact: a power of two
    if key.check == "socket":
        return min(threading.TIMEOUT_MAX, largest_accepted_socket_s() / key.factor)
    if key.check == "process":
        return min(threading.TIMEOUT_MAX, largest_process_wait_s())
    if key.primitive == "sleep":
        return startable_sleep_s()
    return threading.TIMEOUT_MAX


def smallest_refused(key: WaitKey) -> float:
    """A value of `key` this platform cannot wait for. A sleep's limit moves, so the value is read above it with the
    slack and stays above it (the limit only falls)."""
    if key.check == "chain":
        return math.ldexp(unstartable_sleep_s(), -(RETRIES_USED - 1))
    if key.check == "wait" and key.primitive == "sleep":
        return unstartable_sleep_s()
    return math.nextafter(largest_accepted(key), math.inf)


def prepare(data: dict[str, Any], key: WaitKey) -> None:
    if key.check == "chain":
        set_path(data, key.retries, RETRIES_USED)
    if key.path == "ground_truth.voc_import.timeout_s":
        data["ground_truth"]["voc_import"] = {
            "source_root": "data/voc",
            "target_root": "data/gold",
            "labels_file": "data/labels.parquet",
            "images_dir": "JPEGImages",
            "annotations_dir": "Annotations",
            "image_sets_dir": "ImageSets/Main",
            "image_set": "train",
            "image_suffix": ".jpg",
            "label_source": "class_files",
            "classes": 1,
            "images_per_class": 1,
            "multi_label_fraction": 0,
            "seed": 0,
            "workers": 1,
            "timeout_s": 1,
        }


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
    for value in (smallest_refused(key), 1e300):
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
    limit = largest_accepted_socket_s()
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
def fresh_probes() -> Iterator[None]:
    """The validator keeps what the platform answered per value (`waits._ANSWERS`). A test that replaces a primitive a
    probe calls must neither see an answer the real primitive gave earlier nor leave the double's answers behind."""
    clear_probe_cache()
    yield
    clear_probe_cache()


@pytest.fixture
def posix_poll(monkeypatch: pytest.MonkeyPatch, fresh_probes: None) -> None:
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
        p for p in problems_of(root, ready_with(root, key, 3e6)) if p.path == concrete(key)
    ]  # > 2147483.647 s
    assert above and above[0].code == "cross", text_of(above)
    assert not [p for p in problems_of(root, ready_with(root, key, 2e6)) if p.path == concrete(key)]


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
    monkeypatch: pytest.MonkeyPatch, fresh_probes: None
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
    m = (
        0.9 * sleep_limit_s()
    )  # a chain sleeps, so its bound is the sleep limit (which falls with the clock: 10 % slack)
    assert retry_wait_problem(m, 1) is None  # one retry waits `backoff_s`
    assert retry_wait_problem(m, 2) is not None  # the second waits twice as long
    assert retry_wait_problem(m / 2, 2) is None
    assert retry_wait_problem(m / 2, 3) is not None
    assert retry_wait_problem(1e300, 0) is None  # nothing is retried, nothing is waited
    assert (
        retry_wait_problem(1.0, 10**400) is not None
    )  # an integer no float holds: refused, not an OverflowError
    assert retry_wait_problem(0.0, 10**400) is None  # a zero base waits nothing however often it doubles


def counting(real: Callable[..., Any], calls: list[int]) -> Callable[..., Any]:
    """The real primitive, wrapped so that each call is counted (nothing is replaced)."""

    def call(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    return call


def test_the_platform_is_asked_once_per_value_not_once_per_call(
    monkeypatch: pytest.MonkeyPatch, fresh_probes: None
) -> None:
    """Round 3 (port exhaustion): a socket pair is a loopback TCP connection on Windows and leaves a port in TIME_WAIT,
    so a probe that opens one per profile load exhausted the ephemeral range of a CI job. Counted with the real
    primitives wrapped (nothing is replaced)."""
    pairs: list[int] = []
    pipes: list[int] = []
    monkeypatch.setattr(socket, "socketpair", counting(socket.socketpair, pairs))
    monkeypatch.setattr(multiprocessing, "Pipe", counting(multiprocessing.Pipe, pipes))
    for _ in range(5):
        assert wait_problem(1.5, socket_factor=2.0, process=True) is None
    assert (len(pairs), len(pipes)) == (1, 1)
    assert wait_problem(2.5, socket_factor=2.0, process=True) is None  # another value is another question
    assert (len(pairs), len(pipes)) == (2, 2)
    # the question is the socket timeout (key times factor): 1.5 s at factor 2 and 3.0 s at factor 1 are one question
    assert wait_problem(3.0, socket_factor=1.0) is None
    assert len(pairs) == 2
    assert wait_problem(7.0, socket_factor=1.0) is None
    assert wait_problem(7.0, socket_factor=1.0) is None
    assert len(pairs) == 3
    # the protocol limit is a comparison, no socket is opened for it (and nothing is kept)
    assert wait_problem(POLL_MAX_S * 2, socket_factor=1.0) is not None
    assert (len(pairs), len(pipes)) == (3, 2)


def test_a_refusal_the_platform_gave_is_kept_and_stays_identical(posix_poll: None) -> None:
    value = 3e6  # above what `poll()` takes, as a process wait
    first = wait_problem(value, process=True)
    assert first is not None and "process join" in first
    assert wait_problem(value, process=True) == first  # from the kept answer, same text
    clear_probe_cache()
    assert wait_problem(value, process=True) == first  # asked again: same text


def test_clearing_the_kept_answers_makes_the_next_call_ask_the_platform_again(
    monkeypatch: pytest.MonkeyPatch, fresh_probes: None
) -> None:
    """What a test that replaces a primitive relies on (`posix_poll`, the clamping double): after the clear, the real or
    replaced primitive is called again for a value that was answered before."""
    pipes: list[int] = []
    monkeypatch.setattr(multiprocessing, "Pipe", counting(multiprocessing.Pipe, pipes))
    assert wait_problem(1.75, process=True) is None
    assert wait_problem(1.75, process=True) is None
    assert len(pipes) == 1
    clear_probe_cache()
    assert wait_problem(1.75, process=True) is None
    assert len(pipes) == 2


def test_a_failure_to_ask_is_not_kept_so_the_next_call_asks_again(
    monkeypatch: pytest.MonkeyPatch, fresh_probes: None
) -> None:
    """No socket could be made (an `OSError`): the answer says nothing about the value, and a later call may succeed."""
    real_pair = socket.socketpair

    def exhausted() -> Any:
        raise OSError(10048, "no port to give")

    monkeypatch.setattr(socket, "socketpair", exhausted)
    problem = wait_problem(1.25, socket_factor=1.0)
    assert problem is not None and "cannot be checked" in problem
    monkeypatch.setattr(socket, "socketpair", real_pair)
    assert wait_problem(1.25, socket_factor=1.0) is None


def test_the_sleep_limit_is_never_kept_it_falls_with_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The kept answers are the constant ones; a sleep is judged against the clock at each call."""
    clock = patch_linux_sleep_limits(monkeypatch)
    value = 4.0e9  # below half the room at `START_NS` (about 4.6e9 s)
    assert wait_problem(value, sleep=True) is None
    clock[0] = INT64_MAX_NS - int(6e9 * 1e9)  # the room is 6e9 s now: half of it is 3e9 s
    problem = wait_problem(value, sleep=True)
    assert problem is not None and "sleep can start" in problem


@pytest.mark.parametrize("helper", [largest_socket_timeout_s, largest_process_wait_s])
def test_a_test_helper_bisects_the_platform_once_per_process(helper: Any) -> None:
    """Each bisection opens about 200 pairs or pipes: kept per process (asked through `cache_info`, so the test itself
    opens none: it would otherwise re-bisect after clearing)."""
    first = helper()  # a miss the first time in this process, a hit afterwards
    misses = helper.cache_info().misses
    assert helper() == first and helper() == first
    assert helper.cache_info().misses == misses  # the two calls above asked the platform nothing
    assert largest_accepted_socket_s() == min(largest_socket_timeout_s(), POLL_MAX_S)
    assert (
        largest_socket_timeout_s.cache_info().misses <= 1 and largest_process_wait_s.cache_info().misses <= 1
    )


@pytest.fixture
def posix_sleep(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """TEST DOUBLE of POSIX `time.sleep` on a Linux machine, so the CI defect is exercised on every platform. CPython
    (`Modules/timemodule.c`, `pysleep`, v3.11.18:2136 and v3.12.16:2216) computes `deadline = monotonic + timeout` as an
    int64 of nanoseconds and sleeps to it with `clock_nanosleep(TIMER_ABSTIME)`; an overflowed (negative) deadline
    comes back as `EINVAL`. The fake clock starts at `START_NS` and runs on by every sleep that is made; the thread
    limit is Linux's. Returns the one-item list that holds the clock, in nanoseconds."""
    clock = patch_linux_sleep_limits(monkeypatch)

    def fake_sleep(seconds: float) -> None:
        deadline = clock[0] + int(
            seconds * 1e9
        )  # Python ints do not wrap: the C int64 does, so compare with its range
        if deadline > INT64_MAX_NS:
            raise OSError(22, "Invalid argument")
        clock[0] = deadline  # the sleep is made: the clock has run on

    monkeypatch.setattr(time, "sleep", fake_sleep)
    return clock


SLEEP_KEYS = [k for k in WAIT_KEYS if k.check in ("wait", "chain") and k.primitive == "sleep"]
LOCK_KEYS = [k for k in WAIT_KEYS if k.check == "wait" and k.primitive == "lock"]


@pytest.mark.parametrize("key", SLEEP_KEYS, ids=[k.path for k in SLEEP_KEYS])
def test_a_sleep_key_between_the_sleep_limit_and_the_thread_limit_is_refused_at_load(
    root: Path, key: WaitKey, posix_sleep: list[int]
) -> None:
    """On a Linux machine (the double) the rule hands every sleep key to the sleep limit: a value the thread limit would
    take, and `time.sleep` refuses, never loads (CI window 20). A chain's longest wait is its base times 4 here."""
    refused = (
        0.75 * LINUX_TIMEOUT_MAX / (4 if key.check == "chain" else 1)
    )  # above half the room, below the thread limit
    data = ready_data(root)
    prepare(data, key)
    set_path(data, concrete(key), refused)
    problems = [p for p in problems_of(root, data) if p.path == concrete(key)]
    assert problems and problems[0].code == "cross" and "sleep" in problems[0].message
    accepted = 0.9 * sleep_limit_s() / (4 if key.check == "chain" else 1)  # inside the sleep limit
    data = ready_data(root)
    prepare(data, key)
    set_path(data, concrete(key), accepted)
    assert not [p for p in problems_of(root, data) if p.path == concrete(key)]


@pytest.mark.parametrize("key", LOCK_KEYS, ids=[k.path for k in LOCK_KEYS])
def test_a_lock_wait_key_keeps_the_thread_limit_on_a_linux_machine(
    root: Path, key: WaitKey, posix_sleep: list[int]
) -> None:
    """A heartbeat `Event.wait` is not a `time.sleep`: it has no clock to add (its Linux rows passed in CI)."""
    data = ready_data(root)
    set_path(data, concrete(key), 0.75 * LINUX_TIMEOUT_MAX)
    assert not [p for p in problems_of(root, data) if p.path == concrete(key)]


def test_a_sleep_is_held_to_the_room_the_clock_leaves_not_to_the_thread_limit(posix_sleep: list[int]) -> None:
    """The CI defect (run 43133342297, Linux): `TIMEOUT_MAX` itself was accepted and `time.sleep` raised `EINVAL`."""
    limit = sleep_limit_s()
    assert limit == (INT64_MAX_NS - START_NS) / 1e9 / 2 < LINUX_TIMEOUT_MAX
    assert wait_problem(LINUX_TIMEOUT_MAX, sleep=True) is not None  # what the platform refuses
    assert wait_problem(LINUX_TIMEOUT_MAX) is None  # as a lock wait the same value is fine
    assert wait_problem(limit, sleep=True) is None
    assert wait_problem(math.nextafter(limit, math.inf), sleep=True) is not None
    with pytest.raises(OSError, match="Invalid argument"):
        time.sleep(LINUX_TIMEOUT_MAX)  # the double is what the real call does at the thread limit
    assert posix_sleep == [START_NS]  # the refused call made no time pass
    time.sleep(limit)  # accepted, as the validator promises


def test_every_sleep_the_validator_accepts_is_one_the_platform_takes(posix_sleep: list[int]) -> None:
    """The implication that matters, over a spread of values: accepted by the validator implies not refused by the
    sleep. (The reverse need not hold: the validator keeps half the room for the clock to run on.)"""
    room = (INT64_MAX_NS - START_NS) / 1e9
    for value in (0.0, 1.0, 3600.0, 1e6, room / 4, room / 2, room * 0.51, room, LINUX_TIMEOUT_MAX):
        posix_sleep[0] = START_NS  # every value is tried from the same clock
        if wait_problem(value, sleep=True) is None:
            time.sleep(value)  # raises in the double when the platform would refuse


def test_the_longest_sleep_of_a_chain_still_starts_after_its_shorter_sleeps(posix_sleep: list[int]) -> None:
    """A chain that doubles starts its longest sleep after the shorter ones, which total less than it and run the clock
    on: the value the rule accepted at load must still start (the reason the limit keeps half the room)."""
    longest = sleep_limit_s()  # read at load, from the clock at `START_NS`
    assert (
        retry_wait_problem(longest / 4, 3) is None
    )  # backoff 1/4, 1/2, 1 of the limit: the last is the longest
    for step in (longest / 4, longest / 2, longest):
        time.sleep(step)  # the clock has run on by 0.75 * limit when the last one starts, and it still fits


def test_a_small_clock_leaves_the_thread_limit_in_charge_as_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(waits_module, "monotonic_ns", lambda: 10**12)  # a machine up for 17 minutes
    monkeypatch.setattr(waits_module, "TIMEOUT_MAX", 4294967.0)  # Windows' figure
    assert sleep_limit_s() == 4294967.0
    assert wait_problem(4294967.0, sleep=True) is None
    assert wait_problem(math.nextafter(4294967.0, math.inf), sleep=True) is not None


def test_a_sleep_limit_never_goes_below_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waits_module, "monotonic_ns", lambda: INT64_MAX_NS + 5)  # a clock past its range
    assert sleep_limit_s() == 0.0
    assert wait_problem(0.0, sleep=True) is None and wait_problem(1.0, sleep=True) is not None


def test_the_real_time_sleep_refuses_nothing_the_validator_accepts() -> None:
    """On the machine that runs the suite (Linux in CI): start the real `time.sleep` on a daemon thread with the
    thread-limit value and with the largest value the validator accepts. If the platform refuses a value (it raises at
    once, as `EINVAL` did in CI), the validator must refuse it too."""
    for value in (threading.TIMEOUT_MAX, startable_sleep_s(), unstartable_sleep_s()):
        failure: list[BaseException] = []

        def sleeper(v: float = value, box: list[BaseException] = failure) -> None:
            try:
                time.sleep(v)
            except BaseException as exc:  # noqa: BLE001 - the test reports whatever the call raised
                box.append(exc)

        thread = threading.Thread(target=sleeper, daemon=True)
        thread.start()
        thread.join(0.2)
        if failure:  # the platform refused it
            assert wait_problem(value, sleep=True) is not None, f"{value!r}: {failure[0]!r}"


def test_every_time_valued_key_of_the_profile_is_in_the_table_and_every_table_row_is_a_key(
    root: Path,
) -> None:
    """A new `*_s` key has to be classified; a stale row fails here too."""
    data = ready_data(root)
    prepare(data, next(k for k in WAIT_KEYS if k.path == "ground_truth.voc_import.timeout_s"))
    found: set[str] = set()

    def walk(node: Any, prefix: str) -> None:
        if not isinstance(node, dict):
            return
        for name, child in node.items():
            path = f"{prefix}.{name}" if prefix else str(name)
            if prefix in ("vlm.backends", "review.agents.providers"):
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
    # a retry chain and a VLM loader key each end in a `time.sleep`; the rule and the loader pass `sleep=True` for them
    assert all(k.primitive == "sleep" for k in WAIT_KEYS if k.check in ("chain", "loader"))
    assert all(k.goes_to.strip() for k in WAIT_KEYS), (
        "every key says where its value goes or why it reaches no wait"
    )
    assert all(k.retries for k in WAIT_KEYS if k.check == "chain")
    vlm_timeout = next(k for k in WAIT_KEYS if k.path == "vlm.backends.<n>.timeout_s")
    assert vlm_timeout.factor == READ_BACKSTOP_FACTOR  # the table and the transport name the same backstop
