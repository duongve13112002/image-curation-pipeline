"""T-NOREVIEW (decision 291): `decision.uncertain_action` keeps doubt with the `uncertain` flag; `review` keeps the old
rule. Test-only values; the helpers are those of test_s8_policy."""

from __future__ import annotations

import pytest
from s8_helpers import set_in, settings, values
from test_s8_policy import BOOK, CAT, DOG, ask, facts, ok, policy, route

from curation.decision import Facts, Verdict, apply_verdicts, decide
from curation.decision.errors import DecisionConfigError
from curation.decision.policy import CandidateFact, FlagFact, KeywordFact
from curation.profile.enums import DOUBT_KINDS

FLAGGED = dict.fromkeys(DOUBT_KINDS, "keep_flagged")
REVIEW = dict.fromkeys(DOUBT_KINDS, "review")
# a candidate the VLM says yes to with no strong evidence (its S6 p is under the strong cut)
WEAK_DOG = CandidateFact("a", 1, 0.3, "concept")
STRONG_DOG = CandidateFact("a", 1, 0.9, "concept")

# (name, facts) of every doubt path P2-P7 of the Step 0 sweep and the kind that governs it
CASES: list[tuple[str, Facts, str]] = [
    ("filter", facts(route("present"), flags=(FlagFact("text_heavy", "review"),)), "filter"),
    (
        "single",
        facts(route("present"), flags=(FlagFact("watermark_obvious", "reject"),)),
        "single_signal_reject",
    ),
    ("unrouted", facts(None), "unrouted"),
    ("general_only", facts(route("general_only")), "unrouted"),
    ("unhealthy", facts(route("present", folder_review=True)), "folder_unhealthy"),
    ("own_uncertain", facts(route("uncertain")), "uncertain_concept"),
    (
        "partial_weak",
        facts(
            route(
                "partial",
                keywords=(KeywordFact(0, True), KeywordFact(1, False)),
                candidates=(WEAK_DOG,),
                asked=frozenset({ask("candidate", DOG)}),
                answers={ask("candidate", DOG): ok(0.95)},
            )
        ),
        "uncertain_concept",
    ),
    (
        "absent_weak",
        facts(
            route(
                "absent",
                candidates=(WEAK_DOG,),
                asked=frozenset({ask("candidate", DOG)}),
                answers={ask("candidate", DOG): ok(0.95)},
            )
        ),
        "uncertain_concept",
    ),
]


@pytest.mark.parametrize(("name", "f", "kind"), CASES, ids=[c[0] for c in CASES])
def test_review_mode_is_the_old_rule_and_keep_flagged_keeps_with_the_flag(
    name: str, f: Facts, kind: str
) -> None:
    old = decide(f, policy())
    assert decide(f, policy(uncertain_action=REVIEW)) == old
    assert old.outcome == "review" and old.queue_reason == kind and "uncertain" not in old.flags
    new = decide(f, policy(uncertain_action=FLAGGED))
    assert new.outcome in ("keep", "no_match") and new.uncertain and "uncertain" in new.flags
    assert new.queue_reason == kind and set(old.reasons) <= set(new.reasons)
    # only this kind is switched: every other kind at keep_flagged changes nothing
    others = {k: ("review" if k == kind else "keep_flagged") for k in DOUBT_KINDS}
    assert decide(f, policy(uncertain_action=others)).outcome == "review"


def test_tags_of_kept_doubt_rest_on_their_old_evidence() -> None:
    by = {name: decide(f, policy(uncertain_action=FLAGGED)) for name, f, _ in CASES}
    # an uncertain own concept keeps the folder's own tags (PM answer 2); a weak candidate adds nothing
    assert by["own_uncertain"].tags == tuple(BOOK.tags_of(CAT))
    assert by["partial_weak"].tags == ("Cat",) and "UNCERTAIN_CONCEPT" in by["partial_weak"].reasons
    assert by["absent_weak"].tags == ()  # the own concept is absent (two signals), the candidate is weak
    assert by["unrouted"].tags == () and by["general_only"].tags == tuple(BOOK.tags_of(CAT))
    # filter, single-signal and unhealthy doubt: the concept rules give the tags they always gave for `present`
    for name in ("filter", "single", "unhealthy"):
        assert by[name].tags == decide(facts(route("present")), policy()).tags


def test_a_partial_own_concept_with_no_verified_keyword_keeps_the_folder_tags_when_kept() -> None:
    """Fix round 1 F1 (R-001): like an uncertain own concept; `review` mode is unchanged."""
    f = facts(route("partial", keywords=(KeywordFact(0, True), KeywordFact(1, False))))
    p = {"keyword_auto_accept": False}  # no keyword is present by score alone, and no VLM verified one
    old = decide(f, policy(**p))
    assert (old.outcome, old.reasons, old.queue_reason) == (
        "review",
        ("UNCERTAIN_CONCEPT",),
        "uncertain_concept",
    )
    assert decide(f, policy(uncertain_action=REVIEW, **p)) == old
    kept = decide(f, policy(uncertain_action=FLAGGED, **p))
    assert (kept.outcome, kept.tags, kept.reasons) == ("keep", ("Cat", "Feline"), ("UNCERTAIN_CONCEPT",))
    assert "uncertain" in kept.flags
    # an own concept found absent (two signals) keeps no folder tag, as `no_match` does
    absent = facts(
        route(
            "absent",
            candidates=(WEAK_DOG,),
            asked=frozenset({ask("candidate", DOG)}),
            answers={ask("candidate", DOG): ok(0.95)},
        )
    )
    assert decide(absent, policy(uncertain_action=FLAGGED)).tags == ()


