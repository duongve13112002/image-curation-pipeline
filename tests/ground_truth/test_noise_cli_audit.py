"""CLI wiring and refusals, using labelled configuration and storage doubles."""

from types import SimpleNamespace

import pytest

from curation.fit.errors import FitError
from curation.fit.run import run_fit
from curation.ground_truth import __main__ as gt_cli
from curation.ground_truth import concept_judge_cli


def test_pair_cli_passes_overrides_and_requires_each_argument(monkeypatch, tmp_path):
    captured = []
    monkeypatch.setattr(concept_judge_cli, "run_command", lambda *a, **kw: captured.append((a, kw)) or 0)
    args = [
        "pair-export",
        "--profile",
        "p",
        "--project-root",
        str(tmp_path),
        "--run-id",
        "custom-run",
        "--pairs",
        "other.parquet",
        "--scenario",
        "s1",
        "--scenario",
        "s2",
        "--plan-only",
    ]
    assert gt_cli.main(args) == 0
    assert captured[0][0][3] == "custom-run"
    assert captured[0][1]["pairs"] == "other.parquet" and captured[0][1]["scenarios"] == ["s1", "s2"]
    for option in ("--pairs", "--scenario", "--run-id"):
        broken = args.copy()
        while option in broken:
            i = broken.index(option)
            del broken[i : i + 2]
        with pytest.raises(SystemExit) as exc:
            gt_cli.main(broken)
        assert exc.value.code == 2


def test_concept_labels_requires_router_and_cli_passes_override(monkeypatch, tmp_path):
    from curation.fit import __main__ as cli

    with pytest.raises(FitError, match="needs --router"):
        run_fit(
            None,
            None,
            None,
            [],
            project_root=tmp_path,
            run_id="r",
            overlay=tmp_path / "o",
            concept_labels="x",
        )
    calls = []
    store = SimpleNamespace(close=lambda run: calls.append(("close", run)))
    monkeypatch.setattr(cli, "load_profile", lambda *a, **kw: SimpleNamespace(get=lambda key: "smoke"))
    monkeypatch.setattr(cli.FitSettings, "from_config", lambda *a: object())
    monkeypatch.setattr(cli.StorageSettings, "from_config", lambda *a: object())
    monkeypatch.setattr(cli.Storage, "open", lambda *a: store)

    def fake_fit(*args, **kwargs):
        calls.append(("fit", kwargs["concept_labels"]))
        return SimpleNamespace(
            results=[], resumed=[], report_files=["report"], overlay_values={}, overlay_released={}
        )

    monkeypatch.setattr(cli, "run_fit", fake_fit)
    assert (
        cli.main(
            [
                "--profile",
                "p",
                "--project-root",
                str(tmp_path),
                "--run-id",
                "r",
                "--overlay",
                "o",
                "--scenario",
                "s",
                "--router",
                "--concept-labels",
                "other-run",
            ]
        )
        == 0
    )
    assert ("fit", "other-run") in calls and ("close", "r") in calls
