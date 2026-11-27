"""The VLM label exclusions as the VLM fit reads them (T-KWREFIT, decisions 552, 561; table and import:
`ground_truth/vlm_label_exclusions.py`).

`pairs.vlm_rows` asks `match` for every keyword call with a label; a matching row leaves the call out of the fit unless a
user verdict judged the same pair (the user's sight wins) or the image is on the `test` split (never corrected). Every row is
reported as used or unused with the reason. Router pairs and concept requests never reach this table (option A).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import fold_key
from curation.ground_truth.vlm_label_exclusions import check_rows, match_key

USED = "used"  # protocol-bound: the outcome of a matched row
REASON_USER_WINS = "user_verdict_wins"  # protocol-bound: why a row was not used
REASON_TEST = "test_split_never_corrected"
REASON_NOT_BUILT = "pair_not_built"


class VlmLabelExclusions:
    def __init__(self, name: str, rows: Sequence[Mapping[str, Any]], digest: str, compare: Compare) -> None:
        check_rows(rows, compare, f"exclusion table {name!r}")  # a row of another kind is refused here too
        self.name = name
        self.rows = list(rows)
        self.digest = digest
        self.compare = compare
        self._index = {match_key(r, compare): i for i, r in enumerate(self.rows)}
        self.outcomes: dict[int, set[str]] = {}

    def match(self, source_id: str, content_id: str, kind: str, keywords: Sequence[str]) -> int | None:
        """The index of the row that excludes this call, or None."""
        return self._index.get((source_id, content_id, kind, fold_key(keywords, self.compare)))

    def mark(self, index: int, outcome: str) -> None:
        self.outcomes.setdefault(index, set()).add(outcome)

    def report(self) -> dict[str, Any]:
        """The table's identity, the rows used and each unused row with its reason (the evidence and the VLM job digest)."""
        unused: list[dict[str, Any]] = []
        for i, r in enumerate(self.rows):
            seen = self.outcomes.get(i, set())
            if USED in seen:
                continue
            reason = (
                REASON_USER_WINS
                if REASON_USER_WINS in seen
                else REASON_TEST
                if REASON_TEST in seen
                else REASON_NOT_BUILT
            )
            unused.append(
                {
                    "source_row": r["source_row"],
                    "source_id": r["source_id"],
                    "relative_path": r["relative_path"],
                    "request_kind": r["request_kind"],
                    "keywords": list(r["keywords"]),
                    "reason": reason,
                }
            )
        return {
            "file": self.name,
            "digest": self.digest,
            "rows": len(self.rows),
            "used": sum(1 for s in self.outcomes.values() if USED in s),
            "unused": unused,
            "keyword_compare": [self.compare.normalization, self.compare.case_fold],
        }
