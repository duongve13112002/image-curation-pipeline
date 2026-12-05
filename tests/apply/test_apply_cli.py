"""`python -m curation.apply` (T-013b) on a ready child of the shipped dev smoke profile (`cli_helpers.write_ready`) whose
input sources point at the synthetic tree of `apply_helpers`: dry run, execute, undo, and the refusals."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))  # `write_ready`
from apply_helpers import World, file_bytes, make_world, snapshot
from test_apply_run import _expected_out, _suffixed

from cli_helpers import write_ready
from curation.apply import ApplySettings
from curation.apply.__main__ import main
from curation.decision import DecisionSettings
from curation.export import ExportSettings
from curation.profile import load_profile
from profile_helpers import make_root


def _profile(root: Path, **changes: object) -> Path:
    """A ready child of the shipped dev smoke profile (its model pins are real, so the S3 and S8 settings the command builds
    for check (d) are valid) whose sources point at the synthetic tree of `apply_helpers`."""
    for source in ("a", "f"):
        (root / "in" / source).mkdir(
            parents=True, exist_ok=True
        )  # the loader checks the roots; `make_world` fills them
    over: dict[str, object] = {
        "input.sources": [
            {"id": "a", "root": "in/a", "mode": "folder", "concept_csv": "auto", "info_root": None},
            {"id": "f", "root": "in/f", "mode": "free_style", "concept_csv": None, "info_root": None},
        ],
        "storage.data_root": "data",  # where `make_world` published the export
        "storage.scratch.path": "scratch",  # test-only: the storage layer refuses scratch inside data_root
        **changes,
    }
    return write_ready(root, over)


def _world(root: Path, profile: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """S8 and S9 committed under the settings the profile yields (the settings the command builds for check (d)). The
    labelled double `MemInputs` stands in for `StorageDecisionInputs`, which would need S0 to S7 shards; the real reader is
    exercised by `test_apply_currency_d`."""
    root_r = root.resolve()
    config = load_profile(profile, project_root=root_r, mode="apply")
    w = make_world(
        root,
        s8=DecisionSettings.from_config(config),
        export_settings=ExportSettings.from_config(config),
    )
    monkeypatch.setattr("curation.decision.StorageDecisionInputs", lambda *a, **k: w.inputs)
    return w


def _args(root: Path, profile: Path, *rest: str) -> list[str]:
    return ["--profile", str(profile), "--project-root", str(root), *rest]


def _tree(base: Path, skip: Path) -> dict[str, bytes | None]:
    """Every path under `base` outside `skip` (directories as None, files with their bytes)."""
    return {
        str(p): (p.read_bytes() if p.is_file() else None)
        for p in sorted(base.rglob("*"))
        if p != skip and skip not in p.parents
    }


@pytest.mark.parametrize("execute", [False, True])
def test_the_command_writes_nothing_under_the_data_root_but_the_journal_and_its_outputs(
    root: Path, execute: bool, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # F5: the command reads the export through `ReadOnlyExport`; it never calls `Storage.open`, so no probe,
    # registry or run record is written (round 0 called `Storage.open`, which wrote them even on a dry run)
    make_root(root)
    profile = _profile(root)
    _world(root, profile, monkeypatch)
    root_r = root.resolve()
    settings = ApplySettings.from_config(
        load_profile(profile, project_root=root_r, mode="apply"), project_root=root_r
    )
    skip_out = {settings.journal, settings.output_root, settings.quarantine_root}
    data = root_r / "data"

    def tree() -> dict[str, bytes | None]:
        out = _tree(data, settings.journal)
        return {
            k: v for k, v in out.items() if not any(Path(k) == s or s in Path(k).parents for s in skip_out)
        }

    before = tree()
    rest = ("--execute",) if execute else ()
    assert main(["run", *_args(root, profile, *rest)]) == 0, capsys.readouterr()
    assert tree() == before
    if not execute:
        assert not settings.output_root.exists() and not settings.quarantine_root.exists()


def test_the_command_plans_executes_and_undoes(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_root(root)
    profile = _profile(root)
    _world(root, profile, monkeypatch)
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
    # the smoke profile's S8 settings (which the command now builds for check (d)) decide `dogs/2.jpg` as a Dog, where the
    # helper settings of `make_world` left it untagged
    want.pop(next(k for k in want if "_untagged" in k and k.endswith(_suffixed("a", "dogs/2.jpg"))))
    want[str(root / "data" / "apply-output" / "Dog" / "2.jpg")] = file_bytes("a", "dogs/2.jpg")
    assert snapshot(root / "data" / "apply-output") == want
    assert main(["undo", *_args(root, profile, "--plan", plan_id, "--execute")]) == 0
    assert snapshot(root / "in") == before


def test_a_stop_exits_3_during_planning_and_during_execution_and_a_rerun_finishes(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # T-APPLYSTOP: the command records Ctrl+C (`cancel.scope`); a stop is exit 3 and resumable
    from curation import cancel
    from curation.apply import execute as ex
    from curation.apply import plan as plan_module

    make_root(root)
    profile = _profile(root)
    _world(root, profile, monkeypatch)
    real_plan, real_op = plan_module.build_plan, ex._do_op

    def stop_then_plan(*args: object) -> object:  # TEST DOUBLE: a Ctrl+C recorded as planning starts
        cancel.request("test")
        return real_plan(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(ex, "build_plan", stop_then_plan)
    assert main(["run", *_args(root, profile, "--execute")]) == 3
    assert "stopped before any file operation" in capsys.readouterr().err
    assert not (root / "data" / "apply-output").exists()
    monkeypatch.setattr(ex, "build_plan", real_plan)

    def stop_then_op(*args: object) -> object:  # TEST DOUBLE: a Ctrl+C recorded during the first operation
        cancel.request("test")
        return real_op(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(ex, "_do_op", stop_then_op)
    assert main(["run", *_args(root, profile, "--execute")]) == 3
    assert "stopped on request" in capsys.readouterr().out
    monkeypatch.setattr(ex, "_do_op", real_op)
    assert main(["run", *_args(root, profile, "--execute")]) == 0
    assert not cancel.requested()  # the command's scope cleared the token


def test_the_command_refuses_a_stale_manifest_and_a_foreign_file(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_root(root)
    _world(root, _profile(root), monkeypatch)
    stale = _profile(root, **{"export.remove.no_match": True})
    assert main(["run", *_args(root, stale)]) == 2
    assert "export block of the profile changed" in capsys.readouterr().err
    other = root / "other.parquet"
    other.write_bytes(b"PAR1 not the published manifest")
    assert main(["run", *_args(root, _profile(root), "--manifest", str(other))]) == 2
    assert "not one of the manifests" in capsys.readouterr().err
