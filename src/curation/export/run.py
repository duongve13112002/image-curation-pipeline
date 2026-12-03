"""Stage S9 `export` (docs/stages/S9-export.md): the manifests of a run, the report and `exports/latest.json`, built from the
current committed `decisions` and the export profile only (R-002, R-029). The pipeline never moves, copies or deletes an
image; this stage writes tables and two small JSON documents.

Storage (T-013 Q1 and Q2, decision 167):
- One global shard (`export`, `all`) committed with `shard_writer`: `<source_id>/manifest.<parquet|arrow>` per configured
  source and `report.json`. That commit is the resume truth: its stage hash includes export settings and purpose, its input
  digest binds every `decisions` shard read (id, attempt, stage hash, input digest, file checksums).
- Then the committed files are published by byte copy (`Storage.open_writer`, atomic per file) to
  `exports/<run_id>/<attempt_id>/<source_id>/manifest.<ext>` and `exports/<run_id>/<attempt_id>/report.json`, checked against the size and
  sha256 of its state entry, and `exports/latest.json` is written last (one atomic replace or PUT).
- A rerun whose inputs and export block are unchanged writes nothing, even under a new run id; `latest.json` keeps naming
  the run that built the export. A committed shard whose publishing is missing, partial or altered (killed after the
  commit, files deleted, a file of another size or SHA-256) is published again from the committed bytes, under the run that built it, without rebuilding."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import pyarrow as pa

from curation import aesthetic
from curation.aesthetic import AestheticConfigError
from curation.decision.errors import DecisionNotRun
from curation.decision.inputs import DecisionInputs, ShardRef, digest_parts
from curation.decision.run import committed_shards
from curation.decision.settings import DecisionSettings
from curation.decision.tables import COUNTS_FILE, DECISIONS_FILE, QUEUE_FILE
from curation.storage import ShardState, Storage, StorageError
from curation.storage.keys import validate_component
from curation.storage.state import MAX_STATE_BYTES, state_key

from .adopted import REPORT_KEY, StageStates, provenance
from .errors import ExportConfigError, ExportPublishError
from .manifest import build_manifest
from .report import build_report, report_bytes, report_text, source_report, warnings_of
from .settings import PROVENANCE_KEY, PURPOSE_KEY, ExportSettings

# protocol-bound: stage, shard, file and key names (contracts/README.md#manifest-s9) and the pointer's layout name
STAGE, SHARD = "export", "all"
REPORT_FILE = "report.json"
EXPORTS = "exports"
LATEST_KEY = f"{EXPORTS}/latest.json"
LATEST_LAYOUT = "exports_latest.v1"
# protocol-bound: maximum JSON report accepted by the S9 report parser
MAX_EXPORT_REPORT_BYTES = MAX_STATE_BYTES


@dataclass(frozen=True, slots=True)
class ExportSummary:
    status: str  # `done` (built now), `resumed` (nothing written), `republished` (copied again), `not_run`
    detail: str = ""
    latest: Mapping[str, Any] | None = None  # the `latest.json` document in force after the call
    report: Mapping[str, Any] | None = None

    def text(self) -> str:
        head = f"S9 export: {self.status}" + (f" ({self.detail})" if self.detail else "")
        lines = [head]
        if self.latest is not None:
            lines.append(f"  run {self.latest['run_id']}, attempt {self.latest['attempt_id']}")
        if self.report is not None:
            lines += report_text(self.report)
        return "\n".join(lines)


def aesthetic_parts(
    store: Storage, settings: ExportSettings, shards: Sequence[tuple[ShardRef, ShardState]]
) -> list[str]:
    """The input-digest parts of the `aesthetic_score` column (empty when it is off, so the digest is unchanged): the pinned
    head digest and every S2 embedding file the scores are computed from. The apply script's check (d) calls it too."""
    if settings.aesthetic is None:
        return []
    try:
        return aesthetic.digest_inputs(store, settings.aesthetic, shards)
    except AestheticConfigError as exc:
        raise ExportConfigError(str(exc)) from exc


