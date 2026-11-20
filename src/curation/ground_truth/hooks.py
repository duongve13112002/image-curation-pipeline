"""Readers and the hooks experiment A10 (the teacher panel) and the pilot read.

A10 needs only: gold rows as the concept reference, `source_occurrence_id` pairs (original and copy) for label
invariance, and the `split` column. Independence (R-007, decision on circularity): a scorer or teacher is never scored
on rows whose `annotator` is its own model family; builder rows carry `annotator` `user` (gold) or `builder`
(construction), so they are independent of every model; silver rows added by later tasks name their annotator.
Nothing here runs a model.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from curation.agent_family import barred as family_barred
from curation.storage import Storage, shard_id_for

from .build import (
    DEFECT_FILE,
    FILES_FILE,
    LABELS_FILE,
    REPORT_FILE,
    SCENARIOS_FILE,
    STAGE,
    listed_key,
    read_rows,
)
from .config import GroundTruthSettings
from .errors import GroundTruthConfigError
from .plan import CONSTRUCTION_ONLY


@dataclass(frozen=True)
class LoadedScenario:
    scenario_id: str
    scenario: dict[str, Any]  # the `ground_truth_scenarios` row
    labels: list[dict[str, Any]]  # the `labels_gt` rows
    files: list[dict[str, Any]]  # the crawl file list
    report: dict[str, Any]

    @property
    def root(self) -> str | None:
        """Storage key (below `data_root`) of the finished crawl, or None (skipped or `manifests`)."""
        root = self.scenario["root"]
        return root if isinstance(root, str) else None


def load_scenario(store: Storage, scenario_id: str) -> LoadedScenario | None:
    """A finished scenario, found only through its state file; None while it is unfinished or absent."""
    state = store.read_state(STAGE, shard_id_for(scenario_id))
    if state is None:
        return None
    return LoadedScenario(
        scenario_id,
        read_rows(store, state, SCENARIOS_FILE)[0],
        read_rows(store, state, LABELS_FILE),
        read_rows(store, state, FILES_FILE),
        json.loads(store.read_listed(state, listed_key(state, REPORT_FILE))),
    )


def load_defect_rows(store: Storage, scenario_id: str) -> list[dict[str, Any]]:
    """The `labels_defect` rows of a finished `defect_positives` scenario (T-SYNTH); empty for any other scenario."""
    state = store.read_state(STAGE, shard_id_for(scenario_id))
    if state is None or all(e.key.rsplit("/", 1)[-1] != DEFECT_FILE for e in state.files):
        return []
    return read_rows(store, state, DEFECT_FILE)


def concept_reference_rows(labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gold rows of images in their own folder: the concept reference of A10 (user labels, `gold_exact`)."""
    return [
        r
        for r in labels
        if r["tier"] == "gold" and r["annotator"] == "user" and r["label_certainty"] == "gold_exact"
    ]


def invariance_pairs(labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """(original, copy) pairs of `near_dup_group`s for label invariance: the original is the row that is not
    `construction_only`; every copy pairs with it. Each pair carries the original's `split`."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in labels:
        if r["near_dup_group"] is not None:
            groups.setdefault(r["near_dup_group"], []).append(r)
    pairs: list[dict[str, Any]] = []
    for gid, rows in sorted(groups.items()):
        originals = [r for r in rows if r["label_certainty"] != CONSTRUCTION_ONLY]
        if len(originals) != 1:
            continue
        orig = originals[0]
        for copy in rows:
            if copy is not orig:
                pairs.append(
                    {
                        "near_dup_group": gid,
                        "original": orig["occurrence_id"],
                        "copy": copy["occurrence_id"],
                        "split": orig["split"],
                    }
                )
    return pairs


def without_annotators(labels: list[dict[str, Any]], annotators: Collection[str]) -> list[dict[str, Any]]:
    """Rows not written by the given annotators: a model family is never scored on its own labels."""
    return [r for r in labels if not family_barred([r["annotator"]], annotators)]


def require_min_items_for_fit(settings: GroundTruthSettings) -> int:
    """A mode that fits thresholds needs a number; the sentinel `design_required` is accepted by the build (it only
    marks classes below a number) and refused here."""
    if not isinstance(settings.min_items_per_class, int):
        raise GroundTruthConfigError(
            "ground_truth.min_items_per_class is still design_required; a fit mode needs a number"
        )
    return settings.min_items_per_class


def require_copies_for_pilot(settings: GroundTruthSettings) -> None:
    """The pipeline reads files, so a pilot needs real copies (decision 86); `manifests` is refused."""
    if settings.materialise != "copies":
        raise GroundTruthConfigError("ground_truth.output.materialise must be 'copies' for a pilot run")
