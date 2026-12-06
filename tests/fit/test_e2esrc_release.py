"""T-E2ESRC (defect 2): a fit release must not let an ancestor's fitted value come back through the `extends` chain.

A top overlay (the file the fit writes) extends the dev-fitted file, which is itself a fit holder (the shape of the e2e
procedure: `runs/e2elarge/overlay.yaml` over `configs/curation.dev.fitted.yaml`). The experiments are labelled doubles
(`FitResult`); the overlay merge, the writer, the reload and the loader rules are real.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from test_fit_merge import _block, _fit, _loaded

import curation.fit.overlay as fit_overlay
from curation.fit.errors import FitError
from curation.fit.overlay import MARKER, Previous, generated_block, merge, parent_fitted_values, read_previous
from curation.fit.result import FITTED, FitResult, not_run
from curation.profile import ProfileError, load_profile
from curation.profile.sentinels import Sentinel

KEY = "router.candidate_p_min"  # `fit_from_gt` in the root profile (configs/curation.example.yaml)
ANCHOR = {"filters.min_side.flag_below": 256}
ANCESTOR_VALUE, TOP_VALUE = 0.5, 0.7


def fitted(name: str, values: dict[str, Any]) -> FitResult:
    return FitResult(name, FITTED, "labelled double", values=values)


def top_overlay(configs: Path, name: str = "top.yaml", extends: str = "curation.dev.fitted.yaml") -> Path:
    """A second fit holder above the dev-fitted file, with an empty generated region."""
    head = (configs / "curation.dev.fitted.yaml").read_text(encoding="utf-8").split(MARKER, 1)[0]
    text = head.replace("extends: curation.dev.siglip.example.yaml", f"extends: {extends}")
    assert f"extends: {extends}" in text
    path = configs / name
    path.write_text(text.rstrip("\n") + f"\n\n{MARKER}\n", encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def chain(project: Path, unfitted: Path) -> tuple[Path, Path]:
    """(ancestor, top): the ancestor holds KEY = 0.5 and the anchor; the top overlay adopted KEY = 0.7 and the anchor."""
    ancestor = unfitted / "curation.dev.fitted.yaml"
    _fit(
        ancestor,
        project,
        "r-0",
        [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: ANCESTOR_VALUE})],
        ["sc"],
    )
    top = top_overlay(unfitted)
    _fit(top, project, "r-1", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    assert _loaded(top, project)["router"]["candidate_p_min"] == TOP_VALUE
    return ancestor, top


def effective(top: Path, project: Path) -> Any:
    return load_profile(top, project_root=project).values["router"]["candidate_p_min"]


def test_a_released_key_no_longer_resolves_to_the_ancestors_fitted_value(project: Path, chain: Any) -> None:
    _, top = chain
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"])
    value = effective(top, project)
    assert isinstance(value, Sentinel) and value.name == "fit_from_gt"  # before the fix: the ancestor's 0.5
    block = _block(top)
    assert block["released"] == [KEY] and KEY not in block["keys"]
    assert (
        _loaded(top, project)["filters"]["min_side"]["flag_below"] == 256
    )  # (b) a still-adopted key is unchanged


def test_the_ancestor_alone_still_resolves_to_its_own_value(project: Path, chain: Any) -> None:
    ancestor, top = chain
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"])
    assert _loaded(ancestor, project)["router"]["candidate_p_min"] == ANCESTOR_VALUE


def test_a_released_key_is_restored_again_on_the_next_run_and_leaves_the_list_when_adopted(
    project: Path, chain: Any
) -> None:
    _, top = chain
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"])
    _fit(top, project, "r-3", [fitted("anchor", dict(ANCHOR))], ["sc"])  # an unrelated run keeps the release
    assert _block(top)["released"] == [KEY] and isinstance(effective(top, project), Sentinel)
    previous = read_previous(top, project)  # the round trip: the writer's own file is read back
    assert previous.restored == {KEY: "fit_from_gt"} and KEY not in previous.values
    _fit(top, project, "r-4", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: 0.6})], ["sc"])
    assert "released" not in _block(top) and effective(top, project) == 0.6


def test_a_child_layer_may_state_the_value_of_a_released_key(
    project: Path, unfitted: Path, chain: Any
) -> None:
    _, top = chain
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"])
    child = unfitted / "child.yaml"
    child.write_text("extends: top.yaml\nrouter:\n  candidate_p_min: 0.0\n", encoding="utf-8", newline="\n")
    assert load_profile(child, project_root=project).values["router"]["candidate_p_min"] == 0.0


def test_a_child_cannot_override_a_still_adopted_key(project: Path, unfitted: Path, chain: Any) -> None:
    _, top = chain
    child = unfitted / "child.yaml"
    child.write_text("extends: top.yaml\nrouter:\n  candidate_p_min: 0.0\n", encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError, match="fit record adopted"):
        load_profile(child, project_root=project)


def test_a_release_with_no_ancestor_value_writes_nothing_extra(project: Path, unfitted: Path) -> None:
    """The canonical chain (the overlay is the dev-fitted file over the example): the sentinel comes from the root already."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    _fit(
        overlay, project, "r-2", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"]
    )
    assert "released" not in _block(overlay) and parent_fitted_values(overlay, project) == {}
    assert isinstance(effective(overlay, project), Sentinel)


