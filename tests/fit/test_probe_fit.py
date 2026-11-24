"""T-032 probe fit (R-004, R-007) on seeded synthetic rows (LABELLED DOUBLES of routed own pairs with gold labels; no stage
ran, no model was called): the real Platt + ECE gate and the per-class cut rules, the refusals that keep a sentinel, the
overlay fragment, and the `probe_calibrator.v0` round trip with its refusals. Every number is a test value."""

from __future__ import annotations

import json
import random
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from cal_helpers import cal_settings

from curation.fit.probe import ProbeRow, _overlay, fit_probe
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.probe.calibrator import build_doc, parse_doc
from curation.probe.errors import ProbeCalibratorError
from curation.probe.settings import ProbeSettings

KEYS = {
    f"{base}.{cls}{leaf}"
    for cls in ("healthy", "unhealthy")
    for base, leaf in (
        ("router.probe.absent", ".p_own_max"),
        ("router.probe.absent", ".p_probe_max"),
        ("decision.probe.doubt_p_max", ""),
        ("decision.probe.confirm_p_min", ""),
    )
}


def world(seed: int = 4, n: int = 120, gap: float = 2.5) -> list[ProbeRow]:
    """Present images score high on both signals, absent ones low, with overlap; the test split repeats dev (so a dev
    cut is confirmed exactly: the rule is tested, not the luck of a draw)."""
    rng = random.Random(seed)
    dev: list[ProbeRow] = []
    for healthy in (True, False):
        for i in range(n):
            label = i % 3 != 0
            mu = gap if label else -gap
            p_own = min(1.0, max(0.0, rng.gauss(0.7 if label else 0.3, 0.15)))
            dev.append(
                ProbeRow("s", f"{healthy}/{i}.jpg", "dev", label, healthy, 1, p_own, rng.gauss(mu, 1.0))
            )
    return dev + [replace(r, split="test", relative_path="t/" + r.relative_path) for r in dev]


def test_fit_writes_every_cut_on_an_overlapping_world_and_they_load() -> None:
    fit = fit_probe(world(n=300, gap=1.0), cal_settings(), false_flag_budget=0.05)
    assert fit.calibration["status"] == FITTED and fit.a is not None and fit.a > 0
    assert {r.status for r in fit.results} == {FITTED}, [(r.name, r.status, r.reason) for r in fit.results]
    assert set(fit.values) == KEYS and all(0.0 <= v <= 1.0 for v in fit.values.values())
    for cls in ("healthy", "unhealthy"):
        assert (
            fit.values[f"decision.probe.doubt_p_max.{cls}"]
            < fit.values[f"decision.probe.confirm_p_min.{cls}"]
        )
    # the written cuts load: the settings refuse doubt >= confirm, so an overlap would fail the next run
    cuts = {
        u: {c: fit.values[f"decision.probe.{u}.{c}"] for c in ("healthy", "unhealthy")}
        for u in ("doubt_p_max", "confirm_p_min")
    }
    from curation.probe.settings import DecisionProbe

    loaded = DecisionProbe.from_values({"concepts": {"probe": _probe_values()}, "decision": {"probe": cuts}})
    assert (
        loaded is not None
        and loaded.confirm_p_min.unhealthy == fit.values["decision.probe.confirm_p_min.unhealthy"]
    )
    text = _overlay(fit.values, "run-1")
    assert text.startswith("# T-032 probe fit run-1") and "confirm_p_min:" in text and "p_probe_max:" in text


def test_confirm_is_fitted_only_above_the_doubt_cut() -> None:
    """Separable world: B's cut already flags every absent image, so above it no absent row is left to measure C's
    precision on: C keeps its sentinel (inert) instead of a cut at or below B's, which the settings refuse."""
    fit = fit_probe(world(), cal_settings(), false_flag_budget=0.05)
    status = {r.name: r.status for r in fit.results}
    assert status["probe_doubt_healthy"] == FITTED and status["probe_confirm_healthy"] == NOT_RUN
    assert not any(k.startswith("decision.probe.confirm_p_min") for k in fit.values)


def test_a_failed_calibration_writes_no_cut() -> None:
    noise = [replace(r, logit=random.Random(i).gauss(0, 1)) for i, r in enumerate(world())]
    fit = fit_probe(noise, cal_settings(**{"fit.calibration.ece_max": 1e-6}), false_flag_budget=0.05)
    assert fit.calibration["status"] == UNCONFIRMED and fit.results == [] and fit.values == {}


def test_too_few_rows_keep_every_sentinel() -> None:
    fit = fit_probe(world(n=6), cal_settings(), false_flag_budget=0.05)
    assert fit.calibration["status"] == NOT_RUN and fit.values == {}


