"""Production-origin blocks must never use the dev provenance exception."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from curation.profile import ProfileError, load_profile
from curation.profile.load import (
    PRODUCTION_FIT_OPERATIONAL_KEYS,
    production_fit_key_class,
    production_fit_profile_hash,
)
from curation.profile.problems import Ctx
from curation.profile.rules import _evidence_problems, _production_use


@pytest.mark.parametrize(
    ("profile_purpose", "overlay_purpose", "message"),
    [
        ("production", "smoke", "overlay"),
        ("smoke", "production", "overlay"),
    ],
)
def test_cli_purpose_refusal_names_overlay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    profile_purpose: str,
    overlay_purpose: str,
    message: str,
) -> None:
    from curation.fit import __main__ as cli

    class Config:
        values: dict[str, Any] = {}

        def __init__(self, purpose: str) -> None:
            self.purpose = purpose

        def get(self, key: str) -> str:
            assert key == "purpose"
            return self.purpose

    configurations = iter([Config(profile_purpose), Config(overlay_purpose)])
    monkeypatch.setattr(cli, "load_profile", lambda *args, **kwargs: next(configurations))
    result = cli.main(
        [
            "--profile",
            str(tmp_path / "profile.yaml"),
            "--project-root",
            str(tmp_path),
            "--run-id",
            "r",
            "--overlay",
            str(tmp_path / "overlay.yaml"),
            "--scenario",
            "s",
        ]
    )
    assert result == 2
    error = capsys.readouterr().err
    assert message in error and "overlay.yaml" in error


def test_production_origin_rejects_dev_production_use(tmp_path: Path) -> None:
    ctx = Ctx()
    _production_use(
        {"purpose": "production"},
        ctx,
        tmp_path,
        {"origin": "production"},
        {"source_overlay": "configs/dev.yaml"},
    )
    assert any(p.path == "fitted.production_use" for p in ctx.problems)


def test_production_evidence_checks_report_digest_and_adopted_status(tmp_path: Path) -> None:
    report = tmp_path / "fit_evidence.md"
    key = "filters.min_side.flag_below"
    profile_hash = production_fit_profile_hash({"filters": {"min_side": {"flag_below": 42}}})
    report.write_text(
        "- Production profile input hash: "
        + profile_hash
        + "\n- Production overlay input hash: "
        + profile_hash
        + "\n- Production provenance digests: sha256:"
        + "a" * 64
        + "\n",
        encoding="utf-8",
    )
    record = {
        "origin": "production",
        "values": {key: 42},
        "production_profile_hash": profile_hash,
        "production_overlay_hash": profile_hash,
        "report_sha256": "sha256:" + hashlib.sha256(report.read_bytes()).hexdigest(),
        "info": {"production_provenance_digests": ["sha256:" + "a" * 64]},
        "results": [{"status": "fitted", "values": {key: 42}}],
    }
    record_path = tmp_path / "fit_result.json"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    values = {"filters": {"min_side": {"flag_below": 42}}}
    assert not _evidence_problems(values, "production", [key], tmp_path, report.name)
    report.write_bytes(b"tampered")
    assert _evidence_problems(values, "production", [key], tmp_path, report.name)


def test_production_record_refuses_missing_provenance_and_unconfirmed_result(tmp_path: Path) -> None:
    report = tmp_path / "fit_evidence.md"
    report.write_bytes(b"report")
    key = "filters.min_side.flag_below"
    record = {
        "origin": "production",
        "values": {key: 42},
        "report_sha256": "sha256:" + hashlib.sha256(report.read_bytes()).hexdigest(),
        "info": {},
        "results": [{"status": "unconfirmed", "values": {key: 42}}],
    }
    (tmp_path / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    problems = _evidence_problems(
        {"filters": {"min_side": {"flag_below": 42}}}, "production", [key], tmp_path, report.name
    )
    assert any("provenance digests" in p for p in problems)
    assert any("status" in p for p in problems)


def test_production_writer_refuses_unbound_evidence_before_writing(tmp_path: Path) -> None:
    from curation.fit.errors import FitConfigError
    from curation.fit.evidence import write_report
    from fit_helpers import fit_settings

    with pytest.raises(FitConfigError, match="input hashes"):
        write_report(
            tmp_path / "evidence",
            tmp_path / "bulk",
            [],
            run_id="r",
            config_hash="sha256:test",
            settings=fit_settings(),
            info={},
            overlay="target",
            bulk="bulk",
            origin="production",
        )
    assert not (tmp_path / "evidence").exists()
    with pytest.raises(FitConfigError, match="provenance digests"):
        write_report(
            tmp_path / "evidence",
            tmp_path / "bulk",
            [],
            run_id="r",
            config_hash="sha256:test",
            settings=fit_settings(),
            info={},
            overlay="target",
            bulk="bulk",
            origin="production",
            production_profile_hash="sha256:" + "a" * 64,
            production_overlay_hash="sha256:" + "a" * 64,
        )
    assert not (tmp_path / "evidence").exists()


@pytest.mark.parametrize("raw", ['{"origin":"production","origin":"dev"}', "[" * 65 + "]" * 65])
def test_production_record_refuses_ambiguous_or_excessively_nested_json(tmp_path: Path, raw: str) -> None:
    report = tmp_path / "fit_evidence.md"
    report.write_bytes(b"report")
    (tmp_path / "fit_result.json").write_text(raw, encoding="utf-8")
    assert _evidence_problems({}, "production", [], tmp_path, report.name)


def test_production_overlay_loads_when_its_record_is_bound(project: Path, configs: Path) -> None:
    report = project / "production-evidence.md"
    report.write_bytes(b"production evidence")
    key = "filters.min_side.flag_below"
    record = {
        "origin": "production",
        "values": {key: 42},
        "report_sha256": "sha256:" + hashlib.sha256(report.read_bytes()).hexdigest(),
        "info": {"production_provenance_digests": ["sha256:" + "a" * 64]},
        "results": [{"status": "fitted", "values": {key: 42}}],
    }
    (project / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    overlay = configs / "production-test.yaml"
    header = (
        "schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n"
    )
    overlay.write_text(header, encoding="utf-8")
    profile_hash = production_fit_profile_hash(load_profile(overlay, project_root=project).values)
    report.write_text(
        "- Production profile input hash: "
        + profile_hash
        + "\n- Production overlay input hash: "
        + profile_hash
        + "\n- Production provenance digests: sha256:"
        + "a" * 64
        + "\n",
        encoding="utf-8",
    )
    record["report_sha256"] = "sha256:" + hashlib.sha256(report.read_bytes()).hexdigest()
    overlay.write_text(
        header + "filters:\n  min_side:\n    flag_below: 42\n"
        "fitted:\n  origin: production\n  evidence: [production-evidence.md]\n"
        f"  keys: [{key}]\n  records:\n  - evidence: production-evidence.md\n    keys: [{key}]\n",
        encoding="utf-8",
    )
    record["production_profile_hash"] = profile_hash
    record["production_overlay_hash"] = profile_hash
    (project / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    assert load_profile(overlay, project_root=project).get(key) == 42
    record["origin"] = "dev"
    (project / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ProfileError, match="fit record says 'dev'"):
        load_profile(overlay, project_root=project)


def test_production_writer_round_trips_its_record(project: Path, configs: Path) -> None:
    from curation.fit.evidence import write_report
    from curation.fit.overlay import MARKER, write_overlay
    from curation.fit.result import FITTED, FitResult
    from fit_helpers import fit_settings

    overlay = configs / "production-write.yaml"
    overlay.write_text(
        "schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n\n"
        + MARKER
        + "\n",
        encoding="utf-8",
    )
    key = "filters.min_side.flag_below"
    result = FitResult("technical.min_side", FITTED, "synthetic", values={key: 42})
    fit_profile = configs / "production-fit-profile.yaml"
    fit_profile.write_text(
        f"schema_version: 1\nextends: {overlay.name}\nruntime:\n  cpu_workers: 4\n"
        'input:\n  folder_mode:\n    keyword_separator: ":"\n',
        encoding="utf-8",
    )
    input_hash = production_fit_profile_hash(load_profile(fit_profile, project_root=project).values)
    target_hash = production_fit_profile_hash(load_profile(overlay, project_root=project).values)
    assert input_hash != target_hash
    evidence = project / "evidence" / "fit" / "production-test"
    bulk = project / "runs" / "fit" / "production-test"
    rel = "evidence/fit/production-test/fit_evidence.md"
    write_report(
        evidence,
        bulk,
        [result],
        run_id="production-test",
        config_hash="sha256:test",
        settings=fit_settings(),
        info={"production_provenance_digests": ["sha256:" + "a" * 64]},
        overlay="configs/production-write.yaml",
        bulk="runs/fit/production-test",
        origin="production",
        production_profile_hash=input_hash,
        production_overlay_hash=target_hash,
    )
    assert write_overlay(overlay, project, [result], [rel], origin="production") == {key: 42}
    assert load_profile(overlay, project_root=project).get(key) == 42
    assert load_profile(fit_profile, project_root=project).get(key) == 42
    operational = configs / "production-operations.yaml"
    operational.write_text(
        f"schema_version: 1\nextends: {fit_profile.name}\nruntime:\n  cpu_workers: 3\n"
        "decision:\n  run:\n    workers: 7\n",
        encoding="utf-8",
    )
    changed = load_profile(operational, project_root=project)
    assert changed.get("runtime.cpu_workers") == 3
    assert changed.get("decision.run.workers") == 7
    assert production_fit_profile_hash(changed.values) == input_hash
    assert any(
        "profile hash" in p.message
        for p in load_profile(overlay, project_root=project).check_mode("score", project)
    )
    with pytest.raises(ProfileError, match="profile hash"):
        load_profile(overlay, project_root=project, mode="score")
    from curation.export import ExportConfigError, ExportSettings

    with pytest.raises(ExportConfigError, match="profile hash"):
        ExportSettings.from_config(load_profile(overlay, project_root=project), project)
    from curation.fit.errors import FitError
    from curation.fit.run import run_fit

    with pytest.raises(FitError, match="profile hash"):
        run_fit(
            None,
            load_profile(overlay, project_root=project),
            fit_settings(),
            ["crawl"],
            project_root=project,
            run_id="foreign-profile",
            overlay=overlay,
            production=True,
        )
    record_path = evidence / "fit_result.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["production_profile_hash"] == production_fit_profile_hash(
        load_profile(fit_profile, project_root=project).values
    )
    other = configs / "production-other-input.yaml"
    other.write_text(
        f"schema_version: 1\nextends: {overlay.name}\ninput:\n  folder_mode:\n    keyword_separator: ';'\n",
        encoding="utf-8",
    )
    with pytest.raises(ProfileError, match="clear the generated region.*rerun the production fit"):
        load_profile(other, project_root=project)
    record["info"]["production_provenance_digests"] = ["sha256:" + "b" * 64]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ProfileError, match="does not bind"):
        load_profile(overlay, project_root=project)
    record["info"]["production_provenance_digests"] = ["sha256:" + "a" * 64]
    record["production_profile_hash"] = "sha256:" + "b" * 64
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ProfileError, match="profile hash"):
        load_profile(overlay, project_root=project)
    del record["production_profile_hash"]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ProfileError, match="profile hash"):
        load_profile(overlay, project_root=project)


def test_production_hash_classifies_every_profile_leaf(project: Path, configs: Path) -> None:
    from curation.profile.reads import UNHASHED_CLOCKS, iter_leaves

    config = load_profile(configs / "curation.server.proposal.yaml", project_root=project)
    classes = {path: production_fit_key_class(path) for path, _ in iter_leaves(config.values)}
    assert classes and set(classes.values()) == {"operational", "result"}
    assert classes["runtime.cpu_workers"] == "operational"
    assert classes["decision.run.workers"] == "operational"
    assert classes["integrity.worker_start_timeout_s"] == "operational"
    assert all(production_fit_key_class(path) == "operational" for path in UNHASHED_CLOCKS)
    assert classes["input.folder_mode.keyword_separator"] == "result"
    assert production_fit_key_class("future.unclassified_setting") == "result"


def test_every_operational_leaf_is_excluded_from_production_fit_hash() -> None:
    def branch(path: str, value: int) -> dict[str, Any]:
        node: Any = value
        for part in reversed(path.split(".")):
            node = {part: node}
        return node

    for path in PRODUCTION_FIT_OPERATIONAL_KEYS:
        assert production_fit_profile_hash(branch(path, 1)) == production_fit_profile_hash(branch(path, 2)), (
            path
        )
    assert production_fit_profile_hash({"future": {"key": 1}}) != production_fit_profile_hash(
        {"future": {"key": 2}}
    )


def test_operational_leaves_still_refuse_invalid_values(project: Path, configs: Path) -> None:
    profile = configs / "invalid-operations.yaml"
    for path in PRODUCTION_FIT_OPERATIONAL_KEYS:
        node: Any = None
        for part in reversed(path.split(".")):
            node = {part: node}
        profile.write_text(
            yaml.safe_dump({"schema_version": 1, "extends": "curation.server.proposal.yaml", **node}),
            encoding="utf-8",
        )
        with pytest.raises(ProfileError) as caught:
            load_profile(profile, project_root=project)
        assert path in str(caught.value), path


def test_one_sided_vlm_pool_keeps_sentinel_and_reports_reason(project: Path, configs: Path) -> None:
    from cal_helpers import ROLES, cal_settings, vlm_world

    from curation.fit.evidence import write_report
    from curation.fit.overlay import MARKER, write_overlay
    from curation.fit.vlm import fit_vlm
    from fit_helpers import fit_settings

    overlay = configs / "one-sided-production.yaml"
    overlay.write_text(
        "schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n\n"
        + MARKER
        + "\n",
        encoding="utf-8",
    )
    before = load_profile(overlay, project_root=project).get("decision.vlm_present_p_min")
    assert before.name == "fit_from_gt"
    results = fit_vlm(cal_settings(router=False), [row for row in vlm_world() if row.label], ROLES, {})
    evidence = project / "evidence" / "fit" / "one-sided"
    write_report(
        evidence,
        project / "runs" / "fit" / "one-sided",
        results,
        run_id="one-sided",
        config_hash="sha256:test",
        settings=fit_settings(),
        info={"production_provenance_digests": ["sha256:" + "a" * 64]},
        overlay="configs/one-sided-production.yaml",
        bulk="runs/fit/one-sided",
        origin="production",
        production_profile_hash=production_fit_profile_hash(
            load_profile(overlay, project_root=project).values
        ),
        production_overlay_hash=production_fit_profile_hash(
            load_profile(overlay, project_root=project).values
        ),
    )
    write_overlay(overlay, project, results, ["evidence/fit/one-sided/fit_evidence.md"], origin="production")
    assert load_profile(overlay, project_root=project).get("decision.vlm_present_p_min") == before
    report = (evidence / "fit_evidence.md").read_text(encoding="utf-8")
    assert "no key has an entry" in report and "absent labelled pairs" in report


def test_production_digest_invalidates_fit_shards(project: Path) -> None:
    from test_fit_run import fit_settings, world

    from curation.fit.run import run_experiments
    from fit_helpers import fit_open_store

    store = fit_open_store(project)
    try:
        inputs = world()
        inputs.info["production_provenance_digests"] = ["sha256:" + "a" * 64]
        run_experiments(store, fit_settings(), inputs)
        assert sorted(run_experiments(store, fit_settings(), inputs)[1]) == ["dedup", "health", "technical"]
        inputs.info["production_provenance_digests"] = ["sha256:" + "b" * 64]
        assert run_experiments(store, fit_settings(), inputs)[1] == []
    finally:
        store.close("run-1")


def test_production_cannot_overwrite_dev_fit_evidence(tmp_path: Path) -> None:
    from curation.fit.errors import FitError
    from curation.fit.run import check_production_evidence_target

    evidence = tmp_path / "evidence" / "fit" / "used"
    evidence.mkdir(parents=True)
    (evidence / "fit_result.json").write_text('{"origin":"dev"}', encoding="utf-8")
    with pytest.raises(FitError, match="will not replace dev"):
        check_production_evidence_target(tmp_path, "evidence/fit", "used")


def test_production_fit_rejects_overlay_outside_project(tmp_path: Path) -> None:
    from test_fit_run import StubConfig, fit_settings

    from curation.fit.errors import FitError
    from curation.fit.run import run_fit

    project = tmp_path / "project"
    project.mkdir()
    store: Any = None
    with pytest.raises(FitError, match="outside the project root"):
        run_fit(
            store,
            StubConfig(),
            fit_settings(),
            ["crawl"],
            project_root=project,
            run_id="run",
            overlay=tmp_path / "outside.yaml",
            production=True,
        )


def test_smoke_child_of_production_cannot_run_production_fit(project: Path, configs: Path) -> None:
    from test_fit_run import fit_settings

    from curation.fit.errors import FitError
    from curation.fit.run import run_fit

    overlay = configs / "smoke-child.yaml"
    overlay.write_text(
        "schema_version: 1\nextends: curation.dev.example.yaml\npurpose: smoke\n"
        "filters:\n  aspect:\n    flag_above: 3.0\n",
        encoding="utf-8",
    )
    config = load_profile(overlay, project_root=project)
    assert config.get("purpose") == "smoke"
    assert config.get("filters.aspect.flag_above") == 3.0
    with pytest.raises(FitError, match="production fit requires a production profile"):
        run_fit(
            None,
            config,
            fit_settings(),
            ["crawl"],
            project_root=project,
            run_id="r",
            overlay=overlay,
            production=True,
        )


def test_production_fit_round_trip_with_synthetic_input_double(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_fit_run import fit_settings, world

    from curation.fit import run as fit_run
    from curation.fit.inputs import FitInputs
    from curation.fit.overlay import MARKER
    from fit_helpers import fit_open_store

    overlay = configs / "production-run.yaml"
    overlay.write_text(
        "schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n\n"
        + MARKER
        + "\n",
        encoding="utf-8",
    )
    data = world()
    data = FitInputs(data.gold_images, None, None, data.info)
    monkeypatch.setattr(fit_run, "production_provenance", lambda *args: ("sha256:" + "a" * 64,))
    monkeypatch.setattr(fit_run, "load_inputs", lambda *args, **kwargs: data)
    store = fit_open_store(project)
    try:
        result = fit_run.run_fit(
            store,
            load_profile(overlay, project_root=project),
            fit_settings(),
            ["crawl"],
            project_root=project,
            run_id="production-test",
            overlay=overlay,
            production=True,
        )
        assert result.overlay_values
        assert load_profile(overlay, project_root=project).get("fitted.origin") == "production"
    finally:
        store.close("run-1")