def input_digest(
    shards: Sequence[tuple[ShardRef, ShardState]],
    adopted: Mapping[str, StageStates] | None = None,
    aesthetic_inputs: Sequence[str] = (),
) -> str:
    """The S9 input digest, the one formula S9 (`run_export`) and the apply script's check (d) both call. It hashes every
    `decisions` shard S9 reads, in listing order. Their stage hashes and input digests carry everything S8 read (profile
    keys, `vlm_calls`, verdicts), so nothing else needs binding here. `adopted` (what `adopted.collect` returns for a
    profile that lists stages in `runtime.adopt_stale_config`, T-ADOPTSTALE) is bound as its provenance counts only when
    non-empty: recomputing a stale shard changes the counts and rebuilds the manifest; without it the digest is the one
    of a run without the key."""
    parts: list[str] = []
    for ref, st in shards:
        parts += [ref.source_id, st.shard, st.attempt_id, st.stage_hash, st.input_digest]
        parts += [f"{f.key}\0{f.size}\0{f.sha256}" for f in st.files]
    if adopted:
        counts = json.dumps(provenance(adopted), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        parts += [REPORT_KEY, counts]
    parts += list(aesthetic_inputs)  # T-AESSCORE: empty when the column is off
    return digest_parts(STAGE, *parts)


def _key(state: ShardState, name: str) -> str:
    key = next((f.key for f in state.files if f.key.rpartition("/")[2] == name), None)
    if key is None:
        raise ExportPublishError(f"decisions shard {state.shard} lists no {name}")
    return key


def _build(
    store: Storage,
    settings: ExportSettings,
    dsettings: DecisionSettings,
    inputs: DecisionInputs,
    shards: Sequence[tuple[ShardRef, ShardState]],
    *,
    run_id: str,
    digest: str,
    adopted: Mapping[str, Mapping[str, Any]] | None = None,
    scores: Mapping[str, float] | None = None,
) -> ShardState:
    def load(item: tuple[ShardRef, ShardState]) -> tuple[pa.Table, dict[str, int], pa.Array]:
        _ref, st = item
        dec = store.read_table(st, _key(st, DECISIONS_FILE))
        counts = json.loads(store.read_listed(st, _key(st, COUNTS_FILE)))
        queue = store.read_table(st, _key(st, QUEUE_FILE))
        return dec, counts, queue["warnings"].combine_chunks()

    loaded = store.map_reads(load, list(shards))
    by_source: dict[str, list[tuple[str, pa.Table]]] = {s.id: [] for s in dsettings.sources}
    for (ref, st), (dec, _c, _q) in zip(shards, loaded, strict=True):
        if settings.purpose == "production" and any(
            value != dsettings.config_hash for value in dec["config_hash"].to_pylist()
        ):
            raise ExportPublishError(
                "production export refuses decisions from a different profile; rerun decide with this profile"
            )
        if ref.source_id not in by_source:
            raise ExportPublishError(
                f"decisions shard {st.shard} names source {ref.source_id!r}, not in input.sources"
            )
        by_source[ref.source_id].append((_key(st, DECISIONS_FILE), dec))
    manifests: dict[str, pa.Table] = {}
    sources: dict[str, dict[str, Any]] = {}
    generated = inputs.generated_concepts()
    for s in dsettings.sources:
        parts = by_source[s.id]
        manifest = build_manifest(
            s.id, [t for _, t in parts], settings, where=[k for k, _ in parts], scores=scores
        )
        if settings.provenance is not None or settings.purpose is not None:
            manifest = manifest.replace_schema_metadata(
                {
                    **(manifest.schema.metadata or {}),
                    **(
                        {PROVENANCE_KEY.encode(): settings.provenance.encode()} if settings.provenance else {}
                    ),
                    **({PURPOSE_KEY.encode(): settings.purpose.encode()} if settings.purpose else {}),
                }
            )
        cols = ("occurrence_id", "outcome", "reasons", "tags")
        decisions = (
            pa.concat_tables([t.select(cols) for _, t in parts])
            if parts
            else pa.table({c: pa.array([], t) for c, t in _empty_types().items()})
        )
        manifests[s.id] = manifest
        sources[s.id] = source_report(
            s.mode,
            decisions,
            manifest["remove"].combine_chunks(),
            manifest["uncertain"].combine_chunks(),
            manifest["generated_tags"].combine_chunks(),
            generated_concepts=sum(1 for sid, _ in generated if sid == s.id),
        )
    warnings = warnings_of(inputs.vlm_rows(), [c for _, c, _ in loaded], [q for _, _, q in loaded])
    report = build_report(
        run_id=run_id,
        stage_hash=settings.stage_hash,
        input_digest=digest,
        fmt=settings.format,
        sources=sources,
        warnings=warnings,
        review_budget_fraction=dsettings.review_budget_fraction,
        adopted=adopted,
        provenance=settings.provenance,
    )
    if settings.purpose is not None:
        report[PURPOSE_KEY] = settings.purpose
    encoded_report = report_bytes(report)
    if len(encoded_report) > MAX_EXPORT_REPORT_BYTES:
        raise ExportPublishError(f"export report exceeds {MAX_EXPORT_REPORT_BYTES} bytes")
    with store.shard_writer(STAGE, SHARD, settings.stage_hash, digest) as w:
        for sid, table in manifests.items():
            name = f"{validate_component(sid, what='source id')}/{settings.manifest_file}"
            if settings.format == "parquet":
                w.write_parquet(name, table)
            else:
                w.write_arrow(name, table)
        w.write_bytes(REPORT_FILE, encoded_report)
    return w.result


def _empty_types() -> dict[str, pa.DataType]:
    from curation.decision.tables import DECISIONS_SCHEMA

    return {c: DECISIONS_SCHEMA.field(c).type for c in ("occurrence_id", "outcome", "reasons", "tags")}


def _relative(state: ShardState, key: str) -> str:
    """The name of a committed file inside its attempt directory (`<source_id>/manifest.<ext>` or `report.json`)."""
    marker = f"/{state.attempt_id}/"
    if marker not in key:
        raise ExportPublishError(f"{key!r} is not a file of attempt {state.attempt_id}")
    return key.split(marker, 1)[1]


def _report_of(store: Storage, state: ShardState) -> dict[str, Any]:
    entry = next(f for f in state.files if _relative(state, f.key) == REPORT_FILE)
    if entry.size > MAX_EXPORT_REPORT_BYTES:
        raise ExportPublishError(f"export report exceeds {MAX_EXPORT_REPORT_BYTES} bytes")
    info = store.stat(entry.key)
    if info is None or info.size != entry.size:
        raise StorageError(f"{entry.key!r} does not match the size in its state file")
    block = store.settings.read.range_read_mb * 1024 * 1024
    data = bytearray()
    for offset in range(0, entry.size, block):
        length = min(block, entry.size - offset)
        chunk = store.backend.read_range(entry.key, offset, length)
        if len(chunk) != length:
            raise StorageError(f"{entry.key!r} has a short read")
        data.extend(chunk)
    if hashlib.sha256(data).hexdigest() != entry.sha256:
        raise StorageError(f"{entry.key!r} does not match the checksum in its state file")
    loaded: dict[str, Any] = json.loads(data)
    return loaded


def _latest_doc(state: ShardState, report: Mapping[str, Any]) -> dict[str, Any]:
    run = str(report["built_by_run"])
    files: dict[str, dict[str, Any]] = {}
    manifests: dict[str, str] = {}
    report_key = ""
    for f in state.files:
        rel = _relative(state, f.key)
        target = f"{EXPORTS}/{run}/{state.attempt_id}/{rel}"
        files[target] = {"size": f.size, "sha256": f.sha256}
        if rel == REPORT_FILE:
            report_key = target
        else:
            manifests[rel.split("/", 1)[0]] = target
    return {
        "layout": LATEST_LAYOUT,
        "run_id": run,
        "stage": STAGE,
        "shard": SHARD,
        "attempt_id": state.attempt_id,
        "stage_hash": state.stage_hash,
        "input_digest": state.input_digest,
        "format": report["format"],
        "manifests": dict(sorted(manifests.items())),
        "report": report_key,
        "files": dict(sorted(files.items())),
    }


def expected_latest(store: Any, state: ShardState) -> dict[str, Any]:
    """The pointer derived from the committed S9 shard and its size- and checksum-verified report.
    The apply script compares it with the published pointer to bind every key to the committed file entries."""
    return _latest_doc(state, _report_of(store, state))


def _current_latest(store: Storage, state: ShardState, want: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The `latest.json` in force when it names exactly this commit and every published file it lists exists with the
    size and SHA-256 of its state entry; otherwise None (publishing is missing, partial, altered in place or of another
    commit). File checksums are computed with bounded range reads. This checks the
    published view only; whether S9 must rebuild is decided by `resume_check` on the committed shard."""
    expected = (json.dumps(want, sort_keys=True, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    info = store.stat(LATEST_KEY)
    if info is None or info.size != len(expected):
        return None
    block = store.settings.read.range_read_mb * 1024 * 1024
    for offset in range(0, len(expected), block):
        length = min(block, len(expected) - offset)
        if store.backend.read_range(LATEST_KEY, offset, length) != expected[offset : offset + length]:
            return None
    for key, entry in want["files"].items():
        info = store.stat(key)
        if info is None or info.size != entry["size"]:
            return None
        digest = hashlib.sha256()
        for offset in range(0, entry["size"], block):
            length = min(block, entry["size"] - offset)
            data = store.backend.read_range(key, offset, length)
            if len(data) != length:
                return None
            digest.update(data)
        if digest.hexdigest() != entry["sha256"]:
            return None  # same size, other bytes: changed in place
    return want


def publish(store: Storage, state: ShardState) -> dict[str, Any]:
    """Copy the committed files of `state` to their `exports/` keys (each checked against its state entry), then write
    `latest.json` last. Returns the `latest.json` document."""
    target = state_key(STAGE, SHARD)
    with store.lease(), store.authority.claim("publish", target, state.attempt_id):
        if store.read_state(STAGE, SHARD) != state:
            raise ExportPublishError("cannot publish an obsolete export shard")
        return _publish_claimed(store, state, target)


def _publish_claimed(store: Storage, state: ShardState, claim_target: str) -> dict[str, Any]:
    report = _report_of(store, state)
    validate_component(str(report["built_by_run"]), what="run id")
    doc = _latest_doc(state, report)

    def copy(entry: Any) -> None:
        target = f"{EXPORTS}/{doc['run_id']}/{state.attempt_id}/{_relative(state, entry.key)}"
        writer = store.open_writer(target)
        writer.precondition = partial(store.authority.verify, claim_target)
        try:
            digest = hashlib.sha256()
            block = store.settings.read.range_read_mb * 1024 * 1024
            for offset in range(0, entry.size, block):
                length = min(block, entry.size - offset)
                data = store.backend.read_range(entry.key, offset, length)
                if len(data) != length:
                    raise ExportPublishError(f"{entry.key} has a short read")
                digest.update(data)
                writer.write(data)
            if digest.hexdigest() != entry.sha256:
                raise ExportPublishError(f"{entry.key} does not match its checksum")
            result = writer.commit()
        except BaseException:
            writer.abort()
            raise
        if result.size != entry.size or result.sha256 != entry.sha256:
            raise ExportPublishError(f"{target} was written with other bytes than {entry.key}")

    store.map_writes(copy, list(state.files))
    writer = store.open_writer(LATEST_KEY)
    writer.precondition = partial(store.authority.verify, claim_target)
    try:
        writer.write((json.dumps(doc, sort_keys=True, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        writer.commit()
    except BaseException:
        writer.abort()
        raise
    return doc


def run_export(
    store: Storage,
    settings: ExportSettings,
    dsettings: DecisionSettings,
    inputs: DecisionInputs,
    *,
    run_id: str,
    adopted: Mapping[str, StageStates] | None = None,
) -> ExportSummary:
    """S9 over the current committed `decisions`. `dsettings` and `inputs` are those of the S8 run (they decide which
    decisions shards are current); a missing or stale shard makes S9 `not_run` with the reason, and nothing is written.
    `adopted` is given only when the profile lists stages in `runtime.adopt_stale_config`: the states of those stages'
    current shards, counted into the report key `adopted_stale_config` and bound into the input digest."""
    if settings.purpose is None:
        raise ExportConfigError("export requires the effective profile purpose")
    if settings.purpose == "production" and (
        settings.config_hash is None or settings.config_hash != dsettings.config_hash
    ):
        raise ExportConfigError("production export requires decision settings from the same profile")
    validate_component(run_id, what="run id")
    try:
        shards = committed_shards(store, dsettings, inputs)
    except DecisionNotRun as exc:
        return ExportSummary("not_run", str(exc))
    loaded = None
    if settings.aesthetic is not None:  # verified on every call: a swapped or unbound file never resumes
        try:
            loaded = aesthetic.load_source(store.project_root, settings.aesthetic)
        except AestheticConfigError as exc:
            raise ExportConfigError(str(exc)) from exc
    digest = input_digest(shards, adopted, aesthetic_parts(store, settings, shards))
    counts = provenance(adopted) if adopted else None  # the report key; the digest binds the same counts
    verdict = store.resume_check(STAGE, SHARD, settings.stage_hash, digest)
    if verdict.done and verdict.state is not None:
        state = verdict.state
        report = _report_of(store, state)
        current = _current_latest(store, state, _latest_doc(state, report))
        if current is not None:
            return ExportSummary("resumed", latest=current, report=report)
        return ExportSummary("republished", latest=publish(store, state), report=report)
    scores: dict[str, float] | None = None
    if settings.aesthetic is not None and loaded is not None:
        try:
            scores = aesthetic.column_scores(store, settings.aesthetic, shards, loaded)
        except AestheticConfigError as exc:
            raise ExportConfigError(str(exc)) from exc
    state = _build(
        store,
        settings,
        dsettings,
        inputs,
        shards,
        run_id=run_id,
        digest=digest,
        adopted=counts,
        scores=scores,
    )
    return ExportSummary("done", latest=publish(store, state), report=_report_of(store, state))
