"""T-032 D1 build (decisions 514, 516; R-001, R-004, R-006): test (b) of `tasks/active/T-032.md` "### 3. Recommended: D1".

A replay pin through the profile path (`DecisionSettings.from_values` -> `replay_decisions`, nothing written): an own
concept in band `uncertain` is removed (`NO_MATCH`) only when the calibrated VLM answer is at or below
`decision.vlm_absent_p_max` and the router score at or below `router.absent_p_max`, both fitted. One signal low, the
router cut at its `fit_from_gt` sentinel, the VLM cut at its `[SAFE]` extreme 0.0, or an asked candidate left in doubt
keeps the image in doubt (review here). LABELLED DOUBLE: `MemInputs` (plain tables); 0 VLM calls."""

from __future__ import annotations

from typing import Any

import pytest
from s8_helpers import route_row, routing_table, set_in, settings, values, vlm_row, world

from curation.decision.run import replay_decisions
from curation.profile.sentinels import Sentinel

# test-only values shaped like the D1 per-signal dev cuts of the T-032 Step 0 (section 2: q <= 0.35, p_own <= 0.5406)
VLM_CUT, ROUTER_CUT = 0.35, 0.5406
DOG2 = ("a", "dogs/2.jpg")


def _fitted(**over: Any) -> dict[str, Any]:
    v = set_in(values(), "decision.vlm_absent_p_max", over.get("vlm", VLM_CUT))
    return set_in(v, "router.absent_p_max", over.get("router", ROUTER_CUT))


def _decision(
    vals: dict[str, Any], q: float, p: float, *, candidate_q: float | None = None
) -> dict[str, Any]:
    """The replayed decision of `dogs/2.jpg` (cluster C4, own concept ("a", 1), band `uncertain`) with an own VLM answer
    `q` and router score `p`; `candidate_q` adds an asked candidate ("a", 2) with that calibrated answer."""
    w = world()
    rows = [r for r in w.routing_tables[0].to_pylist() if r["cluster_id"] != "C4"]
    cands = () if candidate_q is None else (("a", 2, 0.4),)
    rows.append(route_row("C4", "c4", "a", "dogs/2.jpg", "uncertain", 1, p=p, candidates=cands))
    w.routing_tables = [routing_table(rows)]
    w.vlm.append(vlm_row("C4", "c4", "own", "a", 1, p=q))
    if candidate_q is not None:
        w.vlm.append(vlm_row("C4", "c4", "candidate", "a", 2, p=candidate_q))
    out = replay_decisions(settings(vals), w, {"own": None})["own"]
    got: list[dict[str, Any]] = [
        r
        for r in out.to_pylist()
        if (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]) == DOG2
    ]
    assert len(got) == 1
    return got[0]


@pytest.mark.parametrize(
    ("q", "p", "outcome"),
    [
        (0.30, 0.50, "no_match"),  # both signals low
        (VLM_CUT, ROUTER_CUT, "no_match"),  # both at their cut: `<=`
        (0.30, 0.60, "review"),  # the VLM alone
        (0.50, 0.50, "review"),  # the router alone
        (0.36, ROUTER_CUT, "review"),  # just above the VLM cut
        (VLM_CUT, 0.5407, "review"),  # just above the router cut
    ],
)
def test_b_uncertain_band_is_removed_only_when_both_fitted_signals_are_low(
    q: float, p: float, outcome: str
) -> None:
    d = _decision(_fitted(), q, p)
    assert d["outcome"] == outcome
    assert list(d["reasons"]) == (["NO_MATCH"] if outcome == "no_match" else ["UNCERTAIN_CONCEPT"])


def test_b_a_sentinel_or_extreme_cut_keeps_the_pair_inert() -> None:
    sentinel = _fitted(router=Sentinel("fit_from_gt"))
    assert settings(sentinel).router_absent_p_max is None
    # router cut unfitted: the VLM no is one signal
    assert _decision(sentinel, 0.0, 0.0)["outcome"] == "review"
    # VLM cut at its [SAFE] extreme
    assert _decision(_fitted(vlm=0.0), 0.01, 0.0)["outcome"] == "review"
    # router cut at its [SAFE] extreme
    assert _decision(_fitted(router=0.0), 0.0, 0.01)["outcome"] == "review"


