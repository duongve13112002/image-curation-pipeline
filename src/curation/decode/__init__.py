"""The single decode pass: S0 integrity and S1 features, hashes and thumbnails (docs/stages/S0-integrity.md,
docs/stages/S1-features.md). Entry point: `run_decode_pass(store, settings)`."""

from .index import IndexEntry, IndexStale, read_current_rows, read_index
from .pool import DecodePool, InlinePool, PoolError
from .run import PassReport, run_decode_pass, stage_hash_of
from .settings import DecodeConfigError, DecodeSettings, ensure_decoders_available
from .shard import STAGE, read_thumbnail

__all__ = [
    "STAGE",
    "DecodeConfigError",
    "DecodePool",
    "DecodeSettings",
    "IndexEntry",
    "IndexStale",
    "InlinePool",
    "PassReport",
    "PoolError",
    "ensure_decoders_available",
    "read_current_rows",
    "read_index",
    "read_thumbnail",
    "run_decode_pass",
    "stage_hash_of",
]
