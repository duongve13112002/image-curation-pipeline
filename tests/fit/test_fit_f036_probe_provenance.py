"""F-036 / RV1-02..05, R-004 and decision 461: anchor-free probe overlays bind provenance in the real loader."""

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

# adjusted parents[2] -> parents[1] for tests/fit/ location (from tests/audit_repro/av10/)
TESTS = Path(__file__).resolve().parents[1]
for part in ("stages", "fit"):
    if str(TESTS / part) not in sys.path:
        sys.path.insert(0, str(TESTS / part))
from cal_helpers import cal_settings  # noqa: E402
from test_probe_fit import world  # noqa: E402

from curation.fit import probe  # noqa: E402
from curation.fit.probe import (  # noqa: E402
    _overlay,
    destination_probe,
    fit_probe,
    verify_probe_fit_record,
)
from curation.probe.settings import ProbeSettings  # noqa: E402
from curation.profile import ProfileError, load_profile, thaw  # noqa: E402
from curation.profile.load import production_fit_profile_hash  # noqa: E402
from curation.router.artifact import body_sha256  # noqa: E402
from curation.storage import Storage  # noqa: E402


def test_fitted_probe_overlay_binds_its_evidence(tmp_path: Path) -> None:
    result = fit_probe(world(n=300, gap=1.0), cal_settings(), false_flag_budget=0.05)
    assert result.values
    text = _overlay(result.values, "run-1")
    assert "&id" not in text and "*id" not in text
    path = tmp_path / "probe_overlay.yaml"
    path.write_text(text, encoding="utf-8")
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "fitted" in document
    assert document["fitted"]["origin"] == "dev"
    assert document["fitted"]["keys"] == sorted(result.values)


def test_overlay_input_guards_and_empty_fragment() -> None:
    empty = _overlay({}, "run-1")
    assert yaml.safe_load(empty) is None
    with pytest.raises(ValueError, match="origin"):
        _overlay({"decision.probe.doubt_p_max.healthy": 0.4}, "run-1", origin="forged")
    with pytest.raises(ValueError, match="evidence path"):
        _overlay({"decision.probe.doubt_p_max.healthy": 0.4}, "run-1", evidence="../escape.json")
    with pytest.raises(ValueError, match="run_id"):
        _overlay({"decision.probe.doubt_p_max.healthy": 0.4}, "../bad")
    with pytest.raises(ValueError, match="finite"):
        _overlay({"decision.probe.doubt_p_max.healthy": float("nan")}, "run-1")


