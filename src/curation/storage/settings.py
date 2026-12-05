"""Validated storage settings: the `storage` block of the profile and `runtime.resume`, as immutable values.

Nothing here has a default: a missing key, a sentinel (`fit_from_bench`, `design_required`, ...) or a value of
the wrong type is refused with the key path (AGENTS.md section 5). The block of the backend that is not
selected is not read.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.enums import POSIX_FILESYSTEMS
from curation.profile.sentinels import SENTINEL_NAMES
from curation.profile.waits import local_interval

from .errors import StorageConfigError

# S3 refuses multipart parts under 5 MiB (N059); the profile may not ask for less on the object backend.
S3_MIN_PART_MB = 5
# The tier names and eviction policy the profile schema allows (contracts/README.md).
BACKENDS = ("posix", "object")
URL_STYLES = ("path", "virtual")
READ_CACHES = ("scratch", "direct")
SPREADS = ("shard_id", "none")


def _need(block: Mapping[str, Any], path: str, name: str) -> Any:
    if not isinstance(block, Mapping) or name not in block:
        raise StorageConfigError(f"{path}.{name} is missing from the profile")
    return block[name]


def _int(block: Mapping[str, Any], path: str, name: str, *, minimum: int) -> int:
    value = _need(block, path, name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise StorageConfigError(f"{path}.{name} must be an integer, got {value!r} (an unfitted sentinel?)")
    if value < minimum:
        raise StorageConfigError(f"{path}.{name} must be at least {minimum}, got {value}")
    return value


def _num(block: Mapping[str, Any], path: str, name: str, *, minimum: float, open_: bool) -> float:
    value = _need(block, path, name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StorageConfigError(f"{path}.{name} must be a number, got {value!r} (an unfitted sentinel?)")
    if value != value or value in (float("inf"), float("-inf")):
        raise StorageConfigError(f"{path}.{name} must be finite")
    if value < minimum or (open_ and value <= minimum):
        bound = f"greater than {minimum}" if open_ else f"at least {minimum}"
        raise StorageConfigError(f"{path}.{name} must be {bound}, got {value}")
    return float(value)


def _bool(block: Mapping[str, Any], path: str, name: str) -> bool:
    value = _need(block, path, name)
    if not isinstance(value, bool):
        raise StorageConfigError(f"{path}.{name} must be true or false, got {value!r}")
    return value


def _text(block: Mapping[str, Any], path: str, name: str, *, nullable: bool = False) -> str | None:
    value = _need(block, path, name)
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip():
        raise StorageConfigError(f"{path}.{name} must be a non-empty string, got {value!r}")
    if value in SENTINEL_NAMES:
        raise StorageConfigError(f"{path}.{name} is still the sentinel {value!r}; set a real value")
    return value


def _enum(block: Mapping[str, Any], path: str, name: str, allowed: tuple[str, ...]) -> str:
    value = _need(block, path, name)
    if value not in allowed:
        raise StorageConfigError(f"{path}.{name} must be one of {', '.join(allowed)}, got {value!r}")
    assert isinstance(value, str)
    return value


@dataclass(frozen=True, slots=True)
class ProbeFlags:
    range_get: bool
    multipart_copy: bool
    list_v2: bool
    read_after_write: bool


@dataclass(frozen=True, slots=True)
class ObjectSettings:
    endpoint_url: str
    region: str
    url_style: str
    key_file: str
    tls_verify: bool
    ca_bundle: str | None
    probes: ProbeFlags
    multipart_threshold_mb: int
    multipart_part_mb: int
    retries_max: int
    retries_backoff_s: float
    connect_timeout_s: float
    read_timeout_s: float


@dataclass(frozen=True, slots=True)
class PosixSettings:
    replace_retries_max: int
    replace_retries_backoff_s: float
    filesystems: frozenset[str]  # names from POSIX_FILESYSTEMS an anchored write accepts (decision 713)


@dataclass(frozen=True, slots=True)
class ScratchSettings:
    tier: str
    path: str
    max_gb: float
    evict: str
    one_writer_per_file: bool
    claim_stale_s: float
    claim_poll_s: float


@dataclass(frozen=True, slots=True)
class ReadSettings:
    parallel_reads: int
    prefetch_shards: int
    range_read_mb: int
    cache: str


@dataclass(frozen=True, slots=True)
class WriteSettings:
    commit: str
    shard_target_mb: int
    key_prefix_spread: str
    parallel_writes: int
    orphan_min_age_s: float


@dataclass(frozen=True, slots=True)
class StorageSettings:
    map_timeout_s: float
    claim_lease_s: float  # wall-clock age from claim creation after which another host may recover it
    teardown_timeout_s: float
    data_root: str
    backend: str
    capabilities: str
    object: ObjectSettings | None
    posix: PosixSettings | None
    scratch: ScratchSettings
    read: ReadSettings
    write: WriteSettings
    resume: bool

    @classmethod
    def from_values(
        cls, storage: Mapping[str, Any], *, resume: Any, teardown_timeout_s: Any = None
    ) -> StorageSettings:
        """Validate the `storage` mapping and the `runtime.resume` value; raise on the first problem."""
        p = "storage"
        backend = _enum(storage, p, "backend", BACKENDS)
        if not isinstance(resume, bool):
            raise StorageConfigError(f"runtime.resume must be true or false, got {resume!r}")
        if _text(storage, p, "capabilities") != "probed_at_start":
            raise StorageConfigError("storage.capabilities must be 'probed_at_start'")
        obj = _object(_need(storage, p, "object")) if backend == "object" else None
        posix = _posix(_need(storage, p, "posix")) if backend == "posix" else None
        scratch = _need(storage, p, "scratch")
        read = _need(storage, p, "read")
        write = _need(storage, p, "write")
        if (
            _enum(scratch, "storage.scratch", "tier", ("node_local", "pvc_rwx")) == "pvc_rwx"
            and _bool(scratch, "storage.scratch", "one_writer_per_file") is False
        ):
            raise StorageConfigError(
                "storage.scratch.one_writer_per_file must be true for tier pvc_rwx: the folder is shared "
                "between nodes, so two nodes would fill the same file (N091: weak coherence between clients)"
            )
        stale = _num(scratch, "storage.scratch", "claim_stale_s", minimum=0, open_=True)
        poll = _num(scratch, "storage.scratch", "claim_poll_s", minimum=0, open_=True)
        if poll > stale:
            raise StorageConfigError(
                f"storage.scratch.claim_poll_s ({poll}) must not exceed storage.scratch.claim_stale_s ({stale}): "
                "a waiter would look at a claim less often than it can be taken over"
            )
        return cls(
            teardown_timeout_s=local_interval(
                teardown_timeout_s, "runtime.teardown_timeout_s", StorageConfigError
            ),
            map_timeout_s=local_interval(
                storage.get("map_timeout_s"), "storage.map_timeout_s", StorageConfigError
            ),
            claim_lease_s=_num(storage, p, "claim_lease_s", minimum=0, open_=True),
            data_root=str(_text(storage, p, "data_root")),
            backend=backend,
            capabilities="probed_at_start",
            object=obj,
            posix=posix,
            scratch=ScratchSettings(
                tier=_enum(scratch, "storage.scratch", "tier", ("node_local", "pvc_rwx")),
                path=str(_text(scratch, "storage.scratch", "path")),
                max_gb=_num(scratch, "storage.scratch", "max_gb", minimum=0, open_=True),
                evict=_enum(scratch, "storage.scratch", "evict", ("lru",)),
                one_writer_per_file=_bool(scratch, "storage.scratch", "one_writer_per_file"),
                claim_stale_s=stale,
                claim_poll_s=poll,
            ),
            read=ReadSettings(
                parallel_reads=_int(read, "storage.read", "parallel_reads", minimum=1),
                prefetch_shards=_int(read, "storage.read", "prefetch_shards", minimum=1),
                range_read_mb=_int(read, "storage.read", "range_read_mb", minimum=1),
                cache=_enum(read, "storage.read", "cache", READ_CACHES),
            ),
            write=WriteSettings(
                commit=_enum(write, "storage.write", "commit", ("manifest_last",)),
                shard_target_mb=_int(write, "storage.write", "shard_target_mb", minimum=1),
                key_prefix_spread=_enum(write, "storage.write", "key_prefix_spread", SPREADS),
                parallel_writes=_int(write, "storage.write", "parallel_writes", minimum=1),
                orphan_min_age_s=_num(write, "storage.write", "orphan_min_age_s", minimum=0, open_=True),
            ),
            resume=resume,
        )

    @classmethod
    def from_config(cls, config: Any) -> StorageSettings:
        """Read the settings from a loaded profile (`curation.profile.Config`)."""
        from curation.profile import (
            thaw,
        )  # local import: the profile package stays optional for plain-dict use

        return cls.from_values(
            thaw(config.get("storage")),
            resume=config.get("runtime.resume"),
            teardown_timeout_s=config.get("runtime.teardown_timeout_s"),
        )


def _posix(block: Mapping[str, Any]) -> PosixSettings:
    retries = _need(block, "storage.posix", "replace_retries")
    path = "storage.posix.replace_retries"
    return PosixSettings(
        replace_retries_max=_int(retries, path, "max", minimum=0),
        replace_retries_backoff_s=_num(retries, path, "backoff_s", minimum=0, open_=False),
        filesystems=_filesystems(_need(block, "storage.posix", "filesystems")),
    )


def _filesystems(value: Any) -> frozenset[str]:
    """`storage.posix.filesystems`: a non-empty list of distinct names from POSIX_FILESYSTEMS (no default)."""
    path = "storage.posix.filesystems"
    if not isinstance(value, (list, tuple)) or not value:
        raise StorageConfigError(f"{path} must be a non-empty list of filesystem names, got {value!r}")
    unknown = [name for name in value if name not in POSIX_FILESYSTEMS]
    if unknown:
        raise StorageConfigError(
            f"{path} names {unknown!r}, which are not filesystems the anchored writes know; use names from "
            f"{', '.join(POSIX_FILESYSTEMS)}"
        )
    if len(set(value)) != len(value):
        raise StorageConfigError(f"{path} lists a filesystem twice: {value!r}")
    return frozenset(value)


def _object(block: Mapping[str, Any]) -> ObjectSettings:
    p = "storage.object"
    tls = _need(block, p, "tls")
    probes = _need(block, p, "probes")
    multipart = _need(block, p, "multipart")
    retries = _need(block, p, "request_retries")
    timeouts = _need(block, p, "timeouts")
    credentials = _need(block, p, "credentials")
    part_mb = _int(multipart, f"{p}.multipart", "part_mb", minimum=S3_MIN_PART_MB)
    return ObjectSettings(
        endpoint_url=str(_text(block, p, "endpoint_url")),
        region=str(_text(block, p, "region")),
        url_style=_enum(block, p, "url_style", URL_STYLES),
        key_file=str(_text(credentials, f"{p}.credentials", "key_file")),
        tls_verify=_bool(tls, f"{p}.tls", "verify"),
        ca_bundle=_text(tls, f"{p}.tls", "ca_bundle", nullable=True),
        probes=ProbeFlags(
            range_get=_bool(probes, f"{p}.probes", "range_get"),
            multipart_copy=_bool(probes, f"{p}.probes", "multipart_copy"),
            list_v2=_bool(probes, f"{p}.probes", "list_v2"),
            read_after_write=_bool(probes, f"{p}.probes", "read_after_write"),
        ),
        multipart_threshold_mb=_int(multipart, f"{p}.multipart", "threshold_mb", minimum=1),
        multipart_part_mb=part_mb,
        retries_max=_int(retries, f"{p}.request_retries", "max", minimum=0),
        retries_backoff_s=_num(retries, f"{p}.request_retries", "backoff_s", minimum=0, open_=False),
        connect_timeout_s=_num(timeouts, f"{p}.timeouts", "connect_s", minimum=0, open_=True),
        read_timeout_s=_num(timeouts, f"{p}.timeouts", "read_s", minimum=0, open_=True),
    )
