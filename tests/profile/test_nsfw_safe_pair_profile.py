"""T-NSFWFIT2 profile keys: the optional pair `filters.nsfw.safe_labels` and `filters.nsfw.safe_probability_max`. Each key has
an accepted non-default value that reaches the config and a refusal that names the key (AGENTS.md section 5); the pair
goes together; a profile without it loads unchanged.

Platform note (Linux and Python 3.11): pure data validation of YAML text; no file system or OS call beyond the project
root fixture."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import Sentinel, thaw
from profile_helpers import get_path, has_problem, load_data, problems_of, set_path

_LABELS, _CUT = "filters.nsfw.safe_labels", "filters.nsfw.safe_probability_max"


def _pair(ready: dict[str, Any], labels: Any = ("neutral",), cut: Any = 0.0002) -> None:
    set_path(ready, _LABELS, list(labels) if isinstance(labels, tuple) else labels)
    set_path(ready, _CUT, cut)


def test_a_profile_without_the_pair_is_valid_and_has_neither_key(root: Path, ready: dict[str, Any]) -> None:
    assert problems_of(root, ready) == []
    values = thaw(load_data(root, ready).values)
    assert (
        "safe_labels" not in values["filters"]["nsfw"]
        and "safe_probability_max" not in values["filters"]["nsfw"]
    )


@pytest.mark.parametrize(
    ("labels", "cut"),
    [
        (("neutral",), 0.0002),
        (("neutral", "low"), 0.3),
        (("neutral",), 1.0),  # the cut may be 1: every row below a probability of 1 flags
        (("neutral",), "fit_from_gt"),  # a template value until the benchmark fit sets it (R-004)
    ],
)
def test_a_non_default_pair_is_accepted_and_reaches_the_config(
    root: Path, ready: dict[str, Any], labels: tuple[str, ...], cut: Any
) -> None:
    _pair(ready, labels, cut)
    got = thaw(load_data(root, ready, "score").values)
    assert list(get_path(got, _LABELS)) == list(labels)
    value = get_path(got, _CUT)
    assert (value.name if isinstance(value, Sentinel) else value) == cut


@pytest.mark.parametrize(
    ("labels", "cut", "path"),
    [
        ([], 0.2, _LABELS),
        (["neutral", "neutral"], 0.2, _LABELS),
        ([1], 0.2, f"{_LABELS}[0]"),
        ("neutral", 0.2, _LABELS),
        (["neutral"], 0, _CUT),
        (["neutral"], 1.5, _CUT),
        (["neutral"], -0.1, _CUT),
        (["neutral"], "high", _CUT),
    ],
)
def test_a_bad_pair_value_is_refused_at_its_key(
    root: Path, ready: dict[str, Any], labels: Any, cut: Any, path: str
) -> None:
    _pair(ready, labels, cut)
    found = problems_of(root, ready)
    assert any(p.path.startswith(path) for p in found), found


@pytest.mark.parametrize(("given", "missing"), [(_LABELS, _CUT), (_CUT, _LABELS)])
def test_one_of_the_pair_without_the_other_is_refused(
    root: Path, ready: dict[str, Any], given: str, missing: str
) -> None:
    set_path(ready, given, ["neutral"] if given == _LABELS else 0.2)
    assert has_problem(problems_of(root, ready), missing, "cross")