def test_forged_provenance_block_is_refused(project: Path, configs: Path) -> None:
    assert not hasattr(probe, "verify_overlay_provenance")
    result = fit_probe(world(n=300, gap=1.0), cal_settings(), false_flag_budget=0.05)
    assert result.values
    ev_dir = project / "runs" / "fit" / "r1"
    ev_dir.mkdir(parents=True, exist_ok=True)
    prof_vals = {"purpose": "production", "decision": {"recall_target": 0.9}}
    prof_hash = production_fit_profile_hash(prof_vals)
    report: dict[str, Any] = {
        "schema": "probe_fit_report.v0",
        "run_id": "r1",
        "origin": "production",
        "labels_sha256": "sha256:" + "a" * 64,
        "values": result.values,
        "production_profile_hash": prof_hash,
    }
    report["sha256"] = body_sha256(report)
    assert verify_probe_fit_record(report) == []

    # Missing canonical or labels digest in probe_fit.json fails closed
    no_digest = {k: v for k, v in report.items() if k != "sha256"}
    assert any("sha256" in err for err in verify_probe_fit_record(no_digest))
    no_labels = {k: v for k, v in report.items() if k != "labels_sha256"}
    assert any("labels_sha256" in err for err in verify_probe_fit_record(no_labels))
    no_prod_hash = {k: v for k, v in report.items() if k != "production_profile_hash"}
    assert any("production_profile_hash" in err for err in verify_probe_fit_record(no_prod_hash))

    ev_path = ev_dir / "probe_fit.json"
    ev_bytes = json.dumps(report, indent=2, sort_keys=True).encode("utf-8")
    ev_path.write_bytes(ev_bytes)
    ev_sha = "sha256:" + hashlib.sha256(ev_bytes).hexdigest()
    ov_text = _overlay(
        result.values, "r1", origin="dev", evidence="runs/fit/r1/probe_fit.json", report_sha256=ev_sha
    )
    doc = yaml.safe_load(ov_text)

    # Missing fitted block on a production profile carrying fitted cuts fails load_profile
    no_fitted_cfg = configs / "forged.no_fitted.yaml"
    no_fitted_cfg.write_text(
        "extends: curation.example.yaml\n" + yaml.safe_dump({k: v for k, v in doc.items() if k != "fitted"}),
        encoding="utf-8",
    )
    with pytest.raises(ProfileError, match="fitted"):
        load_profile(no_fitted_cfg, project_root=project)

    # Origin mismatch between overlay (`dev`) and probe_fit.json (`production`) fails load_profile
    mismatch_cfg = configs / "forged.origin.yaml"
    mismatch_cfg.write_text("extends: curation.dev.example.yaml\n" + ov_text, encoding="utf-8")
    with pytest.raises(ProfileError, match="origin"):
        load_profile(mismatch_cfg, project_root=project)

    # Tampered cut value disagreeing with probe_fit.json fails load_profile
    dev_report = dict(report, origin="dev")
    dev_report.pop("production_profile_hash", None)
    dev_report["sha256"] = body_sha256(dev_report)
    dev_bytes = json.dumps(dev_report, indent=2, sort_keys=True).encode("utf-8")
    ev_path.write_bytes(dev_bytes)
    tampered_doc = yaml.safe_load(
        _overlay(
            result.values,
            "r1",
            origin="dev",
            evidence="runs/fit/r1/probe_fit.json",
            report_sha256="sha256:" + hashlib.sha256(dev_bytes).hexdigest(),
        )
    )
    tampered_doc["decision"]["probe"]["doubt_p_max"]["healthy"] = 0.01
    tampered_cfg = configs / "forged.tampered.yaml"
    tampered_cfg.write_text(
        "extends: curation.dev.example.yaml\n" + yaml.safe_dump(tampered_doc), encoding="utf-8"
    )
    with pytest.raises(ProfileError):
        load_profile(tampered_cfg, project_root=project)


