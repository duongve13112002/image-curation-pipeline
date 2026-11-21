"""T-ROOTOVERLAP (decision 284): two `input.sources[]` whose roots overlap are refused, at profile validation and,
through the same function, at S0 and S3 (the runtime tests are `tests/concepts/test_source_roots_runtime.py`)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.profile import paths as P
from profile_helpers import get_path, has_problem, problems_of, set_path

KEY = "input.sources[1].root"


def _sources(ready: dict[str, Any], first: str, second: str, *, second_mode: str = "folder") -> None:
    """The profile's source plus a second one, with the given roots and no info trees."""
    one = get_path(ready, "input.sources")[0]
    one.update(root=first, info_root=None)
    two = {**one, "id": "second", "root": second, "info_root": None, "mode": second_mode}
    set_path(ready, "input.sources", [one, two])


def _refused(root: Path, ready: dict[str, Any]) -> list[Any]:
    return [p for p in problems_of(root, ready) if p.path == KEY and p.code == "cross"]


def _link(target: Path, link: Path) -> None:
    """A symlink, or a junction where the platform refuses symlinks; skip when neither is possible."""
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        if sys.platform == "win32":
            import _winapi

            try:
                _winapi.CreateJunction(str(target), str(link))
                return
            except OSError:
                pass
        pytest.skip("this platform allows neither a symlink nor a junction")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("in/a", "in/a"),  # equal
        ("in/a", "in/a/"),  # equal, trailing separator
        ("in/a", "in/a/deeper"),  # the second inside the first
        ("in/a/deeper", "in/a"),  # the first inside the second
        ("in", "in/a/b/c"),
    ],
)
def test_equal_and_nested_roots_are_refused_with_both_ids_and_both_roots(
    root: Path, ready: dict[str, Any], first: str, second: str
) -> None:
    _sources(ready, first, second)
    (problem,) = _refused(root, ready)
    sid = get_path(ready, "input.sources")[0]["id"]
    assert f"input.sources[second].root ({second})" in problem.message
    assert f"input.sources[{sid}].root ({first})" in problem.message  # both roots as configured


def test_a_free_style_source_is_covered_like_a_folder_source(root: Path, ready: dict[str, Any]) -> None:
    _sources(ready, "in/a", "in/a/b", second_mode="free_style")
    assert len(_refused(root, ready)) == 1
    one = get_path(ready, "input.sources")[0]
    one["mode"] = "free_style"  # both free-style: the same refusal
    assert len(_refused(root, ready)) == 1


def test_siblings_with_a_shared_name_prefix_are_accepted(root: Path, ready: dict[str, Any]) -> None:
    _sources(ready, "crawl/a", "crawl/ab")
    assert problems_of(root, ready) == []
    _sources(ready, "crawl/ab", "crawl/a")
    assert problems_of(root, ready) == []
    _sources(ready, "in/first", "in/second")  # the layout the other profile tests use
    assert problems_of(root, ready) == []


def test_an_absolute_and_a_relative_spelling_of_one_place_overlap(root: Path, ready: dict[str, Any]) -> None:
    _sources(ready, "in/a", str(root / "in" / "a"))
    assert len(_refused(root, ready)) == 1
    _sources(ready, str(root / "in" / "a"), str(root / "in" / "ab"))
    assert problems_of(root, ready) == []


def test_a_link_into_another_sources_root_is_refused(root: Path, ready: dict[str, Any]) -> None:
    _sources(ready, "in/first", "elsewhere/view")
    _link(
        root / "in" / "first" / "inner", root / "elsewhere" / "view"
    )  # spelled apart, resolves inside the first
    assert len(_refused(root, ready)) == 1
    _sources(ready, "in/first", "in/second")
    assert problems_of(root, ready) == []


def test_a_case_only_difference_follows_the_operating_system(root: Path, ready: dict[str, Any]) -> None:
    """Windows folds case (refused); Linux keeps it (two different folders), so the rule follows what the OS resolves."""
    _sources(ready, "in/Crawl", "in/crawl")
    folds = os.path.normcase("A") == os.path.normcase("a")
    assert (len(_refused(root, ready)) == 1) is folds
    if sys.platform == "win32":
        assert folds  # the Windows finish check: case-only differences are refused


