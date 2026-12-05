"""Validated settings of the S2 GPU pass. Every operational value comes from the profile; a missing, mistyped,
sentinel or out-of-range value is refused with its dotted key (AGENTS.md section 5). Nothing here imports torch."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.adopt import parse_adopt_list
from curation.profile.enums import (
    CHANNEL_ORDERS,
    DETECTOR_LEVELS,
    GPU_ADAPTERS,
    GPU_COMPUTE,
    GPU_PRECISIONS,
    GPU_PROMPTED_ADAPTERS,
    GPU_RESIZES,
    GPU_SOURCES,
    GPU_VECTOR_ADAPTERS,
    NUDENET_RUN_MODES,
    ONNX_ADAPTERS,
    ONNX_PROVIDERS,
    SCHEDULE_LAZY,
    SCHEDULE_MODES,
    TEXT_AREA_MODES,
    TEXT_DETECTOR_ADAPTERS,
    TEXT_LIMIT_TYPES,
)
from curation.profile.paths import secret_may_travel
from curation.profile.sentinels import Sentinel
from curation.profile.waits import local_interval

from .bounds import WorkerBounds

# protocol-bound: the slots of this task (docs/stages/S2-gpu-pass.md) and what each one writes. `signal` is the
# `scores.signal` value of a head (contracts/README.md); the main embedding and the copy descriptor have their own tables.
EMBEDDING_ADAPTERS = GPU_VECTOR_ADAPTERS  # the text adapters are S3's, never a slot of S2
SLOT_ADAPTERS: dict[str, tuple[str, ...]] = {
    "main_embedding": ("siglip2_vision", "qwen3vl_embedding_vision", "mistral_embedding_vision"),
    "copy_descriptor": ("torchscript_descriptor",),
    "iqa": ("pyiqa_metric",),
    "nsfw_level": ("hf_image_classifier",),
    "watermark_p": ("hf_image_classifier",),
    "text_area_ratio": TEXT_DETECTOR_ADAPTERS,  # T-008b: writes the signal `text_area_ratio`
    "nudenet": ("onnx_detector",),  # T-008c: writes the signals `nudenet_suggestive` and `nudenet_explicit`
}
HEAD_SLOTS = (
    "iqa",
    "nsfw_level",
    "watermark_p",
    "text_area_ratio",
    "nudenet",
)  # nudenet after nsfw_level: its gate reads that score
# protocol-bound: the level names of the detector that S2c writes as signals, in the order of `DETECTOR_LEVELS`
DETECTOR_SIGNALS: dict[str, str] = {"suggestive": "nudenet_suggestive", "explicit": "nudenet_explicit"}
SLOT_ORDER = ("main_embedding", "copy_descriptor", *HEAD_SLOTS)
_SHA256_CHARS = frozenset("0123456789abcdef")


class GpuPassConfigError(ValueError):
    """A profile value the GPU pass cannot use; the message starts with the dotted key."""


@dataclass(frozen=True, slots=True)
class ArtifactFile:
    path: str  # relative to `paths.models_dir`, forward slashes
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class InputSpec:
    resize: str
    size: int | None
    resample: str | None
    mean: tuple[float, float, float] | None
    std: tuple[float, float, float] | None
    # the qwen3vl_embedding_* adapters only (None for every other kind): the pixel budget of the dynamic-resolution
    # processor and the system prompt that wraps every input
    max_pixels: int | None = None
    system_prompt: str | None = None
    # the onnx_text_detector adapter only (None for every other kind): the no-padding resize of the DB detector
    # (`resize: multiple_of`) and the channel order the model was trained with
    multiple_of: int | None = None
    limit_side_len: int | None = None
    limit_type: str | None = None
    max_side_limit: int | None = None
    channel_order: str | None = None
    mistral_transform: str | None = None
    mistral_size: int | None = None


@dataclass(frozen=True, slots=True)
class PostprocessSpec:
    """`models.<id>.postprocess` (adapter `onnx_text_detector`): how a probability map becomes a text-area fraction.
    The numbers are the artifact's own (its `inference.yml`, PaddleX `DBPostProcess`), never constants of the code."""

    binarize_thresh: float
    box_thresh: float
    unclip_ratio: float
    min_box_side: float
    max_candidates: int
    area_mode: str  # `map` or `boxes`

    def identity(self) -> dict[str, Any]:
        return {
            "binarize_thresh": self.binarize_thresh,
            "box_thresh": self.box_thresh,
            "unclip_ratio": self.unclip_ratio,
            "min_box_side": self.min_box_side,
            "max_candidates": self.max_candidates,
            "area_mode": self.area_mode,
        }


@dataclass(frozen=True, slots=True)
class OnnxOptions:
    """`models.<id>.onnx` (adapter `onnx_detector`): how onnxruntime runs the file."""

    provider: str  # `cpu` or `cuda`; a provider that did not load is refused, never replaced
    intra_op_threads: int
    inter_op_threads: int


