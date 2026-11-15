"""T-REFITFIX (B): the loader tells a fit-written key (a sentinel at the root of the `extends` chain) from a key with a
concrete inherited default. The "fitted but not listed" rule checks the first kind only; a one-file profile has no
inherited default, so it keeps the strict rule. Real loader, standalone profiles built by `ready_data`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from curation.profile import ProfileError, load_profile
from curation.profile.load import root_sentinel_paths
from curation.profile.yamlio import parse_yaml
from profile_helpers import ready_data, set_path, write_profile

LISTED = "filters.aspect.flag_above"
DROPPED = "filters.min_side.flag_below"
REL = "evidence/fit/r-1/fit_evidence.md"


def cite(root: Path, data: dict[str, Any], keys: list[str]) -> None:
    """A `fitted` block (no `records`) listing `keys`, and the record of a run that adopted LISTED and DROPPED."""
    directory = root / "evidence" / "fit" / "r-1"
    directory.mkdir(parents=True)
    (directory / "fit_evidence.md").write_text("# evidence\n", encoding="utf-8")
    record = {"origin": "dev", "values": {k: data_value(data, k) for k in (LISTED, DROPPED)}}
    (directory / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    data["fitted"] = {"origin": "dev", "evidence": [REL], "keys": keys}


def data_value(data: dict[str, Any], dotted: str) -> Any:
    node: Any = data
    for part in dotted.split("."):
        node = node[part]
    return node


def test_the_root_sentinel_paths_of_a_tree() -> None:
    text = "a: fit_from_gt\nb: {c: fit_from_audit, d: 1, e: 'fit_from_gt'}\nf: [fit_from_gt]\n"
    tree = parse_yaml(text, "t.yaml")
    assert root_sentinel_paths(tree) == {"a", "b.c"}  # a quoted word is text, a list is not walked


def test_a_one_file_profile_keeps_the_strict_rule(root: Path) -> None:
    data = ready_data(root)
    cite(root, data, [LISTED])  # DROPPED is adopted by the record, equal in the profile, and listed nowhere
    with pytest.raises(ProfileError, match=r"'filters\.min_side\.flag_below' was fitted but is not listed"):
        load_profile(write_profile(root, data), project_root=root)
    cite_all = ready_data(root)
    (root / "evidence").rename(root / "evidence-old")
    cite(root, cite_all, [LISTED, DROPPED])
    load_profile(write_profile(root, cite_all, "all.yaml"), project_root=root)  # both listed: accepted


def two_files(root: Path, *, sentinel_at_root: bool) -> Path:
    """A root profile and a child that holds the `fitted` block; DROPPED is a sentinel or a concrete value at the root."""
    base = ready_data(root)
    child_data: dict[str, Any] = {}
    if sentinel_at_root:
        set_path(base, DROPPED, "fit_from_gt")
        set_path(child_data, DROPPED, 256)  # the fitted value, in the child
    cited = yaml.safe_load(yaml.safe_dump(base))
    if sentinel_at_root:
        set_path(cited, DROPPED, 256)
    cite(root, cited, [LISTED])  # writes the record; DROPPED is not listed
    write_profile(root, base, "base.yaml")
    child: dict[str, Any] = {
        "schema_version": base["schema_version"],
        "extends": "base.yaml",
        "status": "ready",
        "purpose": base["purpose"],
        "fitted": cited["fitted"],
        **child_data,
    }
    return write_profile(root, child, "child.yaml")


def test_a_chain_whose_root_holds_a_concrete_default_does_not_call_it_fitted(root: Path) -> None:
    config = load_profile(two_files(root, sentinel_at_root=False), project_root=root)
    assert config.values["filters"]["min_side"]["flag_below"] == 256


def test_a_chain_whose_root_holds_a_sentinel_still_refuses_the_unlisted_fitted_key(root: Path) -> None:
    child = two_files(root, sentinel_at_root=True)
    with pytest.raises(ProfileError, match=r"'filters\.min_side\.flag_below' was fitted but is not listed"):
        load_profile(child, project_root=root)
