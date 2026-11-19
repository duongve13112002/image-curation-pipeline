"""`fit-flag` and the `fit_from_tune` evaluate path on synthetic score tables (labelled test doubles)."""

import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.__main__ import main
from experiments.aesthetic.evaluate_cli import assert_scores_in_test_split
from experiments.aesthetic.flag_fit_cli import assert_scores_cover_tune_split, tune_score_table
from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.test_profile import _ready_profile

# 20 tune rows with human 1..20 (human_low_cut 5.5: five low rows) and these low predictions.
_TUNE_LOW_PREDICTED = [1.0, 2.0, 3.0, 4.0, 6.0]
_TEST = [("e0", 1.0, 3.0), ("e1", 2.0, 5.0), ("e2", 9.0, 4.0), ("e3", 10.0, 8.0)]


class Project:
    def __init__(self, root: Path, **flag_fit: Any) -> None:
        self.root = root
        (root / "evidence" / "aesthetic").mkdir(parents=True)
        (root / "data" / "aesthetic" / "state").mkdir(parents=True)
        data = _ready_profile()
        data["metrics"] = {
            "human_low_cut": 5.5,
            "flag_cut": "fit_from_tune",
            "flag_fit": {
                "target_recall": 0.8,
                "fit_split": "tune",
                "report": "evidence/aesthetic/flag-fit.json",
                "max_flag_rate": 0.6,
                "sensitivity_targets": [0.4, 1.0],
                **flag_fit,
            },
        }
        self.profile_path = root / "profile.json"
        self.profile_path.write_text(json.dumps(data), encoding="utf-8")
        self.profile = load_profile(self.profile_path, root)
        self.dataset = self.profile["paths"]["dataset_table"]
        self.tune_rows = [
            (f"t{i}", float(i + 1), _TUNE_LOW_PREDICTED[i] if i < 5 else 7.0 + i) for i in range(20)
        ]
        self.write_dataset()
        self.write_scores(tune_score_table(self.profile["paths"]["score_table"]), self.tune_rows)
        self.write_scores(self.profile["paths"]["score_table"], _TEST)

    def write_dataset(self, extra: list[tuple[str, float, str]] | None = None) -> None:
        rows = [(name, human, "tune") for name, human, _ in self.tune_rows]
        rows += [(name, human, "test") for name, human, _ in _TEST] + [("r0", 3.0, "train")]
        rows += extra or []
        table = pa.Table.from_pylist(
            [
                {"identity": n, "relative_path": n + ".jpg", "score": h, "split": s, "group": "g"}
                for n, h, s in rows
            ]
        )
        pq.write_table(table, self.dataset)

    def write_scores(self, path: Path, rows: Sequence[tuple[str, float, float | None]], **run: Any) -> None:
        provenance = {
            "candidate": "fixture",
            "leak": "unknown",
            "leak_source": "fixture",
            "elapsed_seconds": 1.0,
            "peak_vram_bytes": 0,
            "profile_sha256": hashlib.sha256(self.profile_path.read_bytes()).hexdigest(),
            "artifact_sha256": {f"{a['category']}:{a['id']}": a["sha256"] for a in self.profile["artifacts"]},
            "input_sha256": "c" * 64,
            "parse_failures": 0,
            "unscored_images": sum(p is None for _, _, p in rows),
            "warnings": [],
            **run,
        }
        table = pa.Table.from_pylist(
            [{"identity": n, "human": h, "predicted": p, "group": "g"} for n, h, p in rows],
            schema=pa.schema(
                [
                    ("identity", pa.string()),
                    ("human", pa.float64()),
                    ("predicted", pa.float64()),
                    ("group", pa.string()),
                ]
            ),
        )
        pq.write_table(
            table.replace_schema_metadata({b"aesthetic_run": json.dumps(provenance).encode()}), path
        )

    def run(self, command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Any:
        argv = ["aesthetic", "--project-root", str(self.root), "--profile", str(self.profile_path), command]
        monkeypatch.setattr(sys, "argv", argv)
        main()
        return json.loads(capsys.readouterr().out)

    @property
    def report(self) -> Path:
        return self.root / "evidence" / "aesthetic" / "flag-fit.json"


def test_fit_then_evaluate_reports_tune_and_test_figures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path)
    assert project.run("fit-flag", monkeypatch, capsys)["flag_fit"] == str(project.report)
    fit = json.loads(project.report.read_text(encoding="utf-8"))
    assert fit["flag_cut"] == 4.0 and fit["tune"]["rank"] == 4 and fit["tune"]["recall"] == 0.8
    assert fit["tune"]["flagged"] == 4 and fit["tune"]["flag_rate"] == 0.2 and fit["tune"]["precision"] == 1.0
    assert fit["profile_sha256"] == hashlib.sha256(project.profile_path.read_bytes()).hexdigest()
    by_target = {row["target_recall"]: row for row in fit["sensitivity"]}
    assert by_target[0.4]["cut"] == 2.0 and by_target[1.0]["cut"] == 6.0
    assert fit["dataset_sha256"] and fit["score_table_sha256"] and fit["caveats"]
    path = project.run("evaluate", monkeypatch, capsys)["evidence"]
    section = json.loads(Path(path).read_text(encoding="utf-8"))["flag_fit"]
    assert section["flag_cut"] == 4.0 and section["tune"] == fit["tune"]
    assert section["report_sha256"] == hashlib.sha256(project.report.read_bytes()).hexdigest()
    test = section["test"]  # humans 1, 2 are low; their predictions 3 and 5; cut 4 catches one
    assert (test["low_count"], test["caught_low"], test["recall"]) == (2, 1, 0.5)
    assert (test["flagged"], test["scored"], test["precision"], test["flag_rate"]) == (2, 4, 0.5, 0.5)
    assert test["recall_gap_to_target"] == pytest.approx(-0.3)
    assert 0.0 < test["recall_wilson95"][0] < 0.5 < test["recall_wilson95"][1] < 1.0


