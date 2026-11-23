"""Bind a fitted aesthetic head to the tower and embedding settings that made its vectors (decision 352).

A head fitted on one dataset's embeddings may score another dataset's embeddings only when both tables were made by
the same tower artifacts and the same vector-changing settings, the identity the embed stage already uses
(`embedding_stage_config` and the pinned artifacts). The scored side is proven by its embedding shard states, never
by a declaration. Key names below are protocol-bound (the head record, the shard state and the run metadata).

Trust boundary: `binding_sha256` covers only `tower_binding`. `fit_binding_source` and `fit_dataset_sha256` are
fit-time claims recorded by `fit_cli`; scoring checks their shape (a known source, a 64-hex digest) but cannot prove
them, so a head file edited by hand would carry the edited values into the evidence. The digest lives in the same
file and is no defence against whoever edits it.

T-RESID: a head fitted now also carries `fit_claims_sha256`, the digest of those claims together with `binding_sha256`;
scoring recomputes it when the column is present, so an accidental edit of a claim is refused. It is no proof against a
deliberate edit (the digest sits in the same file), and a head without the column (older heads) scores as before.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .locking import file_digest
from .storage import check_readable_embedding

# Protocol-bound: the columns a head record gains with the binding (absent from older records).
BINDING_COLUMNS = ("tower_binding", "binding_sha256", "fit_dataset_sha256", "fit_binding_source")
# Protocol-bound (T-RESID): the optional column over the fit-time claims; absent from heads fitted before it.
CLAIMS_COLUMN = "fit_claims_sha256"
# Protocol-bound: how the fit-side table was proven (`shards`: its shard states; `declared`: profile pins only).
SOURCES = ("shards", "declared")
# Protocol-bound: the evidence block `run["head_binding"]` of a cross-dataset score table.
EVIDENCE_KEYS = (
    "head_sha256",
    "fit_embedding_sha256",
    "fit_dataset_sha256",
    "fit_profile_sha256",
    "scored_embedding_sha256",
    "scored_dataset_sha256",
    "binding_sha256",
    "fit_binding_source",
)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_STATE_NAME = re.compile(r"[0-9]{8}\.json")
_HEAD_SETTINGS = ("seed", "epochs", "learning_rate", "batch_size")  # the profile's `head` section


def stored_type_name(table: pa.Table) -> str:
    """Name of the ACTUAL element type of the embedding column (a profile's `storage_dtype` can disagree with it)."""
    return str(np.dtype(check_readable_embedding(table).to_pandas_dtype()).name)


def tower_binding(profile: dict[str, Any], table: pa.Table) -> dict[str, Any]:
    """The identity of the tower that made `table`: pinned artifacts and vector-changing settings."""
    # Imported here, not at module level: `embed_cli` needs torch, and the evidence readers (`score_table`,
    # `evaluate_cli`) import this module on the torch-free CPU profile.
    from .embed_cli import embedding_stage_config

    cfg = profile["embedding"]
    entries = [
        entry
        for entry in profile["artifacts"]
        if entry["category"] == "model" and entry["id"] in cfg["artifact_ids"]
    ]
    if len(entries) != len(cfg["artifact_ids"]):
        raise ValueError("tower artifact bindings are incomplete")
    config = embedding_stage_config(profile)
    config["storage_dtype"] = stored_type_name(table)
    return {
        "artifacts": [{"id": x["id"], "revision": x["revision"], "sha256": x["sha256"]} for x in entries],
        "config": config,
    }


def canonical(binding: dict[str, Any]) -> bytes:
    """The one byte form of a binding: sorted keys, no whitespace."""
    return json.dumps(binding, sort_keys=True, separators=(",", ":")).encode("utf-8")


def binding_digest(binding: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(binding)).hexdigest()


def first_difference(fit: dict[str, Any], scored: dict[str, Any]) -> str | None:
    """Name the first part of two bindings that differs, or None when they are equal."""
    if fit.get("artifacts") != scored["artifacts"]:
        return "tower artifacts differ (id, revision or file hash)"
    fit_config, scored_config = fit.get("config"), scored["config"]
    if not isinstance(fit_config, dict):
        return "head binding config is invalid"
    for key in sorted(set(fit_config) | set(scored_config)):
        if fit_config.get(key) != scored_config.get(key):
            return f"embedding setting {key} differs"
    return None if fit == scored else "head binding has unexpected keys"


def shard_mismatch(
    shard_root: Path, table: pa.Table, binding: dict[str, Any], dataset_sha256: str, chunk: int
) -> str | None:
    """None when current-format embedding shard states prove `table`; else the first reason they do not.

    Proof: states 0..n-1 are regular files of the embed stage whose artifacts and settings equal `binding`, whose
    dataset digest is `dataset_sha256`, whose shard tables match `output_sha256`, and whose concatenation equals
    `table`. A table that only carries a digest (a copy, a cast, a legacy table without `config`) is not proven.
    """
    if shard_root.is_symlink() or not shard_root.is_dir():
        return "embedding shard directory is missing or linked"
    states = sorted(path for path in shard_root.iterdir() if _STATE_NAME.fullmatch(path.name))
    if not states:
        return "no embedding shard state exists"
    config = binding["config"]
    tables: list[pa.Table] = []
    for index, state_path in enumerate(states):
        table_path = state_path.with_suffix(".parquet")
        if state_path.name != f"{index:08d}.json":
            return "embedding shard states are not numbered from 0 without gaps"
        if state_path.is_symlink() or table_path.is_symlink() or not table_path.is_file():
            return "embedding shard is linked or lacks its table"
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except ValueError:
            return "embedding shard state is not valid JSON"
        if not isinstance(state, dict) or not isinstance(state.get("config"), dict):
            return "embedding shard state predates recorded settings"
        if state.get("stage") != "embed" or state.get("shard") != index:
            return "embedding shard state is not the embed stage's shard"
        if state.get("artifacts") != binding["artifacts"]:
            return "embedding shard artifacts differ from the tower binding"
        if state["config"] != {**config, "storage_dtype": state["config"].get("storage_dtype")} or (
            state["config"].get("storage_dtype") != state.get("storage_dtype")
        ):
            return "embedding shard settings differ from the tower binding"
        if state["config"]["storage_dtype"] != config["storage_dtype"]:
            return "embedding shard stored type differs from the tower binding"
        if state.get("dataset_sha256") != dataset_sha256:
            return "embedding shard dataset digest differs from the scored dataset table"
        if state.get("output_sha256") != file_digest(table_path, chunk):
            return "embedding shard table does not match its recorded digest"
        tables.append(pq.read_table(table_path))
    if not pa.concat_tables(tables).equals(table):
        return "embedding shards do not concatenate to the embedding table"
    return None


def _shard_root(profile: dict[str, Any]) -> Path:
    """The configured embedding shard directory; a profile without it is refused (no default, no fallback)."""
    paths = profile.get("paths")
    if not isinstance(paths, dict) or "embedding_shards" not in paths:
        raise ValueError("profile paths.embedding_shards is missing")
    return Path(paths["embedding_shards"])


def claims_digest(binding_sha256: str, fit_dataset_sha256: str, fit_binding_source: str) -> str:
    """SHA-256 of the canonical JSON (sorted keys, compact separators, UTF-8) of the three fit-time claims."""
    claims = {
        "binding_sha256": binding_sha256,
        "fit_binding_source": fit_binding_source,
        "fit_dataset_sha256": fit_dataset_sha256,
    }
    return hashlib.sha256(
        json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def fit_columns(profile: dict[str, Any], table: pa.Table, dataset_sha256: str, chunk: int) -> dict[str, str]:
    """The binding columns a new head record carries; `shards` only when the fit table is proven (see module doc)."""
    binding = tower_binding(profile, table)
    proven = shard_mismatch(_shard_root(profile), table, binding, dataset_sha256, chunk) is None
    source = "shards" if proven else "declared"
    digest = binding_digest(binding)
    return {
        "tower_binding": canonical(binding).decode("utf-8"),
        "binding_sha256": digest,
        "fit_dataset_sha256": dataset_sha256,
        "fit_binding_source": source,
        CLAIMS_COLUMN: claims_digest(digest, dataset_sha256, source),
    }


def cross_binding(
    record: dict[str, Any],
    profile: dict[str, Any],
    table: pa.Table,
    *,
    head_sha256: str,
    embedding_sha256: str,
    dataset_sha256: str,
    chunk: int,
) -> dict[str, str]:
    """Check a head fitted elsewhere against the scored table; return the evidence block or refuse with the reason.

    The caller has already ruled out the same-table, same-profile case (today's strict binding).
    """
    if any(column not in record for column in BINDING_COLUMNS):
        raise ValueError("fitted head does not match embeddings and profile; head predates tower binding")
    for key in ("weights", "embedding_sha256", "profile_sha256", *_HEAD_SETTINGS):
        if key not in record:
            raise ValueError(f"fitted head record lacks {key}")
    text, digest = record["tower_binding"], record["binding_sha256"]
    try:
        fit = json.loads(text)
    except (TypeError, ValueError):
        raise ValueError("fitted head binding is not valid JSON") from None
    if (
        not isinstance(fit, dict)
        or canonical(fit) != text.encode("utf-8")
        or hashlib.sha256(text.encode("utf-8")).hexdigest() != digest
    ):
        raise ValueError("fitted head binding does not match its digest")
    if record["fit_binding_source"] not in SOURCES:
        raise ValueError("fitted head binding source is unknown")
    if CLAIMS_COLUMN in record and record[CLAIMS_COLUMN] != claims_digest(
        digest, str(record["fit_dataset_sha256"]), record["fit_binding_source"]
    ):
        raise ValueError("fitted head fit-time claims do not match their digest")
    scored = tower_binding(profile, table)
    difference = first_difference(fit, scored)
    if difference is not None:
        raise ValueError(f"fitted head cannot score these embeddings: {difference}")
    widths = pc.list_value_length(table.column("embedding"))
    low, high = pc.min(widths).as_py(), pc.max(widths).as_py()
    if low != high or len(record["weights"]) != low:
        raise ValueError("fitted head width differs from the embedding width")
    head = profile["head"]
    if any(record[key] != head[key] for key in _HEAD_SETTINGS):
        raise ValueError("fitted head settings differ from the profile's head section")
    reason = shard_mismatch(_shard_root(profile), table, scored, dataset_sha256, chunk)
    if reason is not None:
        raise ValueError(f"scored embedding table is not proven by its shards: {reason}")
    block = {
        "head_sha256": head_sha256,
        "fit_embedding_sha256": record["embedding_sha256"],
        "fit_dataset_sha256": record["fit_dataset_sha256"],
        "fit_profile_sha256": record["profile_sha256"],
        "scored_embedding_sha256": embedding_sha256,
        "scored_dataset_sha256": dataset_sha256,
        "binding_sha256": digest,
        "fit_binding_source": record["fit_binding_source"],
    }
    check_evidence_block(block)
    return block


def check_evidence_block(block: Any) -> None:
    """Refuse a `head_binding` block that is not exactly the evidence shape with digests and a known source."""
    if (
        not isinstance(block, dict)
        or set(block) != set(EVIDENCE_KEYS)
        or block["fit_binding_source"] not in SOURCES
        or any(
            not isinstance(value, str) or not _DIGEST.fullmatch(value)
            for key, value in block.items()
            if key != "fit_binding_source"
        )
    ):
        raise ValueError("head binding provenance is invalid")
