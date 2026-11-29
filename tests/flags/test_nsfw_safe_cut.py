"""T-NSFWFIT2: the optional cut on the NSFW model's summed safe probability (`filters.nsfw.safe_labels` and
`safe_probability_max`). It only promotes: a `none` or `review` row becomes `nsfw_suggestive`; it never lowers a row, never
makes `nsfw_explicit`, never reads `level_map` for its own level, and never rejects on its own (R-001). Test values only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_s5_filters import (
    P_HIGH,
    P_LOW,
    P_MEDIUM,
    P_NEUTRAL,
    nsfw_images,
    only,
    outcome,
    run,
    table,
)

from curation.flags import FlagsConfigError, FlagsInputError
from curation.flags.filters import compute_flags
from curation.flags.run import _filter_keys, flags_hash
from s5_helpers import FIT, S5Image, s5_inputs, s5_settings, s5_values

PAIR: dict[str, Any] = {"filters.nsfw.safe_labels": ["neutral"], "filters.nsfw.safe_probability_max": 0.2}
LOW_TO_REVIEW = {"neutral": "none", "low": "review", "medium": "nsfw_suggestive", "high": "nsfw_explicit"}


def settings(root: Path, **over: Any) -> Any:
    return only(s5_settings(root, **{**PAIR, **over}), "nsfw")


# ---- the rule -----------------------------------------------------------------------------------------------------------
def test_a_none_row_under_the_cut_is_promoted_and_the_rest_is_left_alone(root: Path) -> None:
    images = nsfw_images()  # neutral 0.7, low 0.1, medium 0.1, high 0.05 safe probability
    plain = table(run(only(s5_settings(root), "nsfw"), images), images)
    cut = table(run(settings(root), images), images)
    # `low` maps to none and its safe probability (0.1) is at or below 0.2: promoted, with its own level text
    assert cut[("low", "nsfw_suggestive")][:3] == ("nsfw", "safe_p<=cut:low", "flag")
    assert ("neutral", "nsfw_suggestive") not in cut, "0.7 is above the cut"
    # the rows the map already made are untouched, the explicit one included (still capped to review, R-001)
    for key in (("medium", "nsfw_suggestive"), ("high", "nsfw_explicit")):
        assert cut[key] == plain[key]
    assert {f for (_, f) in cut} == {"nsfw_suggestive", "nsfw_explicit"}, "the cut never writes another flag"
    assert [k for k in cut if k[1] == "nsfw_explicit"] == [("high", "nsfw_explicit")], "no new explicit row"
    notes = next(o for o in run(settings(root), images).outcomes if o.name == "nsfw").notes
    assert notes == {
        "capped_to_review": 1,
        "uncertain": 0,
        "safe_cut_promoted": 1,
        "safe_cut_capped_to_review": 0,
    }


def test_the_cut_is_inclusive_and_sums_every_listed_label(root: Path) -> None:
    on_the_cut = [S5Image("on", nsfw=(0.2, 0.5, 0.2, 0.1)), S5Image("above", nsfw=(0.2000001, 0.5, 0.2, 0.1))]
    got = table(run(settings(root), on_the_cut), on_the_cut)
    assert ("on", "nsfw_suggestive") in got and ("above", "nsfw_suggestive") not in got
    two = settings(
        root, **{"filters.nsfw.safe_labels": ["neutral", "low"], "filters.nsfw.safe_probability_max": 0.5}
    )
    both = [S5Image("sum", nsfw=(0.3, 0.2, 0.25, 0.25)), S5Image("over", nsfw=(0.3, 0.21, 0.25, 0.24))]
    got = table(run(two, both), both)
    assert ("sum", "nsfw_suggestive") in got and ("over", "nsfw_suggestive") not in got, (
        "0.5 flags, 0.51 does not"
    )


def test_a_review_row_is_promoted_but_never_to_a_lower_action(root: Path) -> None:
    images = [S5Image("low", nsfw=P_LOW), S5Image("neutral", nsfw=P_NEUTRAL)]
    # uncertain flag, suggestive flag: stays flag, now with the cut's reason, counted as promoted not uncertain
    s = settings(root, **{"filters.nsfw.level_map": LOW_TO_REVIEW, "filters.nsfw.uncertain": "flag"})
    r = run(s, images)
    assert table(r, images)[("low", "nsfw_suggestive")][1:3] == ("safe_p<=cut:low", "flag")
    assert next(o for o in r.outcomes if o.name == "nsfw").notes["uncertain"] == 0
    # uncertain review beats a suggestive action of flag: the row never falls below what the map gave
    s = settings(root, **{"filters.nsfw.level_map": LOW_TO_REVIEW, "filters.nsfw.uncertain": "review"})
    assert table(run(s, images), images)[("low", "nsfw_suggestive")][2] == "review"
    # suggestive action review above uncertain flag: the stricter wins
    s = settings(
        root,
        **{
            "filters.nsfw.level_map": LOW_TO_REVIEW,
            "filters.nsfw.uncertain": "flag",
            "filters.nsfw.actions": {"nsfw_suggestive": "review", "nsfw_explicit": "reject"},
        },
    )
    assert table(run(s, images), images)[("low", "nsfw_suggestive")][2] == "review"


def test_a_row_the_cut_alone_flags_is_never_rejected_unless_the_profile_allows_one_model(root: Path) -> None:
    images = [S5Image("low", nsfw=P_LOW)]
    reject = {"nsfw_suggestive": "reject", "nsfw_explicit": "reject"}
    s = settings(root, **{"filters.nsfw.actions": reject})
    r = run(s, images)
    assert table(r, images)[("low", "nsfw_suggestive")][2] == "review"
    assert next(o for o in r.outcomes if o.name == "nsfw").notes["safe_cut_capped_to_review"] == 1
    free = settings(
        root, **{"filters.nsfw.actions": reject, "filters.nsfw.reject_requires_two_models": False}
    )
    r = run(free, images)
    assert table(r, images)[("low", "nsfw_suggestive")][2] == "reject"
    assert next(o for o in r.outcomes if o.name == "nsfw").notes["safe_cut_capped_to_review"] == 0
    # a review row mapped from the map with action reject on the cut is capped to review, never reject
    mapped = settings(
        root,
        **{
            "filters.nsfw.actions": reject,
            "filters.nsfw.level_map": LOW_TO_REVIEW,
            "filters.nsfw.uncertain": "flag",
        },
    )
    assert table(run(mapped, images), images)[("low", "nsfw_suggestive")][2] == "review"


def test_the_cut_never_makes_an_explicit_row_and_never_lowers_one(root: Path) -> None:
    images = [S5Image("m", nsfw=P_MEDIUM), S5Image("h", nsfw=P_HIGH), S5Image("n", nsfw=P_NEUTRAL)]
    s = settings(root, **{"filters.nsfw.safe_probability_max": 1.0})  # every image is under the cut
    got = table(run(s, images), images)
    assert got[("m", "nsfw_suggestive")][1] == "medium", "a map-made suggestive row keeps its own level"
    assert got[("h", "nsfw_explicit")][1] == "high" and got[("h", "nsfw_explicit")][2] == "review"
    assert got[("n", "nsfw_suggestive")][1] == "safe_p<=cut:neutral"
    assert sorted(f for (_, f) in got) == ["nsfw_explicit", "nsfw_suggestive", "nsfw_suggestive"]


# ---- absent pair: nothing changes -------------------------------------------------------------------------------------
def test_without_the_pair_rows_notes_and_the_stage_hash_are_the_old_ones(root: Path) -> None:
    plain = only(s5_settings(root), "nsfw")
    images = nsfw_images()
    got = run(plain, images)
    assert next(o for o in got.outcomes if o.name == "nsfw").notes == {"capped_to_review": 1, "uncertain": 0}
    assert set(plain.filters["nsfw"].thresholds) == {"level_map", "nudenet_cuts"}
    assert plain.filters["nsfw"].unfitted() == []
    assert flags_hash(s5_settings(root)) != flags_hash(s5_settings(root, **PAIR))
    # T-SCANFIX adds the detector cuts to the hash; omitting the optional safe pair adds nothing else.
    assert _filter_keys(plain.filters["nsfw"]) == {
        "enabled": True,
        "thresholds": {
            "level_map": {
                "neutral": "none",
                "low": "none",
                "medium": "nsfw_suggestive",
                "high": "nsfw_explicit",
            },
            "nudenet_cuts": {"suggestive": None, "explicit": None},
        },
        "actions": {"nsfw_suggestive": "flag", "nsfw_explicit": "reject"},
        "signals": [],
        "uncertain": "review",
        "reject_requires_two_models": True,
    }
    paired = _filter_keys(s5_settings(root, **PAIR).filters["nsfw"])
    assert (
        paired["thresholds"]["safe_labels"] == ["neutral"]
        and paired["thresholds"]["safe_probability_max"] == 0.2
    )


@pytest.mark.parametrize(
    ("key", "other"),
    [
        ("filters.nsfw.safe_labels", ["neutral", "low"]),
        ("filters.nsfw.safe_probability_max", 0.3),
    ],
)
def test_each_key_of_the_pair_is_in_the_stage_hash(root: Path, key: str, other: Any) -> None:
    assert flags_hash(s5_settings(root, **PAIR)) != flags_hash(s5_settings(root, **{**PAIR, key: other}))


def test_a_sentinel_cut_leaves_the_filter_not_run_and_names_the_key(root: Path) -> None:
    s = settings(root, **{"filters.nsfw.safe_probability_max": FIT})
    assert s.filters["nsfw"].unfitted() == ["filters.nsfw.safe_probability_max"]
    assert outcome(run(s, nsfw_images()), "nsfw") == (
        "not_run",
        "not fitted: filters.nsfw.safe_probability_max",
    )


# ---- refusals ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("over", "fragment"),
    [
        ({"filters.nsfw.safe_labels": []}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": ["neutral", "neutral"]}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": [""]}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": [1]}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": "neutral"}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_probability_max": 0}, r"must be a number in \(0, 1\]"),
        ({"filters.nsfw.safe_probability_max": 1.5}, r"must be a number in \(0, 1\]"),
        ({"filters.nsfw.safe_probability_max": -0.1}, r"must be a number in \(0, 1\]"),
        ({"filters.nsfw.safe_probability_max": "0.2"}, r"must be a number in \(0, 1\]"),
        ({"filters.nsfw.safe_probability_max": True}, r"must be a number in \(0, 1\]"),
    ],
)
def test_a_bad_value_of_the_pair_is_refused(root: Path, over: dict[str, Any], fragment: str) -> None:
    with pytest.raises(FlagsConfigError, match=fragment):
        s5_settings(root, **{**PAIR, **over})


def test_one_of_the_pair_without_the_other_is_refused(root: Path) -> None:
    for kept, missing in (("safe_labels", "safe_probability_max"), ("safe_probability_max", "safe_labels")):
        values = s5_values(root, **{f"filters.nsfw.{kept}": PAIR[f"filters.nsfw.{kept}"]})
        with pytest.raises(FlagsConfigError, match=f"filters.nsfw.{missing} is missing"):
            from curation.flags import FlagsSettings

            FlagsSettings.from_values(values)


def test_a_safe_label_the_model_does_not_store_is_refused_at_run_time(root: Path) -> None:
    s = settings(root, **{"filters.nsfw.safe_labels": ["safe"]})
    with pytest.raises(FlagsInputError, match="safe_labels .* is not within the labels the model stores"):
        compute_flags(s, s5_inputs(nsfw_images()))


@given(
    p=st.lists(st.floats(0, 1, allow_nan=False), min_size=4, max_size=4),
    cut=st.floats(1e-9, 1, allow_nan=False),
)
def test_property_the_cut_only_adds_suggestive_rows_and_never_changes_the_others(
    tmp_path_factory: pytest.TempPathFactory, p: list[float], cut: float
) -> None:
    """Whatever the row and the cut: every row without the pair is unchanged with it, and the only new row is a suggestive
    one (a `none` row promoted); no explicit row is created or changed."""
    root = tmp_path_factory.mktemp("f") / "p"
    root.mkdir(exist_ok=True)
    images = [S5Image("x", nsfw=tuple(p))]
    base = table(run(only(s5_settings(root), "nsfw"), images), images)
    with_cut = table(
        run(only(s5_settings(root, **{**PAIR, "filters.nsfw.safe_probability_max": cut}), "nsfw"), images),
        images,
    )
    assert all(with_cut[key] == row for key, row in base.items())
    assert {k[1] for k in set(with_cut) - set(base)} <= {"nsfw_suggestive"}