@pytest.mark.parametrize(("target", "cut"), [(0.4, 2.0), (0.8, 4.0), (1.0, 6.0)])
def test_target_override_changes_the_cut(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    target: float,
    cut: float,
) -> None:
    project = Project(tmp_path, target_recall=target, max_flag_rate=1.0)
    project.run("fit-flag", monkeypatch, capsys)
    assert json.loads(project.report.read_text(encoding="utf-8"))["flag_cut"] == cut


def test_report_path_override_is_written_and_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path, report="evidence/aesthetic/alt-fit.json")
    project.run("fit-flag", monkeypatch, capsys)
    assert (tmp_path / "evidence" / "aesthetic" / "alt-fit.json").is_file() and not project.report.exists()
    evidence = Path(project.run("evaluate", monkeypatch, capsys)["evidence"])
    assert json.loads(evidence.read_text(encoding="utf-8"))["flag_fit"]["flag_cut"] == 4.0


def test_ceiling_override_turns_an_accepted_fit_into_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path, max_flag_rate=0.1)  # the 0.8 cut flags 4 of 20 rows = 0.2
    with pytest.raises(ValueError, match="max_flag_rate"):
        project.run("fit-flag", monkeypatch, capsys)
    assert not project.report.exists()


def test_sensitivity_row_records_a_refusal_without_failing_the_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path, max_flag_rate=0.22)  # target 0.8 flags 0.20; target 1.0 flags 0.25
    project.run("fit-flag", monkeypatch, capsys)
    rows = {
        r["target_recall"]: r for r in json.loads(project.report.read_text(encoding="utf-8"))["sensitivity"]
    }
    assert "refused" in rows[1.0] and rows[0.4]["cut"] == 2.0


def test_fit_refuses_unscored_tune_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path)
    rows = [(n, h, None if n == "t0" else p) for n, h, p in project.tune_rows]
    project.write_scores(tune_score_table(project.profile["paths"]["score_table"]), rows)
    with pytest.raises(ValueError, match="unscored"):
        project.run("fit-flag", monkeypatch, capsys)


def test_fit_refuses_a_tune_table_that_is_not_exactly_the_tune_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path)
    tune_path = tune_score_table(project.profile["paths"]["score_table"])
    for rows, message in (
        (project.tune_rows[:-1], "exactly the tune split"),  # a tune row is missing
        (project.tune_rows + [_TEST[0]], "exactly the tune split"),  # a test row leaked in
        ([(n, h + 1 if n == "t0" else h, p) for n, h, p in project.tune_rows], "differ from the dataset"),
    ):
        project.write_scores(tune_path, rows)
        with pytest.raises(ValueError, match=message):
            project.run("fit-flag", monkeypatch, capsys)


def test_fit_refuses_stale_lineage_missing_table_and_fixed_cut_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path)
    tune_path = tune_score_table(project.profile["paths"]["score_table"])
    project.profile_path.write_text(project.profile_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="lineage"):
        project.run("fit-flag", monkeypatch, capsys)
    tune_path.unlink()
    with pytest.raises(ValueError, match="regular file"):
        project.run("fit-flag", monkeypatch, capsys)
    explicit = json.loads(project.profile_path.read_text(encoding="utf-8"))
    explicit["metrics"] = {"human_low_cut": 5.5, "flag_cut": 4.0}
    project.profile_path.write_text(json.dumps(explicit), encoding="utf-8")
    with pytest.raises(ValueError, match="fit_from_tune"):
        project.run("fit-flag", monkeypatch, capsys)


