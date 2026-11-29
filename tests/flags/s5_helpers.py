"""Helpers of the S5 tests: explicit profile values (no test relies on a default), a tiny synthetic corpus built from a
compact image description, and a labelled in-memory input provider (TEST DOUBLE of `StorageFlagInputs`: it feeds the
stages arrays instead of reading S1/S2/S4 tables). Every value is a test value, not a recommendation."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from curation.flags import ClusterData, FlagsSettings, Inputs, ScoreColumn
from curation.profile.sentinels import Sentinel
from curation.storage import Storage
from gp_helpers import gp_values, set_in
from stage_helpers import open_store

NSFW_LABELS = (
    "neutral",
    "low",
    "medium",
    "high",
)  # the labels of the GPU-pass double (gp_doubles.NSFW_LABELS)
FIT = Sentinel("fit_from_gt")
FIT_AUDIT = Sentinel("fit_from_audit")


def s5_filters() -> dict[str, Any]:
    return {
        "min_side": {"enabled": True, "flag_below": 256, "start": 256, "actions": {"low_quality": "flag"}},
        "aspect": {"enabled": True, "flag_above": 3.0, "start": 3.0, "actions": {"low_quality": "flag"}},
        "file_bytes": {
            "enabled": True,
            "flag_below": 5120,
            "start": 5120,
            "actions": {"low_quality": "flag"},
        },
        "blur": {
            "enabled": True,
            "signals": ["lap_fixed", "iqa"],
            "threshold": 0.25,
            "actions": {"blur": "flag"},
        },
        "compression": {"enabled": True, "threshold": 0.25, "actions": {"over_compressed": "flag"}},
        "aesthetic": {"enabled": False},
        "watermark": {
            "enabled": True,
            "slight_min": 0.2,
            "medium_min": 0.4,
            "obvious_min": 0.8,
            "actions": {
                "watermark_slight": "flag",
                "watermark_medium": "review",
                "watermark_obvious": "reject",
            },
        },
        "text_heavy": {
            "enabled": True,
            "signal": "text_area_ratio",
            "threshold": 0.5,
            "actions": {"text_heavy": "flag", "screenshot_document": "flag"},
        },
        "nsfw": {
            "enabled": True,
            "nudenet_cuts": {"suggestive": FIT, "explicit": FIT},
            "level_map": {
                "neutral": "none",
                "low": "none",
                "medium": "nsfw_suggestive",
                "high": "nsfw_explicit",
            },
            "actions": {"nsfw_suggestive": "flag", "nsfw_explicit": "reject"},
            "uncertain": "review",
            "reject_requires_two_models": True,
        },
        "ai_metadata": {
            "enabled": True,
            "actions": {
                "png_parameters": "review",
                "png_prompt": "review",
                "png_workflow": "review",
                "exif_software": "flag",
                "xmp_digital_source_type": "review",
                "c2pa": "review",
            },
        },
        "ai_detected": {"enabled": True, "threshold": 0.9, "actions": {"ai_detected": "flag"}},
    }


def s5_values(root: Path, **overrides: Any) -> dict[str, Any]:
    """Every block `FlagsSettings.from_values` reads (the GPU-pass blocks come from `gp_values`)."""
    values = gp_values(root)
    values["runtime"]["cpu_workers"] = 2
    values["dedup"] = {
        "possible_dup_band": {"phash_hamming_max": 12, "sscd_cosine_min": 0.8},
        "possible_dup_action": "flag",
        "representative_order": ["folder_mode_first", "not_rejected", "resolution", "iqa", "file_bytes"],
    }
    values["filters"] = s5_filters()
    values["features"] = {"phash_bits": 144}  # the width S1 stores; the band's hash distance stays below it
    for dotted, value in overrides.items():
        set_in(values, dotted, value)
    return values


def s5_settings(root: Path, **overrides: Any) -> FlagsSettings:
    return FlagsSettings.from_values(s5_values(root, **overrides))


def s5_without(values: Mapping[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(dict(values))
    cur: Any = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    del cur[parts[-1]]
    return out


UNFITTED = {
    "filters.min_side.flag_below": FIT,
    "filters.aspect.flag_above": FIT,
    "filters.file_bytes.flag_below": FIT,
    "filters.blur.threshold": FIT,
    "filters.compression.threshold": FIT,
    "filters.watermark.slight_min": FIT,
    "filters.watermark.medium_min": FIT,
    "filters.watermark.obvious_min": FIT,
    "filters.text_heavy.threshold": FIT,
    "filters.nsfw.level_map": FIT,
    "filters.ai_detected.threshold": FIT,
    "dedup.possible_dup_band": FIT_AUDIT,
}


def s5_unfitted_settings(root: Path) -> FlagsSettings:
    """The example profile's state: every fitted value is still a sentinel."""
    return s5_settings(root, **UNFITTED)


