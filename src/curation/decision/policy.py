"""The S8 decision policy: a pure function of the facts stored by the earlier stages and the profile (R-002). No I/O, no
clock, no random numbers, no process state: the same facts and the same `Policy` give the same `Decision` (hazard 11).

Order of the rules (docs/stages/S8-policy.md): hard technical facts (R-003), duplicates, filters, then concepts in folder
mode. `reject` is reached only through a hard technical reason, at least two independent filter signals whose profile
action is `reject` (the levels come from fitted cut points, R-003 and R-004; decision 214) or a reviewed `reject`
confirmed by at least `reject_min_judges` independent judges (decision 375: `apply_verdicts`; one agent's `reject`
keeps the image with `UNCONFIRMED_REJECT`), or by the user alone when `user_reject_final` (decision 387). One
signal alone goes to `review` with its reason code and the queue reason `single_signal_reject` (R-001). Doubt goes to
`review` with a reason code, or, when `Policy.uncertain_action` says `keep_flagged` for its kind (T-NOREVIEW, decision
291), the later rules still run and the occurrence keeps their outcome and tags with the doubt's reason codes and the
`uncertain` flag. Nothing here writes `remove` (S9 does)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from curation.cuts import at_or_above
from curation.probe.settings import DecisionProbe
from curation.profile.enums import AI_MARKS, REJECT_MIN_JUDGES_FLOOR
from curation.router.tables import VIA_BOTH, VIA_MEMBER, VIA_REFERENCE_MEMBER

from .errors import DecisionInputError
from .tags import Concept, TagBook

# protocol-bound: outcomes (contracts/README.md Enums)
KEEP, NO_MATCH, REVIEW, REJECT = "keep", "no_match", "review", "reject"
DUPLICATE, NON_IMAGE, INVALID = "duplicate", "non_image", "invalid"
# protocol-bound: `files.status` values that are not an image (outcome, reason code)
_BY_STATUS: dict[str, tuple[str, str]] = {
    "non_image": (NON_IMAGE, "NON_IMAGE"),
    "corrupt": (INVALID, "CORRUPT"),
    "truncated": (INVALID, "TRUNCATED"),
    "animated": (INVALID, "ANIMATED"),
}
# `unprocessed` (the pass could not decide) and `too_large` (header above the pixel bound) are facts about the pass, not
# about the file: never a removal reason, they go to review (R-001, contracts `files.status`)
_UNDECIDED = ("unprocessed", "too_large")
# protocol-bound: the flag a filter raised -> the reason code of the decision (contracts Enums)
FLAG_REASON: dict[str, str] = {
    "watermark_slight": "WATERMARK",
    "watermark_medium": "WATERMARK",
    "watermark_obvious": "WATERMARK",
    "text_heavy": "TEXT_HEAVY",
    "screenshot_document": "TEXT_HEAVY",
    "nsfw_suggestive": "NSFW",
    "nsfw_explicit": "NSFW",
    **{f"ai_metadata_{mark}": f"AI_METADATA_{mark.upper()}" for mark in AI_MARKS},
    "ai_detected": "AI_DETECTED",
    "low_quality": "LOW_QUALITY",
    "blur": "LOW_QUALITY",
    "over_compressed": "LOW_QUALITY",
    "possible_dup": "NEAR_DUP",
    "too_large": "LOW_QUALITY",
    "multi_frame": "LOW_QUALITY",
}
# protocol-bound: the evidence a flag rests on. Two flags of one source are one signal: the levels of one detector, the
# S1 header and byte facts (one file), the marks of one metadata block, one text detector, the NSFW model(s). Keys equal
# `FLAG_REASON` (a test checks it), so a new flag must say what it rests on.
SIGNAL_SOURCE: dict[str, str] = {
    "watermark_slight": "watermark",
    "watermark_medium": "watermark",
    "watermark_obvious": "watermark",
    "text_heavy": "text",
    "screenshot_document": "text",
    "nsfw_suggestive": "nsfw",
    "nsfw_explicit": "nsfw",
    **{f"ai_metadata_{mark}": "metadata" for mark in AI_MARKS},
    "ai_detected": "ai_pixels",
    "low_quality": "file_facts",
    "blur": "blur",
    "over_compressed": "file_facts",
    "possible_dup": "near_dup",
    "too_large": "file_facts",
    "multi_frame": "file_facts",
}
# safety-bound: R-001 ("auto-reject only when two independent signals agree"), user decision 214 (2026-11-15). The
# number is the requirement itself, not a deployment choice: no profile value may lower it.
REJECT_MIN_SIGNALS = 2
USER_JUDGE = "user"  # protocol-bound: `verdicts.judge_of` of a `source: user` verdict
# protocol-bound: reason code of an image kept although some judge rejected it, and the state and `review_queue.status`
# that ask for another judge
UNCONFIRMED_REJECT = "UNCONFIRMED_REJECT"
SECOND_JUDGE = "second_judge"
SINGLE_SIGNAL_REJECT = "single_signal_reject"  # protocol-bound: `review_queue.queue_reason`
ACTIONS = ("flag", "review", "reject")  # protocol-bound: `flags.action`
UNCERTAIN_CONCEPT, FOLDER_UNHEALTHY, UNRESOLVED_REVIEW = (
    "UNCERTAIN_CONCEPT",
    "FOLDER_UNHEALTHY",
    "UNRESOLVED_REVIEW",
)
# protocol-bound (T-032, contracts Enums): the probe's reason codes, uses A, B and C
PROBE_ABSENT, PROBE_DOUBT, PROBE_CONFIRMED = "PROBE_ABSENT", "PROBE_DOUBT", "PROBE_CONFIRMED"
BY_PROBE = "probe"  # protocol-bound: `routing.absent_by` of use A
# protocol-bound: bands of `routing.band` and request kinds of `vlm_calls.request_kind`
PRESENT, ABSENT, UNCERTAIN, PARTIAL, GENERAL_ONLY = (
    "present",
    "absent",
    "uncertain",
    "partial",
    "general_only",
)
OWN, CANDIDATE, KEYWORD = "own", "candidate", "keyword"
# protocol-bound: queue reasons of the doubt kinds (`decision.uncertain_action` keys, contracts `review_queue`)
Q_FILTER, Q_UNCERTAIN, Q_UNROUTED, Q_FOLDER = "filter", "uncertain_concept", "unrouted", "folder_unhealthy"
KEEP_FLAGGED = "keep_flagged"  # protocol-bound: the `decision.uncertain_action` value that keeps doubt
# protocol-bound: the decision flag of an occurrence kept in doubt (contracts Enums)
UNCERTAIN_FLAG = "uncertain"
# protocol-bound: a candidate reached through a near-duplicate cluster member (pHash and SSCD agree, R-005) is the
# structural evidence a retag may rest on, besides a fitted S6 probability (`Policy.router_present_p_min`)
RETAG_VIA = (VIA_MEMBER, VIA_BOTH, VIA_REFERENCE_MEMBER)

RequestKey = tuple[str, str, int, int | None]  # kind, concept source, concept ordinal, keyword index


@dataclass(frozen=True, slots=True)
class FlagFact:
    flag: str
    action: str


@dataclass(frozen=True, slots=True)
class VlmFact:
    status: str
    p_present: float | None  # calibrated; null unless adjudicated
    verified: bool | None = None


@dataclass(frozen=True, slots=True)
class CandidateFact:
    source_id: str
    ordinal: int
    p_present: float | None
    via: str  # `routing.candidates.via`: how S6 found the candidate


@dataclass(frozen=True, slots=True)
class KeywordFact:
    keyword_index: int
    present_by_score: bool


@dataclass(frozen=True, slots=True)
class RouteFact:
    """The routing row of the cluster (decided on its representative) with the VLM answers to the requests S7 queued."""

    band: str
    folder_review: bool
    source_id: str
    ordinal: int | None
    p_present: float | None
    keywords: tuple[KeywordFact, ...] = ()
    candidates: tuple[CandidateFact, ...] = ()
    asked: frozenset[RequestKey] = frozenset()  # the requests of the rebuilt S7 queue of this cluster
    answers: Mapping[RequestKey, VlmFact] = field(default_factory=dict)  # the rows S7 stored for them
    model_ids: tuple[str, ...] = ()
    # T-032: `routing.probe_p` (calibrated probe probability of the own concept; None: probe off, unfitted or no score)
    # and `routing.absent_by` (the second signal of an `absent` band)
    probe_p: float | None = None
    absent_by: str | None = None


@dataclass(frozen=True, slots=True)
class Facts:
    status: str
    source_mode: str
    zero_variance: bool | None = None
    below_min_side: bool | None = None
    file_flags: tuple[str, ...] = ()
    is_rep: bool = True  # a file with no cluster (never decoded) counts as its own representative
    exact_duplicate_of_rep: bool = False  # same `content_id` as the representative
    flags: tuple[FlagFact, ...] = ()
    route: RouteFact | None = None


class Relations(Protocol):
    def allowed_together(self, a: Concept, b: Concept) -> bool: ...

    def parents(self, c: Concept) -> Sequence[Concept]: ...


class NoRelations:
    """No labelled pair constrains a tag (decision 136: an unlabelled or contradictory pair constrains nothing)."""

    def allowed_together(self, a: Concept, b: Concept) -> bool:
        return True

    def parents(self, c: Concept) -> Sequence[Concept]:
        return ()


@dataclass(frozen=True, slots=True)
class Policy:
    vlm_present_p_min: float  # the own kind's cuts
    vlm_absent_p_max: float
    # the candidate kind's cuts (its own calibration, T-VLMKINDS); None: unfitted, so an asked candidate stays UNCERTAIN
    vlm_candidate_present_p_min: float | None
    vlm_candidate_absent_p_max: float | None
    router_absent_p_max: float | None
    # None: `router.candidate_strong_p_min` is unfitted, so a candidate has no S6 score evidence for a retag
    candidate_strong_p_min: float | None
    keyword_auto_accept: bool  # router.keyword_auto_accept: false = a keyword needs a calibrated VLM yes
    max_tags: int | None
    add_parent_tag: bool
    book: TagBook
    relations: Relations = field(default_factory=NoRelations)
    # flag -> how many models or signals S5 required to agree before it wrote the flag with action `reject` (a flag
    # not listed stands for one signal): `nsfw_explicit` with `reject_requires_two_models`, `blur` with its signals
    signal_weights: Mapping[str, int] = field(default_factory=dict)
    # doubt kind -> `review` | `keep_flagged` (`decision.uncertain_action`; the settings always name every kind). test-only:
    # a kind absent here goes to review, the rule before T-NOREVIEW, so a test may build a Policy without it
    uncertain_action: Mapping[str, str] = field(default_factory=dict)
    # decision.reject_min_judges (decision 375): independent judges that must reject before a review reject removes an
    # image. The floor is the safety invariant; the default is that floor (test-only: the settings always pass the
    # profile value), and a lower value is refused
    reject_min_judges: int = REJECT_MIN_JUDGES_FLOOR
    # decision.user_reject_final (decision 387, R-007): the user is the gold annotator, so a review `reject` by the user alone
    # is final, whatever the agents answered; the two-judge floor above then binds agent judges only. test-only default
    # False (the decision 375 rule): the settings always pass the profile value
    user_reject_final: bool = False
    # T-032 (decision 461): `decision.probe` (uses B and C); None: the probe is off and no probe rule runs. test-only
    # default: the settings always pass the profile value
    probe: DecisionProbe | None = None

    def __post_init__(self) -> None:
        if self.reject_min_judges < REJECT_MIN_JUDGES_FLOOR:
            raise DecisionInputError(
                f"reject_min_judges {self.reject_min_judges} is below the floor {REJECT_MIN_JUDGES_FLOOR} (R-001)"
            )


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: str
    tags: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    # set exactly when the outcome is `review` or the occurrence is kept in doubt (`uncertain`)
    queue_reason: str | None = None
    uncertain: bool = False  # kept in doubt: `decide` adds the flag `uncertain`
    # T-CTXGEN: the subset of `tags` (same order) every giving concept of which has VLM-written keyword text
    generated_tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Verdict:
    verdict: str  # keep | reject | unsure | refused
    tags: tuple[str, ...] = ()
    # who judged (`verdicts.judge_of`: `user` or `agent:<family>`); two verdicts of one judge are never both in a panel.
    # The default is a test-only convenience: a lone verdict of an unnamed agent
    judge: str = "agent:"


def decide(f: Facts, p: Policy) -> Decision:
    d = _decide(f, p)
    flags = {x.flag for x in f.flags} | set(f.file_flags)
    if d.uncertain:
        flags.add(UNCERTAIN_FLAG)
    return replace(d, flags=tuple(sorted(flags)))


def decide_reviewed(f: Facts, p: Policy) -> Decision:
    """T-032 step 7 (R-002, R-034): the decision of an occurrence with a stored review verdict. A verdict reaches only an
    item the policy queues (review or kept `uncertain`), so a probe outcome that settles doubt (use C) or calls the own
    concept absent (use A) would skip the verdict and let a model signal undo a judge. A judged item therefore gets the
    probe-off decision: no uses B and C (`probe=None`), and an S6 band `absent` whose second signal was the probe is the
    band S6 gives with the probe off (`uncertain`, `router/bands.py`; S7 skipped the row, so its own concept stays doubt,
    never a loss). An item the probe never touched decides exactly as `decide`."""
    r = f.route
    if p.probe is None and (r is None or r.absent_by != BY_PROBE):
        return decide(f, p)
    if r is not None and r.absent_by == BY_PROBE:
        f = replace(f, route=replace(r, band=UNCERTAIN, absent_by=None))
    return decide(f, replace(p, probe=None))


def _keeps(p: Policy, kind: str) -> bool:
    return p.uncertain_action.get(kind) == KEEP_FLAGGED


def _flagged(doubt: Decision, rest: Decision) -> Decision:
    """Doubt kept (`keep_flagged`): the outcome and tags of the later rules, the doubt's reason codes first, the flag
    `uncertain`. A later doubt whose kind still goes to review keeps the occurrence in review with every reason."""
    reasons = tuple(dict.fromkeys((*doubt.reasons, *rest.reasons)))
    if rest.outcome == REVIEW:
        return Decision(REVIEW, reasons=reasons, queue_reason=rest.queue_reason)
    return Decision(
        rest.outcome,
        rest.tags,
        reasons=reasons,
        queue_reason=doubt.queue_reason,
        uncertain=True,
        generated_tags=rest.generated_tags,
    )


def _decide(f: Facts, p: Policy) -> Decision:
    # 1. hard technical reasons outrank everything (R-003)
    if f.status in _BY_STATUS:
        outcome, reason = _BY_STATUS[f.status]
        return Decision(outcome, reasons=(reason,))
    if f.status in _UNDECIDED:
        return Decision(REVIEW, reasons=(UNRESOLVED_REVIEW,), queue_reason=f.status)
    if f.status != "ok":
        raise DecisionInputError(f"files.status {f.status!r} is not one of the documented values")
    if f.zero_variance:
        return Decision(INVALID, reasons=("ZERO_VARIANCE",))
    if f.below_min_side:
        return Decision(INVALID, reasons=("TOO_SMALL",))
    # 2. a non-representative member of a duplicate cluster
    if not f.is_rep:
        return Decision(DUPLICATE, reasons=("EXACT_DUP" if f.exact_duplicate_of_rep else "NEAR_DUP",))
    # 3. filters: the profile's action for the level S5 recorded (honoured as written)
    for x in f.flags:
        if x.action not in ACTIONS:
            raise DecisionInputError(f"flags.action {x.action!r} is not one of {', '.join(ACTIONS)}")
        if x.flag not in FLAG_REASON:
            raise DecisionInputError(f"flags.flag {x.flag!r} is not a documented flag")
    rejects = sorted({FLAG_REASON[x.flag] for x in f.flags if x.action == "reject"})
    reviews = sorted({FLAG_REASON[x.flag] for x in f.flags if x.action == "review"})
    doubt: Decision | None = None
    if rejects:
        if _reject_signals(f.flags, p.signal_weights) >= REJECT_MIN_SIGNALS:
            return Decision(REJECT, reasons=tuple(rejects))
        # one signal alone never rejects (R-001, decision 214): review, keeping its reason code
        doubt = Decision(
            REVIEW, reasons=tuple(sorted({*rejects, *reviews})), queue_reason=SINGLE_SIGNAL_REJECT
        )
    elif reviews:
        doubt = Decision(REVIEW, reasons=tuple(reviews), queue_reason=Q_FILTER)
    if doubt is not None:
        assert doubt.queue_reason is not None
        if not _keeps(p, doubt.queue_reason):
            return doubt
        # kept in doubt: the concept rules still decide the outcome and the tags (free-style: a plain keep)
        return _flagged(doubt, Decision(KEEP) if f.source_mode != "folder" else _concept(f, p))
    # 5. free-style: no concepts, no tags
    if f.source_mode != "folder":
        return Decision(KEEP)
    return _concept(f, p)


def _reject_signals(flags: Sequence[FlagFact], weights: Mapping[str, int]) -> int:
    """Independent signals behind the `reject`-action flags: the largest weight inside each evidence source (a source
    counts once, whatever the number of its flags), summed over the sources. A `review` or `flag` action adds nothing."""
    best: dict[str, int] = {}
    for x in flags:
        if x.action == "reject":
            source = SIGNAL_SOURCE[x.flag]
            best[source] = max(best.get(source, 0), weights.get(x.flag, 1))
    return sum(best.values())


def _review(reason: str, queue_reason: str) -> Decision:
    return Decision(REVIEW, reasons=(reason,), queue_reason=queue_reason)


def _usable(a: VlmFact | None) -> float | None:
    return a.p_present if a is not None and a.status == "ok" and a.p_present is not None else None


def _candidate_state(r: RouteFact, p: Policy, c: CandidateFact) -> str:
    key: RequestKey = (CANDIDATE, c.source_id, c.ordinal, None)
    if key not in r.asked:
        return "not_asked"  # cut by `vlm.max_calls_per_cluster`: S7 never meant to ask it
    q = _usable(
        r.answers.get(key)
    )  # a request with no usable answer is unadjudicated, never absent (decision 138)
    if q is None:
        return UNCERTAIN
    # the candidate kind's own cuts: its calibrated probability is on another map's scale than the own kind's (T-VLMKINDS)
    if p.vlm_candidate_present_p_min is not None and at_or_above(q, p.vlm_candidate_present_p_min):
        return PRESENT
    if p.vlm_candidate_absent_p_max is not None and q <= p.vlm_candidate_absent_p_max:
        return ABSENT
    return UNCERTAIN


def _strong(p: Policy, c: CandidateFact) -> bool:
    """Evidence beyond the VLM's yes for a retag: a near-duplicate member's folder, or an S6 probability at the fitted
    candidate-population cut `router.candidate_strong_p_min` (unfitted: no score evidence, so only the member route)."""
    if c.via in RETAG_VIA:
        return True
    return (
        c.p_present is not None
        and p.candidate_strong_p_min is not None
        and c.p_present >= p.candidate_strong_p_min
    )


def _own_state(r: RouteFact, p: Policy, own: Concept) -> tuple[str, tuple[int, ...]]:
    """(state, indices of the keywords present) of the own concept."""
    if r.band == PRESENT:
        return PRESENT, ()
    if r.band == ABSENT:
        return ABSENT, ()
    if r.band == UNCERTAIN:
        q = _usable(r.answers.get((OWN, own[0], own[1], None)))
        if q is not None:
            if at_or_above(q, p.vlm_present_p_min):  # T-KWFIX: the fit's tie at the cut holds
                return PRESENT, ()
            # absent needs two independent signals: the VLM's confident no and the embedding score at or below the
            # router's absent cut (the second signal of the band `absent` was missing, so the band stayed uncertain)
            if (
                q <= p.vlm_absent_p_max
                and r.p_present is not None
                and p.router_absent_p_max is not None
                and r.p_present <= p.router_absent_p_max
            ):
                return ABSENT, ()
        return UNCERTAIN, ()
    if r.band == PARTIAL:
        # score alone keeps a keyword only when the profile says so (decision 210 for keywords); else a VLM yes is needed
        present = {k.keyword_index for k in r.keywords if p.keyword_auto_accept and k.present_by_score}
        for k in r.keywords:
            a = r.answers.get((KEYWORD, own[0], own[1], k.keyword_index))
            if a is not None and a.status == "ok" and a.verified:
                present.add(k.keyword_index)
        return PARTIAL, tuple(sorted(present))
    raise DecisionInputError(f"routing.band {r.band!r} is not a documented band")


def _compose(
    p: Policy, own: Concept | None, own_indices: Sequence[int] | None, extras: Sequence[CandidateFact]
) -> tuple[tuple[str, ...], int, tuple[str, ...], int]:
    """(tags, number of other concepts added, generated tags). Tags of the own concept (all keywords, or the given ones),
    then those of the other present concepts, highest probability first. A kept child displaces its direct parent;
    related pairs keep the earlier concept, and an unlabelled pair does not constrain tags (decision 136,
    direct pairs only). A kept tag is generated when every concept that gave it here has VLM-written keyword text
    (T-CTXGEN, design change a): one concept with a real text file, CSV row or folder name giving it makes it real.
    For an acyclic parent graph, assign each concept weight (n+1)**depth, where depth increases down each parent edge.
    Every admission increases the sum of kept weights even when it removes up to n lower-weight parents. Therefore a
    kept set cannot recur. At most 2**n distinct sets exist; repeated sets or more changed scans indicate an internal
    invariant failure and raise instead of looping. The bound is safety-bound and derives from the input size."""
    kept: list[Concept] = []
    tags: list[str] = []
    real: set[str] = set()  # folded tags given by at least one concept whose keyword text is not generated

    def give(c: Concept, indices: Sequence[int] | None = None) -> None:
        got = p.book.tags_of(c, indices)
        tags.extend(got)
        if not p.book.is_generated(c):
            real.update(p.book.fold(t) for t in got)

    eligible = [c for c in extras if p.book.has((c.source_id, c.ordinal))]
    candidates = list(
        dict.fromkeys(([own] if own is not None else []) + [(c.source_id, c.ordinal) for c in eligible])
    )
    seen: set[frozenset[Concept]] = {frozenset()}
    scans = 0
    while True:
        changed = False
        for cc in candidates:
            if cc in kept:
                continue
            blockers = [k for k in kept if not p.relations.allowed_together(cc, k)]
            parents = p.relations.parents(cc)
            if all(k in parents for k in blockers):
                kept = [k for k in kept if k not in blockers]
                kept.append(cc)
                changed = True
        if not changed:
            break
        scans += 1
        state = frozenset(kept)
        if state in seen or scans.bit_length() > len(candidates):
            raise RuntimeError("concept selection did not converge: invalid relation constraints")
        seen.add(state)
    kept.sort(key=candidates.index)
    for concept in kept:
        give(concept, own_indices if concept == own else None)
    added = sum(concept != own for concept in kept)
    if p.add_parent_tag:
        for k in list(kept):
            for parent in p.relations.parents(k):
                if p.book.has(parent):
                    give(parent)
    out = p.book.distinct(tags)
    if p.max_tags is not None:
        out = out[: p.max_tags]
    return tuple(out), added, tuple(t for t in out if p.book.fold(t) not in real), len(kept)


def _concept(f: Facts, p: Policy) -> Decision:
    r = f.route
    if r is None or r.band == GENERAL_ONLY:
        # a folder-mode representative always has concept evidence
        if not _keeps(p, Q_UNROUTED):
            return _review(UNCERTAIN_CONCEPT, Q_UNROUTED)
        # kept in doubt with the folder's own tags when the route names its concept (the user's label, R-001)
        known: Concept | None = None if r is None or r.ordinal is None else (r.source_id, r.ordinal)
        tags: tuple[str, ...] = ()
        gen: tuple[str, ...] = ()
        if known is not None and p.book.has(known):
            tags, _, gen, _ = _compose(p, known, None, ())
        return Decision(
            KEEP,
            tags,
            reasons=(UNCERTAIN_CONCEPT,),
            queue_reason=Q_UNROUTED,
            uncertain=True,
            generated_tags=gen,
        )
    if r.folder_review:
        rest = _route_rules(r, p)
        if PROBE_CONFIRMED in rest.reasons:
            return rest  # use C already settled the image's own doubt and, with it, the folder-level doubt (below)
        confirm = _probe_cut(r, p, "confirm")
        if (
            confirm is not None
            and r.probe_p is not None
            and r.probe_p >= confirm
            and rest.outcome == KEEP
            and not rest.uncertain
        ):
            # T-032 use C with the unhealthy class's own fitted cut: the per-image evidence keeps the image unflagged
            # and the probe is sure it belongs to its folder, which settles the folder-level doubt for this image
            # (wrong images it clears count as missed in the fit)
            return replace(rest, reasons=(PROBE_CONFIRMED, *rest.reasons))
        unhealthy = _review(FOLDER_UNHEALTHY, Q_FOLDER)
        if not _keeps(p, Q_FOLDER):
            return unhealthy
        return _flagged(unhealthy, rest)  # the per-image evidence still decides the tags
    return _route_rules(r, p)


def _probe_cut(r: RouteFact, p: Policy, use: str) -> float | None:
    """The fitted cut of probe use `doubt` (B) or `confirm` (C) for the route's health class, or None (inert)."""
    if p.probe is None or r.probe_p is None:
        return None
    cuts = p.probe.doubt_p_max if use == "doubt" else p.probe.confirm_p_min
    return cuts.of(not r.folder_review)


