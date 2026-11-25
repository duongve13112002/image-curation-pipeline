"""Overlay keys that exactly one result name may adopt (T-CANDEXT fix round 1, decisions 253 and 256, R-004).

`router.candidate_strong_p_min` is the stricter of two fitted cuts (gold and external), so only the `combine` step knows its final
value. The gold router fit still fits and confirms its own cut, but keeps it as evidence (`result.evidence_only`). The overlay
merge enforces the rule for every writer: a result of another name that carries one of these keys is refused, and an old value
whose record is not the owner's (a gold-adopted value written before this rule) is released, as an operating point's old value is.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from curation.profile.enums import VLM_ARTIFACT_KEY as _VLM_ARTIFACT_KEY
from curation.profile.enums import VLM_CUT_KEYS, VLM_DIGEST_KEY

from .result import EVIDENCE_VALUES, FitResult, evidence_only

# protocol-bound: {profile key: the only result name allowed to adopt it}
COMBINE_NAME = "combine.candidate_strong"
OWNED_KEYS: dict[str, str] = {"router.candidate_strong_p_min": COMBINE_NAME}


# Overlay keys whose value is a cut on the probability scale of a fitted artifact (T-CANDEXT fix round 2, RR1, R-004):
# {key: the profile key that names the artifact}. Such a cut means nothing against another file written under the same
# name, so the overlay merge releases it (the key returns to its sentinel, S8 sends the item to review) when a run writes
# a different artifact than the one its record says the cut was fitted against. `router.absent_proto_cos_max` is a cosine
# of the prototype, not a probability of the head, so it is not listed.
ROUTER_ARTIFACT_KEY = "router.calibrator.artifact"  # protocol-bound: names the router head file
# protocol-bound: names the reference head file (decision 292)
REFERENCE_ARTIFACT_KEY = "router.reference.artifact"
# The VLM fit writes the file named by `fit.vlm_artifact` and adopts that name as the overlay value of this key, which is the
# file S7 reads (T-VLMKINDS); the collection file name in the base profile is never written by the fit. One file holds every
# request kind's entry, so a refit that changes any entry changes the hash and releases every VLM cut (coarser than a kind, safe).
VLM_ARTIFACT_KEY = _VLM_ARTIFACT_KEY  # protocol-bound: names the VLM calibration file S7 reads (`profile/enums.py`)
# T-VLMCAL (decision 513): {artifact key: the key of its canonical-body digest}; the router keys get theirs in a follow-up
DIGEST_OF: dict[str, str] = {VLM_ARTIFACT_KEY: VLM_DIGEST_KEY}  # protocol-bound
SCALE_BOUND: dict[str, str] = {  # protocol-bound: profile key -> key of the artifact it is on the scale of
    "router.present_p_min": ROUTER_ARTIFACT_KEY,
    "router.keyword_present_p_min": ROUTER_ARTIFACT_KEY,
    "router.absent_p_max": ROUTER_ARTIFACT_KEY,
    "router.candidate_p_min": ROUTER_ARTIFACT_KEY,
    "router.candidate_strong_p_min": ROUTER_ARTIFACT_KEY,
    # T-REFFALLBACK (decision 292): the reference branch's cuts are on the reference head's scale
    "router.reference.present_p_min": REFERENCE_ARTIFACT_KEY,
    "router.reference.absent_p_max": REFERENCE_ARTIFACT_KEY,
    "router.reference.candidate_p_min": REFERENCE_ARTIFACT_KEY,
    # the VLM cuts (one list, `profile/enums.py`: the profile loader checks them against the bound digest, F3)
    **dict.fromkeys(VLM_CUT_KEYS, VLM_ARTIFACT_KEY),
}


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
