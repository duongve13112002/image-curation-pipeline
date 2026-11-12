"""`ApplySettings` (T-013b): a non-default override of every value the apply script reads takes effect, and a missing,
mistyped, sentinel or inconsistent value is refused naming its key (Configuration audit rows)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from apply_helpers import apply_settings, apply_values, dir_link
from s9_helpers import export_block

from curation.apply import ApplyConfigError, ApplySettings
from curation.profile.sentinels import Sentinel


def test_overrides_take_effect(root: Path) -> None:
    s = apply_settings(
        root,
        **{
            "apply.mode": "move",
            "apply.remove_mode": "delete",
            "apply.workers": 3,
            "apply.chunk_ops": 17,
            "apply.unsafe_char_replacement": "-",
            "apply.output_root": str(root / "elsewhere"),
            "apply.quarantine_root": str(root / "q2"),
            "apply.journal": str(root / "j2"),
            "runtime.retry_limit": 4,
        },
    )
    assert (s.mode, s.remove_mode, s.workers, s.chunk_ops, s.replacement, s.retry_limit) == (
        "move",
        "delete",
        3,
        17,
        "-",
        4,
    )
    assert (s.output_root.name, s.quarantine_root.name, s.journal.name) == ("elsewhere", "q2", "j2")
    assert apply_settings(root, **{"apply.workers": "auto"}).workers == (os.cpu_count() or 1)
    block = export_block()
    block["untagged_folder"] = "no-tag"
    assert apply_settings(root, export=block).untagged_folder == "no-tag"


def test_a_relative_path_is_below_the_project_root(root: Path) -> None:
    s = apply_settings(root, **{"apply.output_root": "data/apply-output"})
    assert s.output_root == (root / "data" / "apply-output").resolve()


def test_concept_names_come_from_the_folder_mode_keys(root: Path) -> None:
    values = apply_values(root)
    values["input"]["folder_mode"]["concept_text_file"]["names"] = ["about.txt"]
    values["input"]["folder_mode"]["concept_csv"]["auto_name"] = "map.csv"
    values["input"]["sources"][1] = dict(
        values["input"]["sources"][1], mode="folder", concept_csv="meta/m.csv"
    )
    s = ApplySettings.from_values(values, project_root=root)
    assert s.source("a").concept_names == {"about.txt", "map.csv"} and s.source("a").concept_paths == set()
    assert s.source("f").concept_names == {"about.txt"} and s.source("f").concept_paths == {"meta/m.csv"}
    values["input"]["folder_mode"]["concept_text_file"]["enabled"] = False
    assert ApplySettings.from_values(values, project_root=root).source("a").concept_names == {"map.csv"}


DELETE = object()


@pytest.mark.parametrize(
    ("dotted", "value", "match"),
    [
        ("apply.mode", "link", "apply.mode"),
        ("apply.remove_mode", "shred", "apply.remove_mode"),
        ("apply.workers", 0, "apply.workers"),
        ("apply.workers", True, "apply.workers"),
        ("apply.chunk_ops", 0, "apply.chunk_ops"),
        ("apply.chunk_ops", 2.5, "apply.chunk_ops"),
        ("apply.chunk_ops", DELETE, "apply.chunk_ops is missing"),
        ("apply.unsafe_char_replacement", "/", "unsafe_char_replacement"),
        ("apply.unsafe_char_replacement", "", "unsafe_char_replacement"),
        ("apply.unsafe_char_replacement", "x.", "unsafe_char_replacement"),
        ("apply.output_root", Sentinel("deploy_required"), "sentinel"),
        ("apply.quarantine_root", None, "must not be null"),
        ("apply.journal", "../j", "'..'"),
        ("apply.zz", 1, "unknown keys"),
        ("runtime.retry_limit", -1, "runtime.retry_limit"),
        ("input.sources", [], "input.sources"),
    ],
)
def test_refusals_name_the_key(root: Path, dotted: str, value: Any, match: str) -> None:
    values = apply_values(root)
    *head, last = dotted.split(".")
    cur = values
    for part in head:
        cur = cur[part]
    if value is DELETE:
        del cur[last]
    else:
        cur[last] = value
    with pytest.raises(ApplyConfigError, match=match):
        ApplySettings.from_values(values, project_root=root)


@pytest.mark.parametrize("name", ["CON", "a/b", "x.", "lpt1.txt"])
def test_an_unsafe_untagged_folder_is_refused(root: Path, name: str) -> None:
    block = export_block()
    block["untagged_folder"] = name
    with pytest.raises(ApplyConfigError, match="untagged_folder"):
        apply_settings(root, export=block)


@pytest.mark.parametrize(
    ("dotted", "where"),
    [
        ("apply.output_root", "in/a/out"),
        ("apply.quarantine_root", "in"),
        ("apply.journal", "out/journal"),
        ("apply.quarantine_root", "out"),
    ],
)
def test_nested_roots_are_refused(root: Path, dotted: str, where: str) -> None:
    with pytest.raises(ApplyConfigError, match="overlap"):
        apply_settings(root, **{dotted: str(root / where)})


def test_a_root_reached_through_a_link_is_compared_after_resolving_it(root: Path) -> None:
    (root / "in" / "a").mkdir(parents=True)
    link = root / "looks_outside"
    dir_link(link, root / "in" / "a")
    with pytest.raises(ApplyConfigError, match="overlap"):
        apply_settings(root, **{"apply.output_root": str(link / "out")})


def test_an_object_store_input_root_is_refused(root: Path) -> None:
    values = apply_values(root)
    values["input"]["sources"][0]["root"] = "s3://bucket/prefix"
    with pytest.raises(ApplyConfigError, match="local files only"):
        ApplySettings.from_values(values, project_root=root)
