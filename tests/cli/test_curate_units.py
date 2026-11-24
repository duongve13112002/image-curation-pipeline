"""The parts of `curate` that need no profile: exit-code rule, summary converters, the chain executor, the mode table, the entry
points. A double here is named as one."""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from cli_doubles import Calls, make_runners
from curation.cli import compose
from curation.cli import outcome as oc
from curation.cli.compose import PROFILE_MODES, Step, execute
from curation.cli.outcome import Outcome, exit_code
from curation.profile import MODES

REPO = Path(__file__).resolve().parents[2]


# ---- exit codes ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("outcomes", "code"),
    [
        ([Outcome("a", "done"), Outcome("b", "resumed")], 0),
        ([Outcome("a", "done"), Outcome("b", "not_run", "why")], 4),
        ([Outcome("a", "done", sub_not_run=2)], 4),
        ([Outcome("a", "failed"), Outcome("b", "not_run")], 3),  # a failure beats a `not_run`
        ([Outcome("a", "failed"), Outcome("b", "skipped")], 3),
        ([], 0),
    ],
)
def test_exit_code_rule(outcomes: list[Outcome], code: int) -> None:
    assert exit_code(outcomes) == code


def test_exit_codes_are_distinct() -> None:
    codes = [oc.EXIT_OK, oc.EXIT_REFUSED, oc.EXIT_USAGE, oc.EXIT_FAILED, oc.EXIT_NOT_RUN]
    assert codes == [0, 1, 2, 3, 4] and len(set(codes)) == 5


# ---- the mode table -----------------------------------------------------------------------------------------------------
def test_every_profile_mode_named_by_a_command_mode_exists_in_the_profile_table() -> None:
    for mode, profile_modes in PROFILE_MODES.items():
        # `context-export` reads no profile-mode table: it is gated by `create_context.enabled` (T-CTXGEN)
        assert (profile_modes or mode == "context-export") and set(profile_modes) <= set(MODES), mode
    # `timings` (T-030) runs no stage and reads no profile-mode table
    assert compose.MODES == (*PROFILE_MODES, "fit", "timings") and "apply" not in compose.MODES


# ---- executor -----------------------------------------------------------------------------------------------------------
def _step(name: str, status: str, log: list[str], *needs: str) -> Step:
    def run() -> list[Outcome]:
        log.append(name)
        return [Outcome(name, status)]

    return Step(name, run, needs)


def test_a_skipped_step_also_skips_the_steps_that_need_it_in_the_same_pass() -> None:
    log: list[str] = []
    steps = [
        _step("a", "failed", log),
        _step("b", "done", log, "a"),
        _step("c", "done", log, "b"),
        _step("d", "done", log, "c"),
        _step("e", "done", log),
    ]
    out = execute(steps, parallel=False)
    assert log == ["a", "e"] and [o.status for o in out] == [
        "failed",
        "skipped",
        "skipped",
        "skipped",
        "done",
    ]


def test_a_not_run_need_does_not_block() -> None:
    log: list[str] = []
    out = execute([_step("a", "not_run", log), _step("b", "done", log, "a")], parallel=True)
    assert log == ["a", "b"] and [o.status for o in out] == ["not_run", "done"]


def test_an_exception_of_a_step_is_an_outcome_and_the_others_finish() -> None:
    def boom() -> list[Outcome]:
        raise ValueError("bad shard\nmore")

    log: list[str] = []
    out = execute([Step("a", boom), _step("b", "done", log)], parallel=True)
    assert out[0] == Outcome("a", "failed", "ValueError: bad shard") and log == ["b"]


def test_a_need_the_chain_does_not_have_is_reported_not_looped_on() -> None:
    out = execute([_step("a", "done", [], "ghost")], parallel=False)
    assert out[0].status == "failed" and "ghost" in out[0].detail


# ---- converters ---------------------------------------------------------------------------------------------------------
def test_gpu_pass_failures_and_untaken_shards_are_a_failure() -> None:
    from curation.gpu_pass.run import PassReport

    r = PassReport("h", failed={"s1": "OOM"}, unfinished=["s2"])
    o = oc.from_gpu_pass(r)
    assert o.status == "failed" and "s1" in o.detail and "OOM" in o.detail and "s2" in o.detail
    assert oc.from_gpu_pass(PassReport("h", vram_error="not back to baseline")).status == "failed"
    assert oc.from_gpu_pass(PassReport("h")).status == "done"  # nothing planned: not claimed as resumed


def test_free_style_only_run_says_s3_had_nothing_to_do() -> None:
    from curation.concepts.run import ConceptsReport

    assert oc.from_concepts(ConceptsReport()).detail.startswith("no folder-mode source")


# ---- entry points ---------------------------------------------------------------------------------------------------------
def test_the_console_script_target_exists() -> None:
    scripts = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    module, _, attr = scripts["curate"].partition(":")
    assert module == "curation.cli" and callable(getattr(__import__(module, fromlist=[attr]), attr))


def _child_env() -> dict[str, str]:
    # the child does not inherit pytest's `pythonpath` setting, only the environment (CI does not install the package)
    return {**os.environ, "PYTHONPATH": str(Path(__file__).parents[2] / "src")}


def test_the_entry_imports_no_model_or_image_library() -> None:
    # decode workers re-import the launching module: a `cv2` or `torch` pulled in by the entry would load in every worker (N125)
    code = "import sys, curation.cli; assert not {'cv2', 'torch', 'faiss'} & set(sys.modules), sorted(sys.modules)"
    run = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=_child_env(),
    )
    assert run.returncode == 0, run.stderr[-400:]


def test_python_dash_m_curation_prints_help_and_exits_zero() -> None:
    run = subprocess.run(
        [sys.executable, "-m", "curation", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=_child_env(),
    )
    assert (
        run.returncode == 0
        and "score,route,decide,review-export,review-import,review-run,context-export,tree,fit"
        in run.stdout.replace("\n", "").replace(" ", "")
    )


def test_make_runners_override_replaces_one_double() -> None:
    calls = Calls()
    seen: list[str] = []
    override: Callable[..., object] = lambda *a, **k: seen.append("x")  # noqa: E731
    assert make_runners(calls, decode=override).decode is override
