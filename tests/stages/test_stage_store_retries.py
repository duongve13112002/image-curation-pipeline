"""T-P3BATCH2 item 8: the stage tests' storage waits between replace retries. The decode adopt test failed with
`PermissionError [WinError 5]` after its retries because the fixture ran 3 retries with a no-op sleep (all inside one
moment of a sharing violation under load); a real wait with a larger count rides such a burst out."""

import os
from pathlib import Path

import pytest

from curation.storage import Storage
from curation.storage.base import write_bytes


@pytest.mark.skipif(os.name != "nt", reason="the layer retries a replace's PermissionError on Windows only")
def test_the_stage_test_store_rides_out_a_burst_of_sharing_violations(
    root: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.replace
    refused = [0]

    def busy(src: object, dst: object, *args: object, **kwargs: object) -> None:
        if refused[0] < 4:  # a burst longer than the old 3 immediate retries
            refused[0] += 1
            raise PermissionError(13, "the file is held by another process")
        real(src, dst, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", busy)  # `storage/posix.py` calls `os.replace` through the module
    write_bytes(store.backend, "burst.json", b"{}")
    assert refused[0] == 4 and store.backend.read("burst.json") == b"{}"
    assert store.counters.snapshot()["posix.replace.retries"] >= 4
