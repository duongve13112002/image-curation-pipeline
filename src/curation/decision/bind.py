"""Bind the stored tables to the facts the pure policy reads. Pure functions over plain tables: no storage, no clock.

* `bind_flags`: the sparse `flags` table -> the flags of one content.
* `bind_routes`: the routing tables and the `vlm_calls` rows -> one `RouteFact` per cluster. The S7 queue is rebuilt from
  the current routing (S7's own pure function): a stored row counts only when its `call_id` is in that queue and names the
  same content, so a chunk left by an older routing or an older chunk size is never read as an answer (hazard 4). A queued
  request with no usable row is unadjudicated; a request the queue never held (cut by `vlm.max_calls_per_cluster`) is
  "not asked" and is not doubt (decision 138).
* `TreeRelations`: the effective concept relations as the `Relations` the policy reads (decision 136)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

from curation.concepts.tree.graph import find_contradictions
from curation.concepts.tree.merge import labels_of
from curation.concepts.tree.tags import RelationGraph

from .inputs import SourceRelations, rebuild_queue
from .policy import (
    CandidateFact,
    FlagFact,
    KeywordFact,
    RequestKey,
    RouteFact,
    VlmFact,
)
from .tags import Concept

# protocol-bound: `concept_relations.relation` values that constrain tags (tree/tags.py)
_CHILD, _PARENT = "child", "parent"


def bind_flags(table: pa.Table) -> dict[str, tuple[FlagFact, ...]]:
    out: dict[str, list[FlagFact]] = defaultdict(list)
    for cid, flag, action in zip(
        table["content_id"].to_pylist(), table["flag"].to_pylist(), table["action"].to_pylist(), strict=True
    ):
        out[cid].append(FlagFact(flag, action))
    return {k: tuple(v) for k, v in out.items()}


def _vlm_by_call(rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Mapping[str, Any]], int]:
    """call_id -> row. A call id in two chunks keeps the first (lowest chunk index) and is counted."""
    by: dict[str, Mapping[str, Any]] = {}
    repeated = 0
    for r in rows:
        if r["call_id"] in by:
            repeated += 1
        else:
            by[r["call_id"]] = r
    return by, repeated


def bind_routes(
    tables: list[pa.Table],
    vlm_rows: Sequence[Mapping[str, Any]],
    *,
    max_calls: int,
    scorer_prompt: str,
    keyword_prompt: str,
    keyword_auto_accept: bool,
) -> tuple[dict[str, RouteFact], dict[str, int]]:
    """(cluster_id -> RouteFact, counts of the binding)."""
    queue = rebuild_queue(max_calls, scorer_prompt, keyword_prompt, keyword_auto_accept, tables)
    by_call, repeated = _vlm_by_call(vlm_rows)
    asked: dict[str, set[RequestKey]] = defaultdict(set)
    answers: dict[str, dict[RequestKey, VlmFact]] = defaultdict(dict)
    models: dict[str, set[str]] = defaultdict(set)
    n_answered = 0
    for item in queue:
        key: RequestKey = (item.kind, item.concept_source_id, item.concept_ordinal, item.keyword_index)
        asked[item.cluster_id].add(key)
        row = by_call.get(item.call_id)
        if row is None or row["content_id"] != item.content_id:
            continue  # missing or written for other content: unadjudicated
        answers[item.cluster_id][key] = VlmFact(row["status"], row["p_present"], row["verified"])
        n_answered += 1
        if row.get("model_id"):
            models[item.cluster_id].add(row["model_id"])
    routes: dict[str, RouteFact] = {}
    for t in tables:
        for r in t.to_pylist():
            cid = r["cluster_id"]
            if cid in routes:
                raise ValueError(f"cluster {cid!r} is routed in two shards")  # S6's index forbids it
            if r["model_id"]:
                models[cid].add(r["model_id"])
            routes[cid] = RouteFact(
                band=r["band"],
                folder_review=bool(r["folder_review"]),
                source_id=r["source_id"],
                ordinal=r["concept_ordinal"],
                p_present=r["p_present"],
                # T-032: absent in a routing shard written before the probe columns (its probe was off): null
                probe_p=r.get("probe_p"),
                absent_by=r.get("absent_by"),
                keywords=tuple(
                    KeywordFact(k["keyword_index"], bool(k["present_by_score"])) for k in r["keyword_p"]
                ),
                candidates=tuple(
                    CandidateFact(c["source_id"], c["concept_ordinal"], c["p_present"], c["via"])
                    for c in r["candidates"]
                ),
                asked=frozenset(asked.get(cid, ())),
                answers=dict(answers.get(cid, {})),
                model_ids=tuple(sorted(models.get(cid, ()))),
            )
    return routes, {"queued": len(queue), "answered": n_answered, "repeated_call_rows": repeated}


class TreeRelations:
    """The tags' constraints of every folder-mode source: a parent-child or related pair that constrains tags (not one
    inside an unresolved contradiction: the tree's own rule) keeps two concepts from standing together. Concepts of two
    sources have no pair, so nothing constrains them."""

    def __init__(self, per_source: Mapping[str, SourceRelations]) -> None:
        self._graphs: dict[str, RelationGraph] = {}
        self._parents: dict[Concept, list[Concept]] = defaultdict(list)
        for sid, rel in per_source.items():
            decisions = dict(rel.decisions)
            graph = RelationGraph(decisions, find_contradictions(labels_of(decisions), rel.n_concepts))
            self._graphs[sid] = graph
            for a, b in decisions:
                label = graph.constraint(a, b)
                if label == _CHILD:
                    self._parents[(sid, a)].append((sid, b))
                elif label == _PARENT:
                    self._parents[(sid, b)].append((sid, a))

    def allowed_together(self, a: Concept, b: Concept) -> bool:
        if a[0] != b[0] or a[0] not in self._graphs:
            return True
        return self._graphs[a[0]].allowed_together(a[1], b[1])

    def parents(self, c: Concept) -> Sequence[Concept]:
        return sorted(self._parents.get(c, ()))
