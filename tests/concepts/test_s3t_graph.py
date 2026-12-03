"""Contradictions of the relation graph, found by structure only: cycles, conflicts inside a `same` class and
disagreeing labels between two classes. Hypothesis properties check the graph code against independent oracles."""

from __future__ import annotations

import itertools

from hypothesis import given
from hypothesis import strategies as st

from curation.concepts.tree.graph import (
    CYCLE,
    LABEL_CONFLICT,
    SAME_CONFLICT,
    contradicted_pairs,
    find_contradictions,
    strongly_connected,
)
from curation.concepts.tree.relations import invert

Labels = dict[tuple[int, int], str]


def kinds(labels: Labels, n: int) -> dict[str, list[tuple[int, ...]]]:
    out: dict[str, list[tuple[int, ...]]] = {}
    for c in find_contradictions(labels, n):
        out.setdefault(c.kind, []).append(c.concepts)
    return out


def test_a_consistent_tree_has_no_contradiction() -> None:
    labels = {
        (0, 1): "parent",
        (0, 2): "parent",
        (1, 2): "sibling",
        (1, 3): "parent",
        (0, 3): "parent",
        (2, 3): "unrelated",
    }
    assert find_contradictions(labels, 4) == []


def test_a_directed_cycle_is_found_with_its_pairs_and_concepts() -> None:
    labels = {(0, 1): "parent", (1, 2): "parent", (0, 2): "child", (2, 3): "related"}  # 0>1>2>0
    (c,) = find_contradictions(labels, 4)
    assert c.kind == CYCLE and c.concepts == (0, 1, 2) and c.pairs == ((0, 1), (0, 2), (1, 2))


def test_the_orientation_of_a_child_label_is_read_from_the_lower_ordinal() -> None:
    # child(0, 1): 1 is broader than 0. With parent(1, 2) (1 broader than 2) and child(0, 2): 2 broader than 0... a chain
    labels = {(0, 1): "child", (1, 2): "parent", (0, 2): "child"}
    assert find_contradictions(labels, 3) == []  # 1 > 0, 1 > 2, 2 > 0: consistent
    cyc = {(0, 1): "child", (1, 2): "child", (0, 2): "parent"}  # 1>0, 2>1, 0>2: a cycle
    assert [c.kind for c in find_contradictions(cyc, 3)] == [CYCLE]


def test_a_non_same_label_inside_a_same_class_is_a_conflict() -> None:
    labels = {(0, 1): "same", (1, 2): "same", (0, 2): "sibling"}
    (c,) = find_contradictions(labels, 3)
    assert c.kind == SAME_CONFLICT and c.pairs == ((0, 1), (0, 2), (1, 2)) and c.concepts == (0, 1, 2)


def test_a_parent_label_inside_a_same_class_is_a_same_conflict_and_nothing_else() -> None:
    # T-023 (decision 460): 0 same 1 and 1 same 2 merge {0, 1, 2}, so parent(0, 2) would put a parent and its child
    # inside one merged concept
    labels = {(0, 1): "same", (1, 2): "same", (0, 2): "parent"}
    (c,) = find_contradictions(labels, 3)
    assert c.kind == SAME_CONFLICT and c.pairs == ((0, 1), (0, 2), (1, 2)) and c.concepts == (0, 1, 2)


def _same_classes(labels: Labels, n: int) -> list[int]:
    """TEST ORACLE: the class of every concept under the `same` labels, by plain graph search."""
    adj: dict[int, set[int]] = {i: set() for i in range(n)}
    for (a, b), rel in labels.items():
        if rel == "same":
            adj[a].add(b)
            adj[b].add(a)
    klass = [-1] * n
    for start in range(n):
        if klass[start] >= 0:
            continue
        todo = [start]
        klass[start] = start
        while todo:
            for w in adj[todo.pop()]:
                if klass[w] < 0:
                    klass[w] = start
                    todo.append(w)
    return klass


