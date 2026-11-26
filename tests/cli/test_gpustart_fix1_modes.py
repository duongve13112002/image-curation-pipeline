"""T-GPUSTART fix round 1 (R2-5, D2-5): the four GPU worker keys are validated only by the builders of the stages that
start GPU workers (S2, S3, S4), never by a mode that runs none of them. The stage run functions are labelled doubles
(`cli_doubles`); the profile loader, the stage settings and the storage layer are real."""

from __future__ import annotations

from pathlib import Path

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main

# test-only: the four machine-measured worker keys, left at the base profile's `deploy_required` sentinel
WORKER_KEYS = (
    "gpu_pass.worker_start_timeout_s",
    "gpu_pass.worker_exit_timeout_s",
    "concepts.run.worker_start_timeout_s",
    "concepts.run.worker_exit_timeout_s",
)


def _unmeasured(root: Path) -> Path:
    return write_ready(root, dict.fromkeys(WORKER_KEYS, "deploy_required"), name="unmeasured.yaml")


def test_route_runs_on_a_profile_whose_worker_keys_are_not_measured_yet(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code = main(
        ["route", "--profile", str(_unmeasured(root)), "--project-root", str(root), "--run-id", "r1"],
        runners=make_runners(calls),
    )
    err = capsys.readouterr().err
    assert (code, err) == (0, "") and calls.names() == ["router", "adjudication"]


def test_the_s2_s3_and_s4_bounds_refuse_an_unmeasured_worker_key(root: Path) -> None:
    from curation.concepts import ConceptsSettings
    from curation.concepts.errors import ConceptsConfigError
    from curation.dedup import vram
    from curation.gpu_pass import GpuPassSettings
    from curation.gpu_pass.settings import GpuPassConfigError
    from curation.profile import load_profile

    config = load_profile(_unmeasured(root), project_root=root)
    gpu = GpuPassSettings.from_config(config)  # loads: a mode without S2 builds it too
    with pytest.raises(GpuPassConfigError, match=r"gpu_pass\.worker_start_timeout_s"):
        _ = gpu.worker_bounds
    with pytest.raises(GpuPassConfigError, match=r"gpu_pass\.worker_exit_timeout_s"):
        vram._exit_s(gpu)
    with pytest.raises(ConceptsConfigError, match=r"concepts\.run\.worker_start_timeout_s"):
        ConceptsSettings.from_config(config).run.bounds(0.3)


def test_score_refuses_the_unmeasured_worker_keys_before_any_stage(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code = main(
        ["score", "--profile", str(_unmeasured(root)), "--project-root", str(root), "--run-id", "s1"],
        runners=make_runners(calls),
    )
    err = capsys.readouterr().err
    assert code == 1 and calls.log == []
    assert "gpu_pass.worker_start_timeout_s" in err
