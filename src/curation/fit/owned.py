"""Overlay keys that exactly one result name may adopt (T-CANDEXT fix round 1, decisions 253 and 256, R-004).

`router.candidate_strong_p_min` is the stricter of two fitted cuts (gold and external), so only the `combine` step knows its final
value. The gold router fit still fits and confirms its own cut, but keeps it as evidence (`result.evidence_only`). The overlay
merge enforces the rule for every writer: a result of another name that carries one of these keys is refused, and an old value
whose record is not the owner's (a gold-adopted value written before this rule) is released, as an operating point's old value is.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from .result import EVIDENCE_VALUES, FitResult, evidence_only

# protocol-bound: {profile key: the only result name allowed to adopt it}
COMBINE_NAME = "combine.candidate_strong"
OWNED_KEYS: dict[str, str] = {"router.candidate_strong_p_min": COMBINE_NAME}


def release_to_owner(results: Sequence[FitResult]) -> list[FitResult]:
    """Every value for an owned key that a result of another name carries moves to `data["evidence_values"]`; a result left
    with no value becomes `evidence_only`. Run when a router fit ends and again when `run_fit` takes the results (a shard
    cached before this rule resumes with the value in `values`, and the merge would refuse it)."""
    out: list[FitResult] = []
    for r in results:
        moved = {k: v for k, v in r.values.items() if k in OWNED_KEYS and OWNED_KEYS[k] != r.name}
        if not moved:
            out.append(r)
        elif len(moved) == len(r.values):
            out.append(evidence_only(r, ", ".join(sorted({OWNED_KEYS[k] for k in moved}))))
        else:
            kept = {k: v for k, v in r.values.items() if k not in moved}
            out.append(replace(r, values=kept, data={**r.data, EVIDENCE_VALUES: moved}))
    return out
