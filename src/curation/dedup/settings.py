"""Validated settings of stage S4. Every operational value comes from the profile; a missing, mistyped or sentinel value
is refused with its dotted key (AGENTS.md section 5), except the four values the experiment A7 fits (the two
near-duplicate thresholds, the cluster cap and the medoid bound): while one is still a `fit_from_*` sentinel it is
`None`, the pairs phase runs without it and the clusters phase reports `not_run` instead of inventing a value (R-004).
Nothing here imports torch or faiss."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings, ModelSpec
from curation.profile.enums import DEDUP_GPU_LAYOUTS, DEDUP_INDEX_METHODS, GPU_COMPUTE
from curation.profile.sentinels import Sentinel

from .errors import DedupConfigError

# the four values experiment A7 fits: profile key -> attribute of DedupSettings
FITTED_KEYS: dict[str, str] = {
    "dedup.near_dup.phash_hamming_max": "phash_hamming_max",
    "dedup.near_dup.sscd_cosine_min": "sscd_cosine_min",
    "dedup.max_cluster_size": "max_cluster_size",
    "dedup.medoid_cosine_min": "medoid_cosine_min",
}

# the crop band (T-CROP) is fitted by the same experiment, jointly (one sentinel for both cuts); it is a fitted value
# only while the option is on, so it is not in FITTED_KEYS
CROP_BAND_KEY = "dedup.crop_copies.band"


@dataclass(frozen=True, slots=True)
class DedupSettings:
    gpu_pass: GpuPassSettings  # the sources and the descriptor model of S2
    descriptor: ModelSpec  # the model of `embedding.copy_descriptor.model`
    phash_bits: int
    # candidate search
    method: str
    compute: str
    vram_reservation_gb: float
    k: int
    hash_k: int  # per-query cap on hash-channel neighbours (the embedding channel's bound is `k`)
    exact_below_occurrences: int
    block_rows: int
    hash_chunks: int
    index_factory: str
    nprobe: int
    train_rows: int
    gpu_scratch_gb: float
    gpu_layout: str | None  # replicate | shard; required (not None) when compute is gpu, unused on cpu
    recall_queries: int
    recall_seed: int
    max_resident_gb: float
    # the search envelope (dedup.near_dup.start): pairs beyond it are never searched for
    start_phash_hamming_max: int
    start_sscd_cosine_min: float
    # the fitted values, None while a sentinel
    phash_hamming_max: int | None
    sscd_cosine_min: float | None
    max_cluster_size: int | None
    medoid_cosine_min: float | None
    # crop copies (T-CROP, decision 213): off by default; the band is fitted (None while a sentinel)
    crop_enabled: bool
    crop_sscd_cosine_min: float | None
    crop_semantic_cosine_min: float | None
    semantic: (
        ModelSpec | None
    )  # the main-embedding model of S2, the second signal; None while the option is off
    # runtime
    gpus: tuple[int, ...] | None
    workers: int
    retry_limit: int

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> DedupSettings:
        try:
            gpu = GpuPassSettings.from_values(values)
        except GpuPassConfigError as exc:
            raise DedupConfigError(str(exc)) from exc
        dedup = _block(values, "dedup")
        search = _block(dedup, "dedup.candidate_search", name="candidate_search")
        index = _block(search, "dedup.candidate_search.index", name="index")
        probe = _block(search, "dedup.candidate_search.recall_probe", name="recall_probe")
        near = _block(dedup, "dedup.near_dup", name="near_dup")
        start = _block(near, "dedup.near_dup.start", name="start")
        model_key = _get(
            _block(_block(values, "embedding"), "embedding", name="copy_descriptor"),
            "embedding.copy_descriptor",
            "model",
        )
        descriptor = next((s.model for s in gpu.slots if s.slot == "copy_descriptor"), None)
        if (
            descriptor is None or not descriptor.output_dim
        ):  # the GPU-pass settings already refuse a wrong adapter
            raise DedupConfigError(
                f"embedding.copy_descriptor.model {model_key!r} has no descriptor slot with a width"
            )
        crop = _block(dedup, "dedup.crop_copies", name="crop_copies")
        crop_enabled = _get(crop, "dedup.crop_copies", "enabled")
        if not isinstance(crop_enabled, bool):
            raise DedupConfigError(f"dedup.crop_copies.enabled must be true or false, got {crop_enabled!r}")
        crop_sscd, crop_semantic = _crop_band(crop)
        semantic = next((sl.model for sl in gpu.slots if sl.slot == "main_embedding"), None)
        if (
            crop_enabled and semantic is None
        ):  # the GPU-pass settings always carry the slot; a caller-built value may not
            raise DedupConfigError("dedup.crop_copies.enabled needs the embedding.main_model.chosen model")
        features = _block(values, "features")
        phash_bits = _int(features, "features", "phash_bits", 1)
        method = _get(search, "dedup.candidate_search", "method")
        if method not in DEDUP_INDEX_METHODS:
            raise DedupConfigError(
                f"dedup.candidate_search.method must be one of {', '.join(DEDUP_INDEX_METHODS)}, got {method!r}"
            )
        compute = _get(search, "dedup.candidate_search", "compute")
        if compute not in GPU_COMPUTE:
            raise DedupConfigError(
                f"dedup.candidate_search.compute must be one of {', '.join(GPU_COMPUTE)}, got {compute!r}"
            )
        runtime = _block(values, "runtime")
        workers_raw = _get(runtime, "runtime", "cpu_workers")
        if workers_raw == "auto":
            workers = os.cpu_count() or 1
        elif isinstance(workers_raw, int) and not isinstance(workers_raw, bool) and workers_raw >= 1:
            workers = workers_raw
        else:
            raise DedupConfigError(
                f"runtime.cpu_workers must be 'auto' or an integer >= 1, got {workers_raw!r}"
            )
        where = "dedup.candidate_search"
        factory = _get(index, f"{where}.index", "factory")
        if not isinstance(factory, str) or not factory.strip():
            raise DedupConfigError(f"{where}.index.factory must be a non-empty text, got {factory!r}")
        settings = cls(
            gpu_pass=gpu,
            descriptor=descriptor,
            phash_bits=phash_bits,
            method=str(method),
            compute=str(compute),
            vram_reservation_gb=_positive(search, where, "vram_reservation_gb"),
            k=_int(search, where, "k", 1),
            hash_k=_int(search, where, "hash_k", 1),
            exact_below_occurrences=_int(search, where, "exact_below_occurrences", 0),
            block_rows=_int(search, where, "block_rows", 1),
            hash_chunks=_int(search, where, "hash_chunks", 1),
            index_factory=factory,
            nprobe=_int(index, f"{where}.index", "nprobe", 1),
            train_rows=_int(index, f"{where}.index", "train_rows", 1),
            gpu_scratch_gb=_positive(index, f"{where}.index", "gpu_scratch_gb"),
            gpu_layout=_gpu_layout(index, f"{where}.index", required=compute == "gpu"),
            recall_queries=_int(probe, f"{where}.recall_probe", "queries", 0),
            recall_seed=_int(probe, f"{where}.recall_probe", "seed", -(2**63)),
            max_resident_gb=_positive(search, where, "max_resident_gb"),
            start_phash_hamming_max=_int(start, "dedup.near_dup.start", "phash_hamming_max", 0),
            start_sscd_cosine_min=_cosine(start, "dedup.near_dup.start", "sscd_cosine_min"),
            phash_hamming_max=_fitted_int(near, "dedup.near_dup", "phash_hamming_max", 0),
            sscd_cosine_min=_fitted_cosine(near, "dedup.near_dup", "sscd_cosine_min"),
            max_cluster_size=_fitted_int(dedup, "dedup", "max_cluster_size", 2),
            medoid_cosine_min=_fitted_cosine(dedup, "dedup", "medoid_cosine_min"),
            crop_enabled=crop_enabled,
            crop_sscd_cosine_min=crop_sscd,
            crop_semantic_cosine_min=crop_semantic,
            semantic=semantic if crop_enabled else None,
            gpus=gpu.gpus,
            workers=workers,
            retry_limit=_int(runtime, "runtime", "retry_limit", 0),
        )
        settings._check()
        return settings

    @classmethod
    def from_config(cls, config: Any) -> DedupSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def _check(self) -> None:
        """Cross-field rules the loader also enforces; repeated here because a caller can build the values directly."""
        if self.vram_reservation_gb > self.gpu_pass.vram_budget_gb:
            raise DedupConfigError(
                "dedup.candidate_search.vram_reservation_gb exceeds runtime.vram_budget_gb"
            )
        if self.gpu_scratch_gb >= self.vram_reservation_gb:
            raise DedupConfigError(
                "dedup.candidate_search.index.gpu_scratch_gb must be below vram_reservation_gb"
            )
        if int(self.gpu_scratch_gb * (1 << 30)) < 1:
            raise DedupConfigError(
                "dedup.candidate_search.index.gpu_scratch_gb must allocate at least one byte"
            )
        if self.start_phash_hamming_max > self.phash_bits:
            raise DedupConfigError(
                f"dedup.near_dup.start.phash_hamming_max exceeds features.phash_bits ({self.phash_bits})"
            )
        if self.hash_chunks > self.phash_bits:
            raise DedupConfigError(
                f"dedup.candidate_search.hash_chunks exceeds features.phash_bits ({self.phash_bits})"
            )
        if self.phash_hamming_max is not None and self.phash_hamming_max > self.start_phash_hamming_max:
            raise DedupConfigError(
                f"dedup.near_dup.phash_hamming_max ({self.phash_hamming_max}) is above the search envelope "
                f"dedup.near_dup.start.phash_hamming_max ({self.start_phash_hamming_max})"
            )
        if self.sscd_cosine_min is not None and self.sscd_cosine_min < self.start_sscd_cosine_min:
            raise DedupConfigError(
                f"dedup.near_dup.sscd_cosine_min ({self.sscd_cosine_min}) is below the search envelope "
                f"dedup.near_dup.start.sscd_cosine_min ({self.start_sscd_cosine_min})"
            )

        low, near = self.crop_sscd_cosine_min, self.sscd_cosine_min
        if low is not None and low < self.start_sscd_cosine_min:
            raise DedupConfigError(
                f"dedup.crop_copies.band.sscd_cosine_min ({low}) is below the search envelope "
                f"dedup.near_dup.start.sscd_cosine_min ({self.start_sscd_cosine_min})"
            )
        if low is not None and near is not None and low > near:
            raise DedupConfigError(
                f"dedup.crop_copies.band.sscd_cosine_min ({low}) is tighter than dedup.near_dup.sscd_cosine_min ({near})"
            )

    @property
    def vram_budget_gb(self) -> float:
        """`runtime.vram_budget_gb`, per device (GiB)."""
        return self.gpu_pass.vram_budget_gb

    @property
    def source_ids(self) -> tuple[str, ...]:
        return self.gpu_pass.source_ids

    @property
    def dim(self) -> int:
        assert self.descriptor.output_dim is not None  # checked in from_values
        return self.descriptor.output_dim

    def unfitted(self) -> list[str]:
        """Profile keys of the clusters phase that still hold a `fit_from_*` sentinel."""
        out = [key for key, attr in FITTED_KEYS.items() if getattr(self, attr) is None]
        if self.crop_enabled and self.crop_sscd_cosine_min is None:
            out.append(CROP_BAND_KEY)
        return out


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise DedupConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise DedupConfigError(f"{where}.{key} still holds the sentinel {value.name!r}; set a real value")
    if value is None:
        raise DedupConfigError(f"{where}.{key} must not be null")
    return value


def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    key = name or where
    label = where
    if key not in values:
        raise DedupConfigError(f"{label} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise DedupConfigError(f"{label} must be a mapping")
    return block


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and abs(value) != float("inf")
    )


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if not _is_int(value) or value < low:
        raise DedupConfigError(f"{where}.{key} must be an integer >= {low}, got {value!r}")
    return int(value)


def _gpu_layout(block: Mapping[str, Any], where: str, *, required: bool) -> str | None:
    """`gpu_layout` is optional in the profile and required when the index runs on GPUs; a present value is always checked."""
    if "gpu_layout" not in block and not required:
        return None
    value = _get(block, where, "gpu_layout")
    if value not in DEDUP_GPU_LAYOUTS:
        raise DedupConfigError(
            f"{where}.gpu_layout must be one of {', '.join(DEDUP_GPU_LAYOUTS)}, got {value!r}"
        )
    return str(value)


def _positive(block: Mapping[str, Any], where: str, key: str) -> float:
    value = _get(block, where, key)
    if not _is_number(value) or value <= 0:
        raise DedupConfigError(f"{where}.{key} must be a number > 0, got {value!r}")
    return float(value)


def _cosine(block: Mapping[str, Any], where: str, key: str) -> float:
    value = _get(block, where, key)
    if not _is_number(value) or not -1 <= value <= 1:
        raise DedupConfigError(f"{where}.{key} must be a number in [-1, 1], got {value!r}")
    return float(value)


def _unfitted(block: Mapping[str, Any], key: str) -> bool:
    """True for a `fit_from_*` sentinel (an experiment fits it); any other sentinel is refused by `_get`."""
    value = block.get(key)
    return isinstance(value, Sentinel) and value.name.startswith("fit_from_")


def _crop_band(crop: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """(SSCD cut, semantic cut) of `dedup.crop_copies.band`; both None while the band is a `fit_from_*` sentinel."""
    where = "dedup.crop_copies"
    if _unfitted(crop, "band"):
        return None, None
    band = _get(crop, where, "band")
    if not isinstance(band, Mapping) or set(band) != {"sscd_cosine_min", "semantic_cosine_min"}:
        raise DedupConfigError(
            f"{where}.band must be a fit_from_* sentinel or a mapping of exactly sscd_cosine_min and "
            f"semantic_cosine_min, got {band!r}"
        )
    sscd = _cosine(band, f"{where}.band", "sscd_cosine_min")
    if sscd == -1:  # a cut of -1 would admit every pair (the profile schema keeps this bound open)
        raise DedupConfigError(f"{where}.band.sscd_cosine_min must be a number in (-1, 1], got {sscd!r}")
    return sscd, _cosine(band, f"{where}.band", "semantic_cosine_min")


def _fitted_int(block: Mapping[str, Any], where: str, key: str, low: int) -> int | None:
    return None if _unfitted(block, key) else _int(block, where, key, low)


def _fitted_cosine(block: Mapping[str, Any], where: str, key: str) -> float | None:
    return None if _unfitted(block, key) else _cosine(block, where, key)
