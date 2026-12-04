"""The `head` source of the `aesthetic_score` column: a linear head (`score = w.x + b`) over the S2 `embedding` vectors.

The head file is a project-fitted artifact (experiments/aesthetic `fit-head`, one Parquet row): it carries the weights, the
bias and its `tower_binding`, the identity of the vectors it was fitted on. For a pipeline-vector head that identity holds
`config.vector_source` = `{kind: pipeline_s2, settings: {model, revision, precision, input, thumbnail size, quality, ...}}`.
Scoring refuses a head whose `vector_source` differs in ANY value from the active profile (a later thumbnail change forces a
refit instead of silently wrong scores), and a head fitted on raw experiment vectors (no `vector_source`)."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from curation.decision.inputs import ShardRef
from curation.decode import IndexStale
from curation.decode.digest import projected_digest
from curation.gpu_pass.adopt import adoption_of
from curation.gpu_pass.plan import input_digest_of
from curation.gpu_pass.stagehash import stage_hash_of
from curation.storage import ShardState, Storage, StorageError, is_current

from .settings import AestheticConfigError, AestheticSettings

# protocol-bound: the stage and file of the S2 vectors, the vector-source kind of a pipeline head, the head file columns
GPU_PASS_STAGE, EMBEDDING_FILE = "gpu_pass", "embedding.parquet"
VECTOR_KIND = "pipeline_s2"
HEAD_COLUMNS = ("weights", "bias", "tower_binding", "binding_sha256")
MAIN_SLOT = "main_embedding"


@dataclass(frozen=True, slots=True)
class LoadedHead:
    weights: np.ndarray[Any, Any]  # float32, width = the S2 vector width
    bias: float
    sha256: str  # the head file's digest (artifact identity)
    binding_sha256: str


def active_vector_settings(config: Any) -> dict[str, Any]:
    """The S2 values that change a stored vector, read from the active profile: the same keys and values the experiment
    writes into `embedding.vector_source.settings` (experiments/aesthetic/pipeline_vectors.py, pinned by a test)."""
    from curation.decode import DecodeSettings
    from curation.gpu_pass import GpuPassSettings

    decode = DecodeSettings.from_config(config)
    slot = next(s for s in GpuPassSettings.from_config(config).slots if s.slot == MAIN_SLOT)
    spec = slot.model.input
    values = {
        "model_id": slot.model.model_id,
        "revision": slot.model.revision,
        "precision": slot.model.precision,
        "model_identity": json.dumps(slot.model.identity(), sort_keys=True, separators=(",", ":")),
        "input": [
            spec.resize,
            spec.size,
            spec.resample,
            None if spec.mean is None else list(spec.mean),
            None if spec.std is None else list(spec.std),
        ],
        "thumb_long_side": decode.thumb_long_side,
        "thumb_jpeg_quality": decode.thumb_jpeg_quality,
        "thumb_resample": decode.thumb_resample,
        "thumb_jpeg_subsampling": decode.thumb_jpeg_subsampling,
        "thumb_color": [
            decode.thumb_color.alpha,
            list(decode.thumb_color.background_rgb),
            decode.thumb_color.icc,
        ],
        "normalisation": "l2",  # tables.l2_normalise: the stored vector is unit length (protocol-bound)
        "stored": "float16",  # tables.vector_table (protocol-bound)
    }
    normal: dict[str, Any] = json.loads(json.dumps(values))  # tuples become lists, as in the head file's JSON
    return normal


def model_ref_of(config: Any) -> str:
    """The `model_id` column S2 writes for the main embedding (repository, revision, digest of the weight files)."""
    from curation.gpu_pass import GpuPassSettings

    slot = next(s for s in GpuPassSettings.from_config(config).slots if s.slot == MAIN_SLOT)
    return str(slot.model.model_ref)


def check_binding(binding: Any, active: Mapping[str, Any]) -> None:
    """Refuse a head whose recorded vector source is not exactly the active profile's S2 vector settings."""
    config = binding.get("config") if isinstance(binding, Mapping) else None
    source = config.get("vector_source") if isinstance(config, Mapping) else None
    if not isinstance(source, Mapping) or source.get("kind") != VECTOR_KIND:
        raise AestheticConfigError(
            "the head was not fitted on pipeline S2 vectors (no embedding.vector_source of kind "
            f"{VECTOR_KIND!r}): a head on raw experiment vectors would rank the unit S2 vectors wrongly; refit it"
        )
    fitted = source.get("settings")
    if not isinstance(fitted, Mapping):
        raise AestheticConfigError("the head binding has no vector_source.settings")
    for key in sorted(set(fitted) | set(active)):
        if fitted.get(key) != active.get(key):
            raise AestheticConfigError(
                f"the head was fitted on other vectors than this profile makes: vector_source.{key} is "
                f"{fitted.get(key)!r} in the head and {active.get(key)!r} in the profile; refit the head"
            )


def _canonical(binding: Any) -> bytes:
    return json.dumps(binding, sort_keys=True, separators=(",", ":")).encode("utf-8")


