"""The optional `aesthetic_score` ranking column of the S9 manifest (T-AESSCORE phases B and B2, decision 379): the `head`
source (`head.py`, a linear head over the S2 vectors) or the `vlm` source (`vlm.py` and `vlm_stage.py`, the configured VLM)."""

from .column import column_scores, digest_inputs, load_source
from .head import (
    LoadedHead,
    active_vector_settings,
    check_binding,
    digest_parts,
    embedding_states,
    load_head,
    model_ref_of,
    read_scores,
    score_vectors,
)
from .settings import COLUMN, SOURCES, AestheticConfigError, AestheticSettings, VlmRef
from .vlm import VlmAssets, identity_of, load_assets

__all__ = [
    "COLUMN",
    "SOURCES",
    "AestheticConfigError",
    "AestheticSettings",
    "LoadedHead",
    "VlmAssets",
    "VlmRef",
    "active_vector_settings",
    "check_binding",
    "column_scores",
    "digest_inputs",
    "digest_parts",
    "embedding_states",
    "identity_of",
    "load_assets",
    "load_head",
    "load_source",
    "model_ref_of",
    "read_scores",
    "score_vectors",
]
