"""T-REFINFO B1 finish check (decisions 273, 274): on a tree with `A/infor.txt`, `A/info.txt`, `A/notes.txt`,
`A/reference/{img10,img2,img1}.png` and `reference/x.png`, S3 finds the concepts "" and "A" only, `infor.txt` wins, a
rename to `info.txt` with the same content keeps the `concepts` input digest, and the references of "A" are listed in
natural order `img1, img2, img10`; no reference path reaches the image shards."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from c_helpers import s3_values
from curation.concepts.discover import FolderRules, ReferenceFile, SourceInput, content_digest, discover
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.concepts.queries import build_queries
from curation.concepts.run import Prepared, concepts_plan, reference_files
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
    sources = [{"id": "main", "root": "in", "mode": "folder", "concept_csv": None}]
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
        refs = reference_files(store, settings, "main")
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
    assert [c.folder for c in found.concepts] == ["", "A"]
    a = found.concepts[1]
    assert (a.keywords, a.keywords_source, a.description) == (("Alpha", "First"), "text_file", "From infor.")
    assert not any("reference" in r["relative_path"] for r in images)
    by_folder = {r.folder: r for r in found.references}
    assert [f.relative_path for f in by_folder["A"].images] == [
        "A/reference/img1.png",
        "A/reference/img2.png",
        "A/reference/img10.png",
    ]
    assert [f.relative_path for f in by_folder[""].images] == ["reference/x.png"]
    assert by_folder["A"].used == 3 and found.reference_notes == ()
    before = _concepts_digest(settings, found)
    # rename infor.txt -> info.txt with the same content: same parsed result, same digest (decision 274)
    (project / "in/A/info.txt").unlink()
    (project / "in/A/infor.txt").rename(project / "in/A/info.txt")
    renamed, _ = _discover(project, settings)
    assert renamed.concepts == found.concepts
    assert _concepts_digest(settings, renamed) == before
    # an edited content changes it
    (project / "in/A/info.txt").write_bytes(b"Alpha | Second\nFrom infor.")
    edited, _ = _discover(project, settings)
    assert _concepts_digest(settings, edited) != before


def test_max_k(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`max_images` keeps the first k in natural order; a reference folder without a concept is warned."""
    project = tmp_path
    _decode(project, {**TREE, "B/reference/y.png": png(7), "B/sub/z.png": png(8)})
    monkeypatch.chdir(project)
    found, _ = _discover(project, _settings(**{"input.folder_mode.reference_folder.max_images": 2}))
    by_folder = {r.folder: r for r in found.references}
    assert by_folder["A"].used == 2 and len(by_folder["A"].images) == 3
    assert "B" not in by_folder  # B holds no image directly: not a concept
    assert len(found.reference_notes) == 1 and "'B'" in found.reference_notes[0]
    report = found.reference_report()
    assert report["references"][1]["images"][:2] == ["A/reference/img1.png", "A/reference/img2.png"]


def test_disabled_references_read_nothing_and_a_missing_index_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "empty"
    project.mkdir()
    monkeypatch.chdir(project)
    off = _settings(**{"input.folder_mode.reference_folder.enabled": False})
    store = open_store(project)
    try:
        assert reference_files(store, off, "main") == ()
        with pytest.raises(ConceptsInputError, match="run the decode pass first"):
            reference_files(store, _settings(), "main")
    finally:
        store.close()


def test_diverse_order_is_refused_until_it_is_built() -> None:
    with pytest.raises(ConceptsConfigError, match="diverse"):
        FolderRules.from_values(s3_values(ROOT, **{"input.folder_mode.reference_folder.order": "diverse"}))
    off = {
        "input.folder_mode.reference_folder.order": "diverse",
        "input.folder_mode.reference_folder.enabled": False,
    }
    FolderRules.from_values(s3_values(ROOT, **off))  # disabled: nothing reads the order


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
