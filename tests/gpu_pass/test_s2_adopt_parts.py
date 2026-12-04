"""S2 hash components (T-ADOPTSTALE): every value of the stage hash view lands in exactly one component, the stage hash
itself is unchanged, and a refused change is named. CPU only: settings objects, no model, no GPU."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from curation.gpu_pass import GpuPassSettings, stagehash
from curation.gpu_pass.adopt import STAGE, adoption_of, hash_parts
from curation.gpu_pass.plan import STAGE as PLAN_STAGE
from curation.gpu_pass.settings import DetectorHead
from curation.gpu_pass.stagehash import stage_hash_of
from curation.profile.adopt import ADOPTABLE_STAGES
from curation.storage.adopt import CONFIG, classify
from gp_helpers import gp_values

VERSIONS = {"numpy": "1.0", "pyarrow": "2.0", "Pillow": "3.0"}


def _base(tmp_path: Path) -> GpuPassSettings:
    return GpuPassSettings.from_values(gp_values(tmp_path))


def _with_detector(s: GpuPassSettings, head: DetectorHead) -> GpuPassSettings:
    slots = list(s.slots)
    slots[-1] = dataclasses.replace(slots[-1], detector=head)
    return dataclasses.replace(s, slots=tuple(slots))


def _replace_slot(s: GpuPassSettings, index: int, **changes: object) -> GpuPassSettings:
    slots = list(s.slots)
    slots[index] = dataclasses.replace(slots[index], **changes)  # type: ignore[arg-type]
    return dataclasses.replace(s, slots=tuple(slots))


def _replace_model(s: GpuPassSettings, index: int, **changes: object) -> GpuPassSettings:
    model = dataclasses.replace(s.slots[index].model, **changes)  # type: ignore[arg-type]
    return _replace_slot(s, index, model=model)


def changed(
    a: GpuPassSettings, b: GpuPassSettings, va: dict[str, str] = VERSIONS, vb: dict[str, str] = VERSIONS
) -> set[str]:
    """Components that differ; asserts the stage hash moves exactly when some component does."""
    pa, pb = hash_parts(a, va), hash_parts(b, vb)
    diff = {n for n in set(pa) | set(pb) if pa.get(n) != pb.get(n)}
    assert (stage_hash_of(a, va) != stage_hash_of(b, vb)) == bool(diff)
    return diff


HEAD = DetectorHead(
    class_levels=(("a", "explicit"), ("b", "suggestive")), run_mode="all", min_nsfw_level=None
)


def test_the_stage_name_is_the_one_the_plan_writes_and_is_listed_in_the_registry() -> None:
    assert STAGE == PLAN_STAGE and STAGE in ADOPTABLE_STAGES


def test_equal_settings_give_equal_parts_and_the_hash_is_untouched(tmp_path: Path) -> None:
    s = _base(tmp_path)
    assert changed(s, _base(tmp_path)) == set()
    assert CONFIG in hash_parts(s, VERSIONS)
    # the formula is the one that existed before this task: pinned by the digest-pin suites; here it must not need parts
    assert stage_hash_of(s, VERSIONS).startswith("sha256:")


@pytest.mark.parametrize("field", ["revision", "repository", "precision", "source"])
def test_a_model_identity_change_is_one_model_component(tmp_path: Path, field: str) -> None:
    s = _base(tmp_path)
    for i, slot in enumerate(s.slots):
        value = getattr(slot.model, field)
        other = _replace_model(s, i, **{field: f"{value}-x"})
        assert changed(s, other) == {f"model.{slot.slot}"}


def test_a_changed_input_preprocessing_is_model_identity(tmp_path: Path) -> None:
    s = _base(tmp_path)
    model = s.slots[0].model
    other = _replace_model(s, 0, input=dataclasses.replace(model.input, resample="LANCZOS"))
    assert changed(s, other) == {f"model.{s.slots[0].slot}"}


def test_pixel_limit_change_cannot_be_adopted_as_config_only(tmp_path: Path) -> None:
    s = _base(tmp_path)
    other = dataclasses.replace(s, max_image_pixels=s.max_image_pixels + 1)
    assert changed(s, other) == {"format.integrity.max_image_pixels"}


def test_a_changed_model_id_is_model_identity(tmp_path: Path) -> None:
    s = _base(tmp_path)
    other = _replace_model(s, 0, model_id=s.slots[0].model.model_id + "-b")
    assert changed(s, other) == {f"model.{s.slots[0].slot}"}


def test_a_changed_positive_label_is_a_format_key(tmp_path: Path) -> None:
    s = _base(tmp_path)
    index = next(i for i, slot in enumerate(s.slots) if slot.slot == "watermark_p")
    other = _replace_slot(s, index, positive_label="other")
    assert changed(s, other) == {"format.gpu_pass.heads.watermark_p.positive_label"}


def test_the_detector_class_map_is_a_format_key_and_its_gate_is_config(tmp_path: Path) -> None:
    s = _with_detector(_base(tmp_path), HEAD)
    slot = s.slots[-1].slot
    classes = _with_detector(
        s, dataclasses.replace(HEAD, class_levels=(("a", "suggestive"), ("b", "suggestive")))
    )
    assert changed(s, classes) == {f"format.gpu_pass.heads.{slot}.class_levels"}
    mode = _with_detector(s, dataclasses.replace(HEAD, run_mode="nsfw_level_at_least", min_nsfw_level=0.5))
    assert changed(s, mode) == {CONFIG}
    cut = _with_detector(mode, dataclasses.replace(HEAD, run_mode="nsfw_level_at_least", min_nsfw_level=0.9))
    assert changed(mode, cut) == {CONFIG}


def test_library_versions_and_code_version_are_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _base(tmp_path)
    assert changed(s, s, VERSIONS, {**VERSIONS, "numpy": "9.9"}) == {"libraries"}
    before, hash_before = hash_parts(s, VERSIONS), stage_hash_of(s, VERSIONS)
    monkeypatch.setattr(stagehash, "CODE_VERSION", "gpu_pass.v999")
    after = hash_parts(s, VERSIONS)
    assert {n for n in before if before[n] != after[n]} == {"code"}
    assert stage_hash_of(s, VERSIONS) != hash_before


def test_every_leaf_of_the_hash_view_is_covered_by_a_component(tmp_path: Path) -> None:
    """The parts are built from the same objects as the view: the identity of every slot and every head key."""
    s = _with_detector(_base(tmp_path), HEAD)
    parts = hash_parts(s, VERSIONS)
    for slot in s.slots:
        assert f"model.{slot.slot}" in parts
        assert f"format.gpu_pass.heads.{slot.slot}.positive_label" in parts
    assert f"format.gpu_pass.heads.{s.slots[-1].slot}.class_levels" in parts
    view = s.hash_view()["slots"]
    assert set(view) == {slot.slot for slot in s.slots}
    assert set(view[s.slots[-1].slot]) == {
        "model",
        "identity",
        "label",
        "detector",
    }  # a new view key needs a component


def test_adoption_is_none_unless_listed_and_decides_by_component(tmp_path: Path) -> None:
    s = _base(tmp_path)
    assert adoption_of(s, VERSIONS) is None
    listed = dataclasses.replace(_with_detector(s, HEAD), adopt_stale_config=("gpu_pass",))
    adoption = adoption_of(listed, VERSIONS)
    assert adoption is not None
    old = _with_detector(s, dataclasses.replace(HEAD, run_mode="nsfw_level_at_least", min_nsfw_level=0.5))
    from curation.storage.state import ShardState

    def state(of: GpuPassSettings) -> ShardState:
        return ShardState(
            STAGE,
            "x",
            stage_hash_of(of, VERSIONS),
            "d",
            "a" * 32,
            "2026-01-01T00:00:00+00:00",
            (),
            hash_parts=tuple(sorted(hash_parts(of, VERSIONS).items())),
        )

    now = stage_hash_of(listed, VERSIONS)
    assert classify(state(old), now, "d", adoption).kind == "adopt"  # the gate moved
    renamed = _with_detector(_replace_slot(s, 0, positive_label="x"), HEAD)
    assert classify(state(renamed), now, "d", adoption).kind == "identity_changed"
