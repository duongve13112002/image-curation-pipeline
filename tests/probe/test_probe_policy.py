"""T-032 uses A, B and C on the pure S8 policy (decision 461), per health class, and the inert default: with no
`decision.probe` (probe off) or a cut at `fit_from_gt` (None) the policy decides exactly as before T-032. The cuts are
test values, never fitted ones."""

from __future__ import annotations

import pytest
from test_s8_policy import facts, policy, route

from curation.decision import decide
from curation.probe.settings import ClassCuts, DecisionProbe

KEEP = {"uncertain_concept": "keep_flagged", "folder_unhealthy": "keep_flagged", "unrouted": "keep_flagged"}


def probe(
    doubt: tuple[float | None, float | None] = (None, None),
    confirm: tuple[float | None, float | None] = (None, None),
) -> DecisionProbe:
    return DecisionProbe(ClassCuts(*doubt), ClassCuts(*confirm))


def test_b_flags_a_present_keep_at_or_below_the_doubt_cut() -> None:
    p = policy(probe=probe(doubt=(0.2, None)), uncertain_action=KEEP)
    d = decide(facts(route("present", probe_p=0.2)), p)
    assert (d.outcome, d.tags, d.reasons, d.uncertain) == ("keep", ("Cat", "Feline"), ("PROBE_DOUBT",), True)
    assert d.queue_reason == "uncertain_concept"
    above = decide(facts(route("present", probe_p=0.21)), p)
    assert (above.reasons, above.uncertain) == ((), False)
    # review action: the doubt goes to review, never a removal (R-001)
    r = decide(facts(route("present", probe_p=0.1)), policy(probe=probe(doubt=(0.2, None))))
    assert (r.outcome, r.reasons) == ("review", ("PROBE_DOUBT",))


def test_c_confirms_an_uncertain_own_concept_at_or_above_the_confirm_cut() -> None:
    p = policy(probe=probe(confirm=(0.9, None)), uncertain_action=KEEP)
    d = decide(facts(route("uncertain", probe_p=0.9)), p)
    assert (d.outcome, d.tags, d.reasons, d.uncertain) == (
        "keep",
        ("Cat", "Feline"),
        ("PROBE_CONFIRMED",),
        False,
    )
    below = decide(facts(route("uncertain", probe_p=0.89)), p)
    assert (below.outcome, below.tags, below.uncertain) == ("keep", ("Cat", "Feline"), True)
    assert "PROBE_CONFIRMED" not in below.reasons


def test_c_clears_the_folder_flag_only_with_the_unhealthy_cut() -> None:
    sure = route("present", folder_review=True, probe_p=0.95)
    healthy_cut_only = decide(facts(sure), policy(probe=probe(confirm=(0.9, None)), uncertain_action=KEEP))
    assert healthy_cut_only.uncertain and "FOLDER_UNHEALTHY" in healthy_cut_only.reasons
    d = decide(facts(sure), policy(probe=probe(confirm=(None, 0.9)), uncertain_action=KEEP))
    assert (d.outcome, d.tags, d.reasons, d.uncertain) == (
        "keep",
        ("Cat", "Feline"),
        ("PROBE_CONFIRMED",),
        False,
    )
    unsure = decide(
        facts(route("present", folder_review=True, probe_p=0.5)),
        policy(probe=probe(confirm=(None, 0.9)), uncertain_action=KEEP),
    )
    assert unsure.uncertain and "FOLDER_UNHEALTHY" in unsure.reasons


def test_a_names_the_probe_as_the_second_signal() -> None:
    d = decide(facts(route("absent", absent_by="probe")), policy(probe=probe()))
    assert (d.outcome, d.reasons) == ("no_match", ("NO_MATCH", "PROBE_ABSENT"))
    assert decide(facts(route("absent", absent_by="prototype")), policy()).reasons == ("NO_MATCH",)


@pytest.mark.parametrize("band", ["present", "uncertain", "absent"])
@pytest.mark.parametrize("p_probe", [0.0, 0.5, 1.0])
def test_inert_without_settings_or_fitted_cuts(band: str, p_probe: float) -> None:
    before = decide(facts(route(band)), policy(uncertain_action=KEEP))
    assert decide(facts(route(band, probe_p=p_probe)), policy(uncertain_action=KEEP)) == before
    assert decide(facts(route(band, probe_p=p_probe)), policy(probe=probe(), uncertain_action=KEEP)) == before


def test_decision_probe_refuses_a_doubt_cut_at_or_above_the_confirm_cut() -> None:
    from probe_values import decision_probe_values, probe_values

    from curation.probe.errors import ProbeConfigError

    cuts = decision_probe_values()
    cuts["doubt_p_max"]["unhealthy"], cuts["confirm_p_min"]["unhealthy"] = 0.7, 0.7
    with pytest.raises(ProbeConfigError, match=r"doubt_p_max\.unhealthy"):
        DecisionProbe.from_values(
            {"concepts": {"probe": probe_values(enabled=True)}, "decision": {"probe": cuts}}
        )
