"""T-022b fix round 1: the shard hash covers every value the calibration settings read, the artifact names reach the
overlay, `fit.calibration.ece_max` is the user's choice, and only the user's gold rows are labels (R-031, R-004, R-007)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from cal_helpers import ROLES, cal_settings, cal_values, router_world, vlm_world
from test_fit_cal_fits import INFO, _file, _label, world_inputs
from test_fit_profile import local

from curation.fit.cal_settings import CalSettings
from curation.fit.intervals import METHODS
from curation.fit.overlay import MARKER
from curation.fit.pairs import truth_of
from curation.fit.router import fit_router
from curation.fit.run import run_experiments
from curation.fit.vlm import fit_vlm
from curation.profile import ProfileError, load_profile
from fit_helpers import fit_open_store, fit_settings

# These helper values are not inputs to calibration fits: request kinds select S7 collection, whose stored calls are read.
NOT_READ = {"decision.review_budget_fraction", "vlm.stage.request_kinds"}


def _leaves(tree: dict[str, Any], prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in tree.items():
        path = f"{prefix}{key}"
        out.extend(_leaves(value, path + ".") if isinstance(value, dict) else [path])
    return out


def _other(dotted: str, value: Any) -> Any:
    if dotted == "fit.confirm":
        return "ci_lower"
    if dotted == "ground_truth.intervals.method":
        return next(m for m in METHODS if m != value)
    if dotted == "fit.keyword_labels.cross_concept_rows":  # an enum: any other text is refused
        return "drop" if value == "keep" else "keep"
    if dotted == "fit.vlm_label_exclusions.file":  # T-KWREFIT: null (none) -> a named table
        return "kw_exclusions"
    if dotted == "fit.vlm_runs":  # a list that may not be empty: add a second run instead of removing one
        return [*value, {"id": "extra", "data_root": "data/other", "chunk_set": None}]
    if isinstance(value, bool):  # T-REFINFO B5: `router.candidates.reference_ann`
        return not value
    if isinstance(value, list):
        return value[:-1]
    if isinstance(value, str):
        return value + "x"
    if isinstance(value, float):
        return value / 2
    return value + 1


LEAVES = [p for p in _leaves(cal_values()) if p not in NOT_READ]


@pytest.mark.parametrize("dotted", LEAVES)
def test_every_value_the_settings_read_changes_the_hashed_view(dotted: str) -> None:
    current: Any = cal_values()
    for part in dotted.split("."):
        current = current[part]
    # decision 292: the ANN toggle is read only with `router.reference` (true without it is refused), so both sides
    # hold a labelled test block for that key
    block: dict[str, Any] = {}
    if dotted == "router.candidates.reference_ann":
        block = {"router.reference": {"features": ["z", "ref_max_z"], "artifact": "router_ref.json"}}
    if dotted == "fit.vlm_label_exclusions.file":  # a named table is joined through the keyword comparison
        block = {
            "input": {"folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": True}}}
        }
    changed = cal_settings(**{dotted: _other(dotted, current)}, **block)
    assert changed.view() != cal_settings(**block).view(), f"{dotted} is read but not hashed"


def test_the_view_holds_every_field_and_nothing_else() -> None:
    s = cal_settings()
    # T-LABELFIX: the two user-verdict fields enter the view (as `user_verdicts`) only when a table is named, so a profile
    # without verdicts keeps its stage hashes (test_labelfix_verdicts pins both cases)
    # T-REFINFO B5: `reference_ann` enters only when true (a profile with it off keeps its fit stage hashes)
    # T-REFFALLBACK: the two `router.reference` fields enter (as `reference`) only with the block, for the same reason
    # T-VLMHELD: the two held VLM band fields enter only when a band key is held (test_fit_vlmheld pins both cases)
    optional = {
        "user_verdicts_file",
        "keyword_compare",
        "vlm_label_exclusions_file",  # T-KWREFIT: as `vlm_label_exclusions`, only when a table is named
        "reference_ann",
        "reference_features",
        "reference_artifact",
        "held_vlm",
        "held_vlm_problems",
    }
    assert set(s.view()) == {f.name for f in dataclasses.fields(CalSettings)} - optional
    assert {"router_artifact", "vlm_artifact"} <= set(s.view())
    for f in dataclasses.fields(CalSettings):  # a view that skipped one field would leave its change unhashed
        if f.name in optional:
            continue
        v = getattr(s, f.name)
        assert (list(v) if isinstance(v, tuple) else v) == s.view()[f.name]


def test_a_renamed_artifact_recomputes_both_shards_and_the_overlay_values_name_the_new_files(
    project: Path,
) -> None:
    store = fit_open_store(project)
    try:
        run_experiments(store, fit_settings(), world_inputs(), cal_settings=cal_settings())
        renamed = cal_settings(
            **{
                "router.calibrator.artifact": "other_router.json",
                "fit.vlm_artifact": "other_vlm.json",  # the fit's output; vlm.stage.calibration_artifact is the read side
            }
        )
        results, resumed = run_experiments(store, fit_settings(), world_inputs(), cal_settings=renamed)
        assert resumed == []  # both shards recompute (they used to resume and write under the old names)
        written = {name for r in results for name in r.artifacts}
        assert written == {"other_router.json", "other_vlm.json"}
        values = {k: v for r in results for k, v in r.values.items()}
        assert values["router.calibrator.artifact"] == "other_router.json"
        assert values["vlm.stage.calibration_artifact"] == "other_vlm.json"
    finally:
        store.close("run-1")


def test_both_artifact_keys_are_adopted_values_of_the_fitted_block() -> None:
    router = {r.name: r for r in fit_router(cal_settings(vlm=False), router_world(), INFO)}
    assert router["router.calibrator"].values["router.calibrator.artifact"] == "router_cal.json"
    vlm = fit_vlm(cal_settings(router=False), vlm_world(), ROLES, {})
    assert (
        vlm[0].values["vlm.stage.calibration_artifact"] == "vlm_fitted.json"
    )  # the overlay points S7 at the fit's file


# ---- fit.calibration.ece_max: the user's acceptance bound -------------------------------------------------------------
def test_the_main_example_holds_the_sentinel_and_the_dev_fitted_file_sets_the_number(
    project: Path, configs: Path
) -> None:
    main_cfg = load_profile("configs/curation.example.yaml", project_root=project)
    assert any(
        s.path == "fit.calibration.ece_max" and s.name == "design_required" for s in main_cfg.sentinels
    )
    fitted = load_profile("configs/curation.dev.fitted.yaml", project_root=project)
    assert fitted.get("fit.calibration.ece_max") == 0.05
    text = (configs / "curation.dev.fitted.yaml").read_text(encoding="utf-8")
    header = text.split(MARKER, 1)[0]
    assert "PM decision pending user review" in header.split("ece_max")[0].rsplit("Dev smoke value", 1)[-1]


def test_the_fit_mode_refuses_the_ece_sentinel_with_its_key_path(project: Path, configs: Path) -> None:
    path = local(configs, "fit:\n  calibration:\n    ece_max: design_required\n")
    with pytest.raises(ProfileError, match=r"fit\.calibration\.ece_max"):
        load_profile(path, project_root=project, mode="fit")
    ok = local(configs, "fit:\n  calibration:\n    ece_max: 0.1\n")
    assert load_profile(ok, project_root=project).get("fit.calibration.ece_max") == 0.1


# ---- R-007: only the user's gold rows are labels -----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "value"),
    [("annotator", "teacher-model"), ("annotator", "other-person"), ("tier", "silver"), ("tier", "bronze")],
)
def test_a_row_of_another_annotator_or_tier_is_never_a_label(field: str, value: str) -> None:
    row = _label("a", ["dog"])
    files = [_file("a", "ca")]
    assert sorted(truth_of("s", [row], files)[0]) == ["ca"]  # the unchanged row is a label
    truth, counts = truth_of("s", [{**row, field: value}], files)
    assert truth == {} and counts.get("images", 0) == 0
