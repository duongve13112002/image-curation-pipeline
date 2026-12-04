"""F-039 / decision 552: arbitrary unrelated hashes cannot prove two independent judges agreed."""

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.ground_truth import vlm_label_exclusions_cli as cli
from curation.ground_truth.keywords import Compare
from curation.ground_truth.vlm_label_exclusions import ExclusionError, build_rows, load_judge_evidence


def test_arbitrary_files_are_not_judgment_evidence(tmp_path: Path) -> None:
    paths = [tmp_path / "a.txt", tmp_path / "b.txt"]
    for path, content in zip(paths, [b"unrelated", b"also unrelated"], strict=True):
        path.write_bytes(content)
    evidence: Any = [(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths]
    text = "source_id,relative_path,request_kind,asked,decision,reason\ns,a.jpg,keyword,dog,552,gt_error_two_family_agreement\n"
    files = {"s": [{"source_id": "s", "relative_path": "a.jpg", "status": "ok", "content_id": "c1"}]}
    with pytest.raises(ExclusionError):
        build_rows(text, files, Compare("NFC", True), "|", evidence)


def test_cli_and_row_content_identity_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_bytes(b"unrelated")
    b.write_bytes(b"also unrelated")
    csv_path = tmp_path / "ex.csv"
    csv_path.write_text(
        "source_id,relative_path,request_kind,asked,decision,reason\ns,a.jpg,keyword,dog,552,gt_error_two_family_agreement\n",
        encoding="utf-8",
    )
    values = {
        "fit": {"vlm_label_exclusions": {"file": "ex"}},
        "ground_truth": {"silver": {"families": {}}},
        "input": {
            "folder_mode": {
                "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
                "keyword_separator": "|",
            }
        },
    }
    monkeypatch.setattr(cli, "load_profile", lambda *a, **k: SimpleNamespace(values=values))
    code = cli.run_exclusions_import(tmp_path / "p.yaml", tmp_path, "r", ["s"], csv_path, [a, b])
    assert code == 2 and "not a verified judgment Parquet" in capsys.readouterr().err

    from test_vlm_label_exclusions import _write_sealed_verdict

    text = "source_id,relative_path,request_kind,asked,decision,reason\nsc-a,a.jpg,keyword,dog,552,gt_error_two_family_agreement\n"
    files = {"sc-a": [{"source_id": "sc-a", "relative_path": "a.jpg", "status": "ok", "content_id": "other"}]}
    ev_a = load_judge_evidence(_write_sealed_verdict(tmp_path, "a", "m1", "one"), {"m1": "one"})
    ev_other_content = load_judge_evidence(_write_sealed_verdict(tmp_path, "b", "m2", "two"), {"m2": "two"})
    with pytest.raises(ExclusionError, match="agreeing judge family"):
        build_rows(text, files, Compare("NFC", True), "|", (ev_a, ev_other_content))
