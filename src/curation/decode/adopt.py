"""Stage-hash components of S0/S1 (T-ADOPTSTALE, decision 265): which part of `decode`'s stage hash a kept shard may differ in.

`config` holds the row-policy keys: they change the status of a row (too small, too large, refused), never the layout of
a stored column. Every other key of `DecodeSettings.hash_view()` defines a stored column (the perceptual hash width, the
working size, the thumbnail geometry and encoding: S4 compares hashes across shards, S2 reads the thumbnails), so it is
a `format.<key>` component and a difference is refused. Library versions and the code version are identity too.

`integrity.decode_fallbacks` is identity as well, though it is a row-policy key: it decides which decoder produces the
pixels of an image the primary decoder refuses, and adding or removing `opencv` also adds or removes its version from the
library list, so a toggle would be refused as "library versions changed". Naming the key gives the honest message.
"""

from __future__ import annotations

from typing import Any

from curation.storage.adopt import FORMAT_PREFIX, StageAdoption, build_parts

from .settings import DecodeSettings

STAGE = "decode"  # protocol-bound: the state stage name (`decode.shard.STAGE`; a test keeps them equal)
CONFIG_KEYS = frozenset(
    {
        "integrity.max_image_pixels",
        "integrity.animated_formats",
        "integrity.other_multi_frame",
        "integrity.min_side_px",
        "integrity.decode_time_limit_s",
        "integrity.max_file_bytes",
    }
)


def _code_view(meta: dict[str, Any]) -> dict[str, Any]:
    """The part of `meta_document` that only a code change moves: what the format keys already name is removed."""
    encoder = {k: v for k, v in meta["thumbnail_encoder"].items() if k not in ("resample", "subsampling")}
    phash = {k: v for k, v in meta["phash"].items() if k != "bits"}
    rest = {k: v for k, v in meta.items() if k not in ("libraries", "thumbnail_encoder", "phash")}
    return {**rest, "thumbnail_encoder": encoder, "phash": phash}


def hash_parts(settings: DecodeSettings, meta: dict[str, Any]) -> dict[str, str]:
    """Components of the decode stage hash; `meta` is `run.meta_document(settings)`."""
    view = settings.hash_view()
    return build_parts(
        config={k: v for k, v in view.items() if k in CONFIG_KEYS},
        identity={f"{FORMAT_PREFIX}{k}": v for k, v in view.items() if k not in CONFIG_KEYS},
        libraries=meta["libraries"],
        code=_code_view(meta),
    )


def adoption_of(settings: DecodeSettings, meta: dict[str, Any]) -> StageAdoption | None:
    """The adoption policy of this pass: None unless `decode` is listed in `runtime.adopt_stale_config`."""
    if STAGE not in settings.adopt_stale_config:
        return None
    return StageAdoption.of(hash_parts(settings, meta))
