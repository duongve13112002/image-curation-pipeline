"""Synthetic checks for the pilot's production stage selection."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.cli import compose
from curation.cli import outcome as oc
from curation.embedding_eval import aigc_stage
from curation.embedding_eval.aigc_stage import pilot_chain
from curation.profile import load_profile, thaw
from curation.profile.sentinels import Sentinel


def test_pilot_chain_selects_only_decode_then_gpu() -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    values = thaw(config.values)
    values["integrity"]["min_side_px"] = 32  # test-only value
    ready = SimpleNamespace(values=values, get=lambda name: values["storage"]["data_root"])
    runners = SimpleNamespace(decode=lambda *_args: None, gpu_pass=lambda *_args, **_kw: None)
    steps = pilot_chain(ready, root, "pilot-test", runners)(object())
    assert [step.name for step in steps] == ["S0/S1 decode", "S2 gpu_pass"]
    assert steps[1].needs == ("S0/S1 decode",)


def test_pilot_steps_call_only_the_selected_production_runners(monkeypatch: Any) -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    values = thaw(config.values)
    values["integrity"]["min_side_px"] = 32  # test-only value
    ready = SimpleNamespace(values=values, get=lambda name: values["storage"]["data_root"])
    calls: list[str] = []
    runners = SimpleNamespace(
        decode=lambda *_args: calls.append("decode"),
        gpu_pass=lambda *_args, **_kwargs: calls.append("gpu"),
    )
    monkeypatch.setattr(oc, "from_decode", lambda _report: None)
    monkeypatch.setattr(oc, "from_gpu_pass", lambda _report: None)
    steps = pilot_chain(ready, root, "pilot-test", runners)(object())
    for step in steps:
        step.run()
    assert calls == ["decode", "gpu"]


@pytest.mark.parametrize(
    ("section", "key", "value", "message"),
    [
        ("storage", "data_root", "data", "dedicated"),
        ("gpu_pass", "compute", "cpu", "requires GPU"),
    ],
)
def test_pilot_chain_refuses_unsafe_profile(section: str, key: str, value: str, message: str) -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    values = thaw(config.values)
    values["integrity"]["min_side_px"] = 32  # test-only value
    values[section][key] = value
    wrapper = SimpleNamespace(values=values, get=lambda name: values["storage"]["data_root"])
    with pytest.raises(ValueError, match=message):
        pilot_chain(wrapper, root, "pilot-test", object())


def test_pilot_refuses_template_and_read_sentinel() -> None:
    root = Path(__file__).resolve().parents[2]
    config = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    values = thaw(config.values)
    values["status"] = "template"
    with pytest.raises(ValueError, match="status"):
        pilot_chain(SimpleNamespace(values=values), root, "pilot-test", object())
    values["status"] = "ready"
    values["paths"]["thumb_long_side"] = Sentinel("deploy_required")
    with pytest.raises(ValueError, match="thumb_long_side"):
        pilot_chain(SimpleNamespace(values=values), root, "pilot-test", object())


def test_main_registers_pilot_without_leaking_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import sys

    cli = importlib.import_module("curation.cli.main")
    monkeypatch.setitem(compose._CHAINS, "aigc-pilot", None)
    monkeypatch.setitem(compose.PROFILE_MODES, "aigc-pilot", ("sentinel",))
    monkeypatch.setattr(cli, "MODES", cli.MODES)
    monkeypatch.setattr(sys, "argv", ["aigc_stage"])
    seen: list[str] = []
    monkeypatch.setattr(cli, "entry", lambda: seen.append(sys.argv[1]))
    aigc_stage.main()
    assert seen == ["aigc-pilot"]
    assert compose._CHAINS["aigc-pilot"] is pilot_chain
