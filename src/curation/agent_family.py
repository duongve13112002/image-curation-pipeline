"""The one comparison of agent families (R-007, decision 375; T-R001 P3).

An agent family is named by a provider's `review.agents.providers.<name>.agent` (and its `annotator_aliases`) or by the
`annotator` of a silver label. Two spellings that differ only in surrounding blanks or letter case name one family, so every
place that counts judges or bars a family compares `family_key` and never the verbatim text. No name list: nothing here
knows which strings are families."""

from __future__ import annotations

from collections.abc import Iterable


def family_key(name: str | None) -> str:
    """The comparison form of an agent family name: stripped and case-folded (`None` is the empty name)."""
    return (name or "").strip().casefold()


def barred(names: Iterable[str], excluded: Iterable[str]) -> bool:
    """Whether any of `names` (an agent and its aliases) is the same family as one of `excluded`."""
    banned = {family_key(e) for e in excluded}
    return any(family_key(n) in banned for n in names)


__all__ = ["barred", "family_key"]