def _probe_doubt(r: RouteFact, p: Policy, d: Decision) -> Decision:
    """T-032 use B: an image kept with its folder's tags whose probe probability is at or below the fitted doubt cut is
    doubt (`PROBE_DOUBT`): kept with the `uncertain` flag under `keep_flagged`, else review. Never a removal (R-001)."""
    cut = _probe_cut(r, p, "doubt")
    if cut is None or d.outcome != KEEP or d.uncertain or r.probe_p is None or r.probe_p > cut:
        return d
    if not _keeps(p, Q_UNCERTAIN):
        return Decision(REVIEW, reasons=(*d.reasons, PROBE_DOUBT), queue_reason=Q_UNCERTAIN)
    return replace(d, reasons=(*d.reasons, PROBE_DOUBT), queue_reason=Q_UNCERTAIN, uncertain=True)


def _route_rules(r: RouteFact, p: Policy) -> Decision:
    own: Concept | None = None if r.ordinal is None else (r.source_id, r.ordinal)
    if own is not None and not p.book.has(own):
        raise DecisionInputError(f"routing names concept {own}, which the S3 concepts of the run do not have")
    cands = sorted(
        r.candidates, key=lambda c: (c.p_present is None, -(c.p_present or 0.0), c.source_id, c.ordinal)
    )
    states = [_candidate_state(r, p, c) for c in cands]
    present = [c for c, s in zip(cands, states, strict=True) if s == PRESENT]
    retag = [
        c for c in present if _strong(p, c)
    ]  # the only candidates that may replace or follow a partial own set
    # a present candidate without strong evidence (it misses a fitted cut, or the cut is unfitted) would be dropped by a
    # retag with no reason code; that is doubt and goes to review, never a silent loss of a tag (R-001)
    weak = [c for c in present if c not in retag]
    doubtful = UNCERTAIN in states
    idx: tuple[int, ...]
    if own is None:
        state, idx = ABSENT, ()  # no concept of the folder: no evidence for it, never a "no" (checked below)
    else:
        state, idx = _own_state(r, p, own)
    if state == PRESENT:
        tags, _, gen, count = _compose(p, own, None, present)
        reasons_present = ("MULTI_CONCEPT",) if count > 1 else ()
        return _probe_doubt(r, p, Decision(KEEP, tags, reasons=reasons_present, generated_tags=gen))
    if state == PARTIAL and idx:
        assert own is not None
        reasons: list[str] = []
        if len(idx) < p.book.n_keywords(own):
            if weak and not _keeps(p, Q_UNCERTAIN):
                return _review(UNCERTAIN_CONCEPT, Q_UNCERTAIN)
            tags, added, gen, _ = _compose(
                p, own, idx, retag
            )  # a retag needs strong evidence besides the VLM yes
            reasons.append("KEYWORD_SUBSET")
            if added:
                reasons.append("RETAGGED")
            if weak:  # kept in doubt: the weak candidate is left out with its reason code
                reasons.append(UNCERTAIN_CONCEPT)
                return Decision(
                    KEEP,
                    tags,
                    reasons=tuple(reasons),
                    queue_reason=Q_UNCERTAIN,
                    uncertain=True,
                    generated_tags=gen,
                )
        else:
            tags, _, gen, count = _compose(p, own, idx, present)
            if count > 1:
                reasons.append("MULTI_CONCEPT")
        return _probe_doubt(r, p, Decision(KEEP, tags, reasons=tuple(reasons), generated_tags=gen))
    if state in (ABSENT, PARTIAL):
        if retag and not weak:
            tags, _, gen, _ = _compose(p, None, None, retag)
            return Decision(KEEP, tags, reasons=("RETAGGED",), generated_tags=gen)
        # a candidate with a VLM yes but no strong evidence is doubt, never a no match (R-001)
        if state == ABSENT and own is not None and not doubtful and not present:
            # T-032 use A: the reason code names the probe when it was the second signal (the fit's bar counts them)
            by_probe = r.absent_by == BY_PROBE
            return Decision(NO_MATCH, reasons=("NO_MATCH", PROBE_ABSENT) if by_probe else ("NO_MATCH",))
    confirm = _probe_cut(r, p, "confirm")
    if (
        confirm is not None
        and own is not None
        and state in (UNCERTAIN, PARTIAL)
        and not weak
        and r.probe_p is not None
        and r.probe_p >= confirm
    ):
        # T-032 use C: the probe is sure the image belongs to its folder (a precision cut fitted at the target), so the
        # folder's tags are kept without the `uncertain` flag; a weak candidate still makes doubt (R-001)
        tags, _, gen, count = _compose(p, own, None, retag)
        return Decision(
            KEEP,
            tags,
            reasons=(PROBE_CONFIRMED, *(("MULTI_CONCEPT",) if count > 1 else ())),
            generated_tags=gen,
        )
    # uncertain own concept, an unverified partial match, an unadjudicated candidate or no own concept: review
    if not _keeps(p, Q_UNCERTAIN):
        return _review(UNCERTAIN_CONCEPT, Q_UNCERTAIN)
    # kept in doubt (PM answer 2 and fix round 1 F1 of T-NOREVIEW): an own concept that is itself uncertain, or partial
    # with no verified keyword, keeps the folder's tags (the user's label: a lost label is worse than a kept doubtful
    # one, R-001); a candidate still needs its strong evidence, so a weak or unadjudicated one adds nothing. An own
    # concept found absent (two signals) keeps none, as `no_match` does
    keep_own = own if state in (UNCERTAIN, PARTIAL) else None
    tags, added, gen, count = _compose(p, keep_own, None, retag)
    extra = (
        (("MULTI_CONCEPT",) if count > 1 else ())
        if keep_own is not None
        else (("RETAGGED",) if added else ())
    )
    return Decision(
        KEEP,
        tags,
        reasons=(UNCERTAIN_CONCEPT, *extra),
        queue_reason=Q_UNCERTAIN,
        uncertain=True,
        generated_tags=gen,
    )


