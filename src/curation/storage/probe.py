"""Capability probe at the start of a run (`storage.capabilities: probed_at_start`) and its record.

Every capability is named once. Statuses: `supported`, `unsupported` (the probe ran and failed; the detail says
how) and `not_probed` (the profile switched the probe off). A caller that needs a capability calls
`CapabilityRecord.require`, which raises `CapabilityError` naming the capability and the backend; no stage ever
falls back to another capability or another backend.
"""

from __future__ import annotations

import functools
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .base import StorageBackend, write_bytes
from .errors import CapabilityError
from .keys import REGISTRY, join_key
from .object_store import MIB, ObjectBackend
from .posix import PosixBackend
from .settings import ObjectSettings

SCHEMA = "storage_probe.v1"
SUPPORTED, UNSUPPORTED, NOT_PROBED = "supported", "unsupported", "not_probed"
# S3's smallest multipart part (N059): a multipart-copy probe needs an object just over one part.
S3_MIN_PART_BYTES = 5 * MIB
POSIX_CAPABILITIES = ("atomic_replace", "append", "random_write")
OBJECT_CAPABILITIES = ("range_get", "multipart_copy", "list_v2", "read_after_write", "server_side_copy")


@dataclass(frozen=True, slots=True)
class Capability:
    status: str
    detail: str = ""


class CapabilityRecord:
    def __init__(
        self,
        backend: str,
        run_id: str,
        capabilities: dict[str, Capability],
        probed_at: str,
        process_id: str = "",
    ) -> None:
        self.backend = backend
        self.run_id = run_id
        self.process_id = process_id  # one record per process: processes of a run never share a key
        self.capabilities = capabilities
        self.probed_at = probed_at
        self.extra: dict[str, Any] = {}  # run facts the layer adds (for example the scratch tier)

    def status(self, name: str) -> Capability:
        if name not in self.capabilities:
            raise CapabilityError(name, self.backend, "unknown", "the backend defines no such capability")
        return self.capabilities[name]

    def require(self, name: str) -> None:
        cap = self.status(name)
        if cap.status != SUPPORTED:
            raise CapabilityError(name, self.backend, cap.status, cap.detail)

    def to_json(self, counters: dict[str, int] | None = None) -> bytes:
        doc: dict[str, Any] = {
            "schema": SCHEMA,
            "backend": self.backend,
            "run_id": self.run_id,
            "process_id": self.process_id,
            "probed_at": self.probed_at,
            "capabilities": {
                k: {"status": v.status, "detail": v.detail} for k, v in self.capabilities.items()
            },
            "counters": counters or {},
            **self.extra,
        }
        return json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")


def record_key(run_id: str, process_id: str) -> str:
    """`registry/storage/<run id>/<process id>.json`: several processes of one run (decision 92) each own one."""
    return join_key(REGISTRY, "storage", run_id, f"{process_id}.json")


def probe_base(run_id: str, process_id: str) -> str:
    """The probe prefix of one process; a process cleans only this prefix."""
    return join_key(REGISTRY, "probes", run_id, process_id)


