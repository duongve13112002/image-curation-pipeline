"""Validate split identity and known candidate training overlap before evaluation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def build_splits(
    official_records: Sequence[tuple[str, str]], training_ids: Sequence[str]
) -> dict[str, list[str]]:
    """Build splits from already decoded official records, without inventing assignments."""
    splits: dict[str, list[str]] = {"train": [], "tune": [], "test": []}
    for identity, split in official_records:
        if split not in splits:
            raise ValueError(f"unknown official split: {split!r}")
        splits[split].append(identity)
    validate_splits(splits, training_ids)
    return splits


def validate_splits(splits: Mapping[str, Sequence[str]], training_ids: Sequence[str]) -> None:
    """Refuse duplicates across or within splits and known test-training overlap."""
    required = {"train", "tune", "test"}
    if set(splits) != required:
        raise ValueError("train, tune and test splits are required")
    seen: set[str] = set()
    for values in splits.values():
        if not values:
            raise ValueError("empty split")
        for identity in values:
            if not identity or identity in seen:
                raise ValueError("missing or duplicate image identity")
            seen.add(identity)
    if set(splits["test"]).intersection(training_ids):
        raise ValueError("test overlaps candidate training data")
