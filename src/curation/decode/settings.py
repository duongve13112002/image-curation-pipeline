"""Validated settings of the decode pass (S0 + S1). Every operational value comes from the profile; a missing,
mistyped, sentinel or out-of-range value is refused with its dotted key (AGENTS.md section 5)."""

from __future__ import annotations

import importlib
import math
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.ground_truth.config import ReferenceFolder, _folder_filename, compare_of
from curation.ground_truth.errors import GroundTruthConfigError
from curation.profile.adopt import parse_adopt_list
from curation.profile.paths import info_root_conflicts, source_root_conflicts
from curation.profile.sentinels import Sentinel
from curation.profile.waits import local_interval

from .opencv_guard import load_opencv, opencv_pixel_limit

# Values the stage implements for enum-like keys. Each is a behaviour the code branches on (not a deployment choice).
OTHER_MULTI_FRAME = ("first_frame_and_flag", "first_frame", "animated")
ANIMATED_FORMATS = ("gif", "apng", "webp")
FALLBACK_DECODERS = ("vips", "opencv")
ALPHA_MODES = ("composite", "discard")
ICC_MODES = ("to_srgb", "ignore")
JPEG_SUBSAMPLINGS = ("4:4:4", "4:2:2", "4:2:0")  # the named values Pillow's JPEG writer maps to 0, 1, 2
SOURCE_MODES = ("folder", "free_style")
PHASH_BITS = 144  # artifact-bound: the table column is `phash144` (contracts/README.md)
MAX_PHASH_GRID = 64


class DecodeConfigError(ValueError):
    """A profile value the decode pass cannot use; the message starts with the dotted key."""


@dataclass(frozen=True, slots=True)
class ThumbColor:
    alpha: str
    background_rgb: tuple[int, int, int]
    icc: str


@dataclass(frozen=True, slots=True)
class SourceSpec:
    id: str
    root: str
    mode: str
    concept_csv: (
        str | None
    )  # None: no CSV; "auto": the folder-mode auto name; else a path relative to the root
    # `input.sources[].info_root` (T-REFINFO B2, decision 274): a read-only tree that mirrors the source's folders and
    # holds only concept text files and reference folders; None: no info tree
    info_root: str | None = None


def info_root_of(item: Mapping[str, Any], where: str, mode: Any, root: Any) -> str | None:
    """The validated `info_root` of one source mapping (None when null or absent from a raw test mapping; the profile
    model refuses a missing key). A set value on a `free_style` source is refused (folder names are ignored there, so
    the tree could never apply), as is the same text as the root (overlap with the data root and links are checked
    where locations resolve: the profile rule `info_root_disjoint` and `check_info_root`)."""
    value = item.get("info_root")
    if value is None:
        return None
    if isinstance(value, Sentinel) or not isinstance(value, str) or not value:
        raise DecodeConfigError(f"{where}.info_root must be null or a path or URI, got {value!r}")
    if mode != "folder":
        raise DecodeConfigError(
            f"{where}.info_root is set on a {mode} source: an info tree mirrors concept folders, which only folder "
            "mode has; set it to null or the mode to folder"
        )
    if value == root:
        raise DecodeConfigError(f"{where}.info_root equals its root: the info tree must be a separate folder")
    return value


def check_source_roots(project_root: Path, sources: Iterable[tuple[str, str]]) -> None:
    """Refuse two sources whose roots are equal or nested, compared after resolving links now (decision 284). The same
    function as the profile rule `source_roots_disjoint` (`source_root_conflicts`), so the two cannot disagree.
    `sources` are (source id, root)."""
    for _, message in source_root_conflicts(project_root, list(sources)):
        raise DecodeConfigError(message)


def check_info_roots(
    project_root: Path, data_root: str, sources: Iterable[tuple[str, str | None, str | None]]
) -> None:
    """Refuse an info tree that overlaps (is, holds or lies inside) any source's root, another info tree or the data
    root, compared after resolving links now (a link made after the profile loaded is seen here). `sources` are
    (source id, root, info_root); the message names both sources and both paths."""
    labelled = [(f"input.sources[{sid}]", root, info) for sid, root, info in sources]
    for _, message in info_root_conflicts(project_root, labelled, data_root):
        raise DecodeConfigError(message)


def check_info_root(project_root: Path, data_root: str, sid: str, root: str, info_root: str | None) -> None:
    """`check_info_roots` for one source alone (its own root and the data root)."""
    check_info_roots(project_root, data_root, [(sid, root, info_root)])


