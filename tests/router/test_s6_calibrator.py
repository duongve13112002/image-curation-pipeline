"""The fitted-calibrator artifact (`router_calibrator.v0`): evaluated against plain arithmetic, and refused on any mismatch
(decision 138.1). The artifacts here are hand-made DOUBLES of what the `fit` mode will write, never a fit."""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from s6_helpers import MODEL, s6_calibrator_doc, s6_settings, s6_store, s6_write_json

from curation.router import CalibratorError, load_calibrator, parse_calibrator
from curation.router.artifact import body_sha256


def sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def resign(doc: dict[str, Any]) -> dict[str, Any]:
    doc["sha256"] = body_sha256(doc)
    return doc


def test_s6_a_logistic_head_matches_the_formula_and_fills_nulls() -> None:
    s = s6_settings()
    doc = s6_calibrator_doc(s)
    doc["heads"]["concept"]["coef"] = [2.0, -1.0, 0.5]  # z, proto_cos, is_own
    doc["heads"]["concept"]["intercept"] = 0.25
    doc["heads"]["concept"]["fill"] = {"z": 0.0, "proto_cos": 0.4}
    cal = parse_calibrator(resign(doc), s, model_id=MODEL)
    x = np.array([[1.0, 0.1, 1.0], [np.nan, np.nan, 0.0]])
    got = cal.concept.predict(x)
    assert got[0] == pytest.approx(sigmoid(2 * 1.0 - 0.1 + 0.5 + 0.25))
    assert got[1] == pytest.approx(
        sigmoid(2 * 0.0 - 0.4 + 0.0 + 0.25)
    )  # the fitted fills, nothing typed in code


def test_s6_a_gbm_head_walks_its_trees() -> None:
    s = s6_settings(**{"router.calibrator.kind": "gbm"})
    cal = parse_calibrator(s6_calibrator_doc(s, kind="gbm"), s, model_id=MODEL)
    got = cal.concept.predict(np.array([[-1.0, 0.0, 1.0], [2.0, 0.0, 1.0], [0.0, 0.0, 1.0]]))
    assert got == pytest.approx([sigmoid(-4), sigmoid(4), sigmoid(-4)])  # threshold is `<=` to the left


def test_s6_a_null_feature_without_a_fill_is_refused_not_guessed() -> None:
    s = s6_settings(**{"router.calibrator.features": ["rank_fraction", "z"]})
    doc = s6_calibrator_doc(s)
    cal = parse_calibrator(doc, s, model_id=MODEL)
    with pytest.raises(CalibratorError, match="null"):
        cal.concept.predict(np.array([[np.nan, 0.0]]))  # rank_fraction is never null: no fill exists for it


@given(
    st.lists(st.floats(-5, 5), min_size=3, max_size=3),
    st.floats(-3, 3),
    st.lists(st.lists(st.floats(-6, 6), min_size=3, max_size=3), min_size=1, max_size=8),
)
def test_s6_property_logistic_probabilities_are_the_sigmoid_of_the_linear_score(
    coef: list[float], intercept: float, rows: list[list[float]]
) -> None:
    s = s6_settings()
    doc = s6_calibrator_doc(s)
    doc["heads"]["concept"]["coef"], doc["heads"]["concept"]["intercept"] = coef, intercept
    cal = parse_calibrator(resign(doc), s, model_id=MODEL)
    x = np.array(rows)
    got = cal.concept.predict(x)
    assert np.all((got >= 0) & (got <= 1))
    expected = 1.0 / (1.0 + np.exp(-(x @ np.array(coef) + intercept)))
    assert got == pytest.approx(expected, abs=1e-9)


# ---- refusals ---------------------------------------------------------------------------------------------------------
def mutate(path: str, value: Any) -> dict[str, Any]:
    doc = copy.deepcopy(s6_calibrator_doc())
    cur: Any = doc
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    cur[parts[-1]] = value
    return resign(doc)