@dataclass(frozen=True, slots=True)
class DetectorHead:
    """`gpu_pass.heads.nudenet`: what each class of the detector counts as, and where the detector runs."""

    class_levels: tuple[tuple[str, str], ...]  # (class name, level) sorted by class name
    run_mode: str  # `all` or `nsfw_level_at_least`
    min_nsfw_level: float | None  # the gate of `nsfw_level_at_least`, None for `all`

    def level_of(self) -> dict[str, str]:
        return dict(self.class_levels)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    model_id: str  # the key in `models`
    adapter: str
    source: str  # `huggingface` or `url`: where a missing file is downloaded from (decision 122)
    path: str | None  # a model folder used as is; None: the default folder `<paths.models_dir>/<model_id>`
    repository: str
    revision: str
    files: tuple[ArtifactFile, ...]
    precision: str
    batch_size: int
    vram_gb: float
    input: InputSpec
    metric: str | None
    output_dim: int | None
    onnx: OnnxOptions | None = None
    postprocess: PostprocessSpec | None = None
    platform: tuple[str, ...] | None = None
    licence: str | None = None

    def identity(self) -> dict[str, Any]:
        """The values that change a result; hashed into the stage hash. Batch size and the declared VRAM do not."""
        identity = self._identity()
        if self.onnx is not None:  # only when set, so the hashes of the other adapters stay as they were
            identity["onnx"] = {
                "provider": self.onnx.provider
            }  # the thread count is a resource, not a result
        if self.postprocess is not None:
            identity["postprocess"] = self.postprocess.identity()
        return identity

    def _identity(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "source": self.source,  # the folder (`path`) is a location, not a result: it stays out
            "repository": self.repository,
            "revision": self.revision,
            "files": [{"path": f.path, "size_bytes": f.size_bytes, "sha256": f.sha256} for f in self.files],
            "precision": self.precision,
            "input": {
                "resize": self.input.resize,
                "size": self.input.size,
                "resample": self.input.resample,
                "mean": list(self.input.mean) if self.input.mean is not None else None,
                "std": list(self.input.std) if self.input.std is not None else None,
                **(
                    {
                        "mistral_transform": self.input.mistral_transform,
                        "mistral_size": self.input.mistral_size,
                    }
                    if self.input.mistral_transform is not None
                    else {}
                ),
                # present only where the adapter takes them, so the identity of the other models is unchanged
                **({"max_pixels": self.input.max_pixels} if self.input.max_pixels is not None else {}),
                **(
                    {"system_prompt": self.input.system_prompt}
                    if self.input.system_prompt is not None
                    else {}
                ),
                **(
                    {
                        "multiple_of": self.input.multiple_of,
                        "limit_side_len": self.input.limit_side_len,
                        "limit_type": self.input.limit_type,
                        "max_side_limit": self.input.max_side_limit,
                        "channel_order": self.input.channel_order,
                    }
                    if self.input.multiple_of is not None
                    else {}
                ),
            },
            "metric": self.metric,
            "output_dim": self.output_dim,
        }

    @property
    def model_ref(self) -> str:
        """The `model_id` column of the tables: repository, revision and a digest of the weight files."""
        body = json.dumps(
            [[f.path, f.size_bytes, f.sha256] for f in self.files], separators=(",", ":"), sort_keys=True
        )
        return f"{self.repository}@{self.revision}:{hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]}"


@dataclass(frozen=True, slots=True)
class SlotSpec:
    slot: str
    model: ModelSpec
    positive_label: str | None = None  # watermark_p only
    detector: DetectorHead | None = None  # nudenet only


@dataclass(frozen=True, slots=True)
class VramCheck:
    before: bool
    after_must_match_baseline: bool
    tolerance_mb: float
    wait_timeout_s: float
    poll_s: float
    query_timeout_s: float


@dataclass(frozen=True, slots=True)
class DownloadSettings:
    """`model_store.download` (decision 122): how a missing model file is fetched, and how far."""

    enabled: bool
    max_total_bytes: int  # `max_total_gb` in GiB, like `runtime.vram_budget_gb`
    hub_endpoint: str
    token_key_file: str | None
    block_bytes: int
    parallel_files: int
    connect_s: float
    read_s: float
    retries: int
    backoff_s: float
    claim_stale_s: float
    claim_poll_s: float
    claim_wait_timeout_s: float


