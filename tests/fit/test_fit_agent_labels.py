"""T-022c: the soft fits join the agent labels of the silver disagreements only when asked, only for fields the teacher's two orders
disagreed on, and never over a teacher label (R-007, decision 177). Pure join tests on plain rows plus the evidence line."""

from __future__ import annotations

from typing import Any

import pytest

from curation.fit.errors import FitInputError
from curation.fit.soft_inputs import join_soft_data, silver_info
from curation.ground_truth.silver import SilverTables
from curation.ground_truth.silver_agent_labels import AgentLabels

SILVER = {
    "run_id": "s1",
    "teacher": {"annotator": "t", "model_id": "model-a", "model_revision": "r"},
    "prompt_id": "teacher_label_v0",
    "prompt_hash": "ph",
    "schema_id": "teacher_label.v0",
    "labels": 1,
    "review_items": 1,
    "gold_check": ["line"],
}


def srow(path: str, field: str, value: str, split: str = "dev") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "split": split, "field": field, "value": value}


def frow(path: str, content: str | None, status: str = "ok") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "content_id": content, "status": status}


def review(path: str, field: str, split: str = "dev") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "split": split, "field": field}


def agent(path: str, field: str, value: str, split: str = "dev") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "split": split, "field": field, "value": value}


FILES = [frow("a", "ca"), frow("b", "cb")]


def test_an_agent_label_gives_a_value_to_a_disputed_field_only_when_it_is_passed() -> None:
    disputed = [review("a", "blur")]
    without = join_soft_data([srow("b", "blur", "none")], disputed, FILES, {}, {})
    assert {i.content_id: dict(i.labels) for i in without.images} == {"ca": {}, "cb": {"blur": "none"}}
    assert without.counts["agent_labels"] == 0
    got = join_soft_data([srow("b", "blur", "none")], disputed, FILES, {}, {}, [agent("a", "blur", "severe")])
    assert {i.content_id: dict(i.labels) for i in got.images} == {
        "ca": {"blur": "severe"},
        "cb": {"blur": "none"},
    }
    assert got.counts["agent_labels"] == 1


def test_an_agent_label_of_a_field_that_was_not_disputed_is_refused() -> None:
    with pytest.raises(FitInputError, match="is not a disagreement of the silver run"):
        join_soft_data(
            [srow("a", "watermark", "none")],
            [review("a", "blur")],
            FILES,
            {},
            {},
            [agent("a", "watermark", "slight")],
        )
    with pytest.raises(FitInputError, match="is not a disagreement of the silver run"):
        join_soft_data([], [review("a", "blur")], FILES, {}, {}, [agent("b", "blur", "none")])


def test_an_agent_label_never_replaces_a_teacher_label() -> None:
    with pytest.raises(FitInputError, match="has a teacher label and an agent label"):
        join_soft_data(
            [srow("a", "blur", "none")], [review("a", "blur")], FILES, {}, {}, [agent("a", "blur", "severe")]
        )


def test_the_agent_value_carries_into_the_split_of_its_image() -> None:
    got = join_soft_data(
        [], [review("b", "blur", "test")], FILES, {}, {}, [agent("b", "blur", "mild", "test")]
    )
    assert [(i.split, dict(i.labels)) for i in got.images] == [("test", {"blur": "mild"})]


def test_the_info_names_the_judges_and_the_import_only_when_agent_labels_are_joined() -> None:
    tables = SilverTables("s1", [], [], {**SILVER, "parts": SILVER["gold_check"], "candidates": 3})
    data = join_soft_data([], [], [], {}, {})
    assert "agent_labels" not in silver_info(tables, data)
    record = {
        "judges": [{"agent": "A", "model": "m", "effort": "low", "prompt_id": "p", "prompt_hash": "h"}],
        "excluded": {"unsure": 2},
        "not_exported": 0,
        "input_digest": "sha256:x",
    }
    info = silver_info(tables, data, AgentLabels("s1", [agent("a", "blur", "none")], [], record))
    assert info["agent_labels"] == {
        "judges": record["judges"],
        "labels": 1,
        "excluded": {"unsure": 2},
        "not_exported": 0,
        "input_digest": "sha256:x",
    }
