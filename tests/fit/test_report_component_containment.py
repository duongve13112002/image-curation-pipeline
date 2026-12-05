import subprocess
import sys

import pytest

from curation.fit import evidence
from curation.fit.errors import FitConfigError
from curation.fit.evidence import report_dir
from curation.fit.result import NOT_RUN, FitResult
from curation.storage.errors import StorageKeyError


@pytest.mark.parametrize("name", ["", "..", "/absolute", "a/b", "a\\b"])
def test_report_component_refused(tmp_path, name):
    with pytest.raises(FitConfigError):
        report_dir(tmp_path, "reports", name)


def test_report_component_non_default(tmp_path):
    assert report_dir(tmp_path, "reports", "another-run") == tmp_path / "reports" / "another-run"


def test_report_component_refuses_junction(tmp_path):
    reports = tmp_path / "reports"
    outside = tmp_path / "outside"
    reports.mkdir()
    outside.mkdir()
    link = reports / "another-run"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(FitConfigError):
        report_dir(tmp_path, "reports", "another-run")


@pytest.mark.parametrize("name", ["", "..", "/absolute", "a/b", "a\\b"])
@pytest.mark.parametrize("field", ["curve", "table"])
def test_report_refuses_record_filename_components(tmp_path, monkeypatch, name, field):
    monkeypatch.setattr(evidence, "render_markdown", lambda *args, **kwargs: "report")
    result = FitResult(
        name if field == "curve" else "valid",
        NOT_RUN,
        "test",
        curve=({"value": 1},) if field == "curve" else (),
        tables={name: ({"value": 1},)} if field == "table" else {},
    )
    with pytest.raises(StorageKeyError):
        evidence.write_report(
            tmp_path / "evidence",
            tmp_path / "bulk",
            [result],
            run_id="valid",
            config_hash="x",
            settings=None,
            info={},
            overlay="",
            bulk="",
        )


def test_report_accepts_record_table_and_refuses_its_junction(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "render_markdown", lambda *args, **kwargs: "report")
    result = FitResult("valid", NOT_RUN, "test", tables={"other-table": ({"value": 1},)})
    args = (tmp_path / "evidence", tmp_path / "bulk", [result])
    options = dict(run_id="valid", config_hash="x", settings=None, info={}, overlay="", bulk="")
    evidence.write_report(*args, **options)
    table = tmp_path / "bulk" / "other-table.parquet"
    assert table.is_file()
    table.unlink()
    outside = tmp_path / "outside"
    outside.mkdir()
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(table), str(outside)], check=True, capture_output=True
        )
    else:
        table.symlink_to(outside, target_is_directory=True)
    with pytest.raises(StorageKeyError):
        evidence.write_report(*args, **options)
