"""F-041, R-039: opening an external calibration run must not write its root."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
from curation.fit.cal_inputs import _open_run_store
from curation.fit.errors import FitInputError
from curation.profile.config import Config, FrozenDict
from storage_helpers import storage_values


def test_calibration_input_is_read_only(tmp_path):
    root = tmp_path / "external"
    root.mkdir()
    config = Config(
        FrozenDict(
            {"storage": storage_values(tmp_path), "runtime": {"teardown_timeout_s": 5, "resume": True}}
        ),
        FrozenDict({}),
        (),
    )
    store = _open_run_store(None, config, tmp_path, str(root), "read-run")
    try:
        assert list(root.rglob("*")) == []
    finally:
        store.close()


@pytest.mark.parametrize("run_id", ["", "../bad"])
def test_calibration_read_only_rejects_invalid_run_id(tmp_path, run_id):
    root = tmp_path / "external"
    root.mkdir()
    config = Config(
        FrozenDict(
            {"storage": storage_values(tmp_path), "runtime": {"teardown_timeout_s": 5, "resume": True}}
        ),
        FrozenDict({}),
        (),
    )
    with pytest.raises(FitInputError):
        _open_run_store(None, config, tmp_path, str(root), run_id)
    assert list(root.iterdir()) == []
