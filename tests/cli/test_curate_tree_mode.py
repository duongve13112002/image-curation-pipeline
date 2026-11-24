"""T-023 wiring of the `tree` mode through `python -m curation`: the profile mode it checks, the inputs it composes from the
profile (a non-default value reaches the stage), the refusals before anything is opened, the statuses and exit codes of
the run report. The concept tree here is a LABELLED TEST DOUBLE (`_tree_double`); the real stage through the same runner
is in `tests/concepts/test_s3t_cli_stage.py`. No request leaves the process: the backend URL is never called."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.concepts.tree import TreeReport, TreeSourceReport
from curation.concepts.tree.graph import SAME_CONFLICT, Contradiction
from curation.profile import load_profile, reads, thaw
from curation.profile.sentinels import Sentinel
from profile_helpers import make_root

REPO = Path(__file__).resolve().parents[2]
SCHEMA = "contracts/schemas/concept_relation.v0.schema.json"
URL = "http://127.0.0.1:9/v1"  # never called: the stage is a double


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = make_root(tmp_path_factory.mktemp("t") / "p")
    (root / SCHEMA).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / SCHEMA, root / SCHEMA)
    (root / "in").mkdir(exist_ok=True)
    return root


def _profile(root: Path, **over: Any) -> Path:
    return write_ready(
        root, {"vlm.backends.main.base_urls": [URL], "vlm.budget_calls.main": 10, **over}, "tree.yaml"
    )


def _argv(profile: Path, root: Path, mode: str = "tree") -> list[str]:
    return [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "t1"]


def _tree_double(calls: Calls, report: TreeReport) -> Any:
    def tree(*a: Any, **k: Any) -> TreeReport:
        """TEST DOUBLE of `run_tree_stage` (the real one: tests/concepts/test_s3t_cli_stage.py)."""
        calls.hit("concept_tree", a, k)
        return report

    return tree


def _report(**fields: Any) -> TreeReport:
    src = TreeSourceReport("crawl", n_concepts=3, n_pairs=3, engine="exact", n_blocks=1, **fields)
    return TreeReport(
        {"crawl": src}, [{"role": "relation_labeler", "backend": "main", "backend_defaulted": True}]
    )


def test_help_lists_the_tree_mode(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0 and "tree" in capsys.readouterr().out.split("modes (the first argument):")[1]


def test_tree_runs_one_step_with_the_profile_values_and_maps_each_status(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    done = _report(blocks_ran=1, n_labelled=3, calls_sent=3)
    done.sources["crawl"].contradictions = [Contradiction(SAME_CONFLICT, (0, 1, 2), ((0, 2),))]
    profile = _profile(project, **{"concepts.tree.pair_block": 7})  # the dev example holds 20
    assert (
        main(_argv(profile, project), runners=make_runners(calls, concept_tree=_tree_double(calls, done)))
        == 0
    )
    out = capsys.readouterr().out
    assert calls.names() == ["concept_tree"]  # nothing else of the pipeline runs
    _, (_, inputs), kwargs = calls.log[0]
    assert (
        inputs.tree.pair_block == 7 and inputs.role.name == "relation_labeler" and kwargs == {"run_id": "t1"}
    )
    assert "S3 concept_tree: done: 1 source(s), 3 request(s) sent" in out
    assert "contradictions: same_conflict 1;" in out and "curate tree: exit 0" in out

    resumed = _report(pairs_done_before=True, blocks_done_before=1)
    calls = Calls()
    assert (
        main(_argv(profile, project), runners=make_runners(calls, concept_tree=_tree_double(calls, resumed)))
        == 0
    )
    assert "S3 concept_tree: resumed" in capsys.readouterr().out

    stopped = _report(stopped="BudgetExhausted: spent")
    calls = Calls()
    assert (
        main(_argv(profile, project), runners=make_runners(calls, concept_tree=_tree_double(calls, stopped)))
        == 4
    )
    assert "S3 concept_tree: not_run: stopped (crawl: BudgetExhausted: spent)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("over", "named"),
    [
        ({"concepts.tree.pair_block": 0}, "pair_block"),
        ({"concepts.tree.role": "no_such_role"}, "no_such_role"),
        ({"vlm.roles.relation_labeler.prompt_id": "other_prompt_v0"}, "prompt_id"),
        ({"vlm.roles.relation_labeler.output.format": "text"}, "format"),
    ],
)
def test_a_bad_tree_value_is_refused_before_anything_runs(
    project: Path, capsys: pytest.CaptureFixture[str], over: dict[str, Any], named: str
) -> None:
    calls = Calls()
    runners = make_runners(calls, concept_tree=_tree_double(calls, _report()))
    assert main(_argv(_profile(project, **over), project), runners=runners) == 1
    assert named in capsys.readouterr().err and calls.log == []


def test_a_refused_wire_setting_exits_1_before_storage_opens(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2 (fix round 1): `extra_body` replacing the protected model field passes the schema; the client's exact dry
    build refuses it. Composition runs that build, so the mode exits 1 and no storage is opened."""
    from curation.storage import Storage

    opens: list[int] = []
    real_open = Storage.open

    def counting_open(*a: Any, **k: Any) -> Any:
        opens.append(1)
        return real_open(*a, **k)

    monkeypatch.setattr(Storage, "open", staticmethod(counting_open))
    calls = Calls()
    runners = make_runners(calls, concept_tree=_tree_double(calls, _report(blocks_ran=1)))
    profile = _profile(project, **{"vlm.backends.main.extra_body": {"model": "test-override"}})
    assert (main(_argv(profile, project), runners=runners), opens) == (1, [])
    assert "model" in capsys.readouterr().err and calls.log == []
    control = main(_argv(_profile(project), project), runners=runners)  # the same counter sees a valid run
    assert (control, opens) == (0, [1])


def test_a_runner_set_without_the_tree_is_refused(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    calls = Calls()
    assert main(_argv(_profile(project), project), runners=make_runners(calls)) == 1
    assert "no concept tree runner" in capsys.readouterr().err and calls.log == []


def test_tree_tolerates_the_health_and_reference_sentinels_and_refuses_a_tree_sentinel(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # the dev chain pins the health cuts as an operating point (decision 245), so a health sentinel cannot be loaded
    # there: its tolerance is checked on the read table itself, the reference sentinel through a loaded profile
    unfitted = {"concepts.references.outlier_z": "fit_from_reference_outliers"}
    config = load_profile(_profile(project, **unfitted), project_root=project)
    root = project.resolve()
    assert [p.path for p in config.check_mode("tree", root)] == []  # the tree never reads that cut
    values = thaw(config.values)
    values["concepts"]["health"]["min_coherence"] = Sentinel("fit_from_gt")  # the loader's form of a sentinel
    assert [r.path for r in reads.refusals(values, "tree")] == []
    assert "concepts.health.min_coherence" in [r.path for r in reads.refusals(values, "route")]  # S6 reads it
    calls = Calls()
    runners = make_runners(calls, concept_tree=_tree_double(calls, _report(blocks_ran=1)))
    assert main(_argv(_profile(project, **unfitted), project), runners=runners) == 0
    capsys.readouterr()
    pending = _profile(project, **{"concepts.tree.pair_block": "design_required"})
    assert main(_argv(pending, project), runners=runners) == 1
    err = capsys.readouterr().err
    # refused by the mode check (`curation.profile.MODES["tree"]`), before any stage setting is built
    assert "concepts.tree.pair_block" in err and "in mode 'tree'" in err and len(calls.log) == 1
