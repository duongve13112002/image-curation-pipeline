"""T-025: the `review.truth` profile block (decisions 401, 402): required, validated, read by the `RT` stage only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.ground_truth.review_truth import ReviewTruthError, ReviewTruthSettings
from curation.profile import reads
from profile_helpers import has_problem, problems_of


def test_the_example_sets_min_agent_judges_and_it_is_read(ready: dict[str, Any]) -> None:
    assert ready["review"]["truth"] == {"min_agent_judges": 1}
    assert ReviewTruthSettings.from_values(ready).min_agent_judges == 1


def test_a_non_default_min_agent_judges_is_accepted_and_moves_the_stage_hash(
    root: Path, ready: dict[str, Any]
) -> None:
    ready["review"]["truth"]["min_agent_judges"] = 3
    assert not has_problem(problems_of(root, ready), "review.truth.min_agent_judges")
    three = ReviewTruthSettings.from_values(ready)
    assert three.min_agent_judges == 3
    assert three.stage_hash != ReviewTruthSettings(1).stage_hash


@pytest.mark.parametrize("drop", ["block", "key"])
def test_an_absent_block_or_key_is_refused_by_the_profile_and_the_stage(
    root: Path, ready: dict[str, Any], drop: str
) -> None:
    if drop == "block":
        del ready["review"]["truth"]
        path = "review.truth"
    else:
        del ready["review"]["truth"]["min_agent_judges"]
        path = "review.truth.min_agent_judges"
    assert has_problem(problems_of(root, ready), path, "missing_key")
    with pytest.raises(ReviewTruthError, match="min_agent_judges is missing"):
        ReviewTruthSettings.from_values(ready)


@pytest.mark.parametrize("bad", [0, -1, 1.5, "1", True, None])
def test_a_wrong_min_agent_judges_is_refused(root: Path, ready: dict[str, Any], bad: Any) -> None:
    ready["review"]["truth"]["min_agent_judges"] = bad
    assert has_problem(problems_of(root, ready), "review.truth.min_agent_judges")
    with pytest.raises(ReviewTruthError, match="integer >= 1"):
        ReviewTruthSettings.from_values(ready)


def test_only_the_review_truth_stage_reads_the_block(ready: dict[str, Any]) -> None:
    # decision 402: no fit view (and no G, S8 or review-mode view) contains the key
    assert reads.readers("review.truth.min_agent_judges", ready) == {"RT"}
