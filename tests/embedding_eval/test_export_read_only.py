"""F-088, export read-only contract: export-run must not create registry data when opening an existing store."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
import pytest

from curation.embedding_eval import __main__ as cli
from curation.embedding_eval import export
from curation.storage import StorageSettings
from storage_helpers import settings_of, storage_values


def test_export_open_does_not_mutate_data_root(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    settings = settings_of(storage_values(tmp_path))
    profile = tmp_path / "profile.yaml"
    profile.write_text("fixture", encoding="utf-8")
    # test double: profile parsing is outside the read-only export caller under test.
    monkeypatch.setattr(cli, "load_profile", lambda *args, **kwargs: object())
    monkeypatch.setattr(StorageSettings, "from_config", lambda config: settings)

    class ExportReached(Exception):
        pass

    # test double: stop after opening storage, before a real stage or model is needed.
    def stop(*args, **kwargs):
        raise ExportReached

    monkeypatch.setattr(export, "export_arm", stop)
    from curation.concepts import ConceptsSettings
    from curation.gpu_pass import GpuPassSettings

    monkeypatch.setattr(ConceptsSettings, "from_config", lambda config: object())
    monkeypatch.setattr(GpuPassSettings, "from_config", lambda config: object())
    before = list(data.rglob("*"))
    with pytest.raises(ExportReached):
        cli.main(
            [
                "export-arm",
                "--profile",
                str(profile),
                "--project-root",
                str(tmp_path),
                "--run-id",
                "audit",
                "--arm",
                "a",
                "--source",
                "s",
                "--out",
                str(tmp_path / "out"),
            ]
        )
    assert list(data.rglob("*")) == before, "export store open mutated the input data root"
