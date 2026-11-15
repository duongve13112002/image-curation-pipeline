"""T-REFITFIX (B): the loader tells a fit-written key from a key that merely holds an inherited default. The "fitted but not
listed" rule is skipped only when the key's value equals what the parent files of the file holding `fitted` give it (a
sentinel, in any parent file, never equals a fitted value); a one-file profile has no parents, so it keeps the strict rule.
Real loader, standalone profiles built by `ready_data`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from curation.profile import ProfileError, load_profile
from curation.profile.load import flat_values
from curation.profile.sentinels import Sentinel
from profile_helpers import ready_data, set_path, write_profile

LISTED = "filters.aspect.flag_above"
DROPPED = "filters.min_side.flag_below"
REL = "evidence/fit/r-1/fit_evidence.md"
NOT_LISTED = r"'filters\.min_side\.flag_below' was fitted but is not listed"


def cite(root: Path, data: dict[str, Any], adopted: Any) -> dict[str, Any]:
    """The record of a run that adopted LISTED (its value in `data`) and DROPPED (`adopted`), and the `fitted` block that
    lists LISTED only: DROPPED is the key a hand edit dropped from the list."""
    directory = root / "evidence" / "fit" / "r-1"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "fit_evidence.md").write_text("# evidence\n", encoding="utf-8")
    listed = data["filters"]["aspect"]["flag_above"]
    record = {"origin": "dev", "values": {LISTED: listed, DROPPED: adopted}}
    (directory / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    return {"origin": "dev", "evidence": [REL], "keys": [LISTED]}


def test_flat_values_walks_mappings_and_keeps_lists_whole() -> None:
    assert flat_values({"a": {"b": 1, "c": {}}, "d": [1, 2], "e": Sentinel("fit_from_gt")}) == {
        "a.b": 1,
        "a.c": {},
        "d": [1, 2],
        "e": Sentinel("fit_from_gt"),
    }


def test_a_one_file_profile_keeps_the_strict_rule(root: Path) -> None:
    data = ready_data(root)
    data["fitted"] = cite(root, data, data["filters"]["min_side"]["flag_below"])
    with pytest.raises(ProfileError, match=NOT_LISTED):
        load_profile(write_profile(root, data), project_root=root)
    data["fitted"]["keys"] = [LISTED, DROPPED]  # both listed: accepted
    load_profile(write_profile(root, data, "all.yaml"), project_root=root)


def chain(root: Path, *, root_value: Any, middle: Any = None, child: Any = None, adopted: Any = None) -> Path:
    """A root file, an optional middle file and a child that holds the `fitted` block; each sets DROPPED when given a value.
    The record adopted `adopted` (the child's value, else the value the parents leave)."""
    base = ready_data(root)
    set_path(base, DROPPED, root_value)
    write_profile(root, base, "base.yaml")
    parent, standing = "base.yaml", root_value
    if middle is not None:
        mid: dict[str, Any] = {"schema_version": base["schema_version"], "extends": parent}
        set_path(mid, DROPPED, middle)
        write_profile(root, mid, "middle.yaml")
        parent, standing = "middle.yaml", middle
    top: dict[str, Any] = {
        "schema_version": base["schema_version"],
        "extends": parent,
        "status": "ready",
        "purpose": base["purpose"],
    }
    if child is not None:
        set_path(top, DROPPED, child)
        standing = child
    top["fitted"] = cite(root, base, standing if adopted is None else adopted)
    return write_profile(root, top, "child.yaml")


def test_a_chain_whose_parents_hold_a_concrete_default_does_not_call_it_fitted(root: Path) -> None:
    config = load_profile(chain(root, root_value=256), project_root=root)
    assert config.values["filters"]["min_side"]["flag_below"] == 256  # equals the inherited default: no claim


def test_a_chain_whose_root_holds_a_sentinel_still_refuses_the_unlisted_fitted_key(root: Path) -> None:
    child = chain(root, root_value="fit_from_gt", child=256)
    with pytest.raises(ProfileError, match=NOT_LISTED):
        load_profile(child, project_root=root)


def test_a_sentinel_set_by_a_middle_file_is_checked_too(root: Path) -> None:
    """Review finding 1: the root holds a concrete value, a middle file makes it a sentinel, the overlay fits it."""
    child = chain(root, root_value=256, middle="fit_from_gt", child=256)
    with pytest.raises(ProfileError, match=NOT_LISTED):
        load_profile(child, project_root=root)


def test_a_fitted_value_that_differs_from_the_inherited_default_is_checked(root: Path) -> None:
    """Review finding 2: the profile holds 512 against an inherited 256; the record adopted 512 and the list does not."""
    child = chain(root, root_value=256, child=512)
    with pytest.raises(ProfileError, match=NOT_LISTED):
        load_profile(child, project_root=root)


def test_the_inherited_default_is_the_merge_of_the_parents_not_the_root_alone(root: Path) -> None:
    """A middle file moves the default to 300; a child that holds 300 holds the inherited default, one that holds 256
    (the root's value) differs from it."""
    assert load_profile(chain(root, root_value=256, middle=300, child=300), project_root=root)
    with pytest.raises(ProfileError, match=NOT_LISTED):
        load_profile(chain(root, root_value=256, middle=300, child=256), project_root=root)
