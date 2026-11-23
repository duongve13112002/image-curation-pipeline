"""The approval gate sees all values from the real profile loader."""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from curation.profile import load_profile
from curation.profile.config import to_json_data

ROOT = Path(__file__).resolve().parents[2]


def test_gate_with_real_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = ROOT / "tools" / "agent-workflow"
    monkeypatch.syspath_prepend(str(tool))
    spec = importlib.util.spec_from_file_location("approval_gate_adapter_test", tool / "run_approval_gate.py")
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = gate
    spec.loader.exec_module(gate)
    binding = gate.project_config.load(ROOT)
    assert binding.runtime_config_module == "curation.profile.approval"
    assert binding.runtime_config_loader == "load_runtime_settings"
    profile = tmp_path / "overlay.yaml"
    parent = Path(os.path.relpath(ROOT / "configs/curation.dev.smoke.yaml", tmp_path)).as_posix()
    profile.write_text(f"extends: {parent}\nstorage:\n  read:\n    parallel_reads: 5\n", encoding="utf-8")
    relative = profile.relative_to(ROOT).as_posix()
    args = ["--project-root", str(ROOT), "--approvals-dir", str(tmp_path / "approvals")]
    assert gate.main([*args, "record", "--run", "test", "--profile", relative, "--approved-by", "test"]) == 0
    manifest = json.loads((tmp_path / "approvals" / "test.json").read_text(encoding="utf-8"))
    assert manifest["values"] == gate.flatten(to_json_data(load_profile(profile, project_root=ROOT).values))
    assert gate.main([*args, "check", "--run", "test", "--profile", relative]) == 0
    profile.write_text(f"extends: {parent}\nstorage:\n  read:\n    parallel_reads: 6\n", encoding="utf-8")
    assert gate.main([*args, "check", "--run", "test", "--profile", relative]) == 1
    assert "/storage/read/parallel_reads" in capsys.readouterr().out
    profile.unlink()
    assert gate.main([*args, "check", "--run", "test", "--profile", relative]) == 2
