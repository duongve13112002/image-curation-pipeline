"""Errors of stage S3 (concepts, concept scores, folder health). Each names what to do; none is retried silently."""

from __future__ import annotations


class ConceptsConfigError(ValueError):
    """A profile value S3 cannot use; the message starts with the dotted key."""


class ConceptsError(RuntimeError):
    """The stage ended with tasks undone, or a worker pool that could not finish."""


class ConceptsInputError(ConceptsError):
    """The inputs of S3 are not usable: no concepts, no embeddings, a keyword that contains the tag separator (the
    message lists every offender), or a missing earlier stage."""


class ConceptsMemoryError(ConceptsError):
    """One concept's scores over all images do not fit `concepts.stats.host_memory_gb` (R-037: the exact median and MAD
    need every score of one concept in memory; raise the budget)."""


class ConceptsStale(LookupError):
    """A reader met a shard that is missing, or was written under another stage hash or inputs than the current ones."""
