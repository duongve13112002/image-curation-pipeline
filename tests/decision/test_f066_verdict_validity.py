"""F-066: reviewed tags obey the limit and stale empty verdicts retain tags."""

from curation.decision.policy import Decision, Policy, Verdict, _apply_one
from curation.decision.tags import TagBook
from curation.ground_truth.keywords import Compare


def policy() -> Policy:
    book = TagBook({("a", 0): ("Dog", "Hound", "Canine")}, Compare("NFC", True))
    return Policy(0.8, 0.2, 0.8, 0.2, 0.1, 0.9, True, 1, False, book)


def test_review_keep_respects_tag_limit() -> None:
    decision, status = _apply_one(
        Decision("review"), Verdict("keep", ("Dog", "Hound", "Canine")), policy(), ()
    )
    assert (decision.tags, status) == (("Dog",), "applied")


def test_old_unrouted_verdict_does_not_erase_routed_tags() -> None:
    original = Decision("keep", ("Dog",), uncertain=True)
    decision, status = _apply_one(original, Verdict("keep", ()), policy(), ())
    assert status == "stale" and decision == original


def test_empty_keep_for_unrouted_item_is_valid() -> None:
    decision, status = _apply_one(Decision("review"), Verdict("keep", ()), policy(), ())
    assert (decision.outcome, decision.tags, status) == ("keep", (), "applied")
