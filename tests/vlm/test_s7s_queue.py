"""The S7 request queue: a pure function of the routing tables and the settings (which clusters, which requests, in which
order, cut where). Synthetic routing rows; no backend."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from s7s_helpers import s7s_row, s7s_settings, s7s_tables

from curation.vlm.stage import QueueItem, build_queue
from curation.vlm.stage_settings import StageSettings


def kinds(items: list[QueueItem]) -> list[tuple[str, str, int, int | None]]:
    return [(i.cluster_id, i.kind, i.concept_ordinal, i.keyword_index) for i in items]


def queue(root: Path, rows, **over):  # type: ignore[no-untyped-def]
    return build_queue(s7s_settings(root, **over), s7s_tables(rows))


def test_s7s_clusters_are_ordered_by_priority_then_cluster_id(root: Path) -> None:
    rows = [
        s7s_row("b", "uncertain", 0.5),
        s7s_row("a", "uncertain", 0.5),
        s7s_row("c", "uncertain", 0.9),
        s7s_row("d", "uncertain", 0.1),
    ]
    assert [i.cluster_id for i in queue(root, rows)] == ["c", "a", "b", "d"]


def test_s7s_uncertain_asks_the_own_concept_then_candidates_by_probability(root: Path) -> None:
    rows = [s7s_row("a", "uncertain", 0.9, ordinal=0, candidates=[(1, 0.8), (2, 0.4)])]
    assert kinds(queue(root, rows)) == [
        ("a", "own", 0, None),
        ("a", "candidate", 1, None),
        ("a", "candidate", 2, None),
    ]


def test_s7s_partial_asks_every_keyword_when_the_auto_accept_switch_is_off(root: Path) -> None:
    rows = [
        s7s_row(
            "a",
            "partial",
            0.9,
            ordinal=3,
            keyword_p=[(0, 0.2, False), (1, 0.7, True), (2, 0.4, False), (3, None, False)],
            candidates=[(1, 0.9)],
        )
    ]
    got = kinds(queue(root, rows, **{"vlm.max_calls_per_cluster": 9, "router.keyword_auto_accept": False}))
    assert got == [
        ("a", "keyword", 3, 1),  # present by score, still asked: score alone never keeps
        ("a", "keyword", 3, 2),
        ("a", "keyword", 3, 0),
        ("a", "keyword", 3, 3),
        ("a", "candidate", 1, None),
    ]


def test_s7s_partial_asks_only_the_keywords_not_present_by_score_best_first(root: Path) -> None:
    rows = [
        s7s_row(
            "a",
            "partial",
            0.9,
            ordinal=3,
            keyword_p=[(0, 0.2, False), (1, 0.7, True), (2, 0.4, False), (3, None, False)],
            candidates=[(1, 0.9)],
        )
    ]
    got = kinds(queue(root, rows, **{"vlm.max_calls_per_cluster": 9, "router.keyword_auto_accept": True}))
    assert got == [
        ("a", "keyword", 3, 2),  # highest probability first
        ("a", "keyword", 3, 0),
        ("a", "keyword", 3, 3),  # no S3 score: last, never dropped
        ("a", "candidate", 1, None),
    ]  # keyword 1 is present by score and keeps that evidence: not asked again
    on = {"vlm.max_calls_per_cluster": 9, "router.keyword_auto_accept": True}
    assert {i.role for i in queue(root, rows, **on) if i.kind == "keyword"} == {"keyword_scorer"}


def test_s7s_present_and_absent_clusters_are_asked_only_for_their_candidates(root: Path) -> None:
    rows = [
        s7s_row("p", "present", 0.1, candidates=[(1, 0.5)]),
        s7s_row("n", "absent", 0.2, candidates=[(2, 0.4)]),
        s7s_row("q", "present", 0.3),
    ]
    assert kinds(queue(root, rows)) == [("n", "candidate", 2, None), ("p", "candidate", 1, None)]


def test_s7s_the_cap_per_cluster_comes_from_the_profile_and_cuts_after_the_own_requests(root: Path) -> None:
    rows = [s7s_row("a", "uncertain", 0.9, candidates=[(1, 0.8), (2, 0.4)])]
    assert len(queue(root, rows, **{"vlm.max_calls_per_cluster": 1})) == 1
    assert kinds(queue(root, rows, **{"vlm.max_calls_per_cluster": 1})) == [("a", "own", 0, None)]
    assert len(queue(root, rows, **{"vlm.max_calls_per_cluster": 2})) == 2
    assert len(queue(root, rows, **{"vlm.max_calls_per_cluster": 3})) == 3


def test_s7s_free_style_unhealthy_and_conceptless_clusters_are_never_asked(root: Path) -> None:
    rows = [
        s7s_row("g", "general_only", None, ordinal=0, candidates=[(1, 0.9)]),
        s7s_row("u", "uncertain", 0.9, folder_review=True, candidates=[(1, 0.9)]),
        s7s_row("n", "uncertain", 1.0, ordinal=None),  # a folder S3 has no concept for: nothing to ask about
    ]
    assert queue(root, rows) == []


def test_s7s_a_cluster_without_an_own_concept_still_asks_its_member_folder_candidates(root: Path) -> None:
    """A free-style representative of a cluster with folder-mode members (R-005, S6 `no_evidence_row`)."""
    rows = [s7s_row("f", "uncertain", 1.0, ordinal=None, candidates=[(1, None), (2, None)])]
    assert kinds(queue(root, rows)) == [("f", "candidate", 1, None), ("f", "candidate", 2, None)]


def test_s7s_call_ids_are_stable_and_distinguish_every_request(root: Path) -> None:
    rows = [
        s7s_row(
            "a",
            "partial",
            0.5,
            ordinal=3,
            keyword_p=[(0, 0.1, False), (1, 0.2, False)],
            candidates=[(1, 0.5)],
        )
    ]
    first, second = queue(root, rows), queue(root, rows)
    assert [i.call_id for i in first] == [i.call_id for i in second]
    assert len({i.call_id for i in first}) == len(first) == 3
    other = queue(root, [s7s_row("b", "partial", 0.5, ordinal=3, keyword_p=[(0, 0.1, False)])])
    assert other[0].call_id not in {i.call_id for i in first}


def test_s7s_tables_in_any_order_give_the_same_queue(root: Path) -> None:
    rows = [s7s_row(c, "uncertain", p) for c, p in (("a", 0.3), ("b", 0.8), ("c", 0.8))]
    s = s7s_settings(root)
    one = build_queue(s, s7s_tables(rows))
    two = build_queue(s, s7s_tables(list(reversed(rows))) + s7s_tables([]))
    assert [i.call_id for i in one] == [i.call_id for i in two]


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["uncertain", "present", "absent", "partial"]), st.floats(0, 1), st.booleans()
        ),
        min_size=1,
        max_size=12,
    ),
    st.integers(1, 4),
)
@settings(max_examples=40)
def test_s7s_property_the_queue_never_exceeds_the_cap_and_is_priority_ordered(
    spec: list[tuple[str, float, bool]], cap: int
) -> None:
    rows = [
        s7s_row(
            f"k{i:02d}",
            band,
            pr,
            ordinal=3 if band == "partial" else 0,
            folder_review=fr,
            keyword_p=[(0, 0.1, False), (1, 0.2, False)] if band == "partial" else None,
            candidates=[(1, 0.5), (2, 0.4)],
        )
        for i, (band, pr, fr) in enumerate(spec)
    ]
    items = build_queue(_SETTINGS[cap], s7s_tables(rows))
    per: dict[str, int] = {}
    for i in items:
        per[i.cluster_id] = per.get(i.cluster_id, 0) + 1
    assert all(n <= cap for n in per.values())
    order = [i.cluster_id for i in items]
    prios = {r.cluster_id: 1.0 if r.priority is None else r.priority for r in rows}
    seen = list(dict.fromkeys(order))
    assert [prios[c] for c in seen] == sorted((prios[c] for c in seen), reverse=True)
    assert not any(r.folder_review and r.cluster_id in per for r in rows)


_SETTINGS: dict[int, StageSettings] = {}


@pytest.fixture(autouse=True, scope="module")
def _property_settings(tmp_path_factory: pytest.TempPathFactory) -> None:
    from vlm_helpers import new_root

    root = new_root(tmp_path_factory.mktemp("q"))
    for cap in range(1, 5):
        _SETTINGS[cap] = s7s_settings(root, **{"vlm.max_calls_per_cluster": cap})
