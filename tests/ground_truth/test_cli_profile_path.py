"""T-P3BATCH2 item 10: a relative `--profile` of every ground-truth command is read against the current directory, as
`python -m curation` and `python -m curation.profile` read it (labelled doubles record the path the handler gets)."""

from pathlib import Path
from typing import Any

import pytest

from curation.ground_truth import __main__ as gt_cli
from curation.ground_truth import silver_cli, silver_judge_cli
from curation.profile import load_profile

CASES = [
    (gt_cli, "_benchmark_import", ["benchmark-import", "--run-id", "r"]),
    (gt_cli, "_import_voc", ["import-voc"]),
    (gt_cli, "_pin_split", ["pin-split", "--out", "pins.parquet"]),
    (silver_cli, "run_silver_command", ["silver", "--run-id", "r", "--scenario", "s"]),
    (silver_judge_cli, "run_judge_command", ["silver-judge", "--run-id", "r"]),
    (silver_judge_cli, "run_import_command", ["silver-import", "--run-id", "r"]),
]


@pytest.mark.parametrize(("module", "handler", "args"), CASES, ids=[c[2][0] for c in CASES])
def test_a_relative_profile_is_read_against_the_current_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, module: Any, handler: str, args: list[str]
) -> None:
    here, root = tmp_path / "here", tmp_path / "root"
    here.mkdir()
    root.mkdir()
    monkeypatch.chdir(here)
    seen: list[Path] = []

    def record(profile: Path, *_: Any, **__: Any) -> int:
        seen.append(profile)
        return 0

    monkeypatch.setattr(module, handler, record)
    assert gt_cli.main([*args, "--profile", "p.yaml", "--project-root", str(root)]) == 0
    assert seen == [here / "p.yaml"]
    absolute = tmp_path / "elsewhere" / "p.yaml"
    assert gt_cli.main([*args, "--profile", str(absolute), "--project-root", str(root)]) == 0
    assert seen[1] == absolute  # an absolute path is kept


def test_build_reads_a_relative_profile_against_the_current_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    here, root = tmp_path / "here", tmp_path / "root"
    here.mkdir()
    root.mkdir()
    monkeypatch.chdir(here)
    seen: list[Path] = []
    real = load_profile

    def spy(path: Path, **kwargs: Any) -> Any:
        seen.append(path)
        return real(path, **kwargs)

    monkeypatch.setattr(gt_cli, "load_profile", spy)
    # the file does not exist: the refusal is reported (exit 2) after the path was resolved
    code = gt_cli.main(["build", "--profile", "p.yaml", "--project-root", str(root), "--run-id", "r"])
    assert code == 2 and seen == [here / "p.yaml"]
