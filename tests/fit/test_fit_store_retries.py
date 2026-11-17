"""T-P3BATCH2 fix round 1 (F5): the fit tests' store waits between replace retries (real sleep, the item 8 values), so a
burst of Windows sharing violations longer than 3 immediate retries does not fail a fit test."""

import os
from pathlib import Path

import pytest

from curation.storage.base import write_bytes
from fit_helpers import fit_open_store


@pytest.mark.skipif(os.name != "nt", reason="the layer retries a replace's PermissionError on Windows only")
def test_the_fit_test_store_rides_out_a_burst_of_sharing_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = fit_open_store(tmp_path)
    real = os.replace
    refused = [0]

    def busy(src: object, dst: object, *args: object, **kwargs: object) -> None:
        if refused[0] < 4:  # longer than the old 3 immediate retries
            refused[0] += 1
            raise PermissionError(13, "the file is held by another process")
        real(src, dst, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", busy)
    try:
        write_bytes(store.backend, "burst.json", b"{}")
        assert refused[0] == 4 and store.backend.read("burst.json") == b"{}"
    finally:
        store.close("run-1")
