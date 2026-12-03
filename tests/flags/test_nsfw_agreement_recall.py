"""F-056, R-001 and decision 624: a single NSFW detector must not issue a reject when agreement is required."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "flags"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gpu_pass"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stages"))

from test_s5_filters import only, run, table

from curation.flags.filters import compute_flags
from curation.flags.inputs import ScoreColumn
from s5_helpers import S5Image, s5_inputs, s5_settings


def test_single_suggestive_detector_is_not_a_reject(tmp_path: Path) -> None:
    images = [S5Image("one", nsfw=(0.1, 0.1, 0.7, 0.1))]
    settings = only(
        s5_settings(
            tmp_path,
            **{
                "filters.nsfw.actions": {"nsfw_suggestive": "reject", "nsfw_explicit": "reject"},
                "filters.nsfw.reject_requires_two_models": True,
            },
        ),
        "nsfw",
    )
    row = table(run(settings, images), images)[("one", "nsfw_suggestive")]
    assert row[2] != "reject"


def test_suggestive_agreement_and_missing_classifier(tmp_path: Path) -> None:
    images = [S5Image("one", nsfw=(0.1, 0.1, 0.7, 0.1))]
    settings = only(
        s5_settings(
            tmp_path,
            **{
                "filters.nsfw.actions.nsfw_suggestive": "reject",
                "filters.nsfw.reject_requires_two_models": True,
                "filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7},
            },
        ),
        "nsfw",
    )
    x = s5_inputs(images)
    x.scores["nudenet_suggestive"] = ScoreColumn(np.array([0]), np.array([0.8]), [None], "detector")
    assert compute_flags(settings, x).rows[0].action == "reject"
    del x.scores["nsfw_level"]
    assert compute_flags(settings, x).rows[0].action == "review"
