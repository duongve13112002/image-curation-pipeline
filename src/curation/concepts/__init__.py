"""Stage S3: concepts, concept text embeddings, exact concept statistics, concept scores, keyword scores and folder
health (docs/stages/S3-concept-scores.md; tables in contracts/README.md). `discover` is the reusable reader of the
folder-mode concept rules; the stage itself is `run_concepts`. Importing this package needs no GPU library."""

from __future__ import annotations

from .discover import Concept, Discovery, FolderRules, SourceInput, discover, refuse_tag_separator
from .errors import ConceptsConfigError, ConceptsError, ConceptsInputError, ConceptsMemoryError, ConceptsStale
from .reader import (
    open_chain,
    read_concept_scores,
    read_concept_stats,
    read_concept_text,
    read_concepts,
    read_folder_health,
    read_keyword_scores,
    read_keyword_stats,
    read_prototypes,
    read_report,
)
from .run import Chain, ConceptsReport, SourceReport, run_concepts
from .settings import ConceptsSettings

__all__ = [
    "Chain",
    "Concept",
    "ConceptsConfigError",
    "ConceptsError",
    "ConceptsInputError",
    "ConceptsMemoryError",
    "ConceptsReport",
    "ConceptsSettings",
    "ConceptsStale",
    "Discovery",
    "FolderRules",
    "SourceInput",
    "SourceReport",
    "discover",
    "open_chain",
    "read_concept_scores",
    "read_concept_stats",
    "read_concept_text",
    "read_concepts",
    "read_folder_health",
    "read_keyword_scores",
    "read_keyword_stats",
    "read_prototypes",
    "read_report",
    "refuse_tag_separator",
    "run_concepts",
]