def test_the_same_rule_name_is_listed_once_and_each_extra_overlap_has_its_own_problem(
    root: Path, ready: dict[str, Any]
) -> None:
    _sources(ready, "in/a", "in/a/b")
    third = {**get_path(ready, "input.sources")[0], "id": "third", "root": "in/a/c"}
    get_path(ready, "input.sources").append(third)
    paths = [p.path for p in problems_of(root, ready) if p.code == "cross" and p.path.endswith(".root")]
    assert paths.count("input.sources[1].root") == 1  # (a, b) once
    assert paths.count("input.sources[2].root") == 1  # (a, c) once; (b, c) are siblings


def test_object_store_roots_compare_by_scheme_bucket_and_whole_segments(
    root: Path, ready: dict[str, Any]
) -> None:
    for first, second, overlaps in [
        ("s3://bucket/a/b", "s3://bucket/a/bc", False),  # a shared name prefix is not a path prefix
        ("s3://bucket/a/bc", "s3://bucket/a/b", False),
        ("s3://bucket/a/b", "s3://bucket/a/b", True),
        ("s3://bucket/a", "s3://bucket/a/b/c", True),
        ("s3://bucket/a/b/c", "s3://bucket/a", True),
        ("s3://bucket", "s3://bucket/a", True),
        ("s3://one/a", "s3://two/a", False),  # another bucket
        ("s3://bucket/a", "gs://bucket/a", False),  # another scheme
    ]:
        assert (P.source_root_conflicts(root, [("one", first), ("two", second)]) != []) is overlaps, (
            first,
            second,
        )
    # A path never overlaps a URI.
    assert P.source_root_conflicts(root, [("one", "in/a"), ("two", "s3://bucket/in/a")]) == []
    set_path(ready, "storage.backend", "object")  # a URI root needs an object backend
    set_path(ready, "storage.data_root", "s3://bucket/work")
    _sources(ready, "s3://bucket/a/b", "s3://bucket/a/bc")
    assert problems_of(root, ready) == []
    _sources(ready, "s3://bucket/a/b", "s3://bucket/a/b/c")
    assert len(_refused(root, ready)) == 1


def test_values_that_are_not_text_are_skipped_not_crashed_on(root: Path) -> None:
    assert P.source_root_conflicts(root, [("a", None), (None, "in"), ("b", ""), ("c", 3), ("d", "in")]) == []
    assert P.source_root_conflicts(root, []) == []
    assert P.source_root_conflicts(root, [("a", "in")]) == []


def test_the_rule_is_in_the_index_and_reports_a_cross_problem(root: Path, ready: dict[str, Any]) -> None:
    from curation.profile.rules import RULE_INDEX

    assert "source_roots_disjoint" in dict(RULE_INDEX)
    _sources(ready, "in/a", "in/a/b")
    assert has_problem(problems_of(root, ready), KEY, "cross")


# ---- properties: the relation is symmetric, never fires on an unrelated sibling, always fires on a descendant


NAME = st.text(alphabet="abcdefgh01", min_size=1, max_size=4)
PARTS = st.lists(NAME, min_size=1, max_size=4)


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("roots")


def _text(parts: list[str], *, uri: bool) -> str:
    return ("s3://" if uri else "") + "/".join(parts)


@given(a=PARTS, b=PARTS, uri=st.booleans())
def test_property_the_relation_is_symmetric(base: Path, a: list[str], b: list[str], uri: bool) -> None:
    ta, tb = _text(a, uri=uri), _text(b, uri=uri)
    forward = P.source_root_conflicts(base, [("x", ta), ("y", tb)]) != []
    backward = P.source_root_conflicts(base, [("y", tb), ("x", ta)]) != []
    assert forward == backward == P.locations_overlap(base, ta, tb)


@given(parent=PARTS, one=NAME, two=NAME, uri=st.booleans())
def test_property_an_unrelated_sibling_never_conflicts(
    base: Path, parent: list[str], one: str, two: str, uri: bool
) -> None:
    if one == two:
        return
    a, b = _text([*parent, one], uri=uri), _text([*parent, two], uri=uri)
    assert (
        P.source_root_conflicts(base, [("x", a), ("y", b)]) == []
    )  # also when one name is a prefix of the other


