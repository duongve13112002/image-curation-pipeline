"""T-VLMGATE (decision 466): `route` (S7) and `score` with `create_context.enabled` run the VLM client's pure request
checks (`check_requests`: adapter, schema, exact dry build) at composition, so a refused wire setting exits 1 before
`Storage.open`, as `tree` does (T-023 F2). The stage runners are labelled doubles (`cli_doubles`); the profile loader,
the settings and the checks are real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.storage import Storage

URL = "http://127.0.0.1:9/v1"  # never called: the stages are doubles
CASES = {
    "route": {},
    "score": {"input.folder_mode.create_context.enabled": True},
}


@pytest.fixture
def opens(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    seen: list[int] = []
    real_open = Storage.open

    def counting_open(*a: Any, **k: Any) -> Any:
        seen.append(1)
        return real_open(*a, **k)

    monkeypatch.setattr(Storage, "open", staticmethod(counting_open))
    return seen


def _run(root: Path, mode: str, name: str, calls: Calls, **over: Any) -> int:
    values = {"vlm.backends.main.base_urls": [URL], "vlm.budget_calls.main": 10, **CASES[mode], **over}
    profile = write_ready(root, values, name)
    argv = [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "t1"]
    return main(argv, runners=make_runners(calls))


@pytest.mark.parametrize("mode", sorted(CASES))
def test_a_refused_wire_setting_exits_1_before_storage_opens(
    root: Path, mode: str, opens: list[int], capsys: pytest.CaptureFixture[str]
) -> None:
    """`extra_body` replacing the protected model field passes the schema; the client's dry build refuses it."""
    calls = Calls()
    code = _run(root, mode, "bad.yaml", calls, **{"vlm.backends.main.extra_body": {"model": "test-override"}})
    assert (code, opens, calls.log) == (1, [], [])
    assert "model" in capsys.readouterr().err
    control = _run(root, mode, "good.yaml", calls)  # the same counter sees a valid run open storage once
    assert control != 1 and opens == [1] and calls.log
