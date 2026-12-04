"""Every row of the S8 decision table (docs/stages/S8-policy.md) on the pure policy, plus the failure paths and the verdict
application. The policy is called with plain facts: no storage, no profile (the bands are arbitrary valid values)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from curation.decision import Decision, Facts, Policy, RouteFact, TagBook, Verdict, apply_verdicts, decide
from curation.decision.errors import DecisionInputError
from curation.decision.policy import (
    FLAG_REASON,
    REJECT_MIN_SIGNALS,
    SIGNAL_SOURCE,
    CandidateFact,
    FlagFact,
    KeywordFact,
    VlmFact,
)
from curation.ground_truth.keywords import Compare
from curation.profile.enums import AI_MARKS

CAT, DOG, BIRD, FISH = ("a", 0), ("a", 1), ("a", 2), ("a", 3)
BOOK = TagBook(
    {CAT: ("Cat", "Feline"), DOG: ("Dog",), BIRD: ("Bird", "cat"), FISH: ("Fish",)},
    Compare("NFC", True),
)
PRESENT_MIN, ABSENT_MAX, ROUTER_ABSENT = 0.8, 0.2, 0.1  # test-only band values
ROUTER_PRESENT = (
    0.6  # test-only: the S6 cut a candidate must reach for a retag when no member's folder named it
)


class Related:
    """TEST DOUBLE of the tree: CAT and DOG are parent and child; BIRD and FISH are related."""

    def allowed_together(self, a: tuple[str, int], b: tuple[str, int]) -> bool:
        return {a, b} not in ({CAT, DOG}, {BIRD, FISH})

    def parents(self, c: tuple[str, int]) -> Sequence[tuple[str, int]]:
        return (CAT,) if c == DOG else ()


def policy(**over: object) -> Policy:
    base: dict[str, object] = {
        "signal_weights": {},
        "vlm_present_p_min": PRESENT_MIN,
        "vlm_absent_p_max": ABSENT_MAX,
        "vlm_candidate_present_p_min": PRESENT_MIN,  # T-VLMKINDS: test-only, the same band as the own kind
        "vlm_candidate_absent_p_max": ABSENT_MAX,
        "router_absent_p_max": ROUTER_ABSENT,
        "candidate_strong_p_min": ROUTER_PRESENT,
        "keyword_auto_accept": True,  # test-only: today's behaviour; the profile examples ship false
        "max_tags": None,
        "add_parent_tag": False,
        "book": BOOK,
    }
    base.update(over)
    return Policy(**base)  # type: ignore[arg-type]


def route(band: str, own: int | None = 0, **kw: object) -> RouteFact:
    base: dict[str, object] = {
        "band": band,
        "folder_review": False,
        "source_id": "a",
        "ordinal": own,
        "p_present": 0.5,
    }
    base.update(kw)
    return RouteFact(**base)  # type: ignore[arg-type]


def facts(r: RouteFact | None = None, /, **kw: object) -> Facts:
    base: dict[str, object] = {
        "status": "ok",
        "source_mode": "folder",
        "zero_variance": False,
        "below_min_side": False,
    }
    base.update(kw)
    return Facts(route=r, **base)  # type: ignore[arg-type]


def test_malformed_metadata_flag_survives_without_rejection() -> None:
    result = decide(facts(source_mode="free_style", file_flags=("metadata_invalid",)), policy())
    assert result.outcome == "keep"
    assert result.flags == ("metadata_invalid",)


@pytest.mark.parametrize("mark", [m for m in AI_MARKS if m != "exif_software"])
def test_metadata_mark_reasons_preserve_identity_and_action(mark: str) -> None:
    software = FlagFact("ai_metadata_exif_software", "flag")
    c2pa = FlagFact(f"ai_metadata_{mark}", "review")
    d = decide(facts(source_mode="free_style", flags=(software,)), policy())
    assert d.outcome == "keep" and d.flags == ("ai_metadata_exif_software",)
    d = decide(facts(source_mode="free_style", flags=(software, c2pa)), policy())
    assert d.outcome == "review" and d.reasons == (f"AI_METADATA_{mark.upper()}",)
    # one metadata reject is one signal (decision 214): it goes to review and keeps the mark's reason code
    d = decide(facts(source_mode="free_style", flags=(software, FlagFact(c2pa.flag, "reject"))), policy())
    assert (d.outcome, d.reasons, d.queue_reason) == (
        "review",
        (f"AI_METADATA_{mark.upper()}",),
        "single_signal_reject",
    )


def ask(kind: str, c: tuple[str, int], kw: int | None = None) -> tuple[str, str, int, int | None]:
    return (kind, c[0], c[1], kw)


def ok(p: float, verified: bool | None = None) -> VlmFact:
    return VlmFact("ok", p, verified)


# ---- hard reasons and duplicates -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("status", "outcome", "reason"),
    [
        ("non_image", "non_image", "NON_IMAGE"),
        ("corrupt", "invalid", "CORRUPT"),
        ("truncated", "invalid", "TRUNCATED"),
        ("animated", "invalid", "ANIMATED"),
    ],
)
def test_file_status_gives_a_hard_outcome_that_outranks_everything(
    status: str, outcome: str, reason: str
) -> None:
    f = facts(status=status, is_rep=False, flags=(FlagFact("watermark_obvious", "reject"),))
    d = decide(f, policy())
    assert (d.outcome, d.reasons, d.tags) == (outcome, (reason,), ())


@pytest.mark.parametrize(
    ("kw", "reason"), [({"zero_variance": True}, "ZERO_VARIANCE"), ({"below_min_side": True}, "TOO_SMALL")]
)
def test_features_give_invalid_before_duplicate_and_filters(kw: dict[str, bool], reason: str) -> None:
    d = decide(facts(is_rep=False, flags=(FlagFact("blur", "reject"),), **kw), policy())
    assert (d.outcome, d.reasons) == ("invalid", (reason,))


@pytest.mark.parametrize("status", ["unprocessed", "too_large"])
def test_undecided_file_goes_to_review_never_reject(status: str) -> None:
    d = decide(facts(status=status), policy())
    assert d.outcome == "review" and d.reasons == ("UNRESOLVED_REVIEW",) and d.queue_reason == status


def test_unknown_file_status_is_refused() -> None:
    with pytest.raises(DecisionInputError, match="files.status"):
        decide(facts(status="weird"), policy())


@pytest.mark.parametrize(("exact", "reason"), [(True, "EXACT_DUP"), (False, "NEAR_DUP")])
def test_non_representative_is_duplicate(exact: bool, reason: str) -> None:
    d = decide(facts(is_rep=False, exact_duplicate_of_rep=exact), policy())
    assert (d.outcome, d.reasons, d.tags) == ("duplicate", (reason,), ())


# ---- filters -----------------------------------------------------------------------------------------------------
def test_two_independent_reject_signals_give_reject_with_every_reason_code() -> None:
    fl = (
        FlagFact("nsfw_explicit", "reject"),
        FlagFact("watermark_obvious", "reject"),
        FlagFact("blur", "review"),
        FlagFact("text_heavy", "flag"),
    )
    d = decide(facts(flags=fl), policy())
    assert (d.outcome, d.reasons, d.queue_reason) == ("reject", ("NSFW", "WATERMARK"), None)
    assert d.flags == ("blur", "nsfw_explicit", "text_heavy", "watermark_obvious")


def test_one_reject_signal_goes_to_review_with_its_reason_and_the_review_reasons() -> None:
    fl = (
        FlagFact("nsfw_explicit", "reject"),
        FlagFact("blur", "review"),
        FlagFact("watermark_slight", "flag"),
    )
    d = decide(facts(flags=fl), policy())
    # the reject code is kept next to the review code; `single_signal_reject` wins over `filter` (decision 214)
    assert (d.outcome, d.reasons, d.queue_reason) == (
        "review",
        ("LOW_QUALITY", "NSFW"),
        "single_signal_reject",
    )
    assert d.flags == ("blur", "nsfw_explicit", "watermark_slight")


@pytest.mark.parametrize(
    "fl",
    [
        # one source, several flags: three levels of one detector; file facts under two reason-code-sharing flags
        (FlagFact("watermark_obvious", "reject"), FlagFact("watermark_slight", "reject")),
        (FlagFact("low_quality", "reject"), FlagFact("over_compressed", "reject")),
        (FlagFact("ai_metadata_png_prompt", "reject"), FlagFact("ai_metadata_c2pa", "reject")),
        (FlagFact("text_heavy", "reject"), FlagFact("screenshot_document", "reject")),
        (FlagFact("nsfw_suggestive", "reject"), FlagFact("nsfw_explicit", "reject")),
    ],
)
def test_several_flags_of_one_evidence_source_are_one_signal(fl: tuple[FlagFact, ...]) -> None:
    d = decide(facts(flags=fl), policy())
    assert (d.outcome, d.queue_reason) == ("review", "single_signal_reject")


def test_a_review_or_flag_action_is_not_a_reject_signal() -> None:
    fl: tuple[FlagFact, ...] = (
        FlagFact("watermark_obvious", "reject"),
        FlagFact("text_heavy", "review"),
        FlagFact("blur", "flag"),
    )
    assert decide(facts(flags=fl), policy()).outcome == "review"
    fl = (FlagFact("watermark_obvious", "reject"), FlagFact("blur", "flag"))
    assert decide(facts(flags=fl), policy()).queue_reason == "single_signal_reject"


def test_a_fused_flag_counts_as_the_models_s5_required_to_agree() -> None:
    lone_nsfw = (FlagFact("nsfw_explicit", "reject"),)
    assert decide(facts(flags=lone_nsfw), policy(signal_weights={"nsfw_explicit": 2})).outcome == "reject"
    assert decide(facts(flags=lone_nsfw), policy(signal_weights={"nsfw_explicit": 1})).outcome == "review"
    lone_blur = (FlagFact("blur", "reject"),)
    assert decide(facts(flags=lone_blur), policy(signal_weights={"blur": 2})).outcome == "reject"
    assert decide(facts(flags=lone_blur), policy(signal_weights={"blur": 1})).outcome == "review"
    # a weight of another flag does not leak: the suggestive level of NSFW needed no second model in S5
    suggestive = (FlagFact("nsfw_suggestive", "reject"),)
    assert decide(facts(flags=suggestive), policy(signal_weights={"nsfw_explicit": 2})).outcome == "review"


def test_the_weight_is_the_maximum_inside_a_source_never_the_sum() -> None:
    fl = (FlagFact("nsfw_explicit", "reject"), FlagFact("nsfw_suggestive", "reject"))
    assert decide(facts(flags=fl), policy(signal_weights={"nsfw_explicit": 1})).outcome == "review"
    # a fused flag next to a weaker flag of its own source stays at its own weight, and adds with another source
    assert decide(facts(flags=fl), policy(signal_weights={"nsfw_explicit": 2})).outcome == "reject"
    fl = (FlagFact("blur", "reject"), FlagFact("low_quality", "reject"))
    assert decide(facts(flags=fl), policy(signal_weights={"blur": 1})).outcome == "reject"


def test_the_flag_tables_agree_and_the_minimum_is_two() -> None:
    assert set(SIGNAL_SOURCE) == set(FLAG_REASON)  # a new flag must say which evidence it rests on
    assert REJECT_MIN_SIGNALS == 2  # R-001 and decision 214


def test_a_single_reject_never_outranks_a_hard_reason_or_a_duplicate() -> None:
    one = (FlagFact("watermark_obvious", "reject"),)
    assert decide(facts(flags=one, is_rep=False), policy()).outcome == "duplicate"
    assert decide(facts(flags=one, zero_variance=True), policy()).outcome == "invalid"
    assert decide(facts(flags=one, status="corrupt"), policy()).outcome == "invalid"


def test_a_single_reject_in_folder_mode_is_reviewed_before_any_concept_rule() -> None:
    one = (FlagFact("watermark_obvious", "reject"),)
    d = decide(facts(route("present"), flags=one), policy())
    assert (d.outcome, d.tags, d.queue_reason) == ("review", (), "single_signal_reject")


def test_review_action_queues_the_item_with_its_reason() -> None:
    d = decide(facts(flags=(FlagFact("text_heavy", "review"),)), policy())
    assert (d.outcome, d.reasons, d.queue_reason) == ("review", ("TEXT_HEAVY",), "filter")


def test_flag_action_only_records_the_flag_and_file_flags_are_listed() -> None:
    d = decide(
        facts(None, source_mode="free_style", flags=(FlagFact("blur", "flag"),), file_flags=("multi_frame",)),
        policy(),
    )
    assert (d.outcome, d.tags, d.flags) == ("keep", (), ("blur", "multi_frame"))


@pytest.mark.parametrize(("flag", "action"), [("blur", "delete"), ("made_up", "flag")])
def test_unknown_flag_or_action_is_refused(flag: str, action: str) -> None:
    with pytest.raises(DecisionInputError):
        decide(facts(flags=(FlagFact(flag, action),)), policy())


def test_free_style_has_no_tags_whatever_the_route() -> None:
    d = decide(facts(route("present"), source_mode="free_style"), policy())
    assert d == Decision("keep")


# ---- concepts: the table rows -------------------------------------------------------------------------------------------
def test_own_present_keeps_every_keyword() -> None:
    d = decide(facts(route("present")), policy())
    assert (d.outcome, d.tags, d.reasons) == ("keep", ("Cat", "Feline"), ())


def test_own_present_adds_other_present_concepts_highest_first_with_multi_concept() -> None:
    cands = (CandidateFact("a", 1, 0.5, "topk"), CandidateFact("a", 3, 0.9, "topk"))
    r = route(
        "present",
        candidates=cands,
        asked=frozenset({ask("candidate", DOG), ask("candidate", FISH)}),
        answers={ask("candidate", DOG): ok(0.85), ask("candidate", FISH): ok(0.95)},
    )
    d = decide(facts(r), policy())
    assert d.outcome == "keep" and d.reasons == ("MULTI_CONCEPT",)
    assert d.tags == ("Cat", "Feline", "Fish", "Dog")  # candidates by routing probability


def test_confirmed_child_displaces_parent_but_unlabelled_concepts_remain() -> None:
    cands = (CandidateFact("a", 1, 0.9, "topk"), CandidateFact("a", 2, 0.8, "topk"))
    r = route(
        "present",
        candidates=cands,
        asked=frozenset({ask("candidate", DOG), ask("candidate", BIRD)}),
        answers={ask("candidate", DOG): ok(0.9), ask("candidate", BIRD): ok(0.9)},
    )
    d = decide(facts(r), policy(relations=Related()))
    assert d.tags == ("Dog", "Bird", "Cat") and d.reasons == ("MULTI_CONCEPT",)


def test_unconfirmed_child_does_not_displace_parent() -> None:
    r = route("present", candidates=(CandidateFact("a", 1, 0.9, "topk"),))
    assert decide(facts(r), policy(relations=Related())).tags == ("Cat", "Feline")


@pytest.mark.parametrize("parent_is_own", [True, False])
def test_blocked_child_does_not_displace_parent(parent_is_own: bool) -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    decisions = {(0, 1): TreeDecision("parent", "user"), (1, 2): TreeDecision("related", "user")}
    relations = TreeRelations({"a": SourceRelations(decisions, 4, "d")})
    candidates = [(2, 0.95), (1, 0.9)] if parent_is_own else [(0, 0.99), (2, 0.95), (1, 0.9)]
    r = route(
        "present",
        own=0 if parent_is_own else 3,
        candidates=tuple(CandidateFact("a", ordinal, score, "topk") for ordinal, score in candidates),
        asked=frozenset(ask("candidate", ("a", ordinal)) for ordinal, _ in candidates),
        answers={ask("candidate", ("a", ordinal)): ok(score) for ordinal, score in candidates},
    )
    tags = decide(facts(r), policy(relations=relations)).tags
    assert "Feline" in tags and "Bird" in tags and "Dog" not in tags


def test_extra_parent_ranked_above_child_is_displaced() -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    relations = TreeRelations({"a": SourceRelations({(0, 1): TreeDecision("parent", "user")}, 4, "d")})
    r = route(
        "present",
        own=3,
        candidates=(CandidateFact("a", 0, 0.95, "topk"), CandidateFact("a", 1, 0.9, "topk")),
        asked=frozenset({ask("candidate", CAT), ask("candidate", DOG)}),
        answers={ask("candidate", CAT): ok(0.95), ask("candidate", DOG): ok(0.9)},
    )
    assert decide(facts(r), policy(relations=relations)).tags == ("Fish", "Dog")


def test_tree_direct_child_displaces_own_parent() -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    relations = TreeRelations({"a": SourceRelations({(0, 1): TreeDecision("parent", "user")}, 4, "d")})
    r = route(
        "present",
        candidates=(CandidateFact("a", 1, 0.9, "topk"),),
        asked=frozenset({ask("candidate", DOG)}),
        answers={ask("candidate", DOG): ok(0.9)},
    )
    result = decide(facts(r), policy(relations=relations))
    assert result.tags == ("Dog",)
    assert "MULTI_CONCEPT" not in result.reasons


def test_displaced_parent_does_not_block_related_candidate() -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    decisions = {(0, 1): TreeDecision("parent", "user"), (0, 2): TreeDecision("related", "user")}
    relations = TreeRelations({"a": SourceRelations(decisions, 4, "d")})
    r = route(
        "present",
        own=1,
        candidates=(CandidateFact("a", 0, 0.95, "topk"), CandidateFact("a", 2, 0.9, "topk")),
        asked=frozenset({ask("candidate", ("a", 0)), ask("candidate", ("a", 2))}),
        answers={ask("candidate", ("a", 0)): ok(0.95), ask("candidate", ("a", 2)): ok(0.9)},
    )
    result = decide(facts(r), policy(relations=relations))
    assert result.tags == ("Dog", "Bird", "Cat")
    assert "MULTI_CONCEPT" in result.reasons


def test_concept_cycle_hidden_by_same_returns() -> None:
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    paths = [str(root / "src"), str(root / "tests" / "decision")]
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    code = """
from test_s8_policy import facts, ok, route, ask, policy
from curation.concepts.tree.relations import Decision
from curation.decision import decide
from curation.decision.bind import TreeRelations
from curation.decision.inputs import SourceRelations
from curation.decision.policy import CandidateFact
edges = {(0,1): 'parent', (1,2): 'parent', (0,2): 'child',
         (0,3): 'same', (1,3): 'same', (2,3): 'same'}
