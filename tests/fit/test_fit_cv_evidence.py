"""T-FITCV fix round 1, R3: a folds result goes through `write_report`, the fit record the loader reads and the overlay.

The router fit is real (tiny synthetic rows, `cv_helpers`); `write_report`, `check_overlay`, `write_overlay` and
`load_profile` are the real ones. The record is checked for what the loader and a reader depend on: it parses, it keeps
the new fields (`counts.folds`, `counts.replicated_rows`, the `cv_folds_router` table), it stays shallow and small, and a
resume round trip loses nothing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world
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
    got = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    assert got == {
        "curve_router.candidate.parquet": "b2f5326a03b1ceb162cc51bf4d43ea2645d13f641fa9a347d0957fa0ceaa4dca",
        "curve_router.keyword_present.parquet": "8b2e6abdc4562f58d502bf277cc298371c180f3b5c005296dd014d590215db78",
        "curve_router.present.parquet": "254d7bf8dbe158ef3df547aa19d6ae9f094c03eb7ddbc115cd3b01ff3044cb6c",
        "fit_evidence.md": "d5e0d0b7421f2c65821fc3a9bde50dd3e1ccdd99b7637aaf5db413737882c7d9",
        "fit_result.json": "91048ddab6e43df364ff495c6ac83492ef78f861c4be9b0b3e4f5361017f611d",
        "reliability_router_concept_test.parquet": "5e83e8148f077754d28c01fd57fee7533103e7570bc9e18a4ec021202404c7c0",
        "reliability_router_keyword_test.parquet": "23c8ed2d141ffe97ca6a4e20e553f164ee388ca0f72ee9a6e522d152db7329de",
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