@dataclass(frozen=True, slots=True)
class GpuPassSettings:
    models_dir: str
    cache_dir: str
    download: DownloadSettings
    source_ids: tuple[str, ...]
    compute: str
    gpus: tuple[int, ...] | None  # None: every GPU `nvidia-smi` lists ("auto")
    cpu_processes: int
    vram_budget_gb: float
    vram_check: VramCheck
    retry_limit: int
    decode_threads: int
    prefetch_batches: int
    prepared_buffer_mb: int
    # T-S2OVERLAP (decision 717): CPU-provider ONNX heads running at once beside the main thread's models; 0 = serial
    cpu_head_workers: int
    max_image_pixels: int
    # T-030: seconds between `nvidia-smi` utilization samples of the parent; None = no sampler (evidence only)
    profiling_sample_s: float | None
    teardown_timeout_s: float
    worker_stop_s: float
    # T-GPUSTART (decision 520): worker admission to adoption, and kill or exit to reaped with VRAM back. None: the key
    # still holds its sentinel (fix round 1, R2-5); only a stage that starts GPU workers refuses it (`measured`)
    worker_start_timeout_s: float | None
    worker_exit_timeout_s: float | None
    shard_timeout_s: float
    slots: tuple[SlotSpec, ...]
    # `gpu_pass.schedule.mode` (T-030 Part 3). eager: `slots` holds every enabled slot. lazy: `slots` holds the early
    # slots only, so the stage hash, the workers and every reader of `gpu_pass` see exactly what the early pass writes,
    # and `late` holds the deferred heads (`curation.schedule.partition`) for the pass after the election
    schedule_mode: str
    # `runtime.adopt_stale_config` (T-ADOPTSTALE): the stages whose committed shards survive a config-only change
    adopt_stale_config: tuple[str, ...] = ()
    late: tuple[SlotSpec, ...] = ()  # always () in eager

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> GpuPassSettings:
        """Validate the blocks `input`, `paths`, `runtime`, `models`, `embedding` and `gpu_pass` of a profile mapping."""
        runtime = _block(values, "runtime")
        gp = _block(values, "gpu_pass")
        registry_raw = _block(values, "models")
        embedding = _block(values, "embedding")
        compute = _enum(gp, "gpu_pass", "compute", GPU_COMPUTE)
        slots = _slots(registry_raw, embedding, gp)
        if not slots:
            raise GpuPassConfigError(
                "no slot to run: the main embedding and the copy descriptor are always on"
            )
        gpus_raw = _get(runtime, "runtime", "gpus")
        if gpus_raw == "auto":
            gpus: tuple[int, ...] | None = None
        elif (
            isinstance(gpus_raw, list | tuple)
            and gpus_raw
            and all(isinstance(g, int) and not isinstance(g, bool) and g >= 0 for g in gpus_raw)
            and len(set(gpus_raw)) == len(gpus_raw)
        ):
            gpus = tuple(gpus_raw)
        else:
            raise GpuPassConfigError(
                f"runtime.gpus must be 'auto' or a list of distinct ids >= 0, got {gpus_raw!r}"
            )
        check = _block(runtime, "runtime", name="vram_check")
        before, after = check.get("before"), check.get("after_must_match_baseline")
        if not isinstance(before, bool) or not isinstance(after, bool):
            raise GpuPassConfigError(
                "runtime.vram_check.before and .after_must_match_baseline must be true or false"
            )
        if after and not before:
            raise GpuPassConfigError(
                "runtime.vram_check.after_must_match_baseline needs runtime.vram_check.before (no baseline otherwise)"
            )
        sources = _get(_block(values, "input"), "input", "sources")
        if not isinstance(sources, list | tuple) or not sources:
            raise GpuPassConfigError("input.sources must be a non-empty list")
        ids: list[str] = []
        for n, item in enumerate(sources):
            sid = item.get("id") if isinstance(item, Mapping) else None
            if not isinstance(sid, str) or not sid:
                raise GpuPassConfigError(f"input.sources[{n}].id must be a non-empty string")
            ids.append(sid)
        if len(set(ids)) != len(ids):
            raise GpuPassConfigError("input.sources ids must be unique")
        models_dir = _get(_block(values, "paths"), "paths", "models_dir")
        if not isinstance(models_dir, str) or not models_dir:
            raise GpuPassConfigError("paths.models_dir must be a path")
        cache_dir = _get(_block(values, "paths"), "paths", "cache_dir")
        if not isinstance(cache_dir, str) or not cache_dir:
            raise GpuPassConfigError("paths.cache_dir must be a path")
        mode = _enum(_block(gp, "gpu_pass", name="schedule"), "gpu_pass.schedule", "mode", SCHEDULE_MODES)
        late: tuple[SlotSpec, ...] = ()
        if mode == SCHEDULE_LAZY:  # eager never reads `filters`, `dedup` or `export`
            from curation.schedule import late_slots_of

            names = late_slots_of(values, slots)
            late = tuple(s for s in slots if s.slot in names)
        early = tuple(s for s in slots if s not in late)
        settings = cls(
            models_dir=models_dir,
            cache_dir=cache_dir,
            download=_download(_block(_block(values, "model_store"), "model_store", name="download")),
            source_ids=tuple(ids),
            compute=compute,
            gpus=gpus,
            cpu_processes=_int(gp, "gpu_pass", "cpu_processes", 1),
            vram_budget_gb=_number(runtime, "runtime", "vram_budget_gb"),
            vram_check=VramCheck(
                before=before,
                after_must_match_baseline=after,
                tolerance_mb=_number(check, "runtime.vram_check", "tolerance_mb", allow_zero=True),
                wait_timeout_s=_number(check, "runtime.vram_check", "wait_timeout_s", allow_zero=True),
                poll_s=_number(check, "runtime.vram_check", "poll_s"),
                query_timeout_s=_number(check, "runtime.vram_check", "query_timeout_s"),
            ),
            retry_limit=_int(runtime, "runtime", "retry_limit", 0),
            decode_threads=_int(gp, "gpu_pass", "decode_threads", 1),
            prefetch_batches=_int(gp, "gpu_pass", "prefetch_batches", 1),
            prepared_buffer_mb=_int(gp, "gpu_pass", "prepared_buffer_mb", 1),
            cpu_head_workers=_int(gp, "gpu_pass", "cpu_head_workers", 0),
            max_image_pixels=_int(_block(values, "integrity"), "integrity", "max_image_pixels", 1),
            profiling_sample_s=_sample_s(_block(gp, "gpu_pass", name="profiling")),
            teardown_timeout_s=local_interval(
                runtime.get("teardown_timeout_s"), "runtime.teardown_timeout_s", GpuPassConfigError
            ),
            worker_stop_s=_number(gp, "gpu_pass", "worker_stop_s"),
            worker_start_timeout_s=worker_key(gp, "gpu_pass", "worker_start_timeout_s", GpuPassConfigError),
            worker_exit_timeout_s=worker_key(gp, "gpu_pass", "worker_exit_timeout_s", GpuPassConfigError),
            shard_timeout_s=_number(gp, "gpu_pass", "shard_timeout_s"),
            slots=early,
            schedule_mode=mode,
            adopt_stale_config=_adopt_list(runtime),
            late=late,
        )
        for slot in slots:
            onnx = slot.model.onnx
            if compute == "cpu" and onnx is not None and onnx.provider == "cuda":
                raise GpuPassConfigError(
                    f"models.{slot.model.model_id}.onnx.provider is cuda but gpu_pass.compute is cpu"
                )
        if compute == "gpu":
            for (
                slot
            ) in slots:  # a model that cannot fit the budget alone is refused before any process starts
                if slot.model.vram_gb > settings.vram_budget_gb:
                    raise GpuPassConfigError(
                        f"models.{slot.model.model_id}.vram_gb ({slot.model.vram_gb}) exceeds "
                        f"runtime.vram_budget_gb ({settings.vram_budget_gb})"
                    )
        return settings

    @classmethod
    def from_config(cls, config: Any) -> GpuPassSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def models(self) -> tuple[ModelSpec, ...]:
        """The distinct models in slot order (two slots may share one artifact)."""
        seen: dict[str, ModelSpec] = {}
        for slot in self.slots:
            seen.setdefault(slot.model.model_id, slot.model)
        return tuple(seen.values())

    @property
    def worker_bounds(self) -> WorkerBounds:
        """The lifecycle bounds of the S2 workers (T-GPUSTART): never the CPU clock alone. A worker key that still
        holds its sentinel is refused here, by the builder of a stage that starts GPU workers (R2-5)."""
        return WorkerBounds(
            measured(self.worker_start_timeout_s, "gpu_pass.worker_start_timeout_s", GpuPassConfigError),
            self.worker_stop_s,
            measured(self.worker_exit_timeout_s, "gpu_pass.worker_exit_timeout_s", GpuPassConfigError),
            self.teardown_timeout_s,
        )

    def hash_view(self) -> dict[str, Any]:
        """The values that change a result; hashed into the stage hash (docs/execution.md#stage-hash). Devices,
        workers, budgets, retries, threads and batch sizes are not results and stay out."""
        slots: dict[str, Any] = {}
        for s in self.slots:
            view: dict[str, Any] = {
                "model": s.model.model_id,
                "identity": s.model.identity(),
                "label": s.positive_label,
            }
            if s.detector is not None:  # only when set, so the hashes of the other slots stay as they were
                view["detector"] = {
                    "class_levels": [list(pair) for pair in s.detector.class_levels],
                    "run_mode": s.detector.run_mode,
                    "min_nsfw_level": s.detector.min_nsfw_level,
                }
            slots[s.slot] = view
        if self.schedule_mode == SCHEDULE_LAZY:
            # A lazy shard holds the early slots only and must never be read as, or adopted into, an eager result.
            return {
                "slots": slots,
                "max_image_pixels": self.max_image_pixels,
                "schedule": {"mode": self.schedule_mode},
            }
        return {"slots": slots, "max_image_pixels": self.max_image_pixels}