def _apply_one(d: Decision, v: Verdict | None, p: Policy, panel: Sequence[Verdict]) -> tuple[Decision, str]:
    """Apply ONE verdict to a decision the policy sent to review; a `reject` here is already confirmed by
    `apply_verdicts` (never call this with an unconfirmed one). Status: `none` (no verdict or not a
    review decision), `applied` (final evidence: the strong-evidence rule does not apply), `unresolved` (`unsure` or
    `refused`: stays review), `stale` (a `keep` whose tags are not keywords of this run: ignored, the item stays queued).
    A decision kept in doubt (`uncertain`, a sampled monitoring item) is resolved the same way: `keep` and `reject` clear
    the flag; `unsure` and `refused` leave it kept in doubt with `UNRESOLVED_REVIEW` added (T-NOREVIEW)."""
    if v is None or not (d.outcome == REVIEW or d.uncertain):
        return d, "none"
    resolved = tuple(x for x in d.flags if x != UNCERTAIN_FLAG)
    if v.verdict == "keep":
        if not v.tags and d.tags:
            return d, "stale"
        mapped = [p.book.spelling(t) for t in v.tags]
        if any(m is None for m in mapped):
            return d, "stale"
        tags = p.book.distinct([m for m in mapped if m is not None])
        if p.max_tags is not None:
            tags = tags[: p.max_tags]
        # T-CTXGEN, decision 330 Q3 (fix round 1, F3): a verdict says whether the image shows a tag, not where its
        # keyword text came from. A held tag keeps its mark; a tag the decision did not hold (a `review` decision holds
        # none) is generated when every concept of the run holding its keyword is generated
        held = {p.book.fold(t) for t in d.tags}
        was = {p.book.fold(t) for t in d.generated_tags}
        gen = tuple(
            t for t in tags if (f := p.book.fold(t)) in was or (f not in held and p.book.only_generated(f))
        )
        return Decision(KEEP, tuple(tags), resolved, (), generated_tags=gen), "applied"
    if v.verdict == "reject":
        # Decision 397: a confirmed reject can rest on the user alone, even if an agent kept the image.
        agent_agrees = any(j.judge != USER_JUDGE and j.verdict == "reject" for j in panel)
        reason = "REVIEW_REJECT" if agent_agrees else "USER_REJECT"
        return Decision(REJECT, (), resolved, (reason,)), "applied"
    if v.verdict in ("unsure", "refused"):
        if d.uncertain:
            return replace(d, reasons=tuple(dict.fromkeys((*d.reasons, UNRESOLVED_REVIEW)))), "unresolved"
        return Decision(REVIEW, (), d.flags, (UNRESOLVED_REVIEW,), d.queue_reason), "unresolved"
    raise DecisionInputError(f"verdict {v.verdict!r} is not one of keep, reject, unsure, refused")


