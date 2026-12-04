"""Validated settings of the ground-truth builder: the `ground_truth` block and the `input.folder_mode` block.

The profile loader validates the same keys (src/curation/profile/model.py); this module validates again from a plain
mapping, as the storage layer does, so the builder refuses a missing or invalid value before it writes any file
and a test can pass explicit values. Nothing here has a default: a missing key is refused (AGENTS.md section 5).
"""

from __future__ import annotations

import codecs
import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .errors import GroundTruthConfigError
from .keywords import Compare

BASELINE = (
    "gold_baseline"  # protocol-bound: always built, has no profile block (docs/stages/G-ground-truth.md)
)
NORMALIZATIONS = ("NFC", "NFD", "NFKC", "NFKD")
TRANSFORM_OPS = ("resize", "reencode", "crop")
SENTINEL_DESIGN = "design_required"
FORMAT_VERSION = "gt-3"  # artifact-bound: content-grouped splits and CSV metadata change scenario output


def _bad(path: str, message: str) -> GroundTruthConfigError:
    return GroundTruthConfigError(f"{path}: {message}")


def need(block: Mapping[str, Any], path: str, key: str) -> Any:
    if not isinstance(block, Mapping) or key not in block:
        raise _bad(f"{path}.{key}", "missing")
    return block[key]


def only_keys(block: Any, path: str, keys: tuple[str, ...]) -> Mapping[str, Any]:
    if not isinstance(block, Mapping):
        raise _bad(path, f"must be a mapping, got {type(block).__name__}")
    extra = sorted(set(block) - set(keys))
    if extra:
        raise _bad(path, f"unknown key(s) {extra}")
    for key in keys:
        if key not in block:
            raise _bad(f"{path}.{key}", "missing")
    return block


