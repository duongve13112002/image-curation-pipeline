"""The verdict merge and the row checks (`decision/verdicts.py`): a pure, order-independent, idempotent function. Property tests
run under the derandomized `ci` profile."""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.decision import DecisionInputError
from curation.decision.verdicts import bound_key, check_row, effective, key_of, merged, parse_time


def row(
    path: str = "p",
    verdict: str = "keep",
    source: str = "agent",
    at: str | None = "2026-11-12T10:00:00+00:00",
    **kw: Any,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "occurrence_id": {"source_id": "a", "relative_path": path},
        "content_id": "c",
        "batch_id": "1",
        "verdict": verdict,
        "tags": ["T"] if verdict == "keep" else [],
        "source": source,
        "agent": "judge",
        "model": None,
        "effort": None,
        "prompt_id": None,
        "reason": None,
        "reviewed_at": at,
        "run_id": "r",
        "inputs_digest": "d",
        "stage_hash": "h",
    }
    base.update(kw)
    return base


def test_user_outranks_agent_and_the_later_date_wins() -> None:
    old_user = row(source="user", at="2026-01-01T00:00:00+00:00", verdict="reject", tags=[])
    new_agent = row(source="agent", at="2026-12-01T00:00:00+00:00")
    assert effective([new_agent, old_user])[("a", "p")]["verdict"] == "reject"
    a, b = row(at="2026-01-01T00:00:00+00:00", verdict="reject", tags=[]), row(at="2026-02-01T00:00:00+00:00")
    assert (
        effective([a, b])[("a", "p")]["verdict"] == "keep"
        and effective([b, a])[("a", "p")]["verdict"] == "keep"
    )


def test_an_offset_is_compared_as_an_instant_and_a_null_date_loses() -> None:
    early = row(at="2026-11-12T10:00:00+05:00", verdict="reject", tags=[])  # 05:00 UTC
    late = row(at="2026-11-12T08:00:00+00:00")  # 08:00 UTC
    assert effective([early, late])[("a", "p")]["verdict"] == "keep"
    assert effective([row(at=None), early])[("a", "p")]["verdict"] == "reject"


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"verdict": "maybe"}, "verdict"),
        ({"source": "robot"}, "source"),
        ({"verdict": "keep", "tags": []}, "at least one tag"),
        ({"verdict": "reject", "tags": ["T"]}, "only a `keep`"),
        ({"tags": [" "]}, "empty"),
        ({"reviewed_at": "yesterday"}, "ISO 8601"),
        ({"reviewed_at": "2026-11-12T10:00:00"}, "UTC offset"),
    ],
)
def test_a_malformed_row_is_refused(bad: dict[str, Any], message: str) -> None:
    with pytest.raises(DecisionInputError, match=message):
        check_row(row(**bad), name="f")


def test_a_keep_without_tags_is_refused_unless_the_caller_knows_the_item_has_no_concept() -> None:
    bare = row(verdict="keep", tags=[])
    with pytest.raises(DecisionInputError, match="at least one tag"):
        check_row(bare, name="f")
    check_row(bare, name="f", tags_required=False)
    for bad in ({"verdict": "reject", "tags": ["T"]}, {"tags": [" "]}):  # the other rules stay on
        with pytest.raises(DecisionInputError):
            check_row(row(**bad), name="f", tags_required=False)


def test_the_effective_verdict_is_chosen_per_content_not_per_path() -> None:
    old_user = row(source="user", at="2026-01-01T00:00:00+00:00", verdict="reject", tags=[], content_id="old")
    new_agent = row(source="agent", at="2026-12-01T00:00:00+00:00", content_id="new")
    best = effective([old_user, new_agent], key=bound_key)
    assert best[("a", "p", "old")]["verdict"] == "reject" and best[("a", "p", "new")]["verdict"] == "keep"
    assert effective([new_agent, old_user], key=bound_key) == best
    assert (
        effective([old_user, new_agent])[("a", "p")]["verdict"] == "reject"
    )  # by path alone, the old one hid it


def test_parse_time_accepts_null() -> None:
    assert parse_time(None) is None


times = st.one_of(st.none(), st.integers(0, 5).map(lambda d: f"2026-11-0{d + 1}T00:00:00+00:00"))
rows = st.builds(
    lambda path, verdict, source, at, agent, batch, run, content: row(
        path, verdict, source, at, agent=agent, batch_id=batch, run_id=run, content_id=content
    ),
    st.sampled_from(["p", "q"]),
    st.sampled_from(["keep", "reject", "unsure", "refused"]),
    st.sampled_from(["agent", "user"]),
    times,
    st.sampled_from(["x", "y"]),
    st.sampled_from(["1", "2"]),
    st.sampled_from(["r", "s"]),
    st.sampled_from(["c1", "c2", None]),
)


@given(st.lists(rows, max_size=6), st.randoms(use_true_random=False))
def test_merge_is_order_independent_and_idempotent(items: list[dict[str, Any]], rnd: Any) -> None:
    shuffled = list(items)
    rnd.shuffle(shuffled)
    assert merged([], items) == merged([], shuffled)
    assert effective(items) == effective(shuffled)
    assert effective(items, key=bound_key) == effective(shuffled, key=bound_key)
    once = merged([], items)
    assert merged(once, items) == once and merged(once, []) == once
    half = len(items) // 2
    assert (
        merged(merged([], items[:half]), items[half:]) == once
    )  # importing in two steps gives the same rows


@given(st.lists(rows, min_size=1, max_size=5))
def test_the_effective_verdict_is_one_of_the_rows_and_a_user_row_wins_over_any_agent_row(
    items: list[dict[str, Any]],
) -> None:
    for k, chosen in effective(items).items():
        same = [r for r in items if key_of(r) == k]
        assert chosen in same
        if any(r["source"] == "user" for r in same):
            assert chosen["source"] == "user"


def test_merge_result_is_sorted_by_key_for_equal_bytes() -> None:
    items = [row("q"), row("p"), row("p", batch_id="0")]
    out = merged([], items)
    assert [(r["run_id"], r["batch_id"], key_of(r)[1]) for r in out] == sorted(
        (r["run_id"], r["batch_id"], key_of(r)[1]) for r in items
    )
    assert all(merged([], list(p)) == out for p in itertools.permutations(items))
