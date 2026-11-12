"""`python -m curation.apply` (T-013b) on a ready profile built from the shipped examples (`profile_helpers.ready_data`)
whose input sources point at the synthetic tree of `apply_helpers`: dry run, execute, undo, and the refusals."""

from __future__ import annotations

from pathlib import Path

import pytest
from apply_helpers import make_world, snapshot
from test_apply_run import _expected_out

from curation.apply.__main__ import main
from profile_helpers import make_root, ready_data, set_path, write_profile


def _profile(root: Path, **changes: object) -> Path:
    data = ready_data(root)
    set_path(
        data,
        "input.sources",
        [
            {"id": "a", "root": "in/a", "mode": "folder", "concept_csv": "auto"},
            {"id": "f", "root": "in/f", "mode": "free_style", "concept_csv": None},
        ],
    )
    set_path(data, "storage.data_root", "data")  # where `make_world` published the export
    set_path(
        data, "storage.scratch.path", "scratch"
    )  # test-only: the storage layer refuses scratch inside data_root
    for dotted, value in changes.items():
        set_path(data, dotted, value)
    return write_profile(root, data)


def _args(root: Path, profile: Path, *rest: str) -> list[str]:
    return ["--profile", str(profile), "--project-root", str(root), "--run-id", "cli1", *rest]


def test_the_command_plans_executes_and_undoes(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_root(root)
    make_world(root)
    profile = _profile(root)
    before = snapshot(root / "in")
    assert main(["run", *_args(root, profile)]) == 0
    out = capsys.readouterr().out
    assert (
        "dry run" in out and snapshot(root / "in") == before and not (root / "data" / "apply-output").exists()
    )
    plan_id = next(line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("plan id: "))
    assert main(["run", *_args(root, profile, "--execute")]) == 0
    out_root = str(root / "data" / "apply-output")  # the dev example's apply.output_root
    want = {k.replace(str(root / "out"), out_root): v for k, v in _expected_out(root).items()}
    assert snapshot(root / "data" / "apply-output") == want
    assert main(["undo", *_args(root, profile, "--plan", plan_id, "--execute")]) == 0
    assert snapshot(root / "in") == before


def test_the_command_refuses_delete_mode_and_a_stale_manifest(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_root(root)
    make_world(root)
    assert main(["run", *_args(root, _profile(root, **{"apply.remove_mode": "delete"}))]) == 2
    assert "check (d)" in capsys.readouterr().err
    stale = _profile(root, **{"export.remove.no_match": True})
    assert main(["run", *_args(root, stale)]) == 2
    assert "export block of the profile changed" in capsys.readouterr().err
    other = root / "other.parquet"
    other.write_bytes(b"PAR1 not the published manifest")
    assert main(["run", *_args(root, _profile(root), "--manifest", str(other))]) == 2
    assert "not one of the manifests" in capsys.readouterr().err
