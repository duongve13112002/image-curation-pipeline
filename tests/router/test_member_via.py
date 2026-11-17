"""T-P3BATCH2 item 7: a second cluster member of the same concept keeps the union of the candidate's provenances
(the label only: S8 retags all three member forms alike, `decision/policy.py::RETAG_VIA`)."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.decision.policy import RETAG_VIA
from curation.router.run import _add_member_candidates
from curation.router.tables import VIA_BOTH, VIA_MEMBER, VIA_REFERENCE, VIA_REFERENCE_MEMBER, VIA_TOPK

CTXS = {"s": SimpleNamespace(folder_ordinal={"A": 3})}


def _members(n: int) -> list[dict[str, Any]]:
    return [{"source_id": "s", "folder": "A"} for _ in range(n)]


@pytest.mark.parametrize(
    ("before", "members", "after"),
    [
        (VIA_REFERENCE, 1, VIA_REFERENCE_MEMBER),
        (VIA_REFERENCE, 2, VIA_REFERENCE_MEMBER),  # the second member used to turn it into topk+member_folder
        (VIA_TOPK, 1, VIA_BOTH),
        (VIA_TOPK, 2, VIA_BOTH),
        (None, 1, VIA_MEMBER),
        (None, 2, VIA_MEMBER),  # the second member used to claim a top-k reach it never had
        (None, 3, VIA_MEMBER),
    ],
)
def test_the_provenance_is_the_union_however_many_members_share_the_concept(
    before: str | None, members: int, after: str
) -> None:
    found: dict[tuple[str, int], dict[str, Any]] = {}
    if before is not None:
        found[("s", 3)] = {
            "source_id": "s",
            "concept_ordinal": 3,
            "folder": "A",
            "p_present": 0.5,
            "via": before,
        }
    _add_member_candidates(found, cast(Any, CTXS), _members(members), None, None, {}, lambda _: False)
    assert found[("s", 3)]["via"] == after
    assert after in {VIA_MEMBER, VIA_BOTH, VIA_REFERENCE_MEMBER}
    assert {VIA_MEMBER, VIA_BOTH, VIA_REFERENCE_MEMBER} == set(RETAG_VIA)
