"""T-AESGATE (decision 471): `decide` with `aesthetic.enabled: true` and `aesthetic.source: vlm` runs the VLM client's pure
request checks (`check_requests`) and the budget-sentinel refusal of the aesthetic stage at composition, so a refused wire
setting exits 1 before `Storage.open`, as S7, S3 `concept_context` and `tree` do (decision 466). The stage runners are
labelled doubles (`cli_doubles`); the profile loader, the settings and the checks are real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.storage import Storage

URL = "http://127.0.0.1:9/v1"  # never called: the stages are doubles
DIGEST = "0" * 64  # test-only: the stage double never reads the pinned files
BLOCK = {
    "enabled": True,
    "source": "vlm",
    "vlm": {
        "role": "scorer",
        "prompt": {"path": "prompts/p.md", "sha256": DIGEST},
        "scores": {"path": "s.parquet", "sha256": DIGEST},
    },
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


def _run(root: Path, name: str, calls: Calls, **over: Any) -> int:
    values = {
        "vlm.backends.main.base_urls": [URL],
        "vlm.budget_calls.main": 10,
        "aesthetic": BLOCK,
        **over,
    }
    profile = write_ready(root, values, name)
    argv = ["decide", "--profile", str(profile), "--project-root", str(root), "--run-id", "t1"]

    def aesthetic_vlm(*a: Any, **k: Any) -> Any:  # labelled double: never reached by a refused profile
        calls.hit("aesthetic_vlm", a, k)
        raise AssertionError("the aesthetic stage double must not run in this test")

    return main(argv, runners=make_runners(calls, aesthetic_vlm=aesthetic_vlm))


def test_a_refused_wire_setting_of_the_aesthetic_role_exits_1_before_storage_opens(
    root: Path, opens: list[int], capsys: pytest.CaptureFixture[str]
) -> None:
    """`extra_body` replacing the protected model field passes the schema; the client's dry build refuses it."""
    calls = Calls()
    code = _run(root, "bad.yaml", calls, **{"vlm.backends.main.extra_body": {"model": "test-override"}})
    assert (code, opens, calls.log) == (1, [], [])
    assert "model" in capsys.readouterr().err
    control = _run(root, "good.yaml", calls)  # the same counter sees a valid profile open storage once
    assert control != 1 and opens == [1] and calls.log


def test_client_settings_refuses_a_budget_sentinel_and_keeps_the_configured_budget(root: Path) -> None:
    """The pre-flight helper itself (called by `decide` at composition and by the stage): a loaded profile whose
    aesthetic backend holds the budget sentinel is refused; the configured budget is the one the client gets."""
    from curation.aesthetic import AestheticConfigError
    from curation.aesthetic.vlm_stage import client_settings
    from curation.export import ExportSettings
    from curation.profile import load_profile

    def settings(budget: Any) -> tuple[Any, Any]:
        over = {"vlm.backends.main.base_urls": [URL], "vlm.budget_calls.main": budget, "aesthetic": BLOCK}
        config = load_profile(write_ready(root, over, f"b{budget}.yaml"), project_root=root)
        return config, ExportSettings.from_config(config, root)

    config, export = settings(7)
    assert client_settings(config, export, root).backends["main"].budget == 7
    config, export = settings("fit_from_pilot")
    with pytest.raises(AestheticConfigError, match="vlm.budget_calls.main"):
        client_settings(config, export, root)


def test_a_budget_sentinel_of_the_aesthetic_backend_exits_1_before_storage_opens(
    root: Path, opens: list[int], capsys: pytest.CaptureFixture[str]
) -> None:
    """Passes on `a42b11ab` too (a guard, not a reproduction): the profile's read-set refusal of a bound sentinel
    (`profile/reads.py`, `vlm.budget_calls.*` bound) already stops `decide` before `Storage.open`."""
    calls = Calls()
    code = _run(root, "sentinel.yaml", calls, **{"vlm.budget_calls.main": "fit_from_pilot"})
    assert (code, opens, calls.log) == (1, [], [])
    assert "vlm.budget_calls.main" in capsys.readouterr().err
