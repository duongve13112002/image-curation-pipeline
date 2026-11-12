"""Helpers of the concept-tree tests (`test_s3t_*`). TEST-ONLY code, never imported by the package.

The tree runs on the tiny multi-language folder tree of `c_helpers` (decoded by the real S0/S1 pass, embedded by the S2
LABELLED DOUBLES, concept text from the text-tower double) and talks to the loopback HTTP double of `tests/vlm`: a
labelled fake OpenAI-compatible server that answers from a table, never live evidence of a model. Every value here is a
test value; no test relies on a default, and nothing leaves the loopback address."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from c_helpers import Project, ThreadLauncher, factory_for, idle_probe
from curation.concepts import ConceptsSettings, run_concepts
from curation.concepts.tree import TreeInputs, TreeSettings, locate
from curation.concepts.tree.plan import ConceptInfo
from curation.vlm import VlmClient
from doubles import Double, Received, Reply, openai_reply
from gp_doubles import FaultPlan
from vlm_helpers import make_settings, new_root

RELATIONS = ["same", "parent", "child", "sibling", "related", "unrelated"]
TREE: dict[str, Any] = {
    "neighbors": 3,
    "relations": list(RELATIONS),
    "role": "relation_labeler",
    "agent_review": True,
    "search": {
        "method": "faiss",
        "exact_below_concepts": 1000,
        "block_rows": 3,
        "index": {"factory": "IVF2,Flat", "nprobe": 2, "train_rows": 100},
    },
    "pair_block": 5,
    "review_batch_pairs": 4,
    "rejected_reasks": 0,  # the tests that re-ask a rejected pair set it
}


def tree_values(**overrides: Any) -> dict[str, Any]:
    """`concepts.tree` as the loader hands it over; `overrides` are dotted paths below `tree`."""
    tree = copy.deepcopy(TREE)
    for dotted, value in overrides.items():
        cur: Any = tree
        parts = dotted.split(".")
        for part in parts[:-1]:
            cur = cur[part]
        cur[parts[-1]] = value
    return {"concepts": {"tree": tree}}


def tree_settings(**overrides: Any) -> TreeSettings:
    return TreeSettings.from_values(tree_values(**overrides))


def run_s3(p: Project, **overrides: Any) -> None:
    """S3 with thread workers on the CPU doubles (the tree reads its text and concepts shards)."""
    run_concepts(
        p.store,
        p.settings(**overrides),
        run_id="run-s3",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir)), None, None),
        backend_name="numpy",
        launcher=ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def shown(info: ConceptInfo) -> str:
    """How the prompt shows a concept's keywords (prompts/README.md)."""
    return " | ".join(info.keywords)


_A = re.compile(r'Concept A: "(.*?)"\.')
_B = re.compile(r'Concept B: "(.*?)"\.')


def prompt_of(rec: Received) -> str:
    body = rec.json
    parts = body["messages"][0]["content"]
    return "".join(p["text"] for p in parts if p.get("type") == "text")


def pair_of(rec: Received) -> tuple[str, str]:
    text = prompt_of(rec)
    a, b = _A.search(text), _B.search(text)
    assert a and b, text
    return a.group(1), b.group(1)


def answer(relation: str) -> Reply:
    return Reply(200, openai_reply(None, content=json.dumps({"relation": relation})))


def labeler(
    table: Mapping[tuple[str, str], str] | None = None, default: str = "unrelated", delay_s: float = 0.0
) -> Callable[[Received], Reply]:
    """A handler that answers from `table[(A shown, B shown)]`, else `default`."""
    table = dict(table or {})

    def handle(rec: Received) -> Reply:
        relation = table.get(pair_of(rec), default)
        reply = answer(relation)
        reply.delay_s = delay_s
        return reply

    return handle


@dataclass
class Rig:
    """One project, one double and the settings the tree is built from."""

    p: Project
    double: Double
    vlm_root: Path
    s3_overrides: dict[str, Any] = field(default_factory=dict)

    def inputs(
        self,
        *,
        budget: int | None = None,
        vlm_tweak: Callable[[dict[str, Any]], None] | None = None,
        **tree_overrides: Any,
    ) -> TreeInputs:
        settings: ConceptsSettings = self.p.settings(**self.s3_overrides)
        budgets = {"main": budget} if budget is not None else None
        vlm = make_settings(
            self.vlm_root,
            roles=("relation_labeler",),
            urls={"main": self.double.url},
            budgets=budgets,
            tweak=vlm_tweak,
        )
        return TreeInputs.build(settings, tree_settings(**tree_overrides), vlm)

    def client(self, inputs: TreeInputs) -> VlmClient:
        return VlmClient(inputs.vlm, self.p.store, sleep=lambda s: None)

    def infos(self, inputs: TreeInputs) -> list[ConceptInfo]:
        return list(locate(self.p.store, inputs, inputs.settings.sources[0]).infos)


def make_rig(p: Project, double: Double, base: Path, **s3_overrides: Any) -> Rig:
    return Rig(p, double, new_root(base), dict(s3_overrides))
