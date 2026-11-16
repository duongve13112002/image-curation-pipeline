"""Concept verdicts affect construction negatives in every scenario replay."""

import dataclasses
import hashlib
import json

import pytest
from test_fit_cal_fits import concept_rows, score_row

from curation.fit.pairs import ImageTruth, concept_key_of, router_pairs


@pytest.mark.parametrize("split", ["dev", "test"])
@pytest.mark.parametrize("verdict", [True, False, None])
def test_concept_verdict_applies_to_replays_only_for_negatives(split, verdict):
    truth = {"c1": ImageTruth(split, "dogs", frozenset({"dog"}), frozenset())}
    own = concept_key_of(["dog"], None, 0)
    candidate = concept_key_of(["cat"], None, 0)
    for scenario in ("first", "second"):
        rows, counts = router_pairs(
            scenario,
            truth,
            concept_rows(),
            [score_row("c1")],
            [],
            features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
            keyword_features=["rank_fraction", "z", "is_own"],
            top_k=2,
            n_keyword_texts=8,
            concept_verdicts={("c1", own): None, ("c1", candidate): verdict},
        )
        assert [(row.role, row.label) for row in rows] == (
            [("own", True)] if verdict is None else [("own", True), ("candidate", verdict)]
        )
        if verdict is None:
            assert counts["concept_verdict_excluded"] == 1


def test_default_router_pairs_bytes_match_prechange_pin():
    truth = {"c": ImageTruth("dev", "a", frozenset({"a"}), frozenset())}
    concepts = [
        {"concept_ordinal": 0, "folder": "a", "keywords": ["a"]},
        {"concept_ordinal": 1, "folder": "b", "keywords": ["b"]},
    ]
    score = {
        "content_id": "c",
        "own_concept_ids": [0],
        "own_rank": [1],
        "own_z": [3.0],
        "own_margin": [0.2],
        "proto_cos_own": [0.8],
        "topk_concept_ids": [0, 1],
        "topk_scores": [0.9, 0.5],
        "topk_z": [3.0, 1.0],
    }
    rows, counts = router_pairs(
        "s",
        truth,
        concepts,
        [score],
        [],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=2,
    )
    # T-LABELFIX: `label_source` is empty unless a user verdict set the label and is left out of the digest then (run.py), so the
    # pre-change bytes of a default run are the same
    encoded = json.dumps(
        [
            [{k: v for k, v in dataclasses.asdict(r).items() if k != "label_source" or v} for r in rows],
            counts,
        ],
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    assert (
        hashlib.sha256(encoded).hexdigest()
        == "b3a02396af3beb91d8a1557dbe88ec1c8c2e48ed649f0c8db0ab8a2b6d491a76"
    )


@pytest.mark.parametrize("verdict", [True, None])
def test_gold_false_own_row_is_not_relabelled(verdict):
    truth = {"c1": ImageTruth("dev", "dogs", frozenset({"other"}), frozenset())}
    key = concept_key_of(["dog"], None, 0)
    rows, counts = router_pairs(
        "s",
        truth,
        concept_rows(),
        [score_row("c1")],
        [],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
        concept_verdicts={("c1", key): verdict},
    )
    own = next(row for row in rows if row.role == "own")
    assert own.label is False
    assert "concept_verdict_excluded" not in counts and "concept_verdict_positive" not in counts
