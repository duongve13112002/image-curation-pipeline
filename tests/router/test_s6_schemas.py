"""The two artifact schemas under contracts/schemas (`router_calibrator.v0`, `vlm_calibration.v1`) are valid JSON Schema and
agree with the loaders: what a loader accepts the schema accepts, and a document the schema rejects is also refused by the
loader. The documents are hand-made DOUBLES of what the fit mode will write."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from s6_helpers import MODEL, s6_calibrator_doc, s6_settings

from curation.router import CalibratorError, parse_calibrator
from curation.router.artifact import body_sha256
from curation.vlm.stage_calibration import CalibrationError, parse_calibration

SCHEMAS = Path(__file__).resolve().parents[2] / "contracts" / "schemas"


def schema(name: str) -> Draft202012Validator:
    doc = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(doc)
    assert doc["$id"] == name and (SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8").endswith(
        "}\n"
    )
    return Draft202012Validator(doc)


def resign(doc: dict[str, Any]) -> dict[str, Any]:
    doc["sha256"] = body_sha256(doc)
    return doc


def vlm_doc() -> dict[str, Any]:
    key = {
        "scoring_mode": "score_first_token",
        "provider": "openai_compatible",
        "model_id": "m",
        "model_revision": None,
        "prompt_id": "p",
        "image_max_side": None,
        "image_source": "original",
        "request_kind": "own",
    }
    return resign(
        {
            "schema": "vlm_calibration.v1",
            "identity": {"fit_id": "f", "evidence_report": "r"},
            "entries": [
                {"key": key, "method": "platt", "a": 4.0, "b": -2.0},
                {
                    "key": {**key, "image_max_side": 1024},
                    "method": "isotonic",
                    "x": [0.0, 1.0],
                    "y": [0.0, 1.0],
                },
            ],
        }
    )


@pytest.mark.parametrize("kind", ["logistic", "gbm"])
def test_s6_a_router_calibrator_the_loader_accepts_validates_against_its_schema(kind: str) -> None:
    s = s6_settings(**{"router.calibrator.kind": kind})
    doc = s6_calibrator_doc(s, kind=kind)
    parse_calibrator(doc, s, model_id=MODEL)
    assert list(schema("router_calibrator.v0").iter_errors(doc)) == []


@pytest.mark.parametrize("on", [True, False])
def test_s6_a_calibrator_with_either_candidate_set_toggle_validates_against_its_schema(on: bool) -> None:
    """T-P3BATCH2 F2: `identity.reference_ann` is written only when on, so both artifacts conform to the contract."""
    s = s6_settings(**{"router.candidates.reference_ann": on})
    doc = s6_calibrator_doc(s)
    assert ("reference_ann" in doc["identity"]) is on
    parse_calibrator(doc, s, model_id=MODEL)
    assert list(schema("router_calibrator.v0").iter_errors(doc)) == []


def test_s6_the_schema_refuses_a_reference_ann_member_that_is_not_true() -> None:
    s = s6_settings(**{"router.candidates.reference_ann": True})
    for bad in (False, "true", 1):
        doc = s6_calibrator_doc(s)
        doc["identity"]["reference_ann"] = bad
        assert list(schema("router_calibrator.v0").iter_errors(resign(doc))) != []


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.pop("sha256"),
        lambda d: d.update(kind="forest"),
        lambda d: d["identity"].pop("fit_id"),
        lambda d: d["heads"].pop("keyword"),
        lambda d: d["heads"]["concept"].pop("coef"),
        lambda d: d["heads"]["concept"].update(init=0.0),  # members of the other kind
        lambda d: d["heads"]["concept"]["fill"].update(rank_fraction=0.5),  # not a nullable feature
        lambda d: d["heads"]["concept"].update(coef=["x"]),
        lambda d: d.update(note="extra"),
    ],
)
def test_s6_a_malformed_router_calibrator_fails_the_schema_and_the_loader(edit: Any) -> None:
    s = s6_settings()
    doc = copy.deepcopy(s6_calibrator_doc(s))
    edit(doc)
    assert list(schema("router_calibrator.v0").iter_errors(doc)) != []
    with pytest.raises(CalibratorError):
        parse_calibrator(doc, s, model_id=MODEL)  # not re-signed on purpose: every edit is refused either way


def test_s6_a_gbm_head_with_a_bad_tree_fails_the_schema() -> None:
    doc = s6_calibrator_doc(kind="gbm")
    doc["heads"]["concept"]["trees"][0]["left"] = [1, -2, -1]
    assert list(schema("router_calibrator.v0").iter_errors(doc)) != []
    doc["heads"]["concept"]["trees"] = []
    assert list(schema("router_calibrator.v0").iter_errors(doc)) != []


def test_s6_a_vlm_calibration_the_loader_accepts_validates_against_its_schema() -> None:
    doc = vlm_doc()
    parse_calibration(doc)
    assert list(schema("vlm_calibration.v1").iter_errors(doc)) == []


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.pop("entries"),
        lambda d: d.update(entries=[]),
        lambda d: d["identity"].pop("evidence_report"),
        lambda d: d["entries"][0].update(method="histogram"),
        lambda d: d["entries"][0].pop("a"),
        lambda d: d["entries"][0]["key"].pop("image_source"),
        lambda d: d["entries"][0]["key"].pop("request_kind"),  # T-VLMKINDS: the 8th key field
        lambda d: d["entries"][0]["key"].update(request_kind=""),
        lambda d: d.update(schema="vlm_calibration.v0"),  # retired id
        lambda d: d["entries"][0]["key"].update(image_max_side=0),
        lambda d: d["entries"][1].update(x=[0.0, 1.5]),
        lambda d: d["entries"][1].update(y=[0.0]),
        lambda d: d.update(sha256="deadbeef"),
    ],
)
def test_s6_a_malformed_vlm_calibration_fails_the_schema_and_the_loader(edit: Any) -> None:
    doc = vlm_doc()
    edit(doc)
    assert list(schema("vlm_calibration.v1").iter_errors(doc)) != []
    with pytest.raises(CalibrationError):
        parse_calibration(doc)
