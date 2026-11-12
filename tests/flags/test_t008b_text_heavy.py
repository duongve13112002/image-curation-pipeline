"""T-008b: the S5 rule `text_heavy` on the stored `text_area_ratio`. It is `not_run` while its cut point is a `fit_from_*`
sentinel (R-004) or while no score exists, and flags by a fitted cut point (a test overlay value here, never a real fit):
soft, with the action of `filters.text_heavy.actions.text_heavy` (R-003). The detector gives an area, never content, and
`screenshot_document` has no signal, so it never writes a row (R-032, R-001). Test values only; no model runs.

Platform note (Linux and Python 3.11): pure numpy over prepared inputs."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.flags import FlagsConfigError, FlagsSettings
from curation.flags.filters import FlagsResult, compute_flags
from s5_helpers import FIT, S5Image, s5_inputs, s5_settings, s5_values

CUT = "filters.text_heavy.threshold"


def _run(settings: FlagsSettings, images: list[S5Image]) -> FlagsResult:
    """Only `text_heavy` runs; every other filter is switched off."""
    filters = {
        n: dataclasses.replace(f, enabled=n == "text_heavy" and f.enabled)
        for n, f in settings.filters.items()
    }
    return compute_flags(dataclasses.replace(settings, filters=filters), s5_inputs(images))


def _outcome(result: FlagsResult) -> tuple[str, str]:
    o = next(o for o in result.outcomes if o.name == "text_heavy")
    return o.status, o.reason


def _rows(result: FlagsResult, images: list[S5Image]) -> dict[tuple[str, str], tuple[str, str, float]]:
    return {(images[r.node].name, r.flag): (r.level, r.action, r.signal_value) for r in result.rows}


def _images(*values: float | None) -> list[S5Image]:
    return [S5Image(f"i{n}", text=v) for n, v in enumerate(values)]


def test_t008b_the_filter_is_not_run_while_its_cut_point_is_a_sentinel(root: Path) -> None:
    images = _images(0.1, 0.9)  # scores exist: the sentinel alone keeps the filter from running (R-004)
    r = _run(s5_settings(root, **{CUT: FIT}), images)
    assert _outcome(r) == ("not_run", "not fitted: filters.text_heavy.threshold") and r.rows == []


def test_t008b_the_filter_is_not_run_without_scores_and_says_which_head(root: Path) -> None:
    r = _run(s5_settings(root), [S5Image("a"), S5Image("b")])  # no image has a `text_area_ratio`
    status, reason = _outcome(r)
    assert status == "not_run" and "text_area_ratio" in reason and "gpu_pass.heads.text_area_ratio" in reason
    assert r.rows == []


def test_t008b_a_fitted_cut_flags_the_scores_that_reach_it(root: Path) -> None:
    images = _images(0.1, 0.5, 0.9, None)  # the cut 0.5 (an overlay value in this test, not a fit)
    r = _run(s5_settings(root, **{CUT: 0.5}), images)
    assert _outcome(r)[0] == "ran"
    assert _rows(r, images) == {
        ("i1", "text_heavy"): ("text_area_ratio", "flag", 0.5),  # `>=`: the cut itself flags
        ("i2", "text_heavy"): ("text_area_ratio", "flag", 0.9),
    }  # i0 is below, i3 has no score (it never flags, R-001)


def test_t008b_the_action_of_the_level_is_the_profiles(root: Path) -> None:
    images = _images(0.8)
    for action in ("flag", "review", "reject"):
        r = _run(s5_settings(root, **{CUT: 0.5, "filters.text_heavy.actions.text_heavy": action}), images)
        assert _rows(r, images)[("i0", "text_heavy")][1] == action


def test_t008b_screenshot_document_never_writes_a_row(root: Path) -> None:
    images = _images(0.99)
    s = s5_settings(root, **{CUT: 0.1, "filters.text_heavy.actions.screenshot_document": "reject"})
    assert {flag for _, flag in _rows(_run(s, images), images)} == {
        "text_heavy"
    }  # area alone is no image type


@given(
    cut=st.floats(0.001, 1.0),
    scores=st.lists(st.one_of(st.none(), st.floats(0.0, 1.0)), min_size=1, max_size=8),
)
def test_t008b_the_flagged_images_are_exactly_those_at_or_above_the_cut(
    tmp_path: Path, cut: float, scores: list[float | None]
) -> None:
    if all(s is None for s in scores):
        return  # no score exists: not_run, covered above
    images = _images(*scores)
    r = _run(s5_settings(tmp_path, **{CUT: cut}), images)
    assert {name for name, _ in _rows(r, images)} == {
        f"i{n}" for n, s in enumerate(scores) if s is not None and s >= cut
    }


# ---- configuration: `filters.text_heavy.signal` and the cut ---------------------------------------------------------
def test_t008b_the_signal_is_a_validated_profile_value(root: Path) -> None:
    assert s5_settings(root).filters["text_heavy"].signal == "text_area_ratio"
    for bad, text in (
        ("text_probe_p", "filters.text_heavy.signal must be one of text_area_ratio"),
        ("", "filters.text_heavy.signal must be one of"),
        (3, "filters.text_heavy.signal must be one of"),
    ):
        with pytest.raises(FlagsConfigError, match=text):
            s5_settings(root, **{"filters.text_heavy.signal": bad})
    values: dict[str, Any] = s5_values(root)
    del values["filters"]["text_heavy"]["signal"]
    with pytest.raises(FlagsConfigError, match="filters.text_heavy.signal is missing"):
        FlagsSettings.from_values(values)
    values = s5_values(root)
    values["filters"]["text_heavy"]["signal"] = None
    with pytest.raises(FlagsConfigError, match="filters.text_heavy.signal must not be null"):
        FlagsSettings.from_values(values)
    values = s5_values(root)
    values["filters"]["text_heavy"]["signal"] = FIT
    with pytest.raises(FlagsConfigError, match="still holds the sentinel"):
        FlagsSettings.from_values(values)


def test_t008b_the_other_filters_carry_no_signal(root: Path) -> None:
    assert all(f.signal is None for n, f in s5_settings(root).filters.items() if n != "text_heavy")


def test_t008b_a_disabled_text_head_leaves_the_filter_valid_and_not_run(root: Path) -> None:
    s = s5_settings(root, **{"gpu_pass.heads.text_area_ratio": {"enabled": False}})
    assert s.filters["text_heavy"].enabled and "text_area_ratio" not in [x.slot for x in s.gpu_pass.slots]
    r = _run(s, _images(0.9))
    assert _outcome(r)[0] == "ran"  # the table has a score, so the head's switch is not S5's concern
    assert _outcome(_run(s, [S5Image("a")]))[0] == "not_run"
