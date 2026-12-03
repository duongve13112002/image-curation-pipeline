"""The calibration file (`vlm_calibration.v2`) and the two prompts of S7: exact keys, refusal on any mismatch, no 0.5, and the
concept text put in verbatim (R-032: no rule on content)."""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import CAL_NAME, s7s_calibration_doc, s7s_settings, s7s_write_calibration

from curation.router.artifact import body_sha256
from curation.vlm import VlmConfigError
from curation.vlm.stage_calibration import CalibrationError, load_calibration, parse_calibration
from curation.vlm.stage_prompts import ConceptText, check_prompt_ids, concept_prompt, keyword_prompt


def key(**over: Any) -> tuple[Any, ...]:
    base = {
        "scoring_mode": "score_first_token",
        "provider": "openai_compatible",
        "model_id": "m",
        "model_revision": None,
        "prompt_id": "p",
        "image_max_side": None,
        "image_source": "original",
        "request_identity": "sha256:" + "1" * 64,
        "request_kind": "own",
    }
    base.update(over)
    return tuple(base.values())


def doc_of(*entries: dict[str, Any]) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "vlm_calibration.v2",
        "identity": {"fit_id": "f", "evidence_report": "r"},
        "entries": list(entries),
    }
    doc["sha256"] = body_sha256(doc)
    return doc


def entry(method: str = "platt", **over: Any) -> dict[str, Any]:
    k = dict(
        zip(
            (
                "scoring_mode",
                "provider",
                "model_id",
                "model_revision",
                "prompt_id",
                "image_max_side",
                "image_source",
                "request_identity",
                "request_kind",
            ),
            key(**over),
            strict=True,
        )
    )
    if method == "platt":
        return {"key": k, "method": "platt", "a": 4.0, "b": -2.0}
    return {"key": k, "method": "isotonic", "x": [0.0, 0.5, 1.0], "y": [0.0, 0.2, 1.0]}


def test_s7s_platt_and_isotonic_apply_their_maps_and_never_threshold() -> None:
    cal = parse_calibration(doc_of(entry("platt"), entry("isotonic", prompt_id="q")))
    assert cal.calibrate(key(), 0.5) == pytest.approx(0.5)  # sigmoid(4 * 0.5 - 2)
    assert cal.calibrate(key(), 0.9) == pytest.approx(1 / (1 + math.exp(-1.6)))
    assert cal.calibrate(key(prompt_id="q"), 0.25) == pytest.approx(0.1)  # interpolated between the knots
    above, below = cal.calibrate(key(prompt_id="q"), 0.51), cal.calibrate(key(prompt_id="q"), 0.49)
    assert above is not None and below is not None and abs(above - below) < 0.1  # no jump at 0.5
    assert cal.calibrate(key(prompt_id="q"), 0.0) == 0.0 and cal.calibrate(key(prompt_id="q"), 1.0) == 1.0


@given(st.floats(0, 1))
def test_s7s_property_a_platt_map_with_a_positive_slope_is_monotone_and_inside_the_unit_interval(
    raw: float,
) -> None:
    cal = parse_calibration(doc_of(entry("platt")))
    p = cal.calibrate(key(), raw)
    assert p is not None and 0.0 <= p <= 1.0
    assert cal.calibrate(key(), min(1.0, raw + 0.01)) >= p  # type: ignore[operator]


@pytest.mark.parametrize(
    "over",
    [
        {"scoring_mode": "structured_answer"},
        {"provider": "anthropic"},
        {"model_id": "other"},
        {"model_revision": "rev-2"},
        {"prompt_id": "other"},
        {"image_max_side": 1024},
        {"image_source": "thumbnail"},
        {"request_kind": "candidate"},  # T-VLMKINDS: a kind's map never serves another kind
    ],
)
def test_s7s_a_calibration_never_transfers_to_another_mode_model_prompt_image_size_or_kind(
    over: dict[str, Any],
) -> None:
    cal = parse_calibration(doc_of(entry("platt")))
    assert cal.has(key()) and not cal.has(key(**over)) and cal.calibrate(key(**over), 0.7) is None


