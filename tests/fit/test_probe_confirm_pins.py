"""T-032 Part 3 (RV2-4): the legacy probe fit (`fit.probe_confirm.rule: precision`) keeps its bytes.

The digests below were recorded on the bytes BEFORE any Part 3 source edit (head `d000ed3a`, worktree t032): the
legacy CLI `curation.fit.probe.main` on a fixed synthetic world with fixed `--profile`, `--labels`, `--run-id` and
report root, and the probe-on profile identity of the shipped e2elarge profile. The store reads are replaced by the
synthetic rows (labelled double: this pins the writer, not the reader). The calibrator embeds the report path, whose
separator is the platform's, and an inner sha256 over that body, so the calibrator is pinned through its posix form."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from test_probe_fit import world

import curation.fit.probe as fit_probe_module
from curation.profile import Config, FrozenDict, load_profile, thaw
from curation.profile.reads import stage_view

REPO = Path(__file__).resolve().parents[2]
E2E = "configs/curation.dev.e2elarge.yaml"
RUN_ID = "pin-run"

# recorded at d000ed3a before any Part 3 edit (the first run of this file; tasks/active/T-032.md Part 3 build B1)
# LF bytes on every OS (T-CIFIX-1129: the earlier pins were Windows CRLF text-mode bytes; these equal the ubuntu CI
# values of run 46198913774)
# T-AF-18 (F-036 / RV1-02..04): `probe_fit.json` adds `origin`, `profile_config_hash`, `labels_sha256`,
# `embedding_model` and canonical `sha256`; `probe_overlay.yaml` emits the anchor-free `fitted` provenance block
# and evidence sha256 header. `PIN_CALIBRATOR_POSIX`, `PIN_CONFIG_HASH`, and `PIN_STAGE_INPUTS` did not move.
# Clipstral (890d6ed1) adds profile model entries; T-AF-18 binds the report to that profile hash.
# T-AF-25: gpu_scratch_gb moves the profile hash embedded in the fit report and overlay.
# T-AF-26 (merged on top): the five ONNX inter-op thread fields change profile identity embedded in fit evidence.
# T-ANCHORWRITE + T-AF-23b: `storage.posix.filesystems` and the admission budgets move the embedded profile hash
# (was 7bdb6b3c... and 841748f6...); the calibrator did not move.
# T-APPLYSTOP (`apply.teardown_timeout_s`) and T-S2OVERLAP (`gpu_pass.cpu_head_workers`) move the embedded profile
# hash only (was 288d717d... and 021605d7...; each key alone gave 6086d16e.../c240513c... and 620a3956.../bddf155d...);
# the calibrator did not move.
# A5 language evaluation changes the whole-profile identity embedded in fit and overlay; stage inputs stay pinned.
_PROFILE_PINS = json.loads((REPO / "tests/pins/profile_hashes.json").read_text(encoding="utf-8"))
PIN_FIT_JSON = _PROFILE_PINS["probe_fit"]
PIN_OVERLAY = _PROFILE_PINS["probe_overlay"]
PIN_CALIBRATOR_POSIX = "sha256:602fbad4f7b333bb1b8149b15e0e7dc99ddc535ac587a088f67132b8b62b32ad"
# re-measured after the merge of main `6e04c563`. The d000ed3a values were `04a9de4c...` and `e84a893b...`. The same
# probe-on profile with main's identity changes undone (T-VLMCAL keys removed, decision 480 credential name restored)
# gives exactly those values again (tasks/active/T-032.md, "D1 build, step 2"), so the move is main's alone.
# T-KWFIX re-pin (was 27c5ab30... and 3f5bc741...): the new fit-only key `fit.calibration.isotonic_min_block_rows` moves
# the whole-profile hash and the FIT stage view (`fit.**` is read by FIT alone); no S0-S9 stage view moves.
# Merge of main a804c232 into T-GPUSTART (was e1bbb953... on main): the four GPU worker lifecycle keys
# (`reads.UNHASHED_CLOCKS`) move the whole-profile hash only; PIN_STAGE_INPUTS is unchanged
# T-KWREFIT re-pin (was 4034b272... and c03998f3...): the new fit-only key `fit.vlm_label_exclusions` moves the whole-profile
# hash and the FIT stage view; the same profile with only that key removed gives the old values (.tmp/T-KWREFIT/pins.py)
# T-AF-15: the S4 reservation changes the full profile and S4 stage-input identities (merged on top of T-AF-06).
# T-AF-19 (merged on top of T-AF-15): the confirmation reservation keys move both identities again.
# T-AF-02 (merged on top of T-AF-10): `storage.claim_lease_s` (an unhashed operational clock) moves the whole-profile
# hash only; PIN_STAGE_INPUTS did not move.
# T-AF-08 (merged on top of T-AF-02): the example doubt action and representative priority move both identities.
# T-AF-26 (merged on top of T-AF-25): the five ONNX inter-op thread fields also change the S2/S3 inputs.
# T-ANCHORWRITE + T-AF-23b: whole-profile hash only (was 79f08b49...); PIN_STAGE_INPUTS did not move.
# T-APPLYSTOP (`apply.teardown_timeout_s`, an unhashed clock) and T-S2OVERLAP (`gpu_pass.cpu_head_workers`,
# `reads.UNHASHED_RESOURCES`) move the whole-profile hash only (was f23e5a67...); PIN_STAGE_INPUTS did not move.
PIN_CONFIG_HASH = _PROFILE_PINS["probe_config"]
# T-AF-06: disabled context generator inputs no longer belong to S3.
PIN_STAGE_INPUTS = (
    "sha256:12ba4aabe4ac3aea6dcb8fd60bf71850251b47c02c8b9be06002ecb567dd5edc"  # T-AF-25, T-AF-26
)


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _with(config: Config, **keys: Any) -> Config:
    data = thaw(config.values)
    for dotted, value in keys.items():
        *head, last = dotted.split("__")
        cur = data
        for part in head:
            cur = cur.setdefault(part, {})
        cur[last] = value
    return replace(config, values=FrozenDict(data))


def probe_on() -> Config:
    """The shipped e2elarge profile with the probe on and use B fitted (arm (a) values): the calibrator is required."""
    return _with(
        load_profile(REPO / E2E, project_root=REPO),
        concepts__probe__enabled=True,
        decision__probe__doubt_p_max__healthy=0.8783049174225087,
        decision__probe__doubt_p_max__unhealthy=0.777448370378961,
    )


def stage_inputs_digest(config: Config) -> str:
    inputs = config.stage_hash_inputs()
    return _sha(json.dumps({k: _sha(v) for k, v in sorted(inputs.items())}, sort_keys=True).encode("ascii"))


class _Store:
    backend = None

    def close(self, *_: Any) -> None:
        return None


def run_legacy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: Config) -> dict[str, bytes]:
    """`curation.fit.probe.main` with `--write-artifact`, its reads replaced by the synthetic world."""
    monkeypatch.chdir(tmp_path)
    config = _with(config, fit__report_root="reports", storage__data_root="data")
    written: dict[str, bytes] = {}
    import curation.profile.load as load_mod
    import curation.storage as storage_mod
    import curation.storage.base as base_mod

    monkeypatch.setattr(load_mod, "load_profile", lambda *_a, **_k: config)
    monkeypatch.setattr(storage_mod.Storage, "open_read_only", staticmethod(lambda *_a, **_k: _Store()))
    monkeypatch.setattr(storage_mod.Storage, "open", staticmethod(lambda *_a, **_k: _Store()))
    monkeypatch.setattr(base_mod, "write_bytes", lambda _b, key, data: written.__setitem__(key, data))
    monkeypatch.setattr(fit_probe_module, "collect_rows", lambda *_a, **_k: world(n=300, gap=1.0))
    monkeypatch.setattr(fit_probe_module, "_model_id", lambda *_a, **_k: "model@rev:pin")
    labels = tmp_path / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}), labels
    )
    argv = ["--profile", "cal.yaml", "--labels", "labels.parquet", "--run-id", RUN_ID, "--write-artifact"]
    assert fit_probe_module.main(argv) == 0
    out = tmp_path / "reports" / RUN_ID
    (key,) = written
    return {
        "fit": (out / "probe_fit.json").read_bytes(),
        "overlay": (out / "probe_overlay.yaml").read_bytes(),
        "calibrator": written[key],
    }


def posix_calibrator(data: bytes) -> bytes:
    """The calibrator bytes as written, with only the report path in posix form and the inner sha256 recomputed by the
    writer's own rule (`body_sha256`); the written body must verify first."""
    from curation.router.artifact import body_sha256

    doc = json.loads(data)
    assert doc["sha256"] == body_sha256(doc)
    assert json.dumps(doc, sort_keys=True).encode("utf-8") == data
    doc["evidence"]["report"] = doc["evidence"]["report"].replace("\\", "/")
    doc["sha256"] = body_sha256(doc)
    return json.dumps(doc, sort_keys=True).encode("utf-8")