def test_a_middle_file_that_overrides_a_fitted_key_is_refused_not_overwritten(
    project: Path, unfitted: Path
) -> None:
    """F5: a middle file's value on a key the holder fitted is refused by the loader; the fit reports it."""
    ancestor = unfitted / "curation.dev.fitted.yaml"
    _fit(
        ancestor,
        project,
        "r-0",
        [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: ANCESTOR_VALUE})],
        ["sc"],
    )
    middle = unfitted / "middle.yaml"
    middle.write_text(
        "extends: curation.dev.fitted.yaml\npurpose: smoke\nrouter:\n  candidate_p_min: 0.9\n",
        encoding="utf-8",
        newline="\n",
    )
    top = top_overlay(unfitted, extends="middle.yaml")
    # the loader refuses a child that overrides a fit-adopted key (R-004), so the parent chain does not load and the fit
    # says so; it never restores over a value it cannot account for
    with pytest.raises(FitError, match="parent chain of top.yaml does not load"):
        parent_fitted_values(top, project)


def test_the_operating_point_value_of_a_parent_is_never_restored(monkeypatch: pytest.MonkeyPatch) -> None:
    """F4 (pure merge, one labelled double: the key is declared eligible): the user's parent value is not replaced."""
    monkeypatch.setattr(fit_overlay, "ineligible_reason", lambda key: None)
    previous = Previous({KEY: 0.7}, {KEY: "rep/1"}, {KEY: "cand"}, {"rep/1": frozenset({"sc"})})
    merged = merge(
        previous,
        [not_run("cand", "x")],
        ["rep/2"],
        ["sc"],
        {KEY: "the user's point"},
        None,
        {KEY: "fit_from_gt"},
    )
    assert KEY in merged.released and merged.restored == {}


