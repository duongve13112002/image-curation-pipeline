"""T-GPUSTART (decisions 520, 521): the four GPU worker lifecycle keys are read by the `score` mode, so a `ready`
profile that leaves one at `deploy_required` (the shipped value until the dev measurement lands) is refused at load,
naming the key; and they stay out of the stage hash like the teardown clock (`reads.UNHASHED_CLOCKS`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import reads
from profile_helpers import has_problem, problems_of, set_path

KEYS = [
    "gpu_pass.worker_start_timeout_s",
    "gpu_pass.worker_exit_timeout_s",
    "concepts.run.worker_start_timeout_s",
    "concepts.run.worker_exit_timeout_s",
]


@pytest.mark.parametrize("path", KEYS)
def test_deploy_required_in_a_ready_profile_is_refused_by_score(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    assert problems_of(root, ready, "score") == []
    set_path(ready, path, "deploy_required")
    assert has_problem(problems_of(root, ready, "score"), path, "sentinel")


@pytest.mark.parametrize("path", KEYS)
def test_a_lifecycle_key_never_enters_a_stage_hash(ready: dict[str, Any], path: str) -> None:
    set_path(ready, path, 12.5)
    assert all(path not in reads.stage_view(ready, stage) for stage in ("S2", "S3", "S4"))