@dataclass(frozen=True, slots=True)
class DecodeSettings:
    # integrity
    max_image_pixels: int
    decode_fallbacks: tuple[str, ...]
    animated_formats: frozenset[str]
    other_multi_frame: str
    min_side_px: int | None  # None while the profile holds a fit_from_* sentinel
    decode_time_limit_s: float
    worker_start_timeout_s: float
    teardown_timeout_s: float
    max_file_bytes: int
    # features
    phash_bits: int
    working_size_long_side: int
    # paths
    thumb_long_side: int
    thumb_jpeg_quality: int
    thumb_color: ThumbColor
    # a name of PIL.Image.Resampling; ONE key for two resizes: the thumbnail and the working-size image that sharpness
    # and tone are measured on (one experiment variable of A8; docs/stages/S1-features.md)
    thumb_resample: str
    thumb_jpeg_subsampling: str
    # runtime
    cpu_workers: int  # resolved: "auto" is replaced by the detected count
    shard_size: int
    resume: bool
    retry_limit: int
    redo_undecided_shards: bool
    # input
    sources: tuple[SourceSpec, ...]
    concept_text_names: tuple[str, ...]  # empty when concept text files are disabled
    concept_csv_auto_name: str
    exclude_concept_files: bool
    # `input.folder_mode.reference_folder` (decisions 273, 274): its images go to reference shards of folder-mode sources
    reference: ReferenceFolder
    # `runtime.adopt_stale_config` (T-ADOPTSTALE): the stages whose committed shards survive a config-only change
    adopt_stale_config: tuple[str, ...] = ()

    @classmethod
    def from_values(
        cls, values: Mapping[str, Any], *, workers_detector: Callable[[], int] | None = None
    ) -> DecodeSettings:
        """Validate the blocks `input`, `paths`, `runtime`, `integrity` and `features` of a profile mapping."""
        integrity = _block(values, "integrity")
        features = _block(values, "features")
        paths = _block(values, "paths")
        runtime = _block(values, "runtime")
        inp = _block(values, "input")
        grid = _int(features, "features", "phash_bits", 1)
        if grid != PHASH_BITS:
            raise DecodeConfigError(
                f"features.phash_bits is {grid}: the table column is `phash144`, so only {PHASH_BITS} is "
                "supported (a different width needs a contract change)"
            )
        animated = _names(integrity, "integrity", "animated_formats", ANIMATED_FORMATS)
        fallbacks = _names(integrity, "integrity", "decode_fallbacks", FALLBACK_DECODERS, ordered=True)
        omf = _enum(integrity, "integrity", "other_multi_frame", OTHER_MULTI_FRAME)
        min_side = _get(integrity, "integrity", "min_side_px")
        min_side_px = (
            None if isinstance(min_side, Sentinel) else _int(integrity, "integrity", "min_side_px", 1)
        )
        listing = _block(inp, "input.listing", name="listing")
        if listing.get("decode_to_detect") is not True:
            raise DecodeConfigError(
                "input.listing.decode_to_detect must be true: a non-image is found by decoding (R-019)"
            )
        exclude = _get(listing, "input.listing", "exclude_concept_files")
        if not isinstance(exclude, bool):
            raise DecodeConfigError("input.listing.exclude_concept_files must be true or false")
        folder_mode = _block(inp, "input.folder_mode", name="folder_mode")
        text_file = _block(folder_mode, "input.folder_mode.concept_text_file", name="concept_text_file")
        enabled = _get(text_file, "input.folder_mode.concept_text_file", "enabled")
        if not isinstance(enabled, bool):
            raise DecodeConfigError("input.folder_mode.concept_text_file.enabled must be true or false")
        names = _get(text_file, "input.folder_mode.concept_text_file", "names")
        if not isinstance(names, list | tuple) or not all(isinstance(n, str) and n for n in names):
            raise DecodeConfigError("input.folder_mode.concept_text_file.names must be a list of file names")
        csv = _block(folder_mode, "input.folder_mode.concept_csv", name="concept_csv")
        auto_name = _get(csv, "input.folder_mode.concept_csv", "auto_name")
        if not isinstance(auto_name, str) or not auto_name:
            raise DecodeConfigError("input.folder_mode.concept_csv.auto_name must be a file name")
        try:
            names = [_folder_filename(name, "input.folder_mode.concept_text_file.names") for name in names]
            auto_name = _folder_filename(auto_name, "input.folder_mode.concept_csv.auto_name")
            reference = ReferenceFolder.from_values(
                _get(folder_mode, "input.folder_mode", "reference_folder"),
                compare_of(_block(folder_mode, "input.folder_mode.keyword_compare", name="keyword_compare")),
            )
        except GroundTruthConfigError as exc:
            raise DecodeConfigError(str(exc)) from None
        raw_sources = _get(inp, "input", "sources")
        if not isinstance(raw_sources, list | tuple) or not raw_sources:
            raise DecodeConfigError("input.sources must be a non-empty list")
        sources: list[SourceSpec] = []
        for n, item in enumerate(raw_sources):
            where = f"input.sources[{n}]"
            if not isinstance(item, Mapping):
                raise DecodeConfigError(f"{where} must be a mapping")
            sid, root = item.get("id"), item.get("root")
            if not isinstance(sid, str) or not sid:
                raise DecodeConfigError(f"{where}.id must be a non-empty string")
            if isinstance(root, Sentinel) or not isinstance(root, str) or not root:
                raise DecodeConfigError(f"{where}.root must be set to a path or URI (it holds {root!r})")
            mode = item.get("mode")
            if mode not in SOURCE_MODES:
                raise DecodeConfigError(f"{where}.mode must be one of {', '.join(SOURCE_MODES)}")
            csv_ref = item.get("concept_csv")
            if csv_ref is not None and not isinstance(csv_ref, str):
                raise DecodeConfigError(f"{where}.concept_csv must be 'auto', null or a path")
            sources.append(SourceSpec(sid, root, mode, csv_ref, info_root_of(item, where, mode, root)))
        if len({s.id for s in sources}) != len(sources):
            raise DecodeConfigError("input.sources ids must be unique")
        workers = _get(runtime, "runtime", "cpu_workers")
        if workers == "auto":
            cpu_workers = max(1, (workers_detector or detect_cpu_workers)())
        elif isinstance(workers, int) and not isinstance(workers, bool) and workers >= 1:
            cpu_workers = workers
        else:
            raise DecodeConfigError(f"runtime.cpu_workers must be 'auto' or an integer >= 1, got {workers!r}")
        resume = _get(runtime, "runtime", "resume")
        if not isinstance(resume, bool):
            raise DecodeConfigError("runtime.resume must be true or false")
        try:
            adopt = parse_adopt_list(runtime)
        except ValueError as exc:
            raise DecodeConfigError(str(exc)) from None
        redo = _get(runtime, "runtime", "redo_undecided_shards")
        if not isinstance(redo, bool):
            raise DecodeConfigError("runtime.redo_undecided_shards must be true or false")
        return cls(
            max_image_pixels=_int(integrity, "integrity", "max_image_pixels", 1),
            decode_fallbacks=fallbacks,
            animated_formats=frozenset(animated),
            other_multi_frame=omf,
            min_side_px=min_side_px,
            decode_time_limit_s=_number(integrity, "integrity", "decode_time_limit_s"),
            worker_start_timeout_s=_number(integrity, "integrity", "worker_start_timeout_s"),
            teardown_timeout_s=local_interval(
                runtime.get("teardown_timeout_s"), "runtime.teardown_timeout_s", DecodeConfigError
            ),
            max_file_bytes=_int(integrity, "integrity", "max_file_bytes", 1),
            phash_bits=grid,
            working_size_long_side=_int(features, "features", "working_size_long_side", 1),
            thumb_long_side=_int(paths, "paths", "thumb_long_side", 1),
            thumb_jpeg_quality=_int(paths, "paths", "thumb_jpeg_quality", 1, 100),
            thumb_color=_thumb_color(paths),
            thumb_resample=_resample_name(paths),
            thumb_jpeg_subsampling=_subsampling_name(paths),
            cpu_workers=cpu_workers,
            shard_size=_int(runtime, "runtime", "shard_size", 1),
            resume=resume,
            retry_limit=_int(runtime, "runtime", "retry_limit", 0),
            redo_undecided_shards=redo,
            sources=tuple(sources),
            concept_text_names=tuple(names) if enabled else (),
            concept_csv_auto_name=auto_name,
            exclude_concept_files=exclude,
            reference=reference,
            adopt_stale_config=adopt,
        )

    @classmethod
    def from_config(cls, config: Any) -> DecodeSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def hash_view(self) -> dict[str, Any]:
        """The values that change a result; hashed into the stage hash (docs/execution.md#stage-hash).
        `runtime.*` (workers, shard size, resume, retries, redo of undecided shards), the sources and the worker start
        bound are not results; `min_side_px` is."""
        return {
            "integrity.max_image_pixels": self.max_image_pixels,
            "integrity.decode_fallbacks": list(self.decode_fallbacks),
            "integrity.animated_formats": sorted(self.animated_formats),
            "integrity.other_multi_frame": self.other_multi_frame,
            "integrity.min_side_px": self.min_side_px,
            "integrity.decode_time_limit_s": self.decode_time_limit_s,
            "integrity.max_file_bytes": self.max_file_bytes,
            "features.phash_bits": self.phash_bits,
            "features.working_size_long_side": self.working_size_long_side,
            "paths.thumb_long_side": self.thumb_long_side,
            "paths.thumb_jpeg_quality": self.thumb_jpeg_quality,
            "paths.thumb_resample": self.thumb_resample,
            "paths.thumb_jpeg_subsampling": self.thumb_jpeg_subsampling,
            "paths.thumb_color": {
                "alpha": self.thumb_color.alpha,
                "background_rgb": list(self.thumb_color.background_rgb),
                "icc": self.thumb_color.icc,
            },
        }