@given(
    st.integers(2, 7).flatmap(
        lambda n: st.tuples(
            st.just(n),
            st.dictionaries(
                st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda p: p[0] < p[1]),
                st.sampled_from(["same", "parent", "child", "sibling", "related", "unrelated"]),
                max_size=n * (n - 1) // 2,
            ),
        )
    )
)
def test_a_parent_child_pair_never_sits_unreported_inside_one_merged_concept(
    case: tuple[int, Labels],
) -> None:
    n, labels = case
    klass = _same_classes(labels, n)
    conflicts = {p for c in find_contradictions(labels, n) if c.kind == SAME_CONFLICT for p in c.pairs}
    inside = {p for p, rel in labels.items() if rel != "same" and klass[p[0]] == klass[p[1]]}
    # every non-same pair inside one merged concept AND every `same` edge in a conflicting class is reported (F-054)
    conflict_classes = {klass[p[0]] for p in inside}
    expected_same = {p for p, rel in labels.items() if rel == "same" and klass[p[0]] in conflict_classes}
    assert conflicts == inside | expected_same


def test_two_class_level_edges_that_disagree_are_a_conflict() -> None:
    labels = {(0, 1): "same", (0, 2): "parent", (1, 2): "sibling"}  # 0 same 1, yet 0 > 2 and 1 sibling of 2
    found = kinds(labels, 3)
    assert LABEL_CONFLICT in found and found[LABEL_CONFLICT] == [(0, 1, 2)]
    assert contradicted_pairs(find_contradictions(labels, 3)) == {
        (0, 1): (LABEL_CONFLICT,),
        (0, 2): (LABEL_CONFLICT,),
        (1, 2): (LABEL_CONFLICT,),
    }


def test_a_cycle_that_only_appears_after_collapsing_same_is_found() -> None:
    labels = {(0, 1): "same", (0, 2): "parent", (1, 2): "child"}  # class {0,1} > 2 and 2 > class {0,1}
    found = kinds(labels, 3)
    assert CYCLE in found or LABEL_CONFLICT in found
    assert contradicted_pairs(find_contradictions(labels, 3)).keys() == {(0, 1), (0, 2), (1, 2)}


def test_contradictions_include_same_edges_of_all_contradiction_kinds_and_skip_unrelated_same() -> None:
    # Unrelated `same` edge (4, 5) must NOT leak into any contradiction kind (F-054 regression).
    same_conflict_labels: Labels = {(0, 1): "same", (0, 2): "same", (1, 2): "sibling", (4, 5): "same"}
    assert contradicted_pairs(find_contradictions(same_conflict_labels, 6)) == {
        (0, 1): (SAME_CONFLICT,),
        (0, 2): (SAME_CONFLICT,),
        (1, 2): (SAME_CONFLICT,),
    }

    # LABEL_CONFLICT across merged {0, 1} + edge (1, 2) includes (0, 1) and excludes {4, 5}.
    label_conflict_labels: Labels = {(0, 1): "same", (0, 2): "parent", (1, 2): "sibling", (4, 5): "same"}
    assert contradicted_pairs(find_contradictions(label_conflict_labels, 6)) == {
        (0, 1): (LABEL_CONFLICT,),
        (0, 2): (LABEL_CONFLICT,),
        (1, 2): (LABEL_CONFLICT,),
    }

    # Cycle across two collapsed `same` classes {0, 1} and {2, 3} includes both `same` edges, not {4, 5}.
    cycle_labels: Labels = {
        (0, 1): "same",
        (2, 3): "same",
        (0, 2): "parent",
        (1, 3): "child",
        (4, 5): "same",
    }
    by_pair = contradicted_pairs(find_contradictions(cycle_labels, 6))
    assert (0, 1) in by_pair and (2, 3) in by_pair
    assert (4, 5) not in by_pair
    assert any(
        c.kind == CYCLE and (0, 1) in c.pairs and (2, 3) in c.pairs
        for c in find_contradictions(cycle_labels, 6)
    )


def test_symmetric_labels_never_conflict_on_their_own() -> None:
    labels = {
        p: r
        for p, r in zip(
            itertools.combinations(range(4), 2), ["related", "sibling", "unrelated"] * 2, strict=True
        )
    }
    assert find_contradictions(labels, 4) == []


def test_a_long_chain_does_not_exhaust_the_stack() -> None:
    n = 30_000
    labels = {(i, i + 1): "parent" for i in range(n)}
    assert find_contradictions(labels, n + 1) == []
    labels[(0, n)] = "child"  # n is broader than 0: closes the chain into one cycle
    (c,) = find_contradictions(labels, n + 1)
    assert c.kind == CYCLE and len(c.concepts) == n + 1


