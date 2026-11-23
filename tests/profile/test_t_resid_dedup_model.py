"""T-RESID item 4 (P5): the fit record of values fitted on the copy descriptor's scores names that descriptor (model key,
repository, revision, file hashes), and the loader refuses a profile whose descriptor differs; a record without the field
(an older record) stays readable. Pure functions of the validated values, real example profile."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curation.profile.rules import _dedup_binding_problem, copy_descriptor_identity
from profile_helpers import ready_data, set_path

DEDUP_KEYS = ["dedup.near_dup.sscd_cosine_min"]


def identity(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    values = ready_data(root)
    found = copy_descriptor_identity(values)
    assert found is not None
    return values, found


def test_the_identity_names_model_repository_revision_and_file_hashes(root: Path) -> None:
    values, found = identity(root)
    entry = values["models"][values["embedding"]["copy_descriptor"]["model"]]
    assert found["model"] == values["embedding"]["copy_descriptor"]["model"]
    assert (found["repository"], found["revision"]) == (entry["repository"], entry["revision"])
    assert found["files"] == {f["path"]: f["sha256"] for f in entry["files"]} and found["files"]


def test_a_profile_without_a_descriptor_has_no_identity() -> None:
    assert copy_descriptor_identity({}) is None
    assert (
        copy_descriptor_identity({"embedding": {"copy_descriptor": {"model": "absent"}}, "models": {}})
        is None
    )


def test_a_record_naming_the_same_descriptor_agrees(root: Path) -> None:
    values, found = identity(root)
    assert _dedup_binding_problem(values, {"dedup_model": found}, DEDUP_KEYS) is None


def test_an_older_record_without_the_field_stays_readable(root: Path) -> None:
    values, _ = identity(root)
    assert _dedup_binding_problem(values, {"embedding_model": None}, DEDUP_KEYS) is None


def test_a_record_with_no_dedup_value_is_not_checked(root: Path) -> None:
    values, found = identity(root)
    other = {**found, "revision": "sha256:" + "0" * 64}
    assert _dedup_binding_problem(values, {"dedup_model": other}, []) is None


def test_another_revision_a_file_hash_or_a_model_is_refused(root: Path) -> None:
    """Non-default override: each member of the identity, changed in the profile, is refused against the record."""
    values, found = identity(root)
    key = found["model"]
    for path, new in (
        (f"models.{key}.revision", "sha256:" + "1" * 64),
        (f"models.{key}.repository", "https://example.invalid/other.pt"),
        (f"models.{key}.files[0].sha256", "2" * 64),
    ):
        changed = ready_data(root)
        set_path(changed, path, new)
        problem = _dedup_binding_problem(changed, {"dedup_model": found}, DEDUP_KEYS)
        assert problem is not None and "copy descriptor" in problem, path
