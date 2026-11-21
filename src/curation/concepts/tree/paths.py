"""The longest storage keys the concept tree writes, checked before the first paid request.

On Windows a path over 259 characters cannot be opened, and a shard key is `shards/<32>/<stage>/<32>/<file>` plus a
37-character temporary suffix while it is written. Without this check the first block is paid for and its commit then
fails with a path error, and a rerun pays for the block again. The check uses the storage layer's own rule
(`keys.local_path` with the temporary suffix reserved), so it is the same test the write would meet: on a platform
without the limit, or on an object store, it passes."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from curation.review_paths import CONCEPT_TREE
from curation.storage import Storage
from curation.storage.errors import StorageKeyError
from curation.storage.keys import local_path
from curation.storage.posix import TEMP_SUFFIX_CHARS, PosixBackend
from curation.storage.shards import shard_dir
from curation.storage.state import state_key

from ..errors import ConceptsConfigError
from .plan import block_shard_id, pairs_shard_id, review_slug, verdicts_shard_id
from .relations import (
    FILE_CALLS,
    FILE_PAIRS,
    FILE_REASK,
    FILE_RELATIONS,
    FILE_REPORT,
    FILE_VERDICTS,
    STAGE_PAIRS,
    STAGE_RELATIONS,
    STAGE_VERDICTS,
)

_ATTEMPT = uuid.UUID(int=0).hex  # an attempt id is 32 hex characters
_BATCH_NUMBER_DIGITS = 6  # a review batch number of up to 999999: a longer one is a different problem


def tree_keys(store: Storage, source_ids: Sequence[str], run_id: str) -> list[str]:
    """One key for every file name the tree writes, per source, with the real shard ids and the real key layout."""
    spread = store.settings.write.key_prefix_spread
    keys: list[str] = []
    for source_id in source_ids:
        shards = (
            (STAGE_PAIRS, pairs_shard_id(source_id), (FILE_PAIRS, FILE_REPORT)),
            (STAGE_RELATIONS, block_shard_id(source_id, 0, 1), (FILE_RELATIONS, FILE_CALLS, FILE_REASK)),
            (STAGE_VERDICTS, verdicts_shard_id(source_id), (FILE_VERDICTS,)),
        )
        for stage, shard, names in shards:
            keys.extend(f"{shard_dir(stage, shard, spread)}/{_ATTEMPT}/{name}" for name in names)
            keys.append(state_key(stage, shard))
        slug = review_slug(source_id)
        keys.append(f"review/{run_id}/{CONCEPT_TREE}/{slug}/batch-{'9' * _BATCH_NUMBER_DIGITS}.parquet")
    return keys


def check_paths(store: Storage, source_ids: Sequence[str], run_id: str) -> int:
    """Refuse a storage root under which a key of the tree cannot be written. Returns the length of the longest key
    (0 when the backend keeps no local paths)."""
    backend = store.backend
    if not isinstance(backend, PosixBackend):
        return 0
    keys = tree_keys(store, source_ids, run_id)
    for key in keys:
        try:
            local_path(backend.root, key, reserve=TEMP_SUFFIX_CHARS)
        except StorageKeyError as exc:
            raise ConceptsConfigError(
                f"the storage root is too long for the concept tree: {exc} (checked before any request is sent, "
                f"so no call is paid for a block that could not be written)"
            ) from exc
    return max(map(len, keys), default=0)  # no folder-mode source: nothing to write
