"""T-P3BATCH2 item 6: S6 refuses a calibrator fitted on another candidate set than `router.candidates.reference_ann`
names; an artifact without the member was fitted with the toggle off (its pre-B5 meaning)."""

from typing import Any

import pytest
from s6_helpers import MODEL, s6_calibrator_doc, s6_settings

from curation.router import CalibratorError, parse_calibrator
from curation.router.artifact import body_sha256

ANN = "router.candidates.reference_ann"


def _doc(recorded: Any) -> dict[str, Any]:
    doc = s6_calibrator_doc()
    if recorded != "absent":
        doc["identity"]["reference_ann"] = recorded
    doc["sha256"] = body_sha256(doc)
    return doc


@pytest.mark.parametrize(
    ("recorded", "toggle", "accepted"),
    [
        ("absent", False, True),
        ("absent", True, False),  # fitted on the top-K candidates alone, run with the ANN candidates merged
        (True, True, True),
        (True, False, False),
        (False, False, True),
        (False, True, False),
    ],
)
def test_only_a_real_mismatch_of_the_candidate_set_is_refused(
    recorded: Any, toggle: bool, accepted: bool
) -> None:
    doc, s = _doc(recorded), s6_settings(**{ANN: toggle})
    if accepted:
        assert parse_calibrator(doc, s, model_id=MODEL).fit_id == "fit-test"
    else:
        with pytest.raises(CalibratorError, match="reference_ann"):
            parse_calibrator(doc, s, model_id=MODEL)


@pytest.mark.parametrize("bad", ["true", 1, None])
def test_a_recorded_reference_ann_must_be_a_boolean(bad: Any) -> None:
    with pytest.raises(CalibratorError, match="boolean"):
        parse_calibrator(_doc(bad), s6_settings(), model_id=MODEL)
