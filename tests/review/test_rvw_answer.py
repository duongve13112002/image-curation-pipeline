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
from curation.review.agent_settings import Envelope, ProviderSettings
from curation.review.answer import AnswerError, check_envelope, judge_rows, validator_for
from curation.review.answer import extract as _extract
from curation.review.answer import pick as _pick
from curation.review.export import BATCH_SCHEMA


def pick(out: bytes, key: str | None, validator: Any, envelope: Envelope | None = None) -> dict[str, Any]:
    """TEST HELPER: `answer.pick` with no envelope check unless a test passes one (the production signature has no default)."""
    return _pick(out, key, validator, envelope)


def extract(out: bytes, key: str | None, envelope: Envelope | None = None) -> dict[str, Any]:
    """TEST HELPER: see `pick`."""
    return _extract(out, key, envelope)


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
    envelope=None,
    stderr_fail_text=None,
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
prose = st.text(
    alphabet=st.characters(blacklist_characters="{}[]", codec="utf-8"), max_size=40
)  # no JSON structure
before_text = after_text = prose
CODES = {
    "not_text",
    "no_json",
    "malformed_json",
    "ambiguous_answer",
    "duplicate_key",
    "schema_invalid",
}


@given(answer=answers, before=before_text, after=after_text)
def test_property_a_valid_answer_is_found_inside_prose_without_structure_around_it(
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
    for key in (None, "result"):
        try:
            pick(blob, key, V)
        except AnswerError as exc:
            assert exc.code in CODES


@given(first=answers, second=answers, between=before_text)
def test_property_two_answers_are_never_one_answer(
    first: dict[str, Any], second: dict[str, Any], between: str
) -> None:
    """Review round 1, F2: the first of two (conflicting) answers used to win."""
    out = f"{json.dumps(first)}{between}{json.dumps(second)}".encode()
    with pytest.raises(AnswerError) as exc:
        pick(out, None, V)
    assert exc.value.code == "ambiguous_answer"


@given(answer=answers, data=st.data())
def test_property_a_truncated_answer_is_never_an_answer(answer: dict[str, Any], data: st.DataObject) -> None:
    """Review round 1, F2: an answer cut short, or an envelope left open, used to be salvaged from the inside."""
    for text, key in ((json.dumps(answer), None), (json.dumps({"result": answer}), "result")):
        cut = data.draw(st.integers(min_value=0, max_value=len(text) - 1))
        with pytest.raises(AnswerError):
            pick(text[:cut].encode(), key, V)
    open_envelope = ('{"result": ' + json.dumps(answer)).encode()  # the outer object is never closed
    with pytest.raises(AnswerError):
        pick(open_envelope, "result", V)
    with pytest.raises(AnswerError):
        pick(open_envelope, None, V)


@given(answer=answers, key=st.sampled_from(["batch_id", "verdicts"]), other=st.text(max_size=5))
def test_property_a_key_given_twice_is_refused_whichever_value_comes_last(
    answer: dict[str, Any], key: str, other: str
) -> None:
    """Review round 1, F2: `json.loads` keeps the last of two members with one name."""
    body = json.dumps(answer)
    twice = "{" + f"{json.dumps(key)}: {json.dumps(other)}, " + body[1:]
    for text in (twice, body[:-1] + f", {json.dumps(key)}: {json.dumps(other)}" + "}"):
        with pytest.raises(AnswerError) as exc:
            pick(text.encode(), None, V)
        assert exc.value.code == "duplicate_key"


def test_a_duplicate_key_inside_a_verdict_is_refused() -> None:
    text = '{"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "unsure", "verdict": "reject", "tags": []}]}'
    with pytest.raises(AnswerError) as exc:
        pick(text.encode(), None, V)
    assert exc.value.code == "duplicate_key"


@pytest.mark.parametrize(
    "text",
    ["[" + '{"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "reject", "tags": []}]}' + "]"],
)
def test_an_answer_inside_an_array_is_not_taken_from_it(text: str) -> None:
    with pytest.raises(AnswerError) as exc:
        pick(text.encode(), None, V)
    assert exc.value.code == "ambiguous_answer"


ONE = '{"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "reject", "tags": []}]}'


@given(
    answer=answers,
    lead=prose,
    tail=st.sampled_from(["{", '{"batch_id": "1", "verdicts": [', "}", "]", "[", "[{"]),
)
def test_property_an_unfinished_structure_or_stray_closer_after_an_answer_is_never_an_answer(
    answer: dict[str, Any], lead: str, tail: str
) -> None:
    """Review round 2, F2: the span used to end at the LAST `}`, so what stood after it (an opener, a half answer) was cut off
    and the complete first object became a final verdict."""
    out = f"{lead}{json.dumps(answer)}\n{tail}".encode()
    with pytest.raises(AnswerError) as exc:
        pick(out, None, V)
    assert exc.value.code == "ambiguous_answer"


@given(answer=answers, lead=prose)
def test_property_prose_followed_by_an_array_wrapper_is_never_an_answer(
    answer: dict[str, Any], lead: str
) -> None:
    """Review round 2, F2: the leading-`[` check looked only at the first character of the whole output."""
    for out in (f"{lead}\n[{json.dumps(answer)}]", f"{lead}[note]\n{json.dumps(answer)}"):
        with pytest.raises(AnswerError) as exc:
            pick(out.encode(), None, V)
        assert exc.value.code == "ambiguous_answer"


@given(answer=answers, lead=prose, tail=prose)
def test_property_an_accepted_output_holds_no_structure_outside_the_answer(
    answer: dict[str, Any], lead: str, tail: str
) -> None:
    out = f"{lead}{json.dumps(answer)}{tail}"
    assert pick(out.encode(), None, V) == answer
    assert not any(ch in "{}[]" for ch in lead + tail)


def test_an_envelope_whose_text_is_not_one_complete_answer_is_refused_as_its_text_is() -> None:
    inner = ONE + "\n{"
    with pytest.raises(AnswerError) as exc:
        pick(json.dumps({"result": inner}).encode(), "result", V)
    assert exc.value.code == "ambiguous_answer"


def test_prose_around_one_complete_answer_is_still_accepted() -> None:
    answer = {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "unsure", "tags": []}]}
    text = f"Here is the verdict you asked for:\n```json\n{json.dumps(answer, indent=1)}\n```\nGood luck."
    assert pick(text.encode(), None, V) == answer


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
        extract(b"\xff\xfe", None)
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


