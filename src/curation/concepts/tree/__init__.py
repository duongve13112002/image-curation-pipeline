"""The concept tree of S3 (docs/stages/S3-concept-scores.md, section "Concept tree"; tables in contracts/README.md):
neighbour pairs by concept text embedding, one labelling request per pair through the S7 client, contradictions, agent
review batches and verdicts, and the tag rules of decision 68 as a pure function of the tables.

The entry is `run_concept_tree`; the command-line entry is the `tree` mode (`python -m curation tree`, T-023). Importing this package needs no GPU library and sends
nothing: only `run_concept_tree` calls the client."""

from __future__ import annotations

from .graph import Contradiction, contradicted_pairs, find_contradictions
from .merge import merge_decisions
from .plan import TreeInputs
from .reader import (
    TreeChain,
    TreeSource,
    effective_relations,
    locate,
    open_tree,
    read_calls,
    read_pairs,
    read_relations,
    read_verdicts,
    read_verdicts_checked,
)
from .relations import Decision, invert, oriented
from .review import ImportReport, export_review, import_verdicts
from .run import TreeReport, TreeSourceReport, run_concept_tree
from .settings import SearchSettings, TreeSettings
from .tags import RelationGraph

__all__ = [
    "Contradiction",
    "Decision",
    "ImportReport",
    "RelationGraph",
    "SearchSettings",
    "TreeChain",
    "TreeInputs",
    "TreeReport",
    "TreeSettings",
    "TreeSource",
    "TreeSourceReport",
    "contradicted_pairs",
    "effective_relations",
    "export_review",
    "find_contradictions",
    "import_verdicts",
    "invert",
    "locate",
    "merge_decisions",
    "open_tree",
    "oriented",
    "read_calls",
    "read_pairs",
    "read_relations",
    "read_verdicts",
    "read_verdicts_checked",
    "run_concept_tree",
]
