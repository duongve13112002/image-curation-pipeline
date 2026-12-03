"""Production ingestion CLI using a real synthetic source, manifest and storage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.fit import inputs as fit_inputs
from curation.fit.errors import FitInputError
from curation.ground_truth.__main__ import main
from curation.ground_truth.build import build_context
from curation.ground_truth.config import GroundTruthSettings
from curation.ground_truth.errors import GroundTruthError
from curation.ground_truth.gold import scan_gold
from curation.ground_truth.hooks import load_scenario
from curation.ground_truth.production_provenance import parse_manifest
from curation.profile import load_profile
from curation.storage import Storage, StorageSettings


def test_manifest_to_calibration_overlay_resumes_after_interruption(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for folder_name, color in (("one", "red"), ("two", "blue")):
        image_path = project / "crawl" / folder_name / "a.png"
        image_path.parent.mkdir(parents=True)
        Image.new("RGB", (4, 4), color).save(image_path)
    profile = configs / "production-import-test.yaml"
    profile.write_text(
        "schema_version: 1\nextends: curation.dev.example.yaml\n"
        "input:\n  sources:\n  - {id: crawl, root: crawl, mode: folder, concept_csv: auto, info_root: null}\n"
        "runtime: {teardown_timeout_s: 5}\n"
        "storage:\n  map_timeout_s: 30\n  claim_lease_s: 3600\n  posix: {replace_retries: {max: 6, backoff_s: 0.02}}\n"
        "  scratch: {tier: node_local, path: scratch, max_gb: 1, evict: lru, one_writer_per_file: true, claim_stale_s: 5, claim_poll_s: 1}\n"
        "  read: {parallel_reads: 4, prefetch_shards: 2, range_read_mb: 1, cache: scratch}\n"
        "  write: {commit: manifest_last, shard_target_mb: 64, key_prefix_spread: shard_id, parallel_writes: 4, orphan_min_age_s: 60}\n",
        encoding="utf-8",
    )
    config = load_profile(profile, project_root=project)
    settings = GroundTruthSettings.from_config(config)
    gold = scan_gold(project / "crawl", settings.exclude, settings.folder_mode)
    context = build_context(settings, gold, project)
    items: list[dict[str, Any]] = []
    for folder in gold.folders:
        image = folder.images[0]
        items.append(
            {
                "relative_path": image.rel,
                "content_sha256": "sha256:" + image.sha256,
                "labeller": "user",
                "split": context.split.side[folder.name],
                "split_group": context.split.group[folder.name],
                "labels": {
                    "task": "concept",
                    "expected_outcome": "keep",
                    "forbidden_outcomes": [],
                    "expected_tags": [folder.name],
                    "known_present_tags": [folder.name],
                    "unknown_tags": [],
                    "label_certainty": "gold_exact",
                    "annotator": "user",
                },
            }
        )
    doc = {
        "schema_version": 1,
        "source_snapshot": {"source_id": "crawl", "snapshot_id": "s1"},
        "sampling": {"method": "synthetic", "population_count": 2, "sample_count": 2},
        "attestation": {
            "who": "user",
            "when": "2026-11-29T12:00:00Z",
            "statement": "Synthetic source and labels reviewed.",
            "confirmed": True,
        },
        "items": items,
    }
    manifest = project / "manifest.json"
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    digest = parse_manifest(manifest.read_bytes()).production_provenance_digest
    args = [
        "production-import",
        "--profile",
        str(profile),
        "--project-root",
        str(project),
        "--run-id",
        "prod-test",
        "--source-id",
        "crawl",
        "--snapshot-id",
        "s1",
        "--manifest",
        str(manifest),
        "--reviewed-digest",
        digest,
    ]
    assert not (project / "data").exists()
    assert main([*args[:-1], "sha256:" + "0" * 64]) == 2
    assert not (project / "data").exists()
    assert main(args) == 0
    assert main(args) == 0
    store = Storage.open_read_only(StorageSettings.from_config(config), project)
    try:
        loaded = load_scenario(store, "crawl")
        assert loaded is not None
        assert len(loaded.labels) == 2
        assert loaded.report["production_provenance_digests"] == [digest]
        scored = [
            {
                "source_id": "crawl",
                "relative_path": row["relative_path"],
                "content_id": row["content_sha256"],
                "folder": row["relative_path"].split("/")[0],
                "status": "ok",
            }
            for row in items
        ]
        monkeypatch.setattr(fit_inputs, "_read_files", lambda *args: scored)
        real_info = fit_inputs.load_inputs(store, config, ["crawl"], families=()).info
        assert real_info["production_provenance"] == [
            {"source_id": "crawl", "snapshot_id": "s1", "digest": digest}
        ]
        original_load = load_scenario

        def tampered_report(*args: Any) -> Any:
            scenario = original_load(*args)
            assert scenario is not None
            scenario.report["manifests"] = ["tampered"]
            return scenario

        with monkeypatch.context() as scoped:
            scoped.setattr(fit_inputs, "load_scenario", tampered_report)
            with pytest.raises(FitInputError, match="manifest bytes changed"):
                fit_inputs.production_provenance(store, config, project, project / "data", ["crawl"])
        assert fit_inputs.production_provenance(store, config, project, project / "data", ["crawl"]) == (
            digest,
        )
        with pytest.raises(FitInputError, match="no production provenance"):
            fit_inputs.production_provenance(store, config, project, project / "data", ["crawl", "dev"])
        _exercise_calibration_resume(project, configs, config, scored, digest, monkeypatch, real_info)
        (project / "crawl" / "one" / "a.png").write_bytes(b"changed")
        with pytest.raises(GroundTruthError, match="SHA-256 mismatch"):
            fit_inputs.production_provenance(store, config, project, project / "data", ["crawl"])
    finally:
        store.close()


def _exercise_calibration_resume(
    project: Path,
    configs: Path,
    config: object,
    scored: list[dict[str, str]],
    digest: str,
    monkeypatch: pytest.MonkeyPatch,
    provenance_info: dict[str, Any],
) -> None:
    """Real ingestion, provenance, calibration and publication; S0/S3 and baseline fit inputs are doubles."""
    from cal_helpers import cal_settings
    from test_fit_run import world

    from curation.fit import cal_inputs
    from curation.fit import run as fit_run
    from curation.fit.cal_inputs import S3References
    from curation.fit.cal_settings import CalSettings
    from curation.fit.inputs import FitInputs
    from curation.fit.overlay import MARKER, write_overlay
    from curation.profile import thaw
    from fit_helpers import fit_settings

    actual: Any = config

    class ProductionConfig:
        values = {**thaw(actual.values), "purpose": "production"}

        def get(self, key: str) -> Any:
            return "production" if key == "purpose" else actual.get(key)

        def config_hash(self) -> str:
            return str(actual.config_hash())

    concepts = [
        {"concept_ordinal": i, "folder": row["folder"], "keywords": [row["folder"]]}
        for i, row in enumerate(scored)
    ]
    scores = [
        {
            "content_id": row["content_id"],
            "own_concept_ids": [i],
            "own_rank": [1],
            "own_z": [3.0],
            "own_margin": [0.2],
            "proto_cos_own": [None],
            "topk_concept_ids": [i, 1 - i],
            "topk_scores": [0.9, 0.5],
            "topk_z": [3.0, 1.0],
        }
        for i, row in enumerate(scored)
    ]
    monkeypatch.setattr(cal_inputs, "_read_files", lambda *args: scored)
    monkeypatch.setattr(cal_inputs, "_s3_tables", lambda *args: (concepts, scores, [], 2, "synthetic"))
    monkeypatch.setattr(cal_inputs, "s3_references", lambda *args: S3References(None, frozenset()))
    monkeypatch.setattr(CalSettings, "from_config", lambda *args, **kwargs: cal_settings(vlm=False))
    baseline = world()
    monkeypatch.setattr(
        fit_run,
        "load_inputs",
        lambda *args, **kwargs: FitInputs(
            baseline.gold_images, None, None, {**baseline.info, **provenance_info}
        ),
    )
    overlay = configs / "manifest-calibration.yaml"
    overlay.write_text(
        "schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n\n"
        + MARKER
        + "\n",
        encoding="utf-8",
    )
    writer = write_overlay
    monkeypatch.setattr(
        fit_run, "write_overlay", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("interrupt"))
    )
    writable = Storage.open(StorageSettings.from_config(actual), project, "production-fit")
    arguments: dict[str, Any] = {
        "project_root": project,
        "run_id": "production-fit",
        "overlay": overlay,
        "production": True,
        "router": True,
    }
    try:
        with pytest.raises(RuntimeError, match="interrupt"):
            fit_run.run_fit(writable, ProductionConfig(), fit_settings(), ["crawl"], **arguments)
        monkeypatch.setattr(fit_run, "write_overlay", writer)
        result = fit_run.run_fit(writable, ProductionConfig(), fit_settings(), ["crawl"], **arguments)
        assert "router" in result.resumed and result.overlay_values
        first = overlay.read_bytes()
        assert load_profile(overlay, project_root=project).get("fitted.origin") == "production"
        record = json.loads(
            (project / "evidence/fit/production-fit/fit_result.json").read_text(encoding="utf-8")
        )
        assert record["info"]["production_provenance_digests"] == [digest]
        assert record["info"]["production_provenance"] == [
            {"source_id": "crawl", "snapshot_id": "s1", "digest": digest}
        ]
        assert record["info"]["calibration"]["router_pairs"]["crawl"]["pairs"] == len(scored)
        assert fit_run.run_fit(writable, ProductionConfig(), fit_settings(), ["crawl"], **arguments).resumed
        assert overlay.read_bytes() == first
    finally:
        writable.close("production-fit")
