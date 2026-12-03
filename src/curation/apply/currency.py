"""Is the manifest the current S9 export of the current profile? (T-013b Q1, PM decision pending user review.)

(a) the manifest bytes have the size and sha256 that `exports/latest.json` lists for the source;
(b) `latest.json`'s stage hash is the S9 stage hash of the current profile's export block;
(c) `latest.json` equals the document S9 derives from the committed `export/all` state (`expected_latest`): attempt,
    hashes, every manifest key and every published size and sha256 are bound to the committed file entries (F4);
(d) when the caller passes the S8 settings and inputs, the current committed `decisions` shards hash to
    `latest.json`'s input digest (`committed_shards` + `input_digest` with the caller's `S8Check.adopted`, the functions
    and provenance S9 itself uses).
Delete mode refuses to run without (d). The manifest is read only through `curation.export.read_manifest`.

The manifest's `config_hash` is the hash of the whole profile of the S8 run that wrote each decision, so it changes
with any key (an `apply.*` key included) and a manifest can hold decisions of several S8 runs after a partial rerun;
its distinct values are reported, not compared (deviation from the Step 0 wording, docs/implementation-notes.md).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import pyarrow as pa

from curation.decision import DecisionError, DecisionInputs, DecisionSettings
from curation.decision.run import committed_shards
from curation.export import LATEST_KEY, read_manifest
from curation.export.adopted import StageStates
from curation.export.errors import ExportConfigError, ExportPublishError, ManifestError
from curation.export.run import (
    LATEST_LAYOUT,
    SHARD,
    STAGE,
    aesthetic_parts,
    expected_latest,
    input_digest,
)
from curation.storage import ObjectInfo, ShardState, Storage
from curation.storage.errors import StorageError

from .errors import ApplyRefused
from .settings import ApplySettings

_REBUILD = "rerun `decide` (S9) and plan again"


@dataclass(frozen=True, slots=True)
class S8Check:
    """What check (d) needs: the settings and inputs of the S8 run, as the composition root builds them."""

    settings: DecisionSettings
    inputs: DecisionInputs
    # `export.adopted.collect(...)` of the same profile, given when it lists `runtime.adopt_stale_config` stages: S9 binds
    # the provenance counts into its input digest, so check (d) must hash the same inputs (T-ADOPTSTALE F1)
    adopted: Mapping[str, StageStates] | None = None


@dataclass(slots=True)
class CurrentExport:
    latest: Mapping[str, Any]
    manifests: dict[str, pa.Table]  # by source id, in source order
    manifest_sha256: dict[str, str]
    checks: dict[str, str] = field(default_factory=dict)
    config_hashes: dict[str, list[str]] = field(default_factory=dict)
    run_ids: dict[str, list[str]] = field(default_factory=dict)


class ExportStore(Protocol):
    """What the checks read: a `Storage`, or the command's `readonly.ReadOnlyExport` (no probes, no records)."""

    @property
    def backend(self) -> Any: ...

    # `expected_latest` reads the report in `settings.read.range_read_mb` ranges through `backend.read_range`
    @property
    def settings(self) -> Any: ...

    def stat(self, key: str) -> ObjectInfo | None: ...

    def read_state(self, stage: str, shard: str) -> ShardState | None: ...

    def read_listed(self, state: ShardState, key: str) -> bytes: ...


def _read_latest(store: ExportStore) -> Mapping[str, Any]:
    if store.stat(LATEST_KEY) is None:
        raise ApplyRefused(f"no {LATEST_KEY} under the data root: no S9 export exists; run `decide` first")
    try:
        doc = json.loads(store.backend.read(LATEST_KEY))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ApplyRefused(f"{LATEST_KEY} cannot be parsed ({exc}); {_REBUILD}") from exc
    if not isinstance(doc, dict) or doc.get("layout") != LATEST_LAYOUT:
        raise ApplyRefused(f"{LATEST_KEY} is not layout {LATEST_LAYOUT}; {_REBUILD}")
    return doc


