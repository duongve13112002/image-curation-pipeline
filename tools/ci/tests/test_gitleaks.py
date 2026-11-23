"""Unit tests for the fail-closed scanner with a labelled fake process and Git runner."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from ci_helpers import base_config
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import ci_config
import gh_ci


@pytest.fixture
def scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    binary = tmp_path / "fake-gitleaks"
    binary.write_text("fake binary", encoding="utf-8")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    config = base_config()
    ignore = tmp_path / "different.ignore"
    ignore.write_text("# test reason\n" + "a" * 40 + ":path:rule:1\n", encoding="utf-8")
    config["gitleaks_ignore_path"] = ignore.name
    config["gitleaks_ignore_sha256"] = hashlib.sha256(ignore.read_bytes()).hexdigest()
    config["gitleaks_pins"] = {
        "win32": {"path": binary.name, "version": "test-version", "sha256": digest},
        "linux": {"path": binary.name, "version": "test-version", "sha256": digest},
    }
    tool = gh_ci.Tool(ci_config.parse(config, tmp_path), tmp_path, log=io.StringIO())
    state = {"report": "[]", "version": "test-version", "exit": 0, "refs": "a" * 40 + "\trefs/heads/main\n"}
    calls = []

    def git(*args):
        calls.append(args)
        if args[:2] == ("rev-parse", "--is-shallow-repository"):
            return state.get("shallow", "false")
        if args[:2] == ("rev-parse", "--git-path"):
            return str(tool.root / "grafts")
        if args[0] == "ls-remote":
            return state["refs"]
        if state.get("missing"):
            raise gh_ci.CommandError("missing")
        return ""

    def process(argv, **kwargs):
        calls.append((argv, kwargs["env"], kwargs["timeout"]))
        if argv[1] == "version":
            return subprocess.CompletedProcess(argv, 0, state["version"], "")
        Path(argv[argv.index("--report-path") + 1]).write_text(state["report"], encoding="utf-8")
        return subprocess.CompletedProcess(argv, state["exit"], "secret stdout", "secret stderr")

    monkeypatch.setattr(tool, "git", git)
    monkeypatch.setattr(gh_ci.subprocess, "run", process)
    return tool, state, calls, binary, config


def test_pass_scans_remote_and_strips_configuration(scan):
    tool, state, calls, _, _ = scan
    tool.env.update(GITLEAKS_CONFIG="bad", GITLEAKS_CONFIG_TOML="bad")
    tool.cfg = replace(tool.cfg, git_remote="another-remote", command_timeout_seconds=7)
    tool.scan_secrets()
    assert ("ls-remote", "--heads", "--tags", "another-remote") in calls
    argv, env, timeout = calls[-1]
    assert timeout == 7
    assert "GITLEAKS_CONFIG" not in env and "GITLEAKS_CONFIG_TOML" not in env
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert argv[argv.index("--log-opts") + 1] == "a" * 40
    assert argv[argv.index("--gitleaks-ignore-path") + 1] == str(tool.root / "different.ignore")
    assert {"--redact", "--no-banner", "--ignore-gitleaks-allow"} <= set(argv)
    assert not ({"--config", "--baseline-path", "--enable-rule", "--max-target-megabytes"} & set(argv))
    assert not Path(argv[argv.index("--report-path") + 1]).exists()


@pytest.mark.parametrize(
    "case",
    ["missing", "hash", "version", "refs", "malformed", "object", "report", "shape", "exit", "config", "pin"],
)
def test_fail_closed(scan, case):
    tool, state, _, binary, config = scan
    if case == "missing":
        binary.unlink()
    elif case == "hash":
        binary.write_text("changed", encoding="utf-8")
    elif case == "version":
        state["version"] = "wrong"
    elif case == "refs":
        state["refs"] = ""
    elif case == "malformed":
        state["refs"] = "invalid"
    elif case == "object":
        state["missing"] = True
    elif case == "report":
        state["report"] = "bad json"
    elif case == "shape":
        state["report"] = "{}"
    elif case == "exit":
        state["exit"] = 2
    elif case == "config":
        (tool.root / ".gitleaks.toml").touch()
    else:
        config["gitleaks_pins"][sys.platform] = "pin_required"
        tool.cfg = ci_config.parse(config, tool.root)
    with pytest.raises(gh_ci.Refused):
        tool.scan_secrets()


def test_findings_only_show_identifiers(scan):
    tool, state, _, _, _ = scan
    state["report"] = json.dumps([{"File": "f", "Commit": "c", "RuleID": "r", "Secret": "hidden-secret"}])
    with pytest.raises(gh_ci.Refused, match="found"):
        tool.scan_secrets()
    assert "hidden-secret" not in tool.log_stream.getvalue()
    assert "file='f' commit='c' rule='r'" in tool.log_stream.getvalue()


def test_containment_and_required_pin(scan):
    tool, _, _, _, config = scan
    config["gitleaks_pins"][sys.platform]["path"] = "../outside"
    with pytest.raises(ci_config.ConfigError):
        ci_config.parse(config, tool.root)
    del config["gitleaks_pins"]
    with pytest.raises(ci_config.ConfigError):
        ci_config.parse(config, tool.root)


def test_private_recovery_never_calls_scanner(scan, monkeypatch):
    tool, _, _, _, _ = scan
    monkeypatch.setattr(tool, "scan_secrets", lambda: pytest.fail("recovery invoked scanner"))
    monkeypatch.setattr(tool, "read_state", lambda: None)
    monkeypatch.setattr(tool, "bound_repo", lambda: ("owner/repo", "private"))
    assert tool.ensure_private() == gh_ci.EXIT_OK


def test_public_opening_is_refused_before_state_write(scan, monkeypatch):
    tool, _, _, _, _ = scan
    monkeypatch.setattr(tool, "preflight", lambda ref: ("owner/repo", "head", "private"))
    monkeypatch.setattr(tool, "scan_secrets", lambda: (_ for _ in ()).throw(gh_ci.Refused("scan failed")))
    monkeypatch.setattr(tool, "write_state", lambda state: pytest.fail("state written before scan"))
    with pytest.raises(gh_ci.Refused, match="scan failed"):
        tool.run("main")


def test_dry_run_scans_before_plan(scan, monkeypatch):
    tool, _, _, _, _ = scan
    tool.dry_run = True
    monkeypatch.setattr(tool, "preflight", lambda ref: ("owner/repo", "head", "private"))
    monkeypatch.setattr(tool, "scan_secrets", lambda: (_ for _ in ()).throw(gh_ci.Refused("scan failed")))
    with pytest.raises(gh_ci.Refused, match="scan failed"):
        tool.run("main")


def test_tags_are_scanned_and_objects_peeled(scan):
    tool, state, calls, _, _ = scan
    state["refs"] = "b" * 40 + "\trefs/tags/release\n"
    tool.scan_secrets()
    assert ("cat-file", "-e", "b" * 40 + "^{commit}") in calls
    argv, _, _ = calls[-1]
    assert argv[argv.index("--log-opts") + 1] == "b" * 40


@pytest.mark.parametrize("value", ["true", "unexpected", ""])
def test_shallow_or_unknown_history_is_refused(scan, value):
    tool, state, _, _, _ = scan
    state["shallow"] = value
    with pytest.raises(gh_ci.Refused, match="history"):
        tool.scan_secrets()


def test_grafts_refused(scan):
    tool, _, _, _, _ = scan
    (tool.root / "grafts").touch()
    with pytest.raises(gh_ci.Refused, match="grafts"):
        tool.scan_secrets()


def test_git_history_environment_is_sanitized(scan, monkeypatch):
    tool, _, _, _, _ = scan
    for key in ("GIT_DIR", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE"):
        monkeypatch.setenv(key, "untrusted")
    monkeypatch.setenv("GIT_NO_REPLACE_OBJECTS", "0")
    fresh = gh_ci.Tool(tool.cfg, tool.root)
    assert fresh.env["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert all(key not in fresh.env for key in ("GIT_DIR", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE"))


@pytest.mark.parametrize("case", ["missing", "root", "mismatch", "malformed", "no_reason", "empty_reason"])
def test_accepted_findings_refusals(scan, case):
    tool, _, _, _, _ = scan
    path = tool.cfg.gitleaks_ignore_path
    if case == "missing":
        path.unlink()
    elif case == "root":
        (tool.root / ".gitleaksignore").touch()
    elif case == "mismatch":
        path.write_text("changed", encoding="utf-8")
    else:
        content = {
            "malformed": "# reason\nwrong:entry\n",
            "no_reason": "a" * 40 + ":file:rule:1\n",
            "empty_reason": "#  \n" + "a" * 40 + ":file:rule:1\n",
        }[case]
        path.write_text(content, encoding="utf-8")
        tool.cfg = replace(tool.cfg, gitleaks_ignore_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(gh_ci.Refused, match="accepted-findings|gitleaksignore"):
        tool.scan_secrets()


def test_accepted_findings_configuration_refuses_bad_values(scan):
    tool, _, _, _, config = scan
    for key, value in [("gitleaks_ignore_path", "../outside"), ("gitleaks_ignore_sha256", "bad")]:
        invalid = {**config, key: value}
        with pytest.raises(ci_config.ConfigError, match=key):
            ci_config.parse(invalid, tool.root)


@settings(max_examples=20, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(line=st.integers(min_value=-1000, max_value=1000), commit=st.sampled_from(["a" * 40, "b" * 64]))
def test_fingerprint_line_must_be_positive(scan, line, commit):
    tool, _, _, _, _ = scan
    path = tool.cfg.gitleaks_ignore_path
    path.write_text(f"# reason\n{commit}:folder:file:rule:{line}\n", encoding="utf-8")
    tool.cfg = replace(tool.cfg, gitleaks_ignore_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if line > 0:
        tool.scan_secrets()
    else:
        with pytest.raises(gh_ci.Refused, match="invalid fingerprint"):
            tool.scan_secrets()
