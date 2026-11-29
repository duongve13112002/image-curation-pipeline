"""The tag rules of decision 68 as a pure function of the relation tables, and the merge of model rows with verdicts."""

from __future__ import annotations

import pyarrow as pa
from hypothesis import given
from hypothesis import strategies as st

from curation.concepts.tree import Decision, RelationGraph, find_contradictions, merge_decisions
from curation.concepts.tree.merge import settled_pairs
from curation.concepts.tree.relations import RELATIONS_SCHEMA, VERDICTS_SCHEMA, invert


def decisions(labels: dict[tuple[int, int], str], source: str = "model") -> dict[tuple[int, int], Decision]:
    return {p: Decision(r, source) for p, r in labels.items()}


def graph(labels: dict[tuple[int, int], str], n: int = 10) -> RelationGraph:
    d = decisions(labels)
    return RelationGraph(d, find_contradictions({p: x.relation for p, x in d.items()}, n))


def test_a_present_child_keeps_its_tag_and_the_parent_tag_is_not_added() -> None:
    g = graph({(0, 1): "parent"})  # 0 is the parent of 1
    assert g.keep_compatible([0, 1]) == [1] and g.keep_compatible([1, 0]) == [1]
    assert g.keep_compatible([0]) == [0]  # a parent alone is its own tag: nothing is added or removed
    h = graph({(0, 1): "child"})  # 1 is the parent of 0: the rule is the same read from the other side
    assert h.keep_compatible([0, 1]) == [0]


def test_two_related_concepts_never_become_two_tags_and_the_earlier_one_wins() -> None:
    g = graph({(0, 1): "related", (1, 2): "related"})
    assert g.keep_compatible([1, 0, 2]) == [1]  # 1 first: 0 and 2 are related to it
    assert g.keep_compatible([0, 1, 2]) == [0, 2]  # 0 first: 1 is dropped, 2 is not related to 0
    assert not g.allowed_together(0, 1) and g.allowed_together(0, 2)


def test_siblings_same_pairs_unrelated_and_unlabelled_pairs_may_all_keep_their_tags() -> None:
    g = graph({(0, 1): "sibling", (0, 2): "same", (1, 2): "unrelated"})
    assert g.keep_compatible([2, 1, 0]) == [2, 1, 0]  # the order of the caller is kept
    assert g.keep_compatible([0, 5, 6]) == [0, 5, 6]  # 5 and 6 have no label at all
    assert all(g.allowed_together(x, y) for x, y in [(0, 1), (0, 2), (1, 2), (0, 5)])


def test_a_concept_listed_twice_is_kept_once_and_an_empty_list_gives_an_empty_list() -> None:
    g = graph({(0, 1): "sibling"})
    assert g.keep_compatible([0, 1, 0]) == [0, 1] and g.keep_compatible([]) == []


def test_the_constraint_is_read_from_either_side_of_the_pair() -> None:
    g = graph({(2, 5): "child"})
    assert g.constraint(2, 5) == "child" and g.constraint(5, 2) == "parent"
    assert g.relation(5, 2) == "parent" and g.relation(2, 2) is None and g.relation(2, 9) is None
    assert (
        graph({(2, 5): "sibling"}).constraint(5, 2) is None
        and graph({(2, 5): "sibling"}).relation(5, 2) == "sibling"
    )


def test_a_model_label_inside_an_unresolved_contradiction_gives_no_constraint_so_both_tags_stay() -> None:
    cycle = {(0, 1): "parent", (1, 2): "parent", (0, 2): "child"}  # 0>1>2>0
    g = graph(cycle)
    assert g.keep_compatible([0, 1, 2]) == [0, 1, 2]  # a tag is never lost on doubt (R-001)
    assert all(g.constraint(*p) is None for p in cycle)
    related = graph({(0, 1): "same", (1, 2): "same", (0, 2): "related"})  # a conflict inside a same class
    assert related.allowed_together(0, 2)


def test_a_pair_outside_the_contradiction_still_constrains() -> None:
    labels = {(0, 1): "parent", (1, 2): "parent", (0, 2): "child", (3, 4): "parent"}
    g = graph(labels)
    assert g.keep_compatible([3, 4]) == [4]


def test_a_decided_label_counts_in_a_label_conflict_but_not_inside_a_cycle() -> None:
    labels = {(0, 1): "same", (0, 2): "parent", (1, 2): "sibling"}  # a label conflict
    d = {**decisions(labels), (0, 2): Decision("parent", "agent")}
    g = RelationGraph(d, find_contradictions({p: x.relation for p, x in d.items()}, 3))
    assert (
        g.constraint(0, 2) == "parent" and g.constraint(1, 2) is None
    )  # the agent's pair counts, the model's does not
    cycle = {(0, 1): "parent", (1, 2): "parent", (0, 2): "child"}
    d = {**decisions(cycle), (0, 1): Decision("parent", "user")}
    g = RelationGraph(d, find_contradictions({p: x.relation for p, x in d.items()}, 3))
    assert g.constraint(0, 1) is None  # no decided label is trusted inside a cycle: a cycle cannot be true


def test_hidden_cycle_drops_only_cycle_edges() -> None:
    labels = {
        (0, 1): "parent",
        (1, 2): "parent",
        (0, 2): "child",
        (0, 3): "same",
        (1, 3): "same",
        (2, 3): "same",
        (2, 4): "parent",
    }
    d = decisions(labels, "user")
    g = RelationGraph(d, find_contradictions(labels, 5))
    assert all(g.constraint(*pair) is None for pair in ((0, 1), (1, 2), (0, 2)))
    assert g.constraint(2, 4) == "parent"
    assert g.keep_compatible([0, 1, 2, 4]) == [0, 1, 4]


