"""The strict YAML reader: duplicate keys, forbidden constructs, exact text for look-alike scalars, merge laws."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.profile import ProfileError, load_profile
from curation.profile.load import merge_nodes
from curation.profile.yamlio import (
    MapNode,
    Scalar,
    YamlProblem,
    is_int_text,
    parse_yaml,
    plain_value,
    to_plain,
)
from profile_helpers import EXAMPLE, deep_merge

# test-only: scalars that YAML 1.1 (PyYAML's default resolver) turns into numbers, booleans or null.
LOOK_ALIKES = (
    "010",
    "0o10",
    "0x1F",
    "1_000",
    "1:30",
    "1e3",
    ".inf",
    "-.inf",
    ".nan",
    "+1",
    "00",
    "1.",
    ".5",
    "yes",
    "no",
    "on",
    "off",
    "y",
    "n",
    "Yes",
    "NO",
    "True",
    "FALSE",
    "null",
    "Null",
    "~",
    "=",
    "<<",
    "2026-11-11",
    "٣",
    "１２",
)

SAFE_CHARS = st.characters(
    blacklist_categories=("Cs", "Cc", "Zl", "Zp"), blacklist_characters="﻿\x85"
)  # characters a JSON string literal can carry unescaped without becoming a YAML line break


def quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


@pytest.mark.parametrize("text", LOOK_ALIKES)
def test_plain_look_alike_scalar_is_kept_as_exact_text_unless_the_strict_grammar_types_it(text: str) -> None:
    node = parse_yaml(f"key: {text}\n", "f.yaml")
    assert isinstance(node, MapNode)
    scalar = node.entries["key"].value
    assert isinstance(scalar, Scalar) and scalar.text == text and scalar.plain
    typed = plain_value(text)
    if text in ("null", "~"):
        assert typed is None
    elif text in ("+1", "1e3", ".5") or text == "1.":
        pass  # covered by the grammar tests below
    else:
        assert isinstance(typed, str) and typed == text


@pytest.mark.parametrize("text", LOOK_ALIKES)
def test_quoted_look_alike_scalar_is_always_text(text: str) -> None:
    node = parse_yaml(f"key: {quoted(text)}\n", "f.yaml")
    assert isinstance(node, MapNode)
    assert to_plain(node) == {"key": text}


@given(st.text(alphabet=SAFE_CHARS, max_size=40))
def test_property_a_quoted_scalar_round_trips_verbatim(text: str) -> None:
    node = parse_yaml(f"key: {quoted(text)}\nlist: [{quoted(text)}]\n", "f.yaml")
    assert to_plain(node) == {"key": text, "list": [text]}


@given(st.integers(min_value=-(10**18), max_value=10**18))
def test_property_integers_in_the_grammar_are_typed_and_others_stay_text(n: int) -> None:
    assert plain_value(str(n)) == n
    padded = "0" + str(abs(n))  # a leading zero is never an integer here (no octal reading)
    if not padded.startswith("00") and abs(n) > 0:
        assert plain_value(padded) == padded


@given(st.floats(allow_nan=False, allow_infinity=False, width=64))
def test_property_finite_floats_round_trip_through_their_text(value: float) -> None:
    typed = plain_value(repr(value))
    assert typed == value and isinstance(typed, (int, float))


@given(st.text(alphabet=st.sampled_from("0123456789+-._eExXoObB:abcyYnN~ "), max_size=8))
def test_property_a_plain_scalar_is_never_typed_outside_the_documented_grammar(text: str) -> None:
    typed = plain_value(text)
    if isinstance(typed, bool):
        assert text in ("true", "false")
    elif typed is None:
        assert text in ("", "~", "null")
    elif isinstance(typed, int):
        assert is_int_text(text) and int(text) == typed
    elif isinstance(typed, float):
        assert text and text[0] in "+-0123456789"
        assert "x" not in text.lower() and "_" not in text and ":" not in text
    else:
        assert typed == text


def test_duplicate_key_is_refused_with_both_lines() -> None:
    with pytest.raises(YamlProblem) as info:
        parse_yaml("a: 1\nb:\n  c: 2\n  c: 3\n", "f.yaml")
    assert "duplicate key 'c'" in info.value.message and "line 3" in info.value.message
    assert (info.value.mark.file, info.value.mark.line) == ("f.yaml", 4)


def test_duplicate_top_level_key_is_refused_even_when_values_are_equal() -> None:
    with pytest.raises(YamlProblem, match="duplicate key 'a'"):
        parse_yaml("a: 1\na: 1\n", "f.yaml")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("a: &x 1\nb: 2\n", "anchors"),
        ("a: &x 1\nb: *x\n", "anchors|aliases"),
        ("a: !!str 1\n", "explicit tag"),
        ("a: !!python/object/apply:os.system [x]\n", "explicit tag"),
        ("a: 1\n---\nb: 2\n", "several YAML documents"),
        ("? [a, b]\n: 1\n", "key must be a scalar"),
        ("", "empty"),
        ("a: [1, 2\n", "invalid YAML"),
        ("a: 1\n\tb: 2\n", "invalid YAML"),
    ],
)
def test_constructs_outside_the_supported_subset_are_refused(source: str, message: str) -> None:
    with pytest.raises(YamlProblem, match=message):
        parse_yaml(source, "f.yaml")


def test_every_node_carries_its_line(root: Path) -> None:
    node = parse_yaml("a: 1\nb:\n  - x\n  - y: 2\n", "f.yaml")
    assert isinstance(node, MapNode)
    assert node.entries["a"].key_mark.line == 1
    assert node.entries["b"].value.mark.line == 3


def test_loader_reports_duplicate_key_with_file_and_line(root: Path) -> None:
    text = (
        (root / EXAMPLE)
        .read_text(encoding="utf-8")
        .replace("status: template", "status: template\nstatus: ready", 1)
    )
    (root / "dup.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ProfileError) as info:
        load_profile("dup.yaml", project_root=root)
    problem = info.value.problems[0]
    assert problem.code == "yaml" and problem.mark is not None
    assert (problem.mark.file, "duplicate key 'status'" in problem.message) == ("dup.yaml", True)


def test_loader_refuses_a_top_level_list_and_an_empty_file(root: Path) -> None:
    (root / "list.yaml").write_text("- a\n- b\n", encoding="utf-8")
    (root / "empty.yaml").write_text("", encoding="utf-8")
    for name in ("list.yaml", "empty.yaml"):
        with pytest.raises(ProfileError) as info:
            load_profile(name, project_root=root)
        assert info.value.problems[0].code == "yaml"


def test_keyword_look_alikes_survive_a_full_profile_load(root: Path, ready: dict[str, Any]) -> None:
    """A keyword separator, tag separator or source id that reads as a bool or number stays exact text."""
    from profile_helpers import load_data

    ready["input"]["folder_mode"]["keyword_separator"] = "010"
    ready["input"]["sources"][0]["id"] = "off"
    ready["export"]["tag_separator"] = "no"
    config = load_data(root, ready)
    assert config["input"]["folder_mode"]["keyword_separator"] == "010"
    assert config["input"]["sources"][0]["id"] == "off"
    assert config["export"]["tag_separator"] == "no"


def test_plain_unquoted_octal_look_alike_in_a_text_key_is_exact_text(root: Path) -> None:
    text = (root / EXAMPLE).read_text(encoding="utf-8")
    assert 'keyword_separator: "|"' in text or "keyword_separator:" in text
    patched = text.replace("status: template", "status: template", 1)
    lines = [ln for ln in patched.splitlines() if "keyword_separator" not in ln]
    # the separator is typed as plain 010 (PyYAML's safe_load would give the integer 8)
    insert = next(i for i, ln in enumerate(lines) if ln.strip().startswith("folder_mode:"))
    lines.insert(insert + 1, "    keyword_separator: 010")
    (root / "oct.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    problems = []
    try:
        config = load_profile("oct.yaml", project_root=root)
    except ProfileError as exc:
        problems = list(exc.problems)
    else:
        assert config["input"]["folder_mode"]["keyword_separator"] == "010"
    assert not any(p.path == "input.folder_mode.keyword_separator" for p in problems), problems


# --- merge laws -------------------------------------------------------------------------------------------

LEAF = st.one_of(st.integers(-5, 5), st.text(alphabet="abc01 ", max_size=3), st.booleans())
TREE = st.recursive(
    LEAF,
    lambda inner: st.one_of(
        st.lists(inner, max_size=3),
        st.dictionaries(st.text(alphabet="abc", min_size=1, max_size=2), inner, max_size=3),
    ),
    max_leaves=8,
)
DOC = st.dictionaries(st.text(alphabet="abc", min_size=1, max_size=2), TREE, max_size=3)


def _node(data: dict[str, Any]) -> MapNode:
    node = parse_yaml(json.dumps(data), "m.yaml")  # JSON is YAML flow syntax
    assert isinstance(node, MapNode)
    return node


@given(DOC, DOC)
def test_property_loader_merge_equals_the_documented_rule(a: dict[str, Any], b: dict[str, Any]) -> None:
    merged = merge_nodes(_node(a), _node(b))
    assert to_plain(merged) == deep_merge(a, b)


@given(DOC, DOC, DOC)
def test_property_merge_is_associative(a: dict[str, Any], b: dict[str, Any], c: dict[str, Any]) -> None:
    left = merge_nodes(merge_nodes(_node(a), _node(b)), _node(c))
    right = merge_nodes(_node(a), merge_nodes(_node(b), _node(c)))
    assert to_plain(left) == to_plain(right)


def test_a_child_list_replaces_the_parent_list_whole(root: Path, ready: dict[str, Any]) -> None:
    (root / "child.yaml").write_text(
        "schema_version: 1\nextends: configs/curation.example.yaml\nembedding:\n  concept_queries: [name]\n",
        encoding="utf-8",
    )
    config = load_profile("child.yaml", project_root=root)
    assert config["embedding"]["concept_queries"] == ("name",)
    assert config["embedding"]["main_model"]["candidates"][0] == "siglip2-so400m"  # maps merge by key
