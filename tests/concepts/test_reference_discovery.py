"""T-REFINFO B1 finish check (decisions 273, 274): on a tree with `A/infor.txt`, `A/info.txt`, `A/notes.txt`,
`A/reference/{img10,img2,img1}.png` and `reference/x.png`, S3 finds the concepts "" and "A" only, `infor.txt` wins, a
rename to `info.txt` with the same content keeps the `concepts` input digest, and the references of "A" are listed in
natural order `img1, img2, img10`; no reference path reaches the image shards."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from c_helpers import s3_values
from curation.cli import outcome as oc
from curation.concepts.discover import FolderRules, ReferenceFile, SourceInput, content_digest, discover
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.concepts.queries import build_queries
from curation.concepts.run import (
    ConceptsReport,
    Prepared,
    SourceReport,
    concepts_plan,
    reference_files,
    refuse_reference_images,
)
from curation.concepts.settings import ConceptsSettings
from curation.decode.index import read_current_rows
from stage_helpers import open_store, override, png, profile_values, run_inline, settings_of, write_tree

ROOT = Path(".")
pytestmark = pytest.mark.usefixtures("temp_cwd")
SOURCE = SourceInput("main", "in", "folder", None)
TREE = {
    "A/infor.txt": b"Alpha | First\nFrom infor.",
    "A/info.txt": b"Other\nFrom info.",
    "A/notes.txt": b"notes",
    "A/a.png": png(1),
    "A/reference/img10.png": png(2),
    "A/reference/img2.png": png(3),
    "A/reference/img1.png": png(4),
    "reference/x.png": png(5),
    "top.png": png(6),
}


def _settings(**overrides: object) -> ConceptsSettings:
    values = s3_values(ROOT, **overrides)
    values["input"]["folder_mode"]["concept_text_file"]["names"] = ["infor.txt", "info.txt"]
    return ConceptsSettings.from_values(values)


def _decode(project: Path, tree: dict[str, bytes]) -> None:
    write_tree(project / "in", tree)
    values = profile_values(project, project / "in")
    values = override(values, "input.folder_mode.concept_text_file.names", ["infor.txt", "info.txt"])
    sources = [{"id": "main", "root": "in", "mode": "folder", "concept_csv": None, "info_root": None}]
    values = override(values, "input.sources", sources)
    store = open_store(project)
    try:
        run_inline(store, settings_of(values))
    finally:
        store.close()


def _discover(project: Path, settings: ConceptsSettings) -> tuple[Any, list[dict[str, Any]]]:
    store = open_store(project)
    try:
        images = list(read_current_rows(store, "main"))
        counts: dict[str, int] = {}
        for r in images:
            if r["status"] != "non_image":
                counts[r["folder"]] = counts.get(r["folder"], 0) + 1
        refs = reference_files(store, settings, SOURCE)
        return discover(store.input_view("in"), SOURCE, settings.rules, counts, refs), images
    finally:
        store.close()


def _concepts_digest(settings: ConceptsSettings, discovery: Any) -> str:
    queries = tuple(build_queries(discovery.concepts, settings.queries, settings.query_text))
    prep = Prepared(SOURCE, (), discovery, queries, 3, "s2", cast(Any, None), "counts")
    return concepts_plan(prep, "text-attempt")[1]


def test_b1_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path
    _decode(project, TREE)
    monkeypatch.chdir(project)
    settings = _settings()
    found, images = _discover(project, settings)
    # the root holds top.png and still is no concept (decision 307)
    assert [c.folder for c in found.concepts] == ["A"]
    a = found.concepts[0]
    assert (a.keywords, a.keywords_source, a.description) == (("Alpha", "First"), "text_file", "From infor.")
    assert not any("reference" in r["relative_path"] for r in images)
    by_folder = {r.folder: r for r in found.references}
    assert [f.relative_path for f in by_folder["A"].images] == [
        "A/reference/img1.png",
        "A/reference/img2.png",
        "A/reference/img10.png",
    ]
    # the root's reference folder belongs to no concept: warned with the decision-307 reason, never dropped silently
    assert "" not in by_folder and by_folder["A"].used == 3
    assert found.reference_notes == (
        "reference folder of '<root>' ignored: the source root is never a concept (decision 307) (1 files)",
    )
    before = _concepts_digest(settings, found)
    # rename infor.txt -> info.txt with the same content: same parsed result, same digest (decision 274)
    (project / "in/A/info.txt").unlink()
    (project / "in/A/infor.txt").rename(project / "in/A/info.txt")
    renamed, _ = _discover(project, settings)
    assert renamed.concepts == found.concepts
    assert _concepts_digest(settings, renamed) == before
    # an edited keyword changes it
    (project / "in/A/info.txt").write_bytes(b"Alpha | Second\nFrom infor.")
    edited, _ = _discover(project, settings)
    assert _concepts_digest(settings, edited) != before
    # a description-only edit changes it too (F3: the description is read from the file and is part of the digest)
    (project / "in/A/info.txt").write_bytes(b"Alpha | First\nAnother description.")
    described, _ = _discover(project, settings)
    assert described.concepts[0].keywords == a.keywords
    assert _concepts_digest(settings, described) != before


def test_max_k(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`max_images` keeps the first k in natural order; a reference folder without a concept is warned."""
    project = tmp_path
    _decode(project, {**TREE, "B/reference/y.png": png(7), "B/sub/z.png": png(8)})
    monkeypatch.chdir(project)
    found, _ = _discover(project, _settings(**{"input.folder_mode.reference_folder.max_images": 2}))
    by_folder = {r.folder: r for r in found.references}
    assert by_folder["A"].used == 2 and len(by_folder["A"].images) == 3
    assert "B" not in by_folder  # B holds no image directly: not a concept
    # two orphans: the source root (decision 307) and B
    assert len(found.reference_notes) == 2 and "'<root>'" in found.reference_notes[0]
    assert "'B'" in found.reference_notes[1]
    report = found.reference_report()
    assert report["references"][0]["images"][:2] == ["A/reference/img1.png", "A/reference/img2.png"]


