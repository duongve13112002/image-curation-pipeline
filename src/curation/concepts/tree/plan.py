"""Identities of the concept-tree work: stage hashes, shard ids, input digests and the concept text the tree reads.

The tree reads the concepts' text, not their image counts: its input digest covers the ordinals, keywords and
descriptions (what the prompt shows) and the text vectors (the attempt of `concept_text`), so adding an image to a
folder never makes a paid labelling run again, while a changed keyword does. The stage hash covers what changes an
answer: the tree values, the role (prompt, sampling, reasoning, output), the model identity, the schema file, the
instruction text and `CODE_VERSION`; never endpoints, concurrency, retries or budgets (they decide whether a result
comes, not what it is)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata
from typing import Any

import pyarrow as pa

from curation.storage.keys import shard_id_for
from curation.vlm.scoring import load_schema
from curation.vlm.settings import BackendSettings, RoleSettings, VlmSettings

from ..errors import ConceptsConfigError
from ..plan import canonical, digest_of
from ..settings import ConceptsSettings
from .neighbors import engine_name
from .prompt import template_sha256
from .settings import SCHEMA_ID, TreeSettings, check_role

CODE_VERSION = "concept_tree.v2"  # bump when a table layout or a row rule changes: it enters every stage hash


@dataclass(frozen=True, slots=True)
class ConceptInfo:
    ordinal: int
    folder: str
    keywords: tuple[str, ...]
    description: str | None


@dataclass(frozen=True)
class TreeInputs:
    """Everything the tree needs besides storage and the client: the S3 settings (sources, models, hashes), the tree
    values and the validated role with its backend."""

    settings: ConceptsSettings
    tree: TreeSettings
    vlm: VlmSettings
    role: RoleSettings
    backend: BackendSettings
    schema_hash: str

    @classmethod
    def build(cls, settings: ConceptsSettings, tree: TreeSettings, vlm: VlmSettings) -> TreeInputs:
        role = vlm.roles.get(tree.role)
        if role is None:
            raise ConceptsConfigError(
                f"concepts.tree.role: {tree.role!r} is not among the roles the client was built for "
                f"({sorted(vlm.roles)})"
            )
        check_role(role)
        _, schema_hash = load_schema(
            vlm.project_root, SCHEMA_ID, profile_path=f"vlm.roles.{role.name}.output.schema_id"
        )
        return cls(settings, tree, vlm, role, vlm.backends[role.backend], schema_hash)


def _library_versions(names: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in names:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "absent"
    return out


def pairs_stage_hash(settings: ConceptsSettings, tree: TreeSettings, n_concepts: int) -> str:
    """The neighbour pairs depend on the text model, the pooling of the query kinds is fixed by the tree (a mean), the
    neighbour count and the engine that the concept count selects."""
    engine = engine_name(tree, n_concepts)
    libs = ["numpy"] + (["faiss-cpu"] if engine != "exact" else [])
    view = {
        "stage": "concept_pairs",
        "text": settings.text.identity(),
        "neighbors": tree.neighbors,
        "engine": engine,
        "libraries": _library_versions(libs),
        "code_version": CODE_VERSION,
    }
    return "sha256:" + hashlib.sha256(canonical(view)).hexdigest()


def relations_stage_hash(inputs: TreeInputs) -> str:
    role, backend = inputs.role, inputs.backend
    view: dict[str, Any] = {
        "stage": "concept_relations",
        "role": {
            "name": role.name,
            "prompt_id": role.prompt_id,
            "mode": role.mode,
            "max_tokens": role.max_tokens,
            "sampling": dict(role.sampling),
            "logprobs": dict(role.logprobs),
            "reasoning": dict(role.reasoning),
            "output": dict(role.output),
        },
        "backend": {
            "provider": backend.provider,
            "dialect": backend.dialect,
            "model_id": backend.model_id,
            "revision": backend.model_revision,
            "extra_body": dict(backend.extra_body),
            "thinking_off_wire": None
            if backend.thinking_off_wire is None
            else dict(backend.thinking_off_wire),
        },
        "schema_hash": inputs.schema_hash,
        "prompt": template_sha256(inputs.tree.relations),
        "relations": list(inputs.tree.relations),
        "code_version": CODE_VERSION,
    }
    return "sha256:" + hashlib.sha256(canonical(view)).hexdigest()


def backend_identity(inputs: TreeInputs) -> str:
    """Which backend answered: provider, model, revision and the sorted base URLs. It is in no stage hash (an answer
    stays valid when only the URL changes) and is stored with every call so that a rerun can tell a pair that a
    different endpoint rejected from one that this endpoint rejected."""
    b = inputs.backend
    return digest_of(
        "concept-tree-backend", b.provider, b.model_id, b.model_revision or "", *sorted(b.base_urls)
    )


def verdicts_stage_hash(inputs: TreeInputs) -> str:
    view = {
        "stage": "concept_verdicts",
        "relations": list(inputs.tree.relations),
        "code_version": CODE_VERSION,
    }
    return "sha256:" + hashlib.sha256(canonical(view)).hexdigest()


# ---- shard ids ---------------------------------------------------------------------------------------------------
def pairs_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concept-pairs")


def block_shard_id(source_id: str, lo: int, hi: int) -> str:
    return shard_id_for(source_id, "concept-relations", str(lo), str(hi))


def verdicts_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concept-verdicts")


def review_slug(source_id: str) -> str:
    """The folder of a source under `review/<run_id>/concept-tree/` (a safe name, whatever the source id is)."""
    return shard_id_for(source_id, "concept-tree-review")


# ---- digests -----------------------------------------------------------------------------------------------------
def concept_infos(concepts: pa.Table) -> list[ConceptInfo]:
    """The concepts by ordinal, text verbatim."""
    rows = zip(
        concepts["concept_ordinal"].to_pylist(),
        concepts["folder"].to_pylist(),
        concepts["keywords"].to_pylist(),
        concepts["description"].to_pylist(),
        strict=True,
    )
    infos = [ConceptInfo(int(o), f, tuple(k), d or None) for o, f, k, d in rows]
    infos.sort(key=lambda c: c.ordinal)
    return infos


def inputs_digest(infos: Sequence[ConceptInfo]) -> str:
    """What the prompts and the verdicts refer to: ordinal, keywords and description of every concept."""
    return digest_of(
        "concept-tree-inputs",
        *(
            json.dumps(
                [c.ordinal, list(c.keywords), c.description], ensure_ascii=False, separators=(",", ":")
            )
            for c in infos
        ),
    )


def pairs_digest(text_attempt: str, inputs: str) -> str:
    return digest_of("concept-pairs", text_attempt, inputs)


def block_digest(pairs_attempt: str, inputs: str, lo: int, hi: int) -> str:
    return digest_of("concept-relations", pairs_attempt, inputs, str(lo), str(hi))


def blocks_of(n_pairs: int, size: int) -> list[tuple[int, int]]:
    return [(lo, min(lo + size, n_pairs)) for lo in range(0, n_pairs, size)]
