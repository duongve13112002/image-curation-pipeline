"""T-REFINFO B2 (decision 274): the info tree mirrors the dataset and wins per item. Finish check: dataset `A/x.png`,
`B/y.png`; info tree `A/infor.txt`, `A/reference/r1.png`, `C/infor.txt`, `A/notes.bin`. A takes the tree's text and
references (`origin: info_tree`), B falls back to the dataset, C is warned as info-only, `notes.bin` is counted and
warned; a differing dataset text file loses with a collision note; moving an identical text file between origins
keeps the `concepts` digest; both refusals; G1 (re-review): a split-profile S3 run is refused by `prepare_source`."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import c_helpers
from c_helpers import build_project, s3_values
from curation.cli import outcome as oc
from curation.concepts.discover import FolderRules, ReferenceFile, SourceInput, discover
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.concepts.queries import build_queries
from curation.concepts.run import Prepared, concepts_plan, prepare_source, reference_files
from curation.concepts.settings import ConceptsSettings
from curation.decode.index import read_current_rows
from curation.decode.listing import INFO_REFERENCE_ENTRY
from curation.decode.run import run_decode_pass
from curation.decode.settings import DecodeConfigError, check_info_root
from stage_helpers import open_store, override, png, profile_values, run_inline, settings_of, write_tree

ROOT = Path(".")
pytestmark = pytest.mark.usefixtures("temp_cwd")
NAMES = ["infor.txt", "info.txt"]
INFO = SourceInput("main", "in", "folder", None, "info")
DATASET = {"A/x.png": png(1), "B/y.png": png(2), "B/info.txt": b"Bravo\nFrom the dataset."}
TREE = {
    "A/infor.txt": b"Alpha | First\nFrom the tree.",
    "A/reference/r1.png": png(3),
    "C/infor.txt": b"Charlie\nOnly in the tree.",
    "A/notes.bin": b"\x00\x01",
}


def _values(info_root: str | None = "info", **extra: Any) -> dict[str, Any]:
    values = profile_values(ROOT, Path("in"), concept_csv=None, info_root=info_root, **extra)
    return override(values, "input.folder_mode.concept_text_file.names", NAMES)


def _settings(info_root: str | None = "info", **overrides: object) -> ConceptsSettings:
    values = s3_values(ROOT, **overrides)
    values["input"]["folder_mode"]["concept_text_file"]["names"] = NAMES
    values["input"]["sources"] = [
        {"id": "main", "root": "in", "mode": "folder", "concept_csv": None, "info_root": info_root}
    ]
    return ConceptsSettings.from_values(values)


def _decode(project: Path, dataset: dict[str, bytes], tree: dict[str, bytes] | None) -> Any:
    write_tree(project / "in", dataset)
    if tree is not None:
        write_tree(project / "info", tree)
    store = open_store(project)
    try:
        return run_inline(store, settings_of(_values("info" if tree is not None else None)))
    finally:
        store.close()


def _discover(project: Path, settings: ConceptsSettings, source: SourceInput = INFO) -> Any:
    store = open_store(project)
    try:
        counts: dict[str, int] = {}
        for r in read_current_rows(store, "main"):
            if r["status"] != "non_image":
                counts[r["folder"]] = counts.get(r["folder"], 0) + 1
        refs = reference_files(store, settings, source)
        info = store.input_view("info") if source.info_root else None
        return discover(store.input_view("in"), source, settings.rules, counts, refs, info)
    finally:
        store.close()


def _digest(settings: ConceptsSettings, found: Any) -> str:
    queries = tuple(build_queries(found.concepts, settings.queries, settings.query_text))
    prep = Prepared(INFO, (), found, queries, 2, "s2", cast(Any, None), "counts")
    return concepts_plan(prep, "text-attempt")[1]


def test_b2_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    report = _decode(tmp_path, DATASET, TREE)
    assert report.info_other == {"main": 1} and report.info_other_examples == {"main": ("A/notes.bin",)}
    assert report.info_indexes == {"main": True}
    lines = oc.from_decode(report).lines
    (warn,) = [line for line in lines if "info tree" in line]
    assert warn.startswith("main: warning: 1 file(s)") and "'A/notes.bin'" in warn
    found = _discover(tmp_path, _settings())
    by = {c.folder: c for c in found.concepts}
    assert sorted(by) == ["A", "B"]  # C holds no image in the dataset: never a concept
    assert (by["A"].keywords, by["A"].description) == (("Alpha", "First"), "From the tree.")
    assert (by["B"].keywords, by["B"].keywords_source) == (("Bravo",), "text_file")  # the dataset's own file
    (refs,) = found.references
    assert (refs.folder, refs.origin) == ("A", "info_tree")
    assert [(f.relative_path, f.origin) for f in refs.images] == [("A/reference/r1.png", "info_tree")]
    assert found.reference_report()["references"][0]["origin"] == "info_tree"
    (only,) = found.info_notes
    assert "1 info tree folder(s) match no concept folder" in only and "'C'" in only
    # the info tree's reference image was read through the info view (its bytes exist only there)
    store = open_store(tmp_path)
    try:
        (row,) = list(read_current_rows(store, "main", "files", INFO_REFERENCE_ENTRY))
        assert row["status"] == "ok" and row["folder"] == "A/reference"
    finally:
        store.close()


def test_collision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dataset `A/infor.txt` that differs from the tree loses with a collision note; a dataset reference folder with
    other images loses as a whole (no merge); identical bytes give no note."""
    monkeypatch.chdir(tmp_path)
    clash = {**DATASET, "A/infor.txt": b"Other\nFrom the dataset.", "A/reference/d1.png": png(4)}
    _decode(tmp_path, clash, TREE)
    found = _discover(tmp_path, _settings())
    a = next(c for c in found.concepts if c.folder == "A")
    assert a.keywords == ("Alpha", "First") and a.keyword_problems == ()
    text, ref = (n for n in found.info_notes if "collision" in n)
    assert "concept text collision in 'A'" in text and "infor.txt wins" in text
    assert "reference folder collision in 'A'" in ref
    (refs,) = found.references
    assert [f.relative_path for f in refs.images] == ["A/reference/r1.png"]  # d1.png is not merged in
    same = {**DATASET, "A/infor.txt": TREE["A/infor.txt"]}
    (tmp_path / "in/A/infor.txt").write_bytes(same["A/infor.txt"])
    (tmp_path / "in/A/reference/d1.png").unlink()
    _decode(tmp_path, same, TREE)
    assert not [n for n in _discover(tmp_path, _settings()).info_notes if "collision" in n]


