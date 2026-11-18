import pytest

from experiments.aesthetic.splits import build_splits, validate_splits


def test_disjoint_and_candidate_leak() -> None:
    splits = {"train": ["a"], "tune": ["b"], "test": ["c"]}
    validate_splits(splits, ["a", "other"])
    with pytest.raises(ValueError, match="overlaps"):
        validate_splits(splits, ["c"])
    with pytest.raises(ValueError, match="duplicate"):
        validate_splits({**splits, "test": ["a"]}, [])
    with pytest.raises(ValueError, match="required"):
        validate_splits({"test": ["c"]}, [])


def test_build_preserves_official_assignments_and_refuses_invalid_records() -> None:
    records = [("a", "train"), ("b", "tune"), ("c", "test")]
    assert build_splits(records, []) == {"train": ["a"], "tune": ["b"], "test": ["c"]}
    with pytest.raises(ValueError, match="unknown official split"):
        build_splits([*records, ("d", "other")], [])
    with pytest.raises(ValueError, match="overlaps"):
        build_splits(records, ["c"])
