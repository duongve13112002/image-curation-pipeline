"""Validated settings of the concept tree (`concepts.tree.*`). Every operational value comes from the profile; a
missing, mistyped, sentinel or out-of-range value is refused with its dotted key (AGENTS.md section 5).

The tree values are read by `run_concept_tree` only, never by `ConceptsSettings`: a profile whose tree values are
still `design_required` can run the S3 scoring. The role the tree calls is validated by the S7 client's own settings
(`curation.vlm.VlmSettings`); what the tree itself needs of that role is checked by `check_role`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.enums import DEDUP_INDEX_METHODS, RELATIONS
from curation.vlm.settings import RoleSettings

from ..errors import ConceptsConfigError
from ..settings import _block, _bool, _enum, _get, _int, _text

# artifact-bound: the prompt and the response schema the tree implements (prompts/README.md, contracts/schemas/)
PROMPT_ID = "concept_relation_v0"
SCHEMA_ID = "concept_relation.v0"
# protocol-bound: the request form of the prompt. A first-token role would give a probability but needs letters and
# no constrained output (contracts/vlm-request.md rule 6); this tree labels with a schema-validated JSON answer.
ROLE_MODE = "generate"
ROLE_OUTPUT_FORMAT = "json_schema"


@dataclass(frozen=True, slots=True)
class SearchSettings:
    method: str  # the approximate engine
    exact_below_concepts: int
    block_rows: int
    index_factory: str
    nprobe: int
    train_rows: int


@dataclass(frozen=True, slots=True)
class TreeSettings:
    neighbors: int
    relations: tuple[str, ...]  # the allowed answers, in the profile's order
    role: str
    agent_review: bool
    search: SearchSettings
    pair_block: int
    review_batch_pairs: int
    rejected_reasks: int  # times a `provider_rejected` pair is asked again on reruns (0 = never)

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> TreeSettings:
        concepts = _block(values, "concepts")
        tree = _block(concepts, "concepts", name="tree")
        search = _block(tree, "concepts.tree", name="search")
        index = _block(search, "concepts.tree.search", name="index")
        relations = _get(tree, "concepts.tree", "relations")
        if (
            not isinstance(relations, list | tuple)
            or not relations
            or len(set(relations)) != len(relations)
            or any(r not in RELATIONS for r in relations)
        ):
            raise ConceptsConfigError(
                f"concepts.tree.relations must be a non-empty list of distinct values of {list(RELATIONS)}, "
                f"got {relations!r}"
            )
        if "parent" not in relations or "child" not in relations:
            raise ConceptsConfigError(
                "concepts.tree.relations must hold both parent and child: a pair is labelled once from the lower "
                "ordinal and the other direction is its inverse"
            )
        return cls(
            neighbors=_int(tree, "concepts.tree", "neighbors", 1),
            relations=tuple(relations),
            role=_text(tree, "concepts.tree", "role"),
            agent_review=_bool(tree, "concepts.tree", "agent_review"),
            search=SearchSettings(
                method=_enum(search, "concepts.tree.search", "method", DEDUP_INDEX_METHODS),
                exact_below_concepts=_int(search, "concepts.tree.search", "exact_below_concepts", 0),
                block_rows=_int(search, "concepts.tree.search", "block_rows", 1),
                index_factory=_text(index, "concepts.tree.search.index", "factory"),
                nprobe=_int(index, "concepts.tree.search.index", "nprobe", 1),
                train_rows=_int(index, "concepts.tree.search.index", "train_rows", 1),
            ),
            pair_block=_int(tree, "concepts.tree", "pair_block", 1),
            review_batch_pairs=_int(tree, "concepts.tree", "review_batch_pairs", 1),
            rejected_reasks=_int(tree, "concepts.tree", "rejected_reasks", 0),
        )

    @classmethod
    def from_config(cls, config: Any) -> TreeSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def approximate(self, n_concepts: int) -> bool:
        """True when a source of this many concepts is searched with the approximate index (never all pairs)."""
        return n_concepts >= self.search.exact_below_concepts


def check_role(role: RoleSettings) -> None:
    """What the tree needs of its role: the prompt and schema it implements, text only, a validated JSON answer.
    These are bindings to artifacts of this repository, not deployment choices."""
    where = f"vlm.roles.{role.name}"
    problems: list[str] = []
    if role.prompt_id != PROMPT_ID:
        problems.append(f"prompt_id is {role.prompt_id!r}, the tree implements {PROMPT_ID!r}")
    if role.mode != ROLE_MODE:
        problems.append(
            f"mode is {role.mode!r}, the tree needs {ROLE_MODE!r} (the answer is a schema-validated JSON object)"
        )
    if role.image is not None:
        problems.append("image must be null: the tree sends text only")
    if role.output.get("format") != ROLE_OUTPUT_FORMAT:
        problems.append(
            f"output.format is {role.output.get('format')!r}, the tree needs {ROLE_OUTPUT_FORMAT!r}"
        )
    if role.output.get("schema_id") != SCHEMA_ID:
        problems.append(f"output.schema_id is {role.output.get('schema_id')!r}, the tree needs {SCHEMA_ID!r}")
    if role.output.get("validate_response") is not True:
        problems.append(
            "output.validate_response must be true (an invalid answer is recorded, never guessed)"
        )
    if problems:
        raise ConceptsConfigError(f"{where}: " + "; ".join(problems))
