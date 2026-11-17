"""T-P3BATCH2 item 6, revised by decision 292 (T-REFFALLBACK, CD1): the candidate-set mark lives on the reference
artifact only. The no-reference artifact refuses `identity.reference_ann` in any form (an explicit false too, as its
schema); the reference artifact must hold it as a boolean equal to `router.candidates.reference_ann`."""

from typing import Any

import pytest
from s6_helpers import MODEL, S6_REFERENCE, s6_calibrator_doc, s6_reference_doc, s6_settings

from curation.router import CalibratorError, parse_calibrator
from curation.router.artifact import body_sha256
from curation.router.calibrator import parse_reference_calibrator

ANN = "router.candidates.reference_ann"
BLOCK = {"router.reference": dict(S6_REFERENCE)}  # labelled test block


def _doc(recorded: Any) -> dict[str, Any]:
    doc = s6_calibrator_doc()
    if recorded != "absent":
        doc["identity"]["reference_ann"] = recorded
    doc["sha256"] = body_sha256(doc)
    return doc


@pytest.mark.parametrize("toggle", [False, True])
def test_the_no_reference_artifact_without_the_mark_loads_with_either_toggle(toggle: bool) -> None:
    # decision 292: the no-reference head never sees an ANN candidate, so the toggle does not bind it
    s = s6_settings(**BLOCK, **{ANN: toggle})
    assert parse_calibrator(_doc("absent"), s, model_id=MODEL).fit_id == "fit-test"


@pytest.mark.parametrize("recorded", [True, False, "true", 1, None])
def test_the_no_reference_artifact_refuses_the_mark_in_any_form(recorded: Any) -> None:
    # CD1: an explicit false was accepted though the schema refuses it
    with pytest.raises(CalibratorError, match="refit"):
        parse_calibrator(_doc(recorded), s6_settings(**BLOCK, **{ANN: recorded is True}), model_id=MODEL)


@pytest.mark.parametrize(
    ("recorded", "toggle", "accepted"),
    [(True, True, True), (False, False, True), (True, False, False), (False, True, False)],
)
def test_only_a_real_mismatch_of_the_reference_candidate_set_is_refused(
    recorded: bool, toggle: bool, accepted: bool
) -> None:
    s = s6_settings(**BLOCK, **{ANN: toggle})
    doc = s6_reference_doc(s)
    doc["identity"]["reference_ann"] = recorded
    doc["sha256"] = body_sha256(doc)
    if accepted:
        assert parse_reference_calibrator(doc, s, model_id=MODEL).sha256 == doc["sha256"]
    else:
        with pytest.raises(CalibratorError, match="reference_ann"):
            parse_reference_calibrator(doc, s, model_id=MODEL)


@pytest.mark.parametrize("bad", ["true", 1, 0, None, "absent"])
def test_the_reference_mark_must_be_a_boolean(bad: Any) -> None:
    s = s6_settings(**BLOCK)
    doc = s6_reference_doc(s)
    if bad == "absent":
        del doc["identity"]["reference_ann"]
    else:
        doc["identity"]["reference_ann"] = bad
    doc["sha256"] = body_sha256(doc)
    with pytest.raises(CalibratorError, match="boolean|identity must hold exactly"):
        parse_reference_calibrator(doc, s, model_id=MODEL)
