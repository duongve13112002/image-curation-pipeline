"""Reading an answer: letter probabilities from first-token logprobs, and the structured answer (never repaired)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.vlm import VlmConfigError
from curation.vlm.scoring import (
    SchemaInvalid,
    load_schema,
    score_letters,
    structured_answer,
    valid_logprob,
)

REPO = Path(__file__).resolve().parents[2]
LETTERS = ("A", "B", "C", "D")


def lp(p: float) -> float:
    return math.log(p)


def test_vlm_scoring_letters_normalise_and_outside_mass() -> None:
    entries = [("C", lp(0.6)), ("A", lp(0.1)), ("B", lp(0.1)), ("D", lp(0.1)), ("The", lp(0.05))]
    s = score_letters("C", entries, LETTERS)
    assert s is not None and s.incomplete_letters == () and s.missing_upper_bound is None
    assert (
        s.p is not None and s.p["C"] == pytest.approx(0.6 / 0.9) and sum(s.p.values()) == pytest.approx(1.0)
    )
    assert s.outside_mass == pytest.approx(0.05) and s.mass["A"] == pytest.approx(0.1)


def test_vlm_scoring_leading_space_and_duplicate_tokens() -> None:
    """A token counts as a letter when it equals one after whitespace is stripped; one token string counts once."""
    entries = [
        (" C", lp(0.5)),
        ("C", lp(0.2)),
        ("A", lp(0.1)),
        ("A", lp(0.1)),
        ("B", lp(0.1)),
        ("D", lp(0.05)),
    ]
    s = score_letters(" C", entries, LETTERS)
    assert s is not None
    assert s.mass["C"] == pytest.approx(0.7) and s.mass["A"] == pytest.approx(
        0.1
    )  # the second "A" is dropped


def test_vlm_scoring_missing_letter_is_bounded_never_guessed() -> None:
    s = score_letters("C", [("C", lp(0.7)), ("A", lp(0.2)), ("x", lp(0.01))], LETTERS)
    assert s is not None
    assert s.incomplete_letters == ("B", "D") and s.p is None
    assert s.missing_upper_bound == pytest.approx(
        0.01
    )  # the smallest returned logprob bounds a missing letter
    assert set(s.mass) == {"A", "C"}


def test_vlm_scoring_no_letter_returns_none_and_needs_letters() -> None:
    assert score_letters("Sure", [("Sure", lp(0.9)), ("I", lp(0.05))], LETTERS) is None
    with pytest.raises(ValueError, match="answer letters"):
        score_letters("A", [("A", 0.0)], ())


def test_vlm_scoring_lowercase_is_not_a_letter() -> None:
    assert score_letters("c", [("c", lp(0.9))], LETTERS) is None


def test_vlm_scoring_valid_logprob_rules() -> None:
    assert valid_logprob(0.0) and valid_logprob(-3.5) and valid_logprob(-1e9) and valid_logprob(1e-9)
    for bad in (0.5, float("nan"), True, "-1", None, [1.0]):
        assert not valid_logprob(bad)


finite_logprob = st.floats(max_value=0.0, allow_nan=False, allow_infinity=False, min_value=-50.0)


@given(
    entries=st.lists(
        st.tuples(st.sampled_from(["A", " B", "C", "D", "x", "yy", " ", ""]), finite_logprob),
        min_size=1,
        max_size=12,
    )
)
def test_vlm_scoring_invariants_property(entries: list[tuple[str, float]]) -> None:
    s = score_letters(entries[0][0], entries, LETTERS)
    seen: dict[str, float] = {}
    for tok, v in entries:
        seen.setdefault(tok, v)
    total = sum(math.exp(v) for v in seen.values())
    if s is None:
        assert not any(t.strip() in LETTERS for t in seen)
        return
    assert s.outside_mass + sum(s.mass.values()) == pytest.approx(total)
    assert all(0.0 <= m <= 1.0 + 1e-9 for m in s.mass.values())
    if s.p is not None:
        assert s.incomplete_letters == () and sum(s.p.values()) == pytest.approx(1.0)
    else:
        assert s.incomplete_letters and s.missing_upper_bound is not None
        assert s.missing_upper_bound <= max(math.exp(v) for v in seen.values()) + 1e-12


# ---- structured answer -----------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    loaded, digest = load_schema(
        REPO, "structured_answer.v0", profile_path="vlm.roles.scorer.output.schema_id"
    )
    assert len(digest) == 64
    return loaded


GOOD = {"choice": "C", "confidence": {"A": 0.05, "B": 0.1, "C": 0.7, "D": 0.15}}


def test_vlm_scoring_structured_answer_valid(schema: dict[str, Any]) -> None:
    a = structured_answer(json.dumps(GOOD), schema, LETTERS)
    assert a.choice == "C" and a.verbal_confidence["C"] == 0.7
    assert not hasattr(a, "p") and not hasattr(a, "probability")  # a verbal confidence is no probability


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "{'choice': 'C'}",  # single quotes: invalid JSON, never repaired
        '{"choice": "C", "confidence": {"A": 0.1, "B": 0.1, "C": 0.7, "D": 0.1},}',  # trailing comma
        json.dumps({"choice": "E", "confidence": GOOD["confidence"]}),
        json.dumps({"choice": "C"}),
        json.dumps({"choice": "C", "confidence": {"A": 2.0, "B": 0, "C": 0, "D": 0}}),
        json.dumps({"choice": "C", "confidence": {"A": 0, "B": 0, "C": 0}}),
        json.dumps({**GOOD, "extra": 1}),
        json.dumps([GOOD]),
        '{"choice": "C", "confidence": {"A": NaN, "B": 0, "C": 0, "D": 0}}',
        '{"choice": "C", "confidence": {"A": Infinity, "B": 0, "C": 0, "D": 0}}',
    ],
)
def test_vlm_scoring_structured_answer_invalid_is_never_repaired(schema: dict[str, Any], text: str) -> None:
    with pytest.raises(SchemaInvalid):
        structured_answer(text, schema, LETTERS)


def test_vlm_scoring_structured_answer_choice_must_be_offered(schema: dict[str, Any]) -> None:
    with pytest.raises(SchemaInvalid, match="does not offer"):
        structured_answer(json.dumps(GOOD), schema, ("A", "B"))


@given(st.text(max_size=80))
def test_vlm_scoring_structured_answer_parser_only_raises_schema_invalid(text: str) -> None:
    schema, _ = load_schema(REPO, "structured_answer.v0", profile_path="x")
    try:
        structured_answer(text, schema, LETTERS)
    except SchemaInvalid:
        pass


def test_vlm_scoring_schema_loader_refuses_bad_ids_and_files(tmp_path: Path) -> None:
    for bad in ("../x", "a/b", "", ".hidden", "a b", "a\\b"):
        with pytest.raises(VlmConfigError, match="plain schema id"):
            load_schema(tmp_path, bad, profile_path="p")
    with pytest.raises(VlmConfigError, match="missing or not a valid"):
        load_schema(tmp_path, "nothing.v0", profile_path="p")
    folder = tmp_path / "contracts" / "schemas"
    folder.mkdir(parents=True)
    (folder / "bad.v0.schema.json").write_text(json.dumps({"type": 5}), encoding="utf-8")
    with pytest.raises(VlmConfigError, match="not a valid draft 2020-12"):
        load_schema(tmp_path, "bad.v0", profile_path="p")