def v_int(lo: int) -> Callable[[Any, str], int]:
    def check(value: Any, path: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < lo:
            raise _bad(path, f"must be an integer >= {lo}, got {value!r}")
        return value

    return check


def _number(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(path, f"must be a finite number, got {value!r}")
    try:
        # an int beyond float range makes `float()` (and `math.isfinite`) raise OverflowError: refuse it with the key
        num = float(value)
    except OverflowError:
        raise _bad(path, "must be a finite number, got an integer outside the float range") from None
    if not math.isfinite(num):
        raise _bad(path, f"must be a finite number, got {value!r}")
    return num


def v_fraction_closed(value: Any, path: str) -> float:
    """A number in (0, 1]."""
    num = _number(value, path)
    if not 0 < num <= 1:
        raise _bad(path, f"must be in (0, 1], got {value!r}")
    return num


def v_fraction_open(value: Any, path: str) -> float:
    """A number in (0, 1)."""
    num = _number(value, path)
    if not 0 < num < 1:
        raise _bad(path, f"must be in (0, 1), got {value!r}")
    return num


def v_relative(value: Any, path: str) -> str:
    """A project-relative path with forward slashes (checked as `split.pinned` is)."""
    text = v_text(value, path)
    if "\\" in text or text.startswith("/") or ".." in text.split("/") or ":" in text:
        raise _bad(path, f"must be a project-relative path with forward slashes, got {text!r}")
    return text


def v_bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise _bad(path, f"must be true or false, got {value!r}")
    return value


def v_text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise _bad(path, f"must be a non-empty string, got {value!r}")
    return value


def v_enum(*options: str) -> Callable[[Any, str], str]:
    def check(value: Any, path: str) -> str:
        if not isinstance(value, str) or value not in options:
            raise _bad(path, f"must be one of {list(options)}, got {value!r}")
        return value

    return check


def v_encoding(value: Any, path: str) -> str:
    text = v_text(value, path)
    try:
        codecs.lookup(text)
    except LookupError:
        raise _bad(path, f"unknown text encoding {text!r}") from None
    return text


# ---- scenarios ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Transform:
    op: str
    params: Mapping[str, Any]


def _transforms(value: Any, path: str) -> tuple[Transform, ...]:
    if not isinstance(value, list) or not value:
        raise _bad(path, "must be a non-empty list")
    out: list[Transform] = []
    for i, item in enumerate(value):
        p = f"{path}[{i}]"
        if not isinstance(item, Mapping) or "op" not in item:
            raise _bad(p, "must be a mapping with an 'op'")
        op = v_enum(*TRANSFORM_OPS)(item["op"], f"{p}.op")
        if op == "resize":
            block = only_keys(item, p, ("op", "scale", "resample"))
            out.append(
                Transform(
                    op,
                    {
                        "scale": v_fraction_open(block["scale"], f"{p}.scale"),
                        "resample": v_text(block["resample"], f"{p}.resample"),
                    },
                )
            )
        elif op == "reencode":
            block = only_keys(item, p, ("op", "format", "quality"))
            fmt = v_text(block["format"], f"{p}.format")
            quality = v_int(1)(block["quality"], f"{p}.quality")
            if quality > 100:
                raise _bad(f"{p}.quality", f"must be 1 to 100, got {quality}")
            out.append(Transform(op, {"format": fmt, "quality": quality}))
        else:
            block = only_keys(item, p, ("op", "keep_fraction"))
            out.append(
                Transform(
                    op, {"keep_fraction": v_fraction_open(block["keep_fraction"], f"{p}.keep_fraction")}
                )
            )
    return tuple(out)


# ---- defect entries of `defect_positives` (T-SYNTH, decision 221) -----------------------------------------------
# protocol-bound: the op's fitted field and the levels `teacher_label.v0` (fit/soft_settings.py) names for it; the
# profile gives the level of every entry, no mapping from strength to level exists in source
DEFECT_FIELD = {"blur": "blur", "reencode": "compression", "watermark": "watermark"}
DEFECT_LEVELS = {
    "blur": ("mild", "severe"),
    "compression": ("mild", "severe"),
    "watermark": ("slight", "medium", "obvious"),
}
# protocol-bound: structural anchors of `watermark.position`; `random` draws the box from the seeded stream
WATERMARK_ANCHORS = ("center", "top_left", "top_right", "bottom_left", "bottom_right", "random")
BLUR_KINDS = ("gaussian", "motion")
WATERMARK_KINDS = ("text",)  # a `logo` kind waits for logo assets (T-SYNTH: no stub)


@dataclass(frozen=True)
class Defect:
    """One defect of the `defect_positives` scenario: a transform, the field it labels and the profile's level."""

    op: str
    params: Mapping[str, Any]
    level: str

    @property
    def field(self) -> str:
        return DEFECT_FIELD[self.op]


def v_positive(value: Any, path: str) -> float:
    num = _number(value, path)
    if num <= 0:
        raise _bad(path, f"must be > 0, got {value!r}")
    return num


def v_finite(value: Any, path: str) -> float:
    return _number(value, path)


def v_texts(value: Any, path: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(t, str) and t for t in value):
        raise _bad(path, "must be a non-empty list of non-empty strings")
    return list(value)


def v_color(value: Any, path: str) -> list[int]:
    if (
        not isinstance(value, list)
        or len(value) != 3
        or not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in value)
    ):
        raise _bad(path, f"must be three integers 0 to 255 (red, green, blue), got {value!r}")
    return list(value)


def _defects(value: Any, path: str) -> tuple[Defect, ...]:
    if not isinstance(value, list) or not value:
        raise _bad(path, "must be a non-empty list")
    out: list[Defect] = []
    for i, item in enumerate(value):
        p = f"{path}[{i}]"
        if not isinstance(item, Mapping) or "op" not in item:
            raise _bad(p, "must be a mapping with an 'op'")
        op = v_enum(*DEFECT_FIELD)(item["op"], f"{p}.op")
        params: dict[str, Any]
        if op == "blur":
            kind = v_enum(*BLUR_KINDS)(item.get("kind"), f"{p}.kind")
            if kind == "gaussian":
                block = only_keys(item, p, ("op", "kind", "level", "radius"))
                params = {"kind": kind, "radius": v_positive(block["radius"], f"{p}.radius")}
            else:
                block = only_keys(item, p, ("op", "kind", "level", "length_px", "angle_degrees"))
                params = {
                    "kind": kind,
                    "length_px": v_int(2)(block["length_px"], f"{p}.length_px"),
                    "angle_degrees": v_finite(block["angle_degrees"], f"{p}.angle_degrees"),
                }
        elif op == "reencode":
            block = only_keys(item, p, ("op", "level", "format", "quality"))
            quality = v_int(1)(block["quality"], f"{p}.quality")
            if quality > 100:
                raise _bad(f"{p}.quality", f"must be 1 to 100, got {quality}")
            params = {"format": v_text(block["format"], f"{p}.format"), "quality": quality}
        else:
            kind = v_enum(*WATERMARK_KINDS)(item.get("kind"), f"{p}.kind")
            block = only_keys(
                item,
                p,
                (
                    "op",
                    "kind",
                    "level",
                    "texts",
                    "font_size_fraction",
                    "opacity",
                    "position",
                    "rotation_degrees",
                    "color",
                ),
            )
            params = {
                "kind": kind,
                "texts": v_texts(block["texts"], f"{p}.texts"),
                "font_size_fraction": v_fraction_open(block["font_size_fraction"], f"{p}.font_size_fraction"),
                "opacity": v_fraction_closed(block["opacity"], f"{p}.opacity"),
                "position": v_enum(*WATERMARK_ANCHORS)(block["position"], f"{p}.position"),
                "rotation_degrees": v_finite(block["rotation_degrees"], f"{p}.rotation_degrees"),
                "color": v_color(block["color"], f"{p}.color"),
            }
        level = v_enum(*DEFECT_LEVELS[DEFECT_FIELD[op]])(block["level"], f"{p}.level")
        out.append(Defect(op, params, level))
    return tuple(out)


CHAIN_STEPS = ("merged_folders", "wrong_folder", "split_folder", "near_duplicates", "free_style_mix")


def _steps(value: Any, path: str) -> tuple[str, ...]:
    """The steps of `composed_crawl`, run in the order listed, each at most once."""
    if not isinstance(value, list) or not value:
        raise _bad(path, "must be a non-empty list of step names")
    steps = tuple(v_enum(*CHAIN_STEPS)(s, path) for s in value)
    if len(set(steps)) != len(steps):
        raise _bad(path, f"lists a step twice: {value}")
    return steps


# Parameter validators per scenario; the common keys `enabled` and `instances` are checked for every scenario.
SCENARIO_PARAMS: dict[str, dict[str, Callable[[Any, str], Any]]] = {
    "merged_folders": {"folders_per_merge": v_int(2)},
    "wrong_folder": {"images_moved_fraction": v_fraction_closed},
    "split_folder": {"parts": v_int(2)},
    "near_duplicates": {
        "copies_fraction": v_fraction_closed,
        "copies_per_image": v_int(1),
        "transforms": _transforms,
    },
    "no_text_file": {"folders_fraction": v_fraction_closed},
    "csv_mapping": {"folders_fraction": v_fraction_closed, "write_text_files": v_bool},
    "free_style_mix": {"folders_fraction": v_fraction_closed},
    "composite_receives_single": {"images_moved_fraction": v_fraction_closed},
    "composite_split_by_keyword": {},
    "shared_keyword_folders": {},
    # T-SYNTH (decision 221): labelled defect copies; `images_fraction` of the exact gold images, one copy per entry
    "defect_positives": {"images_fraction": v_fraction_closed, "defects": _defects},
    # decision 86: one simulated crawl built by chaining the listed steps on one working copy; the parameter
    # names are those of the single scenarios, `steps` says which run and in which order
    "composed_crawl": {
        "steps": _steps,
        "folders_per_merge": v_int(2),
        "images_moved_fraction": v_fraction_closed,
        "parts": v_int(2),
        "copies_fraction": v_fraction_closed,
        "copies_per_image": v_int(1),
        "transforms": _transforms,
        "folders_fraction": v_fraction_closed,
    },
}
SCENARIO_KINDS = tuple(SCENARIO_PARAMS)
# a profile written before T-SYNTH has no block for these; absent means the scenario is not built (nothing else
# about the profile changes), so earlier profiles, stage hashes and config hashes stay as they were
OPTIONAL_SCENARIOS = ("defect_positives",)


@dataclass(frozen=True)
class ScenarioSettings:
    kind: str
    enabled: bool
    instances: int
    params: Mapping[str, Any]


# T-REFINFO B5 (decisions 273-276): an optional parameter of every scenario: how many gold images of each crawl folder
# become its reference images (`<folder>/<reference_folder.name>/`), never rows. Absent = no reference folder, and the
# scenario's stage hash stays as it was (the hash reads the block).
REFERENCE_IMAGES = "reference_images"
OPTIONAL_PARAMS: dict[str, Callable[[Any, str], Any]] = {REFERENCE_IMAGES: v_int(1)}


def _scenario(kind: str, block: Any, path: str) -> ScenarioSettings:
    spec = SCENARIO_PARAMS[kind]
    keys = ("enabled", "instances", *spec)
    # every required key present, no unknown key; the optional ones are checked when present
    only_keys(
        {k: v for k, v in block.items() if k not in OPTIONAL_PARAMS} if isinstance(block, Mapping) else block,
        path,
        keys,
    )
    params = {name: check(block[name], f"{path}.{name}") for name, check in spec.items()}
    params |= {
        name: check(block[name], f"{path}.{name}") for name, check in OPTIONAL_PARAMS.items() if name in block
    }
    return ScenarioSettings(
        kind,
        v_bool(block["enabled"], f"{path}.enabled"),
        v_int(1)(block["instances"], f"{path}.instances"),
        params,
    )


# ---- input.folder_mode (read, not owned) ---------------------------------------------------------------------
def _folder_filename(value: Any, path: str) -> str:
    name = v_text(value, path)
    for flavor in (PurePosixPath, PureWindowsPath):
        part = flavor(name)
        if part.anchor or len(part.parts) != 1 or part.name != name:
            raise _bad(path, "must be one filename directly inside its folder")
    root = Path.cwd().resolve()
    try:
        resolved = (root / name).resolve()
        if resolved == root or resolved.parent != root:
            raise _bad(path, "must resolve to one filename directly inside its folder")
    except (OSError, RuntimeError, ValueError) as exc:
        raise _bad(path, f"cannot resolve filename: {exc}") from exc
    return name


@dataclass(frozen=True)
class FolderModeSettings:
    """The concept-file rules of S3 that the builder shares: which files are concept files and how they read."""

    text_enabled: bool
    text_names: tuple[str, ...]
    text_encoding: str
    csv_name: str
    csv_encoding: str
    csv_header: bool
    csv_folder_column: int
    csv_name_column: int
    csv_description_column: int
    csv_name_column_enabled: bool
    csv_match_by: tuple[str, ...]
    csv_match_normalization: str
    csv_match_trim: bool
    separator: str
    folder_name_format: str
    compare: Compare
    precedence: tuple[str, ...]
    reference: ReferenceFolder

    @classmethod
    def from_values(cls, block: Mapping[str, Any]) -> FolderModeSettings:
        p = "input.folder_mode"
        text = only_keys(
            need(block, p, "concept_text_file"), f"{p}.concept_text_file", ("enabled", "names", "encoding")
        )
        csv = only_keys(
            need(block, p, "concept_csv"),
            f"{p}.concept_csv",
            (
                "auto_name",
                "encoding",
                "header",
                "folder_column",
                "name_column",
                "description_column",
                "name_column_enabled",
            ),
        )
        compare = need(block, p, "keyword_compare")
        match = only_keys(
            need(block, p, "csv_match"), f"{p}.csv_match", ("by", "unicode_normalization", "trim")
        )
        match_by = match["by"]
        if (
            not isinstance(match_by, list | tuple)
            or not match_by
            or not all(isinstance(item, str) for item in match_by)
            or len(set(match_by)) != len(match_by)
        ):
            raise _bad(f"{p}.csv_match.by", "must be a non-empty list of distinct match methods")
        for method in match_by:
            v_enum("relative_folder_path", "leaf_name")(method, f"{p}.csv_match.by")
        names = need(text, f"{p}.concept_text_file", "names")
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
            raise _bad(f"{p}.concept_text_file.names", "must be a non-empty list of file names")
        validated_names = tuple(_folder_filename(name, f"{p}.concept_text_file.names") for name in names)
        precedence = need(block, p, "precedence")
        if not isinstance(precedence, list) or not precedence:
            raise _bad(f"{p}.precedence", "must be a non-empty list")
        for item in precedence:
            v_enum("text_file", "csv", "folder_name")(item, f"{p}.precedence")
        return cls(
            text_enabled=v_bool(text["enabled"], f"{p}.concept_text_file.enabled"),
            text_names=validated_names,
            text_encoding=v_encoding(text["encoding"], f"{p}.concept_text_file.encoding"),
            csv_name=_folder_filename(csv["auto_name"], f"{p}.concept_csv.auto_name"),
            csv_encoding=v_encoding(csv["encoding"], f"{p}.concept_csv.encoding"),
            csv_header=v_bool(csv["header"], f"{p}.concept_csv.header"),
            csv_folder_column=v_int(1)(csv["folder_column"], f"{p}.concept_csv.folder_column"),
            csv_name_column=v_int(1)(csv["name_column"], f"{p}.concept_csv.name_column"),
            csv_description_column=v_int(1)(csv["description_column"], f"{p}.concept_csv.description_column"),
            csv_name_column_enabled=v_bool(
                csv["name_column_enabled"], f"{p}.concept_csv.name_column_enabled"
            ),
            csv_match_by=tuple(match_by),
            csv_match_normalization=v_enum(*NORMALIZATIONS)(
                match["unicode_normalization"], f"{p}.csv_match.unicode_normalization"
            ),
            csv_match_trim=v_bool(match["trim"], f"{p}.csv_match.trim"),
            separator=v_text(need(block, p, "keyword_separator"), f"{p}.keyword_separator"),
            folder_name_format=v_enum("spaces", "verbatim")(
                need(block, p, "folder_name_format"), f"{p}.folder_name_format"
            ),
            compare=Compare(
                v_enum(*NORMALIZATIONS)(
                    need(compare, f"{p}.keyword_compare", "unicode_normalization"),
                    f"{p}.keyword_compare.unicode_normalization",
                ),
                v_bool(need(compare, f"{p}.keyword_compare", "case_fold"), f"{p}.keyword_compare.case_fold"),
            ),
            precedence=tuple(precedence),
            reference=ReferenceFolder.from_values(need(block, p, "reference_folder"), compare_of(compare)),
        )


def compare_of(block: Mapping[str, Any]) -> Compare:
    p = "input.folder_mode.keyword_compare"
    return Compare(
        v_enum(*NORMALIZATIONS)(need(block, p, "unicode_normalization"), f"{p}.unicode_normalization"),
        v_bool(need(block, p, "case_fold"), f"{p}.case_fold"),
    )


@dataclass(frozen=True)
class ReferenceFolder:
    """`input.folder_mode.reference_folder` (decisions 273, 274): the subfolder of a concept folder whose name equals
    `name` after `keyword_compare` holds the concept's trusted reference images."""

    enabled: bool
    name: str
    max_images: int | None  # None: every reference
    order: str  # natural | diverse
    compare: Compare

    @classmethod
    def from_values(cls, raw: Any, compare: Compare) -> ReferenceFolder:
        p = "input.folder_mode.reference_folder"
        block = only_keys(raw, p, ("enabled", "name", "max_images", "order"))
        name = v_text(block["name"], f"{p}.name")
        if "/" in name or "\\" in name or name in (".", ".."):
            raise _bad(f"{p}.name", "must be one folder name (no path separator, not . or ..)")
        k = block["max_images"]
        return cls(
            enabled=v_bool(block["enabled"], f"{p}.enabled"),
            name=name,
            max_images=None if k is None else v_int(1)(k, f"{p}.max_images"),
            order=v_enum("natural", "diverse")(block["order"], f"{p}.order"),
            compare=compare,
        )

    def is_reference(self, folder_name: str) -> bool:
        """True when `folder_name` (one path segment) names the reference folder; always False when disabled."""
        return self.enabled and self.compare.fold(folder_name) == self.compare.fold(self.name)

    def hash_view(self) -> list[Any]:
        return [self.enabled, self.name, self.max_images, self.order]


# ---- ground_truth -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class GroundTruthSettings:
    gold_root: str
    layout: str
    exclude: tuple[str, ...]
    output_root: str
    materialise: str
    seed: int
    scenarios: Mapping[str, ScenarioSettings]
    split_strategy: str
    dev_fraction: float
    split_pinned: str | None  # project-relative Parquet (folder, split) of pinned sides, or None (T-020b)
    interval_method: str
    confidence: float
    min_items_per_class: int | str
    folder_mode: FolderModeSettings
    raw: Mapping[str, Any]  # the validated block as given, for hashing
    gold_labels_file: str | None = (
        None  # T-CANDEXT: project-relative Parquet sidecar of extra per-image tags, or None
    )

    @classmethod
    def from_values(cls, block: Mapping[str, Any], folder_mode: Mapping[str, Any]) -> GroundTruthSettings:
        p = "ground_truth"
        top = (
            "gold_source",
            "output",
            "seed",
            "scenarios",
            "split",
            "intervals",
            "min_items_per_class",
        )
        # `silver` (T-022a piece 2) belongs to the silver-label step, which validates it itself (`silver.py`); the
        # builder neither reads nor hashes it, so editing it never rebuilds a scenario or changes a `config_hash`
        # `keyword_judging` (T-022d) likewise belongs to the keyword-judging step (`keyword_review.py`)
        # `benchmarks` (T-SYNTH) belongs to `benchmark-import` (`benchmarks.py`), the same way
        # `voc_import` (T-CANDEXT) belongs to the importer (`voc_import.py`), likewise neither read nor hashed here
        block = {
            k: v
            for k, v in block.items()
            if k not in ("silver", "keyword_judging", "benchmarks", "voc_import")
        }
        # `gold_labels` (T-CANDEXT) may be left out: the builder then reads no sidecar and every hash is as before
        labels_block = block.pop("gold_labels", None)
        only_keys(block, p, top)
        labels_file: str | None = None
        if labels_block is not None:
            labels_file = v_relative(
                only_keys(labels_block, f"{p}.gold_labels", ("file",))["file"], f"{p}.gold_labels.file"
            )
        block_for_hash = block if labels_block is None else {**block, "gold_labels": labels_block}
        gold = only_keys(block["gold_source"], f"{p}.gold_source", ("root", "layout", "exclude"))
        exclude = gold["exclude"]
        if not isinstance(exclude, list) or not all(isinstance(x, str) and x for x in exclude):
            raise _bad(f"{p}.gold_source.exclude", "must be a list of folder names")
        out = only_keys(block["output"], f"{p}.output", ("root", "materialise"))
        scen_block = block["scenarios"]
        if not isinstance(scen_block, Mapping):
            raise _bad(f"{p}.scenarios", "must be a mapping")
        for name in scen_block:
            if name not in SCENARIO_PARAMS:
                raise _bad(f"{p}.scenarios.{name}", f"unknown scenario name; known: {list(SCENARIO_PARAMS)}")
        for name in SCENARIO_PARAMS:
            if name not in scen_block and name not in OPTIONAL_SCENARIOS:
                raise _bad(f"{p}.scenarios.{name}", "missing")
        split = only_keys(block["split"], f"{p}.split", ("strategy", "dev_fraction", "pinned"))
        pinned = split["pinned"]
        if pinned is not None:
            pinned = v_text(pinned, f"{p}.split.pinned")
            if "\\" in pinned or pinned.startswith("/") or ".." in pinned.split("/") or ":" in pinned:
                raise _bad(
                    f"{p}.split.pinned",
                    f"must be a project-relative path with forward slashes, got {pinned!r}",
                )
        intervals = only_keys(block["intervals"], f"{p}.intervals", ("method", "confidence"))
        min_items = block["min_items_per_class"]
        if str(min_items) == SENTINEL_DESIGN:  # a profile sentinel object or its plain name
            min_items = SENTINEL_DESIGN
        else:
            min_items = v_int(1)(min_items, f"{p}.min_items_per_class")
        folder = FolderModeSettings.from_values(folder_mode)
        for name in SCENARIO_PARAMS:
            if name in scen_block and isinstance(scen_block[name], Mapping):
                if REFERENCE_IMAGES in scen_block[name] and not folder.reference.enabled:
                    # a set value must not be silently ignored: S0 would list the reference folder as a concept
                    raise _bad(
                        f"{p}.scenarios.{name}.{REFERENCE_IMAGES}",
                        "is set while input.folder_mode.reference_folder.enabled is false",
                    )
        return cls(
            gold_root=v_text(gold["root"], f"{p}.gold_source.root"),
            layout=v_enum("folder")(gold["layout"], f"{p}.gold_source.layout"),
            exclude=tuple(exclude),
            output_root=v_text(out["root"], f"{p}.output.root"),
            materialise=v_enum("copies", "manifests")(out["materialise"], f"{p}.output.materialise"),
            seed=v_int(0)(block["seed"], f"{p}.seed"),
            scenarios={
                n: _scenario(n, scen_block[n], f"{p}.scenarios.{n}")
                for n in SCENARIO_PARAMS
                if n in scen_block
            },
            split_strategy=v_enum("keyword_components", "per_folder")(
                split["strategy"], f"{p}.split.strategy"
            ),
            dev_fraction=v_fraction_open(split["dev_fraction"], f"{p}.split.dev_fraction"),
            split_pinned=pinned,
            interval_method=v_enum("wilson", "normal")(intervals["method"], f"{p}.intervals.method"),
            confidence=v_fraction_open(intervals["confidence"], f"{p}.intervals.confidence"),
            min_items_per_class=min_items,
            folder_mode=folder,
            raw=block_for_hash,
            gold_labels_file=labels_file,
        )

    @classmethod
    def from_config(cls, config: Any) -> GroundTruthSettings:
        """Read the settings from a loaded profile (`curation.profile.Config`)."""
        from curation.profile import thaw

        return cls.from_values(thaw(config.get("ground_truth")), thaw(config.get("input.folder_mode")))

    def config_hash(self) -> str:
        """Hash of the whole `ground_truth` block (the `config_hash` column of `ground_truth_scenarios`)."""
        return "sha256:" + hashlib.sha256(canonical(self.raw)).hexdigest()

    def stage_hash(self, kind: str, pin_digest: str | None = None, labels_digest: str | None = None) -> str:
        """Hash of what decides one scenario's output: its block, the seed, the split, the layout choices, the
        concept-file rules and the builder's format version. Editing another scenario does not change it.
        `pin_digest` is the SHA-256 of the pinned-split file's bytes (its content, not only its name, decides the
        split); with no pin the hash is the one written before T-020b, so built scenarios stay current."""
        scenario = self.raw["scenarios"].get(kind, {}) if kind != BASELINE else {}
        split = dict(self.raw["split"])
        if split.get("pinned") is None:
            split.pop("pinned", None)
        else:
            split["pinned_sha256"] = pin_digest
        parts: dict[str, Any] = {
            "kind": kind,
            "scenario": scenario,
            "seed": self.seed,
            "split": split,
            "materialise": self.materialise,
            "exclude": list(self.exclude),
            "min_items_per_class": str(self.min_items_per_class),
            "folder_mode": _folder_mode_key(self.folder_mode),
            "format": FORMAT_VERSION,
        }
        if (
            labels_digest is not None
        ):  # the sidecar's bytes decide the answer key; unset: the hash is as before
            parts["gold_labels_sha256"] = labels_digest
        return "sha256:" + hashlib.sha256(canonical(parts)).hexdigest()


def _folder_mode_key(fm: FolderModeSettings) -> dict[str, Any]:
    return {
        "text": [fm.text_enabled, list(fm.text_names), fm.text_encoding],
        "csv": [
            fm.csv_name,
            fm.csv_encoding,
            fm.csv_header,
            fm.csv_folder_column,
            fm.csv_name_column,
            fm.csv_description_column,
            fm.csv_name_column_enabled,
            list(fm.csv_match_by),
            fm.csv_match_normalization,
            fm.csv_match_trim,
        ],
        "separator": fm.separator,
        "folder_name_format": fm.folder_name_format,
        "compare": [fm.compare.normalization, fm.compare.case_fold],
        "precedence": list(fm.precedence),
    }


def canonical(value: Any) -> bytes:
    """Sorted keys, no whitespace, UTF-8 text kept verbatim: equal values give equal bytes on every platform."""
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=str
    ).encode("utf-8")