rel = TreeRelations({'a': SourceRelations({k: Decision(v, 'user') for k, v in edges.items()}, 4, 'test')})
candidates = (CandidateFact('a', 1, 0.9, 'topk'), CandidateFact('a', 2, 0.8, 'topk'))
keys = [ask('candidate', ('a', i)) for i in (1, 2)]
r = route('present', own=0, candidates=candidates, asked=frozenset(keys), answers={k: ok(0.9) for k in keys})
assert decide(facts(r), policy(relations=rel)).tags == ('Cat', 'Feline', 'Dog', 'Bird')
class CyclicProvider:
    def parents(self, concept):
        return (('a', {0: 2, 1: 0, 2: 1}[concept[1]]),)
    def allowed_together(self, a, b):
        return a == b
try:
    decide(facts(r), policy(relations=CyclicProvider()))
except RuntimeError as error:
    assert 'concept selection did not converge' in str(error)
else:
    raise AssertionError('cyclic provider must fail clearly')
"""
    try:
        completed = subprocess.run(
            [sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=10
        )
    except subprocess.TimeoutExpired:
        pytest.fail("concept cycle did not terminate within 10 seconds")
    assert completed.returncode == 0, completed.stderr


def test_selection_rejects_repeating_provider_state() -> None:
    class CyclicProvider:
        calls = 0

        def parents(self, concept: tuple[str, int]) -> tuple[tuple[str, int], ...]:
            self.calls += 1
            if self.calls > 50:
                raise AssertionError("selection guard failed to stop the cycle")
            return (("a", {0: 2, 1: 0, 2: 1}[concept[1]]),)

        def allowed_together(self, a: tuple[str, int], b: tuple[str, int]) -> bool:
            return a == b

    candidates = (CandidateFact("a", 1, 0.9, "topk"), CandidateFact("a", 2, 0.8, "topk"))
    keys = [ask("candidate", ("a", i)) for i in (1, 2)]
    r = route(
        "present", own=0, candidates=candidates, asked=frozenset(keys), answers={k: ok(0.9) for k in keys}
    )
    with pytest.raises(RuntimeError, match="concept selection did not converge"):
        decide(facts(r), policy(relations=CyclicProvider()))


def test_tree_does_not_infer_a_grandparent_relation() -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    decisions = {(0, 1): TreeDecision("parent", "user"), (1, 3): TreeDecision("parent", "user")}
    relations = TreeRelations({"a": SourceRelations(decisions, 4, "d")})
    r = route(
        "present",
        candidates=(CandidateFact("a", 3, 0.9, "topk"),),
        asked=frozenset({ask("candidate", FISH)}),
        answers={ask("candidate", FISH): ok(0.9)},
    )
    assert decide(facts(r), policy(relations=relations)).tags == ("Cat", "Feline", "Fish")


def test_contradicted_model_parent_does_not_displace_own_tag() -> None:
    from curation.concepts.tree.relations import Decision as TreeDecision
    from curation.decision.bind import TreeRelations
    from curation.decision.inputs import SourceRelations

    decisions = {
        (0, 1): TreeDecision("parent", "model"),
        (0, 2): TreeDecision("same", "model"),
        (1, 2): TreeDecision("related", "model"),
    }
    relations = TreeRelations({"a": SourceRelations(decisions, 4, "d")})
    r = route(
        "present",
        candidates=(CandidateFact("a", 1, 0.9, "topk"),),
        asked=frozenset({ask("candidate", DOG)}),
        answers={ask("candidate", DOG): ok(0.9)},
    )
    assert decide(facts(r), policy(relations=relations)).tags == ("Cat", "Feline", "Dog")


@pytest.mark.parametrize(("score", "expected"), [(0.9, "reject"), (0.1, "review")])
def test_nsfw_agreement_from_s5_reaches_s8(root: Path, score: float, expected: str) -> None:
    import numpy as np
    from test_s5_filters import nsfw_images, only

    from curation.flags import ScoreColumn
    from curation.flags.filters import compute_flags
    from s5_helpers import s5_inputs, s5_settings

    x = s5_inputs(nsfw_images())
    x.scores["nudenet_explicit"] = ScoreColumn(np.array([3]), np.array([score]), [None], "test/nudenet")
    s = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7}})
    row = next(r for r in compute_flags(only(s, "nsfw"), x).rows if r.node == 3)
    d = decide(facts(flags=(FlagFact(row.flag, row.action),)), policy(signal_weights={"nsfw_explicit": 2}))
    assert d.outcome == expected


def test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured() -> None:
    r = route("present", own=1)
    assert decide(facts(r), policy(relations=Related())).tags == ("Dog",)
    assert decide(facts(r), policy(relations=Related(), add_parent_tag=True)).tags == ("Dog", "Cat", "Feline")
    assert decide(facts(r), policy(relations=Related(), add_parent_tag=True, max_tags=2)).tags == (
        "Dog",
        "Cat",
    )


def test_absent_with_no_other_present_is_no_match_with_empty_tags() -> None:
    d = decide(facts(route("absent")), policy())
    assert (d.outcome, d.tags, d.reasons) == ("no_match", (), ("NO_MATCH",))


def test_absent_with_another_concept_present_is_retagged() -> None:
    r = route(
        "absent",
        candidates=(CandidateFact("a", 1, 0.7, "topk"),),
        asked=frozenset({ask("candidate", DOG)}),
        answers={ask("candidate", DOG): ok(0.9)},
    )
    d = decide(facts(r), policy())
    assert (d.outcome, d.tags, d.reasons) == ("keep", ("Dog",), ("RETAGGED",))


def test_absent_with_a_candidate_that_has_no_usable_answer_is_review_not_no_match() -> None:
    for answers in (
        {},
        {ask("candidate", DOG): VlmFact("failed", None)},
        {ask("candidate", DOG): VlmFact("ok", None)},
        {ask("candidate", DOG): ok(0.5)},
    ):  # unadjudicated, failed, uncalibrated, between the cut points
        r = route(
            "absent",
            candidates=(CandidateFact("a", 1, 0.7, "topk"),),
            asked=frozenset({ask("candidate", DOG)}),
            answers=answers,
        )
        d = decide(facts(r), policy())
        assert (d.outcome, d.reasons) == ("review", ("UNCERTAIN_CONCEPT",)), answers


def test_a_candidate_the_queue_never_held_is_not_doubt() -> None:
    r = route(
        "absent", candidates=(CandidateFact("a", 1, 0.7, "topk"),)
    )  # cut by vlm.max_calls_per_cluster: not asked
    assert decide(facts(r), policy()).outcome == "no_match"


def test_a_candidate_with_a_confident_no_does_not_block_no_match() -> None:
    r = route(
        "absent",
        candidates=(CandidateFact("a", 1, 0.7, "topk"),),
        asked=frozenset({ask("candidate", DOG)}),
        answers={ask("candidate", DOG): ok(0.05)},
    )
    assert decide(facts(r), policy()).outcome == "no_match"


# ---- the uncertain band ------------------------------------------------------------------------------------------------
OWN_Q = ask("own", CAT)


def test_unfitted_router_absent_cut_sends_vlm_no_to_review() -> None:
    r = route("uncertain", p_present=0.0, asked=frozenset({OWN_Q}), answers={OWN_Q: ok(0.0)})
    d = decide(facts(r), policy(router_absent_p_max=None))
    assert (d.outcome, d.reasons, d.queue_reason) == ("review", ("UNCERTAIN_CONCEPT",), "uncertain_concept")
    assert decide(facts(r), policy()).outcome == "no_match"


def test_high_router_score_with_exhausted_verifier_stays_in_review() -> None:
    r = route(
        "uncertain",
        p_present=0.99,
        asked=frozenset({OWN_Q}),
        answers={OWN_Q: VlmFact("unadjudicated", None)},
    )
    d = decide(facts(r), policy())
    assert (d.outcome, d.reasons, d.queue_reason) == ("review", ("UNCERTAIN_CONCEPT",), "uncertain_concept")


@pytest.mark.parametrize(
    ("answer", "router_p", "outcome"),
    [
        (ok(0.8), 0.5, "keep"),  # at the present cut point
        (ok(0.79), 0.5, "review"),  # just below it
        (ok(0.2), 0.1, "no_match"),  # a confident VLM no and the router's low score: two signals
        (ok(0.2), 0.11, "review"),  # the VLM alone is one signal
        (ok(0.5), 0.0, "review"),  # between the cut points
        (None, 0.0, "review"),  # unadjudicated (no row)
        (VlmFact("refused", None), 0.0, "review"),
        (VlmFact("schema_invalid", None), 0.0, "review"),
        (VlmFact("non_letter_first_token", None), 0.0, "review"),
        (VlmFact("unadjudicated", None), 0.0, "review"),
        (VlmFact("ok", None), 0.0, "review"),  # no calibrated probability
    ],
)
def test_uncertain_band_follows_the_vlm_answer_and_needs_two_signals_for_absent(
    answer: VlmFact | None, router_p: float, outcome: str
) -> None:
    r = route(
        "uncertain",
        p_present=router_p,
        asked=frozenset({OWN_Q}),
        answers={} if answer is None else {OWN_Q: answer},
    )
    d = decide(facts(r), policy())
    assert d.outcome == outcome
    if outcome == "keep":
        assert d.tags == ("Cat", "Feline")
    if outcome == "review":
        assert d.reasons == ("UNCERTAIN_CONCEPT",) and d.queue_reason == "uncertain_concept"


# ---- the partial band --------------------------------------------------------------------------------------------------
def test_partial_keeps_the_keywords_present_by_score_or_verified() -> None:
    kws = (KeywordFact(0, True), KeywordFact(1, False))
    asked = frozenset({ask("keyword", CAT, 1)})
    d = decide(
        facts(route("partial", keywords=kws, asked=asked, answers={ask("keyword", CAT, 1): ok(0.9, True)})),
        policy(),
    )
    assert (d.outcome, d.tags, d.reasons) == ("keep", ("Cat", "Feline"), ())  # every keyword: not a subset
    d = decide(
        facts(route("partial", keywords=kws, asked=asked, answers={ask("keyword", CAT, 1): ok(0.1, False)})),
        policy(),
    )
    assert (d.outcome, d.tags, d.reasons) == ("keep", ("Cat",), ("KEYWORD_SUBSET",))


def test_partial_with_a_verified_keyword_of_another_concept_is_also_retagged() -> None:
    kws = (KeywordFact(0, True), KeywordFact(1, False))
    r = route(
        "partial",
        keywords=kws,
        candidates=(CandidateFact("a", 1, 0.8, "topk"),),
        asked=frozenset({ask("keyword", CAT, 1), ask("candidate", DOG)}),
        answers={ask("keyword", CAT, 1): ok(0.1, False), ask("candidate", DOG): ok(0.9)},
    )
    d = decide(facts(r), policy())
    assert (d.tags, d.reasons) == (("Cat", "Dog"), ("KEYWORD_SUBSET", "RETAGGED"))


def test_partial_with_none_verified_or_budget_spent_is_review_never_reject_or_no_match() -> None:
    kws = (KeywordFact(0, False), KeywordFact(1, False))
    no_answers: dict[tuple[str, str, int, int | None], VlmFact] = {}
    for asked in (frozenset[tuple[str, str, int, int | None]](), frozenset({ask("keyword", CAT, 0)})):
        d = decide(facts(route("partial", keywords=kws, asked=asked, answers=no_answers)), policy())
        assert (d.outcome, d.reasons) == ("review", ("UNCERTAIN_CONCEPT",))


def test_partial_keyword_by_score_alone_goes_to_review_when_auto_accept_off() -> None:
    kws = (KeywordFact(0, True), KeywordFact(1, True))  # S6 says both keywords pass the score cut
    r = route("partial", keywords=kws)  # nothing was answered (budget spent or unusable)
    on = decide(facts(r), policy(keyword_auto_accept=True))
    assert (on.outcome, on.tags) == ("keep", ("Cat", "Feline"))  # the switch on keeps today's behaviour
    off = decide(facts(r), policy(keyword_auto_accept=False))
    assert (off.outcome, off.reasons, off.queue_reason) == (
        "review",
        ("UNCERTAIN_CONCEPT",),
        "uncertain_concept",
    )
    assert off.tags == ()


def test_partial_keyword_by_score_and_vlm_yes_keeps() -> None:
    kws = (KeywordFact(0, True), KeywordFact(1, True))
    answers = {ask("keyword", CAT, 0): ok(0.9, True)}
    r = route("partial", keywords=kws, asked=frozenset({ask("keyword", CAT, 0)}), answers=answers)
    d = decide(facts(r), policy(keyword_auto_accept=False))
    assert (d.outcome, d.tags, d.reasons) == (
        "keep",
        ("Cat",),
        ("KEYWORD_SUBSET",),
    )  # only the keyword with a yes
    both = {ask("keyword", CAT, 0): ok(0.9, True), ask("keyword", CAT, 1): ok(0.9, True)}
    r = route("partial", keywords=kws, asked=frozenset(both), answers=both)
    d = decide(facts(r), policy(keyword_auto_accept=False))
    assert (d.outcome, d.tags, d.reasons) == ("keep", ("Cat", "Feline"), ())
    no = {ask("keyword", CAT, 0): ok(0.1, False)}
    r = route("partial", keywords=kws, asked=frozenset(no), answers=no)
    assert decide(facts(r), policy(keyword_auto_accept=False)).outcome == "review"  # a no is not a yes either


def _retag_route(via: str, p: float | None, answer: VlmFact | None, band: str = "absent") -> RouteFact:
    key = ask("candidate", DOG)
    return route(
        band,
        candidates=(CandidateFact("a", 1, p, via),),
        asked=frozenset({key}),
        answers={} if answer is None else {key: answer},
        keywords=(KeywordFact(0, False), KeywordFact(1, False)),
    )


def test_retagged_candidate_needs_router_evidence_and_vlm_yes() -> None:
    strong_cases = (
        ("member_folder", None),  # a near-duplicate member's folder: no S6 probability needed
        ("topk+member_folder", 0.1),
        ("topk", ROUTER_PRESENT),  # at the fitted present cut
        ("topk", 0.95),
    )
    for via, p in strong_cases:
        d = decide(facts(_retag_route(via, p, ok(0.9))), policy())
        assert (d.outcome, d.tags, d.reasons) == ("keep", ("Dog",), ("RETAGGED",)), (via, p)
        # strong evidence without the VLM's yes is not a retag
        assert decide(facts(_retag_route(via, p, ok(0.5))), policy()).outcome == "review", (via, p)
        assert decide(facts(_retag_route(via, p, None)), policy()).outcome == "review", (via, p)
    # a VLM yes alone is doubt, never a keep and never `no_match` (R-001)
    for p in (0.2, ROUTER_PRESENT - 0.01, None):
        d = decide(facts(_retag_route("topk", p, ok(0.9))), policy())
        assert (d.outcome, d.reasons) == ("review", ("UNCERTAIN_CONCEPT",)), p
    # the candidate cut is not fitted: no score evidence, only the member route
    unfitted = policy(candidate_strong_p_min=None)
    assert decide(facts(_retag_route("topk", 1.0, ok(0.9))), unfitted).outcome == "review"
    assert decide(facts(_retag_route("member_folder", None, ok(0.9))), unfitted).outcome == "keep"
    # a partial own concept keeps its verified keywords; the retag tag follows only with strong evidence, and a present
    # candidate without it is review, never dropped (R-001; see the class tests below)
    own_yes = {ask("keyword", CAT, 0): ok(0.9, True)}
    for via, p, outcome, tags in (
        ("topk", 0.2, "review", ()),
        ("topk", ROUTER_PRESENT, "keep", ("Cat", "Dog")),
        ("member_folder", None, "keep", ("Cat", "Dog")),
    ):
        r = _retag_route(via, p, ok(0.9), band="partial")
        r = replace(r, asked=r.asked | {ask("keyword", CAT, 0)}, answers={**r.answers, **own_yes})
        d = decide(facts(r), policy(keyword_auto_accept=False))
        assert d.outcome == outcome and d.tags == tags, (via, d)
        assert ("RETAGGED" in d.reasons) is (len(tags) == 2), (via, d.reasons)


def test_the_strong_cut_is_the_candidate_cut_not_the_own_present_cut() -> None:
    """T-CANDKEYS (decision 242): a non-default cut moves the verdict of a candidate with a fixed score."""
    route = _retag_route("topk", 0.75, ok(0.9))
    assert decide(facts(route), policy(candidate_strong_p_min=0.7)).outcome == "keep"
    assert decide(facts(route), policy(candidate_strong_p_min=0.8)).outcome == "review"
    assert decide(facts(route), policy(candidate_strong_p_min=0.75)).outcome == "keep"  # at the cut counts


def test_a_candidate_answer_follows_the_candidate_cuts_and_an_own_answer_the_own_cuts() -> None:
    """T-VLMKINDS: the candidate kind's calibrated probability is read against its own pair, never the own kind's."""
    route = _retag_route("topk", 0.75, ok(0.75))  # 0.75: between the own cuts (0.2, 0.8)
    assert (
        decide(facts(route), policy(vlm_candidate_present_p_min=0.7)).outcome == "keep"
    )  # present for the candidate
    assert (
        decide(facts(route), policy(vlm_candidate_present_p_min=0.8)).outcome == "review"
    )  # at the own cut: no
    # the own cut moves nothing for a candidate answer
    assert (
        decide(facts(route), policy(vlm_present_p_min=0.9, vlm_candidate_present_p_min=0.7)).outcome == "keep"
    )
    assert (
        decide(facts(route), policy(vlm_present_p_min=0.5, vlm_candidate_present_p_min=0.8)).outcome
        == "review"
    )


def test_unfitted_candidate_cuts_leave_every_asked_candidate_uncertain_never_present_or_absent() -> None:
    """Sentinel -> None -> UNCERTAIN (review), whatever the answer says; the own kind is untouched."""
    unfitted = policy(vlm_candidate_present_p_min=None, vlm_candidate_absent_p_max=None)
    for q in (0.0, 0.5, 1.0):
        route = _retag_route("topk", 1.0, ok(q))
        d = decide(facts(route), unfitted)
        assert d.outcome == "review", q
        assert d.outcome != "no_match" and d.reasons != ("RETAGGED",), q


def test_a_confident_candidate_absent_needs_the_candidate_absent_cut() -> None:
    """The candidate absent cut also unlocks `no_match`; a non-default value moves the verdict."""
    r = route(
        "absent",
        candidates=(CandidateFact("a", 1, 0.7, "topk"),),
        asked=frozenset({ask("candidate", DOG)}),
        answers={
            ask("candidate", DOG): ok(0.25)
        },  # above the own absent cut 0.2, below the candidate cut 0.3
    )
    assert decide(facts(r), policy(vlm_candidate_absent_p_max=0.3)).outcome == "no_match"
    unsure = decide(facts(r), policy(vlm_candidate_absent_p_max=0.2))
    assert (unsure.outcome, unsure.reasons) == ("review", ("UNCERTAIN_CONCEPT",))
    # the own absent cut does not stand in for it
    assert decide(facts(r), policy(vlm_absent_p_max=0.4, vlm_candidate_absent_p_max=0.2)).outcome == "review"


def test_an_unfitted_strong_cut_sends_every_candidate_that_needs_score_evidence_to_review() -> None:
    """Decision 242 answer 4: never silently untagged, never auto-accepted; review with a reason code."""
    unfitted = policy(candidate_strong_p_min=None)
    own_yes = {ask("keyword", CAT, 0): ok(0.9, True)}
    for via, p, outcome in (("topk", 0.95, "review"), ("member_folder", None, "keep")):
        r = _retag_route(via, p, ok(0.9), band="partial")
        r = replace(r, asked=r.asked | {ask("keyword", CAT, 0)}, answers={**r.answers, **own_yes})
        d = decide(facts(r), replace(unfitted, keyword_auto_accept=False))
        assert d.outcome == outcome, (via, d)
        if outcome == "review":
            assert (d.reasons, d.queue_reason) == (("UNCERTAIN_CONCEPT",), "uncertain_concept")


def _two_candidates(band: str, p_dog: float, via_dog: str = "topk", p_bird: float = 0.95) -> RouteFact:
    """Own concept `band`, a present Dog candidate and a present Bird candidate (Bird scores `p_bird`, via `topk`)."""
    own_yes = {ask("keyword", CAT, 0): ok(0.9, True)}
    r = route(
        band,
        keywords=(KeywordFact(0, False), KeywordFact(1, False)),
        candidates=(CandidateFact("a", 1, p_dog, via_dog), CandidateFact("a", 2, p_bird, "topk")),
        asked=frozenset({ask("candidate", DOG), ask("candidate", BIRD)}),
        answers={ask("candidate", DOG): ok(0.9), ask("candidate", BIRD): ok(0.9)},
    )
    if band == "partial":
        r = replace(r, asked=r.asked | {ask("keyword", CAT, 0)}, answers={**r.answers, **own_yes})
    return r


@pytest.mark.parametrize("band", ["partial", "absent"])
def test_a_present_candidate_below_the_fitted_strong_cut_goes_to_review_never_silently_dropped(
    band: str,
) -> None:
    """The class of the silent drop: a candidate present by the VLM yes that misses the fitted strong cut is doubt (R-001),
    alone or next to a strong one, in the partial-subset branch and in the absent branch; the unfitted cut routes the same."""
    cut = ROUTER_PRESENT  # the policy() default of `candidate_strong_p_min`
    below = 0.2
    # alone: below the cut
    for strong_policy in (
        policy(keyword_auto_accept=False),
        policy(keyword_auto_accept=False, candidate_strong_p_min=None),
    ):
        r = _retag_route("topk", below, ok(0.9), band=band)
        if band == "partial":
            r = replace(
                r,
                asked=r.asked | {ask("keyword", CAT, 0)},
                answers={**r.answers, ask("keyword", CAT, 0): ok(0.9, True)},
            )
        d = decide(facts(r), strong_policy)
        assert (d.outcome, d.reasons, d.queue_reason) == (
            "review",
            ("UNCERTAIN_CONCEPT",),
            "uncertain_concept",
        )
        assert d.tags == ()
    # next to a strong one (Bird at 0.95 >= cut, Dog below): the strong tag may not hide the weak one
    d = decide(facts(_two_candidates(band, below)), policy(keyword_auto_accept=False))
    assert (d.outcome, d.reasons, d.queue_reason) == ("review", ("UNCERTAIN_CONCEPT",), "uncertain_concept")
    # both strong (Dog by the member route, Bird by score): kept, nothing dropped
    d = decide(
        facts(_two_candidates(band, below, via_dog="member_folder")), policy(keyword_auto_accept=False)
    )
    assert d.outcome == "keep" and {"Dog", "Bird"} <= set(d.tags) and "RETAGGED" in d.reasons
    # the cut decides the verdict: lowering it below Dog's score keeps both
    d = decide(
        facts(_two_candidates(band, 0.5)), policy(keyword_auto_accept=False, candidate_strong_p_min=0.4)
    )
    assert d.outcome == "keep" and {"Dog", "Bird"} <= set(d.tags)
    d = decide(
        facts(_two_candidates(band, 0.5)), policy(keyword_auto_accept=False, candidate_strong_p_min=cut)
    )
    assert d.outcome == "review"


# ---- routing facts that send the item to review -----------------------------------------------------------------------------
def test_unhealthy_folder_is_review_with_its_reason() -> None:
    d = decide(facts(route("present", folder_review=True)), policy())
    assert (d.outcome, d.reasons, d.queue_reason) == ("review", ("FOLDER_UNHEALTHY",), "folder_unhealthy")


@pytest.mark.parametrize("r", [None, route("general_only", own=None)])
def test_a_folder_mode_representative_without_concept_evidence_is_review(r: RouteFact | None) -> None:
    assert decide(facts(r), policy()).reasons == ("UNCERTAIN_CONCEPT",)


def test_a_concept_the_run_does_not_have_and_an_unknown_band_are_refused() -> None:
    with pytest.raises(DecisionInputError, match="S3 concepts"):
        decide(facts(route("present", own=9)), policy())
    with pytest.raises(DecisionInputError, match="band"):
        decide(facts(route("sideways")), policy())


# ---- verdicts ------------------------------------------------------------------------------------------------------------
def queued() -> Decision:
    return decide(facts(route("uncertain")), policy())


def test_keep_verdict_is_final_evidence_and_maps_tags_to_the_runs_spelling() -> None:
    d, state = apply_verdicts(queued(), [Verdict("keep", ("DOG", "dog", "feline"))], policy())
    assert (d.outcome, d.tags, d.reasons, state) == ("keep", ("Dog", "Feline"), (), "applied")


def test_keep_verdict_with_a_tag_outside_the_run_is_stale_and_the_item_stays_queued() -> None:
    d, state = apply_verdicts(queued(), [Verdict("keep", ("Dog", "Unicorn"))], policy())
    assert d.outcome == "review" and state == "stale"


def test_reject_unsure_and_refused_verdicts() -> None:
    # decision 375: one judge's reject never removes; two independent judges' rejects do
    d, state = apply_verdicts(queued(), [Verdict("reject", (), "agent:a")], policy())
    assert (d.outcome, d.reasons, state) == (
        "review",
        ("UNCERTAIN_CONCEPT", "UNCONFIRMED_REJECT"),
        "second_judge",
    )
    two = [Verdict("reject", (), "agent:a"), Verdict("reject", (), "agent:b")]
    d, state = apply_verdicts(queued(), two, policy())
    assert (d.outcome, d.reasons, state) == ("reject", ("REVIEW_REJECT",), "applied")
    for v in ("unsure", "refused"):
        d, state = apply_verdicts(queued(), [Verdict(v)], policy())
        assert (d.outcome, d.reasons, state) == ("review", ("UNRESOLVED_REVIEW",), "unresolved")


def test_a_verdict_never_changes_a_decision_that_is_not_in_review() -> None:
    d = decide(facts(route("present")), policy())
    assert apply_verdicts(d, [Verdict("reject")], policy()) == (d, "none")
    assert apply_verdicts(queued(), [], policy())[1] == "none"
    with pytest.raises(DecisionInputError):
        apply_verdicts(queued(), [Verdict("maybe")], policy())


# ---- T-CTXGEN: tags whose keyword text the VLM wrote (design change a) ----------------------------------------------
GEN_BOOK = TagBook(
    {CAT: ("Cat", "Feline"), DOG: ("Dog",), BIRD: ("Bird", "cat"), FISH: ("Fish",)},
    Compare("NFC", True),
    generated=(BIRD,),
)


def test_a_tag_is_generated_only_when_every_concept_that_gave_it_here_is_generated() -> None:
    alone = decide(facts(route("present", own=2)), policy(book=GEN_BOOK))
    assert alone.tags == ("Bird", "Cat") and alone.generated_tags == ("Bird", "Cat")
    # CAT (a real text) also gives `Cat` to this occurrence, so only `Bird` stays generated
    r = route(
        "present",
        own=2,
        candidates=(CandidateFact("a", 0, 0.9, "topk"),),
        asked=frozenset({ask("candidate", CAT)}),
        answers={ask("candidate", CAT): ok(0.9)},
    )
    both = decide(facts(r), policy(book=GEN_BOOK))
    assert both.tags == ("Bird", "Cat", "Feline") and both.generated_tags == ("Bird",)
    # the same occurrence with no generated concept in the run: nothing is generated
    assert decide(facts(r), policy()).generated_tags == ()


def test_generated_tags_follow_the_max_tags_cut_and_a_parent_tag() -> None:
    cut = decide(facts(route("present", own=2)), policy(book=GEN_BOOK, max_tags=1))
    assert cut.tags == ("Bird",) and cut.generated_tags == ("Bird",)
    child = TagBook({CAT: ("Cat",), DOG: ("Dog",)}, Compare("NFC", True), generated=(DOG,))
    d = decide(
        facts(route("present", own=1)),
        policy(book=child, add_parent_tag=True, relations=Related()),
    )
    assert d.tags == ("Dog", "Cat") and d.generated_tags == ("Dog",)  # the real parent's tag is not generated


def test_a_doubt_kept_flagged_carries_the_generated_tags_of_the_later_rules() -> None:
    f = facts(route("present", own=2), flags=(FlagFact("blur", "review"),))
    d = decide(f, policy(book=GEN_BOOK, uncertain_action={"filter": "keep_flagged"}))
    assert d.uncertain and d.generated_tags == ("Bird", "Cat")


def test_a_keep_verdict_marks_a_tag_generated_by_the_q3_definition() -> None:
    """Decision 330 Q3 (fix round 1, F3): a held tag keeps its mark; a tag the decision did not hold is generated when
    every concept of the run holding its keyword is generated."""
    held = Decision("keep", ("Bird", "Cat"), uncertain=True, generated_tags=("Bird", "Cat"))
    d, state = apply_verdicts(held, [Verdict("keep", ("bird", "Dog"))], policy(book=GEN_BOOK))
    assert state == "applied" and d.tags == ("Bird", "Dog") and d.generated_tags == ("Bird",)
    # a review decision holds no tag: `Bird` only the generated BIRD holds is marked; `Cat` (also the real CAT's) and
    # `Dog` (the real DOG's) are not
    review, _ = apply_verdicts(queued(), [Verdict("keep", ("Bird", "Dog", "cat"))], policy(book=GEN_BOOK))
    assert review.tags == ("Bird", "Dog", "Cat") and review.generated_tags == ("Bird",)
    # a held tag a real concept gave to this occurrence stays unmarked, even though only BIRD holds it in the book
    real, _ = apply_verdicts(
        Decision("keep", ("Bird",), uncertain=True), [Verdict("keep", ("Bird",))], policy(book=GEN_BOOK)
    )
    assert real.generated_tags == ()
    assert GEN_BOOK.only_generated("bird") and not GEN_BOOK.only_generated("cat")
    assert not GEN_BOOK.only_generated("zebra")  # not a keyword of the run


def test_a_generated_concept_the_run_does_not_have_is_refused() -> None:
    with pytest.raises(DecisionInputError, match="not concepts of the run"):
        TagBook({CAT: ("Cat",)}, Compare("NFC", True), generated=(DOG,))
