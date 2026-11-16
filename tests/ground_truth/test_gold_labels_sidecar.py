"""T-CANDEXT: the gold-label sidecar (`ground_truth.gold_labels.file`). A present tag joins `known_present_tags`, an unknown tag
`unknown_tags` (never a negative, R-007), an absent tag changes nothing; another file changes the truth; a bad file, a path
outside the project or a tag gold does not know is refused; without the key every hash is the one built before."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from gt_helpers import settings_of
from test_gt_config import baseline_only, run

from curation.ground_truth.build import build_context
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.gold import scan_gold
from curation.ground_truth.gold_labels import (
    ImageLabels,
    check_against_gold,
    labels_table,
    merge_tags,
    parse_rows,
    read_gold_labels,
)
from curation.storage import Storage

SIDECAR = "side/labels.parquet"
XE = "Xe/01.jpg"  # an image of folder Xe (keyword "xe"); other folders: "núi", "cây"


def write_sidecar(project: Path, rows: list[tuple[str, str, int]], rel: str = SIDECAR) -> None:
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(labels_table(rows), path)


def labelled(project: Path, store: Storage, rel: str | None) -> dict[str, dict[str, Any]]:
    block = {"file": rel} if rel is not None else None
    values = baseline_only(**({"gold_labels": block} if block else {}))
    result = run(project, store, values)["gold_baseline"][0]
    return {r["source_occurrence_id"]["relative_path"]: r for r in result[1].labels}


# ---- the parser ---------------------------------------------------------------------------------------------------------
def test_rows_become_present_and_unknown_tags_and_absent_rows_are_dropped() -> None:
    got = parse_rows(
        [("a/1.jpg", "x", 1), ("a/1.jpg", "y", 0), ("a/1.jpg", "z", -1), ("b/2.jpg", "x", -1)], "t"
    )
    assert got == {"a/1.jpg": ImageLabels(("x",), ("y",))}


@pytest.mark.parametrize(
    ("row", "text"),
    [
        (("a", "x", 2), "not one of"),
        (("a", "x", True), "not one of"),
        (("a", "x", 1.0), "not one of"),
        (("a", "", 1), "empty"),
        (("", "x", 1), "empty"),
        ((None, "x", 1), "empty"),
    ],
)
def test_a_bad_row_is_refused(row: tuple[Any, Any, Any], text: str) -> None:
    with pytest.raises(GroundTruthConfigError, match=text):
        parse_rows([row], "t")


def test_a_tag_listed_twice_for_an_image_is_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="twice"):
        parse_rows([("a", "x", 1), ("a", "x", 0)], "t")


def test_a_known_present_tag_is_never_also_unknown() -> None:
    assert merge_tags(("k",), ("u",), ImageLabels(("u",), ("k", "v"))) == (("k", "u"), ("v",))
    assert merge_tags(("k",), ("u",), None) == (("k",), ("u",))


# ---- the file -----------------------------------------------------------------------------------------------------------
def test_a_missing_file_is_refused(project: Path) -> None:
    with pytest.raises(GroundTruthConfigError, match="does not exist"):
        read_gold_labels(project, SIDECAR)


def test_a_path_that_resolves_outside_the_project_is_refused(project: Path) -> None:
    with pytest.raises(GroundTruthConfigError, match="outside the project root"):
        read_gold_labels(project, "../elsewhere.parquet")


def test_a_file_that_is_not_the_sidecar_table_is_refused(project: Path) -> None:
    (project / "side").mkdir()
    (project / SIDECAR).write_bytes(b"not parquet")
    with pytest.raises(GroundTruthConfigError, match="not a Parquet table"):
        read_gold_labels(project, SIDECAR)
    buf = io.BytesIO()
    pq.write_table(pa.table({"relative_path": ["a"], "tag": ["x"]}), buf)
    (project / SIDECAR).write_bytes(buf.getvalue())
    with pytest.raises(GroundTruthConfigError, match="needs a column 'label'"):
        read_gold_labels(project, SIDECAR)


def test_a_path_or_tag_gold_does_not_know_is_refused(project: Path) -> None:
    gold = scan_gold(project / "gold", (), settings_of(baseline_only()).folder_mode)
    check_against_gold({XE: ImageLabels(("núi",), ("cây",))}, gold, "t")
    with pytest.raises(GroundTruthConfigError, match="not an image of the gold set"):
        check_against_gold({"Xe/missing.jpg": ImageLabels(("núi",), ())}, gold, "t")
    with pytest.raises(GroundTruthConfigError, match="not a keyword of any gold folder"):
        check_against_gold({XE: ImageLabels(("nonexistent",), ())}, gold, "t")
    with pytest.raises(GroundTruthConfigError, match="its own folder's keyword"):
        check_against_gold({XE: ImageLabels((), ("xe",))}, gold, "t")


# ---- the build ----------------------------------------------------------------------------------------------------------
def test_the_sidecar_reaches_the_answer_key_and_another_file_changes_it(
    project: Path, store: Storage
) -> None:
    plain = labelled(project, store, None)[XE]
    assert plain["known_present_tags"] == ["xe"] and plain["unknown_tags"] == []
    write_sidecar(project, [(XE, "núi", 1), (XE, "cây", 0), (XE, "biển", -1)])
    row = labelled(project, store, SIDECAR)[XE]
    assert row["known_present_tags"] == ["xe", "núi"]  # present beside the folder's own keyword
    assert row["unknown_tags"] == ["cây"]  # difficult or unjudged: unknown, never absent
    assert row["expected_tags"] == plain["expected_tags"]  # the folder's expectation does not move
    write_sidecar(project, [(XE, "cây", 1)], "side/other.parquet")
    other = labelled(project, store, "side/other.parquet")[XE]
    assert other["known_present_tags"] == ["xe", "cây"] and other["unknown_tags"] == []


def test_a_sidecar_names_the_scenario_it_changes_and_no_sidecar_changes_nothing(project: Path) -> None:
    plain = settings_of(baseline_only())
    with_file = settings_of(baseline_only(gold_labels={"file": SIDECAR}))
    assert plain.gold_labels_file is None and with_file.gold_labels_file == SIDECAR
    assert plain.stage_hash("gold_baseline") == plain.stage_hash("gold_baseline", None, None)
    assert with_file.stage_hash("gold_baseline", None, "sha256:a") != plain.stage_hash("gold_baseline")
    assert with_file.stage_hash("gold_baseline", None, "sha256:a") != with_file.stage_hash(
        "gold_baseline", None, "sha256:b"
    )


def test_a_bad_sidecar_stops_the_build_before_any_write(project: Path) -> None:
    write_sidecar(project, [("Xe/nope.jpg", "núi", 1)])
    settings = settings_of(baseline_only(gold_labels={"file": SIDECAR}))
    gold = scan_gold(project / "gold", (), settings.folder_mode)
    with pytest.raises(GroundTruthConfigError, match="not an image of the gold set"):
        build_context(settings, gold, project)
    assert not (project / "data" / "gt").exists()


@pytest.mark.parametrize(
    ("block", "text"),
    [
        ({"file": "/abs/x.parquet"}, "project-relative"),
        ({"file": "../x.parquet"}, "project-relative"),
        ({"file": "a\\b.parquet"}, "project-relative"),
        ({"file": ""}, "gold_labels.file"),
        ({"file": 3}, "gold_labels.file"),
        ({}, "gold_labels.file: missing"),
        ({"file": "x", "other": 1}, "unknown key"),
    ],
)
def test_a_bad_gold_labels_block_is_refused_with_its_key(block: dict[str, Any], text: str) -> None:
    with pytest.raises(GroundTruthConfigError, match=text):
        settings_of(baseline_only(gold_labels=block))
