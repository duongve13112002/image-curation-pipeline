"""F-063: dissent remains queued under decision 675."""

from test_s8_policy import policy, queued

from curation.decision import Decision, Verdict, apply_verdicts


def test_agent_dissent_stays_queued() -> None:
    panel = [
        Verdict("reject", (), "agent:a"),
        Verdict("keep", ("dog",), "agent:b"),
        Verdict("keep", ("dog",), "agent:c"),
    ]
    result, status = apply_verdicts(queued(), panel, policy())
    assert (result.outcome, status) == ("review", "second_judge")
    assert "UNCONFIRMED_REJECT" in result.reasons
    flagged, status = apply_verdicts(Decision("keep", ("Dog",), uncertain=True), panel, policy())
    assert (flagged.outcome, flagged.tags, flagged.uncertain, status) == (
        "keep",
        ("Dog",),
        True,
        "second_judge",
    )