def _slots(
    registry: Mapping[str, Any], embedding: Mapping[str, Any], gp: Mapping[str, Any]
) -> tuple[SlotSpec, ...]:
    chosen = _get(_block(embedding, "embedding", name="main_model"), "embedding.main_model", "chosen")
    descriptor = _get(
        _block(embedding, "embedding", name="copy_descriptor"),
        "embedding.copy_descriptor",
        "model",
    )
    wanted: list[tuple[str, str, str, str | None]] = [
        ("main_embedding", "embedding.main_model.chosen", _ref(chosen, "embedding.main_model.chosen"), None),
        (
            "copy_descriptor",
            "embedding.copy_descriptor.model",
            _ref(descriptor, "embedding.copy_descriptor.model"),
            None,
        ),
    ]
    heads = _block(gp, "gpu_pass", name="heads")
    details: dict[str, DetectorHead] = {}
    on: set[str] = set()
    for slot in HEAD_SLOTS:
        head = _block(heads, "gpu_pass.heads", name=slot)
        enabled = head.get("enabled")
        if not isinstance(enabled, bool):
            raise GpuPassConfigError(f"gpu_pass.heads.{slot}.enabled must be true or false")
        if not enabled:
            continue
        on.add(slot)
        if slot == "nudenet":
            details[slot] = _detector_head(head, "nsfw_level" in on)
        label: str | None = None
        if slot == "watermark_p":
            label = _get(head, f"gpu_pass.heads.{slot}", "positive_label")
            if not isinstance(label, str) or not label:
                raise GpuPassConfigError("gpu_pass.heads.watermark_p.positive_label must be a label name")
        wanted.append(
            (
                slot,
                f"gpu_pass.heads.{slot}.model",
                _ref(_get(head, f"gpu_pass.heads.{slot}", "model"), f"gpu_pass.heads.{slot}.model"),
                label,
            )
        )
    out: list[SlotSpec] = []
    parsed: dict[str, ModelSpec] = {}  # only the entries a slot names are validated: S2 reads no other model
    for slot, key, model_id, label in wanted:
        raw = registry.get(model_id)
        if raw is None:
            raise GpuPassConfigError(f"{key}: {model_id!r} is not a key of models")
        spec = parsed.get(model_id) or parsed.setdefault(model_id, _model(model_id, raw))
        if spec.adapter not in SLOT_ADAPTERS[slot]:
            allowed = SLOT_ADAPTERS[slot]
            need = repr(allowed[0]) if len(allowed) == 1 else f"one of {list(allowed)}"
            raise GpuPassConfigError(
                f"{key}: models.{model_id}.adapter is {spec.adapter!r}, the slot {slot} needs {need}"
            )
        out.append(SlotSpec(slot, spec, label, details.get(slot)))
    return tuple(sorted(out, key=lambda s: SLOT_ORDER.index(s.slot)))


