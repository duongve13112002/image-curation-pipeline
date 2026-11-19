"""The scorer on a synthetic manifest: joins, metrics, intervals and the plain statements of failure (decision 363)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.e2elarge.__main__ import main
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.score import join, load_targets, metrics, score
from experiments.e2elarge.spec import SpecError, spec_from_mapping
from experiments.e2elarge.tiny_corpus import make_project, tiny_values

TARGETS = Path(__file__).with_name("score.example.yaml")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("s")
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    build_corpus(spec, log=lambda s: None)
    labels_path = spec.output_root / "label_table.parquet"
    rows = pq.read_table(labels_path).to_pylist()
    manifest: list[dict[str, Any]] = []
    held = [r for r in rows if r["split"] == "held_out"]
    wrong = [r for r in held if r["expected_outcome"] == "keep"][:2]
    absent = [r for r in held if r["expected_outcome"] == "keep"][2:5]
    for i, r in enumerate(rows):
        if r in absent:
            continue
        hard = r["expected_outcome"] in ("invalid", "non_image")
        remove = hard or r in wrong
        reasons = [r["hard_reason_expected"]] if hard else (["LOW_QUALITY"] if r in wrong else [])
        path = r["relative_path"] if i % 2 else r["relative_path_in_source"]  # both join forms
        manifest.append({"relative_path": path, "remove": remove, "tags": [] if remove else list(r["expected_tags"]),
                         "reasons": reasons, "uncertain": False, "outcome": "reject" if remove else "keep"})  # fmt: skip
    manifest.append(
        {
            "relative_path": "nowhere/else.jpg",
            "remove": False,
            "tags": [],
            "reasons": [],
            "uncertain": False,
            "outcome": "keep",
        }
    )
    mpath = root / "manifest.parquet"
    pq.write_table(pa.Table.from_pylist(manifest), mpath)
    return {
        "root": root,
        "labels": labels_path,
        "manifest": mpath,
        "rows": rows,
        "wrong": wrong,
        "absent": absent,
    }


def test_scores_the_held_out_split_and_states_every_failure(world: dict[str, Any], tmp_path: Path) -> None:
    out = tmp_path / "score"
    summary = score(world["labels"], world["manifest"], "held_out", out, TARGETS)
    held = [r for r in world["rows"] if r["split"] == "held_out"]
    assert summary["label_rows"] == len(held) and summary["scored"] == len(held) - len(world["absent"])
    assert summary["wrong_rejects"] == len(world["wrong"]) > 0
    table = pq.read_table(out / "score_metrics.parquet").to_pylist()
    overall = {r["metric"]: r for r in table if r["slice_kind"] == "overall"}
    rec = overall["kept_correct_recall"]
    assert (
        rec["status"] == "below_target"
        and rec["value"] < 1.0
        and rec["ci_low"] < rec["value"] < rec["ci_high"] + 1e-9
    )
    assert (
        overall["hard_defect_removed_any"]["value"] == 1.0
        and overall["hard_defect_removed_any"]["status"] == "meets_target"
    )
    assert overall["tag_exact_match"]["status"] == "no_target"
    kinds = {(r["slice_kind"], r["slice"]) for r in table}
    assert {
        ("seen_by_earlier_fits", "seen"),
        ("seen_by_earlier_fits", "unseen"),
        ("source", "web-folders"),
    } <= kinds
    assert any(k[0] == "edit_op" for k in kinds) and any(k[0] == "edit_count" for k in kinds)
    md = (out / "score_report.md").read_text(encoding="utf-8")
    for needle in ("Metrics below their target", "kept_correct_recall", "Wrong rejects", "LOW_QUALITY", "could not be scored",
                   "Not scorable from the manifest", "another split", "optimistic"):  # fmt: skip
        assert needle in md, needle
    assert "nowhere/else.jpg" in md  # the only manifest row that matches no label row at all
    assert world["wrong"][0]["relative_path"] in md
    unscored = pq.read_table(out / "unscored.parquet").to_pylist()
    assert len(unscored) >= len(world["absent"]) + 1
    wr = pq.read_table(out / "wrong_rejects.parquet").to_pylist()
    assert {w["relative_path"] for w in wr} == {r["relative_path"] for r in world["wrong"]}


def test_calibration_split_is_labelled_as_fit_data(world: dict[str, Any], tmp_path: Path) -> None:
    score(world["labels"], world["manifest"], "calibration", tmp_path, TARGETS)
    assert "fit data" in (tmp_path / "score_report.md").read_text(encoding="utf-8")


def test_cli_score_and_bad_split(world: dict[str, Any], tmp_path: Path) -> None:
    code = main(
        [
            "score",
            "--labels",
            str(world["labels"]),
            "--manifest",
            str(world["manifest"]),
            "--out",
            str(tmp_path / "o"),
        ]
    )
    assert code == 0 and (tmp_path / "o" / "score_summary.json").is_file()
    with pytest.raises(SpecError, match="split"):
        score(world["labels"], world["manifest"], "everything", tmp_path / "x", TARGETS)


def test_targets_file_is_validated(tmp_path: Path) -> None:
    bad = tmp_path / "t.yaml"
    bad.write_text(
        "confidence: 0.95\nmax_listed: 5\ntargets: {kept_correct_recall: 2.0, hard_defect_removed_any: 1.0}\n"
    )
    with pytest.raises(SpecError):
        load_targets(bad)
    assert load_targets(TARGETS)["targets"]["kept_correct_recall"] == 1.0


def test_join_reports_ambiguous_and_duplicate_rows() -> None:
    labels = [
        {"relative_path": "a/x.jpg", "relative_path_in_source": "x.jpg"},
        {"relative_path": "b/x.jpg", "relative_path_in_source": "x.jpg"},
        {"relative_path": "a/y.jpg", "relative_path_in_source": "y.jpg"},
    ]
    manifest = [
        {"relative_path": "x.jpg", "remove": False},
        {"relative_path": "a/y.jpg", "remove": False},
        {"relative_path": "a\\y.jpg", "remove": True},
    ]
    joined, stats = join(labels, manifest)
    assert [r["relative_path"] for r in joined] == ["a/y.jpg"]
    assert stats["manifest_ambiguous"] == ["x.jpg"] and stats["manifest_duplicates"] == ["a/y.jpg"]
    assert stats["label_rows_without_manifest_row"] == ["a/x.jpg", "b/x.jpg"]


def test_metrics_on_an_empty_slice_report_no_rows() -> None:
    m = metrics([])
    assert m["kept_correct_recall"] == (0, 0) and m["near_dup_group_all_removed"] == (0, 0)
