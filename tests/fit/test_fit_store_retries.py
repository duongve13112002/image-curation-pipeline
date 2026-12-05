"""T-P3BATCH2 fix round 1 (F5): the fit tests' store waits between replace retries (real sleep, the item 8 values), so a
burst of Windows sharing violations longer than 3 immediate retries does not fail a fit test."""

import os
from pathlib import Path
from typing import Any

import pytest

from curation.storage import anchored
from curation.storage.base import write_bytes
from fit_helpers import fit_open_store


@pytest.mark.skipif(os.name != "nt", reason="the layer retries a replace's PermissionError on Windows only")
def test_the_fit_test_store_rides_out_a_burst_of_sharing_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = fit_open_store(tmp_path)
    real = anchored.PlatformDir.rename
    refused = [0]

    def busy(self: Any, name: str, destination: Any, new_name: str, *, replace: bool) -> None:
        if refused[0] < 4:  # longer than the old 3 immediate retries
            refused[0] += 1
            raise PermissionError(13, "the file is held by another process")
        real(self, name, destination, new_name, replace=replace)

    # T-ANCHORWRITE (decisions 697, 699-701): the writer's replace is the anchored directory rename, not `os.replace`
    monkeypatch.setattr(anchored.PlatformDir, "rename", busy)
    try:
        write_bytes(store.backend, "burst.json", b"{}")
        assert refused[0] == 4 and store.backend.read("burst.json") == b"{}"
    finally:
        store.close("run-1")
