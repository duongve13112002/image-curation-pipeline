"""`ReviewSettings`: every value from the profile fragment, refusals that name the key, sentinels refused, non-default values
taken (override tests)."""

from __future__ import annotations

from typing import Any

import pytest
from s8_helpers import set_in, values

from curation.decision import DecisionConfigError
from curation.profile.sentinels import Sentinel
from curation.review import ReviewSettings


def load(vals: dict[str, Any] | None = None) -> ReviewSettings:
    return ReviewSettings.from_values(vals or values())


def test_values_are_read_from_the_profile() -> None:
    s = load()
    assert (s.batch_size, s.rows, s.cols, s.thumb_long_side) == (2, 1, 2, 32)
    assert (s.format, s.jpeg_quality, s.background_rgb, s.label_px) == ("png", None, (250, 250, 250), 10)
    assert (s.cross_family_fraction, s.cross_family_seed, s.workers, s.verdict_schema) == (
        0.5,
        7,
        2,
        "agent_review.v0",
    )


@pytest.mark.parametrize(
    ("path", "value", "check"),
    [
        ("review.batch_size", 1, lambda s: s.batch_size == 1),
        ("review.contact_sheet.grid", [3, 4], lambda s: (s.rows, s.cols) == (3, 4)),
        ("review.contact_sheet.thumb_long_side", 64, lambda s: s.thumb_long_side == 64),
        ("review.contact_sheet.format", "jpeg", lambda s: s.format == "jpeg" and s.jpeg_quality == 80),
        ("review.contact_sheet.background_rgb", [0, 10, 20], lambda s: s.background_rgb == (0, 10, 20)),
        ("review.contact_sheet.label_px", 20, lambda s: s.label_px == 20),
        ("review.cross_family_check_fraction", 0.25, lambda s: s.cross_family_fraction == 0.25),
        ("review.cross_family_seed", 99, lambda s: s.cross_family_seed == 99),
        ("review.run.workers", 6, lambda s: s.workers == 6),
        ("review.run.read_ahead_batches", 0, lambda s: s.read_ahead_batches == 0),  # s8_helpers: 1
        ("review.run.read_ahead_batches", 4, lambda s: s.read_ahead_batches == 4),
    ],
)
def test_a_non_default_value_is_taken(path: str, value: Any, check: Any) -> None:
    assert check(load(set_in(values(), path, value)))


def test_the_jpeg_quality_is_read_only_while_the_format_is_jpeg() -> None:
    assert (
        load(
            set_in(
                set_in(values(), "review.contact_sheet.jpeg_quality", 1000),
                "review.contact_sheet.format",
                "png",
            )
        ).jpeg_quality
        is None
    )
    jpeg = set_in(values(), "review.contact_sheet.format", "jpeg")
    assert load(set_in(jpeg, "review.contact_sheet.jpeg_quality", 55)).jpeg_quality == 55
    with pytest.raises(DecisionConfigError, match="jpeg_quality"):
        load(set_in(jpeg, "review.contact_sheet.jpeg_quality", 101))
    with pytest.raises(DecisionConfigError, match="jpeg_quality"):
        load(set_in(jpeg, "review.contact_sheet.jpeg_quality", 0))


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("review.batch_size", Sentinel("fit_from_pilot"), "sentinel"),
        ("review.contact_sheet.grid", Sentinel("fit_from_pilot"), "sentinel"),
        ("review.contact_sheet.thumb_long_side", Sentinel("fit_from_pilot"), "sentinel"),
        ("review.cross_family_check_fraction", Sentinel("fit_from_pilot"), "sentinel"),
        ("review.batch_size", 0, ">= 1"),
        ("review.batch_size", 3, "exceeds the cells"),
        ("review.contact_sheet.grid", [1], "two integers"),
        ("review.contact_sheet.grid", [0, 2], "two integers"),
        ("review.contact_sheet.grid", [1, 2, 3], "two integers"),
        ("review.contact_sheet.grid", "2x2", "two integers"),
        ("review.contact_sheet.thumb_long_side", 0, ">= 1"),
        ("review.contact_sheet.format", "gif", "one of png, jpeg"),
        ("review.contact_sheet.background_rgb", [0, 0], "three integers"),
        ("review.contact_sheet.background_rgb", [0, 0, 256], "three integers"),
        ("review.contact_sheet.background_rgb", [0, 0, -1], "three integers"),
        ("review.contact_sheet.label_px", 0, ">= 1"),
        ("review.cross_family_check_fraction", 1.1, "in \\[0, 1\\]"),
        ("review.cross_family_seed", -1, ">= 0"),
        ("review.cross_family_seed", 1.5, ">= 0"),
        ("review.run.workers", 0, ">= 1"),
        ("review.run.read_ahead_batches", -1, ">= 0"),
        ("review.run.read_ahead_batches", True, ">= 0"),
        ("review.run.read_ahead_batches", 1.5, ">= 0"),
        ("review.verdict_schema", "", "non-empty text"),
    ],
)
def test_a_bad_value_is_refused_with_its_key(path: str, value: Any, message: str) -> None:
    with pytest.raises(DecisionConfigError, match=message):
        load(set_in(values(), path, value))


@pytest.mark.parametrize(
    "path",
    [
        "review.contact_sheet",
        "review.run",
        "review.run.read_ahead_batches",
        "review.batch_size",
        "review.cross_family_seed",
        "review.contact_sheet.format",
        "review.contact_sheet.label_px",
    ],
)
def test_a_missing_key_is_refused_and_never_defaulted(path: str) -> None:
    v = values()
    *head, last = path.split(".")
    cur = v
    for part in head:
        cur = cur[part]
    del cur[last]
    with pytest.raises(DecisionConfigError, match="missing"):
        load(v)
