import hashlib
import json
import sys
from pathlib import Path

import pytest

from experiments.aesthetic.__main__ import main
from experiments.aesthetic.test_profile import _ready_profile


def test_check_profile_cli_accepts_match_and_refuses_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(_ready_profile()), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "aesthetic",
            "--project-root",
            str(tmp_path),
            "--profile",
            str(path),
            "--sha256",
            digest,
            "check-profile",
        ],
    )
    main()
    assert capsys.readouterr().out.strip() == digest
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        main()
    assert capsys.readouterr().out == ""


def test_fetch_cli_uses_validated_profile(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    data = {
        "artifacts": [{"category": "dataset"}, {"category": "model"}],
        "download": {"workers": 2},
        "paths": {"download_ledger": tmp_path / "ledger"},
    }
    monkeypatch.setattr("experiments.aesthetic.__main__.load_profile", lambda path, root: data)
    seen: list[object] = []

    def fake_fetch(
        root: Path, entries: object, settings: object, ledger: Path, *, opener: object
    ) -> list[Path]:
        seen.append(entries)
        return [root / "data"]

    monkeypatch.setattr("experiments.aesthetic.__main__.fetch_datasets", fake_fetch)
    monkeypatch.setattr(
        sys, "argv", ["aesthetic", "--project-root", str(tmp_path), "--profile", "p.json", "fetch"]
    )
    main()
    assert seen == [[{"category": "dataset"}]]
    assert len(json.loads(capsys.readouterr().out)["extracted"]) == 1


def test_validate_dataset_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = tmp_path / "labels"
    for part, contents in [("train", "a.jpg,2\nb.jpg,4\n"), ("test", "c.jpg,8\n")]:
        (labels / "merge").mkdir(parents=True, exist_ok=True)
        (labels / "unmerge" / part).mkdir(parents=True)
        (labels / "merge" / f"{part}.csv").write_text("image,score\n" + contents, encoding="utf-8")
        (labels / "unmerge" / part / "art.csv").write_text("image,score\n" + contents, encoding="utf-8")
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"labels": "labels", "seed": 3, "tune_count": 1}), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["aesthetic", "--project-root", str(tmp_path), "--dataset-profile", str(profile), "validate-dataset"],
    )
    main()
    assert json.loads(capsys.readouterr().out)["splits"] == {"train": 1, "tune": 1, "test": 1}