def mutated(path: str, value: Any) -> dict[str, Any]:
    doc = copy.deepcopy(doc_of(entry("platt"), entry("isotonic", prompt_id="q")))
    cur: Any = doc
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    cur[parts[-1]] = value
    doc["sha256"] = body_sha256(doc)
    return doc


@pytest.mark.parametrize(
    "doc",
    [
        mutated("schema", "vlm_calibration.v3"),
        mutated("schema", "vlm_calibration.v0"),  # retired: no request kind in its key
        mutated("entries.0.key.request_kind", ""),
        mutated("entries.0.key.request_kind", 3),
        mutated("identity.fit_id", ""),
        mutated("entries", []),
        mutated("entries.0.method", "isotonic"),  # then the members do not fit the method
        mutated("entries.0.method", "histogram"),
        mutated("entries.0.a", "four"),
        mutated("entries.0.key.image_max_side", 0),
        mutated("entries.0.key.image_max_side", 1.5),
        mutated("entries.0.key.model_id", ""),
        mutated("entries.0.key.model_revision", ""),
        mutated("entries.0.key.model_revision", 3),
        mutated("entries.0.key.extra", 1),
        mutated("entries.1.x", [0.0, 0.0, 1.0]),  # not strictly increasing
        mutated("entries.1.x", [0.0, 0.5, 1.5]),  # outside [0, 1]
        mutated("entries.1.y", [0.0, 0.9, 0.5]),  # decreasing
        mutated("entries.1.y", [0.0, 0.5]),  # length differs
        mutated("entries.1.key.prompt_id", "p"),  # repeats the key of entry 0
    ],
)
def test_s7s_a_malformed_calibration_is_refused(doc: dict[str, Any]) -> None:
    with pytest.raises(CalibrationError):
        parse_calibration(doc)


def test_s7s_a_v0_file_or_a_key_without_a_request_kind_is_refused_naming_the_fix() -> None:
    old = doc_of(entry("platt"))
    old["schema"] = "vlm_calibration.v0"
    for e in old["entries"]:
        e["key"].pop("request_kind")
    old["sha256"] = body_sha256(old)
    with pytest.raises(CalibrationError, match=r"collect-artifact.*vlm_calibration\.v2"):
        parse_calibration(old)
    keyless = doc_of(entry("platt"))
    keyless["entries"][0]["key"].pop("request_kind")  # a v1 file with a v0 key shape
    keyless["sha256"] = body_sha256(keyless)
    with pytest.raises(CalibrationError, match="key must hold exactly"):
        parse_calibration(keyless)


def test_s7s_a_changed_body_fails_the_hash_and_extra_members_are_refused() -> None:
    doc = doc_of(entry("platt"))
    doc["entries"][0]["a"] = 5.0  # not re-signed
    with pytest.raises(CalibrationError, match="sha256"):
        parse_calibration(doc)
    doc2 = doc_of(entry("platt"))
    doc2["note"] = "x"
    with pytest.raises(CalibrationError, match="members"):
        parse_calibration(doc2)


def test_s7s_the_file_is_read_from_the_data_root(root: Path, posix_store: Any) -> None:
    with pytest.raises(CalibrationError, match=CAL_NAME):
        load_calibration(posix_store, CAL_NAME)
    s = s7s_settings(root)
    s7s_write_calibration(posix_store, s7s_calibration_doc(s))
    cal = load_calibration(posix_store, CAL_NAME)
    assert cal.fit_id == "fit-test" and len(cal.entries) == 6  # three kinds x two modes


# ---- prompts -----------------------------------------------------------------------------------------------------------
OPTIONS = (
    "A) Not present\n"
    "B) Present but too small or unclear for a person to recognize\n"
    "C) Clearly visible but not the main subject\n"
    "D) Clearly visible and the main subject\n"
)