# ---- T-REVRUN: the envelope of the CLI is read before its answer -------------------------------------------------------------
ENV = Envelope(
    status_key="status",
    ok_values=("SUCCESS", "PARTIAL_OK"),
    denied_key="denied_actions",
    denied_absent="ignore",
)
ENV_STRICT = Envelope(
    status_key="status",
    ok_values=("SUCCESS",),
    denied_key="denied_actions",
    denied_absent="fail",
)
GOOD = {"batch_id": "1", "verdicts": [{"sheet_index": 1, "verdict": "keep", "tags": []}]}


def enveloped(**fields: Any) -> bytes:
    return json.dumps(
        {"response": json.dumps(GOOD), "status": "SUCCESS", "denied_actions": [], **fields}
    ).encode()


def code_of(out: bytes, envelope: Envelope | None = ENV) -> str:
    with pytest.raises(AnswerError) as exc:
        pick(out, "response", V, envelope)
    return exc.value.code


def test_an_envelope_with_success_and_nothing_denied_gives_the_answer() -> None:
    assert pick(enveloped(), "response", V, ENV) == GOOD
    assert pick(enveloped(status="PARTIAL_OK"), "response", V, ENV) == GOOD  # every listed value is taken
    only_status = Envelope("status", ("SUCCESS",), None, None)
    assert (
        pick(enveloped(denied_actions=["read sheet"]), "response", V, only_status) == GOOD
    )  # no denied key set
    no_denied_listed = json.dumps({"response": json.dumps(GOOD), "status": "SUCCESS"}).encode()
    assert pick(no_denied_listed, "response", V, ENV) == GOOD  # an absent denied key lists no refusal
    assert pick(enveloped(denied_actions=None), "response", V, ENV) == GOOD


def test_a_missing_denied_key_is_the_providers_explicit_choice() -> None:
    """T-P3B: `ignore` reads it as nothing denied; `fail` fails the attempt; a present empty or filled key is unchanged."""
    missing = json.dumps({"response": json.dumps(GOOD), "status": "SUCCESS"}).encode()
    assert pick(missing, "response", V, ENV) == GOOD
    assert code_of(missing, ENV_STRICT) == "envelope_denied"
    assert (
        pick(enveloped(), "response", V, ENV_STRICT) == GOOD
    )  # a listed empty list is still "nothing denied"
    assert pick(enveloped(denied_actions=None), "response", V, ENV_STRICT) == GOOD
    assert code_of(enveloped(denied_actions=["read sheet"]), ENV_STRICT) == "envelope_denied"


def test_an_envelope_status_that_is_absent_or_not_listed_fails_before_the_answer_is_read() -> None:
    assert code_of(enveloped(status="ERROR")) == "envelope_status"
    assert code_of(enveloped(status="success")) == "envelope_status"  # compared as written, never case-folded
    assert code_of(enveloped(status=True)) == "envelope_status"
    assert code_of(enveloped(status=None)) == "envelope_status"
    gone = json.loads(enveloped())
    del gone["status"]
    assert code_of(json.dumps(gone).encode()) == "envelope_status"
    garbled = json.dumps({"response": "no json here", "status": "ERROR"}).encode()
    assert code_of(garbled) == "envelope_status"  # the envelope outranks a broken answer


@pytest.mark.parametrize("denied", [["read sheet.jpg"], [""], {"a": 1}, "denied", 1, True, [None]])
def test_a_refused_tool_call_fails_even_with_a_valid_answer(denied: Any) -> None:
    assert code_of(enveloped(denied_actions=denied)) == "envelope_denied"


def test_no_envelope_setting_reads_the_answer_without_the_check() -> None:
    assert pick(enveloped(status="ERROR", denied_actions=["x"]), "response", V, None) == GOOD
    assert pick(json.dumps(GOOD).encode(), None, V, None) == GOOD  # no answer key: stdout is the answer


@given(status=st.text(max_size=12), denied=st.lists(st.text(min_size=1, max_size=5), min_size=1, max_size=3))
def test_property_only_a_listed_status_with_nothing_denied_is_ever_read(
    status: str, denied: list[str]
) -> None:
    ok = status in ENV.ok_values
    assert (code_of(enveloped(status=status, denied_actions=denied)) == "envelope_denied") is ok
    if not ok:
        assert code_of(enveloped(status=status)) == "envelope_status"
        assert code_of(enveloped(status=status, denied_actions=[])) == "envelope_status"


def test_check_envelope_is_the_one_place_that_decides() -> None:
    check_envelope({"status": "SUCCESS"}, ENV)  # does not raise
    with pytest.raises(AnswerError):
        check_envelope({}, ENV)
