"""Decision 375 (T-R001, R-001): one agent `reject` never removes an image. A review `reject` removes only when at least
`decision.reject_min_judges` independent judges (the user, or distinct agent families) reject it and none keeps it; any
other `reject` keeps the image, with `uncertain` or in review, and the reason code `UNCONFIRMED_REJECT`. Unit tests of the
pure rule, Hypothesis properties (derandomized `ci` profile), the settings key and the S8 stage."""

from __future__ import annotations

import copy
import itertools
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import MemInputs, set_in, settings, values, world
from test_s8_policy import policy, queued
from test_s8_stage import rows_of, verdict

from curation.decision import DecisionConfigError, DecisionInputError, Verdict, apply_verdicts, run_decisions
from curation.decision.policy import Decision, lead_verdict, reject_confirmed
from curation.decision.tables import DECISIONS_FILE, QUEUE_FILE
from curation.decision.verdicts import judge_of, panel
from curation.profile.enums import REJECT_MIN_JUDGES_FLOOR
from curation.profile.sentinels import Sentinel
from stage_helpers import open_store

A, B, C, USER = "agent:a", "agent:b", "agent:c", "user"
JUDGES = [USER, A, B, C]


def rej(judge: str) -> Verdict:
    return Verdict("reject", (), judge)


def keep(judge: str) -> Verdict:
    return Verdict("keep", ("dog",), judge)


# ---- the pure rule -----------------------------------------------------------------------------------------------------
def test_one_reject_keeps_the_review_item_with_the_unconfirmed_code() -> None:
    d, state = apply_verdicts(queued(), [rej(A)], policy())
    assert (d.outcome, d.reasons, state) == (
        "review",
        ("UNCERTAIN_CONCEPT", "UNCONFIRMED_REJECT"),
        "second_judge",
    )
    assert d.queue_reason == queued().queue_reason  # still queued for the same reason


def test_two_independent_judges_remove_and_the_user_counts_as_a_judge() -> None:
    for pair in ([rej(A), rej(B)], [rej(USER), rej(A)], [rej(B), rej(USER)]):
        d, state = apply_verdicts(queued(), pair, policy())
        assert (d.outcome, d.reasons, state) == ("reject", ("REVIEW_REJECT",), "applied")


def test_with_the_key_off_a_lone_user_reject_is_one_judge_and_does_not_remove() -> None:
    """Decision 375 restored: `decision.user_reject_final: false` makes the user one judge like any agent."""
    off = policy(user_reject_final=False)
    d, state = apply_verdicts(queued(), [rej(USER)], off)
    assert (d.outcome, state) == ("review", "second_judge")
    d, state = apply_verdicts(queued(), [rej(USER), keep(A)], off)  # dissent blocks, as before decision 387
    assert (d.outcome, state) == ("review", "second_judge")


# ---- decision 387: a user reject is final -------------------------------------------------------------------------------
FINAL = policy(user_reject_final=True)


def test_a_lone_user_reject_is_final_and_removes() -> None:
    d, state = apply_verdicts(queued(), [rej(USER)], FINAL)
    assert (d.outcome, d.tags, d.reasons, state) == ("reject", (), ("USER_REJECT",), "applied")
    held = Decision(
        "keep",
        ("Dog",),
        flags=("uncertain",),
        reasons=("UNCERTAIN_CONCEPT",),
        queue_reason="x",
        uncertain=True,
    )
    d, state = apply_verdicts(held, [rej(USER)], FINAL)  # a kept-in-doubt image too
    assert (d.outcome, d.uncertain, d.reasons, state) == ("reject", False, ("USER_REJECT",), "applied")


def test_a_user_reject_beats_an_agent_keep_the_user_is_gold() -> None:
    for pan in ([rej(USER), keep(A)], [keep(A), rej(USER), keep(B)]):
        d, state = apply_verdicts(queued(), pan, FINAL)
        assert (d.outcome, d.reasons, state) == ("reject", ("USER_REJECT",), "applied")


def test_user_and_agent_reject_keep_the_review_reason_with_dissent() -> None:
    d, state = apply_verdicts(queued(), [rej(USER), rej(A), keep(B)], FINAL)
    assert (d.outcome, d.reasons, state) == ("reject", ("REVIEW_REJECT",), "applied")


def test_a_user_keep_beats_agent_rejects_with_the_key_on() -> None:
    d, state = apply_verdicts(queued(), [keep(USER), rej(A), rej(B), rej(C)], FINAL)
    assert (d.outcome, d.tags, state) == ("keep", ("Dog",), "applied")


