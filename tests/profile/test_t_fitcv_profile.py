"""T-FITCV: the profile keys `fit.confirm_scope`, `fit.replicated_rows` and `fit.folds`. They are optional (a profile that names
none loads as before), a non-default value loads and reaches its reader, and a bad, missing or ignored one is refused with its
key. The example profile cannot carry `fit.folds` (refused under the default scope), so it documents the keys in a comment."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.fit.cv_settings import CvSettings
from curation.fit.settings import FitSettings
from curation.profile import thaw
from profile_helpers import REPO, del_path, has_problem, load_data, problems_of, set_path

SCOPE, ROWS, FOLDS = "fit.confirm_scope", "fit.replicated_rows", "fit.folds"
MODE = "fit"


def folds_on(ready: dict[str, Any], k: int = 5, need: int = 4) -> None:
    set_path(ready, SCOPE, "folds")
    set_path(ready, FOLDS, {"k": k, "min_confirming_folds": need})


def test_the_example_names_none_of_the_keys_and_loads_with_todays_behaviour(
    root: Path, ready: dict[str, Any]
) -> None:
    assert problems_of(root, ready, MODE) == []
    values = thaw(load_data(root, ready, MODE).values)
    assert not {"confirm_scope", "replicated_rows", "folds"} & set(values["fit"])
    cv = CvSettings.from_values(values)
    assert (cv.scope, cv.replicated_rows, cv.view()) == ("test_split", "every", {})
    assert FitSettings.from_values(values).confirm_scope == "test_split"


def test_the_example_documents_the_three_keys_in_a_comment() -> None:
    text = (REPO / "configs" / "curation.example.yaml").read_text(encoding="utf-8")
    for needle in (
        "confirm_scope: test_split",
        "folds: {k: 5, min_confirming_folds: 4}",
        "replicated_rows: every",
    ):
        assert f"#   {needle}" in text


def test_non_default_values_load_and_reach_their_readers(root: Path, ready: dict[str, Any]) -> None:
    folds_on(ready, 4, 3)
    set_path(ready, ROWS, "once")
    values = thaw(load_data(root, ready, MODE).values)
    cv = CvSettings.from_values(values)
    assert (cv.scope, cv.folds, cv.min_confirming_folds, cv.replicated_rows) == ("folds", 4, 3, "once")
    assert FitSettings.from_values(values).confirm_scope == "folds"


K, NEED = "fit.folds.k", "fit.folds.min_confirming_folds"


@pytest.mark.parametrize(
    ("scope_on", "sets", "delete", "path", "code"),
    [
        (False, {SCOPE: "cross_validated"}, None, SCOPE, None),
        (False, {ROWS: "twice"}, None, ROWS, None),
        (
            False,
            {FOLDS: {"k": 3, "min_confirming_folds": 2}},
            None,
            FOLDS,
            "cross",
        ),  # ignored under test_split
        (False, {SCOPE: "folds"}, None, FOLDS, "cross"),  # no default for the block
        (True, {K: 1}, None, K, None),
        (True, {NEED: 0}, None, NEED, None),
        (True, {K: 3, NEED: 4}, None, NEED, "cross"),
        (True, {}, K, K, None),
        (True, {K: "five"}, None, K, None),
    ],
)
def test_a_bad_missing_or_ignored_value_is_refused_with_its_key(
    root: Path,
    ready: dict[str, Any],
    scope_on: bool,
    sets: dict[str, Any],
    delete: str | None,
    path: str,
    code: str | None,
) -> None:
    if scope_on:
        folds_on(ready)
    for dotted, value in sets.items():
        set_path(ready, dotted, value)
    if delete is not None:
        del_path(ready, delete)
    assert has_problem(problems_of(root, ready, MODE), path, code)


def test_the_scope_is_validated_by_the_schema_and_the_rule_is_listed() -> None:
    from curation.profile.rules import RULE_INDEX

    assert any(rid == "fit_confirm_scope" for rid, _ in RULE_INDEX)
