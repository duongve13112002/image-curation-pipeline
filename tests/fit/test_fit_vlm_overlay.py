"""T-VLMKINDS x T-CANDEXT (fix round 2, RR1): the VLM cuts of the overlay follow the calibration file the VLM fit writes
(`fit.vlm_artifact`) and S7 reads (`vlm.stage.calibration_artifact`, adopted by the fit). Real `fit_vlm` and `fit_router`
results over seeded labelled doubles (no stage ran, no model was called); the merge and the planned hashes are the real ones."""

from __future__ import annotations

from typing import Any

import pytest
from cal_helpers import ROLES, cal_settings, router_world, vlm_world

import curation.fit.overlay as fit_overlay
from curation.fit.artifacts import planned_artifact_hashes
from curation.fit.owned import VLM_ARTIFACT_KEY
from curation.fit.router import fit_router
from curation.fit.vlm import fit_vlm

REPORT_1, REPORT_2 = "evidence/fit/one/fit_evidence.md", "evidence/fit/two/fit_evidence.md"
SCENARIOS = ["sc-a"]
VLM_CUTS = [  # literal on purpose: a list derived from the table would follow a key dropped from it
    "decision.vlm_absent_p_max",
    "decision.vlm_candidate_absent_p_max",
    "decision.vlm_candidate_present_p_min",
    "decision.vlm_present_p_min",
    "vlm.keyword_verification.p_min",
]
FILE = "vlm_fitted.json"  # `fit.vlm_artifact` of `cal_helpers.cal_values`, never the collection file


def vlm_results(**world: Any) -> list[Any]:
    return fit_vlm(cal_settings(router=False), vlm_world(**world), ROLES, {})


def first_run(results: list[Any], run_id: str = "r1") -> tuple[fit_overlay.Previous, dict[str, str]]:
    """The overlay after a first run: its merged values and the record (owner, scenarios, hashes) the next run reads."""
    planned = planned_artifact_hashes(results, run_id, REPORT_1)
    merged = fit_overlay.merge(fit_overlay.Previous(), results, [REPORT_1], SCENARIOS, None, planned)
    owner = {k: r.name for r in results if r.adopted for k in r.values}
    previous = fit_overlay.Previous(
        merged.values,
        merged.source,
        owner,
        {REPORT_1: frozenset(SCENARIOS)},
        {REPORT_1: planned},
    )
    return previous, planned


def refit(previous: fit_overlay.Previous, results: list[Any], run_id: str) -> fit_overlay.Merged:
    planned = planned_artifact_hashes(results, run_id, REPORT_2)
    return fit_overlay.merge(previous, results, [REPORT_2], ["sc-b"], None, planned)


def test_the_vlm_fit_adopts_every_vlm_cut_and_the_table_binds_all_of_them_to_the_file_it_writes() -> None:
    results = vlm_results()
    adopted = {k for r in results if r.adopted for k in r.values}
    # the file name (the pointer) and the keyword form (a choice of how keywords are asked, not a probability) are no cuts
    cuts = adopted - {VLM_ARTIFACT_KEY, "vlm.keyword_verification.form"}
    assert cuts == set(VLM_CUTS)  # no cut the fit writes is missing from the table (the candidate pair was)
    assert {r.values[VLM_ARTIFACT_KEY] for r in results if VLM_ARTIFACT_KEY in r.values} == {FILE}
    assert set(planned_artifact_hashes(results, "r1", REPORT_1)) == {FILE}  # one file, the fit's own output


def test_a_vlm_refit_with_another_map_releases_every_vlm_cut_and_the_candidate_cuts_are_not_left_stale() -> (
    None
):
    previous, _ = first_run(vlm_results())
    assert set(VLM_CUTS) <= set(previous.values)
    # same run id and report: only the rows (so the maps) differ, so the new hash is the map's, not the run identity's
    changed = vlm_results(shift={"candidate": 0.08, "own": 0.05})
    merged = fit_overlay.merge(
        previous,
        [
            r for r in changed if r.name == "vlm.calibration"
        ],  # the map is rewritten; no cut is refitted in this run
        [REPORT_2],
        ["sc-b"],
        None,
        planned_artifact_hashes(changed, "r1", REPORT_1),
    )
    assert set(VLM_CUTS) <= set(merged.released)
    assert all(k not in merged.values for k in VLM_CUTS)
    assert all("never stands on another" in merged.released[k] for k in VLM_CUTS)


def test_a_vlm_refit_with_the_same_hash_keeps_every_vlm_cut() -> None:
    results = vlm_results()
    previous, planned = first_run(results)
    merged = fit_overlay.merge(
        previous,
        [r for r in results if r.name == "vlm.calibration"],
        [REPORT_2],
        ["sc-b"],
        None,
        planned,  # the same bytes under the same name
    )
    assert not set(VLM_CUTS) & set(merged.released)
    assert set(VLM_CUTS) <= set(merged.values)


def test_a_router_refit_leaves_the_vlm_cuts_alone() -> None:
    previous, _ = first_run(vlm_results())
    router = fit_router(cal_settings(vlm=False), router_world(), {"embedding_model_id": "emb-1"})
    assert any(r.artifacts for r in router)  # the router head is rewritten: its hash is in the planned hashes
    merged = refit(previous, router, "r2")
    assert set(VLM_CUTS) <= set(merged.values) and not set(VLM_CUTS) & set(merged.released)


@pytest.mark.parametrize("name", ["other_vlm_fitted.json"])
def test_a_new_fit_vlm_artifact_name_releases_the_cuts_fitted_on_the_old_file(name: str) -> None:
    previous, _ = first_run(vlm_results())
    other = fit_vlm(cal_settings(router=False, **{"fit.vlm_artifact": name}), vlm_world(), ROLES, {})
    merged = fit_overlay.merge(
        previous,
        [r for r in other if r.name == "vlm.calibration"],
        [REPORT_2],
        ["sc-b"],
        None,
        planned_artifact_hashes(other, "r1", REPORT_1),
    )
    assert set(VLM_CUTS) <= set(merged.released)
