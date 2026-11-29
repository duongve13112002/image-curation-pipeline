"""Production ingestion preflight uses only labelled synthetic validator doubles."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from curation.ground_truth.errors import GroundTruthError
from curation.ground_truth.production_ingestion import validate_production_input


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


def _invoke(root: Path, digests: tuple[str, ...], *, source_id: str = "crawl") -> object:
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
