"""T-FAM190 (decisions 190 and 235, R-007): the profile check of `ground_truth.silver.families` warns, never refuses.

`fit`, `silver-judge` and `keyword-judge` compare judges and scorers, so they warn once per profile model id that has no entry;
`score` and `route` read no label and stay silent. No mode turns an unmapped id into a profile problem. A sentinel
(`deploy_required`) names no model yet and is skipped."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.profile import families as profile_families
from curation.profile.families import FAMILY_MODES, unmapped_model_ids
from curation.profile.sentinels import Sentinel
from profile_helpers import has_problem, problems_of, set_path

BACKEND_MODEL = "vlm.backends.cloud_claude.model.id"
LOGGER = "curation.profile.families"


@pytest.fixture(autouse=True)
def fresh_warnings() -> Any:
    profile_families.reset_warned()
    yield
    profile_families.reset_warned()


def warned(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [str(r.args[0]) for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]  # type: ignore[index]


def test_fit_warns_about_an_unmapped_profile_model_id_and_loads(
    root: Path, ready: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    assert problems_of(root, ready, "fit") == []  # the dev example maps every id of its profile
    assert warned(caplog) == []
    ready["ground_truth"]["silver"]["families"].pop("claude-haiku-5-5")
    assert problems_of(root, ready, "fit") == []  # a warning, not an error
    assert warned(caplog) == ["claude-haiku-5-5"]
    assert problems_of(root, ready, "fit") == []
    assert warned(caplog) == ["claude-haiku-5-5"]  # once per id per process


def test_score_and_route_stay_silent_with_an_incomplete_map(
    root: Path, ready: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    ready["ground_truth"]["silver"]["families"] = {}
    for mode in ("score", "route", "review-export", "review-run", "decide", "apply"):
        assert not has_problem(problems_of(root, ready, mode), BACKEND_MODEL), mode
    assert problems_of(root, ready, "score") == [] and problems_of(root, ready, "route") == []
    assert warned(caplog) == []
    assert problems_of(root, ready, "fit") == []  # the label-consuming mode loads too, and warns
    assert "claude-haiku-5-5" in warned(caplog)


@pytest.mark.parametrize("mode", ["silver-judge", "keyword-judge"])
def test_the_judge_modes_warn_about_an_unmapped_review_provider_model(
    root: Path, ready: dict[str, Any], mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    ready["ground_truth"]["silver"]["families"].pop(
        "sonnet"
    )  # the alias of the base example's claude provider
    assert not [p for p in problems_of(root, ready, mode) if p.code == "family"]
    assert warned(caplog) == ["sonnet"]


def test_a_sentinel_model_id_is_skipped(
    root: Path, ready: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    set_path(ready, BACKEND_MODEL, "deploy_required")
    ready["ground_truth"]["silver"]["families"].pop("claude-haiku-5-5")
    assert problems_of(root, ready, "fit") == []
    assert "claude-haiku-5-5" not in warned(caplog)


def test_families_accept_a_dotted_model_id_key_and_refuse_a_bad_one(
    root: Path, ready: dict[str, Any]
) -> None:
    assert "Qwen3.5-4B" in ready["ground_truth"]["silver"]["families"]
    assert problems_of(root, ready) == []
    ready["ground_truth"]["silver"]["families"]["bad id"] = "x"
    assert has_problem(problems_of(root, ready), "ground_truth.silver.families.bad id", "name")


def test_every_family_mode_is_a_known_run_mode() -> None:
    from curation.profile import MODES

    assert set(FAMILY_MODES) <= set(MODES)
    assert {"score", "route"}.isdisjoint(FAMILY_MODES)


_IDS = st.text(alphabet="abcdef0123.-_", min_size=1, max_size=8)


@given(ids=st.lists(_IDS, min_size=1, max_size=4, unique=True), mapped=st.sets(_IDS, max_size=4))
def test_unmapped_model_ids_are_exactly_the_providers_models_without_an_entry(
    ids: list[str], mapped: set[str]
) -> None:
    """Property: for the judge modes the reported ids are the review providers' models absent from the map, in order."""
    values: dict[str, Any] = {
        "review": {"agents": {"providers": {f"p{i}": {"model": m} for i, m in enumerate(ids)}}},
        "ground_truth": {"silver": {"families": {m: "f" for m in mapped}}},
    }
    got = unmapped_model_ids(values, "keyword-judge")
    assert [m for _, m in got] == [m for m in ids if m not in mapped]
    assert unmapped_model_ids(values, "score") == []
    values["review"]["agents"]["providers"]["s"] = {"model": Sentinel("deploy_required")}
    assert len(unmapped_model_ids(values, "keyword-judge")) == len(got)  # a sentinel is never reported
