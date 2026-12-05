"""T-032 fix round 1 (Codex review of `ed655e82`) through the real profile path: RV2-2, an off or inert probe changed the
S8 stage input, the S8 stage hash and the `config_hash` every decision carries; RV2-4, the probe fit wrote the calibrator
under the fit profile's file name, not the destination's; RV2-3, the S8 reader got no probe identity. The pins were
measured on `e1300ca5` itself (its `src`, `configs`, `contracts` rebuilt from `git show` blobs, `.tmp/f1/base.py`,
tasks/active/T-032.md fix round 1): committed bytes of the baseline, never a fixed-input salt."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest

from curation.decision import DecisionSettings
from curation.fit.probe import destination_probe
from curation.profile import Config, FrozenDict, load_profile, thaw
from profile_helpers import READY_VALUES, REPO, set_path

# T-VLMCAL (decision 513): `decision_inputs` composes only an adjudicating profile (`cli/compose.py`, the `collect`
# refusal), so the reader-wiring tests use main's ready binding: `adjudicate` with its test-only well-formed digest
# (`profile_helpers.READY_VALUES`, as main's own tests do). No calibration file is read: the reader is replaced.
ADJUDICATE = {
    "vlm__stage__calibration_use": READY_VALUES["vlm.stage.calibration_use"],
    "vlm__stage__calibration_sha256": READY_VALUES["vlm.stage.calibration_sha256"],
}


class _NoState:
    """LABELLED test double: a store with no committed state. T-AF-09 (F-055): composing the S8 reader asks whether a
    concept-tree pairs shard is committed, so `None` no longer stands in for the store."""

    def read_state(self, stage: str, shard: str) -> None:
        return None


_NO_STATE = _NoState()

# sha256 of `stage_hash_input("S8")` of the probe-free baseline. First measured at e1300ca5 (`.tmp/f1/ids.py`); since the
# merge of main `6e04c563`, these are main's own values, because T-VLMCAL (decision 513) put `vlm.stage.calibration_use` and
# `calibration_sha256` into the S8 identity. Measured on main's bytes and on the merged tree with the same probe
# (tasks/active/T-032.md, "D1 build, step 2"): equal, so a probe-off profile adds nothing to main's S8 input.
# T-AF-10: each input changes because decision.run.workers leaves the S8 view; T-AF-08 (merged on top): the
# single-signal doubt action now defaults to keep_flagged.
S8_INPUT = {
    "configs/curation.example.yaml": "sha256:123f3ba5cf9e1171902e39fbe2d4554d7826929dedd14effd6a03e4c8bc67ea5",
    "configs/curation.dev.example.yaml": "sha256:d4d6180ea329ae46f7ba9073eec9b169e350c0a4143adba3408ad7e67fee9f40",
    "configs/curation.server.proposal.yaml": "sha256:69aa236c5a5e26cb12defe8eccb7c4e0de572a3b335e6d612d023600a6d6eb66",
    "configs/curation.dev.e2elarge.yaml": "sha256:3c88bcb46e2475826bb9ebc0cfda4079c37f90abf6e6db88b566f58fcc01dc20",
}
E2E = "configs/curation.dev.e2elarge.yaml"  # the shipped profile whose S8 settings load (no S8 sentinel)
# main 6e04c563, POLICY_SALT v9
E2E_STAGE_V9 = "sha256:438546270f11bfcaf530ebbd87c259e2f38e75b811f76b6ed926f575bcbd1090"  # changed S8 input
# T-KWFIX: POLICY_SALT v10 (the present cuts' `at_or_above` rule); the S8 input bytes are unchanged (`S8_INPUT`)
E2E_STAGE = "sha256:d5d8d5ca404935329e45e4099962f6093d1259a2146a37eecee270c9cb5ba5cc"  # v12 and S8 input
# T-KWFIX: the whole-profile hash moved with the fit-only key `fit.calibration.isotonic_min_block_rows` (was
# sha256:e809b17f..., main 6e04c563); E2E_STAGE, the S8 identity, is unchanged. The merge of main a804c232 into
# T-GPUSTART re-measured it (was sha256:2316a344... on main): the four GPU worker lifecycle keys are in
# `reads.UNHASHED_CLOCKS`, so they move the whole-profile hash only; E2E_STAGE is unchanged
# T-KWREFIT re-pin (was e18b914c...): the new key `fit.vlm_label_exclusions` moves the whole-profile hash only (removing it
# gives the old value, `.tmp/T-KWREFIT/pins2.py`); E2E_STAGE is unchanged
# T-AF-15 and T-AF-19 (merged): the S4 and confirmation reservation keys change the full profile identity, not S8's.
# T-AF-02 (merged): the operational key `storage.claim_lease_s` (`reads.UNHASHED_CLOCKS`) moves the whole-profile hash only.
# T-AF-08 (merged on top of T-AF-02): changed example profile values.
# T-AF-25: gpu_scratch_gb changes the profile identity, not the S8 identity.
# T-AF-26 (merged on top): the new key `models.*.onnx.inter_op_threads` moves the whole-profile hash only; E2E_STAGE
# is unchanged.
# T-ANCHORWRITE + T-AF-23b: `storage.posix.filesystems` and the admission budgets move the whole-profile hash only
# (was 65666cb5...); E2E_STAGE is unchanged.
# T-APPLYSTOP (`apply.teardown_timeout_s`) and T-S2OVERLAP (`gpu_pass.cpu_head_workers`, outside every stage view)
# move the whole-profile hash only (was 4a46735d...); E2E_STAGE is unchanged.
E2E_CONFIG = json.loads((REPO / "tests/pins/profile_hashes.json").read_text(encoding="utf-8"))["shipped"][E2E]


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


def test_kwfix_the_present_cut_rule_change_moves_the_s8_stage_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-031: T-KWFIX changed the own and candidate present cuts in code (`cuts.at_or_above`), which no profile key shows,
    so the policy salt moved (v9 -> v10) and a shard decided under v9 is recomputed on resume. The S8 input is unchanged."""
    from curation.decision import settings as s8

    config = _load(E2E)
    assert s8.POLICY_SALT == b"decisions.policy.v12"
    assert _sha(config.stage_hash_input("S8")) == S8_INPUT[E2E]
    monkeypatch.setattr(s8, "POLICY_SALT", b"decisions.policy.v9")
    assert DecisionSettings.from_config(config).stage_hash == E2E_STAGE_V9 != E2E_STAGE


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

    config = _with(_load(E2E), concepts__probe__enabled=enabled, **ADJUDICATE)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(decision_mod, "StorageDecisionInputs", lambda *a, **k: seen.update(k))
    ds, concepts = DecisionSettings.from_config(config), ConceptsSettings.from_config(config)
    decision_inputs(_NO_STATE, config, ds, concepts, rep_stage_hash="sha256:rep")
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
        _load(E2E),
        concepts__probe__enabled=enabled,
        router__precision_target=Sentinel("fit_from_gt"),
        **ADJUDICATE,
    )
    with pytest.raises(RouterConfigError, match="precision_target"):
        RouterSettings.from_config(config)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(decision_mod, "StorageDecisionInputs", lambda *a, **k: seen.update(k))
    ds, concepts = DecisionSettings.from_config(config), ConceptsSettings.from_config(config)
    decision_inputs(_NO_STATE, config, ds, concepts, rep_stage_hash="sha256:rep")
    assert (seen["routing_probe"] is None) is not enabled