def _run(check: Callable[[], str]) -> Capability:
    try:
        return Capability(SUPPORTED, check())
    except Exception as exc:  # a failed probe is a recorded fact, not a crash
        return Capability(UNSUPPORTED, f"{type(exc).__name__}: {exc}"[:300])


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def probe_posix(backend: PosixBackend, run_id: str, process_id: str) -> dict[str, Capability]:
    base = probe_base(run_id, process_id)

    def atomic_replace() -> str:
        key = f"{base}/replace"
        write_bytes(backend, key, b"first")
        write_bytes(backend, key, b"second")
        _expect(backend.read(key) == b"second", "the second write did not replace the first")
        return "write to a temporary name, fsync, os.replace"

    def append() -> str:
        path = backend.root.joinpath(*f"{base}/append".split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as f:
            f.write(b"ab")
        with open(path, "ab") as f:
            f.write(b"cd")
        _expect(path.read_bytes() == b"abcd", "append did not extend the file")
        return "open in append mode"

    def random_write() -> str:
        path = backend.root.joinpath(*f"{base}/random".split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"0123456789")
        with open(path, "r+b") as f:
            f.seek(4)
            f.write(b"XY")
        _expect(path.read_bytes() == b"0123XY6789", "an in-place write did not land")
        return "seek and write in place"

    try:
        return {
            name: _run(fn)
            for name, fn in (
                ("atomic_replace", atomic_replace),
                ("append", append),
                ("random_write", random_write),
            )
        }
    finally:
        _cleanup(backend, base)  # also when a probe raises something `_run` does not catch


def probe_object(
    backend: ObjectBackend, settings: ObjectSettings, run_id: str, process_id: str
) -> dict[str, Capability]:
    base = probe_base(run_id, process_id)
    flags = settings.probes
    caps: dict[str, Capability] = {}

    def range_get() -> str:
        key = f"{base}/range"
        data = bytes(range(16))
        write_bytes(backend, key, data)
        _expect(backend.read_range(key, 3, 7) == data[3:10], "a ranged read returned other bytes")
        return "GET with a Range header answered with Content-Range"

    def list_v2() -> str:
        keys = [f"{base}/list/{i}" for i in range(3)]
        for key in keys:
            write_bytes(backend, key, b"x")
        seen: list[str] = []
        token: str | None = None
        pages = 0
        while True:
            args: dict[str, Any] = {
                "Bucket": backend.bucket,
                "Prefix": backend._full(f"{base}/list/"),
                "MaxKeys": 2,
            }
            if token:
                args["ContinuationToken"] = token
            resp = backend._call("probe_list", functools.partial(backend.client.list_objects_v2, **args))
            pages += 1
            seen += [o["Key"] for o in resp.get("Contents", [])]
            token = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
            if token is None:
                break
        _expect(
            pages >= 2 and len(set(seen)) == 3,
            f"paging with MaxKeys=2 gave {pages} pages and {len(set(seen))} keys",
        )
        return f"ListObjectsV2 continuation token, {pages} pages for 3 keys"

    def read_after_write() -> str:
        key = f"{base}/raw"
        write_bytes(backend, key, b"v1")
        write_bytes(backend, key, b"v2")
        _expect(backend.read(key) == b"v2", "a read after an overwrite returned the old bytes")
        listed = [i.key for page in backend.list_pages(f"{base}") for i in page.items]
        _expect(key in listed, "a new key is not in the listing right after the write")
        backend.delete(key)
        _expect(backend.stat(key) is None, "a deleted key is still visible")
        return "overwrite, list and delete were visible at once"

    def server_side_copy() -> str:
        src, dst = f"{base}/copy-src", f"{base}/copy-dst"
        write_bytes(backend, src, b"copy me")
        backend.copy(src, dst)
        _expect(backend.read(dst) == b"copy me", "the copy differs from its source")
        return "CopyObject"

    def multipart_copy() -> str:
        src, dst = f"{base}/mpu-src", f"{base}/mpu-dst"
        pattern = bytes(range(256)) * (S3_MIN_PART_BYTES // 256 + 1)
        data = pattern[: S3_MIN_PART_BYTES + 1]
        write_bytes(backend, src, data)
        from boto3.s3.transfer import TransferConfig

        cfg = TransferConfig(
            multipart_threshold=S3_MIN_PART_BYTES, multipart_chunksize=S3_MIN_PART_BYTES, use_threads=False
        )
        source = {"Bucket": backend.bucket, "Key": backend._full(src)}
        backend._call(
            "probe_copy", lambda: backend.client.copy(source, backend.bucket, backend._full(dst), Config=cfg)
        )
        _expect(
            hashlib.sha256(backend.read(dst)).digest() == hashlib.sha256(data).digest(),
            "the multipart copy differs from its source",
        )
        head = backend._call(
            "probe_head", lambda: backend.client.head_object(Bucket=backend.bucket, Key=backend._full(dst))
        )
        etag = str(head.get("ETag", ""))
        _expect("-" in etag, f"the copy was not multipart (ETag {etag!r} has no part count)")
        return "UploadPartCopy, ETag carries a part count"

    plan: tuple[tuple[str, bool, Callable[[], str]], ...] = (
        ("range_get", flags.range_get, range_get),
        ("multipart_copy", flags.multipart_copy, multipart_copy),
        ("list_v2", flags.list_v2, list_v2),
        ("read_after_write", flags.read_after_write, read_after_write),
        (
            "server_side_copy",
            True,
            server_side_copy,
        ),  # no profile switch: always probed (docs/storage-backends.md)
    )
    try:
        for name, enabled, fn in plan:
            caps[name] = (
                _run(fn) if enabled else Capability(NOT_PROBED, "switched off by storage.object.probes")
            )
    finally:
        _cleanup(
            backend, base
        )  # also on a KeyboardInterrupt; a killed process leaves its prefix (documented)
    return caps


def _cleanup(backend: StorageBackend, base: str) -> None:
    for page in backend.list_pages(base):
        for item in page.items:
            backend.delete(item.key)


def run_probes(
    backend: StorageBackend, settings: ObjectSettings | None, run_id: str, process_id: str
) -> CapabilityRecord:
    """Probe the backend under this process's own prefix and return the record; the caller stores it under
    `registry/storage/<run id>/<process id>.json`."""
    if isinstance(backend, PosixBackend):
        caps = probe_posix(backend, run_id, process_id)
    elif isinstance(backend, ObjectBackend):
        if settings is None:
            raise CapabilityError("probe", backend.name, "unconfigured", "no object settings")
        caps = probe_object(backend, settings, run_id, process_id)
    else:
        raise CapabilityError(
            "probe", getattr(backend, "name", "?"), "unknown", "no probe exists for this backend"
        )
    return CapabilityRecord(backend.name, run_id, caps, datetime.now(UTC).isoformat(), process_id)
