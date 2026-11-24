"""The band rule of S6 as pure functions of the calibrated probabilities and the profile (R-002: stages write scores,
policy is a function of scores and configuration). No value here is typed: every edge is a fitted profile value
(docs/stages/S6-router.md)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .settings import RouterSettings

# protocol-bound: the band names of the `routing` table (contracts/README.md)
PRESENT, ABSENT, UNCERTAIN, PARTIAL, GENERAL_ONLY = (
    "present",
    "absent",
    "uncertain",
    "partial",
    "general_only",
)


@dataclass(frozen=True, slots=True)
class Evidence:
    """What the cheap signals say about the own concept of one cluster's representative."""

    n_keywords: int
    p_own: (
        float | None
    )  # calibrated p_present of the composite check; None: no S3 evidence for the pair (never absent)
    proto_cos_own: (
        float | None
    )  # the second, independent signal of `absent`; None: unavailable (a one-image folder)
    # T-032: the calibrated out-of-fold probe probability of the own concept (None: probe off, unfitted or no score) and
    # the own folder's S3 health class, which picks the probe's cuts
    p_probe: float | None = None
    healthy: bool = True


# protocol-bound: `routing.absent_by`, the second signal that made the band `absent`
BY_PROTOTYPE, BY_PROBE = "prototype", "probe"


def assign_band(s: RouterSettings, e: Evidence) -> str:
    """Folder mode. `present` needs the calibrated limit; `absent` needs it AND a second signal (two independent
    signals, R-001) and never applies to a multi-keyword concept (the composite alone would lose an image that shows only
    some keywords, decisions 79 and 81): that one is `partial`. A missing signal is never `absent`."""
    return band_and_signal(s, e)[0]


def band_and_signal(s: RouterSettings, e: Evidence) -> tuple[str, str | None]:
    """(band, the second signal of an `absent` band). The second signal is the prototype (`proto_cos_own` at or below
    its cut, beside `p_own` at or below `absent_p_max`) or, with the probe on (T-032 use A), the probe (`p_probe` at or
    below the health class's `p_probe_max`, beside `p_own` at or below its own `p_own_max`). The probe is never paired
    with the prototype: both read the image embedding and the folder labels, so together they are one signal."""
    p = e.p_own
    if p is not None and s.present_p_min is not None and p >= s.present_p_min:
        return (PRESENT if s.present_auto_accept else UNCERTAIN), None
    if e.n_keywords > 1:
        return PARTIAL, None
    if (
        p is not None
        and s.absent_p_max is not None
        and p <= s.absent_p_max
        and e.proto_cos_own is not None
        and s.absent_proto_cos_max is not None
        and e.proto_cos_own <= s.absent_proto_cos_max
    ):
        return ABSENT, BY_PROTOTYPE
    if s.probe is not None and p is not None and e.p_probe is not None:
        pair = s.probe.of(e.healthy)
        if (
            pair.p_own_max is not None
            and pair.p_probe_max is not None
            and p <= pair.p_own_max
            and e.p_probe <= pair.p_probe_max
        ):
            return ABSENT, BY_PROBE
    return UNCERTAIN, None


def priority(s: RouterSettings, p_own: float | None) -> float:
    """VLM queue order, highest first: closeness of the composite probability to the middle of the cheap decision's two
    edges, scaled to [0, 1] by the farthest end of the probability range. A pair with no evidence is as uncertain as can
    be, so it is first. If the midpoint is undefined, use the calibrated probability in descending order."""
    if p_own is None:
        return 1.0
    mid = s.mid
    if mid is None:
        return p_own
    return 1.0 - abs(p_own - mid) / max(mid, 1.0 - mid)


def present_by_score(s: RouterSettings, keyword_p: Sequence[float | None]) -> list[bool]:
    """Per keyword: present by score alone (`router.keyword_present_p_min`); a null probability is not present, and no
    keyword is present while the cut is unfitted (`None`, allowed only with `keyword_auto_accept` false: every keyword goes to S7)."""
    cut = s.keyword_present_p_min
    return [cut is not None and p is not None and p >= cut for p in keyword_p]
