"""Concept discovery (R-011, R-013, decisions 79, 81, 83, 84) over an in-memory source view (a labelled double of
`ReadOnlyView`): the text file (BOM, CRLF, a description), the mapping CSV (by folder path, by a unique leaf name, with
the name column disabled), the folder-name fallback, root-level images, same-named folders, dropped pieces, and the
tag-separator refusal. Keywords of several scripts are compared verbatim; no word list or per-language rule is
involved, so the tests use Vietnamese, Japanese, Cyrillic and accented text as data."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from c_helpers import FOLDER_MODE, s3_values
from curation.concepts.discover import (
    Discovery,
    FolderRules,
    SourceInput,
    discover,
    parse_csv,
)
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.ground_truth.keywords import Compare, split_keywords


class View:
    """TEST DOUBLE of the read-only input view: `files` maps a key to its bytes."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def read(self, key: str) -> bytes:
        return self.files[key]

    def stat(self, key: str) -> Any:
        return object() if key in self.files else None


def _rules(**overrides: Any) -> FolderRules:
    values = s3_values(ROOT, **overrides)
    return FolderRules.from_values(values)


ROOT = Path(".")  # the working directory: a temporary one (`temp_cwd`), never the checkout (T-012e)
pytestmark = pytest.mark.usefixtures("temp_cwd")
SOURCE = SourceInput("main", "/data/photos", "folder", "auto")


def _discover(files: dict[str, bytes], folders: dict[str, int], **overrides: Any) -> Discovery:
    return discover(View(files), SOURCE, _rules(**overrides), folders)


def test_text_file_with_bom_crlf_description_empty_and_duplicate_pieces() -> None:
    files = {
        "cats/info.txt": "\ufeffCats | Kittens | | cats\r\nSmall domestic cats.\r\nSecond line.".encode()
    }
    (c,) = _discover(files, {"cats": 7}).concepts
    assert c.keywords == ("Cats", "Kittens")  # verbatim, the duplicate "cats" folds into the first
    assert c.keywords_source == "text_file"
    assert c.keyword_problems == ("text_file:empty_piece", "text_file:duplicate_piece:cats")
    assert c.description == "Small domestic cats.\r\nSecond line."
    assert c.n_files == 7


def test_multi_script_keywords_stay_verbatim_and_accents_distinguish() -> None:
    files = {
        "vi/info.txt": "Áo bà ba | Nón lá | Khăn rằn\nTrang phục".encode(),
        "ja/info.txt": "猫 | 子猫 | ねこ".encode(),
        "ru/info.txt": "Кошка | кошка | Ёжик | ежик".encode(),
    }
    got = {c.folder: c for c in _discover(files, {"vi": 1, "ja": 1, "ru": 1}).concepts}
    assert got["vi"].keywords == ("Áo bà ba", "Nón lá", "Khăn rằn")
    assert got["ja"].keywords == ("猫", "子猫", "ねこ")
    assert got["ru"].keywords == ("Кошка", "Ёжик", "ежик")  # case folds, the accent (Ё/е) still distinguishes
    assert got["ru"].keyword_problems == ("text_file:duplicate_piece:кошка",)


def test_a_folder_without_files_splits_its_formatted_name() -> None:
    (c,) = _discover({}, {"cats | dogs": 2}).concepts
    assert (c.keywords, c.keywords_source, c.description) == (("cats", "dogs"), "folder_name", "")


def test_csv_matches_by_folder_path_then_by_a_unique_leaf_name() -> None:
    csv_bytes = b"folder,name,description\nanimals/cats,Cats | Kittens,about cats\nrex,Rex,a dog\n"
    folders = {"animals/cats": 2, "pets/rex": 1, "pets/owl": 1}
    got = {c.folder: c for c in _discover({"mapping.csv": csv_bytes}, folders).concepts}
    assert got["animals/cats"].keywords == ("Cats", "Kittens")
    assert got["animals/cats"].keywords_source == "csv"
    assert got["animals/cats"].description == "about cats"
    assert got["pets/rex"].keywords == ("Rex",)  # the leaf "rex" is unique among the concept folders
    assert got["pets/owl"].keywords_source == "folder_name"


