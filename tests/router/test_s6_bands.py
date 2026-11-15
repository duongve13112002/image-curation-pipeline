"""The S6 band rule and the queue priority: pure functions of the probabilities and the profile (R-002), tested at and around
every edge with values taken from the settings, never retyped."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s6_helpers import s6_settings

from curation.profile.sentinels import Sentinel
from curation.router import ABSENT, PARTIAL, PRESENT, UNCERTAIN, Evidence, assign_band, priority
from curation.router.bands import present_by_score

S = s6_settings()
HI, LO, COS = S.present_p_min, S.absent_p_max, S.absent_proto_cos_max
assert HI is not None and LO is not None and COS is not None


@pytest.mark.parametrize(
    ("n_keywords", "p", "cos", "band"),
    [
        (1, HI, None, PRESENT),  # at the edge: `>=`
        (1, HI + 0.01, None, PRESENT),
        (1, LO, COS, ABSENT),  # both signals, both at the edge: `<=`
        (1, LO - 0.05, COS - 0.5, ABSENT),
        (1, LO, COS + 0.01, UNCERTAIN),  # the prototype signal disagrees
        (1, LO, None, UNCERTAIN),  # the second signal is unavailable: never absent (R-001)
        (1, LO + 0.01, COS, UNCERTAIN),
        (1, (LO + HI) / 2, COS, UNCERTAIN),
        (1, None, COS, UNCERTAIN),  # no S3 evidence for the pair
        (1, None, None, UNCERTAIN),
        (2, HI, None, PRESENT),  # a composite `present` gives every keyword
        (2, HI - 0.01, None, PARTIAL),
        (2, LO, COS, PARTIAL),  # never absent by the composite alone (decisions 79 and 81)
        (3, None, None, PARTIAL),
    ],
)
def test_s6_band_rule(n_keywords: int, p: float | None, cos: float | None, band: str) -> None:
    assert assign_band(S, Evidence(n_keywords, p, cos)) == band


@given(
    st.integers(1, 4),
    st.one_of(st.none(), st.floats(0, 1)),
    st.one_of(st.none(), st.floats(-1, 1)),
)
def test_s6_property_a_multi_keyword_concept_is_never_absent_and_absent_needs_both_signals(
    n: int, p: float | None, cos: float | None
) -> None:
    assert HI is not None and LO is not None and COS is not None
    band = assign_band(S, Evidence(n, p, cos))
    if n > 1:
        assert band in (PRESENT, PARTIAL)
    if band == ABSENT:
        assert p is not None and cos is not None and p <= LO and cos <= COS
    if p is not None and p >= HI:
        assert band == PRESENT


def test_s6_other_edges_change_the_band() -> None:
    wide = s6_settings(**{"router.present_p_min": 0.6})
    assert assign_band(S, Evidence(1, 0.7, None)) == UNCERTAIN
    assert assign_band(wide, Evidence(1, 0.7, None)) == PRESENT
    loose = s6_settings(**{"router.absent_proto_cos_max": 0.9})
    assert assign_band(S, Evidence(1, 0.05, 0.5)) == UNCERTAIN
    assert assign_band(loose, Evidence(1, 0.05, 0.5)) == ABSENT


@pytest.mark.parametrize("n_keywords", [1, 2])
def test_present_auto_accept_off_routes_to_verifier(n_keywords: int) -> None:
    disabled = s6_settings(**{"router.present_auto_accept": False, "router.keyword_auto_accept": False})
    assert assign_band(disabled, Evidence(n_keywords, HI, None)) == UNCERTAIN


def test_s6_priority_peaks_in_the_middle_and_missing_evidence_is_first() -> None:
    assert S.mid is not None
    assert priority(S, S.mid) == pytest.approx(1.0)
    assert priority(S, None) == 1.0
    assert priority(S, 0.0) == pytest.approx(1 - S.mid / max(S.mid, 1 - S.mid))
    assert priority(S, 0.4) > priority(S, 0.2) > priority(S, 0.0)
    assert priority(S, 0.6) == pytest.approx(priority(S, 0.4))  # symmetric around the middle of THESE edges
    lopsided = s6_settings(**{"router.present_p_min": 0.95, "router.absent_p_max": 0.3})
    assert priority(lopsided, lopsided.mid) == pytest.approx(1.0)


@pytest.mark.parametrize("absent_key", [None, "router.absent_p_max", "router.absent_proto_cos_max"])
def test_unfitted_present_bands_and_priority(absent_key: str | None) -> None:
    overrides = {
        "router.present_auto_accept": False,
        "router.keyword_auto_accept": False,
        "router.present_p_min": Sentinel("fit_from_gt"),
    }
    if absent_key is not None:
        overrides[absent_key] = Sentinel("fit_from_gt")
    s = s6_settings(**overrides)
    assert assign_band(s, Evidence(2, 1.0, -1.0)) == PARTIAL
    assert assign_band(s, Evidence(1, 1.0, -1.0)) == UNCERTAIN
    assert assign_band(s, Evidence(1, 0.0, -1.0)) == (ABSENT if absent_key is None else UNCERTAIN)
    assert assign_band(s, Evidence(1, 0.0, None)) == UNCERTAIN
    assert priority(s, 0.8) > priority(s, 0.2)
    assert priority(s, None) == 1.0


@given(st.floats(0, 1))
def test_s6_property_priority_stays_in_the_unit_interval(p: float) -> None:
    assert 0.0 <= priority(S, p) <= 1.0


def test_s6_present_by_score_uses_the_keyword_limit_and_treats_null_as_not_present() -> None:
    k = S.keyword_present_p_min
    # the test settings hold a numeric cut; the unfitted case is in test_refitfix_sentinel.py
    assert k is not None
    assert present_by_score(S, [k, k - 0.01, None, 1.0]) == [True, False, False, True]
    assert present_by_score(s6_settings(**{"router.keyword_present_p_min": 0.9}), [0.8, 0.95]) == [
        False,
        True,
    ]