def test_zero_is_a_reachable_cut_not_off_and_only_the_sentinel_is_inert() -> None:
    """Step 4 (R-001): a fitted isotonic map outputs exactly 0.0 (the c-cal own map for raw <= 0.04, its candidate map
    for raw <= 0.80), so a cut of 0.0 is a live cut, never "off". Only `fit_from_gt` makes a cut inert: the router cut
    (`router.absent_p_max` -> None) and the candidate cuts (-> None); `decision.vlm_absent_p_max` has no sentinel in
    decide, so the own pair is inert only through the router cut."""
    # the VLM cut at 0.0 meets a map output of 0.0: with a fitted router cut, the image is removed
    assert _decision(_fitted(vlm=0.0), 0.0, 0.50)["outcome"] == "no_match"
    # the router cut at 0.0 meets a router score of 0.0: the same
    assert _decision(_fitted(router=0.0), 0.30, 0.0)["outcome"] == "no_match"
    # the router sentinel: inert whatever both signals say
    assert _decision(_fitted(vlm=0.0, router=Sentinel("fit_from_gt")), 0.0, 0.0)["outcome"] == "review"
    # candidate cut at 0.0 with a candidate answer of 0.0: the candidate is a `no`, so it no longer blocks
    zero = set_in(_fitted(), "decision.vlm_candidate_absent_p_max", 0.0)
    assert _decision(zero, 0.30, 0.50, candidate_q=0.0)["outcome"] == "no_match"
    # candidate cuts at their sentinel: the answer stays doubt and blocks the removal
    unfit = set_in(zero, "decision.vlm_candidate_absent_p_max", Sentinel("fit_from_gt"))
    unfit = set_in(unfit, "decision.vlm_candidate_present_p_min", Sentinel("fit_from_gt"))
    assert settings(unfit).vlm_candidate_absent_p_max is None
    assert _decision(unfit, 0.30, 0.50, candidate_q=0.0)["outcome"] == "review"


def test_the_e2elarge_extremes_are_live_cuts_as_their_comment_says() -> None:
    """Step 5b (option B, PM decision pending user review): the `[SAFE]` extremes of `configs/curation.dev.e2elarge.yaml`
    (decision 1.0 / 0.0 / 1.0 / 0.0, router absent 0.0) are live cuts at an exact map output. A change to option (A)
    (`fit_from_gt` read as "this answer does not decide") must update this pin and that comment on purpose."""
    v = values()
    for key, cut in (
        ("decision.vlm_present_p_min", 1.0),
        ("decision.vlm_absent_p_max", 0.0),
        ("decision.vlm_candidate_present_p_min", 1.0),
        ("decision.vlm_candidate_absent_p_max", 0.0),
        ("router.absent_p_max", 0.0),
    ):
        v = set_in(v, key, cut)
    # an own answer calibrated to exactly 1.0 turns doubt into keep (policy.py:401)
    assert _decision(v, 1.0, 0.5)["outcome"] == "keep"
    # an own answer of exactly 0.0 removes nothing while the router score is above 0.0 (policy.py:409)
    assert _decision(v, 0.0, 0.01)["outcome"] == "review"
    # a candidate answer of exactly 0.0 is a "no" (policy.py:375): it does not block; 0.01 is doubt and blocks (:584)
    assert _decision(v, 0.0, 0.0, candidate_q=0.0)["outcome"] == "no_match"
    assert _decision(v, 0.0, 0.0, candidate_q=0.01)["outcome"] == "review"


def test_b_an_asked_candidate_left_in_doubt_blocks_the_removal() -> None:
    """`policy.py:584`: both own signals low, but the candidate's answer lies between its cuts (0.3, 0.7): doubt."""
    assert _decision(_fitted(), 0.30, 0.50, candidate_q=0.5)["outcome"] == "review"
    # a candidate `no` does not block
    assert _decision(_fitted(), 0.30, 0.50, candidate_q=0.1)["outcome"] == "no_match"