def detect_cpu_workers() -> int:
    """`runtime.cpu_workers: auto`: the CPUs this process may use, capped by a cgroup CPU quota when one is set
    (Kubernetes limits are cgroup quotas; `os.cpu_count` ignores them)."""
    affinity = getattr(os, "sched_getaffinity", None)  # Windows and macOS have no affinity call
    count = len(affinity(0)) if affinity is not None else (os.cpu_count() or 1)
    quota = _cgroup_quota()
    if quota is not None:
        count = min(count, max(1, math.ceil(quota)))
    return count


CGROUP_V2_CPU_MAX = "/sys/fs/cgroup/cpu.max"  # protocol-bound: Linux kernel interface paths
CGROUP_V1_QUOTA = "/sys/fs/cgroup/cpu/cpu.cfs_quota_us"
CGROUP_V1_PERIOD = "/sys/fs/cgroup/cpu/cpu.cfs_period_us"


def _cgroup_quota(
    v2: str = CGROUP_V2_CPU_MAX, v1_quota: str = CGROUP_V1_QUOTA, v1_period: str = CGROUP_V1_PERIOD
) -> float | None:
    """CPUs granted by a cgroup quota (v2 `cpu.max`, else v1), or None when there is no quota or no cgroup."""
    try:
        with open(v2, encoding="ascii") as fh:  # cgroup v2: "<quota|max> <period>"
            first, period = fh.read().split()[:2]
        return None if first == "max" else int(first) / int(period)
    except (OSError, ValueError):
        pass
    try:
        with open(v1_quota, encoding="ascii") as q, open(v1_period, encoding="ascii") as p:
            quota, period_v1 = int(q.read()), int(p.read())
        return None if quota <= 0 else quota / period_v1
    except (OSError, ValueError):
        return None