@pytest.mark.parametrize(
    ("doc", "why"),
    [
        (mutate("schema", "router_calibrator.v1"), "schema"),
        (mutate("kind", "gbm"), "kind"),
        (mutate("identity.embedding_model_id", "other-model"), "embedding model"),
        (mutate("identity.fit_id", ""), "non-empty"),
        (mutate("heads.concept.features", ["z", "proto_cos"]), "features"),
        (mutate("heads.concept.features", ["proto_cos", "z", "is_own"]), "features"),  # order matters
        (mutate("heads.keyword.features", ["z"]), "features"),
        (mutate("heads.concept.fill", {"z": 0.0}), "fill"),
        (mutate("heads.concept.fill", {"z": 0.0, "proto_cos": "0"}), "fill"),
        (mutate("heads.concept.coef", [1.0, 2.0]), "coef"),
        (mutate("heads.concept.intercept", "zero"), "coef"),
        (mutate("heads.concept.extra", 1), "logistic head"),
        (mutate("heads.only", {}), "heads"),
    ],
)
def test_s6_a_calibrator_that_does_not_match_the_run_is_refused(doc: dict[str, Any], why: str) -> None:
    with pytest.raises(CalibratorError):
        parse_calibrator(doc, s6_settings(), model_id=MODEL)


def test_s6_a_changed_body_fails_the_hash() -> None:
    doc = s6_calibrator_doc()
    doc["heads"]["concept"]["intercept"] = 1.0  # not re-signed
    with pytest.raises(CalibratorError, match="sha256"):
        parse_calibrator(doc, s6_settings(), model_id=MODEL)


def test_s6_extra_or_missing_members_are_refused() -> None:
    doc = s6_calibrator_doc()
    doc["note"] = "x"
    with pytest.raises(CalibratorError, match="members"):
        parse_calibrator(doc, s6_settings(), model_id=MODEL)


@pytest.mark.parametrize(
    "tree",
    [
        {
            "feature": [0, -1],
            "threshold": [0, 0, 0],
            "left": [1, -1, -1],
            "right": [2, -1, -1],
            "value": [0, 1, 1],
        },
        {
            "feature": [9, -1, -1],
            "threshold": [0, 0, 0],
            "left": [1, -1, -1],
            "right": [2, -1, -1],
            "value": [0, 1, 1],
        },
        {
            "feature": [0, -1, -1],
            "threshold": [0, 0, 0],
            "left": [0, -1, -1],
            "right": [2, -1, -1],
            "value": [0, 1, 1],
        },
        {
            "feature": [0, -1, -1],
            "threshold": [0, 0, 0],
            "left": [1, -1, -1],
            "right": [2, 5, -1],
            "value": [0, 1, 1],
        },
        {"feature": [0, -1, -1], "threshold": [0, 0, 0], "left": [1, -1, -1], "right": [2, -1, -1]},
    ],
)
def test_s6_a_malformed_tree_is_refused(tree: dict[str, Any]) -> None:
    s = s6_settings(**{"router.calibrator.kind": "gbm"})
    doc = s6_calibrator_doc(s, kind="gbm")
    doc["heads"]["concept"]["trees"] = [tree]
    with pytest.raises(CalibratorError):
        parse_calibrator(resign(doc), s, model_id=MODEL)


def test_s6_the_calibrator_file_is_read_from_the_data_root(root: Path) -> None:
    store = s6_store(root)
    try:
        s = s6_settings()
        with pytest.raises(CalibratorError, match="no file 'router_calibrator.json'"):
            load_calibrator(store, s, model_id=MODEL)
        s6_write_json(store, "router_calibrator.json", s6_calibrator_doc(s))
        cal = load_calibrator(store, s, model_id=MODEL)
        assert (cal.kind, cal.model_id, cal.fit_id) == ("logistic", MODEL, "fit-test")
        other = s6_settings(**{"router.calibrator.artifact": "other.json"})  # the profile key names the file
        with pytest.raises(CalibratorError, match="other.json"):
            load_calibrator(store, other, model_id=MODEL)
    finally:
        store.close()


def test_s6_a_file_that_is_not_json_or_holds_nan_is_refused(root: Path) -> None:
    from curation.storage.base import write_bytes

    store = s6_store(root)
    try:
        for data in (b"not json", b'{"a": NaN}', b"[1, 2]", b"\xff\xfe"):
            write_bytes(store.backend, "router_calibrator.json", data)
            with pytest.raises(CalibratorError):
                load_calibrator(store, s6_settings(), model_id=MODEL)
    finally:
        store.close()
