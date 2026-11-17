"""T-ROOTOVERLAP (decision 284): S0 and S3 refuse the same source roots as the profile rule, by one function."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.concepts.discover import SourceInput
from curation.concepts.errors import ConceptsInputError
from curation.concepts.run import prepare_source
from curation.decode.run import run_decode_pass
from curation.decode.settings import DecodeConfigError, check_source_roots
from curation.profile.paths import source_root_conflicts
from stage_helpers import open_store, png, profile_values, settings_of, write_tree

ROOT = Path(".")

PAIRS = [
    ("in/a", "in/a", True),
    ("in/a", "in/a/b", True),
    ("in/a/b", "in/a", True),
    ("in/a", "in/ab", False),
    ("in/ab", "in/a", False),
    ("s3://bucket/a/b", "s3://bucket/a/bc", False),
    ("s3://bucket/a/b", "s3://bucket/a", True),
    ("s3://one/a", "s3://two/a", False),
]


@pytest.mark.parametrize(("first", "second", "overlaps"), PAIRS)
def test_check_source_roots_agrees_with_the_shared_function(
    tmp_path: Path, first: str, second: str, overlaps: bool
) -> None:
    pairs = [("one", first), ("two", second)]
    assert (source_root_conflicts(tmp_path, pairs) != []) is overlaps
    if overlaps:
        with pytest.raises(
            DecodeConfigError, match="input.sources\\[two\\].root .*overlaps input.sources\\[one\\]"
        ):
            check_source_roots(tmp_path, pairs)
    else:
        check_source_roots(tmp_path, pairs)


def _two(first: str, second: str) -> dict[str, Any]:
    values = profile_values(ROOT, Path(first), concept_csv=None)
    one = values["input"]["sources"][0]
    values["input"]["sources"] = [one, {**one, "id": "other", "root": second}]
    return values


def test_the_decode_pass_refuses_overlapping_sources_before_any_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    write_tree(tmp_path / "in", {"A/x.png": png(1)})
    store = open_store(tmp_path)
    try:
        with pytest.raises(DecodeConfigError, match="overlaps input.sources\\[main\\].root \\(in\\)"):
            run_decode_pass(store, settings_of(_two("in", "in/A")), pool=cast(Any, SimpleNamespace()))
    finally:
        store.close()


def test_a_non_default_pair_of_disjoint_roots_passes_the_check(tmp_path: Path) -> None:
    check_source_roots(tmp_path, [("one", "crawl/a"), ("two", "crawl/ab"), ("three", "elsewhere")])


def test_a_link_made_after_loading_is_seen_by_the_runtime_check(tmp_path: Path) -> None:
    (tmp_path / "in" / "first").mkdir(parents=True)
    link = tmp_path / "view"
    try:
        link.symlink_to(tmp_path / "in" / "first", target_is_directory=True)
    except (OSError, NotImplementedError):
        # a junction where the platform refuses symlinks (the platform check lets mypy skip `_winapi` on Linux)
        if sys.platform == "win32":
            import _winapi

            try:
                _winapi.CreateJunction(str(tmp_path / "in" / "first"), str(link))
            except OSError:
                pytest.skip("this platform allows neither a symlink nor a junction")
        else:
            pytest.skip("this platform does not allow a symlink here")
    with pytest.raises(DecodeConfigError, match="overlaps"):
        check_source_roots(tmp_path, [("one", "in/first"), ("two", "view")])


@pytest.mark.parametrize("current_first", [True, False])
def test_s3_names_the_overlapping_sources_in_profile_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current_first: bool
) -> None:
    """The later source in the profile is the one whose root is named first, as in S0 (T-ROOTOVERLAP P3)."""
    monkeypatch.chdir(tmp_path)
    store = open_store(tmp_path)
    try:
        main = SimpleNamespace(id="main", root="in", info_root=None)
        other = SimpleNamespace(id="other", root="in/x", info_root=None)
        listed = (main, other) if current_first else (other, main)
        crowded = SimpleNamespace(rules=SimpleNamespace(sources=listed))
        source = SourceInput("main", "in", "folder", "auto")
        later, earlier = ("other", "main") if current_first else ("main", "other")
        with pytest.raises(
            ConceptsInputError,
            match=f"input.sources\\[{later}\\].root .*overlaps input.sources\\[{earlier}\\]",
        ):
            prepare_source(store, cast(Any, crowded), source)
    finally:
        store.close()


def test_s3_refuses_overlap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`prepare_source` checks the roots first: it reads only `settings.rules.sources` before the refusal."""
    monkeypatch.chdir(tmp_path)
    store = open_store(tmp_path)
    try:
        other = SimpleNamespace(id="other", root="in/x", info_root=None)
        crowded = SimpleNamespace(rules=SimpleNamespace(sources=(other,)))
        source = SourceInput("main", "in", "folder", "auto")
        with pytest.raises(ConceptsInputError, match="overlaps input.sources"):
            prepare_source(store, cast(Any, crowded), source)
    finally:
        store.close()