def _few_above(cls: str, top_dev: int, top_test: int) -> list[ProbeRow]:
    """Per split: `top` present rows at the top (the only cut reaching precision 0.99), then 40 absent rows, then 40 present
    rows at the bottom, so both classes clear a floor of 30 while the chosen cut rests on `top` items only (step 5's C
    unhealthy shape: 0.997 on 11 test items). The test top rows are packed inside the dev top span, so all `top_test` of
    them sit at or above the dev cut. The logit doubles as the probability (`p_of` below)."""
    healthy = cls == "healthy"
    rows: list[ProbeRow] = []
    for split, top, step in (("dev", top_dev, 1e-4), ("test", top_test, (top_dev - 1) * 1e-4 / top_test)):
        values = [(0.99 - i * step, True) for i in range(top)]
        values += [(0.5 - i * 1e-3, False) for i in range(40)] + [(0.05 - i * 1e-4, True) for i in range(40)]
        rows += [
            ProbeRow("s", f"{split}/{i}.jpg", split, y, healthy, 1, 0.5, v) for i, (v, y) in enumerate(values)
        ]
    return rows


@pytest.mark.parametrize("cls", ["healthy", "unhealthy"])
@pytest.mark.parametrize(
    ("top_dev", "top_test", "floor", "expected"),
    [
        # the step 5 case: a cut on fewer items than the floor (fails on the checkpoint 2 bytes)
        (10, 10, 30, UNCONFIRMED),
        (10, 10, 10, FITTED),  # at the floor, on both splits (a non-default override of the key)
        (12, 10, 11, UNCONFIRMED),  # dev clears the floor, test does not
        (10, 12, 11, UNCONFIRMED),  # test clears the floor, dev does not
    ],
)
def test_confirm_cut_needs_the_item_floor_past_the_cut(
    cls: str, top_dev: int, top_test: int, floor: int, expected: str
) -> None:
    from curation.fit.probe import _confirm

    s = cal_settings(**{"ground_truth.min_items_per_class": floor, "router.precision_target": 0.99})
    got = _confirm(_few_above(cls, top_dev, top_test), cls, s, lambda r: r.logit, None)
    assert got.status == expected, got.reason
    key = f"decision.probe.confirm_p_min.{cls}"
    if expected == FITTED:
        assert got.values == {key: pytest.approx(0.99 - (top_dev - 1) * 1e-4)}
    else:
        assert got.values == {} and "ground_truth.min_items_per_class" in got.reason
        assert (got.counts["dev_at_or_above_cut"], got.counts["test_at_or_above_cut"]) == (top_dev, top_test)


@pytest.mark.parametrize("bad", [0, -1, 2.5, True, "30", None])
def test_the_item_floor_key_refuses_a_bad_value(bad: object) -> None:
    from curation.fit.errors import FitConfigError

    with pytest.raises(FitConfigError, match="ground_truth.min_items_per_class"):
        cal_settings(**{"ground_truth.min_items_per_class": bad})


def test_multi_keyword_rows_never_fit_use_a() -> None:
    rows = [replace(r, n_keywords=2) for r in world()]
    fit = fit_probe(rows, cal_settings(), false_flag_budget=0.05)
    absent = [r for r in fit.results if r.name.startswith("probe_absent_")]
    assert absent and all(r.status == NOT_RUN for r in absent)
    assert not any(k.startswith("router.probe") for k in fit.values)


def _probe_values(**kw: object) -> dict[str, object]:
    stages = str(Path(__file__).resolve().parents[1] / "stages")  # `probe_values`, the shared test values
    if stages not in sys.path:
        sys.path.insert(0, stages)
    from probe_values import probe_values

    return probe_values(enabled=True, **kw)


def _probe(**kw: object) -> ProbeSettings:
    return ProbeSettings.from_values({"concepts": {"probe": _probe_values(**kw)}})


def test_calibrator_round_trip_and_refusals() -> None:
    probe = _probe()
    doc = json.loads(json.dumps(build_doc(1.5, -0.25, model_id="m1", probe=probe, evidence={"run_id": "r"})))
    from jsonschema import Draft202012Validator

    schema_path = Path(__file__).resolve().parents[2] / "contracts/schemas/probe_calibrator.v0.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(doc)  # the writer's document matches the contract
    cal = parse_doc(doc, probe, model_id="m1")
    mid = cal.p(0.25 / 1.5)
    assert cal.p(None) is None and mid is not None and abs(mid - 0.5) < 1e-12
    assert (cal.a, cal.b) == (1.5, -0.25)
    with pytest.raises(ProbeCalibratorError, match="embedding model"):
        parse_doc(doc, probe, model_id="m2")
    with pytest.raises(ProbeCalibratorError, match="other concepts.probe settings"):
        parse_doc(doc, _probe(l2=0.5), model_id="m1")
    assert parse_doc(doc, _probe(compute="gpu", concept_block=9), model_id="m1") == cal  # not results
    with pytest.raises(ProbeCalibratorError, match="sha256"):
        parse_doc({**doc, "a": 2.0}, probe, model_id="m1")
    with pytest.raises(ProbeCalibratorError, match="members"):
        parse_doc({**doc, "extra": 1}, probe, model_id="m1")
    bad = build_doc(-1.0, 0.0, model_id="m1", probe=probe, evidence={})
    with pytest.raises(ProbeCalibratorError, match="a above 0"):
        parse_doc(bad, probe, model_id="m1")
