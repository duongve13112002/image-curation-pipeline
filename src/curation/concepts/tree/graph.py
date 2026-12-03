"""Contradictions in the relation graph, found by structure only (no hand-written pruning, R-032).

Concepts joined by `same` are one class (disjoint sets). Every other labelled pair is then an edge between two classes,
and three things cannot all be true of a consistent taxonomy:

- `same_conflict`: a pair labelled other than `same` whose two concepts are in one class;
- `label_conflict`: two class-level edges between the same two classes that say different things (after orienting both
  the same way), for example `parent` of one member and `sibling` of another;
- `cycle`: the `parent` to `child` edges between classes form a directed cycle (a strongly connected component of
  more than one class; Tarjan's algorithm, iterative so that a long chain cannot exhaust the stack).

Nothing is repaired: a contradiction is reported, exported for review (R-015, R-034) and, until a verdict is imported,
gives no tag constraint (R-001: a tag is never lost on doubt)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from curation.dedup.unionfind import UnionFind

from .relations import CHILD, PARENT, SAME, invert

SAME_CONFLICT, LABEL_CONFLICT, CYCLE = (
    "same_conflict",
    "label_conflict",
    "cycle",
)  # protocol-bound: review reasons

Pair = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Contradiction:
    kind: str
    concepts: tuple[int, ...]  # every concept ordinal the contradiction touches, ascending
    pairs: tuple[Pair, ...]  # the labelled pairs that take part, ascending


def strongly_connected(nodes: Iterable[int], adjacency: Mapping[int, Sequence[int]]) -> list[list[int]]:
    """Tarjan's strongly connected components, iterative; every node appears in exactly one component."""
    index: dict[int, int] = {}
    low: dict[int, int] = {}
    on_stack: set[int] = set()
    stack: list[int] = []
    out: list[list[int]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(adjacency.get(root, ())))]
        while work:
            v, neighbours = work[-1]
            descended = False
            for w in neighbours:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    work.append((w, iter(adjacency.get(w, ()))))
                    descended = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if descended:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[v])
            if low[v] == index[v]:
                component: list[int] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    component.append(w)
                    if w == v:
                        break
                out.append(component)
    return out


def find_contradictions(labels: Mapping[Pair, str], n_concepts: int) -> list[Contradiction]:
    """The contradictions of `labels` (pair (a, b) with a < b to the relation of a to b), in a stable order."""
    sets = UnionFind(n_concepts)
    same = [(a, b) for (a, b), rel in labels.items() if rel == SAME]
    if same:
        sets.union_batch(
            np.asarray([a for a, _ in same], dtype=np.int64), np.asarray([b for _, b in same], dtype=np.int64)
        )
    klass = sets.labels()
    members: dict[int, list[int]] = defaultdict(list)
    for concept in {c for pair in labels for c in pair}:
        members[int(klass[concept])].append(concept)
    out: list[Contradiction] = []

    same_in_class: dict[int, list[Pair]] = defaultdict(list)
    inside: dict[int, list[Pair]] = defaultdict(list)  # same_conflict, by class
    between: dict[Pair, dict[str, list[Pair]]] = defaultdict(lambda: defaultdict(list))
    for (a, b), rel in sorted(labels.items()):
        ca, cb = int(klass[a]), int(klass[b])
        if rel == SAME:
            same_in_class[ca].append((a, b))
            continue
        if ca == cb:
            inside[ca].append((a, b))
            continue
        lo, hi = (ca, cb) if ca < cb else (cb, ca)
        between[(lo, hi)][rel if ca < cb else invert(rel)].append((a, b))
    for c, pairs in sorted(inside.items()):
        all_pairs = sorted([*pairs, *same_in_class[c]])
        out.append(Contradiction(SAME_CONFLICT, tuple(sorted(members[c])), tuple(all_pairs)))
    for (lo, hi), by_label in sorted(between.items()):
        if len(by_label) > 1:
            pairs = sorted(
                [*(p for group in by_label.values() for p in group), *same_in_class[lo], *same_in_class[hi]]
            )
            out.append(Contradiction(LABEL_CONFLICT, tuple(sorted(members[lo] + members[hi])), tuple(pairs)))

    adjacency: dict[int, list[int]] = defaultdict(list)  # broader class -> narrower class
    directed: list[tuple[Pair, int, int]] = []
    for (a, b), rel in sorted(labels.items()):
        if rel not in (PARENT, CHILD):
            continue
        ca, cb = int(klass[a]), int(klass[b])
        if ca == cb:
            continue  # already a same_conflict
        broad, narrow = (ca, cb) if rel == PARENT else (cb, ca)
        adjacency[broad].append(narrow)
        directed.append(((a, b), broad, narrow))
    cyclic = [c for c in strongly_connected(sorted(adjacency), adjacency) if len(c) > 1]
    component_of = {k: i for i, component in enumerate(cyclic) for k in component}
    on_cycle: dict[int, list[Pair]] = defaultdict(list)
    for pair, broad, narrow in directed:
        if component_of.get(broad, -1) == component_of.get(narrow, -2):
            on_cycle[component_of[broad]].append(pair)
    for i, component in enumerate(cyclic):
        concepts = tuple(sorted(c for k in component for c in members[k]))
        cycle_pairs = sorted([*on_cycle[i], *(p for k in component for p in same_in_class[k])])
        out.append(Contradiction(CYCLE, concepts, tuple(cycle_pairs)))
    out.sort(key=lambda c: (c.kind, c.pairs[0] if c.pairs else (-1, -1), c.concepts))
    return out


def contradicted_pairs(found: Iterable[Contradiction]) -> dict[Pair, tuple[str, ...]]:
    """pair -> the kinds of contradiction it takes part in, sorted."""
    kinds: dict[Pair, set[str]] = defaultdict(set)
    for c in found:
        for pair in c.pairs:
            kinds[pair].add(c.kind)
    return {pair: tuple(sorted(k)) for pair, k in sorted(kinds.items())}