def test_a_user_unsure_or_refused_is_not_a_reject_and_agent_rejects_stay_ruled_by_the_floor() -> None:
    for kind in ("unsure", "refused"):
        user = Verdict(kind, (), USER)
        d, state = apply_verdicts(queued(), [user, rej(A), rej(B)], FINAL)
        assert (d.outcome, d.reasons, state) == ("review", ("UNRESOLVED_REVIEW",), "unresolved")
        d, state = apply_verdicts(queued(), [user], FINAL)
        assert (d.outcome, state) == ("review", "unresolved")


def test_agents_alone_keep_the_two_judge_floor_with_the_key_on() -> None:
    assert apply_verdicts(queued(), [rej(A)], FINAL)[0].outcome == "review"
    assert apply_verdicts(queued(), [rej(A), rej(B)], FINAL)[0].outcome == "reject"
    assert apply_verdicts(queued(), [rej(A), rej(B), keep(C)], FINAL)[0].outcome == "review"
    assert not reject_confirmed([rej(A)], 2, True) and reject_confirmed([rej(USER)], 2, True)
    assert not reject_confirmed([rej(USER)], 2, False)


# ---- independence is read from the verdict rows' own provenance columns -------------------------------------------------
def row(
    agent: str | None, model: str, at: str | None, v: str = "reject", source: str = "agent"
) -> dict[str, Any]:
    return {
        **verdict("dogs/2.jpg", v, ["dog"] if v == "keep" else None, source=source, at=at),
        "agent": agent,
        "model": model,
    }


def test_judge_of_reads_source_and_agent_only() -> None:
    assert judge_of(row("claude", "m1", None)) == judge_of(row(" Claude ", "m2", None)) == "agent:claude"
    assert (
        judge_of(row("claude", "m1", None, source="user"))
        == "user"
        == judge_of(row(None, "x", None, source="user"))
    )
    assert judge_of(row("gemini", "m1", None)) != judge_of(row("claude", "m1", None))
    assert judge_of(row(None, "m", None)) == "agent:"  # an unnamed agent is one judge, never several


def test_two_runs_of_one_family_are_one_judge_and_the_later_run_wins() -> None:
    rows = [
        row("claude", "m1", "2026-11-12T10:00:00+00:00"),
        row("Claude", "m2", "2026-11-13T10:00:00+00:00"),
    ]
    (key,) = {tuple(sorted((k,)))[0] for k in panel(rows, key=lambda r: "k")}
    assert len(panel(rows, key=lambda r: key)[key]) == 1
    later_keep = [*rows, row("claude", "m3", "2026-11-14T10:00:00+00:00", "keep")]
    assert [r["verdict"] for r in panel(later_keep, key=lambda r: "k")["k"]] == ["keep"]


def test_rows_of_one_family_never_reach_the_removal_count() -> None:
    rows = [row("claude", f"m{i}", f"2026-11-1{i}T10:00:00+00:00") for i in range(1, 5)]
    judges = [Verdict(r["verdict"], (), judge_of(r)) for r in panel(rows, key=lambda r: "k")["k"]]
    assert apply_verdicts(queued(), judges, policy())[0].outcome == "review"


# ---- properties -------------------------------------------------------------------------------------------------------------
kinds = st.sampled_from(["keep", "reject", "unsure", "refused"])


@st.composite
def panels(draw: st.DrawFn) -> list[Verdict]:
    who = draw(st.lists(st.sampled_from(JUDGES), unique=True, max_size=len(JUDGES)))
    return [Verdict(k, ("dog",) if k == "keep" else (), j) for j in who for k in [draw(kinds)]]


def _removable(pan: list[Verdict], minimum: int) -> bool:
    users = [v for v in pan if v.judge == USER]
    outranked = bool(users) and users[0].verdict != "reject"
    rejects = {v.judge for v in pan if v.verdict == "reject"}
    return not outranked and len(rejects) >= minimum and not any(v.verdict == "keep" for v in pan)


@given(panels(), st.integers(REJECT_MIN_JUDGES_FLOOR, 5))
def test_property_removal_exactly_when_enough_independent_judges_reject_and_none_keeps(
    pan: list[Verdict], minimum: int
) -> None:
    d, state = apply_verdicts(queued(), pan, policy(reject_min_judges=minimum))
    assert (d.outcome == "reject") == _removable(pan, minimum)
    if d.outcome == "reject":
        assert state == "applied" and d.reasons == ("REVIEW_REJECT",)


