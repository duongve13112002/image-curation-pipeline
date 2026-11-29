"""Production ingestion CLI using a real synthetic source, manifest and storage."""

from __future__ import annotations

import json
from pathlib import Path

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


def test_production_import_commits_attested_source_and_resumes(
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
        "storage:\n  map_timeout_s: 30\n  posix: {replace_retries: {max: 6, backoff_s: 0.02}}\n"
        "  scratch: {tier: node_local, path: scratch, max_gb: 1, evict: lru, one_writer_per_file: true, claim_stale_s: 5, claim_poll_s: 1}\n"
        "  read: {parallel_reads: 4, prefetch_shards: 2, range_read_mb: 1, cache: scratch}\n"
        "  write: {commit: manifest_last, shard_target_mb: 64, key_prefix_spread: shard_id, parallel_writes: 4, orphan_min_age_s: 60}\n",
        encoding="utf-8",
    )
    config = load_profile(profile, project_root=project)
    settings = GroundTruthSettings.from_config(config)
    gold = scan_gold(project / "crawl", settings.exclude, settings.folder_mode)
    context = build_context(settings, gold, project)
    items = []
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
            {"source_id": "crawl", "relative_path": row["relative_path"], "content_id": row["content_sha256"]}
            for row in items
        ]
        monkeypatch.setattr(fit_inputs, "_read_files", lambda *args: scored)
        assert fit_inputs.production_provenance(store, config, project, project / "data", ["crawl"]) == (
            digest,
        )
        with pytest.raises(FitInputError, match="no production provenance"):
            fit_inputs.production_provenance(store, config, project, project / "data", ["crawl", "dev"])
        (project / "crawl" / "one" / "a.png").write_bytes(b"changed")
        with pytest.raises(GroundTruthError, match="SHA-256 mismatch"):
            fit_inputs.production_provenance(store, config, project, project / "data", ["crawl"])
    finally:
        store.close()