@dataclass
class S5Image:
    """One distinct image (content id) and its stored facts; `files` lists its occurrences."""

    name: str
    width: int = 640
    height: int = 480
    size: int = 90_000
    blur: float | None = 100.0
    bpp: float = 1.5
    aspect: float | None = None  # default width / height
    ai_meta: tuple[str, ...] = ()
    below: bool = False
    zero: bool = False
    iqa: float | None = None
    watermark: float | None = None
    text: float | None = None  # the stored `text_area_ratio`
    nsfw: tuple[float, ...] | None = None  # probabilities in the order of NSFW_LABELS
    files: tuple[tuple[str, str, str], ...] | None = None  # (source id, relative path, status)


def cid(name: str) -> str:
    return f"sha256:{name}"


def s5_inputs(
    images: Sequence[S5Image],
    *,
    clusters: Mapping[str, str] | None = None,
    edges: Sequence[tuple[str, str, str, int, float | None]] = (),
    scores: bool = True,
) -> Inputs:
    """`clusters`: image name -> cluster name (None: the S4 clusters phase has not committed); `edges`: (a, b, kind,
    phash distance, cosine) by image name; `scores=False` leaves the whole `scores` table empty."""
    node = {img.name: i for i, img in enumerate(images)}
    occ_source: list[str] = []
    occ_path: list[str] = []
    occ_node: list[int] = []
    occ_status: list[str] = []
    for i, img in enumerate(images):
        for source, path, status in img.files or (("main", f"{img.name}.jpg", "ok"),):
            occ_source.append(source)
            occ_path.append(path)
            occ_node.append(i)
            occ_status.append(status)

    def column(pick: Any, extra: Any = None) -> ScoreColumn | None:
        got = [(i, pick(img)) for i, img in enumerate(images) if pick(img) is not None]
        if not got:
            return None
        return ScoreColumn(
            np.asarray([i for i, _ in got], dtype=np.int64),
            np.asarray(
                [
                    float(v if not isinstance(v, tuple) else sum(k * p for k, p in enumerate(v)))
                    for _, v in got
                ]
            ),
            [extra(v) if extra else None for _, v in got],
            "repo/model@rev:0000",
        )

    table: dict[str, ScoreColumn] = {}
    if scores:
        for signal, col in (
            ("iqa", column(lambda m: m.iqa)),
            ("watermark_p", column(lambda m: m.watermark)),
            ("text_area_ratio", column(lambda m: m.text)),
            (
                "nsfw_level",
                column(lambda m: m.nsfw, lambda p: json.dumps({"labels": list(NSFW_LABELS), "p": list(p)})),
            ),
        ):
            if col is not None:
                table[signal] = col
    cluster_data: ClusterData | None = None
    if clusters is not None:
        cluster_data = ClusterData(
            cluster_id=[cid(clusters[img.name]) for img in images],
            edge_a=np.asarray([node[a] for a, *_ in edges], dtype=np.int64),
            edge_b=np.asarray([node[b] for _, b, *_ in edges], dtype=np.int64),
            edge_possible=np.asarray([kind == "possible" for _, _, kind, *_ in edges], dtype=bool),
            phash_dist=np.asarray([float(d) for *_, d, _ in edges], dtype=np.float64),
            sscd_cos=np.asarray([np.nan if c is None else c for *_, c in edges], dtype=np.float64),
        )
    return Inputs(
        content_ids=[cid(img.name) for img in images],
        width=np.asarray([img.width for img in images], dtype=np.int64),
        height=np.asarray([img.height for img in images], dtype=np.int64),
        size_bytes=np.asarray([img.size for img in images], dtype=np.int64),
        blur_lap=np.asarray([np.nan if img.blur is None else img.blur for img in images], dtype=np.float64),
        bytes_per_pixel=np.asarray([img.bpp for img in images], dtype=np.float64),
        aspect=np.asarray(
            [img.aspect if img.aspect is not None else img.width / img.height for img in images],
            dtype=np.float64,
        ),
        below_min_side=np.asarray([img.below for img in images], dtype=bool),
        zero_variance=np.asarray([img.zero for img in images], dtype=bool),
        ai_meta=[img.ai_meta for img in images],
        scores=table,
        occ_source=occ_source,
        occ_path=occ_path,
        occ_node=np.asarray(occ_node, dtype=np.int64),
        occ_status=occ_status,
        clusters=cluster_data,
    )


class S5Memory:
    """TEST DOUBLE of `StorageFlagInputs`: serves a prepared `Inputs`, a settable digest and a settable S4 attempt."""

    def __init__(
        self,
        inputs: Inputs,
        digest: str = "sha256:test-inputs-1",
        clusters_attempt: str | None = "s4-attempt-1",
    ) -> None:
        self.inputs, self._digest, self._clusters = inputs, digest, clusters_attempt
        self.loads = 0

    def digest(self) -> str:
        return self._digest

    def clusters_attempt(self) -> str | None:
        return self._clusters

    def load(self) -> Inputs:
        self.loads += 1
        return copy.deepcopy(self.inputs)

    def replace(self, inputs: Inputs, digest: str, clusters_attempt: str | None = "s4-attempt-1") -> None:
        self.inputs, self._digest, self._clusters = inputs, digest, clusters_attempt


def s5_store(root: Path, *, resume: bool = True) -> Storage:
    return open_store(root, resume=resume)
