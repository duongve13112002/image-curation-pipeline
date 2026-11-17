"""T-FUP3 item 1 at S3 (R-011, R-013): the input view S3 reads concept text files through resolves a relative root against the
project root, so a run started from another directory finds the same text files; where keywords came from is counted, and a
profile that reads text files but found none is never silent."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, cast

import pytest

from c_helpers import s3_values
from curation.concepts.discover import FolderRules, SourceInput, discover
from curation.concepts.queries import build_queries
from curation.concepts.run import Prepared, concepts_plan, keyword_source_warning, text_plan
from curation.concepts.settings import ConceptsSettings
from curation.storage.errors import StorageConfigError
from stage_helpers import open_store, write_tree

ROOT = Path(".")  # the temporary working directory of `temp_cwd`
pytestmark = pytest.mark.usefixtures("temp_cwd")
FOLDERS = {"cats": 2, "dogs": 1}


def _rules(**overrides: object) -> FolderRules:
    return FolderRules.from_values(s3_values(ROOT, **overrides))


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    write_tree(
        project / "in",
        {"cats/info.txt": b"Cats | Kittens\nSmall cats.", "cats/a.jpg": b"x", "dogs/b.jpg": b"y"},
    )
    return project


def test_s3_finds_the_text_files_of_a_relative_root_from_any_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    rules = _rules()
    source = SourceInput("main", "in", "folder", "auto")  # the profile text: relative, as in the demo run
    store = open_store(project)
    try:
        monkeypatch.chdir(project)
        from_project = discover(store.input_view("in"), source, rules, FOLDERS)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)  # the demo's failing case: another directory, no `in/` under it
        from_elsewhere = discover(store.input_view("in"), source, rules, FOLDERS)
    finally:
        store.close()
    assert from_elsewhere == from_project
    by_folder = {c.folder: c for c in from_elsewhere.concepts}
    assert by_folder["cats"].keywords_source == "text_file" and by_folder["cats"].keywords == (
        "Cats",
        "Kittens",
    )
    assert (
        by_folder["dogs"].keywords_source == "folder_name"
    )  # no text file in that folder: the recorded fallback
    assert from_elsewhere.files_digest == from_project.files_digest


def test_s3_refuses_a_wrong_root_instead_of_falling_back_to_folder_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    store = open_store(project)
    try:
        with pytest.raises(
            StorageConfigError, match=r"input\.sources\[main\]\.root 'typo-in' is not an existing directory"
        ):
            store.input_view("typo-in", what="input.sources[main].root")
    finally:
        store.close()


def _plans(tmp_path: Path, root: str, files: dict[str, bytes], folders: dict[str, int]) -> tuple[str, str]:
    """The S3 text and concepts input digests of a source at `root` (relative to a project under `tmp_path`)."""
    settings = ConceptsSettings.from_values(s3_values(ROOT))
    project = tmp_path / "plans"
    write_tree(project / root, files)
    store = open_store(project)
    try:
        source = SourceInput("main", root, "folder", "auto")
        discovery = discover(store.input_view(root), source, settings.rules, folders)
    finally:
        store.close()
    queries = tuple(build_queries(discovery.concepts, settings.queries, settings.query_text))
    prep = Prepared(source, (), discovery, queries, 3, "s2", cast(Any, None), str(sorted(folders.items())))
    text_digest = text_plan(prep)[1]
    # the concepts digest binds the text shard's attempt id; a new text digest recomputes that shard and so gives a new
    # attempt, modelled here by using the text digest as the attempt id
    return text_digest, concepts_plan(prep, text_digest)[1]


def test_a_changed_input_root_makes_s3_recompute_when_it_changes_what_s3_reads(tmp_path: Path) -> None:
    """T-FUP3 (the `reads.py` question): S3's stage hashes do not list `input.sources[].root`, so the root must reach its
    input digests through what it reads. A root whose concept files or keywords differ changes them (recompute); a root
    that yields the same inputs changes nothing (nothing to recompute: the outputs are equal). The root's own name is
    never read: the root is never a concept (decision 307)."""
    cats = {"cats/info.txt": b"Cats | Kittens", "cats/a.jpg": b"x", "a.jpg": b"r"}
    base = _plans(tmp_path, "one/in", cats, {"": 1, "cats": 1})
    assert (
        _plans(tmp_path, "two/in", cats, {"": 1, "cats": 1}) == base
    )  # same leaf name and files: same digests
    # a root-level image is free-style and the root never names a concept (decision 307): another root leaf name
    # changes nothing S3 reads, so both digests stay
    renamed = _plans(tmp_path, "one/other", cats, {"": 1, "cats": 1})
    assert renamed == base
    # another concept file in the new root changes the bytes S3 read
    edited = _plans(
        tmp_path, "three/in", {**cats, "cats/info.txt": b"Cats | Kittens | Tabby"}, {"": 1, "cats": 1}
    )
    assert edited[1] != base[1]
    # another folder layout at the new root changes the folder counts
    assert _plans(tmp_path, "four/in", cats, {"": 1, "cats": 2})[1] != base[1]


def test_the_warning_fires_only_when_no_text_file_was_read_and_some_concept_fell_back() -> None:
    fm = _rules().folder_mode
    assert fm.text_enabled and "text_file" in fm.precedence
    warning = keyword_source_warning(fm, dict(Counter({"folder_name": 3})))
    assert (
        warning is not None
        and warning.startswith("warning:")
        and "3 concept(s) use the folder name" in warning
    )
    assert all(name in warning for name in fm.text_names)
    # text files were read: never a warning, whatever else fell back
    assert keyword_source_warning(fm, {"text_file": 1, "folder_name": 2}) is None
    assert keyword_source_warning(fm, {"text_file": 4}) is None
    # nothing fell back (the CSV gave every keyword): legitimate
    assert keyword_source_warning(fm, {"csv": 3}) is None
    assert keyword_source_warning(fm, {}) is None


def test_the_warning_is_off_when_the_profile_does_not_read_text_files() -> None:
    off = _rules(**{"input.folder_mode.concept_text_file.enabled": False}).folder_mode
    assert keyword_source_warning(off, {"folder_name": 3}) is None