def load_head(project_root: Path, settings: AestheticSettings) -> LoadedHead:
    """The verified head: inside the project, the pinned SHA-256, finite, one row, and its binding equal to the profile's."""
    root = project_root.resolve()
    path = (root / settings.head_path).resolve()
    if not path.is_relative_to(root):
        raise AestheticConfigError(f"aesthetic.head.path {settings.head_path!r} resolves outside the project")
    if not path.is_file():
        raise AestheticConfigError(f"aesthetic.head.path {settings.head_path!r} is not a file")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != settings.head_sha256:
        raise AestheticConfigError(
            f"the head file {settings.head_path!r} has SHA-256 {digest}, the profile pins {settings.head_sha256}"
        )
    table = pq.read_table(pa.BufferReader(data))
    missing = [c for c in HEAD_COLUMNS if c not in table.column_names]
    if missing or table.num_rows != 1:
        raise AestheticConfigError(
            f"the head file must hold one row with columns {', '.join(HEAD_COLUMNS)} (missing {missing}, rows {table.num_rows})"
        )
    row = table.to_pylist()[0]
    weights = np.asarray(row["weights"], dtype=np.float32)
    bias = float(row["bias"])
    if weights.ndim != 1 or not weights.size or not np.isfinite(weights).all() or not math.isfinite(bias):
        raise AestheticConfigError("the head weights and bias must be finite and non-empty")
    try:
        binding = json.loads(row["tower_binding"])
    except (TypeError, ValueError) as exc:
        raise AestheticConfigError(f"the head's tower_binding is not JSON: {exc}") from exc
    if hashlib.sha256(_canonical(binding)).hexdigest() != row["binding_sha256"]:
        raise AestheticConfigError("the head's binding_sha256 does not match its tower_binding (file edited)")
    check_binding(binding, settings.vector_settings)
    return LoadedHead(weights, bias, digest, str(row["binding_sha256"]))


def score_vectors(vectors: np.ndarray[Any, Any], head: LoadedHead) -> np.ndarray[Any, Any]:
    """`vectors @ w + b` in float32 (the experiment's `score_head` rule); a width or value problem is refused."""
    if vectors.ndim != 2 or vectors.shape[1] != head.weights.shape[0]:
        raise AestheticConfigError(
            f"the embedding width {vectors.shape[-1] if vectors.ndim else 0} does not match the head width "
            f"{head.weights.shape[0]}"
        )
    scores: np.ndarray[Any, Any] = (vectors.astype(np.float32) @ head.weights + np.float32(head.bias)).astype(
        np.float32
    )
    if not np.isfinite(scores).all():
        raise AestheticConfigError("the head produced a non-finite score")
    return scores


def _embedding_key(state: ShardState) -> str:
    key = next((f.key for f in state.files if f.key.rpartition("/")[2] == EMBEDDING_FILE), None)
    if key is None:
        raise AestheticConfigError(f"gpu_pass shard {state.shard} lists no {EMBEDDING_FILE}")
    return key


def embedding_states(
    store: Storage, shards: Sequence[tuple[ShardRef, ShardState]], gpu_settings: Any = None
) -> list[ShardState]:
    """The committed S2 state of every decode shard S9 reads (the GPU-pass shard reuses the decode shard id)."""
    out: list[ShardState] = []
    if gpu_settings is None:
        raise AestheticConfigError(
            "active gpu_pass settings are required to validate embeddings; load the profile"
        )
    expected_hash, adoption = stage_hash_of(gpu_settings), adoption_of(gpu_settings)
    for ref, _ in shards:
        decode = store.read_state("decode", ref.shard_id)
        if decode is None or decode.attempt_id != ref.attempt_id:
            raise AestheticConfigError(f"decode shard {ref.shard_id} changed; rerun upstream stages")
        try:
            projection = projected_digest(
                store,
                decode,
                "features.parquet",
                ("content_id", "thumb_shard", "thumb_offset"),
                thumbnails=True,
            )
        except (IndexStale, StorageError) as exc:
            raise AestheticConfigError(
                f"cannot validate decode shard {ref.shard_id}; check storage and rerun upstream stages: {exc}"
            ) from exc
        state = store.read_state(GPU_PASS_STAGE, ref.shard_id)
        if state is None:
            raise AestheticConfigError(f"decode shard {ref.shard_id} has no gpu_pass embedding: run S2 first")
        if not is_current(state, expected_hash, adoption) or state.input_digest != input_digest_of(
            ref.shard_id, projection
        ):
            raise AestheticConfigError(f"gpu_pass embedding for shard {ref.shard_id} is stale; rerun S2")
        out.append(state)
    return out


def digest_parts(head_sha256: str, states: Sequence[ShardState]) -> list[str]:
    """What the S9 input digest binds when the column is on: the pinned head digest and every S2 embedding file read."""
    parts = ["aesthetic", head_sha256]
    for st in states:
        key = _embedding_key(st)
        entry = next(f for f in st.files if f.key == key)
        parts += [st.shard, st.attempt_id, st.stage_hash, entry.sha256, str(entry.size)]
    return parts


def read_scores(
    store: Storage, states: Sequence[ShardState], head: LoadedHead, model_ref: str
) -> dict[str, float]:
    """`content_id` -> score over the given S2 shards. A row of another model than the profile's main embedding, or a
    width that is not the head's, is refused. A content id without a vector gets no entry (the manifest writes null)."""
    out: dict[str, float] = {}
    for st in states:
        table = store.read_table(st, _embedding_key(st))
        ids = table["content_id"].combine_chunks()
        if len(ids) == 0:
            continue
        # `skip_nulls=False`: a null model_id is no proof of the model, so it fails the check like another model does
        if not pc.all(pc.equal(table["model_id"].combine_chunks(), model_ref), skip_nulls=False).as_py():
            raise AestheticConfigError(
                f"gpu_pass shard {st.shard} holds vectors of another model than the profile's main embedding {model_ref!r}"
            )
        column = table["vector"].combine_chunks()
        width = column.type.list_size
        values = column.values.to_numpy(zero_copy_only=False).reshape(len(ids), width)
        scores = score_vectors(values, head)
        for cid, score in zip(ids.to_pylist(), scores.tolist(), strict=True):
            out[cid] = score
    return out
