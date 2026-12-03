"""T-VLMCAL fix round 1 (reviews 1), the fit side: F4 the fit adopts a VLM file only with an entry for every mode S7 expects;
F5 artifact names compare up to case and every fit reserves the collection file; G2 the collect writer never replaces a
foreign file. Pure fits over seeded rows (`cal_helpers`); 0 VLM calls."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from cal_helpers import ROLES, cal_settings, vlm_world
from test_fit_collect import GROUPS, _vlm

from curation.fit.artifacts import check_names
from curation.fit.collect import write_collect_file
from curation.fit.errors import FitError
from curation.fit.result import FITTED, FitResult
from curation.fit.vlm import fit_vlm
from curation.storage.base import write_bytes
from curation.vlm.stage_calibration import load_calibration
from fit_helpers import fit_open_store

BOTH = ("score_first_token", "structured_answer")  # what `expected_modes_of` gives a `probe` backend


def test_the_fit_adopts_no_file_without_an_entry_for_every_expected_mode() -> None:
    """F4: a `probe` backend may answer in either mode; answers in one mode only adopt nothing (S7 would refuse it)."""
    roles = {k: replace(r, answer_modes=BOTH) for k, r in ROLES.items()}
    cal = {r.name: r for r in fit_vlm(cal_settings(router=False), vlm_world(), roles, {})}["vlm.calibration"]
    assert not cal.adopted and "structured_answer" in cal.reason and "expects answers in" in cal.reason
    single = {r.name: r for r in fit_vlm(cal_settings(router=False), vlm_world(), ROLES, {})}[
        "vlm.calibration"
    ]
    assert single.adopted


def _result(name: str, artifact: str) -> FitResult:
    return FitResult(name, FITTED, "x", values={f"{name}.artifact": artifact}, artifacts={artifact: {}})


def test_artifact_names_compare_up_to_case_and_every_fit_reserves_the_collection_file() -> None:
    """F5: a case-only variant of the collection file or of another adopted artifact is refused; a router-only fit
    knows the collection file name."""
    collect = cast(Any, SimpleNamespace(vlm_collection_artifact="collect.json"))
    with pytest.raises(FitError, match="equal up to case"):
        check_names([_result("router.calibrator", "Collect.json")], collect)
    with pytest.raises(FitError, match="written by both"):
        check_names([_result("a", "x.json"), _result("b", "X.JSON")], collect)
    check_names([_result("a", "x.json"), _result("b", "y.json")], collect)
    s = cal_settings(router=True, vlm=False)
    assert s.vlm_collection_artifact
    with pytest.raises(FitError, match="calibration_artifact"):
        check_names([_result("router.calibrator", s.vlm_collection_artifact.upper())], s)


def test_collect_artifact_never_replaces_a_foreign_file_or_a_case_variant(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: an existing router head is never overwritten; a case-only variant of fit.vlm_artifact is refused; an existing
    collection file is rewritten (a role or backend change)."""
    monkeypatch.setattr("curation.fit.collect.request_identity", lambda _: "sha256:" + "1" * 64)
    store = fit_open_store(project, "fix1-g2")
    try:
        head = b'{"schema": "router_calibrator.v0"}'
        write_bytes(store.backend, "router_head.json", head)
        with pytest.raises(FitError, match="not a VLM collection file"):
            write_collect_file(store, _vlm(), "router_head.json", "vlm_fitted.json", GROUPS)
        assert store.backend.read("router_head.json") == head
        with pytest.raises(FitError, match="equal up to case"):
            write_collect_file(store, _vlm(), "VLM_Fitted.json", "vlm_fitted.json", GROUPS)
        write_collect_file(store, _vlm(), "collect.json", "vlm_fitted.json", GROUPS)
        write_collect_file(store, _vlm(mode="structured_answer"), "collect.json", "vlm_fitted.json", GROUPS)
        assert load_calibration(store, "collect.json").collect
    finally:
        store.close("fix1-g2")
