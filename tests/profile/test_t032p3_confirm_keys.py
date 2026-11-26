"""T-032 Part 3: `fit.probe_confirm.rule` and `fit.false_clear_budget.probe_confirm` (decisions 499, 500): required,
validated, hash-inert under `rule: precision` and while the probe is off, hashed (FIT view only) under `false_clear`."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from curation.profile.config import hashed_values
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

RULE = "fit.probe_confirm.rule"
BUDGET = "fit.false_clear_budget.probe_confirm"


def test_the_example_values_load(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    assert (config.get(RULE), config.get(BUDGET)) == ("precision", 0.03)


@pytest.mark.parametrize("bad", ["", "Precision", "recall", 1, True, None, "fit_from_gt"])
def test_the_rule_refuses_a_bad_value(root: Path, ready: dict[str, Any], bad: Any) -> None:
    set_path(ready, RULE, bad)
    assert has_problem(problems_of(root, ready), RULE)


@pytest.mark.parametrize("bad", [0, 1, -0.1, 1.5, True, "0.03", float("nan"), float("inf"), "fit_from_gt"])
def test_the_budget_refuses_a_bad_value(root: Path, ready: dict[str, Any], bad: Any) -> None:
    set_path(ready, BUDGET, bad)
    assert has_problem(problems_of(root, ready), BUDGET)


@pytest.mark.parametrize("key", [RULE, BUDGET])
def test_both_keys_are_required(root: Path, ready: dict[str, Any], key: str) -> None:
    del_path(ready, key)
    assert has_problem(problems_of(root, ready), key)


def _probe_on(ready: dict[str, Any], **keys: Any) -> dict[str, Any]:
    data = copy.deepcopy(ready)
    set_path(data, "concepts.probe.enabled", True)
    for dotted, value in keys.items():
        set_path(data, dotted, value)
    return data


def test_precision_and_an_off_probe_leave_every_hash(root: Path, ready: dict[str, Any]) -> None:
    on = load_data(root, _probe_on(ready))
    # a budget change under precision moves nothing
    moved = load_data(root, _probe_on(ready, **{BUDGET: 0.10}))
    assert moved.config_hash() == on.config_hash() and moved.stage_hash_inputs() == on.stage_hash_inputs()
    fit = hashed_values(on.values)["fit"]
    assert "probe_confirm" not in fit and "false_clear_budget" not in fit
    # the probe is off in the ready profile: false_clear moves nothing there either
    off = load_data(root, ready)
    data = copy.deepcopy(ready)
    set_path(data, RULE, "false_clear")
    off2 = load_data(root, data)
    assert off2.config_hash() == off.config_hash() and off2.stage_hash_inputs() == off.stage_hash_inputs()


def test_false_clear_enters_the_config_hash_and_the_fit_view_only(root: Path, ready: dict[str, Any]) -> None:
    on = load_data(root, _probe_on(ready))
    fc = load_data(root, _probe_on(ready, **{RULE: "false_clear"}))
    fc10 = load_data(root, _probe_on(ready, **{RULE: "false_clear", BUDGET: 0.10}))
    assert fc.config_hash() != on.config_hash() and fc10.config_hash() != fc.config_hash()
    a, b = on.stage_hash_inputs(), fc.stage_hash_inputs()
    assert {k for k in a if a[k] != b[k]} <= {"FIT"}
    assert hashed_values(fc.values)["fit"]["false_clear_budget"] == {"probe_confirm": 0.03}
