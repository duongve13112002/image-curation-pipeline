"""Helpers for the storage tests: explicit settings values (tests never rely on a default) and test-only fakes.

Every value here is arbitrary but valid and is a test value, not a recommendation. The object backend is exercised
against a moto server, a TEST DOUBLE that speaks the S3 protocol on loopback; it is never live evidence for a real
store (docs/storage-backends.md names the command to run against one).
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from curation.storage import Storage, StorageSettings
from curation.storage.base import AtomicWriter, ObjectInfo, Page, StorageBackend
from curation.storage.settings import ScratchSettings

# test-only: the accepted filesystems of the example profiles (decision 713), so a test root on the dev machine
# (NTFS) and on CI (ext4 or tmpfs) is writable
EXAMPLE_FILESYSTEMS = ("ntfs", "ext4", "tmpfs", "xfs", "btrfs")
KEY_FILE = ".secrets/object-store.json"  # inside the temporary project root of a test, never the real one


def storage_values(
    root: Path, *, backend: str = "posix", endpoint: str = "http://127.0.0.1:1"
) -> dict[str, Any]:
    """The `storage` block with explicit values. Paths are absolute under the temporary root."""
    return {
        "data_root": str(root / "data") if backend == "posix" else "s3://bucket-a/prefix",
        "backend": backend,
        "capabilities": "probed_at_start",
        "map_timeout_s": 30,
        "claim_lease_s": 3600,
        "object": {
            "endpoint_url": endpoint,
            "region": "us-east-1",
            "url_style": "path",
            "credentials": {"key_file": KEY_FILE},
            "tls": {"verify": True, "ca_bundle": None},
            "probes": {"range_get": True, "multipart_copy": True, "list_v2": True, "read_after_write": True},
            "multipart": {"threshold_mb": 100, "part_mb": 5},
            "request_retries": {"max": 2, "backoff_s": 0.0},
            "timeouts": {"connect_s": 5, "read_s": 30},
        },
        "posix": {"replace_retries": {"max": 3, "backoff_s": 0.0}, "filesystems": list(EXAMPLE_FILESYSTEMS)},
        "scratch": {
            "tier": "node_local",
            "path": str(root / "scratch"),
            "max_gb": 1,
            "evict": "lru",
            "one_writer_per_file": True,
            "claim_stale_s": 5,
            "claim_poll_s": 1,
        },
        "read": {"parallel_reads": 4, "prefetch_shards": 2, "range_read_mb": 1, "cache": "scratch"},
        "write": {
            "commit": "manifest_last",
            "shard_target_mb": 64,
            "key_prefix_spread": "shard_id",
            "parallel_writes": 4,
            "orphan_min_age_s": 60,
        },
    }


def override(values: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    """A deep copy of `values` with one dotted key replaced."""
    out = copy.deepcopy(values)
    cur = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value
    return out


def settings_of(values: dict[str, Any], *, resume: bool = True) -> StorageSettings:
    return StorageSettings.from_values(values, teardown_timeout_s=5, resume=resume)


def write_key_file(root: Path, access: str = "dummy-access", secret: str = "dummy-secret") -> Path:
    path = root / KEY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"access_key_id": access, "secret_access_key": secret}), encoding="utf-8")
    return path


def files_v(tag: str) -> dict[str, bytes]:
    """Three files whose bytes differ by `tag`, so a mixed result is detectable."""
    return {
        "a.bin": f"{tag}-a".encode() * 100,
        "b.bin": f"{tag}-b".encode() * 200,
        "c/d.bin": f"{tag}-c".encode(),
    }


def scratch_settings(
    *, max_gb: float = 1, one_writer: bool = True, claim_stale_s: float = 5, claim_poll_s: float = 1
) -> ScratchSettings:
    return ScratchSettings("node_local", "unused", max_gb, "lru", one_writer, claim_stale_s, claim_poll_s)


def make_dir_link(link: Path, target: Path) -> str:
    """Make `link` a directory link to `target`: a symbolic link, or on Windows without that privilege a junction.
    Skips the test when neither can be made. Returns the kind made."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        if (
            os.name == "nt"
        ):  # a junction needs no privilege; mklink is a cmd built-in (Windows-only test code)
            done = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
            )
            if done.returncode == 0:
                return "junction"
    pytest.skip("this account can create neither symbolic links nor junctions")