def _detector_head(head: Mapping[str, Any], nsfw_level_on: bool) -> DetectorHead:
    """`gpu_pass.heads.nudenet` beyond `enabled` and `model`. The class names are the artifact's: they are compared with
    the loaded file's own list by the pass (`shard._check_detector_classes`), here only the shape is checked."""
    where = "gpu_pass.heads.nudenet"
    raw = _get(head, where, "class_levels")
    if not isinstance(raw, Mapping) or not raw:
        raise GpuPassConfigError(f"{where}.class_levels must be a non-empty mapping of class name to level")
    for name, level in raw.items():
        if not isinstance(name, str) or not name:
            raise GpuPassConfigError(f"{where}.class_levels has a key that is not a class name: {name!r}")
        if level not in DETECTOR_LEVELS:
            raise GpuPassConfigError(
                f"{where}.class_levels.{name} must be one of {', '.join(DETECTOR_LEVELS)}, got {level!r}"
            )
    if "explicit" not in raw.values():
        raise GpuPassConfigError(
            f"{where}.class_levels maps no class to explicit: the signal nudenet_explicit would never exist"
        )
    run = _block(head, where, name="run_on")
    mode = _enum(run, f"{where}.run_on", "mode", NUDENET_RUN_MODES)
    cut_raw = run.get("min_nsfw_level", Ellipsis)
    if cut_raw is Ellipsis:
        raise GpuPassConfigError(f"{where}.run_on.min_nsfw_level is missing")
    if mode == "all":
        if cut_raw is not None:
            raise GpuPassConfigError(f"{where}.run_on.min_nsfw_level must be null when mode is all")
        cut = None
    else:
        if not nsfw_level_on:
            raise GpuPassConfigError(
                f"{where}.run_on.mode nsfw_level_at_least needs gpu_pass.heads.nsfw_level.enabled (the gate reads it)"
            )
        cut = _number(run, f"{where}.run_on", "min_nsfw_level", allow_zero=True)
    return DetectorHead(tuple(sorted((str(k), str(v)) for k, v in raw.items())), mode, cut)


def _download(block: Mapping[str, Any]) -> DownloadSettings:
    where = "model_store.download"
    enabled = block.get("enabled")
    if not isinstance(enabled, bool):
        raise GpuPassConfigError(f"{where}.enabled must be true or false")
    endpoint = _get(block, where, "hub_endpoint")
    if not isinstance(endpoint, str) or not endpoint.startswith(("https://", "http://")):
        raise GpuPassConfigError(f"{where}.hub_endpoint must be an http(s) URL, got {endpoint!r}")
    token = _get(block, where, "token_key_file", allow_none=True)
    if token is not None and (not isinstance(token, str) or not token):
        raise GpuPassConfigError(f"{where}.token_key_file must be null or a file under .secrets/")
    if token is not None and not secret_may_travel(endpoint):
        raise GpuPassConfigError(
            f"{where}.token_key_file is set but hub_endpoint {endpoint!r} is not https (or a loopback host): "
            "the token would travel in clear text"
        )
    timeouts = _block(block, where, name="timeouts")
    retries = _block(block, where, name="retries")
    claim = _block(block, where, name="claim")
    stale = _number(claim, f"{where}.claim", "stale_s")
    poll = _number(claim, f"{where}.claim", "poll_s")
    wait = _number(claim, f"{where}.claim", "wait_timeout_s")
    if wait <= stale + poll:
        # a waiter that gives up before a dead owner's claim can be taken over would never take it over
        raise GpuPassConfigError(
            f"{where}.claim.wait_timeout_s ({wait:g}) must exceed claim.stale_s + claim.poll_s ({stale + poll:g})"
        )
    return DownloadSettings(
        enabled=enabled,
        max_total_bytes=int(_number(block, where, "max_total_gb") * 1024**3),
        hub_endpoint=endpoint.rstrip("/"),
        token_key_file=token,
        block_bytes=_int(block, where, "block_kb", 1) * 1024,
        parallel_files=_int(block, where, "parallel_files", 1),
        connect_s=_number(timeouts, f"{where}.timeouts", "connect_s"),
        read_s=_number(timeouts, f"{where}.timeouts", "read_s"),
        retries=_int(retries, f"{where}.retries", "max", 0),
        backoff_s=_number(retries, f"{where}.retries", "backoff_s", allow_zero=True),
        claim_stale_s=stale,
        claim_poll_s=poll,
        claim_wait_timeout_s=wait,
    )


def parse_model_entry(name: str, raw: Any) -> ModelSpec:
    """One registry entry validated like the S2 slots do (S3 reads its text model through it)."""
    return _model(name, raw)


def _ref(value: Any, key: str) -> str:
    if isinstance(value, Sentinel) or not isinstance(value, str) or not value:
        raise GpuPassConfigError(f"{key} must name a key of models (it holds {value!r})")
    return value