def test_a_leaf_name_shared_by_two_folders_is_not_a_csv_match() -> None:
    csv_bytes = b"folder,name,description\nowl,Owl,A bird\n"
    got = {c.folder: c for c in _discover({"mapping.csv": csv_bytes}, {"a/owl": 1, "b/owl": 1}).concepts}
    assert all(c.keywords_source == "folder_name" for c in got.values())
    assert all("csv:leaf_name_not_unique" in c.keyword_problems for c in got.values())


def test_two_folders_with_one_name_stay_two_concepts_and_the_report_lists_them() -> None:
    disc = _discover({}, {"a/owl": 1, "b/owl": 1, "c/Owl": 1})
    assert [c.folder for c in disc.concepts] == ["a/owl", "b/owl", "c/Owl"]
    report = disc.report(Compare("NFC", True))
    assert report["same_named_folders"] == [["a/owl", "b/owl", "c/Owl"]]
    (group,) = [g for g in report["keyword_groups"] if g["folded"] == "owl"]
    assert group["spellings"] == ["Owl", "owl"] and group["folders"] == 3


def test_text_file_wins_over_csv_and_the_precedence_is_configurable() -> None:
    files = {"cats/info.txt": b"From text", "mapping.csv": b"folder,name,description\ncats,From csv,d\n"}
    assert _discover(files, {"cats": 1}).concepts[0].keywords == ("From text",)
    swapped = _discover(
        files, {"cats": 1}, **{"input.folder_mode.precedence": ["csv", "text_file", "folder_name"]}
    )
    assert swapped.concepts[0].keywords == ("From csv",)
    assert swapped.concepts[0].keywords_source == "csv"


def test_an_unreadable_or_empty_text_file_falls_to_the_next_source_and_is_reported() -> None:
    files = {
        "bad/info.txt": b"\xff\xfe\x00bad",
        "empty/info.txt": b" | |\ndescription only",
        "mapping.csv": b"folder,name,description\nbad,Fallback bad,\nempty,Fallback empty,\n",
    }
    got = {c.folder: c for c in _discover(files, {"bad": 1, "empty": 1}).concepts}
    assert got["bad"].keywords == ("Fallback bad",)
    assert "text_file:unreadable:info.txt" in got["bad"].keyword_problems
    assert got["empty"].keywords == ("Fallback empty",)
    assert got["empty"].keyword_problems == ("text_file:empty_piece",) * 3 + (
        "text_file:no_keyword",
        "text_csv:conflict",
    )


def test_name_column_disabled_uses_the_csv_for_the_description_only() -> None:
    files = {"mapping.csv": b"folder,name,description\ncats,Ignored,Cats are small\n"}
    (c,) = _discover(
        files, {"cats": 1}, **{"input.folder_mode.concept_csv.name_column_enabled": False}
    ).concepts
    assert (c.keywords, c.keywords_source, c.description) == (("cats",), "folder_name", "Cats are small")


def test_root_level_images_are_free_style_and_never_a_concept() -> None:
    """Decision 307: the root folder's name never becomes a keyword; the count is reported, never dropped silently."""
    disc = _discover({}, {"": 2})
    assert disc.concepts == ()
    assert any(
        "2 image file(s) directly in the source root are free-style (decision 307)" in n for n in disc.notes
    )


def test_a_root_text_file_or_a_csv_row_for_the_root_gives_no_keyword() -> None:
    files = {
        "info.txt": b"Photos | Pictures",
        "mapping.csv": b"folder,name,description\n,Root by path,d\nphotos,Root by leaf,d\ncats,Cats,c\n",
    }
    disc = _discover(files, {"": 3, "cats": 1})
    assert [(c.folder, c.keywords) for c in disc.concepts] == [("cats", ("Cats",))]
    words = {k for c in disc.concepts for k in c.keywords}
    assert not words & {"Photos", "Pictures", "Root by path", "Root by leaf", "photos"}
    assert any("concept text file(s) in the source root ignored (info.txt)" in n for n in disc.notes)