@given(
    st.lists(st.sampled_from(["same", "parent", "child", "related", "sibling"]), min_size=15, max_size=15),
    st.lists(st.sampled_from(["user", "agent", "model"]), min_size=15, max_size=15),
)
def test_effective_parent_edges_are_acyclic_for_any_label_source_mix(
    labels: list[str], sources: list[str]
) -> None:
    from curation.concepts.tree.graph import strongly_connected

    pairs = [(a, b) for a in range(6) for b in range(a + 1, 6)]
    d = {pair: Decision(label, source) for pair, label, source in zip(pairs, labels, sources, strict=True)}
    g = RelationGraph(d, find_contradictions({pair: v.relation for pair, v in d.items()}, 6))
    adjacency: dict[int, list[int]] = {i: [] for i in range(6)}
    for a, b in pairs:
        if g.constraint(a, b) == "parent":
            adjacency[a].append(b)
        elif g.constraint(a, b) == "child":
            adjacency[b].append(a)
    assert all(len(component) == 1 for component in strongly_connected(range(6), adjacency))


@given(
    st.lists(
        st.sampled_from(["same", "parent", "child", "sibling", "related", "unrelated"]),
        min_size=15,
        max_size=15,
    ),
    st.permutations(list(range(6))),
)
def test_the_kept_set_never_holds_a_constrained_pair_and_is_a_sub_order_of_the_input(
    rels: list[str], order: list[int]
) -> None:
    pairs = [(a, b) for a in range(6) for b in range(a + 1, 6)]
    d = decisions(dict(zip(pairs, rels, strict=True)))
    g = RelationGraph(d, find_contradictions({p: x.relation for p, x in d.items()}, 6))
    kept = g.keep_compatible(order)
    assert [c for c in order if c in kept] == kept  # the caller's order is kept
    assert all(g.allowed_together(x, y) for i, x in enumerate(kept) for y in kept[i + 1 :])
    present = set(order)
    for c in set(order) - set(
        kept
    ):  # something removed is removed for a reason: a present child or a related earlier tag
        assert any(g.constraint(c, o) in ("parent", "related") for o in present if o != c)


# ---- merge --------------------------------------------------------------------------------------------------------
def relations_table(rows: list[tuple[int, int, str, str]]) -> pa.Table:
    return pa.table(
        {
            "a": pa.array([r[0] for r in rows], pa.int32()),
            "b": pa.array([r[1] for r in rows], pa.int32()),
            "relation": [r[2] for r in rows],
            "source": [r[3] for r in rows],
            "confidence": pa.array([None] * len(rows), pa.float64()),
            "stage_hash": ["h"] * len(rows),
        },
        schema=RELATIONS_SCHEMA,
    )


def verdicts_table(rows: list[tuple[int, int, str, str]]) -> pa.Table:
    return pa.table(
        {
            "a": pa.array([r[0] for r in rows], pa.int32()),
            "b": pa.array([r[1] for r in rows], pa.int32()),
            "verdict": [r[2] for r in rows],
            "source": [r[3] for r in rows],
            "agent": [None] * len(rows),
            "model": [None] * len(rows),
            "effort": [None] * len(rows),
            "reason": [None] * len(rows),
            "reviewed_at": [None] * len(rows),
            "batch_id": ["1"] * len(rows),
            "run_id": ["r"] * len(rows),
            "inputs_digest": ["d"] * len(rows),
            "stage_hash": ["h"] * len(rows),
        },
        schema=VERDICTS_SCHEMA,
    )


def test_a_user_verdict_beats_an_agent_verdict_which_beats_the_model() -> None:
    model = relations_table(
        [(0, 1, "parent", "model"), (0, 2, "sibling", "model"), (1, 2, "related", "model")]
    )
    agent = verdicts_table([(0, 1, "child", "agent"), (0, 2, "same", "agent")])
    user = verdicts_table([(0, 2, "unrelated", "user")])
    merged = merge_decisions(model, [agent, user])
    assert merged == {
        (0, 1): Decision("child", "agent"),
        (0, 2): Decision("unrelated", "user"),
        (1, 2): Decision("related", "model"),
    }
    # the user's word is not lost when an agent verdict arrives later in the list
    assert merge_decisions(model, [user, agent])[(0, 2)] == Decision("unrelated", "user")


def test_the_later_verdict_of_the_same_source_wins_and_unsure_changes_nothing() -> None:
    model = relations_table([(0, 1, "parent", "model")])
    first = verdicts_table([(0, 1, "same", "agent")])
    second = verdicts_table([(0, 1, "sibling", "agent"), (2, 3, "child", "agent")])
    unsure = verdicts_table([(0, 1, "unsure", "user"), (4, 5, "unsure", "agent")])
    merged = merge_decisions(model, [first, second, unsure])
    assert merged == {
        (0, 1): Decision("sibling", "agent"),
        (2, 3): Decision("child", "agent"),
    }  # a verdict-only pair too
    assert settled_pairs([unsure]) == {(0, 1), (4, 5)}  # judged, so never sent again


def test_the_merge_is_in_canonical_pair_order_and_leaves_the_model_table_alone() -> None:
    model = relations_table([(3, 4, "same", "model"), (0, 1, "same", "model")])
    snapshot = model.to_pylist()
    assert list(merge_decisions(model, [verdicts_table([(0, 2, "related", "agent")])])) == [
        (0, 1),
        (0, 2),
        (3, 4),
    ]
    assert model.to_pylist() == snapshot
    assert invert("parent") == "child"
