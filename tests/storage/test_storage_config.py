"""One override and one refusal per `storage.*` key and `runtime.resume` (the rows of the Configuration audit).

`OVERRIDES` proves a non-default value reaches `StorageSettings`; `REFUSALS` proves a wrong, missing or unfitted
value is refused with the key path. Behavioural effects (a key changing what the layer does) are tested next to
the code they steer, in the other test files; the audit table in the task file maps each key to its tests.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from curation.storage import StorageConfigError, StorageSettings
from storage_helpers import override, settings_of, storage_values


def both(root: Path) -> dict[str, Any]:
    """A block valid for either backend (both sub-blocks present), selected by `backend`."""
    return storage_values(root, backend="object")


# key, a valid non-default value, how to read it back from the settings
OVERRIDES: list[tuple[str, Any, Callable[[StorageSettings], Any]]] = [
    ("data_root", "somewhere/else", lambda s: s.data_root),
    ("object.endpoint_url", "https://store.example.invalid", lambda s: s.object.endpoint_url),  # type: ignore[union-attr]
    ("object.region", "eu-test-9", lambda s: s.object.region),  # type: ignore[union-attr]
    ("object.url_style", "virtual", lambda s: s.object.url_style),  # type: ignore[union-attr]
    ("object.credentials.key_file", ".secrets/other.json", lambda s: s.object.key_file),  # type: ignore[union-attr]
    ("object.tls.verify", False, lambda s: s.object.tls_verify),  # type: ignore[union-attr]
    ("object.tls.ca_bundle", "certs/ca.pem", lambda s: s.object.ca_bundle),  # type: ignore[union-attr]
    ("object.probes.range_get", False, lambda s: s.object.probes.range_get),  # type: ignore[union-attr]
    ("object.probes.multipart_copy", False, lambda s: s.object.probes.multipart_copy),  # type: ignore[union-attr]
    ("object.probes.list_v2", False, lambda s: s.object.probes.list_v2),  # type: ignore[union-attr]
    ("object.probes.read_after_write", False, lambda s: s.object.probes.read_after_write),  # type: ignore[union-attr]
    ("object.multipart.threshold_mb", 7, lambda s: s.object.multipart_threshold_mb),  # type: ignore[union-attr]
    ("object.multipart.part_mb", 8, lambda s: s.object.multipart_part_mb),  # type: ignore[union-attr]
    ("object.request_retries.max", 0, lambda s: s.object.retries_max),  # type: ignore[union-attr]
    ("object.request_retries.backoff_s", 1.5, lambda s: s.object.retries_backoff_s),  # type: ignore[union-attr]
    ("object.timeouts.connect_s", 2.5, lambda s: s.object.connect_timeout_s),  # type: ignore[union-attr]
    ("object.timeouts.read_s", 9, lambda s: s.object.read_timeout_s),  # type: ignore[union-attr]
    ("scratch.tier", "pvc_rwx", lambda s: s.scratch.tier),
    ("scratch.path", "elsewhere/scratch", lambda s: s.scratch.path),
    ("scratch.max_gb", 0.25, lambda s: s.scratch.max_gb),
    ("scratch.one_writer_per_file", False, lambda s: s.scratch.one_writer_per_file),
    ("scratch.claim_stale_s", 11, lambda s: s.scratch.claim_stale_s),
    ("scratch.claim_poll_s", 3, lambda s: s.scratch.claim_poll_s),
    ("read.parallel_reads", 2, lambda s: s.read.parallel_reads),
    ("read.prefetch_shards", 3, lambda s: s.read.prefetch_shards),
    ("read.range_read_mb", 4, lambda s: s.read.range_read_mb),
    ("read.cache", "direct", lambda s: s.read.cache),
    ("write.shard_target_mb", 128, lambda s: s.write.shard_target_mb),
    ("write.key_prefix_spread", "none", lambda s: s.write.key_prefix_spread),
    ("write.parallel_writes", 2, lambda s: s.write.parallel_writes),
    ("write.orphan_min_age_s", 5, lambda s: s.write.orphan_min_age_s),
]

POSIX_OVERRIDES: list[tuple[str, Any, Callable[[StorageSettings], Any]]] = [
    ("posix.replace_retries.max", 9, lambda s: s.posix.replace_retries_max),  # type: ignore[union-attr]
    ("posix.replace_retries.backoff_s", 0.75, lambda s: s.posix.replace_retries_backoff_s),  # type: ignore[union-attr]
    ("posix.filesystems", ["nfs", "ntfs"], lambda s: sorted(s.posix.filesystems)),  # type: ignore[union-attr]
]

REFUSALS: list[tuple[str, Any]] = [
    ("data_root", ""),
    ("data_root", "deploy_required"),
    ("data_root", 5),
    ("backend", "ftp"),
    ("capabilities", "assumed"),
    ("object.endpoint_url", "deploy_required"),
    ("object.region", ""),
    ("object.url_style", "dns"),
    ("object.credentials.key_file", "deploy_required"),
    ("object.tls.verify", "yes"),
    ("object.tls.ca_bundle", 5),
    ("object.probes.range_get", "true"),
    ("object.probes.multipart_copy", 1),
    ("object.probes.list_v2", None),
    ("object.probes.read_after_write", "no"),
    ("object.multipart.threshold_mb", 0),
    ("object.multipart.part_mb", 4),  # under the 5 MiB minimum part of S3
    ("object.multipart.part_mb", "fit_from_bench"),
    ("object.request_retries.max", -1),
    ("object.request_retries.max", "design_required"),
    ("object.request_retries.backoff_s", -0.1),
    ("object.timeouts.connect_s", 0),
    ("object.timeouts.read_s", "design_required"),
    ("posix.replace_retries.max", -1),
    ("posix.replace_retries.backoff_s", "design_required"),
    ("posix.filesystems", ["ntfs", "zfs"]),  # an unknown name (decision 713)
    ("posix.filesystems", ["NTFS"]),  # names are the profile's lower-case names, not volume labels
    ("posix.filesystems", []),
    ("posix.filesystems", "ntfs"),
    ("posix.filesystems", ["ntfs", "ntfs"]),
    ("scratch.tier", "nfs"),
    ("scratch.tier", "fit_from_bench"),
    ("scratch.path", "deploy_required"),
    ("scratch.max_gb", 0),
    ("scratch.max_gb", "deploy_required"),
    ("scratch.max_gb", float("inf")),
    ("scratch.evict", "fifo"),
    ("scratch.one_writer_per_file", "yes"),
    ("scratch.claim_stale_s", 0),
    ("scratch.claim_stale_s", "design_required"),
    ("scratch.claim_poll_s", 0),
    ("scratch.claim_poll_s", "design_required"),
    ("scratch.claim_poll_s", 6),  # above claim_stale_s (5 in the test profile)
    ("read.parallel_reads", 0),
    ("read.parallel_reads", "fit_from_bench"),
    ("read.prefetch_shards", 0),
    ("read.range_read_mb", True),
    ("read.cache", "memory"),
    ("write.commit", "direct"),
    ("write.shard_target_mb", 0),
    ("write.key_prefix_spread", "hash"),
    ("write.parallel_writes", 0),
    ("write.parallel_writes", "fit_from_bench"),
    ("write.orphan_min_age_s", 0),
    ("write.orphan_min_age_s", "design_required"),
]


@pytest.mark.parametrize(("key", "value", "read"), OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_a_non_default_value_reaches_the_settings(
    root: Path, key: str, value: Any, read: Callable[[StorageSettings], Any]
) -> None:
    values = override(both(root), key, value)
    settings = settings_of(values)  # backend 'object': the object block is read, so are the shared blocks
    assert read(settings) == value
    assert read(settings_of(both(root))) != value  # the helper's baseline differs, so the override is visible


@pytest.mark.parametrize(("key", "value", "read"), POSIX_OVERRIDES, ids=[o[0] for o in POSIX_OVERRIDES])
def test_a_non_default_posix_value_reaches_the_settings(
    root: Path, key: str, value: Any, read: Callable[[StorageSettings], Any]
) -> None:
    settings = settings_of(override(storage_values(root, backend="posix"), key, value))
    assert read(settings) == value


def test_backend_and_resume_are_selected_by_the_profile(root: Path) -> None:
    assert settings_of(storage_values(root, backend="posix")).backend == "posix"
    assert settings_of(storage_values(root, backend="object")).backend == "object"
    assert settings_of(storage_values(root), resume=False).resume is False
    assert settings_of(storage_values(root), resume=True).resume is True


@pytest.mark.parametrize(("key", "value"), REFUSALS, ids=[f"{k}={v!r}" for k, v in REFUSALS])
def test_a_wrong_or_unfitted_value_is_refused_with_its_key_path(root: Path, key: str, value: Any) -> None:
    backend = "posix" if key.startswith("posix.") else "object"
    values = override(storage_values(root, backend=backend), key, value)
    with pytest.raises(StorageConfigError) as info:
        settings_of(values)
    assert f"storage.{key}" in str(info.value) or key in ("backend", "capabilities", "data_root")


@pytest.mark.parametrize("resume", ["yes", 1, None, "fit_from_bench"])
def test_resume_must_be_a_boolean(root: Path, resume: Any) -> None:
    with pytest.raises(StorageConfigError, match="runtime.resume"):
        StorageSettings.from_values(storage_values(root), teardown_timeout_s=5, resume=resume)


def _all_keys(root: Path) -> list[str]:
    return sorted(
        {k for k, _, _ in OVERRIDES}
        | {k for k, _, _ in POSIX_OVERRIDES}
        | {"capabilities", "backend", "write.commit", "scratch.evict"}
    )


@pytest.mark.parametrize("key", [k for k in _all_keys(Path(".")) if k != "backend"])
def test_a_missing_key_is_refused_never_defaulted(root: Path, key: str) -> None:
    backend = "posix" if key.startswith("posix.") else "object"
    values = storage_values(root, backend=backend)
    cur = values
    parts = key.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    del cur[parts[-1]]
    with pytest.raises(StorageConfigError, match=key.split(".")[-1]):
        settings_of(values)


def test_a_missing_backend_is_refused(root: Path) -> None:
    values = storage_values(root)
    del values["backend"]
    with pytest.raises(StorageConfigError, match="storage.backend"):
        settings_of(values)


def test_only_the_selected_backends_block_is_read(root: Path) -> None:
    posix_only = storage_values(root, backend="posix")
    del posix_only["object"]
    assert settings_of(posix_only).object is None
    object_only = storage_values(root, backend="object")
    del object_only["posix"]
    assert settings_of(object_only).posix is None
    # a block that is read is validated, a block that is not read is not
    bad_unused = override(storage_values(root, backend="posix"), "object.region", "")
    assert settings_of(bad_unused).backend == "posix"


def test_a_sentinel_object_is_refused_like_its_text(root: Path) -> None:
    from curation.profile import Sentinel

    values = override(storage_values(root), "read.parallel_reads", Sentinel("fit_from_bench"))
    with pytest.raises(StorageConfigError, match="storage.read.parallel_reads"):
        settings_of(values)


def test_a_pvc_rwx_scratch_needs_one_writer_per_file_and_the_tier_is_recorded(root: Path) -> None:
    base = override(storage_values(root), "scratch.tier", "pvc_rwx")
    assert settings_of(base).scratch.tier == "pvc_rwx"
    with pytest.raises(StorageConfigError, match="one_writer_per_file must be true for tier pvc_rwx"):
        settings_of(override(base, "scratch.one_writer_per_file", False))
    # node-local scratch has no such need
    assert (
        settings_of(override(storage_values(root), "scratch.one_writer_per_file", False)).scratch.tier
        == "node_local"
    )