def test_a_region_that_only_releases_loads(project: Path, unfitted: Path) -> None:
    """F9: every value released and nothing kept: the block has empty `keys` and still loads."""
    ancestor = unfitted / "curation.dev.fitted.yaml"
    _fit(ancestor, project, "r-0", [fitted("cand", {KEY: ANCESTOR_VALUE})], ["sc"])
    top = top_overlay(unfitted)
    _fit(top, project, "r-1", [fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    _fit(top, project, "r-2", [not_run("cand", "labelled double")], ["sc"])
    block = _block(top)
    assert (
        block["keys"] == [] and block["released"] == [KEY] and isinstance(effective(top, project), Sentinel)
    )
    assert read_previous(top, project).restored == {KEY: "fit_from_gt"}


def test_a_hand_edited_released_list_is_refused(project: Path, chain: Any) -> None:
    """F6: a key both fitted and released, or a released key with no value, is refused by the loader and by the writer."""
    _, top = chain
    text = top.read_text(encoding="utf-8")
    both = text.replace("\n  keys:\n", f"\n  released:\n  - {KEY}\n  keys:\n", 1)
    assert both != text
    top.write_text(both, encoding="utf-8", newline="\n")
    with pytest.raises(ProfileError, match="fitted or released"):
        load_profile(top, project_root=project)
    with pytest.raises(FitError, match="not a key apart"):
        read_previous(top, project)


def test_generated_block_lists_only_the_released_keys_it_restored() -> None:
    merged = fit_overlay.Merged({}, {}, {}, {}, {KEY: "fit_from_gt"})
    tree = yaml.safe_load(generated_block(merged))
    assert tree["router"]["candidate_p_min"] == "fit_from_gt" and tree["fitted"]["released"] == [KEY]
    assert tree["fitted"]["keys"] == [] and tree["fitted"]["records"] == []


def _rewrite_block(top: Path, edit: Any) -> None:
    """Hand-edit the generated region of `top`: `edit(tree)` changes the parsed region, which is written back."""
    head, tail = top.read_text(encoding="utf-8").split(MARKER, 1)
    tree = yaml.safe_load(tail)
    edit(tree)
    text = yaml.safe_dump(tree, sort_keys=True, default_flow_style=False)
    top.write_text(head + MARKER + "\n" + text, encoding="utf-8", newline="\n")


def test_a_releasing_block_that_lists_a_key_without_evidence_is_refused(project: Path, chain: Any) -> None:
    """R1: `released` exempts only the keys it releases; a fitted key bound to no evidence never loads."""

    def edit(tree: dict[str, Any]) -> None:
        del tree["router"]
        tree["fitted"] = {
            "origin": "dev",
            "evidence": [],
            "keys": ["filters.min_side.flag_below"],
            "released": [KEY],
        }

    _, top = chain
    _rewrite_block(top, edit)
    with pytest.raises(ProfileError, match="must not be empty while `fitted.keys` lists a fitted key"):
        load_profile(top, project_root=project)


def test_a_releasing_block_with_keys_and_evidence_but_no_records_is_refused(
    project: Path, unfitted: Path
) -> None:
    """The canonical chain (no parent holder, so no `records` is inherited): the writer always writes `records`."""

    def edit(tree: dict[str, Any]) -> None:
        del tree["router"]
        tree["fitted"]["keys"] = [k for k in tree["fitted"]["keys"] if k != KEY]
        tree["fitted"]["released"] = [KEY]
        del tree["fitted"]["records"]

    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    _rewrite_block(overlay, edit)
    with pytest.raises(ProfileError, match=r"needs `fitted\.records`"):
        load_profile(overlay, project_root=project)


def test_a_releasing_block_with_evidence_but_no_key_is_refused(project: Path, chain: Any) -> None:
    def edit(tree: dict[str, Any]) -> None:
        del tree["router"]
        del tree["filters"]
        tree["fitted"]["keys"] = []
        tree["fitted"]["released"] = [KEY]
        tree["fitted"]["records"] = []  # the evidence list still names a report that no key is bound to

    _, top = chain
    _rewrite_block(top, edit)
    with pytest.raises(ProfileError, match="must be empty when `fitted.keys` is empty"):
        load_profile(top, project_root=project)


def test_an_empty_records_list_without_released_is_refused(project: Path, chain: Any) -> None:
    def edit(tree: dict[str, Any]) -> None:
        tree["fitted"]["records"] = []

    _, top = chain
    _rewrite_block(top, edit)
    with pytest.raises(ProfileError, match=r"fitted\.records must not be empty"):
        load_profile(top, project_root=project)


def test_a_release_looks_at_every_holder_of_the_parent_chain(project: Path, unfitted: Path) -> None:
    """R3: top -> mid (a holder that fits only the anchor) -> dev-fitted (a holder that fits KEY): the farther holder's value
    must not come back when the top releases KEY."""
    ancestor = unfitted / "curation.dev.fitted.yaml"
    _fit(
        ancestor,
        project,
        "r-0",
        [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: ANCESTOR_VALUE})],
        ["sc"],
    )
    mid = top_overlay(unfitted, name="mid.yaml")
    _fit(mid, project, "r-1", [fitted("anchor", dict(ANCHOR))], ["sc"])
    assert KEY not in _block(mid)["keys"] and effective(mid, project) == ANCESTOR_VALUE
    top = top_overlay(unfitted, extends="mid.yaml")
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    assert effective(top, project) == TOP_VALUE
    _fit(top, project, "r-3", [fitted("anchor", dict(ANCHOR)), not_run("cand", "labelled double")], ["sc"])
    # the anchor is listed by both holders too (the merge leaves it alone: the top adopts it)
    assert parent_fitted_values(top, project)[KEY] == "fit_from_gt"
    assert isinstance(effective(top, project), Sentinel) and _block(top)["released"] == [KEY]


def test_the_nearest_holder_that_lists_a_key_decides_it(project: Path, unfitted: Path) -> None:
    """R3: both holders list KEY: the nearer one's value is the one the top inherits, and the root value is the sentinel."""
    ancestor = unfitted / "curation.dev.fitted.yaml"
    _fit(
        ancestor,
        project,
        "r-0",
        [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: ANCESTOR_VALUE})],
        ["sc"],
    )
    mid = top_overlay(unfitted, name="mid.yaml")
    _fit(mid, project, "r-1", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: 0.6})], ["sc"])
    top = top_overlay(unfitted, extends="mid.yaml")
    _fit(top, project, "r-2", [fitted("anchor", dict(ANCHOR)), fitted("cand", {KEY: TOP_VALUE})], ["sc"])
    assert parent_fitted_values(top, project)[KEY] == "fit_from_gt"
