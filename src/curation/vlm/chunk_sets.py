"""The chunk set of the S7 `vlm_calls` view (T-VLMFITID): which shard ids hold the chunks of one collection run.

S7 writes its chunks as `vlm/0`, `vlm/1`, ... in the data root, and a second run over another source replaced them, so the
fit could read only the last source. A named set puts the chunks of one run under their own ids, so several runs share one
data root (one answer store, one call ledger) and each stays readable. The set decides WHERE a view sits, not what it holds:
it is in neither the stage hash nor the chunk digest (`vlm/stage.py`), and a stored answer never depends on it.

`chunk_set` is `None` (the layout every existing data root has: `shard_id_for("vlm", index)`) or a name
(`shard_id_for("vlm", name, index)`). `shard_id_for` length-prefixes its parts, so a name can never give an id of the
`None` layout (two parts against three); a name made only of digits is still refused so that a set cannot be read as a
chunk index in a log or a report.

A named set also has a MARKER (T-VLMFITP3): a file-less state at `chunk_marker_shard(name)`, committed by S7 before chunk 0.
It tells "S7 ran under this name and stopped before chunk 0" (a budget stop) from "the name is wrong", which a reader of
the chunks alone cannot. The unnamed layout has no marker (every existing data root has none)."""

from __future__ import annotations

import re
from typing import Any, Final

from curation.profile.enums import CHUNK_SET_MAX_LEN, CHUNK_SET_PATTERN
from curation.router.inputs import digest_parts
from curation.storage.keys import shard_id_for

# the profile schema (`profile/model.py`) carries the same pattern, so a hand-built settings object is checked the same way
_TOKEN = re.compile(CHUNK_SET_PATTERN)
VLM_CHUNK_STAGE_PART: Final = "vlm"  # protocol-bound: the first part of every S7 chunk shard id
# artifact-bound: the third part of a named set's marker id; never digits, so it cannot equal a chunk id (`name`, index)
CHUNK_MARKER_PART: Final = "set"
# artifact-bound (fix round 1, F6): the last part of a set's extent state id and the domain of its digest
CHUNK_EXTENT_PART: Final = "extent"
EXTENT_DOMAIN: Final = "vlm.chunk_set.extent"
ROUTING_PART: Final = "routing"  # artifact-bound: routing identity shared by an extent and its chunks


def chunk_set_problem(value: object) -> str | None:
    """Why `value` is not a usable chunk set (`None` is the unnamed layout and is valid), or None when it is usable."""
    if value is None:
        return None
    if not isinstance(value, str):
        return f"expected null or a text, got {value!r}"
    if _TOKEN.fullmatch(value) is None:
        return (
            f"{value!r} is not a chunk set name: 1 to {CHUNK_SET_MAX_LEN} letters, digits, '_' or '-', starting with "
            "a letter or digit, and not only digits"
        )
    return None


def chunk_shard_id(chunk_set: str | None, index: int) -> str:
    """The shard id of chunk `index` in `chunk_set` (`None`: the layout of data roots written before sets existed)."""
    if chunk_set is None:
        return shard_id_for(VLM_CHUNK_STAGE_PART, str(index))
    return shard_id_for(VLM_CHUNK_STAGE_PART, chunk_set, str(index))


def chunk_marker_shard(chunk_set: str) -> str:
    """The shard id of the marker of a named set (the unnamed layout has none)."""
    return shard_id_for(VLM_CHUNK_STAGE_PART, chunk_set, CHUNK_MARKER_PART)


def chunk_extent_shard(chunk_set: str | None) -> str:
    """Fix round 1 (F6): the shard id of the extent state of a set (the unnamed layout has one too): S7 commits it before
    chunk 0 under its stage hash, with `chunk_extent_digest(n)` for a queue of n chunks. Its last part is never digits and
    never the marker's, so it cannot equal a chunk or marker id."""
    if chunk_set is None:
        return shard_id_for(VLM_CHUNK_STAGE_PART, CHUNK_EXTENT_PART)
    return shard_id_for(VLM_CHUNK_STAGE_PART, chunk_set, CHUNK_EXTENT_PART)


def chunk_extent_digest(n_chunks: int) -> str:
    """The input digest of an extent state of `n_chunks` chunks (a reader finds n by comparing this for 0, 1, ...)."""
    return digest_parts(EXTENT_DOMAIN, str(n_chunks))


def chunk_set_status(store: Any, stage: str, chunk_set: str) -> tuple[bool, bool]:
    """(marker committed, chunk 0 committed) of a named set. A set exists when either is true: chunk 0 proves a set written
    before markers existed, the marker proves a run that stopped before chunk 0."""
    marker = store.read_state(stage, chunk_marker_shard(chunk_set)) is not None
    chunk0 = store.read_state(stage, chunk_shard_id(chunk_set, 0)) is not None
    return marker, chunk0


def unknown_chunk_set_message(chunk_set: str) -> str:
    """The refusal text of a named set with neither marker nor chunk 0 (shared by S8 and the fit loader)."""
    return (
        f"vlm.stage.chunk_set {chunk_set!r} has no marker and no committed chunk: either the name is wrong, or S7 never ran "
        "under it (rerun S7 with this chunk_set; it is free from the answer store and writes the marker)"
    )
