"""T-011b: `dedup.candidate_search.index.gpu_layout` and the `compute` values of the two example profiles.

The base example is the GPU-server template (`compute: gpu`, Linux `faiss-gpu`); the dev example overrides it with `cpu`
because Windows has no faiss GPU wheel (N155). A GPU profile must name its layout; a CPU profile may omit it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import load_profile, thaw
from profile_helpers import (
    DEV_EXAMPLE,
    EXAMPLE,
    del_path,
    get_path,
    has_problem,
    load_data,
    problems_of,
    set_path,
)

LAYOUT = "dedup.candidate_search.index.gpu_layout"
COMPUTE = "dedup.candidate_search.compute"


def test_t011b_the_base_example_is_the_gpu_template_and_the_dev_example_runs_the_index_on_the_cpu(
    root: Path,
) -> None:
    base = load_profile(EXAMPLE, project_root=root)
    dev = load_profile(DEV_EXAMPLE, project_root=root)
    assert get_path(thaw(base.values), COMPUTE) == "gpu"
    assert get_path(thaw(dev.values), COMPUTE) == "cpu"
    assert get_path(thaw(base.values), LAYOUT) == "replicate"
    assert get_path(thaw(dev.values), LAYOUT) == "replicate"  # inherited, unused on cpu


@pytest.mark.parametrize("compute", ["cpu", "gpu"])
@pytest.mark.parametrize("layout", ["replicate", "shard"])
def test_t011b_a_layout_is_accepted_and_reaches_the_config(
    root: Path, ready: dict[str, Any], compute: str, layout: str
) -> None:
    set_path(ready, COMPUTE, compute)
    set_path(ready, LAYOUT, layout)
    assert get_path(thaw(load_data(root, ready).values), LAYOUT) == layout


@pytest.mark.parametrize("compute", ["cpu", "gpu"])
@pytest.mark.parametrize("bad", ["mirror", "", 2, True, None])
def test_t011b_an_invalid_layout_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], compute: str, bad: Any
) -> None:
    set_path(ready, COMPUTE, compute)
    set_path(ready, LAYOUT, bad)
    assert any(p.path == LAYOUT for p in problems_of(root, ready))


def test_t011b_a_gpu_profile_without_a_layout_is_refused_and_a_cpu_profile_may_omit_it(
    root: Path, ready: dict[str, Any]
) -> None:
    del_path(ready, LAYOUT)
    set_path(ready, COMPUTE, "cpu")
    assert problems_of(root, ready) == []
    set_path(ready, COMPUTE, "gpu")
    problems = problems_of(root, ready)
    assert has_problem(problems, LAYOUT, "missing_key"), problems
