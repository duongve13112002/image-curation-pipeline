"""Stage S8: the decision policy (docs/stages/S8-policy.md). `policy` is a pure function of the facts the earlier stages
stored; `run_decisions` reads them, decides every decode shard in parallel and commits `decisions` and `review_queue`.
Importing this package needs no GPU library and sends nothing."""

from __future__ import annotations

from .errors import (
    DecisionConfigError,
    DecisionError,
    DecisionInputError,
    DecisionNotRun,
    DecisionPopulationError,
)
from .inputs import DecisionInputs, ShardData, ShardRef, SourceRelations, StorageDecisionInputs
from .policy import Decision, Facts, Policy, RouteFact, Verdict, apply_verdicts, decide
from .run import DecideSummary, ShardResult, build_policy, run_decisions
from .settings import DecisionSettings
from .tables import DECISIONS_SCHEMA, QUEUE_SCHEMA, STAGE
from .tags import TagBook
from .verdicts import REVIEWS_SCHEMA

__all__ = [
    "DECISIONS_SCHEMA",
    "QUEUE_SCHEMA",
    "REVIEWS_SCHEMA",
    "STAGE",
    "DecideSummary",
    "Decision",
    "DecisionConfigError",
    "DecisionError",
    "DecisionInputError",
    "DecisionInputs",
    "DecisionNotRun",
    "DecisionPopulationError",
    "DecisionSettings",
    "Facts",
    "Policy",
    "RouteFact",
    "ShardData",
    "ShardRef",
    "ShardResult",
    "SourceRelations",
    "StorageDecisionInputs",
    "TagBook",
    "Verdict",
    "apply_verdicts",
    "build_policy",
    "decide",
    "run_decisions",
]