def test_evaluate_refuses_missing_or_mismatching_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = Project(tmp_path)
    with pytest.raises(ValueError, match="run fit-flag first"):
        project.run("evaluate", monkeypatch, capsys)
    project.run("fit-flag", monkeypatch, capsys)
    good = json.loads(project.report.read_text(encoding="utf-8"))
    for key, value, message in (
        ("profile_sha256", "d" * 64, "does not match"),
        ("candidate", "other", "does not match"),
        ("target_recall", 0.5, "does not match"),
        ("human_low_cut", 1.0, "does not match"),
        ("max_flag_rate", 0.9, "does not match"),
        ("artifact_sha256", {"model:x": "e" * 64}, "does not match"),
        ("flag_cut", "4.0", "cut is invalid"),
        ("extra", 1, "invalid shape"),
    ):
        project.report.write_text(json.dumps({**good, key: value}), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            project.run("evaluate", monkeypatch, capsys)
    project.report.write_text(
        json.dumps(good).replace('"flag_cut": 4.0', '"flag_cut": NaN'), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="not valid JSON"):
        project.run("evaluate", monkeypatch, capsys)


def test_evaluate_counts_an_unscored_test_row_out_of_the_fit_from_tune_figures_af_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """AF-4. An unscored test row is counted by the evidence and left out of the held-out recall and flag rate (a
    mutant that kept the `predicted is not None` filter out failed no test)."""
    project = Project(tmp_path)
    project.run("fit-flag", monkeypatch, capsys)
    rows = [(n, h, None if n == "e1" else p) for n, h, p in _TEST]  # e1 is a low row with no score
    project.write_scores(project.profile["paths"]["score_table"], rows)
    report = json.loads(Path(project.run("evaluate", monkeypatch, capsys)["evidence"]).read_text("utf-8"))
    test = report["flag_fit"]["test"]  # cut 4.0: only e0 (3.0) is low and scored; e2 (4.0) is flagged too
    assert (test["scored"], test["low_count"], test["caught_low"], test["flagged"]) == (3, 1, 1, 2)
    assert test["recall"] == 1.0 and test["flag_rate"] == pytest.approx(2 / 3) and test["precision"] == 0.5
    assert report["reported_unscored_images"] == 1 and report["unscored_count"] == 1


def test_evaluate_refuses_a_table_that_is_not_the_test_split_af_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """AF-2. A tune table copied over `paths.score_table` carries valid provenance but in-sample rows: `evaluate` must
    refuse it instead of reporting tune figures as held-out test figures."""
    project = Project(tmp_path)
    project.run("fit-flag", monkeypatch, capsys)
    score_path = project.profile["paths"]["score_table"]
    for rows, message in (
        (project.tune_rows, "not all in the test split"),  # the tune table copied over the test table
        (project.tune_rows[:3] + _TEST, "not all in the test split"),  # one tune row among test rows
        ([("r0", 3.0, 3.0)] + _TEST, "not all in the test split"),  # a train row
        ([(n, h + 1 if n == "e0" else h, p) for n, h, p in _TEST], "differ from the dataset"),
        (_TEST + [_TEST[0]], "unique and nonempty"),
        ([], "unique and nonempty"),
    ):
        project.write_scores(score_path, rows)
        with pytest.raises(ValueError, match=message):
            project.run("evaluate", monkeypatch, capsys)
    project.write_scores(score_path, _TEST[1:3])  # a sampled subset of the test split is a valid input
    assert json.loads(Path(project.run("evaluate", monkeypatch, capsys)["evidence"]).read_text("utf-8"))
    project.write_scores(score_path, _TEST)
    project.write_dataset(extra=[("x0", 1.0, "train")])  # the dataset changed after the fit: the cut is stale
    with pytest.raises(ValueError, match="different dataset table"):
        project.run("evaluate", monkeypatch, capsys)


def test_scored_test_split_check_is_one_isolated_function() -> None:
    dataset = [
        {"identity": "a", "score": 1.0, "split": "tune"},
        {"identity": "b", "score": 2.0, "split": "test"},
        {"identity": "c", "score": 3.0, "split": "test"},
    ]
    assert_scores_in_test_split([{"identity": "b", "human": 2.0}], dataset)
    for rows in (
        [],
        [{"identity": "a", "human": 1.0}],
        [{"identity": "b", "human": 9.0}],
        [{"identity": "b", "human": 2.0}] * 2,
    ):
        with pytest.raises(ValueError):
            assert_scores_in_test_split(rows, dataset)


def test_coverage_check_is_one_isolated_function() -> None:
    dataset = [
        {"identity": "a", "score": 1.0, "split": "tune"},
        {"identity": "b", "score": 2.0, "split": "test"},
    ]
    assert_scores_cover_tune_split([{"identity": "a", "human": 1.0}], dataset)
    for rows in ([], [{"identity": "b", "human": 2.0}], [{"identity": "a", "human": 1.0}] * 2):
        with pytest.raises(ValueError):
            assert_scores_cover_tune_split(rows, dataset)


def test_both_split_checks_refuse_an_identity_in_two_splits_e2() -> None:
    dataset = [
        {"identity": "a", "score": 1.0, "split": "tune"},
        {"identity": "a", "score": 1.0, "split": "test"},
        {"identity": "b", "score": 2.0, "split": "test"},
    ]
    with pytest.raises(ValueError, match="dataset identities must be unique"):
        assert_scores_in_test_split([{"identity": "a", "human": 1.0}], dataset)
    with pytest.raises(ValueError, match="dataset identities must be unique"):
        assert_scores_cover_tune_split([{"identity": "a", "human": 1.0}], dataset)
