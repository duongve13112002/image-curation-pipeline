"""T-012 piece 3: the profile keys of S8 and the review export (`decision.vlm_present_p_min`, `decision.vlm_absent_p_max`,
`decision.run.workers`, `review.contact_sheet.{format,jpeg_quality,background_rgb,label_px}`, `review.cross_family_seed`,
`review.run.workers`): a non-default value loads, a bad one is refused with its key, a missing one is refused, the VLM bands
may not overlap, a `fit_from_gt` band is refused by `decide` only, and `decide` no longer needs the export-only keys."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from curation.decision import DecisionConfigError, DecisionSettings
from curation.review import ReviewSettings
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

OVERRIDES: list[tuple[str, Any]] = [
    ("decision.vlm_present_p_min", 0.7),
    ("decision.vlm_absent_p_max", 0.1),
    ("decision.run.workers", 3),
    ("review.contact_sheet.format", "jpeg"),
    ("review.contact_sheet.jpeg_quality", 50),
    ("review.contact_sheet.background_rgb", [1, 2, 3]),
    ("review.contact_sheet.label_px", 20),
    ("review.cross_family_seed", 5),
    ("review.run.workers", 2),
]


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_a_non_default_value_loads_and_reaches_the_stage_settings(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    config = load_data(root, ready, "decide")
    got = config.get(path)
    assert (
        list(got) if isinstance(got, tuple) else got
    ) == value  # the loaded profile freezes lists to tuples
    decide = DecisionSettings.from_config(config)
    assert (decide.vlm_present_p_min, decide.vlm_absent_p_max, decide.workers) == (
        config.get("decision.vlm_present_p_min"),
        config.get("decision.vlm_absent_p_max"),
        config.get("decision.run.workers"),
    )
    review = ReviewSettings.from_config(config)
    assert (review.workers, review.cross_family_seed, review.label_px) == (
        config.get("review.run.workers"),
        config.get("review.cross_family_seed"),
        config.get("review.contact_sheet.label_px"),
    )


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("decision.vlm_present_p_min", 1.5),
        ("decision.vlm_present_p_min", "high"),
        ("decision.vlm_absent_p_max", -0.2),
        ("decision.run.workers", 0),
        ("decision.run.workers", 2.5),
        ("review.contact_sheet.format", "gif"),
        ("review.contact_sheet.jpeg_quality", 101),
        ("review.contact_sheet.jpeg_quality", 0),
        ("review.contact_sheet.background_rgb", [1, 2]),
        ("review.contact_sheet.background_rgb", [1, 2, 300]),
        ("review.contact_sheet.label_px", 0),
        ("review.cross_family_seed", -1),
        ("review.run.workers", 0),
    ],
)
def test_a_bad_value_is_refused_with_its_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    assert any(p.path == path or p.path.startswith(path + "[") for p in problems_of(root, ready))


@pytest.mark.parametrize(
    "path",
    [
        "decision.vlm_present_p_min",
        "decision.vlm_absent_p_max",
        "decision.run",
        "review.contact_sheet.format",
        "review.contact_sheet.jpeg_quality",
        "review.contact_sheet.background_rgb",
        "review.contact_sheet.label_px",
        "review.cross_family_seed",
        "review.run",
    ],
)
def test_a_missing_key_is_refused(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    assert problems_of(root, ready), path


def test_the_two_vlm_bands_may_not_overlap(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "decision.vlm_absent_p_max", 0.8)
    set_path(ready, "decision.vlm_present_p_min", 0.8)
    assert has_problem(problems_of(root, ready), "decision.vlm_absent_p_max", "cross")
    set_path(ready, "decision.vlm_absent_p_max", 0.79)
    assert not has_problem(problems_of(root, ready), "decision.vlm_absent_p_max", "cross")


def test_decide_refuses_an_unfitted_vlm_band_and_fit_accepts_it(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "decision.vlm_present_p_min", "fit_from_gt")
    set_path(ready, "decision.vlm_absent_p_max", "fit_from_gt")
    refused = {p.path for p in problems_of(root, ready, "decide") if p.code == "sentinel"}
    assert {"decision.vlm_present_p_min", "decision.vlm_absent_p_max"} <= refused
    assert "decision.vlm_present_p_min" not in {p.path for p in problems_of(root, ready, "route")}  # S8 only
    with pytest.raises(DecisionConfigError, match="sentinel"):
        DecisionSettings.from_config(load_data(root, ready))  # the stage refuses it again (defence in depth)


def test_decide_does_not_need_the_export_only_review_keys_but_review_export_does(
    root: Path, ready: dict[str, Any]
) -> None:
    for path in ("review.batch_size", "review.cross_family_check_fraction"):
        set_path(ready, path, "fit_from_pilot")
    assert problems_of(root, ready, "decide") == []
    refused = {p.path for p in problems_of(root, ready, "review-export") if p.code == "sentinel"}
    assert {"review.batch_size", "review.cross_family_check_fraction"} <= refused


def test_the_jpeg_quality_is_read_only_while_the_format_is_jpeg(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "review.contact_sheet.format", "png")
    set_path(ready, "review.contact_sheet.jpeg_quality", 50)
    stage_png = load_data(root, ready).stage_hash_input("RX")
    set_path(ready, "review.contact_sheet.jpeg_quality", 60)
    assert (
        load_data(root, ready).stage_hash_input("RX") == stage_png
    )  # a key that is not read does not change the stage
    set_path(ready, "review.contact_sheet.format", "jpeg")
    first = load_data(root, ready).stage_hash_input("RX")
    set_path(ready, "review.contact_sheet.jpeg_quality", 70)
    assert load_data(root, ready).stage_hash_input("RX") != first


def test_review_export_digest_binds_the_user_verdict_folder(root: Path, ready: dict[str, Any]) -> None:
    before = load_data(root, ready).stage_hash_inputs()
    # T-USERSRC F1: RX counts answers under review.user_path.folder.
    assert (
        sha256(before["RX"]).hexdigest() == "75f1689780d5305b73443f3c2f67ee91ebf5b596373d2cdf5a2ad152a187e112"
    )
    set_path(ready, "review.user_path.folder", "owner")
    after = load_data(root, ready).stage_hash_inputs()
    assert {stage for stage in before if before[stage] != after[stage]} == {"RI", "RX"}
