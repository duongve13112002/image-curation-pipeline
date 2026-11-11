"""G3 (T-005c): a read of a file the layer replaces survives the Windows sharing violation, bounded and counted.

`os.replace` on Windows makes a concurrent `open` fail with `PermissionError` for an instant (measured: about 8 % of
reads while a writer replaced a file in a loop). The layer retries that with `storage.posix.replace_retries`.
The unit tests use a labelled double of `open`; the process test is real (two interpreters, real `os.replace`).
"""

from __future__ import annotations

import builtins
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from race_child import SHARD, STAGE

import curation.storage.posix as posix_module
from curation.storage import ObjectNotFound, Storage
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from storage_helpers import Children, override, settings_of, storage_values

CHILD = Path(__file__).parent / "race_child.py"


def flaky_open(failures: int) -> tuple[Callable[..., Any], list[int]]:
    """TEST DOUBLE of `open`: raises the Windows sharing violation `failures` times, then opens for real."""
    calls: list[int] = []

    def fake(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) <= failures:
            raise PermissionError(13, "sharing violation (test double)")
        return builtins.open(*args, **kwargs)

    return fake, calls


def backend_in(
    root: Path, retries: int, *, retry_permission: bool | None
) -> tuple[PosixBackend, list[float]]:
    values = override(storage_values(root), "posix.replace_retries.max", retries)
    values = override(values, "posix.replace_retries.backoff_s", 0.25)
    posix = settings_of(values).posix
    assert posix is not None
    sleeps: list[float] = []
    backend = PosixBackend(root, posix, Counters(), sleeps.append, retry_permission=retry_permission)
    return backend, sleeps


def test_a_read_retries_a_sharing_violation_and_counts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, sleeps = backend_in(tmp_path, 3, retry_permission=True)
    (tmp_path / "state.json").write_bytes(b"0123456789")
    fake, calls = flaky_open(2)
    monkeypatch.setattr(posix_module, "open", fake, raising=False)
    assert backend.read("state.json") == b"0123456789"
    assert len(calls) == 3 and sleeps == [0.25, 0.5]  # doubling backoff from the profile value
    assert backend.counters.snapshot()["posix.read.retries"] == 2
    fake, calls = flaky_open(1)
    monkeypatch.setattr(posix_module, "open", fake, raising=False)
    assert backend.read_range("state.json", 2, 3) == b"234"
    assert backend.counters.snapshot()["posix.read_range.retries"] == 1


def test_the_read_retry_stops_at_the_profile_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "state.json").write_bytes(b"x")
    for limit in (1, 4):
        backend, _ = backend_in(tmp_path, limit, retry_permission=True)
        fake, calls = flaky_open(1000)
        monkeypatch.setattr(posix_module, "open", fake, raising=False)
        with pytest.raises(PermissionError):
            backend.read("state.json")
        assert len(calls) == limit + 1  # the first attempt and `max` retries
        assert backend.counters.snapshot()["posix.read.retries_exhausted"] == 1


def test_an_input_root_reads_do_not_wait_on_a_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, sleeps = backend_in(tmp_path, 3, retry_permission=False)
    (tmp_path / "a").write_bytes(b"x")
    fake, calls = flaky_open(1)
    monkeypatch.setattr(posix_module, "open", fake, raising=False)
    with pytest.raises(PermissionError):
        backend.read("a")
    assert len(calls) == 1 and sleeps == []


def test_a_missing_file_is_not_retried_and_is_not_found(tmp_path: Path) -> None:
    backend, sleeps = backend_in(tmp_path, 3, retry_permission=True)
    with pytest.raises(ObjectNotFound):
        backend.read("nothing")
    assert sleeps == []


def test_read_state_survives_a_concurrent_replace_in_another_process(
    root: Path, posix_values: dict[str, Any]
) -> None:
    # Real waits on both sides (a zero backoff lets the reader starve the writer's replace): 12 retries, 2 ms base.
    values = override(
        override(posix_values, "posix.replace_retries.max", 12), "posix.replace_retries.backoff_s", 0.002
    )
    store = Storage.open(settings_of(values), root, "race-parent")
    reads = failures = 0
    try:
        with Children() as children:
            child = children.start(CHILD, root, 3, 12, 0.002)
            deadline = time.monotonic() + 60
            while store.read_state(STAGE, SHARD) is None:  # wait for the child's first commit
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            while child.poll() is None:
                try:
                    state = store.read_state(STAGE, SHARD)
                    verdict = store.resume_check(STAGE, SHARD, "h", "d")
                except PermissionError:
                    failures += 1
                    continue
                assert state is not None and verdict.done, verdict.reason
                reads += 1
                time.sleep(0.0005)  # a reader that never pauses would only starve the writer
            out, err = children.procs[0].communicate(timeout=60)
        assert child.returncode == 0, (out, err)
        assert int(out.strip()) > 10  # the child really replaced the file many times
    finally:
        store.close()
    assert failures == 0 and reads > 10