def test_a_subfolder_named_like_the_root_keeps_its_unique_csv_leaf_match() -> None:
    """The root (`/data/photos`) is no longer a folder of the leaf-name count, so `x/photos` is unique."""
    csv_bytes = b"folder,name,description\nphotos,Shots,d\n"
    got = {c.folder: c for c in _discover({"mapping.csv": csv_bytes}, {"": 1, "x/photos": 1}).concepts}
    assert set(got) == {"x/photos"}
    assert got["x/photos"].keywords == ("Shots",) and got["x/photos"].keywords_source == "csv"


def test_subfolder_concepts_are_unchanged_by_root_files() -> None:
    """Regression: the same subfolders with and without root files give equal concepts (and equal content digests)."""
    files = {
        "cats/info.txt": b"Cats | Kittens\nSmall cats.",
        "mapping.csv": b"folder,name,description\ndogs,Dogs,d\n",
    }
    subfolders = {"cats": 3, "dogs": 2, "a/owl": 1}
    plain = _discover(files, subfolders)
    with_root = _discover({**files, "info.txt": b"Root words"}, {**subfolders, "": 4})
    assert with_root.concepts == plain.concepts
    assert with_root.files_digest == plain.files_digest
    assert [c.folder for c in plain.concepts] == ["a/owl", "cats", "dogs"]


_SEGMENT = st.sampled_from(["a", "b", "Áo", "猫", "x y"])


@given(
    st.dictionaries(
        st.lists(_SEGMENT, min_size=0, max_size=3).map("/".join),
        st.integers(min_value=1, max_value=4),
        max_size=8,
    )
)
def test_discovery_partitions_every_image_into_one_concept_or_the_free_set(folders: dict[str, int]) -> None:
    """Property (decision 307): every image file belongs to exactly one of its subfolder's concept or the free-style
    set; the root's files are always free-style; no concept is the root."""
    disc = _discover({}, folders)
    concept_files = {c.folder: c.n_files for c in disc.concepts}
    assert "" not in concept_files
    free = folders.get("", 0)
    assert sum(concept_files.values()) + free == sum(folders.values())
    assert concept_files == {f: n for f, n in folders.items() if f != ""}


def test_a_configured_csv_that_is_missing_is_refused_but_the_auto_csv_may_be_absent() -> None:
    explicit = SourceInput("main", "/data/photos", "folder", "meta/names.csv")
    with pytest.raises(ConceptsInputError, match="does not exist"):
        discover(View({}), explicit, _rules(), {"a": 1})
    no_csv = SourceInput("main", "/data/photos", "folder", None)
    assert discover(
        View({"mapping.csv": b"folder,name,description\na,Z,\n"}), no_csv, _rules(), {"a": 1}
    ).concepts[0].keywords == ("a",)


def test_an_undecodable_csv_is_refused_with_its_name() -> None:
    with pytest.raises(ConceptsInputError, match="mapping.csv"):
        _discover({"mapping.csv": b"\xff\xfe\xfd"}, {"a": 1})


def test_a_keyword_with_a_former_tag_separator_stays_one_keyword_verbatim() -> None:
    """Decision 152: manifest tags are a list, so commas and semicolons remain data."""
    files = {"a/info.txt": b"one, two | a;b | fine", "b/info.txt": b"x,y"}
    disc = _discover(files, {"a": 1, "b": 1, "c": 1, "p|q;r": 1})
    by_folder = {c.folder: list(c.keywords) for c in disc.concepts}
    assert by_folder["a"] == ["one, two", "a;b", "fine"]
    assert by_folder["b"] == ["x,y"]
    assert by_folder["c"] == ["c"]
    assert by_folder["p|q;r"] == ["p", "q;r"]  # decision 675 splits the formatted folder name


