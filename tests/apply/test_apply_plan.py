"""Folder-name mapping and the plan, without storage (T-013b): unit cases and Hypothesis properties (derandomized `ci`
profile; reviewers hunt with `--hypothesis-profile=explore`). The manifests are built in the S9 schema directly."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from apply_helpers import apply_settings
from hypothesis import given
from hypothesis import strategies as st

from curation.apply import ApplyRefused, CurrentExport, build_plan, safe_name
from curation.apply.naming import DEVICE_NAMES, INVALID_CHARS, MAX_NAME_UNITS, collision_key
from curation.export.manifest import manifest_schema

SCHEMA = manifest_schema(("content_id",))


def _current(rows: dict[str, list[dict[str, Any]]]) -> CurrentExport:
    manifests = {sid: pa.Table.from_pylist(r, schema=SCHEMA) for sid, r in rows.items()}
    return CurrentExport(
        latest={"attempt_id": "att", "run_id": "r1"},
        manifests=manifests,
        manifest_sha256={sid: "sha256:" + sid for sid in rows},
    )


def _row(
    rel: str, tags: list[str] | None = None, remove: bool = False, content: str | None = "sha256:x"
) -> dict:
    return {"relative_path": rel, "remove": remove, "tags": tags or [], "content_id": content}


# ---- names ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tag", "want"),
    [
        ("Cat", "Cat"),
        ("a/b", "a_b"),
        ('x<>:"\\|?*y', "x________y"),
        ("tab\there", "tab_here"),
        ("dots...", "dots___"),
        ("space ", "space_"),
        (".", "_"),
        ("..", "__"),
        ("CON", "CON_"),
        ("con.txt", "con_.txt"),
        ("COM¹", "COM¹_"),
        ("CONSOLE", "CONSOLE"),
        ("Mèo", "Mèo"),
        ("猫|neko", "猫_neko"),
    ],
)
def test_safe_name_cases(tag: str, want: str) -> None:
    got = safe_name(tag, "_")
    assert got.problem is None and got.name == want and got.replaced == (want != tag)


def test_a_name_too_long_has_no_safe_form() -> None:
    assert safe_name("é" * 200, "_").problem is not None  # 400 UTF-8 bytes
    assert safe_name("a" * MAX_NAME_UNITS, "_").problem is None
    assert safe_name("a" * (MAX_NAME_UNITS + 1), "_").problem is not None


def test_an_unsafe_replacement_is_refused() -> None:
    for bad in ("", "/", ".", "a ", ":"):
        with pytest.raises(ValueError):
            safe_name("x", bad)


_REPLACEMENTS = st.sampled_from(["_", "-", "~x", "®"])


def _is_safe(name: str) -> bool:
    if not name or any(c in INVALID_CHARS or ord(c) < 32 for c in name) or name[-1] in ". ":
        return False
    return name.partition(".")[0].rstrip(" ").upper() not in DEVICE_NAMES


@given(tag=st.text(min_size=1, max_size=300), replacement=_REPLACEMENTS)
def test_property_a_mapped_name_is_always_safe_and_a_safe_tag_is_kept(tag: str, replacement: str) -> None:
    got = safe_name(tag, replacement)
    if got.problem is not None:
        assert (
            len(got.name.encode("utf-8")) > MAX_NAME_UNITS
            or len(got.name.encode("utf-16-le")) > 2 * MAX_NAME_UNITS
        )
        return
    assert _is_safe(got.name)
    if _is_safe(tag):
        assert got.name == tag and not got.replaced
    assert safe_name(got.name, replacement).name == got.name  # idempotent


# ---- plan -------------------------------------------------------------------------------------------------------
def test_tags_that_map_to_one_folder_are_refused_never_merged(root: Path) -> None:
    for a, b in (("a:b", "a?b"), ("Dog", "dog"), ("x.", "x_")):
        current = _current({"a": [_row("1.jpg", [a]), _row("2.jpg", [b])]})
        with pytest.raises(ApplyRefused, match="never merged"):
            build_plan(apply_settings(root), current)


def test_a_tag_that_maps_to_the_untagged_folder_is_refused(root: Path) -> None:
    current = _current({"a": [_row("1.jpg", ["_Untagged"])]})
    with pytest.raises(ApplyRefused, match="untagged folder"):
        build_plan(apply_settings(root), current)


def test_unsafe_tag_characters_are_replaced_with_the_configured_text_and_reported(root: Path) -> None:
    current = _current({"a": [_row("1.jpg", ["a/b", "c"])]})
    plan = build_plan(apply_settings(root, **{"apply.unsafe_char_replacement": "-"}), current)
    (op,) = plan.ops
    assert [d.parent.name for d in op.destinations] == ["a-b", "c"]
    assert plan.summary()["folder_replacements"] == {"a/b": "a-b"}


def test_every_member_of_a_casefold_collision_gets_the_row_suffix(root: Path) -> None:
    current = _current(
        {"a": [_row("x/IMG.jpg", ["t"]), _row("y/img.jpg", ["t"]), _row("z/other.jpg", ["t"])]}
    )
    plan = build_plan(apply_settings(root), current)
    names = {o.relative_path: o.destinations[0].name for o in plan.ops}
    for rel in ("x/IMG.jpg", "y/img.jpg"):
        stem, ext = rel.split("/")[1].rsplit(".", 1)
        digest = hashlib.sha256(("a\0" + rel).encode()).hexdigest()
        assert names[rel] == f"{stem}~{digest[:8]}.{ext}"
    assert names["z/other.jpg"] == "other.jpg" and plan.suffixed == 2


def test_quarantine_paths_that_differ_only_in_case_get_the_row_suffix(root: Path) -> None:
    current = _current(
        {"f": [_row("a/1.jpg", remove=True), _row("A/1.JPG", remove=True), _row("b/2.jpg", remove=True)]}
    )
    plan = build_plan(apply_settings(root), current)
    names = [o.destinations[0].name for o in plan.ops]
    assert names[0].startswith("1~") and names[1].startswith("1~") and names[2] == "2.jpg"
    assert [o.destinations[0].parent.name for o in plan.ops] == ["a", "A", "b"]


def test_bad_relative_paths_and_concept_files_are_skipped(root: Path) -> None:
    rows = [
        _row("../up.jpg", ["t"]),
        _row("a//b.jpg", ["t"]),
        _row("d/info.txt", remove=True),
        _row("mapping.csv"),
    ]
    plan = build_plan(apply_settings(root), _current({"a": rows}))
    assert [(o.kind, o.note) for o in plan.ops] == [
        ("skip", "bad_relative_path"),
        ("skip", "bad_relative_path"),
        ("skip", "concept_file"),
        ("skip", "concept_file"),
    ]
    free = build_plan(apply_settings(root), _current({"f": [_row("d/info.txt")]}))
    assert free.ops[0].kind == "copy"  # free-style sources have no concept files


def test_the_plan_id_follows_the_operations_not_the_resources(root: Path) -> None:
    current = _current({"a": [_row("1.jpg", ["t"])]})
    base = build_plan(apply_settings(root), current).plan_id
    assert (
        build_plan(apply_settings(root, **{"apply.workers": 7, "apply.chunk_ops": 1}), current).plan_id
        == base
    )
    assert build_plan(apply_settings(root, **{"apply.mode": "move"}), current).plan_id != base


_FOLDERS = st.sampled_from(["", "a/", "b/", "a/c/"])
_NAMES = st.sampled_from(["1.jpg", "1.JPG", "2.png", "x", "x.tar.gz"])
_TAGS = st.lists(st.sampled_from(["Cat", "Dog", "a/b", "Ünï", "x y"]), unique=True, max_size=3)


@given(
    rows=st.lists(
        st.tuples(_FOLDERS, _NAMES, st.booleans(), _TAGS, st.booleans()),
        max_size=12,
        unique_by=lambda r: r[0] + r[1],
    ),
    remove_mode=st.sampled_from(["quarantine", "delete"]),
)
def test_property_the_plan_places_every_row_once_per_folder_and_never_shares_a_destination(
    root: Path, rows: list[tuple[str, str, bool, list[str], bool]], remove_mode: str
) -> None:
    manifest = [
        _row(f + n, tags, remove, "sha256:c" if has_id else None) for f, n, remove, tags, has_id in rows
    ]
    settings = apply_settings(root, **{"apply.remove_mode": remove_mode})
    plan = build_plan(settings, _current({"f": manifest}))
    assert build_plan(settings, _current({"f": manifest})).table().equals(plan.table())  # deterministic
    seen: set[tuple[str, ...]] = set()
    for op, (_, _, remove, tags, has_id) in zip(plan.ops, rows, strict=True):
        if remove:
            if remove_mode == "delete" and has_id:
                assert op.kind == "delete" and op.destinations == ()
            else:
                assert op.kind == "quarantine" and len(op.destinations) == 1
                assert op.destinations[0].is_relative_to(settings.quarantine_root / plan.apply_run_id / "f")
        else:
            assert op.kind == "copy"
            folders = [d.parent.name for d in op.destinations]
            assert folders == ([safe_name(t, "_").name for t in tags] or ["_untagged"])
        for d in op.destinations:
            key = tuple(collision_key(p) for p in d.parts)
            assert key not in seen
            seen.add(key)
    assert len({o.op_id for o in plan.ops}) == len(plan.ops)
