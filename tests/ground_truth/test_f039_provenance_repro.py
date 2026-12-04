"""F-039: exclusion evidence must be sealed and the family registry is required."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.ground_truth import vlm_label_exclusions_cli as cli
from curation.ground_truth.errors import GroundTruthError
from curation.ground_truth.keywords import Compare
from curation.ground_truth.vlm_label_exclusions import ExclusionError, JudgeEvidence, build_rows


def test_invented_evidence_is_refused() -> None:
    pair = frozenset({("s", "c", "dog")})
    with pytest.raises(ExclusionError, match="verif|seal"):
        evidence = (JudgeEvidence("a", "a" * 64, "one", pair), JudgeEvidence("b", "b" * 64, "two", pair))
        build_rows(
            "source_id,relative_path,request_kind,asked,decision,reason\ns,a.jpg,keyword,dog,552,gt_error_two_family_agreement\n",
            {"s": [{"source_id": "s", "relative_path": "a.jpg", "content_id": "c", "status": "ok"}]},
            Compare("NFC", True),
            "|",
            evidence,
        )


def test_cli_refuses_missing_family_registry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = {
        "fit": {"vlm_label_exclusions": {"file": "ex"}},
        "input": {
            "folder_mode": {
                "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
                "keyword_separator": "|",
            }
        },
    }
    monkeypatch.setattr(cli, "load_profile", lambda *a, **kw: SimpleNamespace(values=values))
    source = tmp_path / "input.csv"
    source.write_text("header", encoding="utf-8")
    evidence = tmp_path / "evidence.txt"
    evidence.write_text("unsealed", encoding="utf-8")
    assert cli.run_exclusions_import(tmp_path / "p.yaml", tmp_path, "r", ["s"], source, [evidence]) == 2
    assert "ground_truth.silver.families" in capsys.readouterr().err


def test_cli_registry_guard_precedes_accepting_loader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = {
        "fit": {"vlm_label_exclusions": {"file": "ex"}},
        "input": {
            "folder_mode": {
                "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
                "keyword_separator": "|",
            }
        },
    }
    monkeypatch.setattr(cli, "load_profile", lambda *a, **kw: SimpleNamespace(values=values))
    monkeypatch.setattr(cli, "keyword_families", lambda values: {})
    seen: list[bool] = []

    def accepting_loader(*args: Any, **kwargs: Any) -> Any:
        # Labelled double: it deliberately accepts missing registry data.
        seen.append(True)
        return SimpleNamespace()

    monkeypatch.setattr(cli, "load_judge_evidence", accepting_loader)

    def stop_after_loader(config: Any) -> None:
        raise GroundTruthError("loader called")

    monkeypatch.setattr(cli, "StorageSettings", SimpleNamespace(from_config=stop_after_loader))
    source = tmp_path / "x.csv"
    source.write_text("header", encoding="utf-8")
    assert (
        cli.run_exclusions_import(tmp_path / "p.yaml", tmp_path, "r", ["s"], source, [tmp_path / "judge"])
        == 2
    )
    assert not seen
    assert "ground_truth.silver.families" in capsys.readouterr().err
