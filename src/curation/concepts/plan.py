"""Identities of the S3 work: stage hashes, shard ids, input digests and the per-source context a worker needs.

A shard of S3 is done when its state file is committed for the same (stage, shard, stage hash, input digest). The stage
hash covers what changes a result (models, queries, rules, `top_k`, `mad_scale`, library versions, `CODE_VERSION`), never
devices, workers, blocks or budgets. The input digest covers what the shard reads: the S2 attempts, the concept files
and the attempts of the S3 shards it depends on, so a changed image or concept file redoes exactly what depends on it."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata
from typing import Any

from curation.gpu_pass.stagehash import ADAPTER_LIBRARIES, COMMON_LIBRARIES
from curation.storage.keys import shard_id_for

from .inputs import ShardRef
from .queries import QueryRow
from .settings import ConceptsSettings
from .tables import (
    SPACE_CONCEPT,
    SPACE_KEYWORD,
    STAGE_CONCEPTS,
    STAGE_HEALTH,
    STAGE_REF_NEAREST,
    STAGE_REF_SCORES,
    STAGE_REF_STATS,
    STAGE_REFERENCES,
    STAGE_SCORES,
    STAGE_STATS,
    STAGE_TEXT,
)

# bump when a table layout, a score formula or a row rule changes: it enters every stage hash. v2 (T-ROOTFREE, decision
# 307): no root concept, and the files directly in a source root leave the image population of every S3 table
CODE_VERSION = "concepts.v2"


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest_of(*parts: str) -> str:
    """Length-prefixed hash of strings (so ('a', 'bc') and ('ab', 'c') differ)."""
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def library_versions(settings: ConceptsSettings) -> dict[str, str]:
    names = set(COMMON_LIBRARIES) | set(ADAPTER_LIBRARIES.get(settings.text.adapter, ()))
    out: dict[str, str] = {}
    for name in sorted(names):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "absent"
    return out


def stage_hash(settings: ConceptsSettings, stage: str, versions: dict[str, str] | None = None) -> str:
    """Stage hash of one S3 stage. Text vectors depend only on the text tower; the later stages on everything before."""
    view: dict[str, Any]
    if stage == STAGE_TEXT:
        view = {"text": settings.text.identity()}
    elif stage in (STAGE_CONCEPTS, STAGE_STATS):
        view = settings.concepts_view()
    elif stage == STAGE_SCORES:
        view = settings.scores_view()
    elif stage == STAGE_HEALTH:
        view = settings.health_view()
    elif stage == STAGE_REFERENCES:
        view = settings.references_view()
    elif stage == STAGE_REF_NEAREST:
        # what selects the references (with the layout tag); the z scale and the outlier cut only change the rows the
        # parent assembles, so they rerun no nearest-centroid product
        view = {k: v for k, v in settings.references_view().items() if k not in ("mad_scale", "outlier_z")}
    elif stage == STAGE_REF_STATS:
        view = settings.reference_stats_view()
    elif stage == STAGE_REF_SCORES:
        view = settings.reference_scores_view()
    else:
        raise ValueError(f"unknown S3 stage {stage!r}")
    if stage in (STAGE_STATS, STAGE_REF_STATS):
        from .stat_intermediate import ROUTE

        view = {**view, "statistics_route": ROUTE}
    body = canonical(
        {
            "stage": stage,
            "view": view,
            "libraries": versions if versions is not None else library_versions(settings),
            "code_version": CODE_VERSION,
        }
    )
    return "sha256:" + hashlib.sha256(body).hexdigest()


def text_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concept-text")


def concepts_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concepts")


def health_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "folder-health")


def references_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concept-references")


def ref_nearest_shard_id(source_id: str, part: str) -> str:
    """`reference_nearest`: part `inputs` (written by the parent) or the S2 reference shard id of one task."""
    return shard_id_for(source_id, "reference-nearest", part)


def ref_stats_shard_id(source_id: str, lo: int, hi: int) -> str:
    """One `reference_stats` shard per block of reference concepts (positions [lo, hi) in ordinal order)."""
    return shard_id_for(source_id, "reference-stats", str(lo), str(hi))


def stats_shard_id(source_id: str, space: str, lo: int, hi: int) -> str:
    return shard_id_for(source_id, "concept-stats", space, str(lo), str(hi))


def queries_digest(rows: Sequence[QueryRow]) -> str:
    h = hashlib.sha256()
    for r in rows:
        for part in (str(r.concept_ordinal), r.kind, r.text_hash):
            raw = part.encode("ascii", errors="strict")
            h.update(len(raw).to_bytes(8, "big"))
            h.update(raw)
    return "sha256:" + h.hexdigest()


@dataclass(frozen=True, slots=True)
class StatsBlock:
    space: str  # tables.SPACE_CONCEPT or SPACE_KEYWORD
    lo: int
    hi: int
    shard_id: str
    input_digest: str


@dataclass(frozen=True, slots=True)
class RefStatsBlock:
    """One `reference_stats` block (T-REFINFO B4 fix round 1): the reference concepts at positions [lo, hi) of the
    source's ascending reference-concept ordinals, one worker task and one committed shard."""

    lo: int
    hi: int
    shard_id: str
    input_digest: str


@dataclass(frozen=True, slots=True)
class Hashes:
    text: str
    concepts: str
    stats: str
    scores: str
    health: str
    references: str  # `concept_references` (T-REFINFO B3)
    ref_stats: str  # `reference_stats` (T-REFINFO B4)
    ref_scores: str  # `reference_scores` (T-REFINFO B4); its shards reuse the S2 image shard ids
    ref_nearest: str  # `reference_nearest` (B4 fix round 1b): the view of `concept_references`


@dataclass(frozen=True, slots=True)
class SourceContext:
    """Everything a worker needs to find the committed inputs of one source (small; sent with every task)."""

    source_id: str
    refs: tuple[ShardRef, ...]
    n_images: int  # embedded rows over all shards: what the statistics run over
    n_concepts: int
    n_keywords: int
    text: tuple[str, str]  # (shard id, input digest)
    concepts: tuple[str, str]
    stats: tuple[StatsBlock, ...]
    hashes: Hashes


def stats_blocks(
    source_id: str, n_concepts: int, n_keywords: int, block: int, concepts_attempt: str, n_images: int
) -> tuple[StatsBlock, ...]:
    """Cut both column spaces into blocks of at most `block` columns; the digest binds a block to the concepts shard
    and the image count it ran on."""
    out: list[StatsBlock] = []
    for space, total in ((SPACE_CONCEPT, n_concepts), (SPACE_KEYWORD, n_keywords)):
        for lo in range(0, total, block):
            hi = min(lo + block, total)
            out.append(
                StatsBlock(
                    space,
                    lo,
                    hi,
                    stats_shard_id(source_id, space, lo, hi),
                    digest_of("stats", concepts_attempt, space, str(lo), str(hi), str(n_images)),
                )
            )
    return tuple(out)


def scores_digest(ref: ShardRef, concepts_attempt: str, stats_attempts: Sequence[str]) -> str:
    return digest_of(
        "scores",
        ref.job.input_digest,
        ref.gpu_attempt_id,
        ref.files_digest,
        concepts_attempt,
        *stats_attempts,
    )