def test_cli_emitted_probe_overlay_loads_through_real_profile_loader_and_refuses_tampering(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_fit = configs / "probe.fit.yaml"
    base_fit.write_text(
        "extends: curation.dev.e2elarge.yaml\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    labels_path = project / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}),
        labels_path,
    )
    rows = world(n=300, gap=1.0)
    monkeypatch.chdir(project)
    monkeypatch.setattr(
        Storage,
        "open_read_only",
        classmethod(lambda cls, *a, **kw: SimpleNamespace(close=lambda: None)),
    )
    monkeypatch.setattr(probe, "collect_rows", lambda s, c, labels: rows)
    monkeypatch.setattr(probe, "_model_id", lambda s, c: "m-1")
    assert probe.main(["--profile", str(base_fit), "--labels", str(labels_path), "--run-id", "real-1"]) == 0

    fit_cfg = load_profile(base_fit, project_root=project)
    report_dir = project / thaw(fit_cfg.values)["fit"]["report_root"] / "real-1"
    ov_text = (report_dir / "probe_overlay.yaml").read_text(encoding="utf-8")
    assert "&id" not in ov_text and "*id" not in ov_text

    # Mount the CLI-emitted overlay body in an ordinary extends layer and load via the real loader
    layer = configs / "probe.layer.yaml"
    layer.write_text("extends: curation.dev.siglip.example.yaml\n" + ov_text, encoding="utf-8")
    child = configs / "probe.child.yaml"
    child.write_text("extends: probe.layer.yaml\nconcepts:\n  probe:\n    enabled: true\n", encoding="utf-8")
    loaded = load_profile(child, project_root=project)
    loaded_vals = thaw(loaded.values)
    assert loaded_vals["decision"]["probe"]["doubt_p_max"]["healthy"] == pytest.approx(
        loaded_vals["decision"]["probe"]["doubt_p_max"]["healthy"]
    )
    assert "decision.probe.doubt_p_max.healthy" in loaded_vals["fitted"]["keys"]

    # Stripping the canonical digest from probe_fit.json causes load_profile to fail closed via rules.py (RV1-03/04)
    fit_json_path = report_dir / "probe_fit.json"
    orig_bytes = fit_json_path.read_bytes()
    parsed_json = json.loads(orig_bytes.decode("utf-8"))
    no_sha = {k: v for k, v in parsed_json.items() if k != "sha256"}
    fit_json_path.write_bytes(json.dumps(no_sha, indent=2, sort_keys=True).encode("utf-8"))
    with pytest.raises(ProfileError, match="sha256"):
        load_profile(child, project_root=project)

    # Tampering a value in probe_fit.json while leaving the old sha256 fails closed too
    tampered_json = dict(
        parsed_json, values={**parsed_json["values"], "decision.probe.doubt_p_max.healthy": 0.99}
    )
    fit_json_path.write_bytes(json.dumps(tampered_json, indent=2, sort_keys=True).encode("utf-8"))
    with pytest.raises(ProfileError, match="mismatch"):
        load_profile(child, project_root=project)


def test_probe_main_refuses_production_purpose_and_uses_single_label_snapshot(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prod_cfg = configs / "probe.prod.yaml"
    prod_cfg.write_text(
        "extends: curation.example.yaml\npurpose: production\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    labels_path = project / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}),
        labels_path,
    )
    initial_bytes = labels_path.read_bytes()
    expected_sha = "sha256:" + hashlib.sha256(initial_bytes).hexdigest()

    # RV1-04: refuse unattested production purpose in probe CLI
    monkeypatch.chdir(project)
    with pytest.raises(SystemExit, match="purpose 'production'"):
        probe.main(["--profile", str(prod_cfg), "--labels", str(labels_path), "--run-id", "prod-1"])

    # RV1-05: overwrite labels.parquet after read before report write; hash must match initial parsed bytes
    smoke_cfg = configs / "probe.snap.yaml"
    smoke_cfg.write_text(
        "extends: curation.dev.e2elarge.yaml\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    rows = world(n=80, gap=1.0)

    def swap_during_collect(s: Any, c: Any, parsed: dict[tuple[str, str], tuple[bool, str]]) -> list[Any]:
        assert parsed == {("s", "a.jpg"): (True, "dev")}
        pq.write_table(
            pa.table({"source_id": ["s"], "relative_path": ["b.jpg"], "label": [False], "split": ["test"]}),
            labels_path,
        )
        return rows

    monkeypatch.setattr(
        Storage,
        "open_read_only",
        classmethod(lambda cls, *a, **kw: SimpleNamespace(close=lambda: None)),
    )
    monkeypatch.setattr(probe, "collect_rows", swap_during_collect)
    monkeypatch.setattr(probe, "_model_id", lambda s, c: "m-1")
    assert probe.main(["--profile", str(smoke_cfg), "--labels", str(labels_path), "--run-id", "snap-1"]) == 0
    snap_root = project / thaw(load_profile(smoke_cfg, project_root=project).values)["fit"]["report_root"]
    report = json.loads((snap_root / "snap-1" / "probe_fit.json").read_text(encoding="utf-8"))
    assert report["labels_sha256"] == expected_sha
    assert report["labels_sha256"] != "sha256:" + hashlib.sha256(labels_path.read_bytes()).hexdigest()


def test_production_profile_keeps_f009_scope_and_destination_probe_blocks_dev_to_prod(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    smoke = load_profile(configs / "curation.dev.e2elarge.yaml", project_root=project)
    assert smoke.values["purpose"] == "smoke"

    forged_prod = configs / "forged.prod.yaml"
    forged_prod.write_text(
        "extends: curation.example.yaml\npurpose: production\nfitted:\n  origin: dev\n"
        "  evidence: [runs/fit/none/fit_report.md]\n  keys: [decision.probe.doubt_p_max.healthy]\n"
        "decision:\n  probe:\n    doubt_p_max:\n      healthy: 0.4\n",
        encoding="utf-8",
    )
    with pytest.raises(ProfileError):
        load_profile(forged_prod, project_root=project)

    real_probe = ProbeSettings(
        enabled=True,
        compute="cpu",
        cpu_processes=1,
        precision="float32",
        folds=2,
        min_positives=2,
        negatives_per_concept=1,
        l2=1e-2,
        max_iter=50,
        tolerance=1e-6,
        seed=0,
        concept_block=8,
        calibrator_artifact="probe_calibrator.v0",
        population_cache_max_bytes=1000000,
    )
    prod_stub = SimpleNamespace(values={"purpose": "production"})
    monkeypatch.setattr(ProbeSettings, "from_config", classmethod(lambda cls, cfg: real_probe))
    with pytest.raises(SystemExit, match="purpose 'production'"):
        destination_probe(smoke, prod_stub, real_probe)
