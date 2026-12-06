"""F-034, R-007: VOC importer must refuse a sidecar under a read-only input root before writing."""

import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.voc_import import VocImportSettings, import_voc


def test_sidecar_in_input_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "voc"
    sets = source / "ImageSets" / "Main"
    sets.mkdir(parents=True)
    (source / "JPEGImages").mkdir()
    (source / "JPEGImages" / "one.jpg").write_bytes(b"synthetic jpeg")
    (sets / "train.txt").write_text("one\n", encoding="utf-8")
    (sets / "alpha_train.txt").write_text("one 1\n", encoding="utf-8")
    (tmp_path / "crawl").mkdir()
    s = VocImportSettings(
        "voc",
        "gold",
        "crawl/labels.parquet",
        "JPEGImages",
        "Annotations",
        "ImageSets/Main",
        "train",
        ".jpg",
        "class_files",
        1,
        1,
        0.0,
        1,
        1,
        60,
        5,
        "info.txt",
        "utf-8",
        "|",
        (("input.sources[0].root", "crawl"),),
    )
    with pytest.raises(GroundTruthConfigError):
        import_voc(s, tmp_path)
    assert not list((tmp_path / "crawl").iterdir())


def test_sidecar_in_voc_source_is_refused(tmp_path: Path) -> None:
    (tmp_path / "voc").mkdir()
    s = VocImportSettings(
        "voc",
        "gold",
        "voc/labels.parquet",
        "JPEGImages",
        "Annotations",
        "ImageSets/Main",
        "train",
        ".jpg",
        "class_files",
        1,
        1,
        0.0,
        1,
        1,
        60,
        5,
        "info.txt",
        "utf-8",
        "|",
        (),
    )
    with pytest.raises(GroundTruthConfigError, match="read-only"):
        import_voc(s, tmp_path)
    assert list((tmp_path / "voc").iterdir()) == []


def _settings() -> VocImportSettings:
    return VocImportSettings(
        "voc",
        "gold",
        "labels.parquet",
        "JPEGImages",
        "Annotations",
        "ImageSets/Main",
        "train",
        ".jpg",
        "class_files",
        1,
        1,
        0.0,
        1,
        1,
        60,
        5,
        "info.txt",
        "utf-8",
        "|",
        (),
    )


def _source(root: Path) -> None:
    sets = root / "voc" / "ImageSets" / "Main"
    sets.mkdir(parents=True)
    (root / "voc" / "JPEGImages").mkdir()
    (root / "voc" / "JPEGImages" / "one.jpg").write_bytes(b"synthetic jpeg")
    (sets / "train.txt").write_text("one\n", encoding="utf-8")
    (sets / "alpha_train.txt").write_text("one 1\n", encoding="utf-8")


@pytest.mark.parametrize("sidecar", [False, True])
def test_voc_protects_configured_info_root(tmp_path: Path, sidecar: bool) -> None:
    _source(tmp_path)
    (tmp_path / "info").mkdir()
    settings = replace(_settings(), protected=(("input.sources[0].info_root", "info"),))
    settings = (
        replace(settings, labels_file="info/labels.parquet")
        if sidecar
        else replace(settings, target_root="info/gold")
    )
    with pytest.raises(GroundTruthConfigError, match="info_root"):
        import_voc(settings, tmp_path)
    assert not list((tmp_path / "info").iterdir())


def test_voc_refuses_child_junction_outside_target(tmp_path: Path) -> None:
    _source(tmp_path)
    (tmp_path / "gold").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "gold" / "alpha"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"directory symlink unavailable: {exc}")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    with pytest.raises(GroundTruthConfigError, match="resolves outside target_root"):
        import_voc(_settings(), tmp_path)
    assert not list(outside.iterdir())
