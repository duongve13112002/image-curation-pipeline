"""F-006: a changed JPEG request must not reuse the old calibration map."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import s7s_calibration_doc, s7s_settings

from curation.fit.collect import write_collect_file
from curation.storage import Storage
from curation.vlm.stage import calibration_key, request_identity
from curation.vlm.stage_calibration import CalibrationError, parse_calibration
from profile_helpers import make_root


def test_changed_jpeg_quality_refuses_old_map(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    old = s7s_settings(root, **{"vlm.image_max_side": 32, "vlm.roles.scorer.image.jpeg_quality": 90})
    new = s7s_settings(root, **{"vlm.image_max_side": 32, "vlm.roles.scorer.image.jpeg_quality": 20})
    assert request_identity(old.vlm) != request_identity(new.vlm)
    calibration = parse_calibration(s7s_calibration_doc(old))
    backend = new.vlm.backends[new.vlm.roles["scorer"].backend]
    old_key = calibration_key(old, "own", "score_first_token", backend.provider, backend.model_id)
    new_key = calibration_key(new, "own", "score_first_token", backend.provider, backend.model_id)
    assert calibration.calibrate(old_key, 0.7) is not None
    assert calibration.calibrate(new_key, 0.7) is None


def test_sampling_fields_allow_list_is_not_request_identity(tmp_path: Path) -> None:
    """T-VLMKEY: `sampling_fields` only lists which role sampling keys the loader accepts, so widening it changes no
    request and keeps the stored answers and the calibration key; a sampling value the role sends still changes both."""
    original = s7s_settings(make_root(tmp_path / "project"))
    vlm = original.vlm
    role = vlm.roles["scorer"]
    backend = vlm.backends[role.backend]
    widened = replace(
        vlm,
        backends={
            **vlm.backends,
            role.backend: replace(backend, sampling_fields=(*backend.sampling_fields, "test-sampling-field")),
        },
    )
    assert request_identity(widened) == request_identity(vlm)
    before = calibration_key(original, "own", "score_first_token", backend.provider, backend.model_id)
    same = calibration_key(
        replace(original, vlm=widened), "own", "score_first_token", backend.provider, backend.model_id
    )
    assert same == before
    sent = replace(
        vlm, roles={**vlm.roles, "scorer": replace(role, sampling={**role.sampling, "test_setting": "x"})}
    )
    assert request_identity(sent) != request_identity(vlm)


def test_old_artifact_is_refused_with_refit_instruction(tmp_path: Path) -> None:
    settings = s7s_settings(make_root(tmp_path / "project"))
    old = s7s_calibration_doc(settings)
    old["schema"] = "vlm_calibration.v1"
    for entry in old["entries"]:
        entry["key"].pop("request_identity")
    with pytest.raises(CalibrationError, match="request_identity.*refit"):
        parse_calibration(old)


def test_collection_producer_uses_the_stage_request_identity(root: Path, posix_store: Storage) -> None:
    settings = s7s_settings(root)
    backend = settings.vlm.backends[settings.vlm.roles["scorer"].backend]
    keys = write_collect_file(
        posix_store, settings.vlm, "test-collect.json", "test-fitted.json", settings.calibration_kinds
    )
    assert calibration_key(settings, "own", "score_first_token", backend.provider, backend.model_id) in keys


@pytest.mark.parametrize(
    "field",
    [
        "image_max_side",
        "image_resample",
        "max_image_pixels",
        "model_id",
        "model_revision",
        "provider",
        "dialect",
        "accepted_image_formats",
        "extra_body",
        "thinking_off_wire",
        "capability_probe",
        "logprobs",
        "structured_max_tokens",
        "prompt_id",
        "mode",
        "image",
        "max_tokens",
        "sampling",
        "reasoning",
        "output",
    ],
)
def test_request_fields_invalidate_calibration(tmp_path: Path, field: str) -> None:
    original = s7s_settings(make_root(tmp_path / "project"))
    vlm = original.vlm
    role = vlm.roles["scorer"]
    backend = vlm.backends[role.backend]
    value: Any
    if field in {"image_max_side", "max_image_pixels"}:
        value = (getattr(vlm, field) or 1) + 1
        changed = replace(vlm, **{field: value})
    elif field == "image_resample":
        changed = replace(vlm, image_resample="BILINEAR" if vlm.image_resample != "BILINEAR" else "BICUBIC")
    elif field in {
        "model_id",
        "model_revision",
        "provider",
        "dialect",
        "accepted_image_formats",
        "extra_body",
        "thinking_off_wire",
        "capability_probe",
        "logprobs",
        "structured_max_tokens",
    }:
        old = getattr(backend, field)
        if field in {"extra_body", "thinking_off_wire"}:
            value = {**(old or {}), "test_switch": "other"}
        elif field == "accepted_image_formats":
            value = ("test-format",)
        elif field == "capability_probe":
            value = not old
        elif field == "structured_max_tokens":
            value = old + 1
        else:
            value = str(old) + "-other"
        changed = replace(vlm, backends={**vlm.backends, role.backend: replace(backend, **{field: value})})
    else:
        old = getattr(role, field)
        if field == "image":
            assert role.image is not None
            value = replace(role.image, jpeg_quality=role.image.jpeg_quality - 1)
        elif field in {"sampling", "reasoning", "output"}:
            value = {**old, "test_setting": "other"}
        elif field == "max_tokens":
            value = old + 1
        else:
            value = str(old) + "-other"
        changed = replace(vlm, roles={**vlm.roles, "scorer": replace(role, **{field: value})})
    new = replace(original, vlm=changed)
    before = calibration_key(original, "own", "score_first_token", backend.provider, backend.model_id)
    after = calibration_key(new, "own", "score_first_token", backend.provider, backend.model_id)
    assert before != after