def check_current(
    store: ExportStore,
    settings: ApplySettings,
    *,
    source_ids: Sequence[str] | None = None,
    manifest_bytes: bytes | None = None,
    s8: S8Check | None = None,
) -> CurrentExport:
    """Run checks (a) to (d) and read the manifests through the S9 reader. `manifest_bytes` (a file the user named)
    must be byte-equal to the manifest `latest.json` lists for one source; it then selects that source."""
    latest = _read_latest(store)
    checks: dict[str, str] = {}
    state = store.read_state(STAGE, SHARD)
    if state is None:
        raise ApplyRefused(f"there is no committed S9 shard ({STAGE}/{SHARD}); {_REBUILD}")
    try:
        # the report is read in bounded ranges and checked against the state; an oversize or corrupt legacy report
        # raises ExportPublishError, which is refused like an unreadable shard
        want = expected_latest(store, state)
    except (StorageError, ExportPublishError) as exc:
        raise ApplyRefused(f"the committed S9 shard cannot be read back ({exc}); {_REBUILD}") from exc
    if latest != want:
        # binds attempt, stage hash, input digest, every manifest key and every published size and sha256 to the
        # committed file entries (F4): an altered manifest with an altered checksum in latest.json is refused here
        raise ApplyRefused(
            f"{LATEST_KEY} does not name the committed S9 shard ({STAGE}/{SHARD}) exactly (attempt, hashes or the "
            f"size and sha256 of a published file differ from the state); {_REBUILD}"
        )
    checks["c_committed_shard"] = "passed"
    if state.stage_hash != settings.export.stage_hash:
        raise ApplyRefused(
            "the export block of the profile changed since S9 built the published manifests "
            f"(committed stage hash {state.stage_hash!r}, profile {settings.export.stage_hash!r}); {_REBUILD}"
        )
    checks["b_export_stage_hash"] = "passed"
    if s8 is not None:
        if not isinstance(store, Storage):
            raise ApplyRefused("check (d) needs the storage layer (`Storage`), not a read-only view")
        try:
            shards = committed_shards(store, s8.settings, s8.inputs)
            digest = input_digest(shards, s8.adopted, aesthetic_parts(store, settings.export, shards))
        except (
            DecisionError,
            StorageError,
            ExportConfigError,
        ) as exc:  # not run, other inputs, a population or state file that cannot be read
            raise ApplyRefused(f"the S8 decisions are not current ({exc}); {_REBUILD}") from exc
        if digest != latest.get("input_digest"):
            raise ApplyRefused(
                f"the current S8 decisions are not the ones S9 published (input digest {digest!r}, latest.json "
                f"{latest.get('input_digest')!r}); {_REBUILD}"
            )
        checks["d_decisions_current"] = "passed"
    else:
        if settings.remove_mode == "delete":
            raise ApplyRefused(
                "apply.remove_mode is delete, which needs check (d): the caller must pass the S8 settings and inputs "
                "so the decisions are proven current before any file is deleted"
            )
        checks["d_decisions_current"] = "not_run: the caller passed no S8 settings and inputs"
    manifests_doc = latest.get("manifests")
    files_doc = latest.get("files")
    if not isinstance(manifests_doc, Mapping) or not isinstance(files_doc, Mapping):
        raise ApplyRefused(f"{LATEST_KEY} lists no manifests; {_REBUILD}")
    wanted = _select(manifests_doc, files_doc, settings, source_ids, manifest_bytes)
    out = CurrentExport(latest=latest, manifests={}, manifest_sha256={}, checks=checks)
    for sid in wanted:
        key = str(manifests_doc[sid])
        entry = files_doc.get(key)
        data = store.backend.read(key) if store.stat(key) is not None else None
        if not isinstance(entry, Mapping) or data is None:
            raise ApplyRefused(f"the manifest {key} of source {sid!r} is missing; {_REBUILD}")
        sha = hashlib.sha256(data).hexdigest()
        if len(data) != entry.get("size") or sha != entry.get("sha256"):
            raise ApplyRefused(
                f"the manifest {key} of source {sid!r} is not the published one (size or sha256 differ from "
                f"{LATEST_KEY}); {_REBUILD}"
            )
        try:
            table = read_manifest(data, name=key)
        except ManifestError as exc:
            raise ApplyRefused(str(exc)) from exc
        if "content_id" not in table.column_names:
            raise ApplyRefused(
                f"the manifest {key} has no content_id column, which the apply script needs to see a source that "
                "changed after the manifest was written: add content_id to export.extra_columns and rerun `decide`"
            )
        out.manifests[sid] = table
        out.manifest_sha256[sid] = "sha256:" + sha
        for col, sink in (("config_hash", out.config_hashes), ("run_id", out.run_ids)):
            if col in table.column_names:
                sink[sid] = sorted({str(v) for v in table[col].to_pylist()})
    checks["a_manifest_bytes"] = "passed"
    return out


def _select(
    manifests: Mapping[str, Any],
    files: Mapping[str, Any],
    settings: ApplySettings,
    source_ids: Sequence[str] | None,
    manifest_bytes: bytes | None,
) -> list[str]:
    if manifest_bytes is not None:
        sha = hashlib.sha256(manifest_bytes).hexdigest()
        hits = [
            sid
            for sid, key in manifests.items()
            if isinstance(files.get(key), Mapping) and files[key].get("sha256") == sha
        ]
        if not hits:
            raise ApplyRefused(
                f"the given manifest is not one of the manifests {LATEST_KEY} publishes (stale or altered); {_REBUILD}"
            )
        chosen = list(dict.fromkeys(source_ids)) if source_ids else hits[:1]
        if any(sid not in hits for sid in chosen):
            raise ApplyRefused(
                f"the given manifest belongs to source(s) {hits!r}, not to {list(source_ids or ())}"
            )
    elif source_ids:
        missing = [s for s in source_ids if s not in manifests]
        if missing:
            raise ApplyRefused(f"{LATEST_KEY} has no manifest for source(s) {missing}")
        chosen = list(dict.fromkeys(source_ids))
    else:
        chosen = sorted(manifests)
    for sid in chosen:
        settings.source(sid)  # refuses a source the profile does not configure
    return chosen
