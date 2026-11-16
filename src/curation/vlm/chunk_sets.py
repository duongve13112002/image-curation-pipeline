"""The chunk set of the S7 `vlm_calls` view (T-VLMFITID): which shard ids hold the chunks of one collection run.

S7 writes its chunks as `vlm/0`, `vlm/1`, ... in the data root, and a second run over another source replaced them, so the
fit could read only the last source. A named set puts the chunks of one run under their own ids, so several runs share one
data root (one answer store, one call ledger) and each stays readable. The set decides WHERE a view sits, not what it holds:
it is in neither the stage hash nor the chunk digest (`vlm/stage.py`), and a stored answer never depends on it.

`chunk_set` is `None` (the layout every existing data root has: `shard_id_for("vlm", index)`) or a name
(`shard_id_for("vlm", name, index)`). `shard_id_for` length-prefixes its parts, so a name can never give an id of the
`None` layout (two parts against three); a name made only of digits is still refused so that a set cannot be read as a
chunk index in a log or a report."""

from __future__ import annotations

import re
from typing import Final

from curation.profile.enums import CHUNK_SET_MAX_LEN, CHUNK_SET_PATTERN
from curation.storage.keys import shard_id_for

# the profile schema (`profile/model.py`) carries the same pattern, so a hand-built settings object is checked the same way
_TOKEN = re.compile(CHUNK_SET_PATTERN)
VLM_CHUNK_STAGE_PART: Final = "vlm"  # protocol-bound: the first part of every S7 chunk shard id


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
