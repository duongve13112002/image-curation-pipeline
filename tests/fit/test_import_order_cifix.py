"""Package imports must succeed regardless of which side is imported first."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "curation.ground_truth.concept_review",
        "curation.ground_truth.concept_pairs",
        "curation.ground_truth.concept_judge_cli",
        "curation.fit.pairs",
        "curation.fit.run",
        "curation.fit",
    ],
)
def test_fresh_import_order(module: str) -> None:
    src = Path(__file__).resolve().parents[2] / "src"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(src), env.get("PYTHONPATH", "")))
    script = (
        "import importlib; "
        f"importlib.import_module({module!r}); "
        "from curation.fit import RunReport, run_experiments, run_fit; "
        "from curation.fit.run import RunReport as R, run_experiments as e, run_fit as f; "
        "assert (RunReport, run_experiments, run_fit) == (R, e, f)"
    )
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_lazy_public_api_discovery() -> None:
    script = (
        "import curation.fit as fit; "
        "names = {'RunReport', 'run_experiments', 'run_fit'}; "
        "assert names <= set(fit.__all__); "
        "assert names <= set(dir(fit)); "
        "assert names.isdisjoint(vars(fit))"
    )
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_unknown_fit_attribute() -> None:
    import curation.fit as fit

    name = "unknown_fit_attribute"
    with pytest.raises(AttributeError):
        getattr(fit, name)
