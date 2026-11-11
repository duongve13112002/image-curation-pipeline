"""The effective relation of every pair: the model's row, replaced by an agent verdict, replaced by a user verdict.

A pure function of the committed tables: the model table is never rewritten (a verdict is a separate shard), so the
merge can be redone at any time and a verdict can be withdrawn by removing its shard. Among verdicts of the same
source the later table wins; an `unsure` verdict changes nothing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import pyarrow as pa

from .relations import SOURCE_MODEL, SOURCE_RANK, UNSURE, Decision

Pair = tuple[int, int]


def model_decisions(relations: pa.Table) -> dict[Pair, Decision]:
    """The decisions of a `concept_relations` table (every row keeps its own `source`)."""
    return {
        (a, b): Decision(rel, src)
        for a, b, rel, src in zip(
            relations["a"].to_pylist(),
            relations["b"].to_pylist(),
            relations["relation"].to_pylist(),
            relations["source"].to_pylist(),
            strict=True,
        )
    }


def merge_decisions(model: pa.Table, verdicts: Sequence[pa.Table]) -> dict[Pair, Decision]:
    """pair -> decision, in canonical order (a < b), after every verdict table in the order given."""
    merged = model_decisions(model)
    for table in verdicts:
        rows = zip(
            table["a"].to_pylist(),
            table["b"].to_pylist(),
            table["verdict"].to_pylist(),
            table["source"].to_pylist(),
            strict=True,
        )
        for a, b, verdict, source in rows:
            if verdict == UNSURE:
                continue
            held = merged.get((a, b))
            if held is None or SOURCE_RANK[source] >= SOURCE_RANK[held.source]:
                merged[(a, b)] = Decision(verdict, source)
    return dict(sorted(merged.items()))


def settled_pairs(verdicts: Sequence[pa.Table]) -> set[Pair]:
    """Pairs a person or an agent has already looked at (any verdict, `unsure` included): never sent again."""
    seen: set[Pair] = set()
    for table in verdicts:
        seen.update(zip(table["a"].to_pylist(), table["b"].to_pylist(), strict=True))
    return seen


def labels_of(decisions: Mapping[Pair, Decision]) -> dict[Pair, str]:
    return {pair: d.relation for pair, d in decisions.items()}


def is_model(decision: Decision) -> bool:
    return decision.source == SOURCE_MODEL
