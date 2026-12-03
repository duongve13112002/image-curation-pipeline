"""F-031, R-004: disabled context generation must not require its unused call budget."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "profile"))
import pytest

from curation.profile import Config, FrozenDict, ProfileError, reads
from curation.profile.sentinels import Sentinel
from profile_helpers import load_data, make_root, ready_data, set_path


def test_disabled_context_unused_budget(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "input.folder_mode.create_context.enabled", False)
    load_data(root, data, mode="score")
    set_path(data, "input.folder_mode.create_context.max_calls", "ask_user")
    load_data(root, data, mode="score")


def test_enabled_context_requires_budget_and_shared_backend_keeps_other_owner(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "input.folder_mode.create_context.enabled", True)
    set_path(data, "input.folder_mode.create_context.max_calls", "ask_user")
    with pytest.raises(ProfileError, match="max_calls"):
        load_data(root, data, mode="score")
    set_path(data, "input.folder_mode.create_context.enabled", False)
    config = load_data(root, data)
    assert "S3" in reads.readers("vlm.backends.main.timeout_s", config.values)


def test_mode_check_requires_context_budget_only_when_enabled(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "input.folder_mode.create_context.enabled", False)
    set_path(data, "input.folder_mode.create_context.max_calls", Sentinel("ask_user"))
    config = Config(values=FrozenDict(data), origins=FrozenDict({}), files=())
    assert not any(
        p.path == "input.folder_mode.create_context.max_calls" for p in config.check_mode("score", root)
    )
    set_path(data, "input.folder_mode.create_context.enabled", True)
    config = Config(values=FrozenDict(data), origins=FrozenDict({}), files=())
    assert any(
        p.path == "input.folder_mode.create_context.max_calls" for p in config.check_mode("score", root)
    )


def test_tree_mode_uses_only_its_configured_role_and_backend(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "input.folder_mode.create_context.enabled", True)
    set_path(data, "input.folder_mode.create_context.max_calls", Sentinel("ask_user"))
    set_path(data, "vlm.roles.context_writer.backend", "cloud_claude")
    set_path(data, "vlm.budget_calls.cloud_claude", Sentinel("ask_user"))
    set_path(data, "vlm.budget_calls.main", Sentinel("ask_user"))
    refused = {item.path for item in reads.refusals(data, "tree")}
    assert "input.folder_mode.create_context.max_calls" not in refused
    assert "vlm.budget_calls.cloud_claude" not in refused
    assert "vlm.budget_calls.main" in refused


def test_tree_mode_refuses_sentinels_for_a_different_configured_role(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "concepts.tree.role", "teacher")
    set_path(data, "vlm.roles.teacher.backend", "cloud_gemini")
    set_path(data, "vlm.roles.teacher.sampling.seed", Sentinel("design_required"))
    set_path(data, "vlm.budget_calls.cloud_gemini", Sentinel("ask_user"))
    refused = {item.path for item in reads.refusals(data, "tree")}
    assert "vlm.roles.teacher.sampling.seed" in refused
    assert "vlm.budget_calls.cloud_gemini" in refused


def test_tree_mode_checks_only_the_selected_role_schema(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    data = ready_data(root)
    set_path(data, "concepts.tree.role", "teacher")
    set_path(data, "vlm.roles.teacher.output.format", "json_schema")
    set_path(data, "vlm.roles.teacher.output.schema_id", "missing_teacher")
    set_path(data, "vlm.roles.relation_labeler.output.schema_id", "missing_relation")
    config = Config(values=FrozenDict(data), origins=FrozenDict({}), files=())
    assert {p.path for p in config._schema_ref_problems("tree", root)} == {
        "vlm.roles.teacher.output.schema_id"
    }
