"""The corpus specification: every number the builder uses, validated, a missing or unknown key refused (AGENTS.md 5).

`load_spec(path)` reads a YAML file and returns a `CorpusSpec` (the validated mapping plus the resolved roots). Source
roots, the output root and the names file must resolve inside the project root after links (AGENTS.md 6); the
`project_root` key is required because the builder may run in a worktree while the public sets live in the main
checkout (a relative value is taken from the spec file's folder).
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from curation.fspath import is_under, resolve
from curation.storage import StorageSettings


class SpecError(ValueError):
    """The specification is invalid; the message names the key path."""


Check = Callable[[Any, str], Any]


def _bad(path: str, why: str) -> SpecError:
    return SpecError(f"{path}: {why}")


def v_int(lo: int | None = None, hi: int | None = None) -> Check:
    def check(value: Any, path: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _bad(path, f"must be an integer, got {value!r}")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise _bad(path, f"must be in [{lo}, {hi}], got {value}")
        return value

    return check


def v_float(lo: float, hi: float) -> Check:
    def check(value: Any, path: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _bad(path, f"must be a number, got {value!r}")
        if not (lo <= float(value) <= hi) or value != value:
            raise _bad(path, f"must be in [{lo}, {hi}], got {value}")
        return float(value)

    return check


v_share = v_float(0.0, 1.0)


def v_str(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise _bad(path, f"must be a non-empty string, got {value!r}")
    return value


def v_bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise _bad(path, f"must be true or false, got {value!r}")
    return value


def v_enum(*options: str) -> Check:
    def check(value: Any, path: str) -> str:
        if value not in options:
            raise _bad(path, f"must be one of {list(options)}, got {value!r}")
        return str(value)

    return check


def v_list(item: Check, *, min_len: int = 0) -> Check:
    def check(value: Any, path: str) -> list[Any]:
        if not isinstance(value, list) or len(value) < min_len:
            raise _bad(path, f"must be a list of at least {min_len} items")
        return [item(v, f"{path}[{i}]") for i, v in enumerate(value)]

    return check


def v_range(inner: Check) -> Check:
    """A two-item list [low, high] with low <= high."""

    def check(value: Any, path: str) -> list[Any]:
        if not isinstance(value, list) or len(value) != 2:
            raise _bad(path, "must be a two-item list [low, high]")
        lo, hi = inner(value[0], f"{path}[0]"), inner(value[1], f"{path}[1]")
        if lo > hi:
            raise _bad(path, f"low {lo} exceeds high {hi}")
        return [lo, hi]

    return check


def v_clock(value: Any, path: str) -> float | str:
    from curation.profile.waits import local_interval

    if value == "deploy_required":
        return "deploy_required"
    return local_interval(value, path, SpecError)


def v_any_mapping(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise _bad(path, "must be a non-empty mapping")
    return value


def v_suffix(value: Any, path: str) -> str:
    """A source-id suffix: a string, possibly empty; source ids are path-safe names (no separator, no space)."""
    if not isinstance(value, str) or any(c in value for c in "/\\ \t\n"):
        raise _bad(path, f"must be a string without separators or blanks, got {value!r}")
    return value


def v_split_dirs(value: Any, path: str) -> dict[str, str] | None:
    """null (flat tree) or {calibration: dir, held_out: dir} with two different single-component names."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"calibration", "held_out"}:
        raise _bad(path, "must be null or a mapping with exactly the keys calibration and held_out")
    names = {k: v_str(v, f"{path}.{k}") for k, v in value.items()}
    if any(c in n for n in names.values() for c in "/\\"):
        raise _bad(path, "folder names must be single path components")
    if names["calibration"] == names["held_out"]:
        raise _bad(path, "the two sides need different folders")
    return names


