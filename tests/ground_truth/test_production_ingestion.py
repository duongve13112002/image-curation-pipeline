"""Production ingestion preflight uses only labelled synthetic validator doubles."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from curation.ground_truth.errors import GroundTruthError
from curation.ground_truth.production_ingestion import (
    check_source_write_isolation,
    prepare_scenario_rows,
    publish_scenario,
    validate_production_input,
)


def _fixture(monkeypatch: pytest.MonkeyPatch, root: Path, *, annotator: str = "user") -> object:
    result = SimpleNamespace(
        source_id="crawl",
        snapshot_id="snapshot",
        provenance_digests=("sha256:" + "a" * 64,),
        items=(SimpleNamespace(labels=SimpleNamespace(annotator=annotator)),),
    )
    validator = ModuleType("curation.ground_truth.production_provenance")
    validator.validate_manifests = lambda *args, **kwargs: result  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, validator.__name__, validator)
    return result


def _invoke(root: Path, digests: tuple[str, ...], *, source_id: str = "crawl") -> Any:
    return validate_production_input(
        {"input": {"sources": [{"id": "crawl", "root": "crawl"}]}},
        manifest_paths=(root / "manifest.json",),
        reviewed_digests=digests,
        project_root=root,
        data_root=root / "data",
        source_id=source_id,
        snapshot_id="snapshot",
    )


def test_reviewed_digest_and_user_labels_are_accepted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fixture(monkeypatch, tmp_path)
    assert _invoke(tmp_path, ("sha256:" + "a" * 64,)) is expected


@pytest.mark.parametrize("digests", [(), ("sha256:" + "b" * 64,), ("sha256:" + "a" * 64,) * 2])
def test_missing_wrong_or_duplicate_review_digest_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, digests: tuple[str, ...]
) -> None:
    _fixture(monkeypatch, tmp_path)
    with pytest.raises(GroundTruthError, match="digest"):
        _invoke(tmp_path, digests)


def test_non_user_label_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fixture(monkeypatch, tmp_path, annotator="agent")
    with pytest.raises(GroundTruthError, match="annotator"):
        _invoke(tmp_path, ("sha256:" + "a" * 64,))


def test_unknown_source_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fixture(monkeypatch, tmp_path)
    with pytest.raises(GroundTruthError, match="source"):
        _invoke(tmp_path, ("sha256:" + "a" * 64,), source_id="other")


def test_writable_storage_never_overlaps_the_source(tmp_path: Path) -> None:
    data = tmp_path / "data"
    source = data / "sample"
    check_source_write_isolation(source, data, tmp_path / "scratch")
    with pytest.raises(GroundTruthError, match="overlap"):
        check_source_write_isolation(data, data, tmp_path / "scratch")
    with pytest.raises(GroundTruthError, match="overlap"):
        check_source_write_isolation(data / "registry", data, tmp_path / "scratch")
    with pytest.raises(GroundTruthError, match="overlap"):
        check_source_write_isolation(source, data, source / "scratch")


def test_empty_manifest_set_refused_before_validation(tmp_path: Path) -> None:
    with pytest.raises(GroundTruthError, match="manifest"):
        validate_production_input(
            {"input": {"sources": []}},
            manifest_paths=(),
            reviewed_digests=(),
            project_root=tmp_path,
            data_root=tmp_path / "data",
            source_id="crawl",
            snapshot_id="snapshot",
        )


def test_production_import_help_explains_relative_manifest_paths(capsys: pytest.CaptureFixture[str]) -> None:
    from curation.ground_truth.__main__ import main

    with pytest.raises(SystemExit) as exc:
        main(["production-import", "--help"])
    assert exc.value.code == 0
    assert "relative to --project-root" in " ".join(capsys.readouterr().out.split())


def test_configured_source_root_and_snapshot_are_forwarded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fixture(monkeypatch, tmp_path)
    validator = sys.modules["curation.ground_truth.production_provenance"]
    observed: dict[str, object] = {}

    def validate(*args: object, **kwargs: object) -> object:
        observed.update(kwargs)
        return expected

    monkeypatch.setattr(validator, "validate_manifests", validate, raising=False)
    _invoke(tmp_path, ("sha256:" + "a" * 64,))
    assert observed["source_root"] == tmp_path / "crawl"
    assert observed["expected_source_id"] == "crawl"
    assert observed["expected_snapshot_id"] == "snapshot"


def test_real_validator_binds_reviewed_manifest_and_user_label(tmp_path: Path) -> None:
    import json

    from curation.ground_truth.production_provenance import parse_manifest

    source = tmp_path / "crawl" / "folder"
    source.mkdir(parents=True)
    (source / "01.jpg").write_bytes(b"synthetic-image-bytes-01")
    document: dict[str, Any] = {
        "schema_version": 1,
        "source_snapshot": {"source_id": "crawl", "snapshot_id": "snapshot"},
        "sampling": {"method": "synthetic", "population_count": 1, "sample_count": 1},
        "attestation": {
            "who": "user",
            "when": "2026-11-29T12:00:00Z",
            "statement": "reviewed",
            "confirmed": True,
        },
        "items": [
            {
                "relative_path": "folder/01.jpg",
                "content_sha256": "sha256:" + hashlib.sha256(b"synthetic-image-bytes-01").hexdigest(),
                "labeller": "user",
                "split": "dev",
                "split_group": "group",
                "labels": {
                    "task": "concept",
                    "expected_outcome": "keep",
                    "forbidden_outcomes": [],
                    "expected_tags": [],
                    "known_present_tags": [],
                    "unknown_tags": [],
                    "label_certainty": "gold_exact",
                    "annotator": "user",
                },
            }
        ],
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    digest = parse_manifest(manifest.read_bytes()).production_provenance_digest
    validated = _invoke(tmp_path, (digest,))
    assert validated.source_id == "crawl"
    document["items"][0]["labeller"] = "a freely stated identity"
    document["items"][0]["labels"]["annotator"] = "agent"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    agent_digest = parse_manifest(manifest.read_bytes()).production_provenance_digest
    with pytest.raises(GroundTruthError, match="annotator"):
        _invoke(tmp_path, (agent_digest,))
    with pytest.raises(GroundTruthError, match="digest"):
        _invoke(tmp_path, ("sha256:" + "0" * 64,))


def test_scenario_rows_preserve_source_labels_and_split(tmp_path: Path) -> None:
    labels = SimpleNamespace(
        task="concept",
        expected_outcome="keep",
        forbidden_outcomes=("reject",),
        expected_tags=("cat",),
        known_present_tags=("cat",),
        unknown_tags=(),
        label_certainty="gold_exact",
        annotator="user",
    )
    item = SimpleNamespace(
        relative_path="cats/a.jpg",
        content_sha256="sha256:" + "a" * 64,
        split="dev",
        split_group="group",
        labels=labels,
    )
    validated: Any = SimpleNamespace(source_id="crawl", items=(item,))
    split: Any = SimpleNamespace(side={"cats": "dev"}, group={"cats": "group"}, strategy="per_folder")
    gold: Any = {"cats/a.jpg": SimpleNamespace(sha256="a" * 64, size=42)}
    rows, files = prepare_scenario_rows(validated, split, gold, seed=17)
    assert rows[0]["source_occurrence_id"] == {"source_id": "crawl", "relative_path": "cats/a.jpg"}
    assert rows[0]["occurrence_id"] == {"source_id": "crawl", "relative_path": "cats/a.jpg"}
    assert rows[0]["expected_tags"] == ["cat"]
    assert rows[0]["split_group"] == "group"
    assert files[0]["sha256"] == "a" * 64


def test_duplicate_keep_is_preserved() -> None:
    labels = SimpleNamespace(
        task="concept",
        expected_outcome="keep",
        forbidden_outcomes=(),
        expected_tags=(),
        known_present_tags=(),
        unknown_tags=(),
        label_certainty="gold_exact",
        annotator="user",
    )
    items = tuple(
        SimpleNamespace(
            relative_path=f"cats/{name}.jpg",
            content_sha256="sha256:" + "a" * 64,
            split="dev",
            split_group="group",
            labels=labels,
        )
        for name in ("a", "b")
    )
    validated: Any = SimpleNamespace(source_id="crawl", items=items)
    split: Any = SimpleNamespace(side={"cats": "dev"}, group={"cats": "group"}, strategy="per_folder")
    gold: Any = {item.relative_path: SimpleNamespace(sha256="a" * 64, size=42) for item in items}
    rows, _ = prepare_scenario_rows(validated, split, gold, seed=17)
    assert [row["expected_outcome"] for row in rows] == ["keep", "keep"]


def test_scenario_rows_refuse_manifest_split_not_matching_builder() -> None:
    item = SimpleNamespace(
        relative_path="cats/a.jpg",
        content_sha256="sha256:" + "a" * 64,
        split="test",
        split_group="group",
        labels=SimpleNamespace(annotator="user"),
    )
    validated: Any = SimpleNamespace(source_id="crawl", items=(item,))
    split: Any = SimpleNamespace(side={"cats": "dev"}, group={"cats": "group"}, strategy="per_folder")
    gold: Any = {"cats/a.jpg": SimpleNamespace(sha256="a" * 64, size=42)}
    with pytest.raises(GroundTruthError, match="split"):
        prepare_scenario_rows(validated, split, gold, seed=17)


def test_scenario_rows_refuse_unlisted_images() -> None:
    item = SimpleNamespace(relative_path="cats/a.jpg", content_sha256="sha256:" + "a" * 64)
    validated: Any = SimpleNamespace(source_id="crawl", items=(item,))
    split: Any = SimpleNamespace(side={}, group={}, strategy="per_folder")
    gold: Any = {"cats/a.jpg": object(), "cats/unlisted.jpg": object()}
    with pytest.raises(GroundTruthError, match="exactly"):
        prepare_scenario_rows(validated, split, gold, seed=17)


def test_publication_revalidates_before_commit() -> None:
    item = SimpleNamespace(
        relative_path="cats/a.jpg",
        content_sha256="sha256:" + "a" * 64,
        split="dev",
        split_group="group",
        labels=SimpleNamespace(
            task="concept",
            expected_outcome="keep",
            forbidden_outcomes=(),
            expected_tags=(),
            known_present_tags=(),
            unknown_tags=(),
            label_certainty="gold_exact",
            annotator="user",
        ),
    )
    manifest = SimpleNamespace(canonical_bytes=b"{}")
    validated: Any = SimpleNamespace(
        source_id="crawl",
        snapshot_id="snapshot",
        items=(item,),
        manifests=(manifest,),
        provenance_digests=("sha256:" + "a" * 64,),
    )
    split: Any = SimpleNamespace(side={"cats": "dev"}, group={"cats": "group"}, strategy="per_folder")
    gold: Any = {"cats/a.jpg": SimpleNamespace(sha256="a" * 64, size=42)}
    calls: Any = iter((validated, object()))
    committed: list[bool] = []

    class Writer:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, typ: Any, value: Any, tb: Any) -> None:
            committed.append(typ is None)

        def write_parquet(self, name: Any, table: Any) -> None:
            pass

        def write_bytes(self, name: Any, data: Any) -> None:
            pass

    class Store:
        def read_state(self, stage: Any, shard: Any) -> Any:
            return None

        def resume_check(self, stage: Any, shard: Any, stage_hash: Any, digest: Any) -> Any:
            return SimpleNamespace(done=False)

        def shard_writer(self, stage: Any, shard: Any, stage_hash: Any, digest: Any) -> Any:
            return Writer()

    fake_store: Any = Store()
    with pytest.raises(GroundTruthError, match="changed"):
        publish_scenario(
            fake_store,
            validated,
            split,
            gold,
            seed=17,
            config_hash="config",
            gold_fingerprint="gold",
            manifest_paths=(Path("manifest.json"),),
            revalidate=lambda: next(calls),
        )
    assert committed == [False]


def test_publication_round_trips_and_resumes(store: Any) -> None:
    from curation.ground_truth.hooks import load_scenario

    label = SimpleNamespace(
        task="concept",
        expected_outcome="keep",
        forbidden_outcomes=(),
        expected_tags=("cat",),
        known_present_tags=("cat",),
        unknown_tags=(),
        label_certainty="gold_exact",
        annotator="user",
    )
    item = SimpleNamespace(
        relative_path="cats/a.jpg",
        content_sha256="sha256:" + "a" * 64,
        split="dev",
        split_group="group",
        labels=label,
    )
    manifest = SimpleNamespace(canonical_bytes=b"{}")
    validated: Any = SimpleNamespace(
        source_id="crawl",
        snapshot_id="snapshot",
        items=(item,),
        manifests=(manifest,),
        provenance_digests=("sha256:" + "a" * 64,),
    )
    split: Any = SimpleNamespace(side={"cats": "dev"}, group={"cats": "group"}, strategy="per_folder")
    gold: Any = {"cats/a.jpg": SimpleNamespace(sha256="a" * 64, size=42)}
    options: Any = dict(
        seed=17,
        config_hash="config",
        gold_fingerprint="gold",
        manifest_paths=(Path("manifest.json"),),
        revalidate=lambda: validated,
    )
    assert publish_scenario(store, validated, split, gold, **options) is False
    loaded = load_scenario(store, "crawl")
    assert loaded is not None
    assert loaded.labels[0]["source_occurrence_id"] == {"source_id": "crawl", "relative_path": "cats/a.jpg"}
    assert loaded.report["production_provenance_digests"] == list(validated.provenance_digests)
    assert publish_scenario(store, validated, split, gold, **options) is True
    options["gold_fingerprint"] = "changed-gold"
    assert publish_scenario(store, validated, split, gold, **options) is False
