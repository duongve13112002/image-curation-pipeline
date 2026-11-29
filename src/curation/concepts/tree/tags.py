"""The tag rules of decision 68 as a pure function of the relation tables (what S6 and S8 read).

- A present child keeps its own tag and the parent's tag is not added (no parent tag is added, ever).
- Two concepts related to each other never become two tags of one image.
- Siblings, `same` pairs and unrelated concepts may all keep their tags (each only when present).
- A pair gives no constraint when it is unlabelled (a failed call, no verdict yet), when the model's label sits in a
  contradiction nobody has resolved, or when a decided label sits in a cycle: a tag is never lost on doubt (R-001).

Tags are keyword texts: equal keywords of two concepts are one tag, different ones stay separate, so the caller maps
the kept concepts to their keywords. Only direct pairs of the table are used (a grandparent is not inferred)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from .graph import CYCLE, Contradiction, contradicted_pairs, strongly_connected
from .relations import CHILD, PARENT, RELATED, SOURCE_MODEL, Decision, invert

Pair = tuple[int, int]


class RelationGraph:
    """The effective, constraint-bearing relations between concepts."""

    def __init__(self, decisions: Mapping[Pair, Decision], contradictions: Sequence[Contradiction]) -> None:
        self._decisions = dict(decisions)
        self._doubt = contradicted_pairs(contradictions)
        self._constraining: dict[Pair, str] = {}
        for pair, decision in self._decisions.items():
            if not self._gives_constraint(pair, decision) or decision.relation not in (
                PARENT,
                CHILD,
                RELATED,
            ):
                continue
            self._constraining[pair] = decision.relation
        adjacency: dict[int, list[int]] = defaultdict(list)
        for (a, b), relation in self._constraining.items():
            if relation == PARENT:
                adjacency[a].append(b)
            elif relation == CHILD:
                adjacency[b].append(a)
        cycles = [
            component for component in strongly_connected(sorted(adjacency), adjacency) if len(component) > 1
        ]
        cycle_of = {node: i for i, component in enumerate(cycles) for node in component}
        self._children: dict[int, set[int]] = defaultdict(set)
        for pair, relation in list(self._constraining.items()):
            a, b = pair
            if relation in (PARENT, CHILD) and a in cycle_of and cycle_of.get(b) == cycle_of[a]:
                del self._constraining[pair]
                continue
            if relation == PARENT:
                self._children[a].add(b)
            elif relation == CHILD:
                self._children[b].add(a)

    def _gives_constraint(self, pair: Pair, decision: Decision) -> bool:
        kinds = self._doubt.get(pair)
        if kinds is None:
            return True
        if decision.source == SOURCE_MODEL:
            return False  # a model label inside an unresolved contradiction
        return CYCLE not in kinds  # a decided label counts, except inside a cycle

    def relation(self, x: int, y: int) -> str | None:
        """How `x` relates to `y` by the effective label of the pair, whatever its constraint; None if unlabelled."""
        if x == y:
            return None
        pair = (x, y) if x < y else (y, x)
        decision = self._decisions.get(pair)
        if decision is None:
            return None
        return decision.relation if x < y else invert(decision.relation)

    def constraint(self, x: int, y: int) -> str | None:
        """`parent`, `child` or `related` (how `x` relates to `y`) when the pair constrains tags, else None."""
        if x == y:
            return None
        pair = (x, y) if x < y else (y, x)
        label = self._constraining.get(pair)
        if label is None:
            return None
        return label if x < y else invert(label)

    def allowed_together(self, x: int, y: int) -> bool:
        """False for a parent-child or related pair that constrains tags; True for everything else."""
        return self.constraint(x, y) is None

    def keep_compatible(self, order: Sequence[int]) -> list[int]:
        """The concepts of `order` (best first, for example the own concept, then candidates by p_present) whose tags
        may stand together: a present child removes its parent, then of two related concepts the earlier one in
        `order` is kept. The result keeps the order of `order`."""
        present: list[int] = list(dict.fromkeys(order))
        present_set = set(present)
        rest = [c for c in present if not (self._children.get(c, set()) & present_set)]
        kept: list[int] = []
        for c in rest:
            if all(self.constraint(c, k) != RELATED for k in kept):
                kept.append(c)
        return kept
