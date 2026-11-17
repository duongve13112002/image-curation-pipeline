"""T-FITCV fix round 1, R3: a folds result goes through `write_report`, the fit record the loader reads and the overlay.

The router fit is real (tiny synthetic rows, `cv_helpers`); `write_report`, `check_overlay`, `write_overlay` and
`load_profile` are the real ones. The record is checked for what the loader and a reader depend on: it parses, it keeps
the new fields (`counts.folds`, `counts.replicated_rows`, the `cv_folds_router` table), it stays shallow and small, and a
resume round trip loses nothing.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world
from report_pin import report_hash
from test_fit_run import DEV_EMBEDDING, fit_settings

from curation.fit.evidence import REPORT_JSON, REPORT_MD, report_dir, write_report
from curation.fit.overlay import check_overlay, write_overlay
from curation.fit.result import FITTED, FitResult
from curation.fit.router import NAMES, fit_router
from curation.profile import load_profile, thaw
from curation.profile.rules import FIT_RECORD_MAX_BYTES

RUN = "r-folds"
SCENARIOS = ["sc-a", "sc-b"]
INFO: dict[str, Any] = {
    "scenarios": dict.fromkeys(SCENARIOS, "gold_baseline"),
    "embedding_model": DEV_EMBEDDING,
}
MAX_RECORD_DEPTH = (
    10  # the record nests about 7 levels; a deeper one is a new shape to review, not a limit to raise
)


def folds_results() -> list[FitResult]:
    """Folds scope, replicated rows counted once: the two fields the build added to the evidence."""
    rows = grouped_world()
    copies = [replace(r, scenario=f"s{j}") for j in range(2) for r in rows]
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})  # the ECE bound is not under test here
    return fit_router(s, copies, {"embedding_model_id": "model-x"}, cv_settings(3, 2, "once"))


def depth(node: Any) -> int:
    if isinstance(node, dict):
        return 1 + max((depth(v) for v in node.values()), default=0)
    if isinstance(node, list):
        return 1 + max((depth(v) for v in node), default=0)
    return 0


def written(project: Path, results: list[FitResult]) -> tuple[Path, dict[str, Any]]:
    directory = report_dir(project, "evidence/fit", RUN)
    bulk = report_dir(project, "runs/fit", RUN)
    write_report(
        directory,
        bulk,
        results,
        run_id=RUN,
        config_hash="sha256:" + "0" * 64,
        settings=fit_settings(),
        info=INFO,
        overlay="o",
        bulk=f"runs/fit/{RUN}",
    )
    return bulk, json.loads((directory / REPORT_JSON).read_text(encoding="utf-8"))


def test_a_folds_result_is_written_whole_into_the_record_and_the_bulk_tables(project: Path) -> None:
    results = folds_results()
    assert [r.name for r in results] == list(NAMES) and results[0].status == FITTED
    bulk, record = written(project, results)
    first = record["results"][0]["counts"]
    assert first["folds"]["folds"] == 3 and len(first["folds"]["table"]) == 3
    assert first["replicated_rows"]["rows_before"] == 2 * first["replicated_rows"]["rows_after"]
    assert record["results"][1]["counts"]["folds"]["pooled"]["n"] > 0
    # the per-fold rows are exported to Parquet as well, every fold of every result
    table = pq.read_table(bulk / "cv_folds_router.parquet").to_pylist()
    assert {r["name"] for r in table} == set(NAMES) and {r["fold"] for r in table} == {0, 1, 2}
    text = (project / "evidence" / "fit" / RUN / REPORT_MD).read_text(encoding="utf-8")
    assert "no untouched split remains" in text and "fit.replicated_rows is `once`" in text


def test_the_record_stays_shallow_small_and_survives_the_resume_round_trip(project: Path) -> None:
    results = folds_results()
    _, record = written(project, results)
    assert depth(record) <= MAX_RECORD_DEPTH
    size = (project / "evidence" / "fit" / RUN / REPORT_JSON).stat().st_size
    assert 0 < size < FIT_RECORD_MAX_BYTES
    # the resume record is `to_json(full=True)` read back by `from_json`: nothing of the folds fields is lost or reshaped
    for r in results:
        body = json.loads(json.dumps(r.to_json(full=True)))
        assert FitResult.from_json(body).to_json(full=True) == body
    assert (
        depth([r.to_json(full=True) for r in results]) <= MAX_RECORD_DEPTH + 2
    )  # the tables add one list level


def test_default_router_report_bytes_match_prechange_evidence(project: Path) -> None:
    info = {"embedding_model_id": "model-x", "embedding_model": DEV_EMBEDDING}
    settings = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})
    results = fit_router(settings, grouped_world(), info)
    paths = write_report(
        project / "evidence",
        project / "bulk",
        results,
        run_id="pin",
        config_hash="hash",
        settings=fit_settings(),
        info=info,
        overlay="overlay",
        bulk="bulk",
    )
    got = {p.name: report_hash(p) for p in paths}
    assert got == {
        # re-pinned by T-KWLEAK: the test world holds own wrong-folder rows now (the keyword files are byte-equal to before)
        "curve_router.candidate.parquet": "9d02a988f28826d1282f4b0f6138c489bae738bdeb2baf95e12133a05c251c4c",
        "curve_router.keyword_present.parquet": "daa244c5e146962b0e854414fb1083ae714e2fc4b63143411ff9a004d01af254",
        "curve_router.present.parquet": "b1e9dcd96371d4d10145e4af36f8adae2b730803a28e57caf3a2c06974a02716",
        # re-pinned by T-REFITFIX: the report gains `counts.keyword.cross_rows_not_fitted` and the own-population note;
        # every table file is byte-equal to before (this world holds no cross row)
        # re-pinned by T-ABSPOP: in this world `present` is unconfirmed, so `router.absent` was `not_run` ("present_p_min is
        # not fitted"); it is fitted on the own pairs now, so the report gains its result and `curve_router.absent.parquet`;
        # the other six files are byte-equal to before
        "curve_router.absent.parquet": "a63fdb0be477501804d1304538b8ca3861403e2fbe5328b61c28b451630a182a",
        # re-pinned by T-CANDKEYS: the report gains the sixth result `router.candidate_strong` and its curve file, and the
        # candidate result names its recall key (`router.candidate_recall_target`, 0.85 in this world); the other seven
        # table files are byte-equal to before
        "curve_router.candidate_strong.parquet": "d08bc347fbfda2db0b30d8164c3c0d565a0b919342dc9333f75d8030cdcd5ce8",
        # re-pinned by T-FFBUDGET (decision 298): only the header line naming the budgets; every other file is byte-equal
        "fit_evidence.md": "b05a28187e6b9067519445806e4be33a25342af02e6f287a54cc823d62dbc197",
        "fit_result.json": "91109417287929ce99f215aac2245b08027d734e53c93e711db1334ed3c78e0a",
        "reliability_router_concept_test.parquet": "5642eff09ebea2082a6363a1281e766ed5e9afb32fe6d5a030f6231de17e820c",
        "reliability_router_keyword_test.parquet": "d2e04a81e92330588f53b68e479d975c2b1b0b6b059492e061afeb44b67d3e96",
    }


def test_concept_provenance_keeps_record_depth_bounded(project: Path) -> None:
    info = {
        **INFO,
        "concept_labels": {
            "run_id": "r",
            "input_digest": "sha256:x",
            "min_judges": 2,
            "judges": [{"agent": "a", "model": "m", "family": "f"}],
            "by_role": {"candidate": {"mixed": 1}},
        },
    }
    directory = project / "evidence"
    write_report(
        directory,
        project / "bulk",
        folds_results(),
        run_id="r",
        config_hash="c",
        settings=fit_settings(),
        info=info,
        overlay="o",
        bulk="b",
    )
    record = json.loads((directory / REPORT_JSON).read_text(encoding="utf-8"))
    assert record["info"]["concept_labels"] == info["concept_labels"]
    assert depth(record) <= MAX_RECORD_DEPTH


def test_a_folds_result_binds_into_the_overlay_and_the_loader_checks_it_against_the_record(
    project: Path, unfitted: Path
) -> None:
    results = folds_results()
    adopted = {k: v for r in results if r.adopted for k, v in r.values.items()}
    assert "router.present_p_min" in adopted  # the folds confirmed at least the present cut on this world
    written(project, results)
    overlay = unfitted / "curation.dev.fitted.yaml"
    rel = f"evidence/fit/{RUN}/{REPORT_MD}"
    previous, _ = check_overlay(overlay, project, results, [rel], SCENARIOS)
    write_overlay(overlay, project, results, [rel], scenarios=SCENARIOS, previous=previous)
    loaded = thaw(load_profile(overlay, project_root=project).values)
    assert loaded["router"]["present_p_min"] == adopted["router.present_p_min"]
