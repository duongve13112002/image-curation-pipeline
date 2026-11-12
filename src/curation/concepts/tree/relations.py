"""The relation tables of the concept tree and the orientation rule.

A pair is labelled once, from the lower ordinal `a` to the higher `b` (`a < b`): the row says how concept `a` relates to
concept `b`. `parent` means `a` is the broader concept; `child` means `a` is the narrower one. The other direction is
derived, never asked: `child` of (a, b) is `parent` of (b, a); `same`, `sibling`, `related` and `unrelated` are
symmetric (contracts/README.md, `concept_relations`)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

# protocol-bound: the contract's relation names and their inversion
SAME, PARENT, CHILD, SIBLING, RELATED, UNRELATED = (
    "same",
    "parent",
    "child",
    "sibling",
    "related",
    "unrelated",
)
INVERSE: Mapping[str, str] = {
    SAME: SAME,
    PARENT: CHILD,
    CHILD: PARENT,
    SIBLING: SIBLING,
    RELATED: RELATED,
    UNRELATED: UNRELATED,
}
# protocol-bound: `concept_relations.source`
SOURCE_MODEL, SOURCE_AGENT, SOURCE_USER = "model", "agent", "user"
# Decided-by order of the merge: a user verdict beats an agent verdict, which beats the model (PM answer 5, T-010)
SOURCE_RANK: Mapping[str, int] = {SOURCE_MODEL: 0, SOURCE_AGENT: 1, SOURCE_USER: 2}

# protocol-bound: `concept_relation_calls.status` values the stage writes besides the client's own (`ok`, `refused`,
# `schema_invalid`)
STATUS_OK = "ok"
STATUS_NOT_ALLOWED = "relation_not_allowed"  # a valid answer that `concepts.tree.relations` does not allow
STATUS_MALFORMED = "malformed_response"  # the provider's 2xx body was not the documented shape
# A 4xx answer that belongs to this request (400, 404, 413, 422 ...), never one of the statuses that refuse the whole
# backend (401, 402, 403): the pair is recorded as failed, goes to review, and the block commits.
STATUS_REJECTED = "provider_rejected"

# Shard stage and file names are short on purpose: a shard key is `shards/<32>/<stage>/<32>/<file>` and the Windows path
# limit (259 characters, with a 37-character temporary suffix) is spent mostly on it (`paths.py` checks it before the
# first request). The tables keep their contract names (contracts/README.md); the stage and the file name only say
# which part of the shard they hold.
STAGE_PAIRS = "concept_pairs"
STAGE_RELATIONS = "concept_relations"
STAGE_VERDICTS = "concept_verdicts"
FILE_PAIRS = "pairs.parquet"
FILE_RELATIONS = "relations.parquet"
FILE_CALLS = "calls.parquet"
FILE_VERDICTS = "verdicts.parquet"
FILE_REPORT = "report.json"
# A block that holds a pair in `REASK_STATUSES` carries this small marker (`{"backend_id": ...}`), so a rerun finds the
# blocks to look at from the listed files of the state, without reading every calls table.
FILE_REASK = "reask.json"
# The failures that can come from the backend and not from the pair (a wrong route answers 4xx or a wrong body for
# everything): a rerun against another backend identity asks these pairs again and keeps every answer.
REASK_STATUSES = (STATUS_REJECTED, STATUS_MALFORMED)

S = pa.string()
RELATIONS_SCHEMA = pa.schema(
    [
        pa.field("a", pa.int32(), nullable=False),
        pa.field("b", pa.int32(), nullable=False),
        pa.field("relation", S, nullable=False),
        pa.field("source", S, nullable=False),  # model, agent, user
        # Always null for a model row in this version: with a schema-constrained JSON answer the first token is `{`
        # and says nothing about the relation, and a model's own confidence is not evidence (contracts/README.md).
        pa.field("confidence", pa.float64()),
        pa.field("stage_hash", S, nullable=False),
    ]
)
CALLS_SCHEMA = pa.schema(
    [
        pa.field("a", pa.int32(), nullable=False),
        pa.field("b", pa.int32(), nullable=False),
        pa.field(
            "status", S, nullable=False
        ),  # ok, refused, schema_invalid, relation_not_allowed, malformed_response, provider_rejected
        pa.field("relation", S),  # the parsed answer when there was one (also when it was not allowed)
        pa.field("request_hash", S),
        pa.field("scoring_mode", S),
        pa.field("provider", S),
        pa.field("model_id", S),
        pa.field("prompt_id", S, nullable=False),
        pa.field("schema_hash", S),
        pa.field("warnings", pa.list_(S), nullable=False),  # warning codes
        pa.field("attempts", pa.int32(), nullable=False),  # attempts that reached the transport
        pa.field("latency_ms", pa.float64()),
        pa.field(
            "probe", pa.bool_(), nullable=False
        ),  # the first request of the role is the capability probe
        pa.field("error", S),  # the named error of a request that ended without an answer
        # Which backend (provider, model, revision, base URLs) was asked. In no stage hash: a changed URL keeps the
        # answers and only re-asks the pairs in `REASK_STATUSES` (`plan.backend_identity`).
        pa.field("backend_id", S, nullable=False),
        # How many times this pair was asked again after a `provider_rejected` outcome (`concepts.tree.rejected_reasks`
        # bounds it). Stored in the committed row, so a resumed run never pays a re-ask twice.
        pa.field("reasks", pa.int32(), nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)
VERDICTS_SCHEMA = pa.schema(
    [
        pa.field("a", pa.int32(), nullable=False),
        pa.field("b", pa.int32(), nullable=False),
        pa.field("verdict", S, nullable=False),  # a relation of a to b, or `unsure`
        pa.field("source", S, nullable=False),  # agent or user
        pa.field("agent", S),
        pa.field("model", S),
        pa.field("effort", S),
        pa.field("reason", S),
        pa.field("reviewed_at", S),
        pa.field("batch_id", S, nullable=False),
        pa.field("run_id", S, nullable=False),
        pa.field(
            "inputs_digest", S, nullable=False
        ),  # the concept text the batch was written for (plan.inputs_digest)
        pa.field("stage_hash", S, nullable=False),
    ]
)
UNSURE = "unsure"  # protocol-bound: a verdict that leaves the pair as it was


def invert(relation: str) -> str:
    return INVERSE[relation]


@dataclass(frozen=True, slots=True)
class Decision:
    """The relation of a pair and who decided it."""

    relation: str
    source: str


def oriented(a: int, b: int, relation: str, x: int, y: int) -> str:
    """How concept `x` relates to concept `y` when the stored row says `a` relates to `b` as `relation` (a < b)."""
    if (x, y) == (a, b):
        return relation
    if (x, y) == (b, a):
        return invert(relation)
    raise KeyError((x, y))


def relation_rows(
    pairs: Sequence[tuple[int, int]],
    answers: Sequence[Mapping[str, Any] | None],
    stage_hash: str,
) -> pa.Table:
    """`concept_relations` rows of the labelled pairs; `answers[i]` is None for a pair that has no label."""
    keep = [(p, ans) for p, ans in zip(pairs, answers, strict=True) if ans is not None]
    return pa.table(
        {
            "a": pa.array([p[0] for p, _ in keep], pa.int32()),
            "b": pa.array([p[1] for p, _ in keep], pa.int32()),
            "relation": [str(ans["relation"]) for _, ans in keep],
            "source": [SOURCE_MODEL] * len(keep),
            "confidence": pa.array([None] * len(keep), pa.float64()),
            "stage_hash": [stage_hash] * len(keep),
        },
        schema=RELATIONS_SCHEMA,
    )


def empty_table(schema: pa.Schema) -> pa.Table:
    return schema.empty_table()
