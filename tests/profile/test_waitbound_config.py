"""Execution deadlines reach their loaders and leave result hashes stable."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from curation.decision import DecisionConfigError, DecisionSettings
from curation.fit.cv_settings import CvSettings
from curation.fit.errors import FitConfigError
from curation.fit.settings import FitSettings
from curation.profile import thaw
from curation.profile.load import production_fit_profile_hash
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

DECISION = "decision.run.timeout_s"
FIT = "fit.timeout_s"
TEARDOWN = "runtime.teardown_timeout_s"


@pytest.mark.parametrize("key", [DECISION, FIT, TEARDOWN])
def test_pool_clock_override_and_refusal(root: Path, ready: dict[str, Any], key: str) -> None:
    set_path(ready, "fit.confirm_scope", "folds")
    set_path(ready, "fit.folds", {"k": 3, "min_confirming_folds": 2})
    baseline = load_data(root, ready)
    set_path(ready, key, 7.25)
    config = load_data(root, ready)
    assert config.config_hash() != baseline.config_hash()
    assert config.stage_hash_inputs() == baseline.stage_hash_inputs()
    assert production_fit_profile_hash(config.values) == production_fit_profile_hash(baseline.values)
    decisions = DecisionSettings.from_config(config)
    fit = FitSettings.from_config(config)
    folds = CvSettings.from_config(config)
    assert folds.limits == (fit.timeout_s, fit.teardown_timeout_s)
    assert fit.view() == FitSettings.from_config(baseline).view()
    readers: list[tuple[type[Exception], Callable[[Mapping[str, Any]], object]]] = []
    if key in (DECISION, TEARDOWN):
        assert (decisions.timeout_s if key == DECISION else decisions.teardown_timeout_s) == 7.25
        readers.append(
            (
                DecisionConfigError,
                lambda values: DecisionSettings.from_values(values, config_hash="test", stage_input=b"test"),
            )
        )
    if key in (FIT, TEARDOWN):
        assert (fit.timeout_s if key == FIT else fit.teardown_timeout_s) == 7.25
        readers.extend(((FitConfigError, FitSettings.from_values), (FitConfigError, CvSettings.from_values)))

    values = thaw(config.values)
    for bad in (0, float("inf"), True):
        set_path(values, key, bad)
        for error, reader in readers:
            with pytest.raises(error, match=key):
                reader(values)
    del_path(values, key)
    for error, reader in readers:
        with pytest.raises(error, match=key):
            reader(values)
    del_path(ready, key)
    assert has_problem(problems_of(root, ready), key)


def test_fit_uses_the_validated_runtime_cpu_worker_budget(root: Path, ready: dict[str, Any]) -> None:
    key = "runtime.cpu_workers"
    baseline = FitSettings.from_config(load_data(root, ready))
    set_path(ready, key, 3)
    config = load_data(root, ready)
    configured = FitSettings.from_config(config)
    assert configured.workers == 3 and configured.view() == baseline.view()
    values = thaw(config.values)
    for bad in (0, True):
        set_path(values, key, bad)
        with pytest.raises(FitConfigError, match=key):
            FitSettings.from_values(values)
    del_path(values, key)
    with pytest.raises(FitConfigError, match=key):
        FitSettings.from_values(values)