def make_file_link(link: Path, target: Path) -> bool:
    """A symbolic link to a file; False when this account cannot make one (Windows without the privilege)."""
    try:
        os.symlink(target, link, target_is_directory=False)
    except (OSError, NotImplementedError):
        return False
    return True


def child_env() -> dict[str, str]:
    """The environment of a child test process: the repository's `src` and this folder on the import path."""
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(Path(__file__).parents[2] / "src"), str(Path(__file__).parent)]),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


class Children:
    """Real child processes of a test, reaped on every exit path (a timeout, a failed assertion, an error).

    Without this a failing run leaves children behind until their own deadlines expire. Only the processes
    started here are killed, by their `Popen` handle, never by name.
    """

    def __init__(self) -> None:
        self.procs: list[subprocess.Popen[str]] = []

    def start(self, script: Path, *args: object) -> subprocess.Popen[str]:
        proc = subprocess.Popen(
            [sys.executable, "-X", "faulthandler", "-B", str(script), *map(str, args)],
            env=child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.procs.append(proc)
        return proc

    def finish(self, timeout: float) -> list[tuple[str, str]]:
        """Wait for every child; (stdout, stderr) per child in start order."""
        return [p.communicate(timeout=timeout) for p in self.procs]

    def __enter__(self) -> Children:
        return self

    def __exit__(self, *exc: object) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
        for proc in self.procs:
            try:
                proc.communicate(timeout=30)  # also closes the pipes
            except Exception:  # a child that will not die is reported by the pytest run itself
                pass


class SimulatedKill(BaseException):
    """Stands for a process killed at an instant: a BaseException, so no `except Exception` cleanup runs."""


class CrashingBackend:
    """TEST DOUBLE wrapper: counts the mutating steps of the real backend and dies at step `crash_at`.

    A step is the commit of one written object or one delete. `when="before"` dies before the step takes effect,
    `when="after"` right after it did (the data landed but the process never learned). `hard=True` calls
    `os._exit` instead of raising, for the subprocess test.
    """

    def __init__(
        self, inner: StorageBackend, crash_at: int | None, when: str = "before", hard: bool = False
    ) -> None:
        self.inner = inner
        self.crash_at = crash_at
        self.when = when
        self.hard = hard
        self.steps = 0
        self.name = inner.name

    def _step(self, phase: str) -> None:
        if phase != self.when:
            return
        if self.crash_at is not None and self.steps == self.crash_at:
            if self.hard:
                os._exit(9)
            raise SimulatedKill(f"killed at step {self.steps} ({phase})")

    def open_writer(self, key: str) -> AtomicWriter:
        outer = self
        writer = self.inner.open_writer(key)
        original = writer.commit

        def commit() -> Any:
            outer._step("before")
            result = original()
            outer._step("after")
            outer.steps += 1
            return result

        writer.commit = commit  # type: ignore[method-assign]
        return writer

    def delete(self, key: str) -> None:
        self._step("before")
        self.inner.delete(key)
        self._step("after")
        self.steps += 1

    def read(self, key: str) -> bytes:
        return self.inner.read(key)

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        return self.inner.read_range(key, offset, length)

    def stat(self, key: str) -> ObjectInfo | None:
        return self.inner.stat(key)

    def list_pages(self, prefix: str, *, shallow: bool = False) -> Any:
        return self.inner.list_pages(prefix, shallow=shallow)

    def remove_empty_dir(self, key: str) -> None:
        self.inner.remove_empty_dir(key)

    def copy(self, src: str, dst: str) -> None:
        self.inner.copy(src, dst)

    def close(self) -> None:
        self.inner.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


__all__ = [
    "KEY_FILE",
    "CrashingBackend",
    "Page",
    "SimulatedKill",
    "override",
    "settings_of",
    "storage_values",
    "write_key_file",
]


def sweep_at(store: Storage, stage: str, shard: str, ahead: float) -> Any:
    """Sweep with the STORE clock moved `ahead` seconds: a labelled test double of time passing, so that
    files written a moment ago count as old. The local clock is never involved (docs/storage-backends.md)."""
    real = store.store_time
    store.store_time = lambda: real() + ahead  # type: ignore[method-assign]
    try:
        return store.sweep_orphans(stage, shard)
    finally:
        del store.store_time  # back to the bound method
