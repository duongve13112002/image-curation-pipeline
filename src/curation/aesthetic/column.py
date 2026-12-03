"""What S9 calls for the `aesthetic_score` column, one entry point per concern, whichever source the profile names:
`load_source` (verify the pinned files), `digest_inputs` (what the export's input digest binds) and `column_scores`."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from curation.storage import ShardState, Storage

from . import head as head_source
from . import vlm as vlm_source
from .settings import AestheticConfigError, AestheticSettings
from .vlm_stage import decision_items

Loaded = head_source.LoadedHead | vlm_source.VlmAssets


def load_source(project_root: Path, settings: AestheticSettings) -> Loaded:
    """The verified files of the chosen source; any mismatch is refused (a swapped or unbound file never scores)."""
    if settings.vlm is not None:
        return vlm_source.load_assets(project_root, settings.vlm)
    return head_source.load_head(project_root, settings)


def digest_inputs(
    store: Storage, settings: AestheticSettings, shards: Sequence[tuple[Any, ShardState]]
) -> list[str]:
    """The input-digest parts of the column: the pinned file digest and every state file the scores are computed from
    (state listing only, no table read)."""
    if settings.vlm is not None:
        return vlm_source.digest_parts(settings.vlm.scores_sha256, vlm_source.answer_states(store))
    return head_source.digest_parts(
        settings.head_sha256, head_source.embedding_states(store, shards, settings.gpu_settings)
    )


def column_scores(
    store: Storage, settings: AestheticSettings, shards: Sequence[tuple[Any, ShardState]], loaded: Loaded
) -> dict[str, float]:
    """`content_id` -> score; an image without a usable score has no entry and the manifest writes null."""
    if settings.vlm is not None:
        if not isinstance(loaded, vlm_source.VlmAssets):
            raise AestheticConfigError("the vlm source needs its prompt and letter scores")
        ids = [item.content_id for item in decision_items(store, shards)]
        scored, _why = vlm_source.read_scores(store, settings.vlm, loaded, ids)
        return scored
    if not isinstance(loaded, head_source.LoadedHead):
        raise AestheticConfigError("the head source needs its head file")
    return head_source.read_scores(
        store, head_source.embedding_states(store, shards, settings.gpu_settings), loaded, settings.model_ref
    )