def test_a_moved_identical_text_file_keeps_the_concepts_digest() -> None:
    rules = FolderRules.from_values(s3_values(ROOT))
    settings = ConceptsSettings.from_values(s3_values(ROOT))
    text = b"Cat | Kitten\nA small cat."
    in_dataset = discover(_View({"A/info.txt": text}), INFO, rules, {"A": 1}, (), _View({}))
    in_tree = discover(_View({}), INFO, rules, {"A": 1}, (), _View({"A/info.txt": text}))
    assert in_tree.concepts == in_dataset.concepts and in_tree.info_notes == ()
    assert _digest(settings, in_tree) == _digest(settings, in_dataset)
    edited = discover(
        _View({}), INFO, rules, {"A": 1}, (), _View({"A/info.txt": b"Cat | Lion\nA small cat."})
    )
    assert _digest(settings, edited) != _digest(settings, in_dataset)


def test_paths_match_after_csv_normalization_and_collide_when_ambiguous() -> None:
    rules = FolderRules.from_values(
        s3_values(ROOT, **{"input.folder_mode.csv_match.unicode_normalization": "NFC"})
    )
    nfd, nfc = unicodedata.normalize("NFD", "Café/x"), unicodedata.normalize("NFC", "Café/x")
    found = discover(_View({}), INFO, rules, {nfd: 1}, (), _View({f"{nfc}/info.txt": b"Coffee\nd"}))
    assert found.concepts[0].keywords == ("Coffee",) and found.info_notes == ()
    # NFD and NFC spellings of one folder both in the info tree: ambiguous, the dataset folder name is used
    twice = _View({f"{nfc}/info.txt": b"One\nd", f"{nfd}/info.txt": b"Two\nd"})
    clash = discover(_View({}), INFO, rules, {nfd: 1}, (), twice)
    assert clash.concepts[0].keywords_source == "folder_name"
    assert len(clash.info_notes) == 1 and "info tree collision" in clash.info_notes[0]
    # an info reference folder of an ambiguous folder is not used either
    ref = ReferenceFile(f"{nfc}/reference/r.png", f"{nfc}/reference", "ok", "sha256:" + "1" * 64, "info_tree")
    assert discover(_View({}), INFO, rules, {nfd: 1}, (ref,), twice).references == ()