def test_legacy_precision_fit_bytes_are_pinned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = run_legacy(tmp_path, monkeypatch, probe_on())
    got = {
        "fit": _sha(out["fit"]),
        "overlay": _sha(out["overlay"]),
        "calibrator": _sha(posix_calibrator(out["calibrator"])),
    }
    assert got == {"fit": PIN_FIT_JSON, "overlay": PIN_OVERLAY, "calibrator": PIN_CALIBRATOR_POSIX}


def test_probe_on_profile_identity_is_pinned() -> None:
    config = probe_on()
    assert "input.folder_mode.create_context.max_calls" not in stage_view(config.values, "S3")
    enabled = _with(config, input__folder_mode__create_context__enabled=True)
    assert "input.folder_mode.create_context.max_calls" in stage_view(enabled.values, "S3")
    assert (config.config_hash(), stage_inputs_digest(config)) == (PIN_CONFIG_HASH, PIN_STAGE_INPUTS)
    assert _with(config, apply__spool_unlink_timeout_s=11).config_hash() != PIN_CONFIG_HASH


def test_probe_fit_pins_move_with_a_profile_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    changed = _with(probe_on(), apply__spool_unlink_timeout_s=11)
    out = run_legacy(tmp_path, monkeypatch, changed)
    assert _sha(out["fit"]) != PIN_FIT_JSON
    assert _sha(out["overlay"]) != PIN_OVERLAY
