"""Small synthetic fixtures for the AI-image pilot split."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.embedding_eval.aigc_split import SplitRow, split_groups


@settings(derandomize=True, max_examples=50)
@given(st.lists(st.integers(min_value=0, max_value=1000), min_size=1, unique=True))
def test_groups_are_stable_and_never_cross_splits(groups: list[int]) -> None:
    rows = [SplitRow(str(group), "train_family") for group in groups]
    rows += [SplitRow(str(group), "train_family") for group in groups]
    rows.append(SplitRow("held-out", "test_family"))
    split = split_groups(rows, seed=42, dev_fraction=0.2, test_fraction=0.2, heldout_family="test_family")
    assert split == split_groups(
        rows, seed=42, dev_fraction=0.2, test_fraction=0.2, heldout_family="test_family"
    )
    assert split[-1] == "test"
    assert split[: len(groups)] == split[len(groups) : 2 * len(groups)]


def test_cross_family_group_is_held_out_and_invalid_fractions_refused() -> None:
    rows = [SplitRow("same", "a"), SplitRow("same", "b")]
    assert split_groups(rows, seed=1, dev_fraction=0.2, test_fraction=0.2, heldout_family="b") == [
        "test",
        "test",
    ]
    with pytest.raises(ValueError):
        split_groups(rows, seed=1, dev_fraction=0.7, test_fraction=0.4, heldout_family="b")


def test_refuses_absent_family_and_empty_group() -> None:
    with pytest.raises(ValueError):
        split_groups([SplitRow("x", "a")], seed=1, dev_fraction=0.2, test_fraction=0.2, heldout_family="b")
    with pytest.raises(ValueError):
        split_groups([SplitRow("", "b")], seed=1, dev_fraction=0.2, test_fraction=0.2, heldout_family="b")


def test_configured_seed_and_fractions_change_assignments() -> None:
    rows = [SplitRow(str(i), "a") for i in range(100)] + [SplitRow("held", "b")]
    base = split_groups(rows, seed=1, dev_fraction=0.2, test_fraction=0.2, heldout_family="b")
    assert base != split_groups(rows, seed=2, dev_fraction=0.2, test_fraction=0.2, heldout_family="b")
    assert base != split_groups(rows, seed=1, dev_fraction=0.4, test_fraction=0.1, heldout_family="b")
    with pytest.raises(ValueError):
        split_groups(rows, seed=-1, dev_fraction=0.2, test_fraction=0.2, heldout_family="b")
