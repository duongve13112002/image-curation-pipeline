"""The answer validator of the review runner (T-013c): `agent_review.v0`, finding the JSON in the CLI output, mapping sheet
numbers to occurrences. Hypothesis property tests run under the derandomized `ci` profile (tests/review/conftest.py)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.decision.verdicts import JUDGE_COLUMNS, VERDICTS
from curation.review.agent_settings import ProviderSettings
from curation.review.answer import AnswerError, candidates, judge_rows, pick, validator_for
from curation.review.export import BATCH_SCHEMA

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "schemas" / "agent_review.v0.schema.json").read_text(
        encoding="utf-8"
    )
)
V = validator_for(SCHEMA)
P = ProviderSettings(
    name="p",
    agent="agent-p",
    annotator_aliases=(),
    command=("x",),
    stdin="none",
    answer_key=None,
    model="m",
    effort=None,
    timeout_s=1.0,
    concurrency=1,
    call_budget=1,
    retries=0,
)
WHEN = datetime(2026, 11, 12, tzinfo=UTC)

tags = st.text(min_size=1, max_size=8).filter(lambda t: t.strip() != "")
verdict_entry = st.fixed_dictionaries(
    {"sheet_index": st.integers(min_value=1, max_value=50), "verdict": st.sampled_from(VERDICTS)},
    optional={"reason": st.one_of(st.none(), st.text(max_size=20))},
).flatmap(
    lambda e: st.lists(tags, max_size=3).map(lambda t: {**e, "tags": t if e["verdict"] == "keep" else []})
)
answers = st.fixed_dictionaries(
    {"batch_id": st.just("1"), "verdicts": st.lists(verdict_entry, min_size=1, max_size=6)}
)
prefix_text = st.text(alphabet=st.characters(blacklist_characters="{", codec="utf-8"), max_size=40)


@given(answer=answers, before=prefix_text, after=st.text(max_size=40))
def test_property_a_valid_answer_is_found_inside_any_text_around_it(
    answer: dict[str, Any], before: str, after: str
) -> None:
    out = f"{before}{json.dumps(answer)}{after}".encode()
    assert pick(out, None, V) == answer


@given(answer=answers, noise=st.text(max_size=20))
def test_property_an_envelope_key_holds_the_answer_as_text_or_as_an_object(
    answer: dict[str, Any], noise: str
) -> None:
    as_text = json.dumps({"result": json.dumps(answer), "noise": noise}).encode()
    as_object = json.dumps({"result": answer, "noise": noise}).encode()
    assert pick(as_text, "result", V) == answer and pick(as_object, "result", V) == answer


@given(blob=st.binary(max_size=200))
def test_property_any_bytes_give_an_answer_or_an_answer_error_and_nothing_else(blob: bytes) -> None:
    try:
        pick(blob, None, V)
    except AnswerError as exc:
        assert exc.code in {"not_text", "no_json", "schema_invalid"}
    try:
        pick(blob, "result", V)
    except AnswerError:
        pass


@given(entry=verdict_entry.filter(lambda e: e["verdict"] != "keep"), extra=tags)
def test_property_only_a_keep_verdict_may_carry_tags(entry: dict[str, Any], extra: str) -> None:
    bad = {"batch_id": "1", "verdicts": [{**entry, "tags": [extra]}]}
    with pytest.raises(AnswerError) as exc:
        pick(json.dumps(bad).encode(), None, V)
    assert exc.value.code == "schema_invalid"


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"batch_id": "1"},
        {"batch_id": "1", "verdicts": []},
        {"batch_id": "1", "verdicts": [{"sheet_index": 0, "verdict": "keep", "tags": ["x"]}]},
        {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "maybe", "tags": []}]},
        {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "keep"}]},
        {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "keep", "tags": [""]}]},
        {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "keep", "tags": ["x"], "agent": "me"}]},
        {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "keep", "tags": ["x"]}], "extra": 1},
    ],
)
def test_a_shape_the_schema_refuses_is_a_schema_error(bad: dict[str, Any]) -> None:
    with pytest.raises(AnswerError) as exc:
        pick(json.dumps(bad).encode(), None, V)
    assert exc.value.code == "schema_invalid"


def test_a_cli_that_names_its_own_identity_cannot_change_who_signed() -> None:
    """`agent` is not a field of the answer (the schema refuses it, above); the runner writes it from the profile."""
    assert "agent" not in SCHEMA["properties"]["verdicts"]["items"]["properties"]


def test_output_that_is_not_text_or_has_no_json_is_named() -> None:
    with pytest.raises(AnswerError) as not_text:
        candidates(b"\xff\xfe", None)
    assert not_text.value.code == "not_text"
    with pytest.raises(AnswerError) as none:
        pick(b"I cannot judge these images.", None, V)
    assert none.value.code == "no_json"
    with pytest.raises(AnswerError) as no_key:
        pick(b'{"other": 1}', "result", V)
    assert no_key.value.code == "no_json"


def test_a_hostile_nesting_is_not_a_crash() -> None:
    deep = b"[" * 100000 + b"]" * 100000
    with pytest.raises(AnswerError):
        pick(b"{" + deep, None, V)
    with pytest.raises(AnswerError):
        pick(b'{"a":' * 5000, None, V)


def batch_table(numbers: list[int]) -> pa.Table:
    rows: list[dict[str, Any]] = [
        {
            "batch_id": "1",
            "sheet_index": n,
            "occurrence_id": {"source_id": "s", "relative_path": f"p{n}.jpg"},
            "content_id": f"c{n}",
            "cluster_id": None,
            "thumb_shard": None,
            "thumb_offset": None,
            "queue_reason": "uncertain",
            "reasons": [],
            "flags": [],
            "concepts": [],
            "exclude_agents": [],
            "cross_family_check": False,
            "sheet_file": "review/r/batch-1.png",
            "inputs_digest": "d",
        }
        for n in numbers
    ]
    return pa.Table.from_pylist(rows, schema=BATCH_SCHEMA)


def entry(n: int, **over: Any) -> dict[str, Any]:
    return {"sheet_index": n, "verdict": "keep", "tags": [], "reason": "r", **over}


def test_sheet_numbers_become_the_occurrences_of_the_batch_and_identity_comes_from_the_profile() -> None:
    batch = batch_table([1, 2, 3])
    answer = {
        "batch_id": "1",
        "verdicts": [entry(3, verdict="reject"), entry(1), entry(2, verdict="unsure", reason=None)],
    }
    rows = judge_rows(answer, batch, P, prompt_id="pid", reviewed_at=WHEN)
    assert [r["occurrence_id"]["relative_path"] for r in rows] == ["p1.jpg", "p2.jpg", "p3.jpg"]
    assert [r["verdict"] for r in rows] == ["keep", "unsure", "reject"]
    for r in rows:
        assert tuple(r) == JUDGE_COLUMNS
        assert (r["source"], r["agent"], r["model"], r["effort"], r["prompt_id"], r["batch_id"]) == (
            "agent",
            "agent-p",
            "m",
            None,
            "pid",
            "1",
        )
        assert r["reviewed_at"] == WHEN.isoformat()


@pytest.mark.parametrize(
    ("answer", "needle"),
    [
        ({"batch_id": "2", "verdicts": [entry(1)]}, "batch_id"),
        ({"batch_id": "1", "verdicts": [entry(1), entry(1)]}, "twice"),
        ({"batch_id": "1", "verdicts": [entry(1)]}, "missing [2]"),
        ({"batch_id": "1", "verdicts": [entry(1), entry(2), entry(9)]}, "not in the batch [9]"),
    ],
)
def test_an_answer_must_cover_exactly_the_numbers_of_its_batch(answer: dict[str, Any], needle: str) -> None:
    with pytest.raises(AnswerError, match=re.escape(needle)) as exc:
        judge_rows(answer, batch_table([1, 2]), P, prompt_id="pid", reviewed_at=WHEN)
    assert exc.value.code == "answer_mismatch"
