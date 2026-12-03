import pytest

from curation.dedup.errors import DedupConfigError
from curation.dedup.settings import DedupSettings
from dd_helpers import dd_values


def test_reservation_override(tmp_path):
    values = dd_values(tmp_path)
    values["dedup"]["candidate_search"]["vram_reservation_gb"] = 0.25
    assert DedupSettings.from_values(values).vram_reservation_gb == 0.25


@pytest.mark.parametrize("value", [0, -1, 1000000, float("nan")])
def test_bad_reservation_refused(tmp_path, value):
    values = dd_values(tmp_path)
    values["dedup"]["candidate_search"]["vram_reservation_gb"] = value
    with pytest.raises(DedupConfigError, match="vram_reservation_gb"):
        DedupSettings.from_values(values)


def test_missing_reservation_refused(tmp_path):
    values = dd_values(tmp_path)
    del values["dedup"]["candidate_search"]["vram_reservation_gb"]
    with pytest.raises(DedupConfigError, match="vram_reservation_gb"):
        DedupSettings.from_values(values)