def lead_verdict(panel: Sequence[Verdict]) -> Verdict | None:
    """The verdict that speaks for a panel (one verdict per judge, best first; see `verdicts.panel`). The user's own
    `keep`, `unsure` or `refused` outranks the agents, as it always did (note N162). Otherwise any `reject` leads, so an
    unconfirmed one stays visible; then the best `keep`; then the best remaining verdict."""
    if not panel:
        return None
    user = next((v for v in panel if v.judge == USER_JUDGE), None)
    if user is not None and user.verdict != "reject":
        return user
    for wanted in ("reject", "keep"):
        found = next((v for v in panel if v.verdict == wanted), None)
        if found is not None:
            return found
    return panel[0]


def reject_confirmed(panel: Sequence[Verdict], min_judges: int, user_final: bool = False) -> bool:
    """Decision 375 (R-001): a review `reject` removes an image only when at least `min_judges` independent judges
    rejected it and no judge kept it. Independence is the panel itself: one verdict per judge, a judge being the user or
    one agent family (`verdicts.judge_of`), so two runs of one family never count twice. A `keep` among the judges is
    dissent, which is doubt, and doubt is kept. The user's own `keep`, `unsure` or `refused` outranks the agents, so
    it ends the question before this is asked. Decision 387 (`user_final`): the user's own `reject` is final, so it is
    confirmed alone, even against an agent `keep` (the user is gold, R-007); the floor then binds agent judges only."""
    if user_final and any(v.judge == USER_JUDGE and v.verdict == "reject" for v in panel):
        return True
    judges = {v.judge for v in panel if v.verdict == "reject"}
    dissent = any(v.verdict == "keep" for v in panel)
    return len(judges) >= max(min_judges, REJECT_MIN_JUDGES_FLOOR) and not dissent


def apply_verdicts(d: Decision, panel: Sequence[Verdict], p: Policy) -> tuple[Decision, str]:
    """Apply the verdicts of an occurrence's judges to a decision the policy sent to review or kept in doubt. The state is
    `none`, `applied`, `unresolved` or `stale` as in `apply_verdict`, or `second_judge`: some judge rejected it, but the
    rejection is unconfirmed (fewer than `Policy.reject_min_judges` independent judges, or a judge kept it), so the
    image is not removed. A kept-in-doubt image stays kept with `uncertain`, a review item stays in review, both with the
    reason code `UNCONFIRMED_REJECT`, and the queue row asks for another judge. Only a confirmed rejection reaches
    `REJECT`, with `USER_REJECT` for a user-only reject and `REVIEW_REJECT` when an agent agrees."""
    lead = lead_verdict(panel)
    if lead is None or not (d.outcome == REVIEW or d.uncertain):
        return d, "none"
    if lead.verdict != "reject" or reject_confirmed(panel, p.reject_min_judges, p.user_reject_final):
        return _apply_one(d, lead, p, panel)
    return replace(d, reasons=tuple(dict.fromkeys((*d.reasons, UNCONFIRMED_REJECT)))), SECOND_JUDGE