@given(panels(), st.integers(REJECT_MIN_JUDGES_FLOOR, 5))
def test_property_a_keep_never_becomes_a_reject_and_a_lone_judge_never_removes(
    pan: list[Verdict], minimum: int
) -> None:
    d, _ = apply_verdicts(queued(), pan, policy(reject_min_judges=minimum))
    if any(v.verdict == "keep" for v in pan) or len({v.judge for v in pan if v.verdict == "reject"}) < 2:
        assert d.outcome != "reject"


@given(
    st.lists(st.sampled_from(["m1", "m2", "m3", "m4"]), min_size=1, max_size=6),
    st.sampled_from(["claude", " CLAUDE"]),
)
def test_property_no_number_of_single_family_rejects_removes(models: list[str], agent: str) -> None:
    rows = [row(agent, m, f"2026-11-{10 + i}T10:00:00+00:00") for i, m in enumerate(models)]
    judges = [Verdict(r["verdict"], (), judge_of(r)) for r in panel(rows, key=lambda r: "k")["k"]]
    assert len(judges) == 1
    assert apply_verdicts(queued(), judges, policy())[0].outcome != "reject"


@given(panels())
def test_property_the_outcome_does_not_depend_on_the_order_of_the_panel(pan: list[Verdict]) -> None:
    outcomes = {
        apply_verdicts(queued(), list(p), policy())[0].outcome
        for p in itertools.islice(itertools.permutations(pan), 24)
    }
    assert len(outcomes) == 1


@given(panels())
def test_property_a_decision_that_is_not_queued_is_never_touched(pan: list[Verdict]) -> None:
    clean = Decision("keep", ("Dog",))
    assert apply_verdicts(clean, pan, policy()) == (clean, "none")


@given(panels())
def test_property_with_the_key_on_a_user_reject_removes_and_otherwise_the_floor_rules(
    pan: list[Verdict],
) -> None:
    d, _ = apply_verdicts(queued(), pan, FINAL)
    user = next((v for v in pan if v.judge == USER), None)
    if user is not None and user.verdict == "reject":
        agent_agrees = any(v.judge != USER and v.verdict == "reject" for v in pan)
        assert (d.outcome, d.reasons) == ("reject", ("REVIEW_REJECT" if agent_agrees else "USER_REJECT",))
    elif user is None:
        assert (d.outcome == "reject") == _removable(pan, 2)
    else:
        assert d.outcome != "reject"


def test_a_reject_plus_a_keep_stays_kept_and_asks_for_a_judge() -> None:
    d, state = apply_verdicts(queued(), [rej(A), keep(B)], policy())
    assert (d.outcome, d.reasons, state) == (
        "review",
        ("UNCERTAIN_CONCEPT", "UNCONFIRMED_REJECT"),
        "second_judge",
    )
    # two rejects with a dissenting keep are doubt too
    d, state = apply_verdicts(queued(), [rej(A), rej(B), keep(C)], policy())
    assert (d.outcome, state) == ("review", "second_judge")


def test_the_users_own_keep_outranks_any_number_of_agent_rejects() -> None:
    d, state = apply_verdicts(queued(), [keep(USER), rej(A), rej(B), rej(C)], policy())
    assert (d.outcome, d.tags, state) == ("keep", ("Dog",), "applied")
    d, state = apply_verdicts(queued(), [Verdict("unsure", (), USER), rej(A), rej(B)], policy())
    assert (d.outcome, d.reasons, state) == ("review", ("UNRESOLVED_REVIEW",), "unresolved")


def test_kept_in_doubt_stays_kept_with_uncertain_and_the_code() -> None:
    held = Decision(
        "keep",
        ("Dog",),
        flags=("uncertain",),
        reasons=("UNCERTAIN_CONCEPT",),
        queue_reason="x",
        uncertain=True,
    )
    d, state = apply_verdicts(held, [rej(A)], policy())
    assert (d.outcome, d.tags, d.uncertain, state) == ("keep", ("Dog",), True, "second_judge")
    assert d.reasons == ("UNCERTAIN_CONCEPT", "UNCONFIRMED_REJECT") and "uncertain" in d.flags
    d, state = apply_verdicts(held, [rej(A), rej(B)], policy())
    assert (d.outcome, d.uncertain, d.reasons, state) == ("reject", False, ("REVIEW_REJECT",), "applied")


