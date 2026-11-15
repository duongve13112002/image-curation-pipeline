"""Arrow schemas of the S4 tables (contracts/README.md, "S4 tables") and the file names inside each shard.

Pairs carry node indices (`nodes.node`), not content ids, so a pair costs 22 bytes instead of two 71-character strings;
`nodes.parquet` of the same corpus maps the indices back, and `dup_edges` (the thresholded result) names content ids."""

from __future__ import annotations

import pyarrow as pa

from curation.decode.tables import PHASH_BYTES

# protocol-bound: stage names (state files `registry/state/<stage>/<shard>.json`) and file names
CENTER_STAGE = "dedup_center"
PAIRS_STAGE = "dedup_pairs"
RECALL_STAGE = "dedup_recall"
CLUSTERS_STAGE = "dedup_clusters"
NODES_FILE = "nodes.parquet"
CENTERING_FILE = "centering.parquet"
PAIRS_FILE = "pairs.parquet"
PAIRS_META_FILE = "pairs_meta.json"
RECALL_FILE = "recall.parquet"
EDGES_FILE = "dup_edges.parquet"
CLUSTERS_FILE = "clusters.parquet"
REPORT_FILE = "dedup_report.json"

# `nodes.embedding_status`
EMB_OK = "ok"
EMB_ABSENT = "no_descriptor"  # S2 wrote no descriptor for the image (thumbnail unreadable, bad model output)
EMB_DEGENERATE = "degenerate"  # the descriptor equals the corpus mean: no direction left after centering

# `dup_edges.kind` and `pairs.via` (a bit mask: which channel found the pair)
KIND_NEAR = "near"
KIND_POSSIBLE = "possible"
KIND_CROP = (
    "crop"  # T-CROP (decision 213): SSCD in the crop band AND semantic cosine at the band, merged like `near`
)
VIA_HASH = 1
VIA_EMBEDDING = 2

# `clusters.guard`
GUARD_NONE = "none"
GUARD_KEPT = "kept_after_guard"  # in a component over the cap, still clustered after the split
GUARD_SPLIT = "split_off"  # in a component over the cap, too far from its medoid: singleton
GUARD_DISSOLVED = "dissolved"  # in a component that stayed over the cap after the split: singleton

NODES_SCHEMA = pa.schema(
    [
        pa.field("node", pa.int64(), nullable=False),
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("phash144", pa.binary(PHASH_BYTES), nullable=False),
        pa.field("embedding_status", pa.string(), nullable=False),
        pa.field("n_occurrences", pa.int64(), nullable=False),
        pa.field("first_source_id", pa.string(), nullable=False),
        pa.field("first_relative_path", pa.string(), nullable=False),
        pa.field("thumb_shard", pa.string(), nullable=True),
        pa.field("thumb_offset", pa.int64(), nullable=True),
    ]
)
CENTERING_SCHEMA = pa.schema(
    [
        pa.field("model_id", pa.string(), nullable=False),
        pa.field(
            "n", pa.int64(), nullable=False
        ),  # descriptors averaged (0: the corpus has none, the mean is zeros)
        pa.field("nodes", pa.int64(), nullable=False),  # distinct content ids of the corpus
        pa.field("searchable", pa.int64(), nullable=False),  # nodes with a usable (non-degenerate) descriptor
        pa.field("dim", pa.int32(), nullable=False),
        pa.field(
            "ids_digest", pa.string(), nullable=False
        ),  # digest of the ordered content ids: pair files hold node indices, so the order must match
        pa.field("mean", pa.list_(pa.float64()), nullable=False),
    ]
)
PAIRS_SCHEMA = pa.schema(
    [
        pa.field("a", pa.int64(), nullable=False),  # a < b
        pa.field("b", pa.int64(), nullable=False),
        pa.field("phash_dist", pa.int16(), nullable=False),
        pa.field(
            "sscd_cos", pa.float32(), nullable=True
        ),  # centered; null when a side has no usable descriptor
        pa.field("via", pa.int8(), nullable=False),
    ]
)
# T-CROP: the layout of a run with `dedup.crop_copies.enabled`; the off layout above is unchanged, byte for byte
PAIRS_SCHEMA_CROP = PAIRS_SCHEMA.append(
    pa.field(
        "sem_cos", pa.float32(), nullable=True
    )  # cosine of the stored main-model embeddings; null when a side has none
)
RECALL_SCHEMA = pa.schema(
    [
        pa.field("query", pa.int64(), nullable=False),
        pa.field(
            "true_neighbours", pa.int64(), nullable=False
        ),  # exact top-k at or above the envelope cosine
        pa.field("found", pa.int64(), nullable=False),  # how many of them the approximate engine returned
    ]
)
EDGES_SCHEMA = pa.schema(
    [
        pa.field("a", pa.string(), nullable=False),  # content ids, a < b
        pa.field("b", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("phash_dist", pa.int16(), nullable=False),
        pa.field("sscd_cos", pa.float32(), nullable=True),
        pa.field("via", pa.int8(), nullable=False),
        pa.field(
            "in_cluster", pa.bool_(), nullable=False
        ),  # both ends ended in one cluster (the guard may cut a near edge)
    ]
)
# T-CROP: `dup_edges` of a run with the option on adds the semantic cosine (the off layout is unchanged)
EDGES_SCHEMA_CROP = EDGES_SCHEMA.insert(
    5, pa.field("sem_cos", pa.float32(), nullable=True)
)  # after sscd_cos; `via` and `in_cluster` follow
CLUSTERS_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("cluster_id", pa.string(), nullable=False),
        pa.field("cluster_size", pa.int64(), nullable=False),  # distinct content ids
        pa.field("n_occurrences", pa.int64(), nullable=False),  # files of this content id
        pa.field("guard", pa.string(), nullable=False),
        pa.field("embedding_status", pa.string(), nullable=False),
    ]
)
