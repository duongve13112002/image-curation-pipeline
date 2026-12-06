"""T-CANDEXT: the profile keys `ground_truth.gold_labels`, `ground_truth.voc_import` and `fit.external_validation`. All three are
optional (a profile that names none loads as before); a non-default value loads and reaches its reader; a bad, missing or
unknown one is refused with its key. The example profile documents them in comments (two of them need files or settings the
example cannot hold)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.fit.cv_settings import CvSettings
from curation.fit.external import ExternalSettings
from curation.ground_truth import GroundTruthSettings
from curation.ground_truth.config import FolderModeSettings
from curation.ground_truth.voc_import import VocImportSettings
from curation.profile import thaw
from profile_helpers import REPO, has_problem, load_data, problems_of, set_path

LABELS, VOC, EXT = "ground_truth.gold_labels", "ground_truth.voc_import", "fit.external_validation"
VOC_BLOCK: dict[str, Any] = {
    "source_root": "data/datasets/x/extract",
    "target_root": "data/datasets/x/gold",
    "labels_file": "data/datasets/x/labels.parquet",
    "images_dir": "Images",
    "annotations_dir": "Notes",
    "image_sets_dir": "Sets/Main",
    "image_set": "train",
    "image_suffix": ".png",
    "label_source": "xml",
    "classes": 7,
    "images_per_class": 40,
    "multi_label_fraction": 0.25,
    "seed": 11,
    "workers": 3,
    "timeout_s": 60,
}


def test_the_example_names_none_of_the_keys_and_loads_as_before(root: Path, ready: dict[str, Any]) -> None:
    assert problems_of(root, ready, "fit") == []
    values = thaw(load_data(root, ready, "fit").values)
    assert "gold_labels" not in values["ground_truth"] and "voc_import" not in values["ground_truth"]
    assert "external_validation" not in values["fit"]
    assert (
        GroundTruthSettings.from_values(
            values["ground_truth"], values["input"]["folder_mode"]
        ).gold_labels_file
        is None
    )


def test_the_example_documents_the_three_keys_in_comments() -> None:
    text = (REPO / "configs" / "curation.example.yaml").read_text(encoding="utf-8")
    for needle in ("gold_labels: {file:", "voc_import: {source_root:", "external_validation: {calibrator:"):
        assert f"#   {needle}" in text


def test_non_default_values_load_and_reach_their_readers(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, LABELS, {"file": "data/datasets/x/other.parquet"})
    set_path(ready, VOC, VOC_BLOCK)
    set_path(ready, "fit.confirm_scope", "folds")
    set_path(ready, "fit.folds", {"k": 4, "min_confirming_folds": 3})
    set_path(ready, "fit.replicated_rows", "once")
    set_path(ready, EXT, {"calibrator": "frozen.json"})
    assert problems_of(root, ready, "fit") == []
    values = thaw(load_data(root, ready, "fit").values)
    gt = GroundTruthSettings.from_values(values["ground_truth"], values["input"]["folder_mode"])
    assert gt.gold_labels_file == "data/datasets/x/other.parquet"
    voc = VocImportSettings.from_values(
        values, FolderModeSettings.from_values(values["input"]["folder_mode"])
    )
    assert (
        voc.classes,
        voc.images_per_class,
        voc.multi_label_fraction,
        voc.seed,
        voc.workers,
        voc.label_source,
    ) == (
        7,
        40,
        0.25,
        11,
        3,
        "xml",
    )
    assert (voc.images_dir, voc.image_set, voc.image_suffix) == ("Images", "train", ".png")
    assert ExternalSettings.from_values(values).calibrator == "frozen.json"
    assert CvSettings.from_values(values).replicated_rows == "once"


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (f"{LABELS}.file", "../x.parquet"),
        (f"{LABELS}.file", 3),
        (f"{VOC}.classes", 0),
        (f"{VOC}.images_per_class", 0),
        (f"{VOC}.multi_label_fraction", 1.5),
        (f"{VOC}.seed", -1),
        (f"{VOC}.workers", 0),
        (f"{VOC}.label_source", "json"),
        (f"{VOC}.source_root", "../outside"),
        (f"{VOC}.labels_file", "/abs/x.parquet"),
        (f"{EXT}.calibrator", "a/b.json"),
        (f"{EXT}.calibrator", ""),
    ],
)
def test_a_bad_value_is_refused_with_its_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, LABELS, {"file": "data/x.parquet"})
    set_path(ready, VOC, VOC_BLOCK)
    set_path(ready, EXT, {"calibrator": "frozen.json"})
    set_path(ready, path, value)
    assert has_problem(problems_of(root, ready, "fit"), path)


@pytest.mark.parametrize(
    ("block", "missing"),
    [(LABELS, "file"), (VOC, "seed"), (VOC, "classes"), (VOC, "workers"), (EXT, "calibrator")],
)
def test_a_missing_key_of_a_block_is_refused(
    root: Path, ready: dict[str, Any], block: str, missing: str
) -> None:
    body = {LABELS: {"file": "data/x.parquet"}, VOC: dict(VOC_BLOCK), EXT: {"calibrator": "c.json"}}[block]
    del body[missing]
    set_path(ready, block, body)
    assert has_problem(problems_of(root, ready, "fit"), f"{block}.{missing}")


def test_an_unknown_key_in_a_block_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, VOC, {**VOC_BLOCK, "extra": 1})
    assert has_problem(problems_of(root, ready, "fit"), f"{VOC}.extra")