def test_a_higher_minimum_needs_that_many_judges() -> None:
    p = policy(reject_min_judges=3)
    assert apply_verdicts(queued(), [rej(A), rej(B)], p)[0].outcome == "review"
    assert apply_verdicts(queued(), [rej(A), rej(B), rej(C)], p)[0].outcome == "reject"
    assert reject_confirmed([rej(A), rej(B), rej(C)], 3) and not reject_confirmed([rej(A), rej(B)], 3)


def test_the_floor_is_a_safety_invariant_in_the_policy_and_in_the_check() -> None:
    assert REJECT_MIN_JUDGES_FLOOR == 2
    for low in (1, 0, -1):
        with pytest.raises(DecisionInputError, match="floor"):
            policy(reject_min_judges=low)
    assert not reject_confirmed([rej(A)], 1)  # the check clamps to the floor even when handed a lower number


def test_the_lead_verdict_and_the_empty_panel() -> None:
    assert lead_verdict([]) is None and apply_verdicts(queued(), [], policy())[1] == "none"
    assert lead_verdict([keep(A), rej(B)]) == rej(B)  # a reject stays visible
    assert lead_verdict([Verdict("unsure", (), A), keep(B)]) == keep(B)


# ---- the settings key ------------------------------------------------------------------------------------------------
def test_the_key_reaches_the_policy_and_a_non_default_value_is_read() -> None:
    from test_s8_settings import _InputsDouble

    from curation.decision.run import build_policy

    assert settings().reject_min_judges == 2
    s = settings(set_in(values(), "decision.reject_min_judges", 3))
    assert s.reject_min_judges == 3
    p, _ = build_policy(s, _InputsDouble())  # type: ignore[arg-type]
    assert p.reject_min_judges == 3


@pytest.mark.parametrize("bad", [1, 0, -3, True, False, 2.5, "2", None, Sentinel("fit_from_gt")])
def test_a_value_below_the_floor_or_of_another_type_is_refused_with_its_key(bad: Any) -> None:
    with pytest.raises(DecisionConfigError, match=r"decision\.reject_min_judges"):
        settings(set_in(values(), "decision.reject_min_judges", bad))


def test_the_user_reject_key_reaches_the_policy_and_both_values_are_read() -> None:
    from test_s8_settings import _InputsDouble

    from curation.decision.run import build_policy

    assert settings().user_reject_final is True
    off = settings(set_in(values(), "decision.user_reject_final", False))
    assert off.user_reject_final is False
    assert build_policy(off, _InputsDouble())[0].user_reject_final is False  # type: ignore[arg-type]
    assert build_policy(settings(), _InputsDouble())[0].user_reject_final is True  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [1, 0, "true", "yes", None, 2.5, Sentinel("fit_from_gt")])
def test_a_non_boolean_user_reject_key_is_refused_with_its_key(bad: Any) -> None:
    with pytest.raises(DecisionConfigError, match=r"decision\.user_reject_final"):
        settings(set_in(values(), "decision.user_reject_final", bad))


def test_a_missing_user_reject_key_is_refused_never_defaulted() -> None:
    v = copy.deepcopy(values())
    del v["decision"]["user_reject_final"]
    with pytest.raises(DecisionConfigError, match=r"decision\.user_reject_final is missing"):
        settings(v)


def test_a_missing_key_is_refused_never_defaulted() -> None:
    v = copy.deepcopy(values())
    del v["decision"]["reject_min_judges"]
    with pytest.raises(DecisionConfigError, match=r"decision\.reject_min_judges is missing"):
        settings(v)


# ---- the S8 stage ----------------------------------------------------------------------------------------------------
S = settings()


def second(base: dict[str, Any], agent: str | None, **over: Any) -> dict[str, Any]:
    return {**base, "agent": agent, "run_id": f"r-{agent}-{over.get('model', 'm')}", **over}


def run(root: Path, rows: list[dict[str, Any]], s: Any = S) -> tuple[Any, MemInputs, Any]:
    store, w = open_store(root), world()
    w.verdict_rows = rows
    summary = run_decisions(store, s, w, run_id="r1")
    return store, w, summary


def test_stage_two_families_remove_and_leave_no_queue_row(root: Path) -> None:
    base = verdict("dogs/2.jpg", "reject")
    store, w, summary = run(root, [second(base, "judge-1"), second(base, "judge-2")])
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert (d["outcome"], d["reasons"]) == ("reject", ["REVIEW_REJECT"])
    assert ("a", "dogs/2.jpg") not in rows_of(store, w, QUEUE_FILE) and summary.counts["verdict:applied"] == 1


