"""The generated JSON Schema files: no drift, valid, and consistent with what the loader accepts."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from curation.profile import SENTINEL_NAMES, ProfileError, export, thaw
from curation.profile.enums import ACTIONS, AI_MARKS, FLAGS, OUTCOMES, REASON_CODES
from curation.profile.rules import RULE_INDEX
from profile_helpers import READY_VALUES, REPO, deep_merge, load_data, problems_of, read_yaml, set_path
from test_validation import OVERRIDES, REFUSALS, _apply, _prepare_override

SCHEMAS = REPO / "contracts" / "schemas"
GENERATED = ("profile.v0", "decision.v0", "manifest.v0")
# problem classes JSON Schema cannot express (rules across keys, paths on disk, names, URLs)
LOADER_ONLY = {"cross", "path", "name", "url", "schema_ref", "status", "sentinel"}


def _load(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
    return schema


def validator(name: str) -> Draft202012Validator:
    registry: Registry[Any] = Registry().with_resources(
        [(sid, Resource.from_contents(_load(sid))) for sid in ("vlm_role.v0", *GENERATED)]
    )
    return Draft202012Validator(_load(name), registry=registry)


def test_gpu_scratch_profile_schema_override_and_refusal(root: Path, ready: dict[str, Any]) -> None:
    index = ready["dedup"]["candidate_search"]["index"]
    index["gpu_scratch_gb"] = 0.125
    assert not problems_of(root, ready)
    assert validator("profile.v0").is_valid(ready)
    index["gpu_scratch_gb"] = 0
    assert problems_of(root, ready)
    assert not validator("profile.v0").is_valid(ready)
    del index["gpu_scratch_gb"]
    assert problems_of(root, ready)
    assert not validator("profile.v0").is_valid(ready)


def test_metadata_invalid_export_flag_override_and_unknown_refusal(root: Path, ready: dict[str, Any]) -> None:
    ready["export"]["remove"]["flags"] = ["metadata_invalid"]
    assert not problems_of(root, ready)
    assert validator("profile.v0").is_valid(ready)
    ready["export"]["remove"]["flags"] = ["metadata_invalid_unknown"]
    assert problems_of(root, ready)
    assert not validator("profile.v0").is_valid(ready)


def test_text_only_yaml_image_key_presence_matches_export(root: Path, ready: dict[str, Any]) -> None:
    original = copy.deepcopy(ready)
    text_role = ready["vlm"]["roles"]["relation_labeler"]
    for name in ready["vlm"]["roles"]:
        ready["vlm"]["roles"][name] = copy.deepcopy(text_role)
    for key in ("image_max_side", "image_resample", "image_memo_bytes"):
        del ready["vlm"][key]
    del ready["integrity"]["max_image_pixels"]
    for backend in ready["vlm"]["backends"].values():
        del backend["accepted_image_formats"]
        del backend["max_request_image_bytes"]
    loaded = load_data(root, ready, mode="tree")
    check = validator("profile.v0")
    assert check.is_valid(thaw(loaded.values))
    assert check.is_valid(read_yaml(root, "configs/curation.example.yaml"))
    missing_unrelated = copy.deepcopy(ready)
    del missing_unrelated["vlm"]["budget_ledger"]
    assert not check.is_valid(missing_unrelated)
    with_image = copy.deepcopy(ready)
    with_image["vlm"]["roles"]["scorer"] = original["vlm"]["roles"]["scorer"]
    assert not check.is_valid(with_image)
    with pytest.raises(ProfileError) as exc:
        load_data(root, ready, mode="score")
    assert any(p.code == "missing_key" and p.path == "integrity.max_image_pixels" for p in exc.value.problems)


@pytest.mark.parametrize(
    "path",
    [
        "vlm.image_max_side",
        "vlm.image_resample",
        "vlm.image_memo_bytes",
        "integrity.max_image_pixels",
        "vlm.backends.main.accepted_image_formats",
        "vlm.backends.main.max_request_image_bytes",
    ],
)
def test_image_roles_still_require_each_image_key_in_export(ready: dict[str, Any], path: str) -> None:
    *parents, key = path.split(".")
    node = ready
    for parent in parents:
        node = node[parent]
    del node[key]
    assert not validator("profile.v0").is_valid(ready)


@given(st.dictionaries(st.sampled_from(AI_MARKS), st.sampled_from(ACTIONS), min_size=6, max_size=6))
def test_metadata_action_map_accepts_exact_marks_and_refuses_missing_unknown_and_invalid(
    root: Path, ready: dict[str, Any], actions: dict[str, str]
) -> None:
    ready["filters"]["ai_metadata"]["actions"] = actions.copy()
    check = validator("profile.v0")
    assert not problems_of(root, ready) and check.is_valid(ready)
    for mark in AI_MARKS:
        bad = actions.copy()
        del bad[mark]
        ready["filters"]["ai_metadata"]["actions"] = bad
        assert problems_of(root, ready) and not check.is_valid(ready)
    for bad in ({**actions, "unknown_mark": "flag"}, {**actions, AI_MARKS[0]: "delete"}):
        ready["filters"]["ai_metadata"]["actions"] = bad
        assert problems_of(root, ready) and not check.is_valid(ready)


@pytest.mark.parametrize("name", GENERATED)
def test_generated_schema_files_have_no_drift_and_are_valid(name: str) -> None:
    assert export.drift(SCHEMAS) == []
    schema = _load(name)
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == name
    assert (SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8").endswith("}\n")


def _copy_role_schema(into: Path) -> None:
    (into / "vlm_role.v0.schema.json").write_bytes((SCHEMAS / "vlm_role.v0.schema.json").read_bytes())


def test_drift_is_detected(tmp_path: Path) -> None:
    _copy_role_schema(tmp_path)
    for name in GENERATED:
        (tmp_path / f"{name}.schema.json").write_text(
            (SCHEMAS / f"{name}.schema.json").read_text("utf-8"), "utf-8"
        )
    assert export.drift(tmp_path) == []
    (tmp_path / "decision.v0.schema.json").write_text("{}\n", "utf-8")
    (tmp_path / "manifest.v0.schema.json").unlink()
    assert export.drift(tmp_path) == ["decision.v0", "manifest.v0"]


def test_export_cli_writes_lf_bytes_then_checks_whatever_the_checkout_line_endings(tmp_path: Path) -> None:
    """A Windows checkout may hold the committed files with CRLF; the writer always writes LF (CI-1)."""
    _copy_role_schema(tmp_path)
    assert export.main(["--dir", str(tmp_path), "--check"]) == 1  # nothing generated yet
    assert export.main(["--dir", str(tmp_path), "--write"]) == 0
    assert export.main(["--dir", str(tmp_path), "--check"]) == 0
    expected = export.build_schemas(export.load_role_schema(tmp_path))
    for name, schema in expected.items():
        written = (tmp_path / f"{name}.schema.json").read_bytes()
        assert written == export.render(schema).encode("utf-8")
        assert b"\r" not in written
        crlf = written.replace(b"\n", b"\r\n")  # what an autocrlf checkout holds
        (tmp_path / f"{name}.schema.json").write_bytes(crlf)
    assert export.main(["--dir", str(tmp_path), "--check"]) == 0
    assert export.drift(tmp_path) == []
    (tmp_path / "vlm_role.v0.schema.json").unlink()
    assert export.main(["--dir", str(tmp_path), "--check"]) == 2  # the role schema it derives from is missing


def test_the_committed_generated_files_equal_the_generator_up_to_line_endings() -> None:
    expected = export.build_schemas(export.load_role_schema(SCHEMAS))
    for name, schema in expected.items():
        committed = (SCHEMAS / f"{name}.schema.json").read_bytes().replace(b"\r\n", b"\n")
        assert committed == export.render(schema).encode("utf-8"), name


def test_cross_field_rules_are_listed_in_the_profile_schema() -> None:
    listed = [(r["id"], r["rule"]) for r in _load("profile.v0")["x-cross-field-rules"]]
    assert listed == list(RULE_INDEX)
    assert len({rid for rid, _ in listed}) == len(listed)
    assert _load("profile.v0")["x-sentinels"] == list(SENTINEL_NAMES)


def test_the_profile_schema_refers_to_the_one_derived_role_definition() -> None:
    profile = _load("profile.v0")
    text = (SCHEMAS / "profile.v0.schema.json").read_text(encoding="utf-8")
    assert (
        text.count('"$ref": "#/$defs/role_template"') == 5
    )  # scorer, keyword_scorer, teacher, relation_labeler, context_writer
    assert list(profile["$defs"]) == ["role_template"]
    assert profile["$defs"]["role_template"] == export.template_role(export.load_role_schema(SCHEMAS))


def test_role_sentinels_are_listed_in_one_place_the_role_schema_and_both_readers_agree() -> None:
    """F7: the loader reads `x-curation-sentinels`; the exported template role is derived from the same lists."""
    role = _load("vlm_role.v0")
    listed = {
        "prompt_id": role["properties"]["prompt_id"],
        "max_tokens": role["properties"]["max_tokens"],
        "sampling.temperature": role["properties"]["sampling"]["properties"]["temperature"],
        "reasoning.budget_tokens": role["properties"]["reasoning"]["properties"]["budget_tokens"],
    }
    for name, prop in listed.items():
        assert prop["x-curation-sentinels"] == ["design_required"], name
    template = _load("profile.v0")["$defs"]["role_template"]
    assert "x-curation-sentinels" not in json.dumps(template)
    for key in ("mode", "backend"):
        assert template["properties"][key] == role["properties"][key]  # branch selectors carry none
    assert template["properties"]["logprobs"] == role["properties"]["logprobs"]


@pytest.mark.parametrize(
    ("path", "word", "loader_accepts"),
    [
        ("vlm.roles.teacher.prompt_id", "design_required", True),
        ("vlm.roles.teacher.sampling.seed", "design_required", True),
        ("vlm.roles.teacher.reasoning.mode", "design_required", True),
        ("vlm.roles.teacher.sampling.temperature", "deploy_required", False),
        ("vlm.roles.teacher.logprobs.top_n", "design_required", False),
        ("vlm.roles.teacher.image.jpeg_quality", "design_required", False),
        # (a string key such as output.schema_id is not listed here: the schema cannot tell the reserved word
        # from text, so only the loader refuses it; the property test below covers the loader-accepts direction)
    ],
)
def test_the_loader_and_profile_v0_agree_on_which_role_keys_take_a_sentinel(
    root: Path, ready: dict[str, Any], path: str, word: str, loader_accepts: bool
) -> None:
    set_path(ready, path, word)
    assert (problems_of(root, ready) == []) is loader_accepts
    assert validator("profile.v0").is_valid(ready) is loader_accepts


def test_a_score_first_token_role_may_leave_max_tokens_unfitted_in_the_template_schema(
    ready: dict[str, Any],
) -> None:
    scorer = ready["vlm"]["roles"]["scorer"]
    assert scorer["mode"] == "score_first_token"
    scorer["max_tokens"] = "design_required"
    assert validator("profile.v0").is_valid(ready)
    scorer["max_tokens"] = 2
    assert not validator("profile.v0").is_valid(ready)


def test_the_ready_profile_is_valid_and_a_template_with_sentinels_is_valid(
    root: Path, ready: dict[str, Any]
) -> None:
    check = validator("profile.v0")
    assert list(check.iter_errors(ready)) == []
    template = deep_merge(read_yaml(root, "configs/curation.example.yaml"), {})
    dev = read_yaml(root, "configs/curation.dev.example.yaml")
    dev.pop("extends")
    template = deep_merge(template, dev)
    errors = [e.message for e in check.iter_errors(template)]
    assert errors == []


def test_a_sentinel_is_rejected_by_the_schema_where_a_key_does_not_list_it(ready: dict[str, Any]) -> None:
    check = validator("profile.v0")
    for path in ("decision.recall_target", "export.format", "vlm.budget_calls.main.x"):
        data = json.loads(json.dumps(ready))
        if path.endswith(".x"):
            path = path[:-2]
            set_path(data, path, "deploy_required")
        else:
            set_path(data, path, "fit_from_gt")
        assert not check.is_valid(data), path


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_every_override_the_loader_accepts_is_valid_for_the_schema(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    _prepare_override(ready, path, value, root)
    set_path(ready, path, value)
    assert problems_of(root, ready) == []
    errors = [e.message for e in validator("profile.v0").iter_errors(ready)]
    assert errors == []


@pytest.mark.parametrize(("path", "value"), REFUSALS)
def test_every_refusal_that_is_a_structure_error_is_also_a_schema_error(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    _apply(ready, path, value)
    codes = {p.code for p in problems_of(root, ready)}
    assert codes
    if codes <= LOADER_ONLY:
        return  # a rule JSON Schema cannot express (across keys, on disk, a name or URL form): loader only
    assert not validator("profile.v0").is_valid(ready), codes


# --- property: the loader never accepts what the schema rejects -------------------------------------------

POOL = st.one_of(
    st.integers(-3, 300),
    st.floats(-2, 2, allow_nan=False),
    st.booleans(),
    st.none(),
    st.sampled_from(["", "x", "auto", "keep", *SENTINEL_NAMES]),
    st.lists(st.integers(0, 3), max_size=3),
)


@given(st.data())
def test_property_the_loader_never_accepts_what_the_profile_schema_rejects(
    root_factory: Any, data: st.DataObject
) -> None:
    root, ready = root_factory
    leaves = _scalar_paths(ready)
    path = data.draw(st.sampled_from(leaves))
    value = data.draw(POOL)
    changed = json.loads(json.dumps(ready))
    set_path(changed, path, value)
    try:
        load_data(root, changed)
    except ProfileError:
        return
    errors = [e.message for e in validator("profile.v0").iter_errors(changed)]
    assert errors == [], (path, value)


def _scalar_paths(data: Any, prefix: str = "") -> list[str]:
    if isinstance(data, dict):
        return [p for k, v in data.items() for p in _scalar_paths(v, f"{prefix}.{k}" if prefix else k)]
    if isinstance(data, list):
        return [p for i, v in enumerate(data) for p in _scalar_paths(v, f"{prefix}[{i}]")]
    return [prefix]


@pytest.fixture(scope="module")
def root_factory(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    from profile_helpers import make_root, ready_data

    root = make_root(tmp_path_factory.mktemp("prop") / "project")
    return root, ready_data(root)


# --- decision and manifest rows ----------------------------------------------------------------------------

DECISION = {
    "occurrence_id": {"source_id": "dataset", "relative_path": "Áo bà ba/1.jpg"},
    "run_id": "run-1",
    "content_id": None,
    "cluster_id": None,
    "outcome": "keep",
    "tags": ["Áo bà ba"],
    "flags": ["blur"],
    "reasons": ["LOW_QUALITY"],
    "model_ids": [],
    "generated_tags": [],
    "config_hash": "sha256:" + "a" * 64,
    "stage_hash": "sha256:" + "b" * 64,
}
MANIFEST = {
    "relative_path": "Áo bà ba/1.jpg",
    "remove": False,
    "tags": ["Áo bà ba", "Nón lá"],
    "uncertain": False,  # T-NOREVIEW: always written
    "generated_tags": [],
}


def test_decision_rows_validate() -> None:
    check = validator("decision.v0")
    assert check.is_valid(DECISION)
    for key, bad in [
        ("outcome", "maybe"),
        ("flags", ["blurry"]),
        ("reasons", ["NOPE"]),
        ("config_hash", "md5:abc"),
        ("tags", "a,b"),
        ("occurrence_id", {"source_id": "", "relative_path": "a.jpg"}),
        ("occurrence_id", {"source_id": "dataset", "relative_path": ""}),
    ]:
        assert not check.is_valid({**DECISION, key: bad}), key
    assert not check.is_valid({**DECISION, "extra": 1})
    assert not check.is_valid({k: v for k, v in DECISION.items() if k != "reasons"})


def test_manifest_rows_validate_with_required_and_optional_columns() -> None:
    check = validator("manifest.v0")
    assert check.is_valid(MANIFEST)
    assert check.is_valid(
        {
            **MANIFEST,
            "tags": [],
            "outcome": "no_match",
            "reasons": ["NO_MATCH"],
            "content_id": "sha256:" + "0" * 64,
            "run_id": "r",
            "config_hash": "sha256:" + "f" * 64,
        }
    )
    for key, bad in [("remove", "false"), ("outcome", "gone"), ("content_id", "abc"), ("uncertain", "no")]:
        assert not check.is_valid({**MANIFEST, key: bad}), key
    # tags is required
    assert not check.is_valid({"relative_path": "a.jpg", "remove": False, "uncertain": False})
    assert not check.is_valid({k: v for k, v in MANIFEST.items() if k != "uncertain"})  # so is `uncertain`
    assert not check.is_valid({**MANIFEST, "stray_column": 1})


def test_manifest_tags_is_a_list_of_verbatim_keywords_and_empty_means_untagged() -> None:
    """Decision 152: one keyword per element; `;`, `,` and `|` inside an element do not split it; never null."""
    check = validator("manifest.v0")
    for tags in (["a;b", "c|d", "e,f"], [], ["Lục quân Việt Nam - Trang phục xuân, hè"], [" padded "]):
        assert check.is_valid({**MANIFEST, "tags": tags}), tags
    for bad in (None, "a,b", "", "a;b", [""], [1], [None], ["a", "a"], [["a"]], {"a": 1}):
        assert not check.is_valid({**MANIFEST, "tags": bad}), bad
    spec = json.loads(
        (REPO / "contracts" / "schemas" / "manifest.v0.schema.json").read_text(encoding="utf-8")
    )
    assert spec["properties"]["tags"]["type"] == "array" and "tags" in spec["required"]


def test_the_enums_are_the_ones_the_contract_lists() -> None:
    text = (REPO / "contracts" / "README.md").read_text(encoding="utf-8")
    for name in (*OUTCOMES, *REASON_CODES, *FLAGS):
        assert f"`{name}`" in text, f"{name} is not documented in contracts/README.md"
    assert set(READY_VALUES) and "keep" in OUTCOMES
