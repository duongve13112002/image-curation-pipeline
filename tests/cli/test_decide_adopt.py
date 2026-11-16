"""`decide` and `runtime.adopt_stale_config` (T-ADOPTSTALE): the S9 step reads the listed stages' states and hands them to S9
only when the profile lists a stage. The stage runners and `collect` are labelled doubles; the profile loader is real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.export.run import ExportSummary


@pytest.mark.parametrize("listing", [[], ["decode"], ["gpu_pass", "concept_scores"]])
def test_decide_hands_s9_the_stage_states_only_when_the_profile_lists_a_stage(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, listing: list[str]
) -> None:
    seen: list[dict[str, Any]] = []
    asked: list[tuple[str, ...]] = []

    def export(*a: Any, **k: Any) -> ExportSummary:
        seen.append(k)
        return ExportSummary("done")

    def collect(store: Any, listed: Any, decode: Any, concepts: Any) -> dict[str, str]:
        asked.append(tuple(listed))
        return {"stage": "states-double"}

    monkeypatch.setattr("curation.export.adopted.collect", collect)
    profile = write_ready(root, {"runtime.adopt_stale_config": listing})
    argv = ["decide", "--profile", str(profile), "--project-root", str(root), "--run-id", "run-1"]
    code = main(argv, runners=make_runners(Calls(), export=export))
    err = capsys.readouterr().err
    assert code == 0 and err == ""
    if listing:
        assert asked == [tuple(listing)] and seen[0]["adopted"] == {"stage": "states-double"}
    else:
        assert asked == [] and "adopted" not in seen[0]