def test_a_strong_candidate_still_joins_and_a_weak_one_is_dropped_when_kept_in_doubt() -> None:
    f = facts(
        route(
            "uncertain",
            candidates=(STRONG_DOG,),
            asked=frozenset({ask("candidate", DOG)}),
            answers={ask("candidate", DOG): ok(0.95)},
        )
    )
    d = decide(f, policy(uncertain_action=FLAGGED))
    assert d.tags == ("Cat", "Feline", "Dog") and d.reasons == ("UNCERTAIN_CONCEPT", "MULTI_CONCEPT")


def test_free_style_filter_doubt_is_a_plain_keep_with_the_flag() -> None:
    f = facts(source_mode="free_style", flags=(FlagFact("text_heavy", "review"),))
    d = decide(f, policy(uncertain_action=FLAGGED))
    assert (d.outcome, d.tags, d.reasons) == ("keep", (), ("TEXT_HEAVY",))
    assert d.flags == ("text_heavy", "uncertain")


@pytest.mark.parametrize("status", ["unprocessed", "too_large"])
def test_a_file_never_examined_always_goes_to_review(status: str) -> None:
    assert decide(facts(status=status), policy(uncertain_action=FLAGGED)).outcome == "review"


def test_two_signals_still_reject_and_one_follows_its_own_key() -> None:
    two = facts(flags=(FlagFact("watermark_obvious", "reject"), FlagFact("text_heavy", "reject")))
    for mode in (FLAGGED, REVIEW):
        assert decide(two, policy(uncertain_action=mode)).outcome == "reject"
    one = facts(route("present"), flags=(FlagFact("nsfw_explicit", "reject"),))
    safe = policy(uncertain_action={**FLAGGED, "single_signal_reject": "review"})  # the examples' value
    assert decide(one, safe).outcome == "review"
    kept = decide(one, policy(uncertain_action=FLAGGED))
    assert kept.outcome == "keep" and kept.uncertain and "NSFW" in kept.reasons


def test_a_filter_doubt_over_a_concept_doubt_that_stays_review_stays_review() -> None:
    f = facts(route("uncertain"), flags=(FlagFact("text_heavy", "review"),))
    d = decide(f, policy(uncertain_action={**FLAGGED, "uncertain_concept": "review"}))
    assert (d.outcome, d.queue_reason) == ("review", "uncertain_concept")
    assert d.reasons == ("TEXT_HEAVY", "UNCERTAIN_CONCEPT")


@pytest.mark.parametrize(
    ("verdict", "outcome", "flagged", "reasons"),
    [
        (Verdict("keep", ("dog",)), "keep", False, ()),
        (Verdict("reject", (), "agent:a"), "keep", True, ("UNCERTAIN_CONCEPT", "UNCONFIRMED_REJECT")),
        (Verdict("unsure"), "keep", True, ("UNCERTAIN_CONCEPT", "UNRESOLVED_REVIEW")),
        (Verdict("refused"), "keep", True, ("UNCERTAIN_CONCEPT", "UNRESOLVED_REVIEW")),
    ],
)
def test_a_verdict_resolves_kept_doubt(
    verdict: Verdict, outcome: str, flagged: bool, reasons: tuple[str, ...]
) -> None:
    p = policy(uncertain_action=FLAGGED)
    d = decide(facts(route("uncertain")), p)
    final, state = apply_verdicts(d, [verdict], p)
    assert (final.outcome, "uncertain" in final.flags, final.reasons) == (outcome, flagged, reasons)
    assert final.uncertain is flagged and state == (
        "second_judge" if verdict.verdict == "reject" else "unresolved" if flagged else "applied"
    )
    clean = decide(facts(route("present")), p)
    assert apply_verdicts(clean, [verdict], p)[1] == "none"  # a clean keep is never touched


def test_settings_read_every_kind_and_refuse_a_missing_unknown_or_wrong_value() -> None:
    # non-default override
    s = settings(set_in(values(), "decision.uncertain_action.unrouted", "keep_flagged"))
    assert s.uncertain_action == {**REVIEW, "unrouted": "keep_flagged"}
    # (the stage hash moves with the key through `Config.stage_hash_input("S8")`: read rule `decision.uncertain_action.**`)
    for bad, match in [
        (set_in(values(), "decision.uncertain_action.filter", "keep"), "must be one of review, keep_flagged"),
        (set_in(values(), "decision.uncertain_action.extra", "review"), "unknown doubt kinds"),
        (set_in(values(), "decision.uncertain_action.filter", None), "must not be null"),
        (set_in(values(), "decision.uncertain_action", "review"), "must be a mapping"),
    ]:
        with pytest.raises(DecisionConfigError, match=match):
            settings(bad)
    missing = values()
    del missing["decision"]["uncertain_action"]["folder_unhealthy"]
    with pytest.raises(DecisionConfigError, match="folder_unhealthy is missing"):
        settings(missing)
