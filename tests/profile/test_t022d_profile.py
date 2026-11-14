"""T-022d: the profile keys of the keyword-visibility judge and of the router fit's use of its labels. The example loads in the new
mode, a non-default value loads and reaches its reader, a bad or missing one is refused with its key, and only the owning stages
read each key (`KJ` for the judge's, `G` and `FIT` for the selection caps, `FIT` for the cross-concept rule)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from curation.decision.errors import DecisionConfigError
from curation.fit.cal_settings import CalSettings
from curation.ground_truth.keyword_judge import min_judges_of
from curation.ground_truth.keyword_review import KeywordJudgingSettings
from curation.profile import thaw
from curation.review import AgentSettings
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

MODE = "keyword-judge"
PROMPT, MIN = "review.keyword_judge.prompt_id", "review.keyword_judge.min_judges"
CAP_SPLIT = "ground_truth.keyword_judging.max_images_per_split"
CAP_FOLDER = "ground_truth.keyword_judging.max_images_per_folder"
CROSS = "fit.keyword_labels.cross_concept_rows"


def test_the_example_loads_in_keyword_judge_mode_and_the_settings_accept_it(
    root: Path, ready: dict[str, Any]
) -> None:
    assert problems_of(root, ready, MODE) == []
    config = load_data(root, ready, MODE)
    settings = AgentSettings.from_config(config, root, keyword=True)
    assert settings.prompt_id == "keyword_visibility_v1"
    assert settings.verdict_schema == "keyword_visibility_answer.v0"
    assert [p.name for p in settings.providers] == ["claude_example", "codex_example", "agy_example"]
    assert all(p.call_budget == 0 for p in settings.providers)  # sends nothing until the user sets a budget
    assert min_judges_of(thaw(config.values), settings) == 2


def test_the_codex_example_provider_is_a_plain_profile_entry(root: Path, ready: dict[str, Any]) -> None:
    codex = AgentSettings.from_config(load_data(root, ready, MODE), root, keyword=True).provider(
        "codex_example"
    )
    assert codex.command[:2] == ("codex", "exec") and codex.stdin == "prompt" and codex.answer_key is None
    joined = " ".join(codex.command)
    assert "{sheet}" in joined and "{model}" in joined and "{effort}" in joined


def test_a_non_default_prompt_id_and_min_judges_load_and_reach_the_settings(
    root: Path, ready: dict[str, Any]
) -> None:
    # the example is v1 now (decision 196); v0 is the non-default
    set_path(ready, PROMPT, "keyword_visibility_v0")
    set_path(ready, MIN, 3)
    config = load_data(root, ready, MODE)
    settings = AgentSettings.from_config(config, root, keyword=True)
    assert settings.prompt_id == "keyword_visibility_v0"
    assert min_judges_of(thaw(config.values), settings) == 3


@pytest.mark.parametrize("value", ["", "../escape", "a/b", " "])
def test_a_bad_prompt_id_is_refused_naming_the_key(root: Path, ready: dict[str, Any], value: str) -> None:
    set_path(ready, PROMPT, value)
    if has_problem(problems_of(root, ready, MODE), PROMPT):
        return
    with pytest.raises(DecisionConfigError, match=r"review\.keyword_judge\.prompt_id"):
        AgentSettings.from_config(load_data(root, ready, MODE), root, keyword=True)


@pytest.mark.parametrize("value", [0, -1, 1.5, "2", True])
def test_a_bad_min_judges_is_refused_by_the_profile(root: Path, ready: dict[str, Any], value: Any) -> None:
    set_path(ready, MIN, value)
    assert has_problem(problems_of(root, ready, MODE), MIN)


def test_min_judges_above_the_provider_count_is_refused_by_the_profile_and_the_reader(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, MIN, 4)  # the example has three providers
    assert has_problem(problems_of(root, ready, MODE), MIN)
    data = copy.deepcopy(ready)
    set_path(data, MIN, 1)  # the reader still refuses a settings object that disagrees with its values
    config = load_data(root, data, MODE)
    settings = AgentSettings.from_config(config, root, keyword=True)
    with pytest.raises(DecisionConfigError, match="min_judges"):
        min_judges_of({**thaw(config.values), "review": {"keyword_judge": {"min_judges": 4}}}, settings)


FAMILIES = "ground_truth.silver.families"
MODELS = [f"review.agents.providers.{n}.model" for n in ("claude_example", "codex_example", "agy_example")]


def test_two_judges_of_one_family_do_not_satisfy_min_judges_two_in_the_profile(
    root: Path, ready: dict[str, Any]
) -> None:
    assert not has_problem(problems_of(root, ready, MODE), MIN)  # control: three models, three families
    same_model = copy.deepcopy(ready)
    for path in MODELS:
        set_path(same_model, path, "one-model")  # three agent names on one model are one judge
    assert has_problem(problems_of(root, same_model, MODE), MIN)
    mapped = copy.deepcopy(ready)
    models = [
        "model-a",
        "model-b",
        "model-c",
    ]  # family keys are profile names (no '.'), so the example's dotted ids stay unmapped
    for path, model in zip(MODELS, models, strict=True):
        set_path(mapped, path, model)
    assert not has_problem(problems_of(root, mapped, MODE), MIN)  # three models, three families
    set_path(mapped, FAMILIES, dict.fromkeys(models, "one-family"))  # the profile's family mapping decides
    assert has_problem(problems_of(root, mapped, MODE), MIN)
    set_path(mapped, MIN, 1)
    assert not has_problem(problems_of(root, mapped, MODE), MIN)  # one judge needs one family


@pytest.mark.parametrize(
    "path",
    [
        "review.keyword_judge",
        PROMPT,
        MIN,
        "ground_truth.keyword_judging",
        CAP_SPLIT,
        CAP_FOLDER,
        "fit.keyword_labels",
        CROSS,
    ],
)
def test_a_missing_key_is_refused(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    problems = problems_of(root, ready)
    assert any(p.path == path or path.startswith(p.path + ".") for p in problems), [
        (p.path, p.code) for p in problems
    ]


@pytest.mark.parametrize("path", [CAP_SPLIT, CAP_FOLDER])
def test_a_non_default_cap_loads_and_reaches_the_selection_settings(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    set_path(ready, path, 7)
    got = KeywordJudgingSettings.from_values(thaw(load_data(root, ready).values))
    assert (got.max_images_per_split if path == CAP_SPLIT else got.max_images_per_folder) == 7


@pytest.mark.parametrize("path", [CAP_SPLIT, CAP_FOLDER])
@pytest.mark.parametrize("value", [0, -3, 1.5, "all", True])
def test_a_bad_cap_is_refused_by_the_profile(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    assert has_problem(problems_of(root, ready), path)


def test_a_non_default_cross_rule_reaches_the_fit_settings_and_a_bad_one_is_refused(
    root: Path, ready: dict[str, Any]
) -> None:
    def rule() -> str | None:
        return CalSettings.from_values(
            thaw(load_data(root, ready).values), router=True, vlm=False
        ).keyword_cross_rows

    assert rule() == "keep"
    set_path(ready, CROSS, "drop")
    assert rule() == "drop"
    set_path(ready, CROSS, "sometimes")
    assert has_problem(problems_of(root, ready), CROSS)


def test_each_key_is_read_by_its_owner_stages_only(root: Path, ready: dict[str, Any]) -> None:
    stages = ("KJ", "SJ", "RV", "G", "FIT", "S8")
    base = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    for path, value, owners in (
        (PROMPT, "keyword_visibility_v0", {"KJ"}),
        (MIN, 1, {"KJ"}),
        (CAP_SPLIT, 5, {"G", "FIT"}),
        (CAP_FOLDER, 5, {"G", "FIT"}),
        (CROSS, "drop", {"FIT"}),
    ):
        changed_ready = copy.deepcopy(ready)
        set_path(changed_ready, path, value)
        changed = {s: load_data(root, changed_ready).stage_hash_input(s) for s in stages}
        assert {s for s in stages if changed[s] != base[s]} == owners, path


def test_the_providers_are_read_by_the_keyword_judge_too(root: Path, ready: dict[str, Any]) -> None:
    stages = ("KJ", "SJ", "RV", "G")
    base = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    set_path(ready, "review.agents.providers.claude_example.timeout_s", 77)
    changed = {s: load_data(root, ready).stage_hash_input(s) for s in stages}
    assert {s for s in stages if changed[s] != base[s]} == {"KJ", "SJ", "RV"}
