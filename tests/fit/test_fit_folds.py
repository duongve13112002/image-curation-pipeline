"""T-FITCV: the fold builder (`fit/folds.py`), the replicated-row collapse (`fit/replicas.py`) and the settings of
`fit.confirm_scope` (`fit/cv_settings.py`). Hypothesis properties run under the derandomized `ci` profile of conftest."""

from __future__ import annotations

import copy
import math
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.cv_settings import CvSettings, refuse_folds
from curation.fit.errors import FitConfigError, FitInputError
from curation.fit.folds import assignment_digest, build_folds, groups_of_fold, weights_of
from curation.fit.pairs import CONCEPT_HEAD, PairRow
from curation.fit.replicas import collapse
from curation.fit.soft_settings import SoftSettings

weights = st.dictionaries(st.text(min_size=1, max_size=6), st.integers(1, 50), min_size=2, max_size=30)


# ---- the fold builder ---------------------------------------------------------------------------------------------------
@given(w=weights, k=st.integers(2, 6), seed=st.integers(0, 10**6))
def test_every_group_lands_in_exactly_one_fold_and_the_load_is_balanced(
    w: dict[str, int], k: int, seed: int
) -> None:
    if len(w) < k:
        with pytest.raises(FitInputError, match="fit.folds.k"):
            build_folds(w, k, seed)
        return
    fold_of = build_folds(w, k, seed)
    assert set(fold_of) == set(w) and all(0 <= f < k for f in fold_of.values())
    load = [sum(w[g] for g, f in fold_of.items() if f == i) for i in range(k)]
    assert max(load) - min(load) <= max(
        w.values()
    )  # heaviest-first greedy: the spread never exceeds one group
    assert sum(len(g) for g in groups_of_fold(fold_of, k)) == len(w)
    assert fold_of == build_folds(dict(reversed(list(w.items()))), k, seed)  # the input order does not matter


def test_the_seed_changes_the_assignment_and_its_digest_and_equal_ones_agree() -> None:
    w = {f"g{i}": 5 for i in range(12)}
    a, b = build_folds(w, 3, 1), build_folds(w, 3, 2)
    assert a != b and assignment_digest(a) != assignment_digest(b)
    assert assignment_digest(a) == assignment_digest(dict(a))


@pytest.mark.parametrize(
    ("w", "k", "text"),
    [
        ({"a": 1, "b": 1}, 1, "at least 2"),
        ({"a": 1, "b": 1}, 3, "only 2 split group"),
        ({"a": 1, "": 1}, 2, "needs a name"),
        ({"a": 1, "b": 0}, 2, "positive weight"),
    ],
)
def test_a_bad_fold_request_is_refused_with_the_reason(w: dict[str, int], k: int, text: str) -> None:
    with pytest.raises(FitInputError, match=text):
        build_folds(w, k, 0)


def test_weights_count_unique_contents_and_a_row_without_a_group_is_refused() -> None:
    assert weights_of([("a", "x"), ("a", "x"), ("a", "y"), ("b", "z")]) == {"a": 2, "b": 1}
    with pytest.raises(FitInputError, match="no split group"):
        weights_of([("a", "x"), ("", "y")])


# ---- replicated rows ----------------------------------------------------------------------------------------------------
def row(scenario: str, content: str, concept: str, label: bool, *feats: float, role: str = "own") -> PairRow:
    return PairRow(
        scenario, content, "dev", CONCEPT_HEAD, role, 0, None, tuple(feats), None, label, "g", concept
    )


def test_collapse_keeps_the_first_scenario_in_order_and_reports_what_differs() -> None:
    rows = [
        row("s2", "c1", "k", True, 0.5, 1.0),
        row("s1", "c1", "k", True, 0.5, 1.0),  # same pair, same features: counted once
        row("s3", "c1", "k", True, 0.5, math.nan),  # same pair, other features
        row("s1", "c2", "k", False, math.nan, 1.0),
        row("s2", "c2", "k", False, math.nan, 1.0),  # NaN equals NaN here
        row("s1", "c1", "k", False, 0.1, 0.1, role="candidate"),  # another role: another pair
    ]
    kept, report = collapse(rows)
    assert [(r.scenario, r.content_id, r.role) for r in kept] == [
        ("s1", "c1", "own"),
        ("s1", "c2", "own"),
        ("s1", "c1", "candidate"),
    ]
    assert {r.scenario for r in kept} == {"s1"}
    assert report["rows_before"] == 6 and report["rows_after"] == 3 and report["pairs"] == 3
    assert report["pairs_with_differing_features"] == 1
    assert report["examples"] == [{"head": CONCEPT_HEAD, "role": "own", "content_id": "c1", "concept": "k"}]


