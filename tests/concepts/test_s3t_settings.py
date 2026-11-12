"""Settings of the concept tree: every value reaches the settings object (override rows), and every invalid value is
refused with its dotted key (refusal rows); the role the tree calls is checked against what the tree implements."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from curation.concepts import ConceptsConfigError
from curation.concepts.tree import TreeInputs, TreeSettings
from curation.concepts.tree.settings import check_role
from s3t_helpers import tree_settings, tree_values
from vlm_helpers import make_settings, new_root


def _role(root: Path) -> Any:
    return make_settings(new_root(root), roles=("relation_labeler",)).roles["relation_labeler"]


# (dotted path below `tree`, a value other than the test default, attribute path on the settings object)
OVERRIDES = [
    ("neighbors", 7, "neighbors"),
    ("relations", ["parent", "child", "same"], "relations"),
    ("role", "other_role", "role"),
    ("agent_review", False, "agent_review"),
    ("search.exact_below_concepts", 0, "search.exact_below_concepts"),
    ("search.block_rows", 11, "search.block_rows"),
    ("search.index.factory", "IVF8,Flat", "search.index_factory"),
    ("search.index.nprobe", 5, "search.nprobe"),
    ("search.index.train_rows", 77, "search.train_rows"),
    ("pair_block", 9, "pair_block"),
    ("review_batch_pairs", 13, "review_batch_pairs"),
    ("rejected_reasks", 4, "rejected_reasks"),
    ("rejected_reasks", 0, "rejected_reasks"),  # zero is a valid choice: never ask a rejected pair again
]


@pytest.mark.parametrize(("path", "value", "attr"), OVERRIDES)
def test_a_non_default_value_reaches_the_settings(path: str, value: Any, attr: str) -> None:
    settings = tree_settings(**{path: value})
    got: Any = settings
    for part in attr.split("."):
        got = getattr(got, part)
    assert (list(got) if isinstance(got, tuple) else got) == value


SENTINEL_KEYS = [
    "neighbors",
    "search.exact_below_concepts",
    "search.block_rows",
    "search.index.factory",
    "search.index.nprobe",
    "search.index.train_rows",
    "pair_block",
    "review_batch_pairs",
    "rejected_reasks",
]


@pytest.mark.parametrize("path", SENTINEL_KEYS)
def test_a_sentinel_is_refused_naming_the_key(path: str) -> None:
    from curation.profile.sentinels import Sentinel

    values = tree_values()
    node = values["concepts"]["tree"]
    *head, last = path.split(".")
    for part in head:
        node = node[part]
    node[last] = Sentinel("design_required")
    with pytest.raises(ConceptsConfigError, match=f"concepts.tree.{path}"):
        TreeSettings.from_values(values)


REFUSALS: list[tuple[str, Any]] = [
    ("neighbors", 0),
    ("neighbors", True),
    ("neighbors", "3"),
    ("search.exact_below_concepts", -1),
    ("search.exact_below_concepts", 1.5),
    ("search.block_rows", 0),
    ("search.index.factory", ""),
    ("search.index.nprobe", 0),
    ("search.index.train_rows", 0),
    ("search.method", "annoy"),
    ("pair_block", 0),
    ("review_batch_pairs", 0),
    ("rejected_reasks", -1),
    ("rejected_reasks", True),
    ("rejected_reasks", "1"),
    ("agent_review", "yes"),
    ("role", ""),
]


@pytest.mark.parametrize(("path", "value"), REFUSALS)
def test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key(path: str, value: Any) -> None:
    with pytest.raises(ConceptsConfigError, match=f"concepts.tree.{path}"):
        tree_settings(**{path: value})


@pytest.mark.parametrize("path", [*SENTINEL_KEYS, "search.method", "agent_review", "role", "relations"])
def test_a_missing_key_is_refused_naming_it(path: str) -> None:
    values = tree_values()
    node = values["concepts"]["tree"]
    *head, last = path.split(".")
    for part in head:
        node = node[part]
    del node[last]
    with pytest.raises(ConceptsConfigError, match=f"concepts.tree.{path}"):
        TreeSettings.from_values(values)


def test_a_missing_block_is_refused() -> None:
    values = tree_values()
    del values["concepts"]["tree"]["search"]
    with pytest.raises(ConceptsConfigError, match="concepts.tree.search"):
        TreeSettings.from_values(values)


@pytest.mark.parametrize(
    "relations",
    [
        [],
        ["same", "same", "parent", "child"],
        ["friend", "parent", "child"],
        ["same", "parent"],
        ["child", "same"],
    ],
)
def test_the_allowed_relations_are_distinct_known_names_with_parent_and_child(relations: list[str]) -> None:
    with pytest.raises(ConceptsConfigError, match="concepts.tree.relations"):
        tree_settings(relations=relations)


def test_the_engine_switch_is_a_profile_value_at_the_boundary() -> None:
    s = tree_settings(**{"search.exact_below_concepts": 10})
    assert (
        not s.approximate(9) and s.approximate(10) and s.approximate(11)
    )  # exact below, approximate at or above
    assert tree_settings(**{"search.exact_below_concepts": 0}).approximate(1)  # 0: always approximate


def test_the_role_the_tree_implements_is_accepted(root: Path) -> None:
    check_role(_role(root))


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ({"prompt_id": "concept_relation_v1"}, "prompt_id"),
        ({"mode": "score_first_token"}, "mode"),
        ({"image": object()}, "image"),
    ],
)
def test_a_role_the_tree_cannot_use_is_refused(root: Path, change: dict[str, Any], named: str) -> None:
    role = dataclasses.replace(_role(root), **change)
    with pytest.raises(ConceptsConfigError, match=f"vlm.roles.relation_labeler: .*{named}"):
        check_role(role)


@pytest.mark.parametrize(
    ("output", "named"),
    [
        ({"format": "none"}, "output.format"),
        ({"schema_id": "teacher_label.v0"}, "output.schema_id"),
        ({"validate_response": False}, "output.validate_response"),
    ],
)
def test_the_output_of_the_role_must_be_the_validated_schema(
    root: Path, output: dict[str, Any], named: str
) -> None:
    role = _role(root)
    role = dataclasses.replace(role, output={**role.output, **output})
    with pytest.raises(ConceptsConfigError, match=named):
        check_role(role)


def test_a_role_named_by_the_tree_but_not_built_for_the_client_is_refused(root: Path) -> None:
    from c_helpers import s3_settings

    vlm = make_settings(new_root(root), roles=("relation_labeler",))
    with pytest.raises(ConceptsConfigError, match="concepts.tree.role: 'missing'"):
        TreeInputs.build(s3_settings(root), tree_settings(role="missing"), vlm)