def test_s7s_the_concept_prompt_is_the_contract_text() -> None:
    text = ConceptText(("cat",), "A domestic cat.", ("dog", "lynx"))
    assert concept_prompt(text, structured=False) == (
        'Concept: "cat". A domestic cat.\n'
        "Do not confuse with: dog | lynx.\n"
        "Which option best describes this concept in the image?\n" + OPTIONS + "Answer with one letter."
    )


def test_s7s_an_empty_description_and_no_siblings_drop_their_lines() -> None:
    assert concept_prompt(ConceptText(("red", "blue"), None), structured=False).startswith(
        'Concept: "red | blue".\nWhich option best describes this concept in the image?\n'
    )
    assert "Do not confuse" not in concept_prompt(ConceptText(("a",), ""), structured=False)


def test_s7s_the_keyword_prompt_is_the_contract_text() -> None:
    text = ConceptText(("red", "blue"), "Two colours.")
    assert keyword_prompt(text, "blue", structured=False) == (
        'Concept: "red | blue". Two colours.\n'
        'Question about one part of this concept: "blue".\n'
        'Which option best describes "blue" in the image?\n' + OPTIONS + "Answer with one letter."
    )


def test_s7s_the_structured_form_asks_for_the_schema_object() -> None:
    p = concept_prompt(ConceptText(("cat",), None), structured=True)
    assert p.endswith("}}.") and '"choice"' in p and "Answer with one letter." not in p
    assert keyword_prompt(ConceptText(("a", "b"), None), "a", structured=True).endswith("}}.")


@given(st.text(min_size=1, max_size=40), st.text(max_size=60))
def test_s7s_property_concept_words_are_put_in_verbatim_in_any_language(word: str, description: str) -> None:
    p = concept_prompt(ConceptText((word,), description or None), structured=False)
    assert f'Concept: "{word}".' in p
    if description:
        assert description in p


def test_s7s_only_the_two_templated_prompt_ids_are_accepted() -> None:
    check_prompt_ids("concept_visibility_abcd_v0", "keyword_visibility_abcd_v0")
    with pytest.raises(VlmConfigError):
        check_prompt_ids("keyword_visibility_abcd_v0", "keyword_visibility_abcd_v0")
    with pytest.raises(VlmConfigError):
        check_prompt_ids("concept_visibility_abcd_v0", "concept_visibility_abcd_v0")


def test_s7s_the_fits_identity_entry_is_an_ordinary_isotonic_entry_and_old_entries_read_unchanged() -> None:
    """T-VLMFIT2: the fit's identity (`fit.vlm.IDENTITY_MAP`) is the isotonic x = y = [0, 1] the S7 doubles already use, so
    S7 reads it with no reader change and no schema bump; the Platt and isotonic entries of earlier files read as before."""
    from curation.fit.vlm import IDENTITY_MAP, KeyFit

    ident = KeyFit(tuple(entry()["key"].values()), "scorer", "identity", IDENTITY_MAP).entry()
    assert (ident["method"], ident["x"], ident["y"]) == ("isotonic", [0.0, 1.0], [0.0, 1.0])
    cal = parse_calibration(doc_of(ident, entry("platt", prompt_id="q"), entry("isotonic", prompt_id="r")))
    k = key()
    assert not cal.collect and cal.calibrate(k, 0.37) == pytest.approx(0.37) and cal.calibrate(k, 1.0) == 1.0
    assert cal.calibrate(key(prompt_id="q"), 0.5) == pytest.approx(
        0.5
    )  # platt 4 * 0.5 - 2 = 0 -> sigmoid 0.5
    assert cal.calibrate(key(prompt_id="r"), 0.25) == pytest.approx(0.1)  # isotonic knots (0, 0), (0.5, 0.2)
