"""`ExportSettings`: every `export.*` key read, a non-default override test and a refusal test per key, the stage hash
covering exactly the export block."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from s9_helpers import export_settings, export_values

from curation.export import ExportConfigError, ExportSettings
from curation.profile import load_profile
from curation.profile.sentinels import Sentinel

REPO = Path(__file__).resolve().parents[2]


def test_example_profile_block_is_read() -> None:
    cfg = load_profile(REPO / "configs/curation.example.yaml", project_root=REPO)
    s = ExportSettings.from_config(cfg)
    assert s.format == "parquet" and s.manifest_file == "manifest.parquet"
    assert s.untagged_folder == "_untagged"
    assert s.extra_columns == ("outcome", "reasons", "content_id", "run_id", "config_hash")
    assert s.remove_outcomes == {"reject", "duplicate", "non_image", "invalid"}
    assert (s.remove_no_match, s.remove_unresolved_review, s.remove_flags) == (False, False, frozenset())
    assert s == export_settings()  # the helper block equals the example profile's


@pytest.mark.parametrize(
    ("change", "attr", "expected"),
    [
        ({"format": "arrow"}, "manifest_file", "manifest.arrow"),
        ({"untagged_folder": "no_tag"}, "untagged_folder", "no_tag"),
        ({"extra_columns": ["config_hash", "outcome"]}, "extra_columns", ("outcome", "config_hash")),
        ({"extra_columns": []}, "extra_columns", ()),
        ({"remove__outcomes": ["duplicate"]}, "remove_outcomes", frozenset({"duplicate"})),
        ({"remove__no_match": True}, "remove_no_match", True),
        ({"remove__unresolved_review": True}, "remove_unresolved_review", True),
        ({"remove__flags": ["blur", "nsfw_explicit"]}, "remove_flags", frozenset({"blur", "nsfw_explicit"})),
    ],
)
def test_every_key_override_is_applied_and_changes_the_stage_hash(
    change: dict[str, Any], attr: str, expected: Any
) -> None:
    s = export_settings(**change)
    assert getattr(s, attr) == expected
    assert s.stage_hash != export_settings().stage_hash


def test_stage_hash_reads_only_the_export_block() -> None:
    base = export_values()
    other = {**base, "decision": {"review_budget_fraction": 0.9}, "storage": {"data_root": "elsewhere"}}
    assert ExportSettings.from_values(other).stage_hash == ExportSettings.from_values(base).stage_hash


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"format": "csv"}, "export.format must be one of"),
        ({"format": None}, "export.format must not be null"),
        ({"format": Sentinel("design_required")}, "export.format holds the sentinel"),
        ({"untagged_folder": ""}, "export.untagged_folder must be a non-empty text"),
        ({"untagged_folder": 3}, "export.untagged_folder must be a non-empty text"),
        ({"extra_columns": ["tags"]}, "export.extra_columns: 'tags' is not one of"),
        ({"extra_columns": ["outcome", "outcome"]}, "export.extra_columns lists 'outcome' twice"),
        ({"extra_columns": "outcome"}, "export.extra_columns must be a list"),
        ({"remove__outcomes": ["rejected"]}, "export.remove.outcomes: 'rejected' is not one of"),
        ({"remove__outcomes": ["reject", "reject"]}, "lists 'reject' twice"),
        ({"remove__outcomes": ["no_match"]}, "governed by export.remove.no_match"),
        ({"remove__outcomes": ["review"]}, "governed by export.remove.unresolved_review"),
        ({"remove__outcomes": ["keep"]}, "governed by export.remove.flags"),
        ({"remove__no_match": "false"}, "export.remove.no_match must be true or false"),
        ({"remove__no_match": 0}, "export.remove.no_match must be true or false"),
        ({"remove__unresolved_review": None}, "export.remove.unresolved_review must not be null"),
        ({"remove__flags": ["blurry"]}, "export.remove.flags: 'blurry' is not one of"),
        ({"remove__flags": ["blur", "blur"]}, "export.remove.flags lists 'blur' twice"),
    ],
)
def test_bad_values_are_refused_with_their_key(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ExportConfigError, match=re.escape(message)):
        export_settings(**change)


_ALL_KEYS = ("format", "untagged_folder", "extra_columns", "remove", "outcomes", "no_match")


@pytest.mark.parametrize("key", [*_ALL_KEYS, "unresolved_review", "flags"])
def test_a_missing_key_is_refused(key: str) -> None:
    vals = export_values()
    block = vals["export"] if key in vals["export"] else vals["export"]["remove"]
    del block[key]
    with pytest.raises(ExportConfigError, match="is missing"):
        ExportSettings.from_values(vals)


def test_unknown_and_retired_keys_are_refused() -> None:
    vals = export_values()
    vals["export"]["tag_separator"] = ";"
    with pytest.raises(ExportConfigError, match="export has unknown keys: tag_separator"):
        ExportSettings.from_values(vals)
    vals = export_values()
    vals["export"]["remove"]["everything"] = True
    with pytest.raises(ExportConfigError, match="export.remove has unknown keys: everything"):
        ExportSettings.from_values(vals)
    with pytest.raises(ExportConfigError, match="export is missing"):
        ExportSettings.from_values({})
    with pytest.raises(ExportConfigError, match="export must be a mapping"):
        ExportSettings.from_values({"export": []})
