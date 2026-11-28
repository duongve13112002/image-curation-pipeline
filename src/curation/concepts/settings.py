"""Validated settings of stage S3. Every operational value comes from the profile; a missing, mistyped, sentinel or
out-of-range value is refused with its dotted key (AGENTS.md section 5). Nothing here imports torch.

The fitted values of `concepts.health.*` may still be sentinels in `score` mode (`reads.py`): they are then `None`, and
the health table holds nulls instead of a placeholder (R-004)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.settings import GpuPassSettings, ModelSpec, measured, parse_model_entry, worker_key
from curation.profile.enums import (
    CONCEPT_QUERY_KINDS,
    EMBEDDING_TEXT_PAIRS,
    GPU_COMPUTE,
    GPU_PROMPTED_ADAPTERS,
)
from curation.profile.sentinels import Sentinel

from .discover import FolderRules, SourceInput
from .errors import ConceptsConfigError
from .tables import REFERENCES_LAYOUT

POOLINGS = ("max", "mean")  # protocol-bound: how a concept's queries combine (`embedding.query_pooling`)
# artifact-bound: the text adapter that shares the embedding space of each main-embedding adapter (enums.EMBEDDING_TEXT_PAIRS);
# the profile names the entry, the pair is the check


@dataclass(frozen=True, slots=True)
class QueryText:
    keyword_join: str
    description_join: str
    lowercase: bool


@dataclass(frozen=True, slots=True)
class RunSettings:
    compute: str
    cpu_processes: int
    score_block: int
    shard_timeout_s: float
    worker_stop_s: float
    # T-GPUSTART (decision 520): worker admission to adoption, and kill or exit to reaped with VRAM back. None: the key
    # still holds its sentinel, refused only by `bounds` (fix round 1, R2-5: a mode without S3 never reads it)
    worker_start_timeout_s: float | None
    worker_exit_timeout_s: float | None
    # T-RESOPT-CONCEPTS (decision 296): true runs every S3 node as soon as the nodes it reads are done; false runs one
    # node at a time in the canonical (source, phase) order on the same pool (the serial reference)
    overlap: bool
    parent_threads: int  # threads of the parent-side steps (resume checks, concepts, references, health)

    def bounds(self, teardown_s: float) -> WorkerBounds:
        """The lifecycle bounds of the S3 workers (`runtime.teardown_timeout_s` is the CPU clock); a worker key that
        still holds its sentinel is refused here, where S3 builds its workers."""
        return WorkerBounds(
            measured(self.worker_start_timeout_s, "concepts.run.worker_start_timeout_s", ConceptsConfigError),
            self.worker_stop_s,
            measured(self.worker_exit_timeout_s, "concepts.run.worker_exit_timeout_s", ConceptsConfigError),
            teardown_s,
        )


@dataclass(frozen=True, slots=True)
class HealthSettings:
    coherence_rank_fraction: float | None  # None while the profile holds a fit_from_* sentinel
    min_coherence: float | None


@dataclass(frozen=True, slots=True)
class ReferenceAnnSettings:
    """`concepts.references.ann` (T-REFINFO B4): the nearest selected references of every image, never all pairs."""

    neighbors: int
    exact_below_references: int
    index_factory: str
    nprobe: int
    train_rows: int

    def approximate(self, n_references: int) -> bool:
        """True when a source with this many selected reference vectors is searched with FAISS."""
        return n_references >= self.exact_below_references

    def engine_name(self, n_references: int) -> str:
        """The engine and, for FAISS, every value that changes its candidates (an input digest part: the exact engine
        does not depend on the index values, so changing them reruns nothing below the cut)."""
        if not self.approximate(n_references):
            return "exact"
        return f"faiss:{self.index_factory}:nprobe={self.nprobe}:train_rows={self.train_rows}"


@dataclass(frozen=True, slots=True)
class ReferenceSettings:
    outlier_z: (
        float | None
    )  # None while `concepts.references.outlier_z` is the fit_from_reference_outliers sentinel
    top_m: int  # T-REFINFO B4: `ref_topm` = mean of the top_m cosines to a concept's selected references
    ann: ReferenceAnnSettings


@dataclass(frozen=True, slots=True)
class ConceptsSettings:
    gpu: GpuPassSettings  # models directory and cache, downloads, devices, VRAM, retries, the S2 slots
    main: ModelSpec  # the image side of the embedding space (`embedding.main_model.chosen`)
    text: ModelSpec  # its text tower
    sources: tuple[SourceInput, ...]  # folder-mode sources only; free-style sources skip S3
    rules: FolderRules
    queries: tuple[str, ...]
    pooling: str
    query_text: QueryText
    top_k: int
    mad_scale: float
    concept_block: int | None  # None: auto, as many concepts as `host_memory_gb` holds
    host_memory_gb: float
    run: RunSettings
    health: HealthSettings
    resume: bool
    references: ReferenceSettings
    # T-CTXGEN: `input.folder_mode.create_context`; None when the mapping has no such block (the profile schema refuses
    # that at load, so only a library caller's own mapping lacks it). Never part of an S3 stage hash: a generated text
    # reaches S3 through the concepts' content digest only, so `enabled: false` changes no S3 digest.
    create_context: Any = None

    @property
    def adopt_stale_config(self) -> tuple[str, ...]:
        """`runtime.adopt_stale_config`, read once by `GpuPassSettings` (T-ADOPTSTALE)."""
        return self.gpu.adopt_stale_config

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ConceptsSettings:
        """Validate the blocks S3 reads of a profile mapping (the S2 blocks are validated by `GpuPassSettings`)."""
        gpu = GpuPassSettings.from_values(values)
        concepts = _block(values, "concepts")
        embedding = _block(values, "embedding")
        registry = _block(values, "models")
        main = next(s.model for s in gpu.slots if s.slot == "main_embedding")
        text_key = _get(concepts, "concepts", "text_model")
        if isinstance(text_key, Sentinel) or not isinstance(text_key, str) or not text_key:
            raise ConceptsConfigError(
                f"concepts.text_model must name a key of models (it holds {text_key!r})"
            )
        raw = registry.get(text_key)
        if raw is None:
            raise ConceptsConfigError(f"concepts.text_model: {text_key!r} is not a key of models")
        try:
            text = parse_model_entry(text_key, raw)
        except ValueError as exc:
            raise ConceptsConfigError(str(exc)) from exc
        wanted = EMBEDDING_TEXT_PAIRS.get(main.adapter)
        if text.adapter != wanted:
            raise ConceptsConfigError(
                f"concepts.text_model: models.{text_key}.adapter is {text.adapter!r}, S3 needs {wanted!r} "
                f"(the text twin of the main model's adapter {main.adapter!r})"
            )
        if (text.repository, text.revision) != (main.repository, main.revision):
            raise ConceptsConfigError(
                f"concepts.text_model: models.{text_key} is {text.repository}@{text.revision}, the main model "
                f"models.{main.model_id} is {main.repository}@{main.revision}; the text tower must come from "
                "the same checkpoint (one embedding space)"
            )
        if text.output_dim != main.output_dim:
            raise ConceptsConfigError(
                f"concepts.text_model: output_dim {text.output_dim} differs from the main model's {main.output_dim}"
            )
        if gpu_compute(concepts) == "gpu" and text.vram_gb > gpu.vram_budget_gb:
            raise ConceptsConfigError(
                f"models.{text_key}.vram_gb ({text.vram_gb}) exceeds runtime.vram_budget_gb ({gpu.vram_budget_gb})"
            )
        instruction = _get(embedding, "embedding", "query_instruction")
        if instruction is not None:
            if not isinstance(instruction, str) or not instruction.strip():
                raise ConceptsConfigError(
                    f"embedding.query_instruction must be null or a non-empty text, got {instruction!r}"
                )
            if text.adapter not in GPU_PROMPTED_ADAPTERS:
                raise ConceptsConfigError(
                    f"embedding.query_instruction is set but the adapter {text.adapter!r} has no instruction channel; "
                    "set it to null"
                )
            # the instruction replaces the text tower's default system prompt; it then enters the text model's identity
            text = replace(text, input=replace(text.input, system_prompt=instruction))
        queries = _get(embedding, "embedding", "concept_queries")
        if (
            not isinstance(queries, list | tuple)
            or not queries
            or len(set(queries)) != len(queries)
            or any(q not in CONCEPT_QUERY_KINDS for q in queries)
        ):
            raise ConceptsConfigError(
                f"embedding.concept_queries must be a non-empty list of distinct values of {list(CONCEPT_QUERY_KINDS)}"
            )
        pooling = _get(embedding, "embedding", "query_pooling")
        if isinstance(pooling, Sentinel) or pooling not in POOLINGS:
            raise ConceptsConfigError(
                f"embedding.query_pooling must be one of {list(POOLINGS)}, got {pooling!r}"
            )
        qt = _block(concepts, "concepts", name="query_text")
        stats = _block(concepts, "concepts", name="stats")
        run = _block(concepts, "concepts", name="run")
        health = _block(concepts, "concepts", name="health")
        block_raw = _get(stats, "concepts.stats", "concept_block")
        if block_raw == "auto":
            concept_block: int | None = None
        else:
            concept_block = _int(stats, "concepts.stats", "concept_block", 1)
        runtime = _block(values, "runtime")
        resume = _get(runtime, "runtime", "resume")
        if not isinstance(resume, bool):
            raise ConceptsConfigError("runtime.resume must be true or false")
        rules = FolderRules.from_values(values)
        sources = tuple(s for s in rules.sources if s.mode == "folder")
        return cls(
            gpu=gpu,
            main=main,
            text=text,
            sources=sources,
            rules=rules,
            queries=tuple(queries),
            pooling=pooling,
            query_text=QueryText(
                keyword_join=_text(qt, "concepts.query_text", "keyword_join"),
                description_join=_text(qt, "concepts.query_text", "description_join"),
                lowercase=_bool(qt, "concepts.query_text", "lowercase"),
            ),
            top_k=_int(concepts, "concepts", "top_k", 1),
            mad_scale=_number(stats, "concepts.stats", "mad_scale"),
            concept_block=concept_block,
            host_memory_gb=_number(stats, "concepts.stats", "host_memory_gb"),
            run=RunSettings(
                compute=_enum(run, "concepts.run", "compute", GPU_COMPUTE),
                cpu_processes=_int(run, "concepts.run", "cpu_processes", 1),
                score_block=_int(run, "concepts.run", "score_block", 1),
                shard_timeout_s=_number(run, "concepts.run", "shard_timeout_s"),
                worker_stop_s=_number(run, "concepts.run", "worker_stop_s"),
                worker_start_timeout_s=worker_key(
                    run, "concepts.run", "worker_start_timeout_s", ConceptsConfigError
                ),
                worker_exit_timeout_s=worker_key(
                    run, "concepts.run", "worker_exit_timeout_s", ConceptsConfigError
                ),
                overlap=_bool(run, "concepts.run", "overlap"),
                parent_threads=_int(run, "concepts.run", "parent_threads", 1),
            ),
            health=HealthSettings(
                coherence_rank_fraction=_fitted_fraction(
                    health, "concepts.health", "coherence_rank_fraction", open_low=True
                ),
                min_coherence=_fitted_fraction(health, "concepts.health", "min_coherence", open_low=False),
            ),
            resume=resume,
            references=_references(_block(concepts, "concepts", name="references")),
            create_context=_context(values),
        )

    @classmethod
    def from_config(cls, config: Any) -> ConceptsSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def models(self) -> tuple[ModelSpec, ...]:
        """The models S3 loads: the text tower only (the image vectors were computed by S2)."""
        return (self.text,)

    def concepts_view(self) -> dict[str, Any]:
        """Values that change the concepts, their text vectors, prototypes and statistics (hashed into the stage
        hash). Devices, workers, blocks and budgets are not results and stay out."""
        return {
            "main": self.main.identity(),
            "text": self.text.identity(),
            "queries": list(self.queries),
            "pooling": self.pooling,
            "query_text": {
                "keyword_join": self.query_text.keyword_join,
                "description_join": self.query_text.description_join,
                "lowercase": self.query_text.lowercase,
            },
            "rules": self.rules.hash_view(),
        }

    def scores_view(self) -> dict[str, Any]:
        return {**self.concepts_view(), "top_k": self.top_k, "mad_scale": self.mad_scale}

    def references_view(self) -> dict[str, Any]:
        """What changes the `concept_references` shard (T-REFINFO B3): the image model, the reference folder keys, the
        z scale and the fitted outlier cut. No reference value enters the other views, so a reference change never
        recomputes the text, concepts, statistics, scores or health shards."""
        ref = self.rules.folder_mode.reference
        return {
            "layout": REFERENCES_LAYOUT,
            "main": self.main.identity(),
            "reference_folder": [ref.enabled, ref.name, ref.max_images, ref.order],
            "mad_scale": self.mad_scale,
            "outlier_z": self.references.outlier_z,
        }

    def reference_stats_view(self) -> dict[str, Any]:
        """`reference_stats` (T-REFINFO B4): what selects the references, plus `top_m` (the leave-one-out `ref_topm`
        distribution). `outlier_z` only changes the `far` verdict, which no B4 value reads, so it stays out."""
        view = {k: v for k, v in self.references_view().items() if k != "outlier_z"}
        return {**view, "top_m": self.references.top_m}

    def reference_scores_view(self) -> dict[str, Any]:
        """`reference_scores` (T-REFINFO B4): the text scores it recomputes (`scores_view`), the reference statistics and
        the neighbour count. The ANN engine and its index values enter the input digest instead (`engine_name`), so the
        exact engine reruns nothing when only the FAISS values change."""
        return {
            **self.scores_view(),
            "references": self.reference_stats_view(),
            "neighbors": self.references.ann.neighbors,
        }

    def health_view(self) -> dict[str, Any]:
        return {
            **self.scores_view(),
            "coherence_rank_fraction": self.health.coherence_rank_fraction,
            "min_coherence": self.health.min_coherence,
        }


def _context(values: Mapping[str, Any]) -> Any:
    from .context import ContextSettings  # the context module imports this one

    return ContextSettings.from_values(values)


def gpu_compute(concepts: Mapping[str, Any]) -> str:
    return _enum(_block(concepts, "concepts", name="run"), "concepts.run", "compute", GPU_COMPUTE)


# ---- small validators (dotted keys in every message) -------------------------------------------------------------
def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise ConceptsConfigError(f"{where}.{key} is missing")
    return block[key]


def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    node = values.get(name) if name is not None else values.get(where)
    path = f"{where}.{name}" if name is not None else where
    if not isinstance(node, Mapping):
        raise ConceptsConfigError(f"{path} must be a mapping")
    return node


def _fail(where: str, key: str, value: Any, need: str) -> ConceptsConfigError:
    shown = f"the sentinel {value.name}" if isinstance(value, Sentinel) else repr(value)
    return ConceptsConfigError(f"{where}.{key} must be {need}, got {shown}")


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise _fail(where, key, value, f"an integer >= {low}")
    return value


def _number(block: Mapping[str, Any], where: str, key: str) -> float:
    value = _get(block, where, key)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise _fail(where, key, value, "a number > 0")
    return float(value)


def _text(block: Mapping[str, Any], where: str, key: str) -> str:
    value = _get(block, where, key)
    if not isinstance(value, str) or not value:
        raise _fail(where, key, value, "a non-empty string")
    return value


def _bool(block: Mapping[str, Any], where: str, key: str) -> bool:
    value = _get(block, where, key)
    if not isinstance(value, bool):
        raise _fail(where, key, value, "true or false")
    return value


def _enum(block: Mapping[str, Any], where: str, key: str, allowed: tuple[str, ...]) -> str:
    value = _get(block, where, key)
    if not isinstance(value, str) or value not in allowed:
        raise _fail(where, key, value, f"one of {list(allowed)}")
    return value


def _outlier_z(block: Mapping[str, Any]) -> float | None:
    """`concepts.references.outlier_z`: a number > 0, or the `fit_from_reference_outliers` sentinel (None: no `far`
    verdict yet, R-004); any other sentinel is refused."""
    where, key = "concepts.references", "outlier_z"
    value = _get(block, where, key)
    if isinstance(value, Sentinel) and value.name == "fit_from_reference_outliers":
        return None
    return _number(block, where, key)


def _references(block: Mapping[str, Any]) -> ReferenceSettings:
    """`concepts.references` (T-REFINFO B3, B4); every key is required, a sentinel other than `outlier_z`'s is refused."""
    ann = _block(block, "concepts.references", name="ann")
    index = _block(ann, "concepts.references.ann", name="index")
    where = "concepts.references.ann"
    return ReferenceSettings(
        outlier_z=_outlier_z(block),
        top_m=_int(block, "concepts.references", "top_m", 1),
        ann=ReferenceAnnSettings(
            neighbors=_int(ann, where, "neighbors", 1),
            exact_below_references=_int(ann, where, "exact_below_references", 0),
            index_factory=_text(index, f"{where}.index", "factory"),
            nprobe=_int(index, f"{where}.index", "nprobe", 1),
            train_rows=_int(index, f"{where}.index", "train_rows", 1),
        ),
    )


def _fitted_fraction(block: Mapping[str, Any], where: str, key: str, *, open_low: bool) -> float | None:
    value = _get(block, where, key)
    if isinstance(value, Sentinel):
        return None  # a fitted value not known yet; `reads.py` decides whether the mode may run without it
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value > 1
        or (value <= 0 if open_low else value < 0)
    ):
        raise _fail(where, key, value, "a fraction in (0, 1]" if open_low else "a fraction in [0, 1]")
    return float(value)