@given(a=PARTS, extra=PARTS, uri=st.booleans())
def test_property_a_path_always_conflicts_with_its_own_descendant(
    base: Path, a: list[str], extra: list[str], uri: bool
) -> None:
    parent, child = _text(a, uri=uri), _text([*a, *extra], uri=uri)
    assert len(P.source_root_conflicts(base, [("x", parent), ("y", child)])) == 1
    assert len(P.source_root_conflicts(base, [("y", child), ("x", parent)])) == 1
    assert len(P.source_root_conflicts(base, [("x", parent), ("y", parent)])) == 1  # equal


# ---- T-P3SRC P3-01: a source root never overlaps storage.data_root (the output would be listed as input) ----------------------

SD_KEY = "input.sources[0].root"


def _data_refused(root: Path, ready: dict[str, Any]) -> list[Any]:
    return [
        p
        for p in problems_of(root, ready)
        if p.path == SD_KEY and p.code == "cross" and "storage.data_root" in p.message
    ]


@pytest.mark.parametrize(
    ("source", "data"),
    [
        ("data", "data"),  # the same place
        ("data/", "data"),  # trailing separator
        ("data/out", "data"),  # the data root around the source
        ("data", "data/work"),  # the source around the data root: its listing would walk the output
        ("data/work/images", "data/work"),
        (".", "data"),  # the project root as a source holds the data root
    ],
)
def test_a_source_root_overlapping_the_data_root_is_refused_naming_both(
    root: Path, ready: dict[str, Any], source: str, data: str
) -> None:
    set_path(ready, "input.sources[0].root", source)
    set_path(ready, "input.sources[0].info_root", None)
    set_path(ready, "storage.data_root", data)
    (problem,) = _data_refused(root, ready)
    assert f"({source})" in problem.message and f"storage.data_root ({data})" in problem.message


def test_sources_beside_the_data_root_are_accepted(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "input.sources[0].info_root", None)
    for source, data in [
        ("in/a", "data"),
        ("data-in", "data"),
        ("data", "data-out"),
        ("data/in", "data/work"),
    ]:
        set_path(ready, "input.sources[0].root", source)
        set_path(ready, "storage.data_root", data)
        assert _data_refused(root, ready) == [], (source, data)


def test_a_link_to_the_data_root_as_a_source_root_is_refused(root: Path, ready: dict[str, Any]) -> None:
    _link(root / "data" / "work", root / "in" / "alias")
    set_path(ready, "input.sources[0].info_root", None)
    set_path(ready, "input.sources[0].root", "in/alias")
    set_path(ready, "storage.data_root", "data/work")
    assert len(_data_refused(root, ready)) == 1


def test_object_store_source_and_data_roots_compare_by_scheme_bucket_and_whole_segments(root: Path) -> None:
    for source, data, overlaps in [
        ("s3://bucket/in", "s3://bucket/in", True),
        ("s3://bucket", "s3://bucket/work", True),  # the source around the data root
        ("s3://bucket/work/images", "s3://bucket/work", True),
        ("s3://bucket/work", "s3://bucket/workshop", False),  # a name prefix is not a path prefix
        ("s3://one/work", "s3://two/work", False),
        ("s3://bucket/work", "gs://bucket/work", False),
        ("in/a", "s3://bucket/in/a", False),  # a path never overlaps a URI
    ]:
        assert (P.source_data_root_conflicts(root, [("one", source)], data) != []) is overlaps, (source, data)


def test_data_root_conflicts_skip_values_that_are_not_text(root: Path) -> None:
    assert P.source_data_root_conflicts(root, [("a", "data")], None) == []
    assert P.source_data_root_conflicts(root, [("a", "data")], "") == []
    assert (
        P.source_data_root_conflicts(root, [(None, "data"), ("b", ""), ("c", 3), ("d", None)], "data") == []
    )


def test_the_data_root_rule_is_in_the_index() -> None:
    from curation.profile.rules import RULE_INDEX

    assert "source_root_data_root_disjoint" in dict(RULE_INDEX)