def ensure_decoders_available(
    settings: DecodeSettings, *, importer: Callable[[str], Any] = importlib.import_module
) -> None:
    """Refuse at start, naming the decoder, when a configured decoder cannot be used; never skip one (R-003).
    Pillow, pillow-heif and numpy are required by the pass itself."""
    for module in ("PIL", "numpy", "pillow_heif"):
        try:
            importer(module)
        except ImportError as exc:
            raise DecodeConfigError(f"required decoder library {module!r} is not installed ({exc})") from exc
    for name in settings.decode_fallbacks:
        if name == "vips":
            raise DecodeConfigError(
                "integrity.decode_fallbacks names 'vips', but this build has no libvips adapter: pyvips-binary "
                "needs pyvips 3.x, which has no binary wheel (docs/note/N122); remove 'vips' or add the adapter"
            )
        if name == "opencv":
            try:
                # parent process: it never decodes, so no refusal here; when it is the importer the pixel guard is set
                load_opencv(opencv_pixel_limit(settings.max_image_pixels), enforce=False, importer=importer)
            except ImportError as exc:
                raise DecodeConfigError(
                    f"integrity.decode_fallbacks names 'opencv' but cv2 is not installed ({exc}); "
                    "install opencv-python-headless into the project .venv"
                ) from exc


# ---- validation helpers ------------------------------------------------------------------------------------
def _block(values: Mapping[str, Any], path: str, *, name: str | None = None) -> Mapping[str, Any]:
    key = name or path
    if key not in values or not isinstance(values[key], Mapping):
        raise DecodeConfigError(f"{path} is missing or not a mapping")
    return values[key]  # type: ignore[no-any-return]