def test_case_folding_still_applies_to_keywords_that_contain_a_semicolon() -> None:
    (c,) = _discover({"f/info.txt": "A;B | a;b | Ä;B | Ä;B".encode()}, {"f": 1}).concepts
    assert list(c.keywords) == [
        "A;B",
        "Ä;B",
    ]  # `a;b` folds into the first; the composed and decomposed Ä are one


def test_the_csv_parser_reads_quotes_headers_and_short_rows() -> None:
    fm = _rules().folder_mode
    rows = parse_csv(b'folder,name,description\n"a,b",N | M,"line one\nline two"\nonly\n\n', fm)
    assert [(r.folder, r.name) for r in rows] == [("a,b", "N | M"), ("only", "")]
    assert rows[0].description == "line one\nline two"


def test_configuration_refusals() -> None:
    for dotted, value, message in (
        (
            "input.folder_mode.root_level_images",
            "root_folder_concept",
            "removed .*decision 307.*delete this line",
        ),
        ("input.folder_mode.root_level_images", "free_style", "removed .*decision 307"),
        ("input.folder_mode.csv_match.by", [], "csv_match.by"),
        ("input.folder_mode.csv_match.by", ["leaf_name", "leaf_name"], "csv_match.by"),
        ("input.folder_mode.csv_match.trim", "yes", "trim"),
        ("input.folder_mode.csv_match.unicode_normalization", "NFX", "unicode_normalization"),
    ):
        with pytest.raises(ConceptsConfigError, match=message):
            _rules(**{dotted: value})
    values = s3_values(ROOT)
    values["input"]["sources"][0]["root"] = (
        "deploy_required"  # a text is fine; the sentinel itself is refused below
    )
    from curation.profile.sentinels import Sentinel

    values["input"]["sources"][0]["root"] = Sentinel("deploy_required")
    with pytest.raises(ConceptsConfigError, match="root"):
        FolderRules.from_values(values)


def test_the_hash_view_changes_with_every_rule_that_changes_concepts() -> None:
    base = _rules().hash_view()
    for dotted, value in (
        ("input.folder_mode.keyword_separator", ";"),
        ("input.folder_mode.folder_name_format", "verbatim"),
        ("input.folder_mode.keyword_compare.case_fold", False),
        ("input.folder_mode.precedence", ["csv", "text_file", "folder_name"]),
        ("input.folder_mode.csv_match.trim", False),
    ):
        assert _rules(**{dotted: value}).hash_view() != base, dotted
    assert copy.deepcopy(FOLDER_MODE) == FOLDER_MODE
    assert "tag_separator" not in base  # decision 152: the key is gone, not ignored


# keyword text without the separator and without characters that str.strip would remove at an edge
_piece = st.text(
    alphabet=st.characters(blacklist_characters="|\r\n", blacklist_categories=("Cs", "Cc", "Zs", "Zl", "Zp")),
    min_size=1,
    max_size=6,
)


@given(st.lists(_piece, min_size=1, max_size=6))
def test_discovery_keywords_equal_the_reference_model_of_the_rules(pieces: list[str]) -> None:
    """Reference: split on the separator, keep the first of every group equal after NFC and case folding."""
    compare = Compare("NFC", True)
    expect: list[str] = []
    seen: set[str] = set()
    for p in pieces:
        key = compare.fold(p)
        if key not in seen:
            seen.add(key)
            expect.append(p)
    line = " | ".join(pieces)
    (c,) = _discover({"f/info.txt": line.encode()}, {"f": 1}).concepts
    assert list(c.keywords) == expect
    assert list(c.keywords) == list(split_keywords(line, "|", compare).keywords)


# decision 152: punctuation that used to be a candidate tag separator is plain keyword text
_punct_piece = st.text(alphabet=st.sampled_from(list(";,:~/.-ab1")), min_size=1, max_size=8)


@given(st.lists(_punct_piece, min_size=1, max_size=5, unique=True))
def test_a_keyword_holding_former_separators_is_one_element_in_order(pieces: list[str]) -> None:
    line = " | ".join(pieces)
    (c,) = _discover({"f/info.txt": line.encode()}, {"f": 1}).concepts
    assert list(c.keywords) == pieces
