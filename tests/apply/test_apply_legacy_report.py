"""T-AF-03 review RV-2: a committed S9 report over the parser limit is refused by apply, never a traceback."""

from __future__ import annotations

from pathlib import Path

import pytest
from apply_helpers import apply_settings, make_world, snapshot

from curation.apply import ApplyRefused, run_apply
from curation.export import run as export_run


@pytest.mark.parametrize("execute", [False, True])
def test_an_oversize_committed_report_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch, execute: bool
) -> None:
    w = make_world(root)
    before = snapshot(root / "in")
    # test seam: lowering the limit makes the committed report of the tiny world a legacy shard over the limit
    monkeypatch.setattr(export_run, "MAX_EXPORT_REPORT_BYTES", 1)
    with pytest.raises(ApplyRefused, match=r"cannot be read back.*exceeds 1 bytes.*rerun `decide` \(S9\)"):
        run_apply(w.store, apply_settings(root), execute=execute)
    assert snapshot(root / "in") == before and not (root / "out").exists()