def _get(block: Mapping[str, Any], path: str, key: str) -> Any:
    if key not in block:
        raise DecodeConfigError(f"{path}.{key} is missing (a missing key is refused)")
    return block[key]


def _int(block: Mapping[str, Any], path: str, key: str, low: int, high: int | None = None) -> int:
    value = _get(block, path, key)
    if isinstance(value, Sentinel):
        raise DecodeConfigError(
            f"{path}.{key} holds the sentinel {value.name}: set a real value or run `fit`"
        )
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < low
        or (high is not None and value > high)
    ):
        bound = f">= {low}" if high is None else f"between {low} and {high}"
        raise DecodeConfigError(f"{path}.{key} must be an integer {bound}, got {value!r}")
    return value


def _number(block: Mapping[str, Any], path: str, key: str) -> float:
    value = _get(block, path, key)
    if isinstance(value, Sentinel):
        raise DecodeConfigError(f"{path}.{key} holds the sentinel {value.name}: set a real value")
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise DecodeConfigError(f"{path}.{key} must be a number > 0, got {value!r}")
    return float(value)


def _enum(block: Mapping[str, Any], path: str, key: str, allowed: tuple[str, ...]) -> str:
    value = _get(block, path, key)
    if value not in allowed:
        raise DecodeConfigError(f"{path}.{key} must be one of {', '.join(allowed)}, got {value!r}")
    return str(value)


def _names(
    block: Mapping[str, Any], path: str, key: str, allowed: tuple[str, ...], *, ordered: bool = False
) -> tuple[str, ...]:
    value = _get(block, path, key)
    if not isinstance(value, list | tuple) or any(not isinstance(v, str) for v in value):
        raise DecodeConfigError(f"{path}.{key} must be a list of names from {', '.join(allowed)}")
    if len(set(value)) != len(value):
        raise DecodeConfigError(f"{path}.{key} lists a name twice")
    for v in value:
        if v not in allowed:
            raise DecodeConfigError(f"{path}.{key} has {v!r}; allowed: {', '.join(allowed)}")
    return tuple(value) if ordered else tuple(sorted(value))


def _thumb_color(paths: Mapping[str, Any]) -> ThumbColor:
    block = _get(paths, "paths", "thumb_color")
    if not isinstance(block, Mapping):
        raise DecodeConfigError("paths.thumb_color must be a mapping with alpha, background_rgb and icc")
    alpha = _enum(block, "paths.thumb_color", "alpha", ALPHA_MODES)
    icc = _enum(block, "paths.thumb_color", "icc", ICC_MODES)
    rgb = _get(block, "paths.thumb_color", "background_rgb")
    if (
        not isinstance(rgb, list | tuple)
        or len(rgb) != 3
        or any(not isinstance(c, int) or isinstance(c, bool) or not 0 <= c <= 255 for c in rgb)
    ):
        raise DecodeConfigError("paths.thumb_color.background_rgb must be three integers between 0 and 255")
    return ThumbColor(alpha, (rgb[0], rgb[1], rgb[2]), icc)


def _resample_name(paths: Mapping[str, Any]) -> str:
    """A member name of the installed Pillow's `Image.Resampling` (what `Image.resize` accepts), not a guess."""
    from PIL import Image

    value = _get(paths, "paths", "thumb_resample")
    if isinstance(value, Sentinel) or not isinstance(value, str) or value not in Image.Resampling.__members__:
        known = ", ".join(Image.Resampling.__members__)
        raise DecodeConfigError(f"paths.thumb_resample must be one of {known}, got {value!r}")
    return value


def _subsampling_name(paths: Mapping[str, Any]) -> str:
    """One of the named chroma subsamplings, each proven accepted by the installed Pillow's JPEG writer."""
    import io

    from PIL import Image

    value = _get(paths, "paths", "thumb_jpeg_subsampling")
    if isinstance(value, str) and value in JPEG_SUBSAMPLINGS:
        try:
            Image.new("RGB", (8, 8)).save(io.BytesIO(), "JPEG", subsampling=value)
            return value
        except (ValueError, OSError, KeyError):
            pass
    raise DecodeConfigError(
        f"paths.thumb_jpeg_subsampling must be one of {', '.join(JPEG_SUBSAMPLINGS)} (and accepted by the "
        f"installed Pillow), got {value!r}"
    )