def test_unusable_refs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F2: `used` counts decodable stills only; a non-image and an undecodable file are listed as unusable with their
    status, in the report section the CLI prints."""
    project = tmp_path
    broken = {"A/reference/img0.png": b"not an image at all", "A/reference/note.md": b"text"}
    _decode(project, {**TREE, **broken})
    monkeypatch.chdir(project)
    found, _ = _discover(project, _settings(**{"input.folder_mode.reference_folder.max_images": 3}))
    a = {r.folder: r for r in found.references}["A"]
    assert [f.relative_path for f in a.images] == [
        "A/reference/img1.png",
        "A/reference/img2.png",
        "A/reference/img10.png",
    ]
    assert a.used == 3  # the broken file would have been the first of the natural order
    assert sorted(f.relative_path for f in a.unusable) == ["A/reference/img0.png", "A/reference/note.md"]
    section = found.reference_report()["references"][0]  # A: the root is no concept (decision 307)
    assert section["n_unusable"] == 2 and {u["status"] for u in section["unusable"]} >= {"non_image"}


def test_a_reference_folder_the_decode_pass_listed_as_images_is_refused_by_s3(tmp_path: Path) -> None:
    """F6: S0 ran with `reference_folder.enabled: false`, S3 runs with it enabled: `A/reference` would become a
    concept, so S3 refuses and says to run the decode pass again."""
    settings = _settings()
    counts = {"": 1, "A": 1, "A/reference": 3}
    with pytest.raises(ConceptsInputError, match="run the decode pass again") as err:
        refuse_reference_images(settings, "main", counts)
    assert "'A/reference'" in str(err.value) and "1 folder(s)" in str(err.value)
    refuse_reference_images(settings, "main", {"": 1, "A": 1, "A/references": 2})  # another name: fine
    off = _settings(**{"input.folder_mode.reference_folder.enabled": False})
    refuse_reference_images(off, "main", counts)  # disabled: the folder is a concept by design
    upper = {"B/REFERENCE/deep": 1}
    with pytest.raises(ConceptsInputError, match="B/REFERENCE/deep"):
        refuse_reference_images(settings, "main", upper)  # any segment, case folded


def test_every_reference_count_and_note_reaches_the_s3_outcome() -> None:
    """Class sweep of F1: root references, orphan reference folders, usable/used counts and unusable files with examples
    are lines of the S3 outcome, not only entries of a run-report file."""
    rules = FolderRules.from_values(s3_values(ROOT, **{"input.folder_mode.reference_folder.max_images": 1}))
    refs = (
        _ref("A/reference/1.png"),
        _ref("A/reference/2.png"),
        _ref("reference/r.png"),  # the root holds an image yet is never a concept (decision 307)
        _ref("B/reference/o.png"),  # B holds no image directly: an orphan reference folder
        ReferenceFile("A/reference/z.txt", "A/reference", "non_image", None),
        *(ReferenceFile(f"A/reference/bad{i}.png", "A/reference", "corrupt", None) for i in range(1, 5)),
    )
    found = discover(_View({}), SOURCE, rules, {"": 1, "A": 1}, refs)
    rep = SourceReport("main", notes=list(found.reference_notes), references=found.reference_report())
    lines = oc.from_concepts(ConceptsReport(sources={"main": rep})).lines
    assert any("reference folder of 'B' ignored" in line for line in lines)  # orphan
    root_note = "reference folder of '<root>' ignored: the source root is never a concept"
    assert any(root_note in line for line in lines)
    assert "main: reference images: 1 concept(s), 1 used of 2 usable" in lines  # A only, k = 1
    (warn,) = [line for line in lines if "cannot be used" in line]
    assert "5 reference file(s)" in warn and "corrupt 4, non_image 1" in warn
    assert warn.count("bad") == 3  # three example paths, not all five files
    off = SourceReport("main", references={})
    assert not [
        line for line in oc.from_concepts(ConceptsReport(sources={"main": off})).lines if "reference" in line
    ]


def test_disabled_references_read_nothing_and_a_missing_index_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "empty"
    project.mkdir()
    monkeypatch.chdir(project)
    off = _settings(**{"input.folder_mode.reference_folder.enabled": False})
    store = open_store(project)
    try:
        assert reference_files(store, off, SOURCE) == ()
        with pytest.raises(ConceptsInputError, match="run the decode pass first"):
            reference_files(store, _settings(), SOURCE)
    finally:
        store.close()


def test_diverse_order_is_accepted_since_b3_and_other_orders_are_refused() -> None:
    # T-REFINFO B3 built the diverse selection: the B1 refusal is gone; an unknown order is still refused
    rules = FolderRules.from_values(
        s3_values(ROOT, **{"input.folder_mode.reference_folder.order": "diverse"})
    )
    assert rules.folder_mode.reference.order == "diverse"
    with pytest.raises(ConceptsConfigError, match="order"):
        FolderRules.from_values(s3_values(ROOT, **{"input.folder_mode.reference_folder.order": "random"}))


def test_the_content_digest_ignores_file_names_and_reference_rows_do_not_touch_it() -> None:
    rules = FolderRules.from_values(s3_values(ROOT))
    found = discover(_View({"A/info.txt": b"Cat\nd"}), SOURCE, rules, {"A": 1})
    refs = (_ref("A/reference/1.png"),)
    renamed = discover(_View({"A/info.txt": b"Cat\nd"}), SOURCE, rules, {"A": 1}, refs)
    assert found.files_digest == renamed.files_digest == content_digest(found.concepts)
    assert len(renamed.references) == 1


def _ref(path: str) -> ReferenceFile:
    return ReferenceFile(path, path.rpartition("/")[0], "ok", "sha256:" + "0" * 64)


class _View:
    """TEST DOUBLE of `ReadOnlyView` (the two calls `discover` makes)."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self._files = files

    def read(self, key: str) -> bytes:
        return self._files[key]

    def stat(self, key: str) -> object | None:
        return True if key in self._files else None
