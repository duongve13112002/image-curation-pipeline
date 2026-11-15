"""The audit export of experiment A7: every candidate pair inside the search envelope with both raw signals, joined to
what a labeller needs to look at it (content ids, one occurrence of each side, its thumbnail reference, the number of
files that carry the content). No threshold has been applied to it (R-002), so A7 can fit `phash_hamming_max` and
`sscd_cosine_min` on it and measure the recall of each channel (`via`: 1 hash, 2 embedding, 3 both).

`read_audit` reads the committed `dedup_center` and `dedup_pairs` shards through the storage layer and refuses pairs
of another centering (a pair file whose input digest does not name the current center attempt)."""

from __future__ import annotations

import math

import numpy as np
import pyarrow as pa
from pyarrow import compute as pc

from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .errors import DedupStale
from .run import digest_of, key_of
from .search import is_approximate
from .settings import DedupSettings
from .stagehash import pairs_hash
from .tables import CENTER_STAGE, CENTERING_FILE, NODES_FILE, PAIRS_FILE, PAIRS_STAGE

AUDIT_COLUMNS = (
    "a_content_id",
    "b_content_id",
    "a_first_source_id",
    "a_first_relative_path",
    "b_first_source_id",
    "b_first_relative_path",
    "a_n_occurrences",
    "b_n_occurrences",
    "a_thumb_shard",
    "a_thumb_offset",
    "b_thumb_shard",
    "b_thumb_offset",
    "phash_dist",
    "sscd_cos",
    "via",
)
# T-CROP (decision 213): the audit of a run with the option on carries the semantic cosine after `sscd_cos`
AUDIT_COLUMNS_CROP = (*AUDIT_COLUMNS[:14], "sem_cos", "via")


def read_audit(store: Storage, settings: DedupSettings) -> pa.Table:
    """The joined pairs of the committed corpus; `DedupStale` when a phase is missing or does not match."""
    center = store.read_state(CENTER_STAGE, shard_id_for(CENTER_STAGE, "corpus"))
    if center is None:
        raise DedupStale("no committed dedup_center: run stage S4 first")
    info = store.read_table(center, key_of(center, CENTERING_FILE)).to_pylist()[0]
    nodes_total = int(info["nodes"])
    blocks = math.ceil(nodes_total / settings.block_rows)
    # the same stage hash the pairs phase would use now: a changed envelope, k, hash_k or engine makes the stored pairs
    # a search under other settings, and A7 could fit a threshold where no pair was searched for
    stage_hash = pairs_hash(settings, approximate=is_approximate(int(info["searchable"]), settings))
    states: list[ShardState] = []
    for b in range(blocks):
        state = store.read_state(PAIRS_STAGE, shard_id_for(PAIRS_STAGE, str(b)))
        expected = digest_of("dedup_pairs.input.v1", center.attempt_id, b, settings.block_rows, nodes_total)
        if state is None or state.input_digest != expected:
            raise DedupStale(
                f"pairs block {b} is missing or belongs to another centering; run stage S4 first"
            )
        if state.stage_hash != stage_hash:
            raise DedupStale(
                f"pairs block {b} was searched under other dedup settings (the envelope dedup.near_dup.start.*, "
                "dedup.candidate_search.k, hash_k, the engine or the library versions changed); run stage S4 first"
            )
        states.append(state)
    nodes = store.read_table(center, key_of(center, NODES_FILE))
    parts = [store.read_table(st, key_of(st, PAIRS_FILE)) for st in states]
    pairs = pa.concat_tables(parts) if parts else None
    columns = AUDIT_COLUMNS_CROP if settings.crop_enabled else AUDIT_COLUMNS
    if pairs is None or pairs.num_rows == 0:
        return pa.table({name: pa.array([], type=_type(nodes, name)) for name in columns})
    n = max(nodes_total, 1)
    key = pc.add(pc.multiply(pairs["a"], n), pairs["b"]).to_numpy()
    unique, first, inverse = np.unique(key, return_index=True, return_inverse=True)
    via = np.zeros(len(unique), dtype=np.int8)
    np.bitwise_or.at(
        via, inverse, pairs["via"].to_numpy()
    )  # the same pair from two blocks keeps both channel bits
    pairs = pairs.take(pa.array(first))
    out: dict[str, pa.Array] = {}
    for side in ("a", "b"):
        picked = nodes.take(pairs[side])
        for col, name in (
            ("content_id", "content_id"),
            ("first_source_id", "first_source_id"),
            ("first_relative_path", "first_relative_path"),
            ("n_occurrences", "n_occurrences"),
            ("thumb_shard", "thumb_shard"),
            ("thumb_offset", "thumb_offset"),
        ):
            out[f"{side}_{name}"] = picked[col].combine_chunks()
    out["phash_dist"] = pairs["phash_dist"].combine_chunks()
    out["sscd_cos"] = pairs["sscd_cos"].combine_chunks()
    if settings.crop_enabled:
        out["sem_cos"] = pairs["sem_cos"].combine_chunks()
    out["via"] = pa.array(via, type=pa.int8())
    return pa.table({name: out[name] for name in columns})


def _type(nodes: pa.Table, name: str) -> pa.DataType:
    if name in ("phash_dist",):
        return pa.int16()
    if name in ("sscd_cos", "sem_cos"):
        return pa.float32()
    if name == "via":
        return pa.int8()
    return nodes.schema.field(name.split("_", 1)[1]).type