def test_free_style_and_overlap_are_refused(tmp_path: Path) -> None:
    free = _values(mode="free_style")
    with pytest.raises(
        DecodeConfigError, match=r"input.sources\[0\].info_root is set on a free_style source"
    ):
        settings_of(free)
    with pytest.raises(ConceptsConfigError, match="free_style source"):
        values = s3_values(ROOT)
        values["input"]["sources"] = [
            {"id": "main", "root": "in", "mode": "free_style", "concept_csv": None, "info_root": "info"}
        ]
        FolderRules.from_values(values)
    with pytest.raises(DecodeConfigError, match="equals its root"):
        settings_of(_values(info_root="in"))
    settings_of(_values(info_root=None))  # null: no info tree
    for info, other in (("in/info", "in"), ("in", "in/sub"), ("data/info", "elsewhere")):
        with pytest.raises(DecodeConfigError, match="overlaps"):
            check_info_root(tmp_path, "data", "main", other, info)
    check_info_root(tmp_path, "data", "main", "in", "info")  # disjoint: accepted
    check_info_root(tmp_path, "s3://b/work", "main", "s3://b/images", "s3://b/images-info")
    with pytest.raises(DecodeConfigError, match="storage.data_root"):
        check_info_root(tmp_path, "s3://b/work", "main", "s3://b/images", "s3://b/work/info")


def test_the_decode_pass_refuses_an_overlapping_info_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    write_tree(tmp_path / "in", DATASET)
    store = open_store(tmp_path)
    try:
        with pytest.raises(DecodeConfigError, match="overlaps input.sources\\[main\\].root"):
            run_decode_pass(store, settings_of(_values(info_root="in/A")), pool=cast(Any, SimpleNamespace()))
    finally:
        store.close()


def test_no_info_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    _decode(tmp_path, DATASET, None)
    (tmp_path / "info").mkdir()
    with pytest.raises(ConceptsInputError, match="run the decode pass first"):
        _discover(tmp_path, _settings())


def test_g1_prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-review G1: decode with the reference folder disabled, then S3 with it enabled: `prepare_source` itself
    refuses (the `refuse_reference_images` call is part of the path, not only a helper)."""
    original = c_helpers.profile_values

    def disabled(root: Path, input_root: Path, **extra: Any) -> dict[str, Any]:
        return override(
            original(root, input_root, **extra), "input.folder_mode.reference_folder.enabled", False
        )

    monkeypatch.setattr(c_helpers, "profile_values", disabled)
    files = {**c_helpers.pair_files(), "x/reference/r.jpg": c_helpers.tinted_jpeg((1, 2, 3), 9)}
    project = build_project(tmp_path, files)
    try:
        source = SourceInput("main", str(tmp_path / "in"), "folder", "auto")
        with pytest.raises(ConceptsInputError, match="run the decode pass again"):
            prepare_source(project.store, project.settings(), source)
    finally:
        project.store.close()


class _View:
    """TEST DOUBLE of `ReadOnlyView` (read, stat and the paged listing that discovery uses)."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self._files = files

    def read(self, key: str) -> bytes:
        return self._files[key]

    def stat(self, key: str) -> object | None:
        return True if key in self._files else None

    def list_pages(self, prefix: str) -> list[Any]:
        return [SimpleNamespace(items=[SimpleNamespace(key=k) for k in sorted(self._files)])]
