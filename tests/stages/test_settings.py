"""Configuration audit of the decode pass: every `integrity.*`, `features.*`, `paths.thumb_*`, used `runtime.*` and `input.*`
key has a non-default override test and a refusal test; each key that changes a result changes the stage hash."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.decode import DecodeConfigError, DecodeSettings, ensure_decoders_available, stage_hash_of
from curation.decode import settings as settings_mod
from curation.profile import load_profile
from curation.profile.reads import stage_view
from curation.profile.sentinels import Sentinel

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def values(root: Path, inp: Path) -> dict[str, Any]:
    return h.profile_values(root, inp)


# (dotted key, non-default valid value, attribute check)
OVERRIDES: list[tuple[str, Any, Any]] = [
    ("integrity.max_image_pixels", 1234, lambda s: s.max_image_pixels == 1234),
    ("integrity.decode_fallbacks", [], lambda s: s.decode_fallbacks == ()),
    ("integrity.animated_formats", ["gif"], lambda s: s.animated_formats == frozenset({"gif"})),
    ("integrity.other_multi_frame", "animated", lambda s: s.other_multi_frame == "animated"),
    ("integrity.min_side_px", 7, lambda s: s.min_side_px == 7),
    ("integrity.min_side_px", Sentinel("fit_from_gt"), lambda s: s.min_side_px is None),
    ("integrity.decode_time_limit_s", 0.25, lambda s: s.decode_time_limit_s == 0.25),
    ("integrity.max_file_bytes", 99, lambda s: s.max_file_bytes == 99),
    ("integrity.worker_start_timeout_s", 7.5, lambda s: s.worker_start_timeout_s == 7.5),
    ("paths.thumb_resample", "LANCZOS", lambda s: s.thumb_resample == "LANCZOS"),
    ("paths.thumb_jpeg_subsampling", "4:4:4", lambda s: s.thumb_jpeg_subsampling == "4:4:4"),
    ("runtime.redo_undecided_shards", False, lambda s: s.redo_undecided_shards is False),
    ("features.working_size_long_side", 77, lambda s: s.working_size_long_side == 77),
    ("paths.thumb_long_side", 33, lambda s: s.thumb_long_side == 33),
    ("paths.thumb_jpeg_quality", 55, lambda s: s.thumb_jpeg_quality == 55),
    ("paths.thumb_color.alpha", "discard", lambda s: s.thumb_color.alpha == "discard"),
    ("paths.thumb_color.background_rgb", [1, 2, 3], lambda s: s.thumb_color.background_rgb == (1, 2, 3)),
    ("paths.thumb_color.icc", "to_srgb", lambda s: s.thumb_color.icc == "to_srgb"),
    ("runtime.cpu_workers", 3, lambda s: s.cpu_workers == 3),
    ("runtime.shard_size", 9, lambda s: s.shard_size == 9),
    ("runtime.resume", False, lambda s: s.resume is False),
    ("runtime.retry_limit", 0, lambda s: s.retry_limit == 0),
    ("input.listing.exclude_concept_files", False, lambda s: s.exclude_concept_files is False),
    (
        "input.folder_mode.concept_text_file.names",
        ["a.txt", "b.txt"],
        lambda s: s.concept_text_names == ("a.txt", "b.txt"),
    ),
    ("input.folder_mode.concept_text_file.enabled", False, lambda s: s.concept_text_names == ()),
    ("input.folder_mode.concept_csv.auto_name", "x.csv", lambda s: s.concept_csv_auto_name == "x.csv"),
]


@pytest.mark.parametrize(("key", "value", "check"), OVERRIDES, ids=[f"{k}={v!r}" for k, v, _ in OVERRIDES])
def test_non_default_value_is_used(values: dict[str, Any], key: str, value: Any, check: Any) -> None:
    assert check(h.settings_of(h.override(values, key, value)))


def test_example_values_are_the_defaults_of_nothing(values: dict[str, Any]) -> None:
    base = h.settings_of(values)
    assert (base.max_image_pixels, base.shard_size, base.cpu_workers) == (200000, 4, 2)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("input.folder_mode.concept_text_file.names", ["../outside"]),
        ("input.folder_mode.concept_csv.auto_name", "C:outside.csv"),
    ],
)
def test_decode_refuses_unsafe_folder_metadata_names(values: dict[str, Any], key: str, bad: Any) -> None:
    with pytest.raises(DecodeConfigError, match=re.escape(key)):
        DecodeSettings.from_values(h.override(values, key, bad))


# (dotted key, bad value): each refusal names the key
REFUSALS: list[tuple[str, Any]] = [
    ("integrity.max_image_pixels", 0),
    ("integrity.max_image_pixels", True),
    ("integrity.max_image_pixels", "89478485"),
    ("integrity.decode_fallbacks", ["tesseract"]),
    ("integrity.decode_fallbacks", ["opencv", "opencv"]),
    ("integrity.decode_fallbacks", "opencv"),
    ("integrity.animated_formats", ["avi"]),
    ("integrity.other_multi_frame", "first_frame_and_drop"),
    ("integrity.min_side_px", 0),
    ("integrity.decode_time_limit_s", 0),
    ("integrity.decode_time_limit_s", float("inf")),
    ("integrity.decode_time_limit_s", Sentinel("design_required")),
    ("integrity.max_file_bytes", 0),
    ("integrity.worker_start_timeout_s", 0),
    ("integrity.worker_start_timeout_s", float("inf")),
    ("integrity.worker_start_timeout_s", Sentinel("design_required")),
    ("paths.thumb_resample", "bilinear"),  # Pillow's member names are upper case
    ("paths.thumb_resample", "SINC"),
    ("paths.thumb_resample", 2),
    ("paths.thumb_jpeg_subsampling", "4:1:1"),  # accepted by Pillow only as a legacy alias of 4:2:0
    ("paths.thumb_jpeg_subsampling", "keep"),
    ("paths.thumb_jpeg_subsampling", 2),
    ("runtime.redo_undecided_shards", "yes"),
    ("features.phash_bits", 64),
    ("features.working_size_long_side", 0),
    ("features.working_size_long_side", Sentinel("fit_from_gt")),
    ("paths.thumb_long_side", 0),
    ("paths.thumb_long_side", Sentinel("fit_from_bench")),
    ("paths.thumb_jpeg_quality", 101),
    ("paths.thumb_jpeg_quality", Sentinel("fit_from_bench")),
    ("paths.thumb_color", "white"),
    ("paths.thumb_color.alpha", "blend"),
    ("paths.thumb_color.background_rgb", [255, 255]),
    ("paths.thumb_color.background_rgb", [255, 255, 256]),
    ("paths.thumb_color.icc", "embedded"),
    ("runtime.cpu_workers", 0),
    ("runtime.cpu_workers", Sentinel("fit_from_bench")),
    ("runtime.shard_size", 0),
    ("runtime.shard_size", Sentinel("fit_from_bench")),
    ("runtime.resume", "yes"),
    ("runtime.retry_limit", -1),
    ("runtime.retry_limit", Sentinel("design_required")),
    ("input.listing.decode_to_detect", False),
    ("input.listing.exclude_concept_files", "yes"),
    ("input.folder_mode.concept_text_file.enabled", "yes"),
    ("input.folder_mode.concept_text_file.names", "info.txt"),
    ("input.folder_mode.concept_text_file.names", [""]),
    ("input.folder_mode.concept_csv.auto_name", ""),
    ("input.sources", []),
    (
        "input.sources",
        [{"id": "a", "root": "x", "mode": "folder"}, {"id": "a", "root": "y", "mode": "folder"}],
    ),
    ("input.sources", [{"id": "a", "root": Sentinel("deploy_required"), "mode": "folder"}]),
    ("input.sources", [{"id": "a", "root": "x", "mode": "mixed"}]),
]


@pytest.mark.parametrize(("key", "bad"), REFUSALS, ids=[f"{k}={v!r}" for k, v in REFUSALS])
def test_bad_value_is_refused_naming_its_key(values: dict[str, Any], key: str, bad: Any) -> None:
    with pytest.raises(DecodeConfigError) as err:
        h.settings_of(h.override(values, key, bad))
    expected = key.rsplit(".", 1)[0] + "." if key.startswith("input.sources") else key.split(".", 1)[0]
    assert expected in str(err.value) or key.split(".")[-1] in str(err.value)


MISSING = [k for k, _, _ in OVERRIDES if k != "integrity.min_side_px"] + [
    "features.phash_bits",
    "input.listing.decode_to_detect",
    "input.sources",
]


@pytest.mark.parametrize("key", sorted(set(MISSING)))
def test_missing_key_is_refused(values: dict[str, Any], key: str) -> None:
    broken = copy.deepcopy(values)
    node = broken
    parts = key.split(".")
    for part in parts[:-1]:
        node = node[part]
    del node[parts[-1]]
    with pytest.raises(DecodeConfigError, match=parts[-1]):
        h.settings_of(broken)


def test_cpu_workers_auto_uses_the_detector(values: dict[str, Any]) -> None:
    auto = h.override(values, "runtime.cpu_workers", "auto")
    assert DecodeSettings.from_values(auto, workers_detector=lambda: 5).cpu_workers == 5
    assert DecodeSettings.from_values(auto, workers_detector=lambda: 0).cpu_workers == 1


def test_detect_cpu_workers_honours_a_cgroup_quota(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert settings_mod.detect_cpu_workers() >= 1
    with monkeypatch.context() as patched:
        patched.setattr(settings_mod, "_cgroup_quota", lambda: 0.4)
        assert settings_mod.detect_cpu_workers() == 1
    v2 = tmp_path / "cpu.max"
    v2.write_text("150000 100000\n", encoding="ascii")
    assert settings_mod._cgroup_quota(str(v2)) == 1.5
    v2.write_text("max 100000\n", encoding="ascii")
    assert settings_mod._cgroup_quota(str(v2), str(tmp_path / "none"), str(tmp_path / "none")) is None
    q, p = tmp_path / "q", tmp_path / "p"
    q.write_text("200000", encoding="ascii")
    p.write_text("100000", encoding="ascii")
    assert settings_mod._cgroup_quota(str(tmp_path / "none"), str(q), str(p)) == 2.0
    q.write_text("-1", encoding="ascii")
    assert settings_mod._cgroup_quota(str(tmp_path / "none"), str(q), str(p)) is None


# ---- decoders are refused, never skipped -------------------------------------------------------------------------------
def test_vips_is_refused_with_its_name(values: dict[str, Any]) -> None:
    settings = h.settings_of(h.override(values, "integrity.decode_fallbacks", ["vips", "opencv"]))
    with pytest.raises(DecodeConfigError, match="vips"):
        ensure_decoders_available(settings)


def test_missing_opencv_is_refused_with_its_name(values: dict[str, Any]) -> None:
    def importer(name: str) -> Any:
        if name == "cv2":
            raise ImportError("no cv2")
        return object()

    with pytest.raises(DecodeConfigError, match="opencv"):
        ensure_decoders_available(h.settings_of(values), importer=importer)
    ensure_decoders_available(
        h.settings_of(h.override(values, "integrity.decode_fallbacks", [])), importer=importer
    )


def test_missing_required_library_is_refused(values: dict[str, Any]) -> None:
    def importer(name: str) -> Any:
        if name == "pillow_heif":
            raise ImportError("gone")
        return object()

    with pytest.raises(DecodeConfigError, match="pillow_heif"):
        ensure_decoders_available(h.settings_of(values), importer=importer)
    ensure_decoders_available(h.settings_of(values))  # the real environment has everything configured


# ---- stage hash --------------------------------------------------------------------------------------------------------
RESULT_KEYS = [
    ("integrity.max_image_pixels", 4321),
    ("integrity.decode_fallbacks", []),
    ("integrity.animated_formats", ["gif"]),
    ("integrity.other_multi_frame", "first_frame"),
    ("integrity.min_side_px", 8),
    ("integrity.decode_time_limit_s", 12.5),
    ("integrity.max_file_bytes", 1000),
    ("features.working_size_long_side", 64),
    ("paths.thumb_long_side", 32),
    ("paths.thumb_jpeg_quality", 70),
    ("paths.thumb_color.alpha", "discard"),
    ("paths.thumb_color.background_rgb", [0, 0, 0]),
    ("paths.thumb_color.icc", "to_srgb"),
    ("paths.thumb_resample", "LANCZOS"),
    ("paths.thumb_jpeg_subsampling", "4:4:4"),
]


@pytest.mark.parametrize(("key", "value"), RESULT_KEYS, ids=[k for k, _ in RESULT_KEYS])
def test_a_result_key_changes_the_stage_hash(values: dict[str, Any], key: str, value: Any) -> None:
    assert stage_hash_of(h.settings_of(values)) != stage_hash_of(
        h.settings_of(h.override(values, key, value))
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("runtime.cpu_workers", 5),
        ("runtime.shard_size", 99),
        ("runtime.retry_limit", 7),
        ("runtime.resume", False),
        (
            "runtime.redo_undecided_shards",
            False,
        ),  # it decides which shards are redone, not what a shard holds
        ("integrity.worker_start_timeout_s", 5),  # a lifecycle bound: it cannot change a result
    ],
)
def test_scheduling_keys_do_not_change_the_stage_hash(values: dict[str, Any], key: str, value: Any) -> None:
    assert stage_hash_of(h.settings_of(values)) == stage_hash_of(
        h.settings_of(h.override(values, key, value))
    )


# ---- agreement with the profile package -----------------------------------------------------------------------------------
def test_hash_view_matches_the_keys_the_profile_says_s0_and_s1_read(values: dict[str, Any]) -> None:
    config = load_profile(REPO / "configs" / "curation.example.yaml", project_root=REPO)
    s0, s1 = stage_view(config.values, "S0"), stage_view(config.values, "S1")
    declared = {
        re.sub(r"\[\d+\]", "", k)
        for k in {**s0, **s1}
        if k.startswith(("integrity.", "features.", "paths.thumb_"))
    }
    mine: set[str] = set()
    for key, value in h.settings_of(values).hash_view().items():
        if isinstance(value, dict):
            mine |= {f"{key}.{sub}" for sub in value}
        else:
            mine.add(key)
    # `integrity.worker_start_timeout_s` is read by S0 but cannot change a result, so it is not in the stage hash
    assert mine == declared - {"integrity.worker_start_timeout_s"}


def test_example_profile_values_and_refused_sentinels(tmp_path: Path) -> None:
    config = load_profile(REPO / "configs" / "curation.example.yaml", project_root=REPO)
    assert (
        config.get("integrity.decode_time_limit_s") == 30
        and config.get("integrity.max_file_bytes") == 268435456
    )
    assert (
        config.get("integrity.worker_start_timeout_s") == 60
        and config.get("runtime.redo_undecided_shards") is True
        and config.get("paths.thumb_resample") == "BILINEAR"
        and config.get("paths.thumb_jpeg_subsampling") == "4:2:0"
    )
    assert config.get("paths.thumb_color.alpha") == "composite" and list(
        config.get("integrity.decode_fallbacks")
    ) == ["opencv"]
    with pytest.raises(DecodeConfigError, match=r"input\.sources\[0\]\.root"):
        DecodeSettings.from_config(
            config
        )  # the template still holds deploy_required there: refused, never defaulted
    input_root = (
        tmp_path / "in"
    ).as_posix()  # outside the project: apply roots may not sit inside an input root
    text = (REPO / "configs" / "curation.example.yaml").read_text(encoding="utf-8")
    for old, new in (
        ("purpose: production", "purpose: smoke"),
        ("thumb_long_side: fit_from_bench", "thumb_long_side: 640"),
        ("thumb_jpeg_quality: fit_from_bench", "thumb_jpeg_quality: 95"),
        ("working_size_long_side: fit_from_gt", "working_size_long_side: 512"),
        ("shard_size: fit_from_bench", "shard_size: 1000"),
        ("retry_limit: design_required", "retry_limit: 2"),
        ("teardown_timeout_s: deploy_required", "teardown_timeout_s: 5"),
        (" root: deploy_required", f" root: {input_root}"),
        ("output_root: deploy_required", f"output_root: {(tmp_path / 'out').as_posix()}"),
        ("quarantine_root: deploy_required", f"quarantine_root: {(tmp_path / 'quarantine').as_posix()}"),
    ):
        assert old in text
        text = text.replace(old, new)
    ready = REPO / ".tmp" / "T-006" / "ready-profile.yaml"
    ready.parent.mkdir(parents=True, exist_ok=True)
    ready.write_text(text, encoding="utf-8")
    try:
        settings = DecodeSettings.from_config(load_profile(ready, project_root=REPO))
    finally:
        ready.unlink()
    assert (settings.thumb_long_side, settings.shard_size, settings.min_side_px) == (640, 1000, None)
    assert settings.sources[0].root == input_root and settings.decode_fallbacks == ("opencv",)
