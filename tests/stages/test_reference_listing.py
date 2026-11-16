"""T-REFINFO B1 (decisions 273, 274): S0 lists the images of a concept's reference folder in reference shards with their
own pass index, so no image shard (and so no later stage) ever holds a reference image; nested reference files are
listed nowhere and counted; free-style sources ignore the rule; a names change re-lists only shards whose listing
changed (the decode stage hash never held `concept_text_file.names`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from curation.cli.outcome import from_decode
from curation.decode import DecodeConfigError
from curation.decode.index import SWEEP_FAILED, read_current_rows, read_index
from curation.decode.listing import IMAGE_ENTRY, NESTED_REFERENCE, REFERENCE_ENTRY, reference_place
from curation.decode.run import PassReport, stage_hash_of
from stage_helpers import open_store, override, png, profile_values, run_inline, settings_of, write_tree

TREE = {
    "A/infor.txt": b"Alpha | First\nThe infor file.",
    "A/info.txt": b"Other\nThe info file.",
    "A/notes.txt": b"just notes",
    "A/a.png": png(1),
    "A/reference/img10.png": png(2),
    "A/reference/img2.png": png(3),
    "A/reference/img1.png": png(4),
    "A/reference/deep/x.png": png(5),
    "reference/x.png": png(6),
    "top.png": png(7),
}


def _values(tmp_path: Path, **extra: object) -> dict[str, object]:
    values = profile_values(tmp_path, tmp_path / "in", **extra)
    return override(values, "input.folder_mode.concept_text_file.names", ["infor.txt", "info.txt"])


def _paths(rows: list[dict[str, object]]) -> list[str]:
    return sorted(str(r["relative_path"]) for r in rows)


def test_ref_shards(tmp_path: Path) -> None:
    """Reference images go to reference shards and never to image shards."""
    write_tree(tmp_path / "in", TREE)
    settings = settings_of(_values(tmp_path))
    store = open_store(tmp_path)
    try:
        report = run_inline(store, settings)
        images = list(read_current_rows(store, "main"))
        refs = list(read_current_rows(store, "main", "files", REFERENCE_ENTRY))
        assert read_index(store, "main", REFERENCE_ENTRY) and read_index(store, "main")
    finally:
        store.close()
    # concept files are never listed; another text file is a row (not an image)
    assert _paths(images) == ["A/a.png", "A/notes.txt", "top.png"]
    assert not any("reference" in str(r["relative_path"]) for r in images)
    names = ["A/reference/img1.png", "A/reference/img10.png", "A/reference/img2.png", "reference/x.png"]
    assert _paths(refs) == names  # listing order here; S3 orders them naturally
    assert {r["folder"] for r in refs} == {"A/reference", "reference"}
    assert report.nested_references == {"main": 1}
    assert set(report.indexes) == {"main"} and set(report.reference_indexes) == {"main"}


def test_nested_shown(tmp_path: Path) -> None:
    """F1 (R-001): files below a subfolder of a reference folder are in no table, so the decode outcome names the
    count and the first example paths; a clean source prints no warning line."""
    tree = {
        "A/a.png": png(1),
        "A/reference/r.png": png(2),
        **{f"A/reference/deep/n{i}.png": png(10 + i) for i in range(1, 5)},
        "B/b.png": png(3),
    }
    write_tree(tmp_path / "in", tree)
    store = open_store(tmp_path)
    try:
        report = run_inline(store, settings_of(_values(tmp_path)))
        resumed = run_inline(store, settings_of(_values(tmp_path)))
    finally:
        store.close()
    assert report.nested_references == {"main": 4}
    assert report.nested_examples == {"main": tuple(f"A/reference/deep/n{i}.png" for i in (1, 2, 3))}
    for rep in (report, resumed):  # the listing runs on every pass, a resumed pass warns again
        (line,) = from_decode(rep).lines
        assert line.startswith("main: warning: 4 file(s) below a subfolder of a reference folder")
        assert "'A/reference/deep/n1.png'" in line and "'A/reference/deep/n3.png'" in line
        assert "n4.png" not in line
    assert from_decode(resumed).status == "resumed"
    clean = from_decode(PassReport("h"))
    assert clean.lines == ()


def test_a_failed_index_sweep_is_shown_and_a_routine_one_is_not() -> None:
    report = PassReport("h", index_notes={"s": "deleted=0 kept_young=0 skipped=None"})
    report.reference_index_notes["s"] = f"{SWEEP_FAILED}: OSError()"
    (line,) = from_decode(report).lines
    assert line.startswith("s/reference: warning: pass index housekeeping failed")
    assert report.index_problems == {"s/reference": f"{SWEEP_FAILED}: OSError()"}
    report.index_notes["s"] = f"{SWEEP_FAILED}: OSError()"
    assert sorted(report.index_problems) == ["s", "s/reference"]


def test_the_name_is_compared_after_keyword_compare_and_free_style_ignores_it(tmp_path: Path) -> None:
    settings = settings_of(_values(tmp_path))
    spec = settings.sources[0]
    assert reference_place("A/Reference/x.png", spec, settings) == REFERENCE_ENTRY  # case folded
    assert reference_place("A/reference/b/x.png", spec, settings) == NESTED_REFERENCE
    assert reference_place("A/references/x.png", spec, settings) == IMAGE_ENTRY
    exact = settings_of(override(_values(tmp_path), "input.folder_mode.keyword_compare.case_fold", False))
    assert reference_place("A/Reference/x.png", exact.sources[0], exact) == IMAGE_ENTRY
    free = settings_of(_values(tmp_path, mode="free_style", concept_csv=None))
    assert reference_place("A/reference/x.png", free.sources[0], free) == IMAGE_ENTRY
    off = settings_of(override(_values(tmp_path), "input.folder_mode.reference_folder.enabled", False))
    assert reference_place("A/reference/x.png", off.sources[0], off) == IMAGE_ENTRY
    renamed = settings_of(override(_values(tmp_path), "input.folder_mode.reference_folder.name", "refs"))
    assert reference_place("A/refs/x.png", renamed.sources[0], renamed) == REFERENCE_ENTRY
    assert reference_place("A/reference/x.png", renamed.sources[0], renamed) == IMAGE_ENTRY
    # F4 (mutant R2): the configured name is folded as well as the folder name
    upper = settings_of(override(_values(tmp_path), "input.folder_mode.reference_folder.name", "Reference"))
    assert reference_place("A/reference/x.png", upper.sources[0], upper) == REFERENCE_ENTRY
    assert reference_place("A/REFERENCE/x.png", upper.sources[0], upper) == REFERENCE_ENTRY
    # F4 (mutant R3): the first matching segment decides, a doubled folder is nested
    assert reference_place("A/reference/reference/r.png", spec, settings) == NESTED_REFERENCE
    assert reference_place("reference/b/reference/r.png", spec, settings) == NESTED_REFERENCE


@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("input.folder_mode.reference_folder.enabled", "yes"),
        ("input.folder_mode.reference_folder.name", "a/b"),
        ("input.folder_mode.reference_folder.name", ""),
        ("input.folder_mode.reference_folder.max_images", 0),
        ("input.folder_mode.reference_folder.order", "random"),
        ("input.folder_mode.keyword_compare.case_fold", "no"),
    ],
)
def test_bad_reference_folder_values_are_refused(tmp_path: Path, dotted: str, value: object) -> None:
    with pytest.raises(DecodeConfigError, match=dotted.rpartition(".")[0].replace(".", r"\.")):
        settings_of(override(_values(tmp_path), dotted, value))


def test_a_missing_reference_folder_block_is_refused(tmp_path: Path) -> None:
    values = _values(tmp_path)
    del values["input"]["folder_mode"]["reference_folder"]  # type: ignore[index]
    with pytest.raises(DecodeConfigError, match="reference_folder is missing"):
        settings_of(values)


def test_names_change(tmp_path: Path) -> None:
    """A names change redoes only the shards whose listing changed. Answer 5 of Step 0: the stage hash is unchanged by `concept_text_file.names`; the shard that listed `infor.txt`
    as a row gets another listing (new input digest: redone), the shard without it is kept (resumed)."""
    tree = {"A/a.png": png(1), "A/b.png": png(3), "B/b.png": png(2), "B/infor.txt": b"x"}
    write_tree(tmp_path / "in", tree)
    old = override(_values(tmp_path), "input.folder_mode.concept_text_file.names", ["info.txt"])
    old = override(old, "runtime.shard_size", 2)
    new = override(old, "input.folder_mode.concept_text_file.names", ["infor.txt", "info.txt"])
    assert stage_hash_of(settings_of(old)) == stage_hash_of(settings_of(new))
    store = open_store(tmp_path)
    try:
        first = run_inline(store, settings_of(old))
        second = run_inline(store, settings_of(new))
        rows = list(read_current_rows(store, "main"))
    finally:
        store.close()
    assert [s.skipped for s in first.shards if s.place == IMAGE_ENTRY] == [False, False]
    # old cut: [A/a.png, A/b.png] [B/b.png, B/infor.txt]; new cut: [A/a.png, A/b.png] [B/b.png]
    second_images = [s for s in second.shards if s.place == IMAGE_ENTRY]
    assert [(s.files, s.skipped) for s in second_images] == [(2, True), (1, False)]
    assert _paths(rows) == ["A/a.png", "A/b.png", "B/b.png"]
