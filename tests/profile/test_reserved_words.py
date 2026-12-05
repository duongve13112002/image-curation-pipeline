"""Class sweep (QA round 1): what a reserved word, an empty value and a hostile scalar do at every value kind.

Value kinds of the spec tree: scalar, enum, number, opaque map and list, role field, nullable key, path, list item
and map key. The rule is one: refuse unless the document that owns the key allows it. Each kind has a test here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from curation.profile import Config, ProfileError, load_profile, thaw
from curation.profile.sentinels import SENTINEL_NAMES
from curation.profile.yamlio import MAX_DEPTH, MAX_NUMBER_CHARS
from profile_helpers import get_path, has_problem, load_data, problems_of, set_path, text_of, write_profile

MARK = "MARKX"  # replaced by the raw YAML text after dumping, so a test can write any quoting or nesting


def raw_problems(
    root: Path, ready: dict[str, Any], path: str, raw: str, mode: str | None = None
) -> list[Any]:
    """Problems when the value at `path` is the raw YAML text `raw` (quoting, empty and nesting kept as given)."""
    set_path(ready, path, MARK)
    text = yaml.safe_dump(ready, sort_keys=False, allow_unicode=True).replace(MARK, raw)
    file = root / "raw.yaml"
    file.write_text(text, encoding="utf-8")
    try:
        load_profile(file.name, project_root=root, mode=mode)
    except ProfileError as exc:
        return list(exc.problems)
    return []


# --- opaque values (F1): a reserved word, a bare empty value or a hostile scalar at any depth ----------------

OPAQUE_KEYS = [
    "review.contact_sheet.grid",  # lists fit_from_pilot itself
    "vlm.backends.main.extra_body.k",  # a map of opaque values (no sentinel is listed)
]


@pytest.mark.parametrize("path", OPAQUE_KEYS)
@pytest.mark.parametrize("mode", [None, "score", "decide"])
@pytest.mark.parametrize(
    "raw",
    [
        "{a: fit_from_gt}",
        '{a: "fit_from_gt"}',
        "[fit_from_gt]",
        '[1, ["deploy_required"]]',
        "{a: {b: [design_required]}}",
        "{fit_from_gt: 1}",
        '{"pin_required": 1}',
        "{a: }",
        "{a: [1, {b: }]}",
    ],
)
def test_a_reserved_word_or_an_empty_value_nested_in_an_opaque_value_is_refused_in_every_mode(
    root: Path, ready: dict[str, Any], path: str, mode: str | None, raw: str
) -> None:
    problems = raw_problems(root, ready, path, raw, mode)
    assert any(p.path.startswith(path.removesuffix(".k")) for p in problems), (path, raw, text_of(problems))
    assert any(p.code in {"sentinel_not_allowed", "type"} for p in problems), text_of(problems)


@pytest.mark.parametrize("path", OPAQUE_KEYS[:2])
def test_an_opaque_value_that_is_ordinary_data_is_still_accepted(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    assert raw_problems(root, ready, path, "{a: 1, b: [x, 2.5, null, true], c: {d: text}}") == []


@pytest.mark.parametrize("raw", ["null", "~", ""])
def test_a_top_level_null_or_empty_opaque_value_is_refused(
    root: Path, ready: dict[str, Any], raw: str
) -> None:
    assert raw_problems(root, ready, "filters.nsfw.level_map", raw)


# --- quoted reserved word on a key that lists sentinels (F3) ---------------------------------------------------

SENTINEL_KEYS = [
    ("models.siglip2-so400m.revision", "pin_required"),
    ("storage.data_root", "deploy_required"),
    ("vlm.backends.main.model.revision", "deploy_required"),
    ("vlm.backends.main.model.id", "deploy_required"),
    ("input.sources[0].root", "deploy_required"),
    ("dedup.near_dup.phash_hamming_max", "fit_from_audit"),
]


@pytest.mark.parametrize(("path", "word"), SENTINEL_KEYS)
@pytest.mark.parametrize("quote", ['"{}"', "'{}'"])
@pytest.mark.parametrize("mode", [None, "score"])
def test_a_quoted_reserved_word_is_not_a_real_value_on_a_key_that_lists_sentinels(
    root: Path, ready: dict[str, Any], path: str, word: str, quote: str, mode: str | None
) -> None:
    problems = raw_problems(root, ready, path, quote.format(word), mode)
    assert has_problem(problems, path, "sentinel_not_allowed"), text_of(problems)
    assert any("any quoting" in p.message for p in problems if p.path == path)


@pytest.mark.parametrize("word", SENTINEL_NAMES)
def test_a_quoted_reserved_word_stays_text_on_a_key_that_lists_none(
    root: Path, ready: dict[str, Any], word: str
) -> None:
    """A free-text map value lists no sentinel, so a quoted reserved word there is ordinary text."""
    problems = raw_problems(root, ready, "vlm.backends.main.extra_headers.X-Note", f'"{word}"')
    assert problems == []  # a free-text map value is ordinary text, however it is spelled
    assert not any(p.code == "sentinel_not_allowed" for p in problems)


def test_a_plain_reserved_word_is_still_a_sentinel_where_the_key_lists_it(
    root: Path, ready: dict[str, Any]
) -> None:
    ready["status"] = "template"
    ready["storage"]["data_root"] = "deploy_required"
    config = load_data(root, ready)
    assert [u.name for u in config.sentinels if u.path == "storage.data_root"] == ["deploy_required"]


# --- an empty value is not null (F4) -----------------------------------------------------------------------------

NULLABLE_KEYS = [
    "vlm.image_max_side",
    "vlm.backends.main.model.revision",
    "vlm.backends.main.api_key_file",
    "concepts.max_tags",
    "storage.object.tls.ca_bundle",
    "input.sources[0].concept_csv",
    "vlm.roles.teacher.image",
    "vlm.roles.teacher.sampling.seed",
    "vlm.roles.teacher.reasoning.budget_tokens",
]


@pytest.mark.parametrize("path", NULLABLE_KEYS)
def test_an_empty_value_is_refused_on_a_nullable_key_and_null_is_accepted_when_written(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    problems = raw_problems(root, ready, path, "")
    assert any(p.path.startswith(path) for p in problems), (path, text_of(problems))
    assert any("write `null` explicitly" in p.message for p in problems), text_of(problems)
    for spelling in ("null", "~"):
        assert not any(p.path == path for p in raw_problems(root, ready, path, spelling)), (path, spelling)


@pytest.mark.parametrize(
    "path",
    ["vlm.backends.main.model.id", "status", "purpose", "storage.data_root", "vlm.roles.teacher.backend"],
)
def test_an_empty_value_is_refused_on_a_key_that_is_not_nullable(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    assert has_problem(raw_problems(root, ready, path, ""), path)


# --- hostile scalars are read failures with a key path and a file (F2) ----------------------------------------

HOSTILE = [
    ("digits", "9" * 5000),
    ("long_number", "1" * (MAX_NUMBER_CHARS + 1)),
    ("infinity", "1e999"),
    ("negative_infinity", "-1e999"),
    ("deep_flow_list", "[" * 5000 + "]" * 5000),
    ("deep_flow_map", "{a: " * 5000 + "1" + "}" * 5000),
    ("depth_limit", "[" * (MAX_DEPTH + 5) + "]" * (MAX_DEPTH + 5)),
]
HOSTILE_PATHS = [
    "vlm.backends.main.extra_body.k",  # inside an opaque value
    "vlm.image_max_side",  # an integer key
    "decision.recall_target",  # a number key
    "vlm.roles.teacher.max_tokens",  # a role field
    "status",  # an enum key
    "vlm.backends.main.model.id",  # a text key
]


@pytest.mark.parametrize("path", HOSTILE_PATHS)
@pytest.mark.parametrize(("label", "raw"), HOSTILE, ids=[h[0] for h in HOSTILE])
def test_a_hostile_scalar_is_a_profile_error_naming_the_file_never_an_uncaught_exception(
    root: Path, ready: dict[str, Any], path: str, label: str, raw: str
) -> None:
    set_path(ready, path, MARK)
    text = yaml.safe_dump(ready, sort_keys=False, allow_unicode=True).replace(MARK, raw)
    (root / "raw.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ProfileError) as raised:
        load_profile("raw.yaml", project_root=root)
    message = str(raised.value)
    assert "raw.yaml" in message, message
    assert raised.value.problems


def test_a_number_at_the_parser_limit_is_still_read(root: Path, ready: dict[str, Any]) -> None:
    ok = "1" * MAX_NUMBER_CHARS
    assert not any(p.code == "yaml" for p in raw_problems(root, ready, "vlm.backends.main.extra_body.k", ok))


# --- parent profiles stay inside the project (F5) -------------------------------------------------------------


@pytest.mark.parametrize("key", ["extends", "overlay_of"])
@pytest.mark.parametrize("how", ["dotdot", "absolute"])
def test_a_parent_profile_outside_the_project_root_is_refused(
    root: Path, ready: dict[str, Any], key: str, how: str
) -> None:
    outside = root.parent / "outside.yaml"
    outside.write_text(yaml.safe_dump(ready, sort_keys=False), encoding="utf-8")
    parent = "../outside.yaml" if how == "dotdot" else outside.as_posix()
    child = root / "child.yaml"
    child.write_text(f"{key}: {parent}\n", encoding="utf-8")
    with pytest.raises(ProfileError) as raised:
        load_profile(child.name, project_root=root)
    assert has_problem(list(raised.value.problems), key, "parent") or any(
        p.code == "parent" for p in raised.value.problems
    ), str(raised.value)
    assert "outside the project root" in str(raised.value)


def test_a_parent_profile_inside_the_project_is_still_accepted(root: Path, ready: dict[str, Any]) -> None:
    write_profile(root, ready, "base.yaml")
    (root / "child.yaml").write_text("extends: base.yaml\nstatus: ready\n", encoding="utf-8")
    assert load_profile("child.yaml", project_root=root)["status"] == "ready"


def test_a_parent_profile_path_with_a_backslash_is_refused(root: Path, ready: dict[str, Any]) -> None:
    write_profile(root, ready, "base.yaml")
    (root / "child.yaml").write_text("extends: sub\\..\\base.yaml\n", encoding="utf-8")
    with pytest.raises(ProfileError) as raised:
        load_profile("child.yaml", project_root=root)
    assert "backslash" in str(raised.value)


# --- Config.get raises for a missing path (F6) ----------------------------------------------------------------


def test_config_get_raises_for_a_missing_path_and_returns_a_real_null_and_a_sentinel(
    root: Path, ready: dict[str, Any]
) -> None:
    config: Config = load_data(root, ready)
    assert config.get("status") == "ready"
    assert config.get("vlm.image_max_side") == get_path(thaw(config.values), "vlm.image_max_side")
    for missing in ("nope", "vlm.nope", "vlm.image_max_side.deeper", "status.x", "vlm.roles.teacher.nope"):
        with pytest.raises(KeyError):
            config.get(missing)
    ready["status"] = "template"
    ready["storage"]["data_root"] = "deploy_required"
    assert load_data(root, ready).get("storage.data_root").name == "deploy_required"
    ready["storage"]["data_root"] = "data"
    ready["concepts"]["max_tags"] = None
    assert load_data(root, ready).get("concepts.max_tags") is None  # null is a value, not a missing path


def test_config_get_has_no_default_parameter() -> None:
    with pytest.raises(TypeError):
        Config.get(None, "a", None)  # type: ignore[call-arg, arg-type]


# --- locations: an s3:// URI with nothing after the scheme (F9, P4) -----------------------------------------


@pytest.mark.parametrize("uri", ["s3://", "s3:///", "s3:////"])
@pytest.mark.parametrize("path", ["storage.data_root", "input.sources[0].root"])
def test_an_object_store_uri_with_no_bucket_is_refused(
    root: Path, ready: dict[str, Any], path: str, uri: str
) -> None:
    set_path(ready, path, uri)
    assert has_problem(problems_of(root, ready), path, "path")


@pytest.mark.parametrize("uri", ["s3://", "s3:///", "s3:////"])
@pytest.mark.parametrize("path", ["storage.data_root", "input.sources[0].root"])
def test_an_object_store_uri_with_no_bucket_is_refused_on_an_object_backend_too(
    root: Path, ready: dict[str, Any], path: str, uri: str
) -> None:
    """The posix backend refuses any URI first; on `object` the empty remainder is the rule that must refuse."""
    set_path(ready, "storage.backend", "object")
    set_path(ready, path, uri)
    problems = problems_of(root, ready)
    assert has_problem(problems, path, "path"), text_of(problems)
    # the data root names the wanted form (scheme://bucket/prefix), an input root says the remainder is empty
    assert any(
        p.path == path and ("no bucket" in p.message or "scheme://bucket/prefix" in p.message)
        for p in problems
    ), text_of(problems)


@pytest.mark.parametrize("path", ["storage.data_root", "input.sources[0].root"])
def test_an_object_store_uri_with_a_bucket_is_accepted_on_an_object_backend(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    set_path(ready, "storage.backend", "object")
    set_path(ready, path, "s3://bucket/prefix")
    assert not has_problem(problems_of(root, ready), path, "path")


def test_the_ground_truth_output_root_is_contained_after_resolving_links(
    tmp_path: Path, root: Path, ready: dict[str, Any]
) -> None:
    from test_paths import make_dir_link

    outside = tmp_path / "elsewhere"
    outside.mkdir()
    # T-AF-05 made the key data-rooted (`data_root/<ground_truth.output.root>`, docs/stages/G-ground-truth.md),
    # so the escaping link sits under the data root, not the project root
    data_root = root / get_path(ready, "storage.data_root")
    data_root.mkdir(parents=True, exist_ok=True)
    if not make_dir_link(data_root / "gt_link", outside):
        pytest.skip("no symlink or junction available in this environment")
    set_path(ready, "ground_truth.output.root", "gt_link/out")
    assert has_problem(problems_of(root, ready), "ground_truth.output.root", "path")
