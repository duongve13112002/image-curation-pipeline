"""Property tests of the pure policy (derandomized `ci` Hypothesis profile; reviewers hunt with `explore`): identical decisions
for identical facts and profile, whatever the order the facts arrive in; `reject` only through an honoured filter action
(never through a concept, a duplicate or a hard technical fact); `no_match` only on two agreeing signals; tags are the
run's keywords, distinct and within `max_tags`; `review` always carries a queue reason."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st
from test_s8_policy import ABSENT_MAX, BOOK, CAT, DOG, FISH, PRESENT_MIN, ROUTER_ABSENT, ask, policy

from curation.decision import Facts, RouteFact
from curation.decision.policy import ACTIONS, FLAG_REASON, CandidateFact, FlagFact, KeywordFact, VlmFact

RelationCase = tuple[int, dict[tuple[int, int], tuple[str, str]], list[bool], list[int], list[int]]


@st.composite
def relation_cases(draw: st.DrawFn) -> RelationCase:
    n = draw(st.integers(2, 6))
    pairs = [(a, b) for a in range(n) for b in range(a + 1, n)]
    labels = draw(
        st.lists(
            st.tuples(
                st.sampled_from(["none", "parent", "child", "related", "same"]),
                st.sampled_from(["user", "model"]),
            ),
            min_size=len(pairs),
            max_size=len(pairs),
        )
    )
    confirmed = draw(st.lists(st.booleans(), min_size=n - 1, max_size=n - 1))
    ranks = draw(st.lists(st.integers(0, 10), min_size=n - 1, max_size=n - 1))
    order = draw(st.permutations(tuple(range(1, n))))
    return n, dict(zip(pairs, labels, strict=True)), confirmed, ranks, order


@given(relation_cases())
def test_selection_final_set_invariants(case: RelationCase) -> None:
    from test_s8_policy import facts, ok, route

    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision import TagBook, decide
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations
    from curation.ground_truth.keywords import Compare

    n, labels, confirmed, ranks, order = case
    decisions = {
        pair: TreeDecision(label, source) for pair, (label, source) in labels.items() if label != "none"
    }
    relations = TreeRelations({"a": SourceRelations(decisions, n, "property")})
    book = TagBook({("a", i): (f"concept-{i}",) for i in range(n)}, Compare("NFC", True))
    p = policy(book=book, relations=relations)
    candidates = tuple(CandidateFact("a", i, ranks[i - 1] / 10, "topk") for i in order)
    keys = [ask("candidate", ("a", i)) for i in range(1, n)]
    answers = {key: ok(0.9 if confirmed[i] else 0.1) for i, key in enumerate(keys)}
    r = route("present", own=0, candidates=candidates, asked=frozenset(keys), answers=answers)
    result = decide(facts(r), p)
    eligible = {0} | {i for i in range(1, n) if confirmed[i - 1]}
    kept = {int(tag.removeprefix("concept-")) for tag in result.tags}
    assert kept <= eligible
    assert all(relations.allowed_together(("a", a), ("a", b)) for a in kept for b in kept if a != b)
    for i in eligible - kept:
        blockers = {j for j in kept if not relations.allowed_together(("a", i), ("a", j))}
        assert blockers
        # A child blocked solely by its direct parents must replace those parents.
        assert any(("a", j) not in relations.parents(("a", i)) for j in blockers)
    assert ("MULTI_CONCEPT" in result.reasons) == (len(kept) > 1)
    reversed_route = route(
        "present", own=0, candidates=candidates[::-1], asked=frozenset(keys), answers=answers
    )
    assert decide(facts(reversed_route), p) == result


CONCEPTS = [CAT, DOG, FISH]
statuses = st.sampled_from(
    ["ok", "non_image", "corrupt", "truncated", "animated", "unprocessed", "too_large"]
)
prob = st.one_of(st.none(), st.floats(0.0, 1.0))
vlm_fact = st.one_of(
    st.none(),
    st.builds(
        VlmFact,
        st.sampled_from(["ok", "failed", "refused", "unadjudicated", "schema_invalid"]),
        prob,
        st.one_of(st.none(), st.booleans()),
    ),
)
flags = st.lists(
    st.builds(FlagFact, st.sampled_from(sorted(FLAG_REASON)), st.sampled_from(ACTIONS)),
    max_size=4,
    unique=True,
)


@st.composite
def routes(draw: st.DrawFn) -> RouteFact | None:
    if draw(st.booleans()):
        return None
    band = draw(st.sampled_from(["present", "absent", "uncertain", "partial", "general_only"]))
    own = draw(st.one_of(st.none(), st.sampled_from([0, 1, 3])))
    cands = draw(st.lists(st.sampled_from([(0, 0), (1, 1), (3, 3)]), max_size=3, unique=True))
    candidates = tuple(CandidateFact("a", o, draw(prob), "topk") for o, _ in cands)
    keywords = tuple(KeywordFact(i, draw(st.booleans())) for i in range(2)) if own == 0 else ()
    asked = set()
    answers = {}
    keys = [ask("own", ("a", own))] if own is not None else []
    keys += [ask("candidate", ("a", c.ordinal)) for c in candidates]
    keys += [ask("keyword", CAT, k.keyword_index) for k in keywords]
    for key in keys:
        if draw(st.booleans()):
            asked.add(key)
            v = draw(vlm_fact)
            if v is not None:
                answers[key] = v
    return RouteFact(
        band=band,
        folder_review=draw(st.booleans()),
        source_id="a",
        ordinal=own,
        p_present=draw(prob),
        keywords=keywords,
        candidates=candidates,
        asked=frozenset(asked),
        answers=answers,
    )


@st.composite
def all_facts(draw: st.DrawFn) -> Facts:
    return Facts(
        status=draw(statuses),
        source_mode=draw(st.sampled_from(["folder", "free_style"])),
        zero_variance=draw(st.booleans()),
        below_min_side=draw(st.booleans()),
        file_flags=tuple(
            draw(st.lists(st.sampled_from(["too_large", "multi_frame"]), max_size=2, unique=True))
        ),
        is_rep=draw(st.booleans()),
        exact_duplicate_of_rep=draw(st.booleans()),
        flags=tuple(draw(flags)),
        route=draw(routes()),
    )


@given(all_facts(), st.one_of(st.none(), st.integers(1, 4)), st.booleans(), st.booleans())
def test_the_policy_is_deterministic_and_order_independent(
    f: Facts, max_tags: int | None, parent: bool, switch: bool
) -> None:
    p = policy(max_tags=max_tags, add_parent_tag=parent, keyword_auto_accept=switch)
    first = _decide(f, p)
    assert first == _decide(f, p)
    r = f.route
    shuffled_route = (
        None
        if r is None
        else RouteFact(
            **{
                **{s: getattr(r, s) for s in r.__slots__},
                "candidates": r.candidates[::-1],
                "keywords": r.keywords[::-1],
            }
        )
    )
    reordered = Facts(
        **{**{s: getattr(f, s) for s in f.__slots__}, "flags": f.flags[::-1], "route": shuffled_route}
    )
    assert _decide(reordered, p) == first


def _decide(f: Facts, p: object):  # type: ignore[no-untyped-def]
    from curation.decision import decide

    return decide(f, p)  # type: ignore[arg-type]


def _family(flag: str) -> str:
    """The evidence source of a flag, written here independently of `SIGNAL_SOURCE` (the oracle of the property)."""
    for prefix in ("watermark_", "nsfw_", "ai_metadata_"):
        if flag.startswith(prefix):
            return prefix
    if flag in ("low_quality", "over_compressed", "too_large", "multi_frame"):
        return "file_facts"
    if flag in ("text_heavy", "screenshot_document"):
        return "text"
    return flag


def _signals(f: Facts, weights: dict[str, int]) -> int:
    best: dict[str, int] = {}
    for x in f.flags:
        if x.action == "reject":
            fam = _family(x.flag)
            best[fam] = max(best.get(fam, 0), weights.get(x.flag, 1))
    return sum(best.values())


weights_st = st.fixed_dictionaries({"nsfw_explicit": st.integers(1, 2), "blur": st.integers(1, 4)})


@given(all_facts(), weights_st, st.booleans())
def test_reject_needs_at_least_two_independent_reject_signals_on_a_representative_that_is_not_a_hard_case(
    f: Facts, weights: dict[str, int], switch: bool
) -> None:
    """Decision 214, R-001: `reject` only with two independent reject signals; fewer (but one) go to review with the
    reject reason codes kept and the queue reason `single_signal_reject`; two or more always reject."""
    d = _decide(f, policy(signal_weights=weights, keyword_auto_accept=switch))
    reached = f.status == "ok" and f.is_rep and not f.zero_variance and not f.below_min_side
    rejects = {FLAG_REASON[x.flag] for x in f.flags if x.action == "reject"}
    n = _signals(f, weights)
    if d.outcome == "reject":
        assert reached and n >= 2
        assert set(d.reasons) == rejects and d.queue_reason is None
    if reached and n >= 2:
        assert d.outcome == "reject"
    if reached and rejects and n < 2:
        assert d.outcome == "review" and d.queue_reason == "single_signal_reject"
        assert rejects <= set(d.reasons)


@given(all_facts(), st.booleans())
def test_no_match_needs_two_agreeing_signals_and_no_doubt(f: Facts, switch: bool) -> None:
    d = _decide(f, policy(keyword_auto_accept=switch))
    if d.outcome != "no_match":
        return
    r = f.route
    assert (
        r is not None
        and f.source_mode == "folder"
        and f.is_rep
        and r.ordinal is not None
        and not r.folder_review
    )
    if r.band == "uncertain":
        a = r.answers.get(ask("own", ("a", r.ordinal)))
        assert a is not None and a.status == "ok" and a.p_present is not None and a.p_present <= ABSENT_MAX
        assert r.p_present is not None and r.p_present <= ROUTER_ABSENT
    else:
        assert r.band == "absent"
    for c in r.candidates:  # no candidate is present or undecided
        key = ask("candidate", ("a", c.ordinal))
        if key in r.asked:
            a = r.answers.get(key)
            assert (
                a is not None and a.status == "ok" and a.p_present is not None and a.p_present <= ABSENT_MAX
            )


@given(all_facts(), st.one_of(st.none(), st.integers(1, 4)), st.booleans())
def test_tags_are_distinct_run_keywords_within_max_tags_and_review_has_a_reason(
    f: Facts, max_tags: int | None, switch: bool
) -> None:
    d = _decide(f, policy(max_tags=max_tags, keyword_auto_accept=switch))
    run = BOOK.run_keywords()
    assert set(d.tags) <= run and len(set(map(BOOK.fold, d.tags))) == len(d.tags)
    if max_tags is not None:
        assert len(d.tags) <= max_tags
    if d.outcome != "keep":
        assert d.tags == ()
    assert (d.queue_reason is not None) == (d.outcome == "review")
    if d.outcome == "keep" and f.route is not None and f.source_mode == "folder" and not d.tags:
        raise AssertionError("a folder-mode keep carries tags")


@given(all_facts())
def test_no_keyword_is_kept_by_score_alone_when_the_switch_is_off(f: Facts) -> None:
    """T-KWLEAK: with `keyword_auto_accept` false a partial own concept keeps a keyword only on an S7 `verified` answer, so
    the own concept's tags appear only when some keyword has one (or a candidate is the own concept itself)."""
    r = f.route
    d = _decide(f, policy(keyword_auto_accept=False))
    if (
        d.outcome != "keep"
        or r is None
        or r.band != "partial"
        or r.ordinal != 0
        or any(c.ordinal == 0 for c in r.candidates)
    ):
        return
    verified = any(
        (a := r.answers.get(ask("keyword", CAT, k.keyword_index))) is not None
        and a.status == "ok"
        and a.verified
        for k in r.keywords
    )
    if not verified:
        own = {BOOK.fold(t) for t in BOOK.tags_of(CAT)}
        assert not own & {BOOK.fold(t) for t in d.tags}


def test_band_values_are_inside_the_unit_interval() -> None:
    assert 0.0 <= ABSENT_MAX < PRESENT_MIN <= 1.0  # the arbitrary test values obey the load rule
