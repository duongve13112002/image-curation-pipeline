"""F-077 / R-007: missing content identity must not establish current review evidence."""

import json
from typing import Any

import pytest

from curation.ground_truth.review_truth import (
    AGREE,
    ANNOTATOR,
    FORMAT_VERSION,
    POPULATIONS,
    TIER,
    ReviewTruthError,
    ReviewTruthSettings,
    TruthInputs,
    build_rows,
    check_rows,
    evaluation_rows,
)
from curation.review.receipts import by_slot, vouched


def test_absent_content_hash_is_not_current() -> None:
    row = {
        "source_id": "s",
        "relative_path": "broken.jpg",
        "content_id": None,
        "n_unnamed": 0,
        "agent_families": ["other"],
    }
    assert evaluation_rows([row], "scorer", {("s", "broken.jpg"): None}) == []


def test_empty_and_null_identities_are_rejected_across_truth_builders_and_receipts() -> None:
    empty = {
        "source_id": "s",
        "relative_path": "broken.jpg",
        "content_id": "",
        "n_unnamed": 0,
        "agent_families": ["other"],
    }
    assert evaluation_rows([empty], "scorer", {("s", "broken.jpg"): ""}) == []

    bad_table_row = {
        "version": FORMAT_VERSION,
        "review_kind": "review",
        "source_id": "s",
        "relative_path": "broken.jpg",
        "content_id": None,
        "label": "reject",
        "tags": [],
        "tier": TIER,
        "annotator": ANNOTATOR,
        "agreement": AGREE,
        "agent_families": ["other"],
        "n_agents": 1,
        "n_agree": 1,
        "n_unnamed": 0,
        "agent_verdicts": json.dumps([]),
        "run_id": "r1",
        "batch_id": "b1",
        "user_reviewed_at": "2026-11-20T10:00:00+00:00",
        "population": POPULATIONS["review"],
    }
    with pytest.raises(ReviewTruthError, match="absent or empty content_id"):
        check_rows([bad_table_row], "test")

    user_row: dict[str, Any] = {
        "occurrence_id": {"source_id": "s", "relative_path": "broken.jpg"},
        "batch_id": "b1",
        "verdict": "reject",
        "tags": [],
        "source": "user",
        "agent": None,
        "model": None,
        "effort": None,
        "prompt_id": None,
        "reason": None,
        "reviewed_at": "2026-11-20T10:00:00+00:00",
        "run_id": "r1",
        "content_id": None,
        "inputs_digest": "sha256:in",
        "stage_hash": "sha256:st",
    }
    agent_row = {**user_row, "source": "agent", "agent": "codex", "model": "m1", "prompt_id": "p1"}
    receipt = {**user_row, "review_kind": "review"}
    assert not vouched(user_row, by_slot([receipt]), "review")
    rows, skips = build_rows(
        TruthInputs([agent_row, user_row], [], [receipt], {("s", "broken.jpg"): None}),
        ReviewTruthSettings(1),
    )
    assert rows == [] and skips.stale_content == 1
