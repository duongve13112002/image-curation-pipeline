"""T-RESID item 1 (T-DEVPROV Q3, R-004): a purpose-production profile types no value for a key its chain root leaves to the fit,
unless `fitted.keys` binds it or it is an operating point; the fit's start inputs stay typeable. Real loader, a root file
and a child built by `ready_data`."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from curation.profile import ProfileError, load_profile
from profile_helpers import EXAMPLE, get_path, read_yaml, ready_data, set_path, write_profile

FITTED_KEY = "filters.aspect.flag_above"
TYPED = 3.0
MESSAGE = r"types 3\.0 for a fit-capable key \(fit_from_gt\)"


def _unfitted_example_values(data: dict[str, Any], example: dict[str, Any]) -> None:
    """Keep unrelated example fit outputs unfitted in production test profiles."""
    for name, value in example.items():
        if name not in data:
            continue
        if isinstance(value, dict) and isinstance(data[name], dict):
            _unfitted_example_values(data[name], value)
        elif value in ("fit_from_gt", "fit_from_audit"):
            data[name] = value


def child_of_root(
    root: Path,
    *,
    sentinel: str = "fit_from_gt",
    purpose: str = "production",
    key: str = FITTED_KEY,
    value: Any = TYPED,
) -> dict[str, Any]:
    """A root file holding `key` as a fit-written sentinel, and a child (purpose `purpose`) that types a value for it."""
    base = ready_data(root)
    original = copy.deepcopy(base)
    _unfitted_example_values(base, read_yaml(root, EXAMPLE))
    for point in base["fit"].get("operating_points", []):
        for point_key in point["keys"]:
            set_path(base, point_key, get_path(original, point_key))
    set_path(base, key, sentinel)
    write_profile(root, base, "base.yaml")
    child: dict[str, Any] = {
        "schema_version": base["schema_version"],
        "extends": "base.yaml",
        "status": "ready",
    }
    child["purpose"] = purpose
    set_path(child, key, value)
    return child


def load(root: Path, child: dict[str, Any], name: str = "child.yaml") -> Any:
    return load_profile(write_profile(root, child, name), project_root=root)


def test_a_typed_value_over_a_root_sentinel_is_refused_in_a_production_profile(root: Path) -> None:
    with pytest.raises(ProfileError, match=MESSAGE) as caught:
        load(root, child_of_root(root))
    assert [p.path for p in caught.value.problems] == [FITTED_KEY]


def test_the_audit_sentinel_is_refused_too(root: Path) -> None:
    key = "dedup.near_dup.phash_hamming_max"
    with pytest.raises(ProfileError, match=r"types 6 for a fit-capable key \(fit_from_audit\)"):
        load(root, child_of_root(root, sentinel="fit_from_audit", key=key, value=6))


def test_a_smoke_profile_may_type_it(root: Path) -> None:
    config = load(root, child_of_root(root, purpose="smoke"))
    assert config.get(FITTED_KEY) == TYPED


def test_a_bench_sentinel_is_not_a_fit_written_one(root: Path) -> None:
    """Other producers (`fit_from_bench`) keep their own provenance; only the fit mode's sentinels are guarded."""
    base = ready_data(root)
    set_path(base, FITTED_KEY, "fit_from_bench")
    write_profile(root, base, "base.yaml")
    child: dict[str, Any] = {
        "schema_version": base["schema_version"],
        "extends": "base.yaml",
        "status": "ready",
    }
    set_path(child, FITTED_KEY, TYPED)
    assert load(root, child).get(FITTED_KEY) == TYPED


def test_a_one_file_production_profile_requires_fit_provenance(root: Path) -> None:
    data = ready_data(root)
    data["purpose"] = "production"
    with pytest.raises(ProfileError, match="fit"):
        load(root, data, "single.yaml")


def test_a_fitted_key_list_binds_the_value_to_its_record(root: Path) -> None:
    """Listing the key sends it to the fit-record rule: with no record the profile is refused by that rule, not this one."""
    child = child_of_root(root)
    child["fitted"] = {
        "origin": "dev",
        "evidence": ["evidence/fit/none/fit_evidence.md"],
        "keys": [FITTED_KEY],
    }
    with pytest.raises(ProfileError) as caught:
        load(root, child)
    assert not any(p.path == FITTED_KEY and "fit-capable key" in p.message for p in caught.value.problems)
    assert any(p.path.startswith("fitted.") for p in caught.value.problems)


def test_an_operating_point_may_be_typed(root: Path) -> None:
    key = "concepts.health.min_coherence"
    rank_key = "concepts.health.coherence_rank_fraction"
    child = child_of_root(root, key=key)
    child["fit"] = {
        "operating_points": [
            {
                "keys": [key, rank_key],
                "decision": 245,
                "source": "evidence/fit/x/fit_evidence.md",
            }
        ]
    }
    set_path(child, key, 0.9)
    set_path(child, rank_key, 0.4878)
    config = load(root, child)
    assert config.get(key) == 0.9
    assert config.get(rank_key) == 0.4878


@pytest.mark.parametrize(
    "key", ("integrity.min_side_px", "embedding.main_model.chosen", "router.precision_target")
)
def test_the_start_inputs_stay_typeable(root: Path, key: str) -> None:
    """Non-default override for the exemption: each start input typed in a production child loads."""
    child = child_of_root(root, key=key)
    value = get_current(ready_data(root), key)
    set_path(child, key, value)
    assert load(root, child).get(key) == value


def get_current(data: dict[str, Any], dotted: str) -> Any:
    cur: Any = data
    for part in dotted.split("."):
        cur = cur[part]
    return cur


def test_the_shipped_production_profiles_load() -> None:
    """The repository's own production chain (proposal, fitted, deploy example) keeps loading under the rule."""
    repo = Path(__file__).resolve().parents[2]
    for name in (
        "configs/curation.server.proposal.yaml",
        "configs/curation.server.fitted.yaml",
        "configs/curation.server.deploy.example.yaml",
    ):
        load_profile(repo / name, project_root=repo)
