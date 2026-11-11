"""Every time-valued key of the profile that reaches a platform wait is bounded at load by one shared validator
(`curation.profile.waits`, rule `wait_limits`; T-012c, N137).

The boundary rows are built from the platform itself (`threading.TIMEOUT_MAX` and the bisected socket limit), never
from a typed-in number, so they hold on Windows and Linux alike. Each checked key gets an override row (the largest
accepted value loads and reaches the config) and a refusal row (the next float, and a huge value, are refused naming
the key)."""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any

import pytest

from curation.profile import thaw
from curation.profile.waits import WAIT_KEYS, WaitKey, retry_wait_problem, wait_problem
from curation.vlm.transport import READ_BACKSTOP_FACTOR
from profile_helpers import (
    get_path,
    largest_socket_timeout_s,
    load_data,
    problems_of,
    ready_data,
    set_path,
    text_of,
)

CHECKED = [k for k in WAIT_KEYS if k.check in ("wait", "socket", "chain")]
RETRIES_USED = 3  # a chain row sets the retry count to this; the longest wait is then `backoff_s * 4`


def concrete(key: WaitKey) -> str:
    return key.path.replace("<n>", "main")


def largest_accepted(key: WaitKey) -> float:
    """The largest value of `key` this platform can wait for."""
    if key.check == "chain":
        return float(threading.TIMEOUT_MAX / 2 ** (RETRIES_USED - 1))  # exact: a power of two
    if key.check == "socket":
        return min(threading.TIMEOUT_MAX, largest_socket_timeout_s() / key.factor)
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


def test_the_first_float_above_the_largest_accepted_socket_timeout_is_refused_by_the_platform() -> None:
    """The bisection and the validator agree to the last float: the limit comes from the platform, not from us."""
    limit = largest_socket_timeout_s()
    if limit < threading.TIMEOUT_MAX:  # the socket limit is the tighter one here (Windows)
        assert wait_problem(limit, socket_factor=1.0) is None
        assert wait_problem(math.nextafter(limit, math.inf), socket_factor=1.0) is not None
    assert wait_problem(threading.TIMEOUT_MAX) is None
    assert wait_problem(math.nextafter(threading.TIMEOUT_MAX, math.inf)) is not None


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
    assert all(k.check in ("wait", "socket", "chain", "loader", "none") for k in WAIT_KEYS)
    assert all(k.goes_to.strip() for k in WAIT_KEYS), (
        "every key says where its value goes or why it reaches no wait"
    )
    assert all(k.retries for k in WAIT_KEYS if k.check == "chain")
    vlm_timeout = next(k for k in WAIT_KEYS if k.path == "vlm.backends.<n>.timeout_s")
    assert vlm_timeout.factor == READ_BACKSTOP_FACTOR  # the table and the transport name the same backstop
