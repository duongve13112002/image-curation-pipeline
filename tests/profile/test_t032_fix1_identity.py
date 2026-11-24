"""T-032 fix round 1 (Codex review of `ed655e82`) through the real profile path: RV2-2, an off or inert probe changed the
S8 stage input, the S8 stage hash and the `config_hash` every decision carries; RV2-4, the probe fit wrote the calibrator
under the fit profile's file name, not the destination's; RV2-3, the S8 reader got no probe identity. The pins were
measured on `e1300ca5` itself (its `src`, `configs`, `contracts` rebuilt from `git show` blobs, `.tmp/f1/base.py`,
tasks/active/T-032.md fix round 1): committed bytes of the baseline, never a fixed-input salt."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

import pytest

from curation.decision import DecisionSettings
from curation.fit.probe import destination_probe
from curation.profile import Config, FrozenDict, load_profile, thaw
from profile_helpers import REPO, set_path

# sha256 of `stage_hash_input("S8")` at e1300ca5 (`.tmp/f1/ids.py`)
S8_INPUT = {
    "configs/curation.example.yaml": "sha256:7a9af7a3f3e450b735ecb074d6c821946ab79c223e16e2fe4afcdfce8895594c",
    "configs/curation.dev.example.yaml": "sha256:ab331d7ddd61fc5766cba5eea24e1d06002768006cd6c8bfabd17fffceeac47c",
    "configs/curation.server.proposal.yaml": "sha256:5d55fef0a89b7ab60f17370c85ef560bc37bd8b82fad07944d36d7875b9ab937",
    "configs/curation.dev.e2elarge.yaml": "sha256:f3c23bfec54ba208bc8365e932d17aaa3124e00f77e3edf0ecc97b97fbe95b43",
}
E2E = "configs/curation.dev.e2elarge.yaml"  # the shipped profile whose S8 settings load (no S8 sentinel)
E2E_STAGE = "sha256:3dca2a7e4b2dcc14b3ac33c9d24140d1513760d5e5d7c2137aad9473e8b67263"  # at e1300ca5
E2E_CONFIG = "sha256:7695f8023efbeca51d903c500073512901554b0b70747c35d2fde34f055d811d"  # at e1300ca5


def _load(name: str) -> Config:
    return load_profile(REPO / name, project_root=REPO)


def _with(config: Config, **keys: Any) -> Config:
    data = thaw(config.values)
    for dotted, value in keys.items():
        set_path(data, dotted.replace("__", "."), value)
    return replace(config, values=FrozenDict(data))


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("name", sorted(S8_INPUT))
def test_a_probe_off_profile_keeps_the_e1300ca5_s8_input(name: str) -> None:
    config = _load(name)
    assert config.get("concepts.probe.enabled") is False
    assert _sha(config.stage_hash_input("S8")) == S8_INPUT[name]
    # a disabled probe key moves no hash at all (the review: a disabled seed moved the S8 hash)
    seeded = _with(config, concepts__probe__seed=9, decision__probe__doubt_p_max__healthy=0.2)
    assert seeded.config_hash() == config.config_hash()
    assert seeded.stage_hash_inputs() == config.stage_hash_inputs()


def test_decision_settings_from_config_keep_the_e1300ca5_identity() -> None:
    d = DecisionSettings.from_config(_load(E2E))
    assert (d.stage_hash, d.config_hash, d.probe) == (E2E_STAGE, E2E_CONFIG, None)


def test_an_enabled_probe_with_inert_s8_uses_keeps_the_s8_identity() -> None:
    """Uses B and C at their sentinels: S8 decides as with the probe off, so its input, salt and stage hash are the
    baseline's. The whole-profile `config_hash` moves (the profile now runs the probe stage in S3 and S6)."""
    on = _with(_load(E2E), concepts__probe__enabled=True)
    d = DecisionSettings.from_config(on)
    assert _sha(on.stage_hash_input("S8")) == S8_INPUT[E2E]
    assert (d.stage_hash, d.probe) == (E2E_STAGE, None)
    assert d.config_hash != E2E_CONFIG
    # one fitted cut turns use B on: its leaves and the probe salt enter the S8 hash
    b = DecisionSettings.from_config(_with(on, decision__probe__doubt_p_max__healthy=0.2))
    assert b.probe is not None and b.stage_hash != E2E_STAGE


def _fit_pair(**target: Any) -> tuple[Config, Config]:
    source = _with(_load(E2E), concepts__probe__enabled=True)
    return source, _with(source, **target)


def test_the_fit_writes_under_the_destination_file_name() -> None:
    source, target = _fit_pair(concepts__probe__calibrator_artifact="custom-target.json")
    from curation.probe import ProbeSettings

    probe = ProbeSettings.from_config(source)
    assert probe.calibrator_artifact != "custom-target.json"
    assert destination_probe(source, target, probe).calibrator_artifact == "custom-target.json"


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ({"concepts__probe__enabled": False}, "enabled false"),
        ({"concepts__probe__seed": 9}, "other concepts.probe result settings"),
        ({"concepts__probe__l2": 0.5}, "other concepts.probe result settings"),
    ],
    ids=["disabled", "seed", "l2"],
)
def test_the_fit_refuses_an_incompatible_destination(target: dict[str, Any], message: str) -> None:
    from curation.probe import ProbeSettings

    source, dest = _fit_pair(**target)
    with pytest.raises(SystemExit, match=message):
        destination_probe(source, dest, ProbeSettings.from_config(source))


@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_the_s8_reader_gets_the_profile_probe_identity(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    """RV2-3 wiring: eager `decision_inputs` hands the router index check the profile's probe identity."""
    import curation.decision as decision_mod
    from curation.cli.compose import decision_inputs
    from curation.concepts import ConceptsSettings
    from curation.router import RouterSettings
    from curation.router.run import probe_identity

    config = _with(_load(E2E), concepts__probe__enabled=enabled)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(decision_mod, "StorageDecisionInputs", lambda *a, **k: seen.update(k))
    ds, concepts = DecisionSettings.from_config(config), ConceptsSettings.from_config(config)
    decision_inputs(None, config, ds, concepts, rep_stage_hash="sha256:rep")
    expected = probe_identity(RouterSettings.from_config(config))
    assert seen["routing_probe"] == expected and (expected is None) is not enabled


@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_eager_decide_reads_no_router_value_that_s6_or_the_fit_owns(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    """T-032 fix round 2, RR1-4: a valid decide profile whose `router.precision_target` is still `fit_from_gt` (an
    S6/FIT value) composes eager S8; full router settings would refuse it (the check below)."""
    import curation.decision as decision_mod
    from curation.cli.compose import decision_inputs
    from curation.concepts import ConceptsSettings
    from curation.profile.sentinels import Sentinel
    from curation.router import RouterConfigError, RouterSettings

    config = _with(
        _load(E2E), concepts__probe__enabled=enabled, router__precision_target=Sentinel("fit_from_gt")
    )
    with pytest.raises(RouterConfigError, match="precision_target"):
        RouterSettings.from_config(config)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(decision_mod, "StorageDecisionInputs", lambda *a, **k: seen.update(k))
    ds, concepts = DecisionSettings.from_config(config), ConceptsSettings.from_config(config)
    decision_inputs(None, config, ds, concepts, rep_stage_hash="sha256:rep")
    assert (seen["routing_probe"] is None) is not enabled