def _model(name: str, raw: Any) -> ModelSpec:
    where = f"models.{name}"
    if not isinstance(raw, Mapping):
        raise GpuPassConfigError(f"{where} must be a mapping")
    adapter = _enum(raw, where, "adapter", GPU_ADAPTERS)
    files_raw = _get(raw, where, "files")
    if not isinstance(files_raw, list | tuple) or not files_raw:
        raise GpuPassConfigError(f"{where}.files must be a non-empty list")
    files: list[ArtifactFile] = []
    for n, item in enumerate(files_raw):
        fwhere = f"{where}.files[{n}]"
        if not isinstance(item, Mapping):
            raise GpuPassConfigError(f"{fwhere} must be a mapping")
        digest = _get(item, fwhere, "sha256")
        if not isinstance(digest, str) or len(digest) != 64 or not set(digest) <= _SHA256_CHARS:
            raise GpuPassConfigError(f"{fwhere}.sha256 must be 64 lower-case hex characters")
        path = _get(item, fwhere, "path")
        if not isinstance(path, str) or not path:
            raise GpuPassConfigError(f"{fwhere}.path must be a relative path")
        files.append(ArtifactFile(path, _int(item, fwhere, "size_bytes", 1), digest))
    if len({f.path for f in files}) != len(files):
        raise GpuPassConfigError(f"{where}.files lists a path twice")
    inp = _block(raw, where, name="input")
    iwhere = f"{where}.input"
    resize = _enum(inp, iwhere, "resize", GPU_RESIZES)
    size_raw = _get(inp, iwhere, "size", allow_none=True)
    if resize in ("none", "multiple_of"):  # no square side: the thumbnail's own size, or each side rounded
        if size_raw is not None:
            raise GpuPassConfigError(f"{iwhere}.size must be null when resize is {resize}")
        size = None
    else:
        size = _int(inp, iwhere, "size", 1)
    prompted = adapter in GPU_PROMPTED_ADAPTERS
    for key in ("max_pixels", "system_prompt"):
        if not prompted and inp.get(key) is not None:
            raise GpuPassConfigError(f"{iwhere}.{key} is refused by the adapter {adapter} (it takes none)")
    max_pixels: int | None = None
    system_prompt: str | None = None
    if prompted:
        if resize != "none" or input_mean_or_std_set(inp):
            # the checkpoint's processor resizes (dynamic resolution) and normalises itself: a second resize or
            # normalisation here would be applied twice
            raise GpuPassConfigError(
                f"{iwhere}: the adapter {adapter} needs resize none and null mean and std (its processor does both)"
            )
        max_pixels = _int(inp, iwhere, "max_pixels", 1)
        system_prompt = _get(inp, iwhere, "system_prompt")
        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise GpuPassConfigError(f"{iwhere}.system_prompt must be a non-empty text")
    text_det = adapter in TEXT_DETECTOR_ADAPTERS
    if text_det != (resize == "multiple_of"):
        raise GpuPassConfigError(
            f"{iwhere}.resize multiple_of is the resize of the adapter onnx_text_detector and of no other adapter "
            f"(the adapter is {adapter}, the resize {resize})"
        )
    extras: dict[str, Any] = {}
    for key in ("multiple_of", "limit_side_len", "limit_type", "max_side_limit", "channel_order"):
        if not text_det and inp.get(key) is not None:
            raise GpuPassConfigError(f"{iwhere}.{key} is refused by the adapter {adapter} (it takes none)")
    if text_det:
        extras = {
            "multiple_of": _int(inp, iwhere, "multiple_of", 1),
            "limit_side_len": _int(inp, iwhere, "limit_side_len", 1),
            "limit_type": _enum(inp, iwhere, "limit_type", TEXT_LIMIT_TYPES),
            "max_side_limit": _int(inp, iwhere, "max_side_limit", 1),
            "channel_order": _enum(inp, iwhere, "channel_order", CHANNEL_ORDERS),
        }
        if extras["multiple_of"] > extras["max_side_limit"]:
            raise GpuPassConfigError(f"{iwhere}.multiple_of must not exceed {iwhere}.max_side_limit")
    mistral = adapter == "mistral_embedding_vision"
    for key in ("mistral_transform", "mistral_size"):
        if not mistral and inp.get(key) is not None:
            raise GpuPassConfigError(f"{iwhere}.{key} is refused by the adapter {adapter}")
    if adapter in ("mistral_embedding_vision", "mistral_embedding_text"):
        if resize != "none" or input_mean_or_std_set(inp):
            raise GpuPassConfigError(f"{iwhere}: {adapter} needs resize none and null mean and std")
    if mistral:
        extras["mistral_transform"] = _enum(
            inp, iwhere, "mistral_transform", ("keep_ratio", "squash", "center_crop")
        )
        extras["mistral_size"] = _int(inp, iwhere, "mistral_size", 1)
    resample_raw = _get(inp, iwhere, "resample", allow_none=True)
    if adapter == "mistral_embedding_text":
        if resample_raw is not None:
            raise GpuPassConfigError(f"{iwhere}.resample must be null for the text adapter")
        resample = None
    elif adapter == "mistral_embedding_vision":
        resample = _enum(inp, iwhere, "resample", ("CV2_AREA", "BICUBIC"))
    else:
        resample = _resample(resample_raw, f"{iwhere}.resample")
    input_spec = InputSpec(
        resize=resize,
        size=size,
        resample=resample,
        mean=_triple(inp, iwhere, "mean"),
        std=_triple(inp, iwhere, "std"),
        max_pixels=max_pixels,
        system_prompt=system_prompt,
        **extras,
    )
    if text_det and (input_spec.mean is None or input_spec.std is None):
        raise GpuPassConfigError(f"{iwhere}: the adapter {adapter} needs a mean and std")
    if input_spec.std is not None and any(s == 0 for s in input_spec.std):
        raise GpuPassConfigError(f"{iwhere}.std must not contain zero")
    if adapter == "pyiqa_metric" and (input_spec.mean is not None or input_spec.std is not None):
        # the metric's own network normalises, and its input contract is an RGB tensor in [0, 1]
        raise GpuPassConfigError(f"{iwhere}.mean and .std must be null for the adapter pyiqa_metric")
    metric = raw.get("metric")
    if (adapter == "pyiqa_metric") != (metric is not None):
        raise GpuPassConfigError(
            f"{where}.metric is required by the adapter pyiqa_metric and refused by the others"
        )
    if metric is not None and (not isinstance(metric, str) or not metric):
        raise GpuPassConfigError(f"{where}.metric must be a metric name")
    onnx_raw = raw.get("onnx")
    if (adapter in ONNX_ADAPTERS) != (onnx_raw is not None):
        raise GpuPassConfigError(
            f"{where}.onnx is required by the adapters {', '.join(ONNX_ADAPTERS)} and refused by the others"
        )
    onnx = _onnx(onnx_raw, f"{where}.onnx") if onnx_raw is not None else None
    if onnx is not None:
        # an ONNX file is a float32 graph: no half precision, one file
        if len(files) != 1:
            raise GpuPassConfigError(f"{where}.files must list exactly one file for the adapter {adapter}")
        if raw.get("precision") != "fp32":
            raise GpuPassConfigError(f"{where}.precision must be fp32 for the adapter {adapter}")
        # the YOLO detector's input is a [0, 1] square: no mean and std
        if adapter == "onnx_detector" and (
            input_spec.resize not in ("squash", "pad")
            or input_spec.mean is not None
            or input_spec.std is not None
        ):
            raise GpuPassConfigError(
                f"{iwhere} for the adapter onnx_detector needs resize squash or pad and null mean and std"
            )
    post_raw = raw.get("postprocess")
    if text_det != (post_raw is not None):
        raise GpuPassConfigError(
            f"{where}.postprocess is required by the adapter onnx_text_detector and refused by the others"
        )
    postprocess = _postprocess(post_raw, f"{where}.postprocess") if post_raw is not None else None
    dim_raw = raw.get("output_dim")
    if (adapter in EMBEDDING_ADAPTERS) != (dim_raw is not None):
        raise GpuPassConfigError(
            f"{where}.output_dim is required by the vector adapters and refused by the others"
        )
    repo, rev = _get(raw, where, "repository"), _get(raw, where, "revision")
    for key, val in (("repository", repo), ("revision", rev)):
        if not isinstance(val, str) or not val:
            raise GpuPassConfigError(f"{where}.{key} must be a non-empty string")
    source = _enum(raw, where, "source", GPU_SOURCES)
    if source == "url":  # one pinned file: its URL is the repository, its SHA-256 is the identity
        if len(files) != 1:
            raise GpuPassConfigError(f"{where}.files must list exactly one file when source is url")
        if not repo.startswith(("https://", "http://")):
            raise GpuPassConfigError(f"{where}.repository must be the file's http(s) URL when source is url")
        if rev != f"sha256:{files[0].sha256}":
            raise GpuPassConfigError(
                f"{where}.revision must be 'sha256:' plus the file's SHA-256 when source is url (the file is its identity)"
            )
    folder = _get(raw, where, "path", allow_none=True)
    if folder is not None and (not isinstance(folder, str) or not folder):
        raise GpuPassConfigError(f"{where}.path must be null or a folder path")
    platforms = raw.get("platform")
    licence = raw.get("licence")
    is_mistral = adapter in ("mistral_embedding_vision", "mistral_embedding_text")
    if is_mistral or platforms is not None:
        if (
            not isinstance(platforms, list | tuple)
            or not platforms
            or any(not isinstance(item, str) or not item for item in platforms)
        ):
            raise GpuPassConfigError(f"{where}.platform must be a non-empty list of platform names")
        if len(set(platforms)) != len(platforms):
            raise GpuPassConfigError(f"{where}.platform must not contain duplicates")
    if (is_mistral or licence is not None) and (not isinstance(licence, str) or not licence):
        raise GpuPassConfigError(f"{where}.licence must be a non-empty SPDX identifier")
    return ModelSpec(
        model_id=name,
        adapter=adapter,
        source=source,
        path=folder,
        repository=repo,
        revision=rev,
        files=tuple(files),
        precision=_enum(raw, where, "precision", GPU_PRECISIONS),
        batch_size=_int(raw, where, "batch_size", 1),
        # a CPU provider holds no VRAM: only then is a declared working set of 0 accepted
        vram_gb=_number(raw, where, "vram_gb", allow_zero=onnx is not None and onnx.provider == "cpu"),
        input=input_spec,
        metric=metric,
        output_dim=_int(raw, where, "output_dim", 1) if dim_raw is not None else None,
        onnx=onnx,
        postprocess=postprocess,
        platform=tuple(platforms) if platforms is not None else None,
        licence=licence,
    )


