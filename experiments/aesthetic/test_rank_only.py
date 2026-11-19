"""Rank-only evaluation switch (T-AESAADB part 2): profile validation, cut-free metrics and evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from experiments.aesthetic.evaluate_cli import evaluate_profile
from experiments.aesthetic.evidence import ImageScore, build_evidence
from experiments.aesthetic.flag_fit_cli import _fit_block
from experiments.aesthetic.metrics import evaluate, rank_metrics
from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.test_profile import _ready_profile

HERE = Path(__file__).parent
COMMIT = "fe81f56770c59cc09eb4b9359c90c55fe5eca74c"
PROPERTY = settings(derandomize=True, max_examples=100, deadline=None)


def _example_metrics() -> dict[str, Any]:
    entry = json.loads((HERE / "profile.rank-only.example.json").read_text(encoding="utf-8"))["metrics"]
    assert isinstance(entry, dict)
    return entry


def _profile(metrics: dict[str, Any]) -> dict[str, Any]:
    data = _ready_profile()
    data["metrics"] = metrics
    return data


def _load(tmp_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_profile(path, tmp_path)


def test_example_entry_loads_unchanged(tmp_path: Path) -> None:
    metrics = _load(tmp_path, _profile(_example_metrics()))["metrics"]
    assert metrics == _example_metrics()
    assert metrics["rank_only"] is True and metrics["label_source_commit"] == COMMIT


def test_rank_only_overrides_are_accepted(tmp_path: Path) -> None:
    other = {"rank_only": True, "evidence_label": "own label", "label_source_commit": "0" * 40}
    assert _load(tmp_path, _profile(other))["metrics"] == other


_REFUSALS: list[tuple[str, Any]] = [
    ("with_human_low_cut", lambda m: m.update(human_low_cut=2.0)),
    ("with_flag_cut", lambda m: m.update(flag_cut=3.0)),
    ("with_both_cuts", lambda m: m.update(human_low_cut=2.0, flag_cut=3.0)),
    ("with_sentinel", lambda m: m.update(flag_cut="fit_from_tune")),
    (
        "with_flag_fit_block",
        lambda m: m.update(
            flag_fit={
                "target_recall": 0.9,
                "fit_split": "tune",
                "report": "evidence/aesthetic/flag-fit.json",
                "max_flag_rate": 0.6,
                "sensitivity_targets": [],
            }
        ),
    ),
    ("false_switch", lambda m: m.update(rank_only=False)),
    ("text_switch", lambda m: m.update(rank_only="true")),
    ("int_switch", lambda m: m.update(rank_only=1)),
    ("missing_label", lambda m: m.pop("evidence_label")),
    ("blank_label", lambda m: m.update(evidence_label="  ")),
    ("sentinel_label", lambda m: m.update(evidence_label="pin_required")),
    ("missing_commit", lambda m: m.pop("label_source_commit")),
    ("short_commit", lambda m: m.update(label_source_commit=COMMIT[:39])),
    ("upper_commit", lambda m: m.update(label_source_commit=COMMIT.upper())),
    ("non_hex_commit", lambda m: m.update(label_source_commit="g" * 40)),
    ("number_commit", lambda m: m.update(label_source_commit=1)),
    ("extra_key", lambda m: m.update(extra=1)),
]


@pytest.mark.parametrize(("name", "mutate"), _REFUSALS, ids=[n for n, _ in _REFUSALS])
def test_rank_only_refusals(tmp_path: Path, name: str, mutate: Any) -> None:
    metrics = _example_metrics()
    mutate(metrics)
    # A cut or block is named explicitly, not left to the generic key-set error.
    expected = "rank_only refuses" if name.startswith("with_") else "metrics"
    with pytest.raises(ValueError, match=expected):
        _load(tmp_path, _profile(metrics))


@pytest.mark.parametrize(
    "metrics",
    [
        {"human_low_cut": 2.0, "flag_cut": 3.0, "evidence_label": "x"},
        {"human_low_cut": 2.0, "flag_cut": 3.0, "label_source_commit": COMMIT},
        {"evidence_label": "x", "label_source_commit": COMMIT},  # the switch is missing: no cuts at all
        {},
    ],
)
def test_label_or_nothing_without_the_switch_is_refused(tmp_path: Path, metrics: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="metrics"):
        _load(tmp_path, _profile(metrics))


def test_fit_flag_refuses_a_rank_only_profile() -> None:
    with pytest.raises(ValueError, match="fit_from_tune"):
        _fit_block({"metrics": _example_metrics()})


# Eighths, not arbitrary floats: `statistics.correlation` raises on denormal inputs whose squares underflow, an
# existing quirk of `metrics._correlation` that is outside this change.
_SCORE = st.integers(-8000, 8000).map(lambda value: value / 8)
_LISTS = st.lists(_SCORE, min_size=2, max_size=30)


@PROPERTY
@given(_LISTS, _LISTS, _SCORE, _SCORE)
def test_rank_metrics_equal_the_rank_fields_of_evaluate(
    human: list[float], predicted: list[float], low: float, flag: float
) -> None:
    size = min(len(human), len(predicted))
    human, predicted = human[:size], predicted[:size]
    full, rank = evaluate(human, predicted, human_low_cut=low, flag_cut=flag), rank_metrics(human, predicted)
    for name in ("pearson", "spearman", "pairwise_agreement", "comparable_pairs"):
        assert getattr(full, name) == getattr(rank, name)


def test_rank_metrics_validate_like_evaluate() -> None:
    with pytest.raises(ValueError, match="at least two"):
        rank_metrics([1.0], [1.0])
    with pytest.raises(ValueError, match="finite"):
        rank_metrics([1.0, float("nan")], [1.0, 2.0])
    assert rank_metrics([1, 2, 3], [3, 2, 1]).spearman == pytest.approx(-1)


_ROWS = [
    ImageScore("a", 1.0, 2.0, "x"),
    ImageScore("b", 2.0, 3.5, "x"),
    ImageScore("c", 3.0, 1.0, "y"),
    ImageScore("d", 4.0, 4.0, "y"),
]
_RUN: dict[str, Any] = {
    "candidate": "fixture",
    "leak": "no",
    "leak_source": "fixture",
    "elapsed_seconds": 2.0,
    "peak_vram_bytes": 0,
}


def test_rank_only_evidence_has_no_cut_figure() -> None:
    report = build_evidence(_ROWS, **_RUN, human_low_cut=None, flag_cut=None)
    assert set(report["metrics"]) == {"pearson", "spearman", "pairwise_agreement", "comparable_pairs"}
    assert report["metrics"]["comparable_pairs"] == 6
    assert set(report["group_metrics"]["x"]) == set(report["metrics"])
    assert "human_low_cut" not in json.dumps(report) and "flagged" not in json.dumps(report)


def test_rank_only_evidence_with_one_scored_row_and_none() -> None:
    one = [ImageScore("a", 1.0, 2.0, "x"), ImageScore("b", 2.0, None, "x")]
    assert build_evidence(one, **_RUN, human_low_cut=None, flag_cut=None)["group_metrics"] == {"x": None}
    none = [ImageScore("a", 1.0, None, "x")]
    assert build_evidence(none, **_RUN, human_low_cut=None, flag_cut=None)["metrics"] is None


@pytest.mark.parametrize(("low", "flag"), [(None, 1.0), (1.0, None)])
def test_one_cut_without_the_other_is_refused(low: float | None, flag: float | None) -> None:
    with pytest.raises(ValueError, match="both cuts or neither"):
        build_evidence(_ROWS, **_RUN, human_low_cut=low, flag_cut=flag)


def test_cut_evidence_keeps_the_cut_figures() -> None:
    report = build_evidence(_ROWS, **_RUN, human_low_cut=1.5, flag_cut=2.5)
    assert report["metrics"]["flagged"] == 2 and "low_flag_recall" in report["group_metrics"]["x"]


def _evaluate(tmp_path: Path, metrics: dict[str, Any], *, split: str = "test") -> dict[str, Any]:
    (tmp_path / "evidence" / "aesthetic").mkdir(parents=True)
    source, profile_path, dataset = (
        tmp_path / n for n in ("scores.parquet", "profile.json", "dataset.parquet")
    )
    profile_path.write_text("{}", encoding="utf-8")
    rows = [
        {"identity": row.identity, "human": row.human, "predicted": row.predicted, "group": row.group}
        for row in _ROWS
    ]
    run = {
        **_RUN,
        "profile_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "artifact_sha256": {"model:m": "a" * 64},
        "input_sha256": "b" * 64,
        "parse_failures": 0,
        "unscored_images": 0,
        "warnings": [],
    }
    table = pa.Table.from_pylist(rows).replace_schema_metadata({b"aesthetic_run": json.dumps(run).encode()})
    pq.write_table(table, source)
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "identity": r["identity"],
                    "relative_path": f"{r['identity']}.jpg",
                    "score": r["human"],
                    "group": r["group"],
                    "split": split,
                }
                for r in rows
            ]
        ),
        dataset,
    )
    profile: dict[str, Any] = {
        "paths": {
            "score_table": source,
            "dataset_table": dataset,
            "evidence_report": tmp_path / "evidence/aesthetic/out.json",
        },
        "download": {"chunk_bytes": 19},
        "metrics": metrics,
        "artifacts": [{"category": "model", "id": "m", "sha256": "a" * 64}],
    }
    output = evaluate_profile(profile, tmp_path, profile_path)
    report: dict[str, Any] = json.loads(output.read_text(encoding="utf-8"))
    assert report.pop("score_table_sha256") == hashlib.sha256(source.read_bytes()).hexdigest()
    return report


def test_evaluate_rank_only_writes_label_commit_and_not_applicable_cuts(tmp_path: Path) -> None:
    report = _evaluate(tmp_path, _example_metrics())
    assert report["cut_metrics"] == "not_applicable"
    assert report["evidence_label"] == _example_metrics()["evidence_label"]
    assert report["label_source_commit"] == COMMIT
    assert set(report["metrics"]) == {"pearson", "spearman", "pairwise_agreement", "comparable_pairs"}
    assert "flag_fit" not in report


def test_evaluate_rank_only_keeps_the_test_split_subset_check(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="test split"):
        _evaluate(tmp_path, _example_metrics(), split="tune")


# Evidence JSON of the two-cut path at the base commit a10d84e (before this change), minus the file digest
# `score_table_sha256`; any byte difference means the TAD66K paths changed.
_CUT_GOLDEN = """{
  "candidate": "fixture",
  "leak": "no",
  "leak_source": "fixture",
  "image_count": 4,
  "scored_count": 4,
  "unscored_count": 0,
  "wall_seconds_per_image": 0.5,
  "peak_vram_bytes": 0,
  "metrics": {
    "pearson": 0.3281650616569468,
    "spearman": 0.4,
    "pairwise_agreement": 0.6666666666666666,
    "comparable_pairs": 6,
    "low_flag_precision": 0.5,
    "low_flag_recall": 1.0,
    "flagged": 2,
    "human_low": 1
  },
  "group_metrics": {
    "x": {
      "pearson": 1.0,
      "spearman": 1.0,
      "pairwise_agreement": 1.0,
      "comparable_pairs": 1,
      "low_flag_precision": 1.0,
      "low_flag_recall": 1.0,
      "flagged": 1,
      "human_low": 1
    },
    "y": {
      "pearson": 1.0,
      "spearman": 1.0,
      "pairwise_agreement": 1.0,
      "comparable_pairs": 1,
      "low_flag_precision": 0.0,
      "low_flag_recall": null,
      "flagged": 1,
      "human_low": 0
    }
  },
  "group_audit_method": "per supplied attribute or theme; descriptive, not a demographic inference",
  "score_input_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "parse_failures": 0,
  "reported_unscored_images": 0,
  "warnings": [],
  "artifact_hash_scope": "declared manifest pins; artifact files not verified by evaluation",
  "profile_sha256": "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a",
  "artifact_sha256": {
    "model:m": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }
}
"""


def test_two_cut_evaluate_evidence_bytes_are_unchanged(tmp_path: Path) -> None:
    report = _evaluate(tmp_path, {"human_low_cut": 1.5, "flag_cut": 2.5})
    assert json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n" == _CUT_GOLDEN
