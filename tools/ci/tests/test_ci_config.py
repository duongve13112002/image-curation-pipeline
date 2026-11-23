"""Validator of tools/ci/ci_config.json: every key required, unknown keys refused, ranges and containment."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ci_helpers import CI_DIR, base_config
from hypothesis import given
from hypothesis import strategies as st

import ci_config

NUMERIC = [
    "command_timeout_seconds",
    "poll_interval_seconds",
    "run_appearance_timeout_seconds",
    "run_wait_timeout_seconds",
    "cancel_wait_timeout_seconds",
    "visibility_poll_interval_seconds",
    "visibility_poll_timeout_seconds",
    "session_check_timeout_seconds",
]
INTEGER = ["restore_retries", "run_list_limit", "diagnostic_limit"]


def shipped() -> dict[str, Any]:
    return json.loads((CI_DIR / "ci_config.json").read_text(encoding="utf-8"))


def test_shipped_configuration_is_valid(tmp_path: Path) -> None:
    cfg = ci_config.parse(shipped(), tmp_path)
    assert cfg.ref is None and cfg.workflow_file == "ci.yml"


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3"])
def test_invalid_run_view_retry_limit_is_refused(tmp_path: Path, bad: Any) -> None:
    with pytest.raises(ci_config.ConfigError, match="run_view_retry_limit"):
        ci_config.parse({**shipped(), "run_view_retry_limit": bad}, tmp_path)


@pytest.mark.parametrize("key", ci_config.FIELDS)
def test_missing_key_is_refused(key: str, tmp_path: Path) -> None:
    data = shipped()
    del data[key]
    with pytest.raises(ci_config.ConfigError, match=key):
        ci_config.parse(data, tmp_path)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("schema_version", 2),
        ("schema_version", True),
        ("gh_command", "gh"),
        ("gh_command", []),
        ("git_command", [""]),
        ("git_remote", " origin"),
        ("workflow_file", ".github/workflows/ci.yml"),
        ("workflow_file", ""),
        ("ref", 5),
        ("ref", ""),
        ("correlation_input", None),
        ("forbidden_tracked_paths", ".secrets"),
        ("forbidden_tracked_paths", [""]),
        ("forbidden_tracked_paths", []),
        ("forbidden_tracked_paths", ["keys\0x"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude)keys/\0"]),
        ("state_file", "state\0.json"),
        ("lock_file", "lock\0"),
        ("forbidden_tracked_paths", ["."]),
        ("forbidden_tracked_paths", ["../outside"]),
        ("forbidden_tracked_paths", ["/abs"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude)../outside"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude)/abs"]),
        ("forbidden_tracked_paths", [":(exclude)keys/README.md"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude)other/README.md"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude)keys"]),
        ("forbidden_tracked_paths", [":(top)keys"]),
        ("forbidden_tracked_paths", ["keys", ":!keys/README.md"]),
        ("forbidden_tracked_paths", ["keys*"]),
        ("forbidden_tracked_paths", ["keys\\a"]),
        ("forbidden_tracked_paths", ["keys", ":(exclude) keys/README.md"]),
        ("state_file", "../outside.json"),
        ("state_file", "/abs/state.json"),
        ("lock_file", "."),
        ("lock_file", ".tmp/pm-state/ci-visibility.json"),
        *[(key, value) for key in NUMERIC for value in (0, -1, True, "5", float("nan"))],
        *[(key, value) for key in INTEGER for value in (0, 1.5, True, "3")],
    ],
)
def test_bad_value_is_refused(key: str, bad: Any, tmp_path: Path) -> None:
    data = shipped()
    data[key] = bad
    with pytest.raises(ci_config.ConfigError):
        ci_config.parse(data, tmp_path)


def test_unknown_key_and_non_object_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ci_config.ConfigError, match="unknown"):
        ci_config.parse({**shipped(), "poll_seconds": 3}, tmp_path)
    with pytest.raises(ci_config.ConfigError):
        ci_config.parse([], tmp_path)


def test_interval_above_its_limit_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ci_config.ConfigError, match="poll_interval"):
        ci_config.parse({**shipped(), "poll_interval_seconds": 4000}, tmp_path)
    with pytest.raises(ci_config.ConfigError, match="visibility_poll_interval"):
        ci_config.parse({**shipped(), "visibility_poll_interval_seconds": 100}, tmp_path)


def test_backoff_zero_allowed_negative_refused(tmp_path: Path) -> None:
    assert ci_config.parse({**shipped(), "restore_backoff_seconds": 0}, tmp_path).restore_backoff_seconds == 0
    with pytest.raises(ci_config.ConfigError):
        ci_config.parse({**shipped(), "restore_backoff_seconds": -1}, tmp_path)


def test_every_value_overrides(tmp_path: Path) -> None:
    data = {
        **shipped(),
        "gh_command": ["gh-x", "--flag"],
        "git_command": ["git-x"],
        "git_remote": "upstream",
        "workflow_file": "other.yml",
        "ref": "release",
        "correlation_input": "nonce",
        "forbidden_tracked_paths": ["private", "keys"],
        "state_file": "state/s.json",
        "lock_file": "state/l.lock",
        **{key: 7.5 for key in NUMERIC},
        "poll_interval_seconds": 1,
        "visibility_poll_interval_seconds": 1,
        "restore_retries": 9,
        "run_list_limit": 3,
        "restore_backoff_seconds": 2,
    }
    cfg = ci_config.parse(data, tmp_path)
    assert cfg.gh_command == ("gh-x", "--flag") and cfg.git_command == ("git-x",)
    assert (cfg.git_remote, cfg.workflow_file, cfg.ref, cfg.correlation_input) == (
        "upstream",
        "other.yml",
        "release",
        "nonce",
    )
    assert cfg.forbidden_tracked_paths == ("private", "keys")
    assert cfg.state_file == (tmp_path / "state" / "s.json").resolve()
    assert cfg.lock_file == (tmp_path / "state" / "l.lock").resolve()
    assert cfg.command_timeout_seconds == 7.5 and cfg.run_wait_timeout_seconds == 7.5
    assert cfg.session_check_timeout_seconds == 7.5 and cfg.cancel_wait_timeout_seconds == 7.5
    assert (cfg.restore_retries, cfg.run_list_limit, cfg.restore_backoff_seconds) == (9, 3, 2)


def test_exclusion_of_a_file_tracked_on_purpose_is_accepted(tmp_path: Path) -> None:
    paths = ["keys", ":(exclude)keys/README.md", "store/raw"]
    assert ci_config.parse(
        {**shipped(), "forbidden_tracked_paths": paths}, tmp_path
    ).forbidden_tracked_paths == (
        "keys",
        ":(exclude)keys/README.md",
        "store/raw",
    )


@given(depth=st.integers(min_value=1, max_value=6), tail=st.sampled_from(["s", "x/y", ""]))
def test_property_escaping_exclusions_are_refused(depth: int, tail: str) -> None:
    escape = "/".join(["keys"] + [".."] * (depth + 1) + ([tail] if tail else []))
    with pytest.raises(ci_config.ConfigError, match="forbidden_tracked_paths"):
        ci_config.parse(
            {**base_config(), "forbidden_tracked_paths": ["keys", f":(exclude){escape}"]}, Path.cwd()
        )


def test_null_ref_reads_the_integration_branch(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "project.json").write_text(
        json.dumps({"git": {"integration_branch": "trunk"}}), encoding="utf-8"
    )
    assert ci_config.integration_branch(tmp_path) == "trunk"
    (tmp_path / ".agents" / "project.json").write_text(json.dumps({"git": {}}), encoding="utf-8")
    with pytest.raises(ci_config.ConfigError, match="integration_branch"):
        ci_config.integration_branch(tmp_path)


def test_load_refuses_missing_and_invalid_files(tmp_path: Path) -> None:
    with pytest.raises(ci_config.ConfigError, match="cannot read"):
        ci_config.load(tmp_path / "absent.json", tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ci_config.ConfigError, match="not valid JSON"):
        ci_config.load(bad, tmp_path)


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3),
    max_leaves=6,
)


@given(key=st.sampled_from(ci_config.FIELDS), value=JSON_VALUES)
def test_property_any_value_is_validated_or_refused_cleanly(key: str, value: Any) -> None:
    root = Path.cwd()
    data = {**base_config(), key: value}
    try:
        cfg = ci_config.parse(data, root)
    except ci_config.ConfigError:
        return
    if key in NUMERIC:
        number = getattr(cfg, key)
        assert number > 0 and number == number and number != float("inf")
    if key in INTEGER:
        assert isinstance(getattr(cfg, key), int) and getattr(cfg, key) >= 1


@given(name=st.text(min_size=1, max_size=20).filter(lambda s: s not in ci_config.FIELDS and s != "_comment"))
def test_property_unknown_keys_are_refused(name: str) -> None:
    with pytest.raises(ci_config.ConfigError, match="unknown"):
        ci_config.parse({**base_config(), name: 1}, Path.cwd())


@given(depth=st.integers(min_value=1, max_value=6), tail=st.sampled_from(["s.json", "x/y.json", ""]))
def test_property_escaping_paths_are_refused(depth: int, tail: str) -> None:
    path = "/".join([".."] * depth + ([tail] if tail else []))
    with pytest.raises(ci_config.ConfigError, match="state_file"):
        ci_config.parse({**base_config(), "state_file": path}, Path.cwd() / "a")
