"""F-084 / R-007: presumed images must not be passed as verified negative training data."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.embedding_eval import aigc_driver as driver


def test_presumed_never_trains_or_selects_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        driver.PilotRow(str(i), str(i), family, role, (float(i),))
        for i, (family, role) in enumerate(
            [
                ("a", "ai"),
                ("r", "real"),
                ("p", "presumed"),
                ("a", "ai"),
                ("r", "real"),
                ("p", "presumed"),
                ("r", "real"),
                ("h", "ai"),
            ]
        )
    ]
    # test double: deterministic split isolates the caller's treatment of provenance roles.
    monkeypatch.setattr(driver, "split_groups", lambda *a, **kw: ["train"] * 3 + ["dev"] * 3 + ["test"] * 2)
    captured = []

    # test double: inspect inputs to the fitting routine without training a model.
    def fit(train: Any, train_y: Any, dev: Any, dev_y: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        captured.extend([train, dev])
        return {"status": "inconclusive", "passed": False}

    monkeypatch.setattr(driver, "fit_evaluate", fit)
    config = SimpleNamespace(
        heldout_family="h",
        seed=1,
        dev_fraction=0.2,
        test_fraction=0.2,
        l2=1,
        max_iter=10,
        tolerance=0.01,
        dev_fpr_budget=0.1,
        confidence=0.95,
        max_fpr=0.2,
        min_recall=0.5,
    )
    driver.evaluate_population(rows, config)
    assert (2.0,) not in captured[0] and (5.0,) not in captured[1]