@given(
    copies=st.integers(1, 6),
    n=st.integers(1, 8),
)
def test_collapse_counts_a_pair_once_however_often_it_is_replayed(copies: int, n: int) -> None:
    one = [row("s0", f"c{i}", "k", i % 2 == 0, float(i), 1.0) for i in range(n)]
    many = [replace(r, scenario=f"s{j}") for j in range(copies) for r in one]
    kept, report = collapse(many)
    assert len(kept) == n and report["rows_before"] == copies * n
    assert report["pairs_with_differing_features"] == 0
    assert collapse(kept)[0] == kept  # idempotent


# ---- the settings -------------------------------------------------------------------------------------------------------
BASE: dict[str, Any] = {
    "fit": {"confirm": "point_estimate", "timeout_s": 60},
    "runtime": {"teardown_timeout_s": 5},
    "ground_truth": {"seed": 7},
}


def values(**fit: Any) -> dict[str, Any]:
    v = copy.deepcopy(BASE)
    v["fit"].update(fit)
    return v


def test_a_profile_that_names_no_new_key_gets_todays_behaviour_and_an_empty_view() -> None:
    s = CvSettings.from_values(values())
    assert (s.scope, s.folds, s.replicated_rows, s.seed) == ("test_split", None, "every", 7)
    assert not s.by_folds and s.view() == {}


def test_folds_and_once_load_and_each_changes_the_view() -> None:
    s = CvSettings.from_values(
        values(confirm_scope="folds", folds={"k": 4, "min_confirming_folds": 3}, replicated_rows="once")
    )
    assert (s.folds, s.min_confirming_folds, s.replicated_rows, s.by_folds) == (4, 3, "once", True)
    assert s.view() == {"confirm_scope": ["folds", 4, 3, 7], "replicated_rows": "once"}
    other = CvSettings.from_values(
        values(confirm_scope="folds", folds={"k": 4, "min_confirming_folds": 2}, replicated_rows="once")
    )
    assert other.view() != s.view()
    assert CvSettings.from_values(values(replicated_rows="once")).view() == {"replicated_rows": "once"}


@pytest.mark.parametrize(
    ("fit", "key"),
    [
        ({"confirm_scope": "cross"}, "fit.confirm_scope"),
        ({"replicated_rows": "twice"}, "fit.replicated_rows"),
        ({"folds": {"k": 3, "min_confirming_folds": 2}}, "fit.folds"),  # a block the scope would ignore
        ({"confirm_scope": "test_split", "folds": {"k": 3, "min_confirming_folds": 2}}, "fit.folds"),
        ({"confirm_scope": "folds"}, "fit.folds"),  # no default for k
        ({"confirm_scope": "folds", "folds": {"k": 3}}, "fit.folds.min_confirming_folds"),
        ({"confirm_scope": "folds", "folds": {"min_confirming_folds": 1}}, "fit.folds.k"),
        ({"confirm_scope": "folds", "folds": {"k": 1, "min_confirming_folds": 1}}, "fit.folds.k"),
        (
            {"confirm_scope": "folds", "folds": {"k": 3, "min_confirming_folds": 0}},
            "fit.folds.min_confirming_folds",
        ),
        (
            {"confirm_scope": "folds", "folds": {"k": 3, "min_confirming_folds": 4}},
            "fit.folds.min_confirming_folds",
        ),
        ({"confirm_scope": "folds", "folds": {"k": 3.0, "min_confirming_folds": 2}}, "fit.folds.k"),
        ({"confirm_scope": "folds", "folds": {"k": True, "min_confirming_folds": 1}}, "fit.folds.k"),
        ({"confirm_scope": "folds", "folds": {"k": 3, "min_confirming_folds": 2, "extra": 1}}, "fit.folds"),
    ],
)
def test_a_bad_scope_block_is_refused_with_its_key(fit: dict[str, Any], key: str) -> None:
    with pytest.raises(FitConfigError, match=key.replace(".", r"\.")):
        CvSettings.from_values(values(**fit))


@given(k=st.integers(-2, 8), need=st.integers(-2, 9))
def test_k_and_the_confirming_count_are_accepted_exactly_inside_their_ranges(k: int, need: int) -> None:
    v = values(confirm_scope="folds", folds={"k": k, "min_confirming_folds": need})
    if k >= 2 and 1 <= need <= k:
        assert CvSettings.from_values(v).min_confirming_folds == need
    else:
        with pytest.raises(FitConfigError):
            CvSettings.from_values(v)


def test_the_fits_without_a_fold_builder_refuse_the_scope_with_the_key_path() -> None:
    with pytest.raises(FitConfigError, match=r"fit\.confirm_scope.*router fit only"):
        refuse_folds({"confirm_scope": "folds"}, "health")
    refuse_folds({}, "health")
    refuse_folds({"confirm_scope": "test_split"}, "health")
    from soft_helpers import soft_values  # the soft fit's own explicit test values

    bad = soft_values()
    bad["fit"]["confirm_scope"] = "folds"
    with pytest.raises(FitConfigError, match=r"fit\.confirm_scope"):
        SoftSettings.from_values(bad)
    SoftSettings.from_values(soft_values())  # and the default still loads
