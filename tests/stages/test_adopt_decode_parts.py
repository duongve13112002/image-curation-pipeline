"""S0/S1 hash components (T-ADOPTSTALE): the row-policy keys are `config`, every column-defining key is a `format.` component
and a difference there is refused; the stage hash itself is unchanged."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from curation.decode import DecodeSettings
from curation.decode import run as decode_run
from curation.decode.adopt import CONFIG_KEYS, STAGE, adoption_of, hash_parts
from curation.decode.shard import STAGE as SHARD_STAGE
from curation.profile.adopt import ADOPTABLE_STAGES
from curation.storage.adopt import CONFIG, classify
from curation.storage.state import ShardState
from stage_helpers import profile_values


def _settings(tmp_path: Path, **changes: Any) -> DecodeSettings:
    values = profile_values(tmp_path, tmp_path / "in")
    s = DecodeSettings.from_values(values)
    return dataclasses.replace(s, **changes) if changes else s


def _parts(s: DecodeSettings) -> dict[str, str]:
    return hash_parts(s, decode_run.meta_document(s))


def changed(a: DecodeSettings, b: DecodeSettings) -> set[str]:
    pa, pb = _parts(a), _parts(b)
    diff = {n for n in set(pa) | set(pb) if pa.get(n) != pb.get(n)}
    assert (decode_run.stage_hash_of(a) != decode_run.stage_hash_of(b)) == bool(diff)
    return diff


def test_the_stage_name_is_the_one_the_shards_write_and_is_listed() -> None:
    assert STAGE == SHARD_STAGE and STAGE in ADOPTABLE_STAGES


def test_every_integrity_key_of_the_view_is_declared_config_except_the_fallback_set(tmp_path: Path) -> None:
    view = set(_settings(tmp_path).hash_view())
    assert CONFIG_KEYS <= view  # a renamed key must not silently fall out of the config set
    assert {k for k in view if k.startswith("integrity.")} == set(CONFIG_KEYS) | {
        "integrity.decode_fallbacks",
        "integrity.min_side_px",
    }


def test_a_fallback_toggle_that_moves_the_library_list_is_refused_naming_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # labelled double: `library_versions` lists opencv exactly when the fallback is on, as the real one does
    # (a real import of OpenCV is not needed to prove the classification)
    real = decode_run.library_versions
    monkeypatch.setattr(
        decode_run,
        "library_versions",
        lambda s: {**real(s), **({"opencv": "9.9.9"} if "opencv" in s.decode_fallbacks else {})},
    )
    base = _settings(tmp_path)
    assert (
        "opencv" in base.decode_fallbacks
    )  # the test profile turns the fallback on; the toggle turns it off
    other = dataclasses.replace(base, decode_fallbacks=())
    assert changed(base, other) == {"format.integrity.decode_fallbacks", "libraries"}
    listed = dataclasses.replace(other, adopt_stale_config=("decode",))
    adoption = adoption_of(listed, decode_run.meta_document(listed))
    assert adoption is not None
    state = ShardState(
        STAGE,
        "x",
        decode_run.stage_hash_of(base),
        "d",
        "a" * 32,
        "2026-01-01T00:00:00+00:00",
        (),
        hash_parts=tuple(sorted(_parts(base).items())),
    )
    result = classify(state, decode_run.stage_hash_of(listed), "d", adoption)
    assert result.kind == "identity_changed"
    assert "format key changed: integrity.decode_fallbacks" in result.detail


@pytest.mark.parametrize(
    "changes",
    [
        {"max_image_pixels": 123_456},
        {"animated_formats": frozenset({"gif"})},
        {"other_multi_frame": "first_frame"},
        {"decode_time_limit_s": 99.5},
        {"max_file_bytes": 7_777},
    ],
)
def test_a_row_policy_key_is_config_only(tmp_path: Path, changes: dict[str, Any]) -> None:
    base = _settings(tmp_path)
    key = next(iter(changes))
    if key == "other_multi_frame" and base.other_multi_frame == "first_frame":
        changes = {key: "reject"}
    if key == "animated_formats" and base.animated_formats == frozenset({"gif"}):
        changes = {key: frozenset({"gif", "apng"})}
    assert changed(base, dataclasses.replace(base, **changes)) == {CONFIG}


@pytest.mark.parametrize(
    ("field", "value", "component"),
    [
        ("phash_bits", 7, "format.features.phash_bits"),
        ("min_side_px", 3, "format.integrity.min_side_px"),
        ("working_size_long_side", 333, "format.features.working_size_long_side"),
        ("thumb_long_side", 33, "format.paths.thumb_long_side"),
        ("thumb_jpeg_quality", 33, "format.paths.thumb_jpeg_quality"),
        ("thumb_resample", "LANCZOS", "format.paths.thumb_resample"),
        ("thumb_jpeg_subsampling", "4:4:4", "format.paths.thumb_jpeg_subsampling"),
    ],
)
def test_a_column_defining_key_is_one_format_component(
    tmp_path: Path, field: str, value: Any, component: str
) -> None:
    base = _settings(tmp_path)
    if getattr(base, field) == value:
        value = (
            "BICUBIC" if field == "thumb_resample" else "4:2:0" if field == "thumb_jpeg_subsampling" else 1
        )
    assert changed(base, dataclasses.replace(base, **{field: value})) == {component}


def test_the_thumbnail_colour_block_is_one_format_component(tmp_path: Path) -> None:
    base = _settings(tmp_path)
    other = dataclasses.replace(base, thumb_color=dataclasses.replace(base.thumb_color, icc="convert"))
    assert changed(base, other) == {"format.paths.thumb_color"}


def test_library_versions_and_the_code_version_are_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _settings(tmp_path)
    before, hash_before = _parts(base), decode_run.stage_hash_of(base)
    real = decode_run.library_versions
    monkeypatch.setattr(decode_run, "library_versions", lambda s: {**real(s), "pillow": "0.0.1"})
    after = _parts(base)
    assert {n for n in before if before[n] != after[n]} == {"libraries"}
    assert decode_run.stage_hash_of(base) != hash_before
    monkeypatch.undo()
    monkeypatch.setattr(decode_run, "CODE_VERSION", "decode.v999")
    assert {n for n in before if before[n] != _parts(base)[n]} == {"code"}


def test_adoption_is_none_unless_listed_and_decides_by_component(tmp_path: Path) -> None:
    base = _settings(tmp_path)
    assert adoption_of(base, decode_run.meta_document(base)) is None
    listed = dataclasses.replace(base, adopt_stale_config=("decode",), max_file_bytes=5)
    adoption = adoption_of(listed, decode_run.meta_document(listed))
    assert adoption is not None

    def state(of: DecodeSettings) -> ShardState:
        return ShardState(
            STAGE,
            "x",
            decode_run.stage_hash_of(of),
            "d",
            "a" * 32,
            "2026-01-01T00:00:00+00:00",
            (),
            hash_parts=tuple(sorted(_parts(of).items())),
        )

    now = decode_run.stage_hash_of(listed)
    assert classify(state(base), now, "d", adoption).kind == "adopt"
    thumb = dataclasses.replace(base, thumb_long_side=base.thumb_long_side + 1)
    result = classify(state(thumb), now, "d", adoption)
    assert result.kind == "identity_changed" and "format key changed: paths.thumb_long_side" in result.detail


def test_the_profile_list_reaches_the_settings(tmp_path: Path) -> None:
    values = profile_values(tmp_path, tmp_path / "in")
    assert DecodeSettings.from_values(values).adopt_stale_config == ()
    values["runtime"]["adopt_stale_config"] = ["decode", "gpu_pass"]
    assert DecodeSettings.from_values(values).adopt_stale_config == ("decode", "gpu_pass")
    values["runtime"]["adopt_stale_config"] = ["decode", "decode"]
    with pytest.raises(ValueError, match="repeats"):
        DecodeSettings.from_values(values)
    values["runtime"]["adopt_stale_config"] = ["flags"]
    with pytest.raises(ValueError, match="cannot have shards kept"):
        DecodeSettings.from_values(values)