def test_stage_one_family_twice_stays_in_review_and_queues_for_a_second_judge(root: Path) -> None:
    base = verdict("dogs/2.jpg", "reject")
    rows = [
        second(base, "judge-1", model="m1"),
        second(base, "Judge-1", model="m2", reviewed_at="2026-11-13T10:00:00+00:00"),
    ]
    store, w, summary = run(root, rows)
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert d["outcome"] == "review" and d["reasons"][-1] == "UNCONFIRMED_REJECT"
    q = rows_of(store, w, QUEUE_FILE)[("a", "dogs/2.jpg")]
    assert (q["status"], q["verdict"], "UNCONFIRMED_REJECT" in q["reasons"]) == (
        "second_judge",
        "reject",
        True,
    )
    assert (
        summary.counts["verdict:second_judge"] == 1 and "outcome:reject" in summary.counts
    )  # dogs/3.jpg is a filter reject


def test_stage_user_plus_one_agent_remove_and_a_dissenting_keep_blocks(root: Path) -> None:
    base = verdict("dogs/2.jpg", "reject")
    user = second(base, None, source="user")
    store, w, _ = run(root, [user, second(base, "judge-1")])
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "reject"


def test_stage_a_lone_user_reject_removes_with_the_key_on_and_waits_with_it_off(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    user = second(verdict("dogs/2.jpg", "reject"), None, source="user")
    p1 = tmp_path_factory.mktemp("u1") / "p"
    p1.mkdir()
    store, w, _ = run(p1, [user])
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert (d["outcome"], d["reasons"]) == ("reject", ["USER_REJECT"])
    assert ("a", "dogs/2.jpg") not in rows_of(store, w, QUEUE_FILE)
    p2 = tmp_path_factory.mktemp("u2") / "p"
    p2.mkdir()
    store, w, _ = run(p2, [user], settings(set_in(values(), "decision.user_reject_final", False)))
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert d["outcome"] == "review" and d["reasons"][-1] == "UNCONFIRMED_REJECT"
    assert rows_of(store, w, QUEUE_FILE)[("a", "dogs/2.jpg")]["status"] == "second_judge"


def test_stage_dissent_keeps_the_image(tmp_path_factory: pytest.TempPathFactory) -> None:
    base = verdict("dogs/2.jpg", "reject")
    keeper = second(verdict("dogs/2.jpg", "keep", ["dog"]), "judge-3")
    project = tmp_path_factory.mktemp("d") / "p"
    project.mkdir()
    store, w, _ = run(project, [second(base, "judge-1"), second(base, "judge-2"), keeper])
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "review"
    assert rows_of(store, w, QUEUE_FILE)[("a", "dogs/2.jpg")]["status"] == "second_judge"


def test_stage_kept_in_doubt_stays_kept_flagged_and_queued(tmp_path_factory: pytest.TempPathFactory) -> None:
    v = set_in(values(), "decision.uncertain_action.uncertain_concept", "keep_flagged")
    project = tmp_path_factory.mktemp("k") / "p"
    project.mkdir()
    store, w, _ = run(project, [second(verdict("dogs/2.jpg", "reject"), "judge-1")], settings(v))
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert d["outcome"] == "keep" and "uncertain" in d["flags"] and "UNCONFIRMED_REJECT" in d["reasons"]
    assert rows_of(store, w, QUEUE_FILE)[("a", "dogs/2.jpg")]["status"] == "second_judge"


def test_stage_a_minimum_of_three_needs_three_families(tmp_path_factory: pytest.TempPathFactory) -> None:
    s = settings(set_in(values(), "decision.reject_min_judges", 3))
    base = verdict("dogs/2.jpg", "reject")
    rows = [second(base, f"judge-{i}") for i in (1, 2)]
    p1 = tmp_path_factory.mktemp("t1") / "p"
    p1.mkdir()
    store, w, _ = run(p1, rows, s)
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "review"
    p2 = tmp_path_factory.mktemp("t2") / "p"
    p2.mkdir()
    store, w, _ = run(p2, [*rows, second(base, "judge-3")], s)
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "reject"


def test_stage_rerun_with_the_same_verdicts_resumes(root: Path) -> None:
    base = verdict("dogs/2.jpg", "reject")
    store, w, _ = run(root, [second(base, "judge-1")])
    again = run_decisions(store, S, w, run_id="r2")
    assert [r.status for r in again.shards] == ["resumed", "resumed"]
