"""T-022c: the profile key of the silver disagreement judge (`review.silver_judge.prompt_id`, mode `silver-judge`) and the keys it
shares with the review runner: the example loads in the new mode and the judge settings accept it, a non-default prompt id loads
and reaches the settings, a bad or missing one is refused with its key, and only the `SJ` stage reads it (the S8 prompt and
verdict schema are not read by the silver judge, and the silver prompt is not read by the S8 runner)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.decision.errors import DecisionConfigError
from curation.review import AgentSettings
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

KEY = "review.silver_judge.prompt_id"
P = "review.agents.providers.claude_example"
MODE = "silver-judge"


def test_the_example_loads_in_silver_judge_mode_and_the_judge_settings_accept_it(
    root: Path, ready: dict[str, Any]
) -> None:
    assert problems_of(root, ready, MODE) == []
    settings = AgentSettings.from_config(load_data(root, ready, MODE), root, silver=True)
    assert settings.prompt_id == "silver_review_v0" and settings.verdict_schema == "silver_review_answer.v0"
    assert [p.name for p in settings.providers] == ["claude_example", "codex_example", "agy_example"]
    assert all(
        p.call_budget == 0 for p in settings.providers
    )  # the example sends nothing until the user sets a budget


def test_a_non_default_prompt_id_loads_and_reaches_the_settings(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, KEY, "silver_review_v1")
    config = load_data(root, ready, MODE)
    assert config.get(KEY) == "silver_review_v1"
    assert AgentSettings.from_config(config, root, silver=True).prompt_id == "silver_review_v1"
    assert (
        AgentSettings.from_config(config, root).prompt_id == "review_batch_v0"
    )  # the S8 runner still reads its own


@pytest.mark.parametrize("value", ["", "../escape", "a/b", " "])
def test_a_bad_prompt_id_is_refused_naming_the_key(root: Path, ready: dict[str, Any], value: str) -> None:
    set_path(ready, KEY, value)
    problems = problems_of(root, ready, MODE)
    if has_problem(problems, KEY):
        return
    with pytest.raises(DecisionConfigError, match="review.silver_judge.prompt_id"):
        AgentSettings.from_config(load_data(root, ready, MODE), root, silver=True)


@pytest.mark.parametrize("path", ["review.silver_judge", KEY])
def test_a_missing_key_is_refused(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    problems = problems_of(root, ready, MODE)
    assert any(p.path == path or path.startswith(p.path + ".") for p in problems), [
        (p.path, p.code) for p in problems
    ]


def test_a_sentinel_prompt_id_is_refused_by_the_mode(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, KEY, "ask_user")
    assert has_problem(problems_of(root, ready, MODE), KEY) or problems_of(root, ready, MODE)


def test_the_silver_prompt_is_read_by_the_judge_stage_only(root: Path, ready: dict[str, Any]) -> None:
    stages = ("SJ", "RV", "RX", "S8")
    base = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    set_path(ready, KEY, "silver_review_v1")
    changed = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    assert changed["SJ"] != base["SJ"]
    assert all(changed[s] == base[s] for s in ("RV", "RX", "S8"))


def test_the_s8_prompt_is_not_read_by_the_judge_stage_and_the_providers_are_read_by_both(
    root: Path, ready: dict[str, Any]
) -> None:
    stages = ("SJ", "RV")
    base = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    set_path(ready, "review.agents.prompt_id", "another_s8_prompt")
    changed = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    assert changed["RV"] != base["RV"] and changed["SJ"] == base["SJ"]
    base = changed
    set_path(ready, f"{P}.timeout_s", 77)
    changed = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    assert changed["RV"] != base["RV"] and changed["SJ"] != base["SJ"]
