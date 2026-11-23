"""T-030 Part 3 (decision 425): the profile key `gpu_pass.schedule.mode`.

The key is required, `eager` in every shipped profile, and an eager profile keeps every hash it had before the key
existed (design D4): the four pinned values below were measured at `4abaf2a`, before the change.

Platform note (Linux and Python 3.11): pure data validation of YAML text; no OS call beyond the project root fixture."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from curation.profile import load_profile, thaw
from curation.profile.config import SCHEDULE_PATH, canonical_bytes, hashed_values
from profile_helpers import REPO, del_path, has_problem, load_data, problems_of, set_path

# measured at 4abaf2a with `python -B -m curation.profile <file> --project-root .` (tasks/active/T-030.md, design D4)
PINNED = {
    "configs/curation.example.yaml": "sha256:109ff3f203c9d5745346ca3171f267a14e97930badcc8654a9f702fcbc870f87",
    "configs/curation.dev.example.yaml": "sha256:cb6d04abaa828e5519856848045e310fb47e6829d6a48a47b28d41cc8ebe0b76",
    "configs/curation.server.proposal.yaml": "sha256:1e7bef2aba5b89fcf1209252ff8c6af1805222fec692ea574434b9675068c1ec",
    "configs/curation.dev.e2elarge.yaml": "sha256:b5151259ee7689bec5f50a201bca61b3d05ec4093ce3435fd57a152736a8cdee",
}


# Same eager profile identity at 48c4789, after the two T-030PP operational clocks were declared.
WITH_CLOCKS = {
    "configs/curation.example.yaml": "sha256:1a99591cc426f6b626aa1da73201eede2a9795485ea250e888bfd5ed6d7f9071",
    "configs/curation.dev.example.yaml": "sha256:165496adf53e8b11f259b991dffe35e94a4ba0d5089a5421c92c4f8af8840b1a",
    "configs/curation.server.proposal.yaml": "sha256:8416c23f28ff1cc50fba1c0595f61ee38068b31e675290e34163f38e10f7668b",
    "configs/curation.dev.e2elarge.yaml": "sha256:4c568c1a8f544699ab64e15dd21003adb1fbfa05fbc3cccbab02ff1547e9ed9c",
}


@pytest.mark.parametrize("name", sorted(PINNED))
def test_a_shipped_profile_is_eager_and_keeps_its_hash(name: str) -> None:
    config = load_profile(REPO / name, project_root=REPO)
    assert config.get(SCHEDULE_PATH) == "eager"
    assert config.config_hash() == WITH_CLOCKS[name]
    legacy = thaw(hashed_values(config.values))
    del legacy["runtime"]["teardown_timeout_s"], legacy["storage"]["map_timeout_s"]
    assert "sha256:" + hashlib.sha256(canonical_bytes(legacy)).hexdigest() == PINNED[name]


def test_an_eager_profile_hashes_no_schedule_key_and_lazy_does(root: Path, ready: dict[str, Any]) -> None:
    eager = load_data(root, ready)
    set_path(ready, SCHEDULE_PATH, "lazy")
    lazy = load_data(root, ready)  # the non-default value is accepted at the inspect level
    assert lazy.get(SCHEDULE_PATH) == "lazy"
    assert b'"schedule"' not in eager.canonical_json()
    assert b'"schedule":{"mode":"lazy"}' in lazy.canonical_json()
    assert eager.config_hash() != lazy.config_hash()
    assert SCHEDULE_PATH not in eager.stage_view("S2")
    assert lazy.stage_view("S2")[SCHEDULE_PATH] == "lazy"
    views_eager, views_lazy = eager.stage_hash_inputs(), lazy.stage_hash_inputs()
    assert b"schedule" not in views_eager["S2"]
    assert views_eager["S2"] != views_lazy["S2"]
    # the key is read by S2 only: no other stage's hash input moves with it
    assert {s for s in views_eager if views_eager[s] != views_lazy[s]} == {"S2"}


def test_hashed_values_drops_only_the_eager_block() -> None:
    eager: dict[str, Any] = {"gpu_pass": {"compute": "gpu", "schedule": {"mode": "eager"}}, "x": 1}
    lazy = {"gpu_pass": {"compute": "gpu", "schedule": {"mode": "lazy"}}, "x": 1}
    assert hashed_values(eager) == {"gpu_pass": {"compute": "gpu"}, "x": 1}
    assert eager["gpu_pass"]["schedule"] == {"mode": "eager"}  # the input is not changed
    assert hashed_values(lazy) is lazy
    assert hashed_values({"x": 1}) == {"x": 1}  # no block: left alone (the loader refuses it)


@pytest.mark.parametrize("value", ["sometimes", None, True, 1, {"mode": "eager"}], ids=repr)
def test_another_value_is_refused(root: Path, ready: dict[str, Any], value: Any) -> None:
    set_path(ready, SCHEDULE_PATH, value)
    assert has_problem(problems_of(root, ready), SCHEDULE_PATH)


@pytest.mark.parametrize("path", [SCHEDULE_PATH, "gpu_pass.schedule"])
def test_a_missing_key_is_refused_by_name(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    assert has_problem(problems_of(root, ready), path)


def test_an_unknown_key_of_the_block_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "gpu_pass.schedule.late", ["watermark_p"])  # the late slots are derived, never typed
    assert has_problem(problems_of(root, ready), "gpu_pass.schedule.late")


def test_lazy_is_refused_in_fit_mode_and_names_the_key(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, SCHEDULE_PATH, "lazy")
    found = [p for p in problems_of(root, ready, "fit") if p.path == SCHEDULE_PATH]
    assert found and "reads the scores of every content" in found[0].message
    set_path(ready, SCHEDULE_PATH, "eager")
    assert not has_problem(problems_of(root, ready, "fit"), SCHEDULE_PATH)


@pytest.mark.parametrize("mode", ["score", "route", "decide"])
def test_lazy_is_accepted_in_score_route_and_decide(root: Path, ready: dict[str, Any], mode: str) -> None:
    """The late pass, the S5 split and the freshness chain exist: only `fit` refuses the lazy schedule."""
    set_path(ready, SCHEDULE_PATH, "lazy")
    assert not has_problem(problems_of(root, ready, mode), SCHEDULE_PATH)
    assert not problems_of(root, ready, mode)  # nothing else of the ready profile depends on the mode