def _postprocess(raw: Any, where: str) -> PostprocessSpec:
    if not isinstance(raw, Mapping):
        raise GpuPassConfigError(f"{where} must be a mapping")
    stray = sorted(
        set(raw)
        - {"binarize_thresh", "box_thresh", "unclip_ratio", "min_box_side", "max_candidates", "area_mode"}
    )
    if stray:
        raise GpuPassConfigError(f"{where}.{stray[0]} is not a key of the post-processing")
    binarize = _number(raw, where, "binarize_thresh")
    if binarize >= 1:  # a probability map: a cut at 1 would binarise nothing
        raise GpuPassConfigError(f"{where}.binarize_thresh must be below 1, got {binarize!r}")
    box = _number(raw, where, "box_thresh", allow_zero=True)
    if box > 1:
        raise GpuPassConfigError(f"{where}.box_thresh must be in [0, 1], got {box!r}")
    return PostprocessSpec(
        binarize_thresh=binarize,
        box_thresh=box,
        unclip_ratio=_number(raw, where, "unclip_ratio"),
        min_box_side=_number(raw, where, "min_box_side"),
        max_candidates=_int(raw, where, "max_candidates", 1),
        area_mode=_enum(raw, where, "area_mode", TEXT_AREA_MODES),
    )


def _onnx(raw: Any, where: str) -> OnnxOptions:
    if not isinstance(raw, Mapping):
        raise GpuPassConfigError(f"{where} must be a mapping")
    return OnnxOptions(
        provider=_enum(raw, where, "provider", ONNX_PROVIDERS),
        intra_op_threads=_int(raw, where, "intra_op_threads", 1),
        inter_op_threads=_int(raw, where, "inter_op_threads", 1),
    )


