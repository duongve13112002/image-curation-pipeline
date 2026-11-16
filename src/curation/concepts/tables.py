"""Arrow schemas and row building for the tables of S3 (contracts/README.md, "S3 tables"). Column order, types and
nullability are fixed here so a table written by two runs has the same bytes. A value unknown for a row is null, never a
placeholder: a z-score without a scale, a leave-one-out cosine of a one-content folder, a coherence while the profile's
rank fraction is still a sentinel."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pyarrow as pa

# protocol-bound: file names inside a shard, and the stage names (`registry/state/<stage>/<shard>.json`)
STAGE_TEXT = "concept_text"
STAGE_CONCEPTS = "concepts"
STAGE_STATS = "concept_stats"
STAGE_SCORES = "concept_scores"
STAGE_HEALTH = "concept_health"
FILE_CONCEPTS = "concepts.parquet"
FILE_PROTOTYPES = "concept_prototypes.parquet"
FILE_REPORT = "concept_report.json"
FILE_TEXT = "concept_text.parquet"
FILE_TEXT_META = "concept_text_meta.json"  # evidence of what ran (peak VRAM); read by no stage (T-012c, like gpu_meta.json)
FILE_CONCEPT_STATS = "concept_stats.parquet"
FILE_KEYWORD_STATS = "keyword_stats.parquet"
FILE_SCORES = "concept_scores.parquet"
FILE_KEYWORD_SCORES = "keyword_scores.parquet"
FILE_HEALTH = "folder_health.parquet"
STAGE_REFERENCES = "concept_references"  # T-REFINFO B3: one shard per source with reference images
# artifact-bound (T-REFINFO B4): short file names, so that no reference key (`shards/<shard>/<stage>/<attempt>/<file>`)
# is longer than the longest key the S3 image stages already write (`concept_scores` + `keyword_scores.parquet`, 36
# characters of stage and file name); Windows refuses paths of 260 characters or more
FILE_REFERENCES = "references.parquet"
FILE_REFERENCE_VECTORS = "vectors.parquet"
FILE_REFERENCE_CENTROIDS = "centroids.parquet"
# artifact-bound: the file layout of a `concept_references` shard, in its stage hash only (`references_view`), so a shard
# of an older layout (B3: long file names) reruns by itself; bump it when that layout changes. A shared `CODE_VERSION`
# bump would rerun every S3 stage for a change only this stage and its B4 readers see.
REFERENCES_LAYOUT = "concept_references.v2"
# B4 fix round 1b: the inputs shard, then one shard per S2 reference shard
STAGE_REF_NEAREST = "reference_nearest"
FILE_NEAR_CENTS = "cents.parquet"  # inputs: the centroid sums of the selected references
FILE_NEAR_ROWS = "rows.parquet"  # inputs: every embedded reference row with its selected copies
FILE_NEAR = "near.parquet"  # one task: the nearest other centroid of each row of its S2 shard
STAGE_REF_STATS = "reference_stats"  # T-REFINFO B4: one shard per block of reference concepts of a source
STAGE_REF_SCORES = "reference_scores"  # T-REFINFO B4: one shard per S2 image shard of such a source
FILE_REF_STATS = "ref_stats.parquet"
FILE_REF_SCORES = "ref_scores.parquet"
# protocol-bound (contracts/README.md, `reference_scores.found_by`): how a concept became a candidate of an image
FOUND_OWN, FOUND_TEXT, FOUND_ANN = 1, 2, 4
SPACE_CONCEPT = "concept"  # statistics block spaces: composite concept scores, or distinct keyword texts
SPACE_KEYWORD = "keyword"

S = pa.string()
CONCEPTS_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("source_id", S, nullable=False),
        pa.field("folder", S, nullable=False),
        pa.field("folder_name", S, nullable=False),
        pa.field("keywords", pa.list_(S), nullable=False),
        pa.field("keywords_source", S, nullable=False),
        pa.field("keyword_problems", pa.list_(S), nullable=False),
        pa.field("description", S),  # null when the folder has none (a folder-name concept)
        pa.field("n_files", pa.int64(), nullable=False),
        pa.field("text_hash", S, nullable=False),
        pa.field("query_truncated", pa.bool_(), nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("text_model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)


def text_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("concept_ordinal", pa.int32()),  # null for a keyword text, which several folders share
            pa.field("kind", S, nullable=False),  # name, name_and_description or keyword
            pa.field("text", S, nullable=False),
            pa.field("text_hash", S, nullable=False),
            pa.field("vector", pa.list_(pa.float32(), dim), nullable=False),
            pa.field("truncated", pa.bool_(), nullable=False),
            pa.field("text_model_id", S, nullable=False),
            pa.field("stage_hash", S, nullable=False),
        ]
    )


def prototype_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("concept_ordinal", pa.int32(), nullable=False),
            pa.field("n_images", pa.int64(), nullable=False),  # distinct contents with an embedding
            pa.field(
                "vector_sum", pa.list_(pa.float64(), dim), nullable=False
            ),  # float64: a float32 sum of 1e5 vectors loses the leave-one-out
            pa.field("model_id", S, nullable=False),
            pa.field("stage_hash", S, nullable=False),
        ]
    )


CONCEPT_STATS_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("median", pa.float64(), nullable=False),
        pa.field("mad", pa.float64(), nullable=False),  # raw median absolute deviation (no scale factor)
        pa.field("n_images", pa.int64(), nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)
KEYWORD_STATS_SCHEMA = pa.schema(
    [
        pa.field("text_hash", S, nullable=False),
        pa.field("median", pa.float64(), nullable=False),
        pa.field("mad", pa.float64(), nullable=False),
        pa.field("n_images", pa.int64(), nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)
SCORES_SCHEMA = pa.schema(
    [
        pa.field("content_id", S, nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("topk_concept_ids", pa.list_(pa.int32()), nullable=False),
        pa.field("topk_scores", pa.list_(pa.float32()), nullable=False),
        pa.field(
            "topk_z", pa.list_(pa.float32()), nullable=False
        ),  # an element is null when that concept's MAD is 0
        pa.field("own_concept_ids", pa.list_(pa.int32()), nullable=False),
        pa.field("own_scores", pa.list_(pa.float32()), nullable=False),
        pa.field("own_z", pa.list_(pa.float32()), nullable=False),
        pa.field("own_rank", pa.list_(pa.int32()), nullable=False),  # 1-based among all concepts
        pa.field("own_margin", pa.list_(pa.float32()), nullable=False),  # null for the last concept
        pa.field("proto_cos_own", pa.list_(pa.float32()), nullable=False),  # null for a one-content folder
        pa.field("stage_hash", S, nullable=False),
    ]
)
KEYWORD_SCORES_SCHEMA = pa.schema(
    [
        pa.field("content_id", S, nullable=False),
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("keyword_index", pa.int32(), nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("score", pa.float32(), nullable=False),
        pa.field("z", pa.float32()),
        pa.field("rank", pa.int32(), nullable=False),  # 1-based among the source's distinct keyword texts
        pa.field("stage_hash", S, nullable=False),
    ]
)
HEALTH_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("n_scored", pa.int64(), nullable=False),
        pa.field(
            "n_coherent", pa.int64()
        ),  # null while concepts.health.coherence_rank_fraction is a sentinel
        pa.field("coherence", pa.float64()),
        pa.field("healthy", pa.bool_()),  # null while the fraction or min_coherence is a sentinel
        pa.field("model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)


REFERENCES_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("content_id", S, nullable=False),
        pa.field("relative_path", S, nullable=False),  # relative to the root of `origin`
        pa.field("origin", S, nullable=False),  # dataset or info_tree: the one origin the concept uses
        pa.field(
            "natural_rank", pa.int32(), nullable=False
        ),  # 1-based among the concept's decodable references
        pa.field("selected", pa.bool_(), nullable=False),
        pa.field("loo_cos", pa.float64()),  # null below 2 selected references, or without an embedding
        pa.field("loo_z", pa.float64()),  # null when loo_cos is null or the concept's MAD is 0
        pa.field("nearest_other_ordinal", pa.int32()),  # null when no other concept has a reference centroid
        pa.field("misplaced", pa.bool_()),  # null when loo_cos or nearest_other_ordinal is null
        pa.field("far", pa.bool_()),  # null while concepts.references.outlier_z is the sentinel
        pa.field("model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)


def reference_vectors_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("concept_ordinal", pa.int32(), nullable=False),
            pa.field("content_id", S, nullable=False),
            pa.field("natural_rank", pa.int32(), nullable=False),
            pa.field("selection_rank", pa.int32(), nullable=False),  # 1-based order of the selection
            pa.field("vector", pa.list_(pa.float32(), dim), nullable=False),  # unit length
            pa.field("model_id", S, nullable=False),
            pa.field("stage_hash", S, nullable=False),
        ]
    )


def reference_centroids_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("concept_ordinal", pa.int32(), nullable=False),
            pa.field("n_references", pa.int64(), nullable=False),  # selected references with an embedding
            pa.field("vector_sum", pa.list_(pa.float64(), dim), nullable=False),  # sum of their unit vectors
            pa.field("model_id", S, nullable=False),
            pa.field("stage_hash", S, nullable=False),
        ]
    )


REF_STATS_SCHEMA = pa.schema(
    [
        # concepts with at least one selected reference
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("n_references", pa.int64(), nullable=False),
        # cosine to the centroid over every image; raw MAD (no scale factor); null when the selected vectors cancel
        # (a centroid with no direction)
        pa.field("centroid_median", pa.float64()),
        pa.field("centroid_mad", pa.float64()),
        pa.field("n_images", pa.int64(), nullable=False),
        # leave-one-out among the concept's selected references (each without its own content): null below 2
        # distinct contents; raw MAD
        pa.field("max_median", pa.float64()),
        pa.field("max_mad", pa.float64()),
        pa.field("topm_median", pa.float64()),
        pa.field("topm_mad", pa.float64()),
        pa.field("model_id", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)
F32 = pa.float32()
REF_SCORES_SCHEMA = pa.schema(
    [
        pa.field("content_id", S, nullable=False),
        pa.field("model_id", S, nullable=False),
        pa.field("concept_ids", pa.list_(pa.int32()), nullable=False),  # own, text top-K, ANN hits; ascending
        # bitmask FOUND_OWN | FOUND_TEXT | FOUND_ANN
        pa.field("found_by", pa.list_(pa.int8()), nullable=False),
        # an element is null when the concept has no selected reference (never 0), or none is left without the
        # image's own content
        pa.field("ref_max", pa.list_(F32), nullable=False),
        pa.field("ref_topm", pa.list_(F32), nullable=False),
        pa.field("ref_centroid", pa.list_(F32), nullable=False),
        # also null without a scale (MAD 0, < 2 references)
        pa.field("ref_max_z", pa.list_(F32), nullable=False),
        pa.field("ref_topm_z", pa.list_(F32), nullable=False),
        pa.field("ref_centroid_z", pa.list_(F32), nullable=False),
        pa.field("text_score", pa.list_(F32), nullable=False),  # the concept score of `concept_scores`, exact
        pa.field("text_z", pa.list_(F32), nullable=False),  # null when the concept's MAD is 0
        pa.field("text_rank", pa.list_(pa.int32()), nullable=False),  # 1-based among all concepts
        pa.field("stage_hash", S, nullable=False),
    ]
)


def nullable_floats(values: np.ndarray) -> list[float | None]:
    """A float row as a list with None for NaN (the null rule)."""
    return [None if v != v else float(v) for v in values]


def _fixed(values: np.ndarray, dtype: Any, dim: int) -> pa.Array:
    flat = pa.array(np.ascontiguousarray(values, dtype=dtype).reshape(-1))
    return pa.FixedSizeListArray.from_arrays(flat, dim)


def fixed_list(values: np.ndarray, dtype: Any, dim: int, n: int) -> pa.Array:
    """`n` rows of a fixed-size list column of `dim` values (an empty column of that type when `n` is 0)."""
    return _fixed(values, dtype, dim) if n else pa.array([], pa.list_(pa.from_numpy_dtype(dtype), dim))


def text_table(rows: Sequence[dict[str, Any]], vectors: np.ndarray, dim: int) -> pa.Table:
    cols: dict[str, Any] = {f.name: [r[f.name] for r in rows] for f in text_schema(dim) if f.name != "vector"}
    cols["vector"] = (
        _fixed(vectors, np.float32, dim) if len(rows) else pa.array([], pa.list_(pa.float32(), dim))
    )
    return pa.table({f.name: cols[f.name] for f in text_schema(dim)}, schema=text_schema(dim))


def prototype_table(
    ordinals: Sequence[int], counts: Sequence[int], sums: np.ndarray, model_id: str, stage_hash: str
) -> pa.Table:
    dim = int(sums.shape[1]) if sums.ndim == 2 else 0
    n = len(ordinals)
    return pa.table(
        {
            "concept_ordinal": pa.array(list(ordinals), pa.int32()),
            "n_images": pa.array(list(counts), pa.int64()),
            "vector_sum": _fixed(sums, np.float64, dim) if n else pa.array([], pa.list_(pa.float64(), dim)),
            "model_id": [model_id] * n,
            "stage_hash": [stage_hash] * n,
        },
        schema=prototype_schema(dim),
    )


def vectors_of(column: pa.ChunkedArray | pa.Array, dim: int, dtype: Any = np.float32) -> np.ndarray:
    """A fixed-size list column (float16, float32 or float64) as a matrix `(rows, dim)` of `dtype`."""
    arr = column.combine_chunks() if isinstance(column, pa.ChunkedArray) else column
    if len(arr) == 0:
        return np.zeros((0, dim), dtype)
    flat = arr.flatten().to_numpy(zero_copy_only=False)
    return np.asarray(flat, dtype=dtype).reshape(len(arr), dim)