def v_obj(schema: Mapping[str, Any]) -> Check:
    """A mapping with exactly the keys of `schema`; each value is a Check or a nested schema mapping."""

    def check(value: Any, path: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise _bad(path, "must be a mapping")
        missing = sorted(set(schema) - set(value))
        if missing:
            raise _bad(path, f"missing required keys {missing}")
        extra = sorted(set(value) - set(schema))
        if extra:
            raise _bad(path, f"unknown keys {extra}")
        out: dict[str, Any] = {}
        for key, rule in schema.items():
            sub = rule if callable(rule) else v_obj(rule)
            out[key] = sub(value[key], f"{path}.{key}" if path else key)
        return out

    return check


def v_weights(keys: tuple[str, ...] | None = None) -> Check:
    """A mapping of name -> positive weight (at least one weight above zero)."""

    def check(value: Any, path: str) -> dict[str, float]:
        if not isinstance(value, dict) or not value:
            raise _bad(path, "must be a non-empty mapping of name to weight")
        out = {str(k): v_float(0.0, 1e9)(v, f"{path}.{k}") for k, v in value.items()}
        if keys is not None and sorted(out) != sorted(keys):
            raise _bad(path, f"keys must be exactly {list(keys)}")
        if not any(w > 0 for w in out.values()):
            raise _bad(path, "needs at least one weight above zero")
        return out

    return check


OP_NAMES = (
    "resize",
    "reencode",
    "crop",
    "blur",
    "watermark",
    "border",
    "caption",
    "screenshot_frame",
    "color_shift",
    "rotate",
    "format_change",
)
DEFECT_NAMES = ("truncated", "zero_byte", "not_image", "animated", "tiny", "zero_variance")
NAMING_KINDS = ("numbered", "plain", "translated", "ambiguous")
SOURCE_KINDS = ("wrong_folder", "merged_folders", "near_duplicates", "free_style_mix", "composed_crawl")
_EXTS = v_list(v_str, min_len=1)

_SCHEMA: dict[str, Any] = {
    "project_root": v_str,
    "output_root": v_str,
    "seed": v_int(0, 2**62),
    "parallel": {"workers": v_int(1, 64), "shard_size": v_int(1, 100000)},
    "public_sets": v_list(
        v_obj(
            {
                "name": v_str,
                "root": v_str,
                "seen_by_earlier_fits": v_bool,
                "max_classes": v_int(1),
                "take_per_class": v_int(1),
                "extensions": _EXTS,
            }
        ),
        min_len=1,
    ),
    "defect_pools": v_list(
        v_obj(
            {
                "name": v_str,
                "root": v_str,
                "extensions": _EXTS,
                "take": v_int(0),
                "defect": v_enum("watermark", "blur", "text_document", "none"),
                "max_side_px": v_int(16),
            }
        )
    ),
    "gold_copy": {
        "enabled": v_bool,
        "name": v_str,
        "seen_by_earlier_fits": v_bool,
        "ground_truth": v_any_mapping,
        "folder_mode": v_any_mapping,
    },
    "layout": {
        "folder_source": {
            "name": v_str,
            "folders": v_obj({k: v_int(0) for k in NAMING_KINDS}),
            "keyword_origin_shares": v_weights(("text_file", "csv", "folder_name")),
            "keyword_separator": v_str,
            "text_file_name": v_str,
            "csv_name": v_str,
            "description_template": v_str,
        },
        "free_style_source": {"name": v_str, "images": v_int(0), "subfolders": v_int(1)},
        "root_source": {"name": v_str, "images": v_int(0)},
        "names_file": v_str,
        "crawl_dir": v_str,  # below output_root: the tree the run profiles read (`<crawl_dir>/<split dir>/<source>`)
        "split_dirs": v_split_dirs,  # side -> folder name below crawl_dir; null: one flat tree for both sides
        "source_id_suffix": {"calibration": v_suffix, "held_out": v_suffix},  # run source id = name + suffix
    },
    "off_topic": {"share_per_folder": v_share, "pool_share": v_share},
    "near_duplicates": {
        "share": v_share,
        "group_size": v_range(v_int(2)),
        "transforms": v_list(v_any_mapping, min_len=1),
    },
    "augment": {
        "share": v_share,
        "ops_per_image_weights": v_weights(("1", "2", "3")),
        "soft_ops": v_list(v_enum(*OP_NAMES)),
        "ops": v_obj(
            {
                "resize": {"weight": v_float(0, 1e6), "long_side": v_range(v_int(8)), "resample": v_str},
                "reencode": {
                    "weight": v_float(0, 1e6),
                    "format": v_str,
                    "quality": v_range(v_int(1, 100)),
                    "generations": v_range(v_int(1, 8)),
                },
                "crop": {"weight": v_float(0, 1e6), "keep_fraction": v_range(v_float(0.05, 1.0))},
                "blur": {
                    "weight": v_float(0, 1e6),
                    "kinds": v_list(v_enum("gaussian", "motion"), min_len=1),
                    "radius": v_range(v_float(0.1, 100)),
                    "length_px": v_range(v_int(2, 200)),
                    "angle_degrees": v_range(v_float(0, 360)),
                },
                "watermark": {
                    "weight": v_float(0, 1e6),
                    "font_size_fraction": v_range(v_float(0.01, 0.9)),
                    "opacity": v_range(v_float(0.05, 1.0)),
                    "position": v_list(
                        v_enum("random", "center", "top_left", "top_right", "bottom_left", "bottom_right"),
                        min_len=1,
                    ),
                    "color": v_list(v_int(0, 255), min_len=3),
                    "rotation_degrees": v_range(v_float(-90, 90)),
                },
                "border": {
                    "weight": v_float(0, 1e6),
                    "fraction": v_range(v_float(0.01, 0.5)),
                    "styles": v_list(v_enum("solid", "blurred"), min_len=1),
                },
                "caption": {
                    "weight": v_float(0, 1e6),
                    "strip_fraction": v_range(v_float(0.03, 0.5)),
                    "font_size_fraction": v_float(0.1, 1.0),
                    "position": v_list(v_enum("top", "bottom"), min_len=1),
                },
                "screenshot_frame": {
                    "weight": v_float(0, 1e6),
                    "bar_fraction": v_range(v_float(0.02, 0.3)),
                    "styles": v_list(v_enum("browser", "phone"), min_len=1),
                },
                "color_shift": {
                    "weight": v_float(0, 1e6),
                    "modes": v_list(v_enum("shift", "contrast", "grayscale"), min_len=1),
                    "shift": v_range(v_int(-80, 80)),
                    "contrast": v_range(v_float(0.3, 2.5)),
                },
                "rotate": {
                    "weight": v_float(0, 1e6),
                    "right_angles": v_list(v_enum("90", "180", "270")),
                    "tilt_degrees": v_range(v_float(-45, 45)),
                    "tilt_share": v_share,
                },
                "format_change": {
                    "weight": v_float(0, 1e6),
                    "formats": v_list(v_str, min_len=1),
                    "quality": v_range(v_int(1, 100)),
                },
            }
        ),
    },
    "defects": {
        "shares": v_obj({k: v_share for k in DEFECT_NAMES}),
        "truncate_keep": v_range(v_float(0.05, 0.98)),
        "animated_frames": v_range(v_int(2, 60)),
        "animated_formats": v_list(v_enum("GIF", "PNG", "WEBP"), min_len=1),
        "tiny_max_side_px": v_int(1, 4096),
        "tiny_min_side_px": v_int(1, 4096),
        "solid_size": v_range(v_int(1, 4096)),
        "not_image_bytes": v_range(v_int(1, 100000)),
        "jpeg_quality": v_int(1, 100),
    },
    "split": {
        "calibration_share": v_float(
            0.01, 0.99
        ),  # share of units on the calibration side (the rest is held out)
        # share of the calibration side's units that is `dev` (fit); the rest is its `test` (confirmation of a fit). Every
        # fit of the procedure fits on dev and confirms on test (`fit.confirm_scope` test_split), so both must exist.
        "fit_dev_share": v_float(0.01, 0.99),
    },
    "key_scenarios": v_obj(
        {
            "folder": v_enum(*SOURCE_KINDS),
            "free_style": v_enum(*SOURCE_KINDS),
            "root": v_enum(*SOURCE_KINDS),
            "gold_copy": v_enum(*SOURCE_KINDS),
        }
    ),
    "runtime": {"teardown_timeout_s": v_clock},
    "storage": v_any_mapping,
}


@dataclass(frozen=True)
class CorpusSpec:
    values: Mapping[str, Any]
    project_root: Path
    output_root: Path
    source_roots: Mapping[str, Path]  # public set and pool name -> resolved root
    names_file: Path
    digest: str  # SHA-256 of the canonical JSON of the validated values: the corpus identity

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    @property
    def crawl_root(self) -> Path:
        return self.output_root / str(self.values["layout"]["crawl_dir"])

    def storage_settings(self, values: Mapping[str, Any]) -> StorageSettings:
        return StorageSettings.from_values(
            values, resume=True, teardown_timeout_s=self.values["runtime"]["teardown_timeout_s"]
        )

    def source_id(self, name: str, side: str) -> str:
        """The id a run profile gives the source of `name` on `side` (the key table's scenario id)."""
        return name + str(self.values["layout"]["source_id_suffix"][side])

    def prefix(self, name: str, side: str) -> str:
        """The path of a source's root below the crawl root, with a trailing slash (`<split dir>/<name>/`)."""
        return source_prefix(self.values["layout"]["split_dirs"], name, side)


def source_prefix(split_dirs: Mapping[str, str] | None, name: str, side: str) -> str:
    return f"{split_dirs[side]}/{name}/" if split_dirs else f"{name}/"


def inside(project_root: Path, raw: str, what: str, *, must_exist: bool) -> Path:
    """`raw` (absolute, or relative to the project root) resolved through links; it must lie inside the project."""
    p = Path(raw)
    got = resolve(p if p.is_absolute() else project_root / p)
    if not is_under(got, project_root):
        raise SpecError(f"{what}: {raw!r} resolves outside the project root")
    if must_exist and not got.exists():
        raise SpecError(f"{what}: {raw!r} does not exist")
    return got


def validate_values(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = v_obj(_SCHEMA)(copy.deepcopy(dict(raw)), "")
    names = [s["name"] for s in out["public_sets"]] + [p["name"] for p in out["defect_pools"]]
    names += [out["gold_copy"]["name"]] if out["gold_copy"]["enabled"] else []
    if len(set(names)) != len(names):
        raise SpecError("public_sets, defect_pools and gold_copy names must be unique")
    srcs = [out["layout"][k]["name"] for k in ("folder_source", "free_style_source", "root_source")]
    if out["gold_copy"]["enabled"]:
        srcs.append(out["gold_copy"]["name"])
    if len(set(srcs)) != len(srcs):
        raise SpecError("the corpus source names must be unique")
    suffix = out["layout"]["source_id_suffix"]
    if out["layout"]["split_dirs"] is None and suffix["calibration"] != suffix["held_out"]:
        raise SpecError(
            "layout.source_id_suffix: a flat tree (split_dirs null) holds both sides in one source, so the suffixes must be equal"
        )
    if out["layout"]["split_dirs"] is not None and suffix["calibration"] == suffix["held_out"]:
        raise SpecError(
            "layout.source_id_suffix: two split trees are two sources of a run, so their ids need different suffixes"
        )
    if out["defects"]["tiny_min_side_px"] > out["defects"]["tiny_max_side_px"]:
        raise SpecError("defects.tiny_min_side_px exceeds defects.tiny_max_side_px")
    # the gold copy settings are checked by the ground-truth validator itself, before anything is written
    if out["gold_copy"]["enabled"]:
        dev_fraction = out["gold_copy"]["ground_truth"].get("split", {}).get("dev_fraction")
        if dev_fraction != out["split"]["calibration_share"]:
            raise SpecError(
                "gold_copy.ground_truth.split.dev_fraction must equal split.calibration_share "
                f"(got {dev_fraction!r} and {out['split']['calibration_share']!r}): the gold copy's sides are its dev/test"
            )
        from curation.ground_truth import GroundTruthSettings

        try:
            GroundTruthSettings.from_values(
                copy.deepcopy(out["gold_copy"]["ground_truth"]),
                copy.deepcopy(out["gold_copy"]["folder_mode"]),
            )
        except Exception as exc:
            raise SpecError(f"gold_copy.ground_truth: {exc}") from exc
    return out


def load_spec(path: Path) -> CorpusSpec:
    text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise SpecError("the specification must be a YAML mapping")
    return spec_from_mapping(raw, Path(path).resolve().parent)


def spec_from_mapping(raw: Mapping[str, Any], base: Path) -> CorpusSpec:
    values = validate_values(raw)
    pr = Path(values["project_root"])
    project_root = resolve(pr if pr.is_absolute() else base / pr)
    if not project_root.is_dir():
        raise SpecError(f"project_root {str(project_root)!r} is not a directory")
    roots: dict[str, Path] = {}
    for entry in [*values["public_sets"], *values["defect_pools"]]:
        roots[entry["name"]] = inside(project_root, entry["root"], f"source {entry['name']}", must_exist=True)
    out = inside(project_root, values["output_root"], "output_root", must_exist=False)
    for name, root in roots.items():
        if out == root or is_under(out, root) or is_under(root, out):
            raise SpecError(f"output_root overlaps the source root of {name}: sources are read only")
    nf = Path(values["layout"]["names_file"])
    names = inside(
        project_root, str(nf if nf.is_absolute() else (base / nf)), "layout.names_file", must_exist=True
    )
    identity = {k: v for k, v in values.items() if k != "runtime"}
    identity["storage"] = {k: v for k, v in values["storage"].items() if k not in ("map_timeout_s", "claim_lease_s")}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return CorpusSpec(values, project_root, out, roots, names, digest)
