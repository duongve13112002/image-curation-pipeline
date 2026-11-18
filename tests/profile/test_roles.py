"""VLM roles: one definition (vlm_role.v0.schema.json) enforced by the loader, sentinels allowed only as leaves."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from curation.profile import load_profile
from profile_helpers import REPO, del_path, has_problem, load_data, problems_of, set_path, text_of

ROLE_SCHEMA = REPO / "contracts" / "schemas" / "vlm_role.v0.schema.json"


def role(ready: dict[str, Any], name: str) -> dict[str, Any]:
    out: dict[str, Any] = ready["vlm"]["roles"][name]
    return out


def test_the_role_schema_is_a_valid_draft_2020_12_schema_with_one_definition_of_each_key() -> None:
    schema = json.loads(ROLE_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False
    assert "long_side" not in json.dumps(schema)  # decision 89: the sent size is vlm.image_max_side only
    assert set(schema["properties"]["mode"]["enum"]) == {"score_first_token", "structured_answer", "generate"}


def test_the_example_roles_are_valid_in_their_final_form(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    roles = config["vlm"]["roles"]
    assert set(roles) == {"scorer", "keyword_scorer", "teacher", "relation_labeler", "context_writer"}
    assert roles["context_writer"]["backend"] is None  # decision 327: the example shows the defaulted form
    assert roles["relation_labeler"]["image"] is None  # text only: absent image is null, not a missing key
    assert roles["scorer"]["image"]["format"] == "jpeg"


def test_unknown_role_names_and_missing_roles_are_refused(root: Path, ready: dict[str, Any]) -> None:
    ready["vlm"]["roles"]["extra"] = copy.deepcopy(
        role(ready, "teacher")
    )  # a shared dict would dump as an anchor
    assert has_problem(problems_of(root, ready), "vlm.roles.extra", "unknown_key")
    del ready["vlm"]["roles"]["extra"]
    del ready["vlm"]["roles"]["teacher"]
    assert has_problem(problems_of(root, ready), "vlm.roles.teacher", "missing_key")


@pytest.mark.parametrize(
    ("role_name", "path", "value"),
    [
        ("scorer", "max_tokens", 2),
        ("scorer", "logprobs.enabled", False),
        ("scorer", "output.format", "json_object"),
        ("scorer", "image", None),
        ("scorer", "mode", "structured_answer"),  # needs a json_schema output: the example has format none
        ("teacher", "mode", "chat"),
        ("teacher", "backend", ""),
        ("teacher", "image", {"format": "gif", "jpeg_quality": 90, "transport": "data_uri"}),
        ("teacher", "image", {"format": "jpeg", "jpeg_quality": 0, "transport": "data_uri"}),
        ("teacher", "image", {"format": "jpeg", "jpeg_quality": 90}),
        (
            "teacher",
            "image",
            {"format": "jpeg", "jpeg_quality": 90, "transport": "data_uri", "long_side": 512},
        ),
        ("teacher", "sampling.top_p", 1.5),
        ("teacher", "sampling.top_k", -1),
        ("teacher", "sampling.repetition_penalty", 0),
        ("teacher", "sampling.stop", "END"),
        ("teacher", "logprobs.top_n", -1),
        ("teacher", "logprobs.mode", "tempered"),
        ("teacher", "reasoning.mode", "maybe"),
        ("teacher", "reasoning.effort", "extreme"),
        ("teacher", "reasoning.template_kwargs_key", ""),
        (
            "teacher",
            "reasoning.template_kwargs_key",
            0.0,
        ),  # F11: a float on a string key was read as its text
        ("teacher", "reasoning.template_kwargs_key", 1.5),
        ("teacher", "reasoning.template_kwargs_key", 7),
        ("teacher", "reasoning.template_kwargs_key", True),
        ("teacher", "reasoning.template_kwargs_key", None),
        ("teacher", "prompt_id", 2.5),
        ("teacher", "output.schema_id", 0.5),
        ("teacher", "output.format", "xml"),
        ("teacher", "output.transport", "magic"),
        ("teacher", "output.validate_response", False),
        ("teacher", "prompt_id", None),
        ("teacher", "prompt_id", True),
        ("teacher", "max_tokens", 1.0),
        ("teacher", "max_tokens", 0),
    ],
)
def test_role_values_outside_the_schema_are_refused_naming_the_key(
    root: Path, ready: dict[str, Any], role_name: str, path: str, value: Any
) -> None:
    set_path(ready, f"vlm.roles.{role_name}.{path}", value)
    problems = problems_of(root, ready)
    key = f"vlm.roles.{role_name}"
    assert any(p.path.startswith(key) for p in problems), text_of(problems)
    assert all(p.mark is not None for p in problems)


@pytest.mark.parametrize(
    "key",
    ["mode", "prompt_id", "image", "max_tokens", "sampling", "logprobs", "reasoning", "output"],
)  # `backend` may be absent (decision 327: it binds vlm.backends.main; tests/profile/test_ctxgen_profile.py)
def test_a_required_role_key_that_is_missing_is_refused(root: Path, ready: dict[str, Any], key: str) -> None:
    del_path(ready, f"vlm.roles.teacher.{key}")
    assert any(p.path.startswith("vlm.roles.teacher") for p in problems_of(root, ready))


def test_a_valid_structured_answer_scorer_is_accepted(root: Path, ready: dict[str, Any]) -> None:
    scorer = role(ready, "scorer")
    scorer["mode"] = "structured_answer"
    scorer["max_tokens"] = 1  # a structured role holds 1: the limit is the backend's structured_max_tokens
    scorer["output"] = {
        "format": "json_schema",
        "schema_id": "structured_answer.v0",
        "strict": True,
        "transport": "response_format",
        "validate_response": True,
    }
    config = load_data(root, ready)
    assert config["vlm"]["roles"]["scorer"]["mode"] == "structured_answer"


def test_a_structured_answer_scorer_with_a_limit_the_backend_would_ignore_is_refused(
    root: Path, ready: dict[str, Any]
) -> None:
    scorer = role(ready, "scorer")
    scorer["mode"] = "structured_answer"
    scorer["max_tokens"] = 64
    scorer["output"]["format"] = "json_schema"
    assert has_problem(problems_of(root, ready), "vlm.roles.scorer.max_tokens")


def test_a_generate_role_may_be_text_only_but_structured_answer_needs_an_image(
    root: Path, ready: dict[str, Any]
) -> None:
    teacher = role(ready, "teacher")
    teacher["image"] = None
    assert problems_of(root, ready) == []
    teacher["mode"] = "structured_answer"
    assert has_problem(problems_of(root, ready), "vlm.roles.teacher.image") or any(
        p.path.startswith("vlm.roles.teacher") for p in problems_of(root, ready)
    )


def test_a_role_names_an_existing_backend(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "vlm.roles.relation_labeler.backend", "cloud_gemini")
    assert problems_of(root, ready) == []
    set_path(ready, "vlm.roles.relation_labeler.backend", "nowhere")
    assert has_problem(problems_of(root, ready), "vlm.roles.relation_labeler.backend", "cross")


# --- sentinels inside a role --------------------------------------------------------------------------------


def test_the_example_role_sentinels_are_listed_by_key_path_at_inspect_level(root: Path) -> None:
    uses = {
        u.path: u.name for u in load_profile("configs/curation.example.yaml", project_root=root).sentinels
    }
    assert uses["vlm.roles.teacher.max_tokens"] == "design_required"
    assert uses["vlm.roles.relation_labeler.reasoning.mode"] == "design_required"
    assert uses["vlm.roles.scorer.sampling.seed"] == "design_required"


@pytest.mark.parametrize(
    ("path", "sentinel"),
    [
        ("vlm.roles.teacher.mode", "design_required"),
        ("vlm.roles.teacher.backend", "design_required"),
        ("vlm.roles.teacher.output.format", "design_required"),
        ("vlm.roles.teacher.max_tokens", "ask_user"),
        ("vlm.roles.teacher.sampling.stop", ["design_required"]),
        ("vlm.roles.teacher.sampling.temperature", "deploy_required"),  # listed key, but only design_required
        ("vlm.roles.teacher.sampling.temperature", "fit_from_gt"),
        ("vlm.roles.teacher.logprobs.top_n", "design_required"),  # a key that lists no sentinel
        ("vlm.roles.teacher.logprobs.enabled", "design_required"),
        ("vlm.roles.teacher.output.schema_id", "design_required"),
        ("vlm.roles.teacher.image.jpeg_quality", "design_required"),
        ("vlm.roles.teacher.reasoning.template_kwargs_key", "design_required"),
    ],
)
def test_a_sentinel_is_refused_on_a_discriminator_key_in_a_list_or_when_it_is_ask_user(
    root: Path, ready: dict[str, Any], path: str, sentinel: Any
) -> None:
    set_path(ready, path, sentinel)
    problems = problems_of(root, ready)
    assert has_problem(
        problems, path if not path.endswith("stop") else path + "[0]", "sentinel_not_allowed"
    ), text_of(problems)


def test_a_sentinel_leaf_is_accepted_and_the_keys_it_stands_for_are_exempt_from_required(
    root: Path, ready: dict[str, Any]
) -> None:
    teacher = role(ready, "teacher")
    teacher["max_tokens"] = "design_required"
    teacher["sampling"]["seed"] = "design_required"
    config = load_data(root, ready)
    assert {u.path for u in config.sentinels} == {
        "vlm.roles.teacher.max_tokens",
        "vlm.roles.teacher.sampling.seed",
    }


def test_a_sentinel_does_not_hide_a_concrete_violation_next_to_it(root: Path, ready: dict[str, Any]) -> None:
    teacher = role(ready, "teacher")
    teacher["max_tokens"] = "design_required"
    teacher["sampling"]["top_p"] = 5
    assert has_problem(problems_of(root, ready), "vlm.roles.teacher.sampling.top_p")


def test_the_scorer_constraint_holds_around_a_sentinel(root: Path, ready: dict[str, Any]) -> None:
    scorer = role(ready, "scorer")
    scorer["max_tokens"] = "design_required"
    assert problems_of(root, ready) == []  # the value is unknown, the rest of the role is consistent
    scorer["logprobs"]["enabled"] = False
    assert any(p.path.startswith("vlm.roles.scorer") for p in problems_of(root, ready))


def test_decide_reads_the_schema_files_named_by_the_roles(root: Path, ready: dict[str, Any]) -> None:
    (root / "contracts" / "schemas" / "teacher_label.v0.schema.json").unlink()
    teacher_stage_modes = problems_of(root, ready, "decide")
    assert not any(
        p.path == "vlm.roles.teacher.output.schema_id" for p in teacher_stage_modes
    )  # G has no mode yet