def test_an_empty_and_a_one_concept_graph_have_no_contradiction() -> None:
    assert find_contradictions({}, 0) == [] and find_contradictions({}, 1) == []


# ---- properties ----------------------------------------------------------------------------------------------------
@st.composite
def consistent(draw: st.DrawFn) -> tuple[Labels, int]:
    """A labelling made from a hidden order and a hidden grouping: it cannot contradict itself."""
    n = draw(st.integers(2, 9))
    depth = draw(st.lists(st.integers(0, 3), min_size=n, max_size=n))  # a strict hierarchy level per concept
    group = draw(
        st.lists(st.integers(0, 2), min_size=n, max_size=n)
    )  # concepts of one group and level are `same`
    cls = [(depth[i], group[i]) for i in range(n)]
    labels: Labels = {}
    for a, b in itertools.combinations(range(n), 2):
        if cls[a] == cls[b]:
            rel = "same"
        elif depth[a] != depth[b] and draw(st.booleans()):
            rel = "parent" if depth[a] < depth[b] else "child"  # a smaller level is broader
        else:
            rel = draw(st.sampled_from(["related", "unrelated"]))
        # the same two classes must always get the same oriented label: derive it from the classes, not from draw order
        labels[(a, b)] = rel
    # make every pair of two classes agree: take the label of the first pair seen for the class pair
    first: dict[tuple[tuple[int, int], tuple[int, int]], str] = {}
    for (a, b), rel in list(labels.items()):
        if cls[a] == cls[b]:
            continue
        key = (cls[a], cls[b])
        inverse_key = (cls[b], cls[a])
        if key in first:
            labels[(a, b)] = first[key]
        elif inverse_key in first:
            labels[(a, b)] = invert(first[inverse_key])
        else:
            first[key] = rel
    return labels, n


@given(consistent())
def test_a_labelling_made_from_an_order_and_a_grouping_has_no_contradiction(case: tuple[Labels, int]) -> None:
    labels, n = case
    assert find_contradictions(labels, n) == []


@given(
    st.integers(2, 8).flatmap(
        lambda n: st.tuples(
            st.just(n),
            st.dictionaries(
                st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda p: p[0] < p[1]),
                st.sampled_from(["same", "parent", "child", "sibling", "related", "unrelated"]),
                max_size=20,
            ),
            st.permutations(list(range(n))),
        )
    )
)
def test_the_contradicted_pairs_do_not_depend_on_how_the_concepts_are_numbered(
    case: tuple[int, Labels, list[int]],
) -> None:
    n, labels, perm = case
    renamed: Labels = {}
    for (a, b), rel in labels.items():
        x, y = perm[a], perm[b]
        renamed[(x, y) if x < y else (y, x)] = rel if x < y else invert(rel)
    original = contradicted_pairs(find_contradictions(labels, n))
    moved = contradicted_pairs(find_contradictions(renamed, n))

    def mapped(pair: tuple[int, int]) -> tuple[int, int]:
        x, y = perm[pair[0]], perm[pair[1]]
        return (x, y) if x < y else (y, x)

    assert {mapped(p): k for p, k in original.items()} == moved


@given(
    n=st.integers(1, 10),
    edges=st.lists(st.tuples(st.integers(0, 9), st.integers(0, 9)), max_size=30),
)
def test_tarjan_components_are_the_mutual_reachability_classes(n: int, edges: list[tuple[int, int]]) -> None:
    edges = [(u % n, v % n) for u, v in edges]
    adjacency: dict[int, list[int]] = {}
    for u, v in edges:
        adjacency.setdefault(u, []).append(v)
    reach = {i: {i} for i in range(n)}
    changed = True
    while changed:  # transitive closure by brute force: the oracle
        changed = False
        for u, v in edges:
            new = reach[v] - reach[u]
            if new:
                reach[u] |= new
                changed = True
    want = {frozenset(j for j in range(n) if i in reach[j] and j in reach[i]) for i in range(n)}
    got = {frozenset(c) for c in strongly_connected(range(n), adjacency)}
    assert got == want
