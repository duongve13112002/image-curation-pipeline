"""`runtime.adopt_stale_config` (T-ADOPTSTALE, decision 265): the pure validator (examples and Hypothesis properties), the
profile schema and cross-field rule, the example value, a non-default override reaching the three stage settings, and
the refusals (unknown stage, global stage, duplicate, non-list, non-text item), each naming the key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.profile import thaw
from curation.profile.adopt import ADOPTABLE_STAGES, KEY, adopt_problems, parse_adopt_list
from curation.profile.rules import RULE_INDEX
from profile_helpers import (
    EXAMPLE,
    del_path,
    get_path,
    has_problem,
    load_data,
    problems_of,
    read_yaml,
    set_path,
    text_of,
)

PATH = "runtime.adopt_stale_config"
GLOBAL_STAGES = (
    "concept_text",
    "concept_stats",
    "concepts",
    "flags",
    "dedup_pairs",
    "router",
    "decisions",
    "export",
)


# ---- the pure validator -----------------------------------------------------------------------------------------
def test_the_registry_is_the_three_per_shard_stages_and_the_key_name_is_the_profile_path() -> None:
    assert ADOPTABLE_STAGES == ("decode", "gpu_pass", "concept_scores") and KEY == PATH


@pytest.mark.parametrize(
    "value", [[], ["decode"], ["gpu_pass"], ["concept_scores"], ["decode", "gpu_pass", "concept_scores"], ()]
)
def test_a_valid_list_has_no_problem(value: Any) -> None:
    assert adopt_problems(value) == []


@pytest.mark.parametrize("name", [*GLOBAL_STAGES, "S0", "Decode", "", "unknown"])
def test_an_unknown_or_global_stage_is_refused_with_its_index_and_the_allowed_list(name: str) -> None:
    problems = adopt_problems(["decode", name])
    assert [i for i, _ in problems] == [1]
    assert all(stage in problems[0][1] for stage in ADOPTABLE_STAGES)


def test_a_duplicate_is_refused_naming_the_first_index() -> None:
    assert adopt_problems(["decode", "gpu_pass", "decode"]) == [(2, "repeats the item at index 0")]


@pytest.mark.parametrize("value", ["decode", b"decode", 3, None, {"decode": 1}, 1.5, True])
def test_a_non_list_is_refused(value: Any) -> None:
    assert [i for i, _ in adopt_problems(value)] == [None]


@pytest.mark.parametrize("item", [1, None, 2.5, ["decode"], b"decode", True])
def test_a_non_text_item_is_refused(item: Any) -> None:
    problems = adopt_problems(["decode", item])
    assert problems == [(1, "must be a stage name (text)")]


items = st.one_of(
    st.sampled_from(ADOPTABLE_STAGES),
    st.sampled_from(GLOBAL_STAGES),
    st.text(max_size=12),
    st.integers(),
    st.none(),
    st.booleans(),
)


@given(st.lists(items, max_size=8))
def test_property_a_list_is_valid_exactly_when_it_holds_distinct_adoptable_names(value: list[Any]) -> None:
    ok = all(isinstance(x, str) and x in ADOPTABLE_STAGES for x in value) and len(set(value)) == len(value)
    problems = adopt_problems(value)
    assert (problems == []) == ok
    assert all(i is not None and 0 <= i < len(value) for i, _ in problems)  # one item at fault each, in range
    if ok:
        assert parse_adopt_list({"adopt_stale_config": value}) == tuple(value)
    else:
        with pytest.raises(ValueError, match=r"adopt_stale_config"):
            parse_adopt_list({"adopt_stale_config": value})


@given(
    st.one_of(
        st.text(), st.integers(), st.none(), st.dictionaries(st.text(max_size=3), st.integers(), max_size=2)
    )
)
def test_property_a_non_sequence_never_crashes_and_is_one_problem(value: Any) -> None:
    problems = adopt_problems(value)
    assert len(problems) == 1 and problems[0][0] is None


@given(st.dictionaries(st.text(max_size=8), st.integers(), max_size=3))
def test_property_an_absent_key_is_the_empty_tuple(runtime: dict[str, int]) -> None:
    runtime.pop("adopt_stale_config", None)
    assert parse_adopt_list(runtime) == ()
    assert parse_adopt_list(None) == ()


# ---- the profile -------------------------------------------------------------------------------------------------
def test_the_example_profile_lists_nothing_and_the_rule_is_in_the_rule_index(root: Path) -> None:
    assert get_path(read_yaml(root, EXAMPLE), PATH) == []
    assert "adopt_stale_config_stages" in {rid for rid, _ in RULE_INDEX}


def test_a_listed_stage_loads_and_reaches_every_stage_settings(root: Path, ready: dict[str, Any]) -> None:
    from curation.decode import DecodeSettings

    set_path(ready, PATH, ["decode", "gpu_pass"])
    cfg = load_data(root, ready)
    assert tuple(cfg.get(PATH)) == ("decode", "gpu_pass")
    values = thaw(cfg.values)
    assert DecodeSettings.from_values(values).adopt_stale_config == ("decode", "gpu_pass")
    # the S2 and S3 settings read the same `runtime` block through `parse_adopt_list` (their own tests build full values)
    assert parse_adopt_list(values["runtime"]) == ("decode", "gpu_pass")


def test_an_absent_key_is_accepted_and_means_nothing_is_kept(root: Path, ready: dict[str, Any]) -> None:
    del_path(ready, PATH)
    assert problems_of(root, ready) == []


@pytest.mark.parametrize(
    ("value", "path", "text"),
    [
        (["flags"], f"{PATH}[0]", "cannot have shards kept"),
        (["decode", "concept_stats"], f"{PATH}[1]", "cannot have shards kept"),
        (["decode", "decode"], f"{PATH}[1]", "repeats the item at index 0"),
        ("decode", PATH, ""),
        ([1], f"{PATH}[0]", ""),
        ({"decode": True}, PATH, ""),
    ],
)
def test_a_bad_value_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], value: Any, path: str, text: str
) -> None:
    set_path(ready, PATH, value)
    problems = problems_of(root, ready)
    assert has_problem(problems, path), text_of(problems)
    if text:
        assert text in text_of(problems)
