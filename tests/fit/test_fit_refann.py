"""T-REFINFO B5, revised by decision 292 (T-REFFALLBACK): the fit's settings read `router.candidates.reference_ann`
and `router.reference` (router fit only) and refuse what S6 refuses: a reference feature in `router.calibrator.features`,
the ANN toggle without the reference block."""

from __future__ import annotations

from typing import Any

import pytest
from cal_helpers import cal_settings, cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError

# labelled test block (decision 292); the cuts are test values the fit does not read
BLOCK = {
    "features": ["z", "ref_max_z"],
    "artifact": "router_ref.json",
    "present_p_min": "fit_from_gt",
    "absent_p_max": "fit_from_gt",
    "absent_proto_cos_max": "fit_from_gt",
    "candidate_p_min": "fit_from_gt",
}


def test_override() -> None:
    # decision 292: the toggle needs the block
    s = cal_settings(**{"router.candidates.reference_ann": True, "router.reference": dict(BLOCK)})
    assert s.reference_ann is True and s.reference_features == ("z", "ref_max_z")
    assert s.reference_artifact == "router_ref.json"
    assert cal_settings().reference_ann is False and cal_settings().reference_features is None


@pytest.mark.parametrize("bad", [None, "true", 1])
def test_refused(bad: Any) -> None:
    with pytest.raises(FitConfigError, match="reference_ann"):
        cal_settings(**{"router.candidates.reference_ann": bad})


def test_router_only() -> None:
    values = cal_values()
    del values["router"]["candidates"]
    with pytest.raises(FitConfigError, match="router.candidates"):
        CalSettings.from_values(values, router=True, vlm=False)
    assert CalSettings.from_values(values, router=False, vlm=True).reference_ann is None


def test_indicator() -> None:
    # decision 292 replaces B5's indicator rule
    with pytest.raises(FitConfigError, match="router.reference.features"):
        cal_settings(**{"router.calibrator.features": ["z", "ref_topm_z"]})
    with pytest.raises(FitConfigError, match="router.reference"):
        cal_settings(**{"router.candidates.reference_ann": True})
    with pytest.raises(FitConfigError, match="at least one"):
        cal_settings(**{"router.reference": {**BLOCK, "features": ["z"]}})
    with pytest.raises(FitConfigError, match="must differ"):
        cal_settings(**{"router.reference": {**BLOCK, "artifact": cal_settings().router_artifact}})
    with pytest.raises(FitConfigError, match="router.reference.features"):
        cal_settings(**{"router.reference": {**BLOCK, "features": ["z", "has_references"]}})


def test_the_reference_head_is_fitted_on_reference_rows_only_and_the_old_artifact_stays() -> None:
    """Decision 292: the no-reference results are those of a fit without the block, whatever the reference rows hold;
    the reference results are fitted on the `REFERENCE_HEAD` rows alone and carry `router.reference.*` keys."""
    from dataclasses import replace

    from cal_helpers import router_world

    from curation.fit.pairs import CONCEPT_HEAD, REFERENCE_HEAD
    from curation.fit.router import REFERENCE_NAMES, fit_router

    info = {"embedding_model_id": "emb-1"}
    off = cal_settings(vlm=False)
    world = router_world()
    # labelled test rows: the concept rows again as reference rows, with one extra (reference) feature
    ref_rows = [
        replace(r, head=REFERENCE_HEAD, features=(*r.features, r.features[0]))
        for r in world
        if r.head == CONCEPT_HEAD
    ]
    on = cal_settings(vlm=False, **{"router.reference": {**BLOCK, "features": [*off.features, "ref_max_z"]}})
    base = {r.name: r for r in fit_router(off, world, info)}
    got = {r.name: r for r in fit_router(on, [*world, *ref_rows], info)}
    for name, r in base.items():
        assert got[name] == r, name  # byte-identical no-reference results and artifact
    assert set(got) - set(base) == set(REFERENCE_NAMES)
    cal = got[REFERENCE_NAMES[0]]
    assert sum(cal.counts[k] for k in ("dev_present", "dev_absent", "test_present", "test_absent")) == len(
        ref_rows
    )
    if cal.adopted:
        doc = cal.artifacts["router_ref.json"]
        assert doc["schema"] == "router_reference_calibrator.v0" and doc["identity"]["reference_ann"] is False
        assert doc["heads"]["concept"]["features"] == [*off.features, "ref_max_z"]
    for r in got.values():
        if r.name in REFERENCE_NAMES:
            assert all(k.startswith("router.reference.") for k in r.values), r.values


def test_the_phase_2_scopes_refuse_the_reference_block() -> None:
    from pathlib import Path
    from types import SimpleNamespace

    from curation.fit.combine import run_combine
    from curation.fit.errors import FitError
    from curation.fit.external import load_frozen
    from curation.fit.router import fit_router

    s = cal_settings(vlm=False, **{"router.reference": dict(BLOCK)})
    folds = SimpleNamespace(replicated_rows="every", by_folds=True)  # labelled double of CvSettings
    with pytest.raises(FitError, match="T-REFFALLBACK-2"):
        fit_router(s, [], {"embedding_model_id": "m"}, folds)  # type: ignore[arg-type]
    with pytest.raises(FitError, match="T-REFFALLBACK-2"):
        load_frozen(None, s, "x.json", "m")
    config = SimpleNamespace(values={"router": {"reference": dict(BLOCK)}})  # labelled double of Config
    with pytest.raises(FitError, match="T-REFFALLBACK-2"):
        run_combine(
            config,
            None,
            project_root=Path("."),
            run_id="c",
            overlay=Path("o"),
            gold_run="g",
            external_run="e",
        )


def test_load_cal_inputs_keeps_only_the_reference_head_rows_of_the_reference_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-REFFALLBACK finish round (mutant M5): with the block on, the second `router_pairs` call adds only its
    `REFERENCE_HEAD` rows, and the first call is the references-off call (no reference rows, no ANN). The S3, GT and
    `router_pairs` inputs are TEST DOUBLES (`_loaded` of test_fit_keyword_labels)."""
    from pathlib import Path
    from types import SimpleNamespace

    from test_fit_keyword_labels import _Config, _loaded

    from curation.fit import cal_inputs
    from curation.fit.pairs import CONCEPT_HEAD, KEYWORD_HEAD, REFERENCE_HEAD

    _loaded(monkeypatch)
    calls: list[dict[str, Any]] = []
    plain = SimpleNamespace(head=CONCEPT_HEAD, tag="off")
    on = [SimpleNamespace(head=h, tag=f"on-{h}") for h in (CONCEPT_HEAD, REFERENCE_HEAD, KEYWORD_HEAD)]

    def pairs(*args: Any, **kw: Any) -> tuple[list[Any], dict[str, int]]:  # labelled double of `router_pairs`
        calls.append(kw)
        return (on if "reference_features" in kw else [plain]), {"pairs": 1}

    monkeypatch.setattr(cal_inputs, "router_pairs", pairs)
    s = cal_settings(vlm=False, **{"router.reference": dict(BLOCK)})
    data = cal_inputs.load_cal_inputs(None, _Config(), Path("."), ["s"], s, router=True, vlm=False)
    got: list[Any] = list(data.pairs or [])  # the doubles above, not PairRow
    assert [r.tag for r in got] == ["off", f"on-{REFERENCE_HEAD}"]
    assert not {"reference_rows", "reference_ann", "reference_features"} & set(calls[0])
    assert calls[1]["reference_features"] == s.reference_features and len(calls) == 2
    assert data.info["calibration"]["router_pairs"]["s"]["reference_pairs"] == 1