def input_mean_or_std_set(inp: Mapping[str, Any]) -> bool:
    return inp.get("mean") is not None or inp.get("std") is not None


def _resample(value: Any, key: str) -> str:
    from PIL import Image

    if not isinstance(value, str) or value not in Image.Resampling.__members__:
        raise GpuPassConfigError(
            f"{key} must be a name of PIL.Image.Resampling ({', '.join(Image.Resampling.__members__)}), got {value!r}"
        )
    return value


def _triple(block: Mapping[str, Any], where: str, key: str) -> tuple[float, float, float] | None:
    value = _get(block, where, key, allow_none=True)
    if value is None:
        return None
    if (
        not isinstance(value, list | tuple)
        or len(value) != 3
        or not all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
    ):
        raise GpuPassConfigError(f"{where}.{key} must be null or three numbers")
    return (float(value[0]), float(value[1]), float(value[2]))


def _get(block: Mapping[str, Any], where: str, key: str, *, allow_none: bool = False) -> Any:
    if key not in block:
        raise GpuPassConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise GpuPassConfigError(f"{where}.{key} still holds the sentinel {value.name!r}; set a real value")
    if value is None and not allow_none:
        raise GpuPassConfigError(f"{where}.{key} must not be null")
    return value


def worker_key(block: Mapping[str, Any], where: str, key: str, error: type[ValueError]) -> float | None:
    """A machine-measured GPU worker key (T-GPUSTART fix round 1, R2-5): a number > 0, or None while it still holds
    its sentinel (`deploy_required` until measured). A mode that starts no GPU worker builds these settings too, so
    the sentinel is refused only by `measured`, where S2, S3 or S4 build their bounds; missing or another value is
    refused here."""
    if isinstance(block.get(key), Sentinel):
        return None
    try:
        return _number(block, where, key)
    except GpuPassConfigError as exc:
        raise error(str(exc)) from None


def measured(value: float | None, path: str, error: type[ValueError]) -> float:
    """The value of a `worker_key`; its sentinel is refused (R2-5: only a stage that starts GPU workers calls this)."""
    if value is None:
        raise error(f"{path} still holds its sentinel; a GPU worker stage needs the measured value")
    return value


def _sample_s(block: Mapping[str, Any]) -> float | None:
    """`gpu_pass.profiling.sample_s`: null (no sampler) or a number > 0 and <= `SAMPLE_S_MAX` (the sampler's
    millisecond argument range); missing is refused."""
    if _get(block, "gpu_pass.profiling", "sample_s", allow_none=True) is None:
        return None
    from curation.sampler_limits import SAMPLE_S_MAX  # protocol-bound: nvidia-smi's `-lms` range

    value = _number(block, "gpu_pass.profiling", "sample_s")
    if value > SAMPLE_S_MAX:
        raise GpuPassConfigError(f"gpu_pass.profiling.sample_s must be <= {SAMPLE_S_MAX:g}, got {value!r}")
    return value


def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    key = name or where
    label = f"{where}.{name}" if name else where
    if key not in values:
        raise GpuPassConfigError(f"{label} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise GpuPassConfigError(f"{label} must be a mapping")
    return block


def _adopt_list(runtime: Mapping[str, Any]) -> tuple[str, ...]:
    try:
        return parse_adopt_list(runtime)
    except ValueError as exc:
        raise GpuPassConfigError(str(exc)) from None


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise GpuPassConfigError(f"{where}.{key} must be an integer >= {low}, got {value!r}")
    return value


def _number(block: Mapping[str, Any], where: str, key: str, *, allow_zero: bool = False) -> float:
    value = _get(block, where, key)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or value != value
        or value in (float("inf"),)
    ):
        raise GpuPassConfigError(f"{where}.{key} must be a number, got {value!r}")
    if value < 0 or (value == 0 and not allow_zero):
        raise GpuPassConfigError(f"{where}.{key} must be {'>= 0' if allow_zero else '> 0'}, got {value!r}")
    return float(value)


def _enum(block: Mapping[str, Any], where: str, key: str, allowed: tuple[str, ...]) -> str:
    value = _get(block, where, key)
    if value not in allowed:
        raise GpuPassConfigError(f"{where}.{key} must be one of {', '.join(allowed)}, got {value!r}")
    return str(value)
