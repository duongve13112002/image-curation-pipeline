"""T-CTXGEN turn 1: the profile keys of the concept-context step (decision 326), the `context_writer` role, the
per-backend image-byte cap and decision 327 (a role backend absent or null binds `vlm.backends.main`).

Each new key has a non-default override that loads with its value and a refusal; what a value does in the step is
tested with the step (turn 2). Linux and Python 3.11: the loader is pure Python over YAML text."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from profile_helpers import del_path, has_problem, load_data, problems_of, set_path, text_of

CC = "input.folder_mode.create_context"


@pytest.mark.parametrize(
    "key, value",
    [
        ("enabled", True),
        ("reference_images", 1),
        ("folder_images", 2),
        ("output", "in_place"),
        ("export_dir", "my-context"),
        ("block_folders", 1),
        ("max_calls", 0),
        ("failed_reasks", 0),
    ],
)
def test_ctxgen_create_context_overrides_load(
    key: str, value: Any, root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{CC}.{key}", value)
    assert load_data(root, ready).get(f"{CC}.{key}") == value


def test_ctxgen_max_calls_takes_the_ask_user_sentinel_in_a_template(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{CC}.max_calls", "ask_user")
    assert not has_problem(problems_of(root, ready), f"{CC}.max_calls", "type")


@pytest.mark.parametrize(
    "key, value",
    [
        ("enabled", "yes"),
        ("reference_images", 0),
        ("folder_images", 0),
        ("output", "overwrite"),
        ("export_dir", "a/b"),
        ("export_dir", ".."),
        ("block_folders", 0),
        ("max_calls", -1),
        ("failed_reasks", -1),
    ],
)
def test_ctxgen_create_context_bad_values_are_refused(
    key: str, value: Any, root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{CC}.{key}", value)
    probs = problems_of(root, ready)
    assert any(p.path == f"{CC}.{key}" for p in probs), text_of(probs)


@pytest.mark.parametrize("key", ["enabled", "reference_images", "folder_images", "output", "max_calls"])
def test_ctxgen_a_missing_create_context_key_is_refused(key: str, root: Path, ready: dict[str, Any]) -> None:
    del_path(ready, f"{CC}.{key}")
    assert has_problem(problems_of(root, ready), f"{CC}.{key}"), key


def test_ctxgen_a_missing_create_context_block_names_the_upgrade(root: Path, ready: dict[str, Any]) -> None:
    del_path(ready, CC)
    probs = problems_of(root, ready)
    assert has_problem(probs, CC) and "decision 326" in text_of(probs)


# ---- the context_writer role (checked while create_context is enabled) --------------------------------------------------


@pytest.mark.parametrize(
    "key, value",
    [
        ("reasoning.mode", "on"),
        ("prompt_id", "other_prompt_v0"),
        ("output.schema_id", "concept_relation.v0"),
        ("output.format", "json_object"),
    ],
)
def test_ctxgen_the_context_writer_shape_is_refused_while_enabled(
    key: str, value: Any, root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"vlm.roles.context_writer.{key}", value)
    assert not has_problem(
        problems_of(root, ready), f"vlm.roles.context_writer.{key}", "cross"
    )  # off: not read
    set_path(ready, f"{CC}.enabled", True)
    assert has_problem(problems_of(root, ready), f"vlm.roles.context_writer.{key}", "cross")


def test_ctxgen_a_text_only_or_scoring_context_writer_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{CC}.enabled", True)
    set_path(ready, "vlm.roles.context_writer.image", None)
    assert has_problem(problems_of(root, ready), "vlm.roles.context_writer.image", "cross")
    other = copy.deepcopy(ready)
    set_path(other, "vlm.roles.context_writer.mode", "structured_answer")
    assert has_problem(problems_of(root, other), "vlm.roles.context_writer.mode", "cross")


def test_ctxgen_the_shipped_context_writer_loads_enabled(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{CC}.enabled", True)
    config = load_data(root, ready)
    assert config.get("vlm.roles.context_writer.prompt_id") == "concept_context_v0"


def test_ctxgen_in_place_is_refused_on_an_object_store_input(root: Path, ready: dict[str, Any]) -> None:
    ready["input"]["sources"][0]["root"] = "s3://bucket/images"
    set_path(ready, f"{CC}.enabled", True)
    assert not has_problem(problems_of(root, ready), "input.sources[0].root", "cross")  # export: allowed
    set_path(ready, f"{CC}.output", "in_place")
    probs = problems_of(root, ready)
    assert has_problem(probs, "input.sources[0].root", "cross") and "object-store URI" in text_of(probs)


def test_ctxgen_folder_name_must_be_last_in_precedence_while_enabled(
    root: Path, ready: dict[str, Any]
) -> None:
    """Fix round 1 (F5): with folder_name earlier, a folder with a text file or CSV row would become a target."""
    set_path(ready, "input.folder_mode.precedence", ["folder_name", "text_file", "csv"])
    assert not has_problem(
        problems_of(root, ready), "input.folder_mode.precedence", "cross"
    )  # disabled: any order
    set_path(ready, f"{CC}.enabled", True)
    probs = problems_of(root, ready)
    assert has_problem(
        probs, "input.folder_mode.precedence", "cross"
    ) and "must end with 'folder_name'" in text_of(probs)
    set_path(
        ready, "input.folder_mode.precedence", ["csv", "text_file", "folder_name"]
    )  # other order, name last
    assert not has_problem(problems_of(root, ready), "input.folder_mode.precedence", "cross")


# ---- the per-backend byte cap and decision 327 ---------------------------------------------------------------------------


def test_ctxgen_the_byte_cap_loads_an_override_and_refuses_zero_and_absence(
    root: Path, ready: dict[str, Any]
) -> None:
    key = "vlm.backends.cloud_claude.max_request_image_bytes"
    set_path(ready, key, 1234)
    assert load_data(root, ready).get(key) == 1234
    set_path(ready, key, 0)
    assert has_problem(problems_of(root, ready), key)
    del_path(ready, key)
    probs = problems_of(root, ready)
    assert has_problem(probs, key) and "T-CTXGEN" in text_of(probs)


@pytest.mark.parametrize("form", ["null", "absent"])
@pytest.mark.parametrize(
    "role", ["scorer", "keyword_scorer", "teacher", "relation_labeler", "context_writer"]
)
def test_ctxgen_a_role_backend_absent_or_null_needs_vlm_backends_main(
    role: str, form: str, root: Path, ready: dict[str, Any]
) -> None:
    if form == "null":
        set_path(ready, f"vlm.roles.{role}.backend", None)
    else:
        del_path(ready, f"vlm.roles.{role}.backend")
    assert not has_problem(problems_of(root, ready), f"vlm.roles.{role}.backend")
    backends = ready["vlm"]["backends"]
    backends["local"] = backends.pop("main")
    ready["vlm"]["budget_calls"]["local"] = ready["vlm"]["budget_calls"].pop("main")
    for name, body in ready["vlm"]["roles"].items():
        if name != role and body.get("backend", "main") in (None, "main"):
            body["backend"] = "local"
    probs = problems_of(root, ready)
    assert has_problem(probs, f"vlm.roles.{role}.backend", "cross"), text_of(probs)
    assert "vlm.backends.main" in text_of(probs)


def test_ctxgen_an_unknown_role_backend_is_still_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "vlm.roles.context_writer.backend", "nope")
    assert has_problem(problems_of(root, ready), "vlm.roles.context_writer.backend", "cross")
    set_path(ready, "vlm.roles.context_writer.backend", "")
    assert has_problem(problems_of(root, ready), "vlm.roles.context_writer.backend")
