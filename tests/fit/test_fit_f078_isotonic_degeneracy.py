"""F-078 / R-004: degenerate calibration maps must be refused."""

import sys
from pathlib import Path

import numpy as np
import pytest

TESTS = Path(__file__).resolve().parents[1]
for part in ("stages", "fit"):
    if str(TESTS / part) not in sys.path:
        sys.path.insert(0, str(TESTS / part))
from cal_helpers import cal_settings  # noqa: E402

from curation.fit.calibration import CalibrationRefused, choose_method, fit_isotonic  # noqa: E402
from curation.fit.probe import platt_on_logits  # noqa: E402


def test_one_level_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CalibrationRefused):
        fit_isotonic([0.0, 0.3, 0.6, 1.0], [1, 1, 0, 0], min_block_rows=1)


def test_min_block_rows_collapsing_to_one_block_is_refused() -> None:
    raw = [0.1, 0.2, 0.3, 0.8, 0.9, 1.0]
    y = [False, False, False, True, True, True]
    with pytest.raises(CalibrationRefused, match="one constant level"):
        fit_isotonic(raw, y, min_block_rows=6)


def test_choose_method_rejects_degenerate_isotonic_and_inverted_platt() -> None:
    raw = [0.0, 0.3, 0.6, 1.0]
    y = [True, True, False, False]
    with pytest.raises(CalibrationRefused):
        choose_method(
            raw,
            y,
            l2=1e-3,
            max_iter=100,
            tolerance=1e-9,
            folds=2,
            isotonic_min_per_class=2,
            isotonic_min_block_rows=1,
        )


def test_platt_on_logits_refuses_non_1d_or_constant_logits() -> None:
    s = cal_settings()
    with pytest.raises(CalibrationRefused, match="1-D"):
        platt_on_logits(np.array([[0.1], [0.9]]), [False, True], s)  # type: ignore[arg-type]
    with pytest.raises(CalibrationRefused, match="slope"):
        platt_on_logits([0.5, 0.5, 0.5, 0.5], [False, False, True, True], s)
