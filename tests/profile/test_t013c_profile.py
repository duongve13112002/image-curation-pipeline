"""T-013c: the profile keys of the agent review runner (`review.agents.*`, mode `review-run`): the example providers load and
the runner accepts them, a non-default value loads, a bad one is refused with its key, the wait rule covers both `*_s` keys, and
only the `RV` stage reads them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.decision.errors import DecisionConfigError
from curation.review import AgentSettings
from profile_helpers import del_path, has_problem, load_data, problems_of, set_path

P = "review.agents.providers.claude_example"

OVERRIDES: list[tuple[str, Any]] = [
    ("review.agents.prompt_id", "other_prompt"),
    ("review.agents.work_dir", ".tmp/other-jobs"),
    ("review.agents.max_capture_bytes", 2048),
    ("review.agents.kill_wait_s", 2.5),
    (f"{P}.agent", "renamed-agent"),
    (f"{P}.annotator_aliases", ["alias-1", "alias-2"]),
    (f"{P}.command", ["tool", "{prompt_file}"]),
    (f"{P}.stdin", "none"),
    (f"{P}.answer_key", None),
    (f"{P}.model", "other-model"),
    (f"{P}.effort", None),
    (f"{P}.timeout_s", 33.5),
    (f"{P}.concurrency", 3),
    (f"{P}.call_budget", 12),
    (f"{P}.retries", 4),
]

REFUSED: list[tuple[str, Any]] = [
    ("review.agents.prompt_id", ""),
    ("review.agents.work_dir", "/outside/the/project"),
    ("review.agents.max_capture_bytes", 0),
    ("review.agents.kill_wait_s", 0),
    ("review.agents.providers", {}),
    (f"{P}.agent", ""),
    (f"{P}.annotator_aliases", "alias"),
    (f"{P}.command", []),
    (f"{P}.stdin", "pipe"),
    (f"{P}.model", ""),
    (f"{P}.timeout_s", 0),
    (f"{P}.concurrency", 0),
    (f"{P}.call_budget", -1),
    (f"{P}.retries", -1),
]


def test_the_example_providers_load_in_review_run_mode_and_the_runner_accepts_them(
    root: Path, ready: dict[str, Any]
) -> None:
    assert problems_of(root, ready, "review-run") == []
    settings = AgentSettings.from_config(load_data(root, ready, "review-run"), root)
    assert [p.name for p in settings.providers] == [
        "claude_example",
        "codex_example",
        "agy_example",
    ]  # the profile order survives the load
    assert all(
        p.call_budget == 0 for p in settings.providers
    )  # the example sends nothing until the user sets a budget
    assert settings.work_dir == (root / ".tmp" / "review-jobs").resolve()


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_a_non_default_value_loads_and_reaches_the_runner_settings(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    if path.endswith(".stdin"):  # `none` needs another way for the prompt to arrive
        set_path(ready, f"{P}.command", ["tool", "{prompt_file}"])
    if path.endswith(".effort") or path.endswith(".command"):
        set_path(ready, f"{P}.command", ["tool", "{prompt_file}"] if path.endswith(".effort") else value)
    set_path(ready, path, value)
    if path.endswith(".command"):
        set_path(ready, f"{P}.stdin", "none")
    config = load_data(root, ready, "review-run")
    got = config.get(path)
    assert (list(got) if isinstance(got, tuple) else got) == value
    AgentSettings.from_config(config, root)  # and the stage accepts what the loader accepted


AGY = "review.agents.providers.agy_example"


def test_the_example_checks_the_agy_envelope_and_the_other_entries_check_none(
    root: Path, ready: dict[str, Any]
) -> None:
    settings = AgentSettings.from_config(load_data(root, ready, "review-run"), root)
    agy = settings.provider("agy_example")
    assert agy.answer_key == "response" and agy.envelope is not None
    assert (agy.envelope.status_key, agy.envelope.ok_values, agy.envelope.denied_key) == (
        "status",
        ("SUCCESS",),
        "denied_actions",
    )
    assert (
        agy.envelope.denied_absent == "ignore"
    )  # T-P3B: the explicit choice of the example (agy lists refusals only when any)
    assert (
        settings.provider("claude_example").envelope is None
        and settings.provider("codex_example").envelope is None
    )
    # T-P3B: every example provider states its stderr check; agy names the text its own script fails on
    assert agy.stderr_fail_text == "partial output"
    assert settings.provider("claude_example").stderr_fail_text is None
    assert settings.provider("codex_example").stderr_fail_text is None


def test_a_non_default_envelope_loads_and_reaches_the_runner_settings(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(
        ready,
        f"{AGY}.envelope",
        {"status_key": "state", "ok_values": ["OK", "DONE"], "denied_key": None, "denied_absent": None},
    )
    set_path(ready, f"{AGY}.stderr_fail_text", "stopped early")
    config = load_data(root, ready, "review-run")
    provider = AgentSettings.from_config(config, root).provider("agy_example")
    envelope = provider.envelope
    assert provider.stderr_fail_text == "stopped early"
    assert envelope is not None and (envelope.status_key, envelope.ok_values, envelope.denied_key) == (
        "state",
        ("OK", "DONE"),
        None,
    )
    set_path(ready, f"{AGY}.envelope", None)
    assert (
        AgentSettings.from_config(load_data(root, ready, "review-run"), root).provider("agy_example").envelope
        is None
    )


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (f"{AGY}.envelope", "SUCCESS"),
        (f"{AGY}.envelope.status_key", ""),
        (f"{AGY}.envelope.ok_values", []),
        (f"{AGY}.envelope.ok_values", [""]),
        (f"{AGY}.envelope.denied_key", ""),
        (f"{AGY}.envelope.denied_absent", "maybe"),
        (f"{AGY}.stderr_fail_text", ""),
        (f"{AGY}.stderr_fail_text", 3),
        (f"{AGY}.envelope.unknown_key", 1),
    ],
)
def test_a_bad_envelope_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    problems = problems_of(root, ready, "review-run")
    assert has_problem(problems, path) or any(p.path.startswith(path) for p in problems), [
        (p.path, p.code) for p in problems
    ]


def test_a_missing_denied_absent_choice_is_refused_by_the_runner_settings(
    root: Path, ready: dict[str, Any]
) -> None:
    """The profile shape allows null; the runner settings require the choice while `denied_key` is set (cross-key rule)."""
    set_path(ready, f"{AGY}.envelope.denied_absent", None)
    config = load_data(root, ready, "review-run")
    with pytest.raises(DecisionConfigError, match="denied_absent must be one of ignore, fail"):
        AgentSettings.from_config(config, root)


@pytest.mark.parametrize(("path", "value"), REFUSED)
def test_a_bad_value_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    problems = problems_of(root, ready, "review-run")
    assert has_problem(problems, path) or any(p.path.startswith(path) for p in problems), [
        (p.path, p.code) for p in problems
    ]


@pytest.mark.parametrize(
    "path",
    [
        "review.agents",
        "review.agents.prompt_id",
        "review.agents.work_dir",
        "review.agents.max_capture_bytes",
        "review.agents.kill_wait_s",
        "review.agents.providers",
        *(
            f"{P}.{key}"
            for key in (
                "agent",
                "annotator_aliases",
                "command",
                "stdin",
                "answer_key",
                "envelope",
                "stderr_fail_text",
                "model",
                "effort",
                "timeout_s",
                "concurrency",
                "call_budget",
                "retries",
            )
        ),
    ],
)
def test_a_missing_key_is_refused(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    problems = problems_of(root, ready, "review-run")
    assert any(p.path == path or path.startswith(p.path + ".") for p in problems), [
        (p.path, p.code) for p in problems
    ]


@pytest.mark.parametrize("path", ["review.agents.kill_wait_s", f"{P}.timeout_s"])
def test_a_wait_the_platform_cannot_make_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str
) -> None:
    set_path(ready, path, 1e12)
    assert has_problem(problems_of(root, ready, "review-run"), path, "cross")
    set_path(ready, path, 600)
    assert not has_problem(problems_of(root, ready, "review-run"), path)


def test_only_the_runner_stage_reads_the_agent_keys(root: Path, ready: dict[str, Any]) -> None:
    base = {s: load_data(root, ready).stage_hash_input(s) for s in ("RV", "RX", "S8")}
    set_path(ready, f"{P}.timeout_s", 77)
    changed = {s: load_data(root, ready).stage_hash_input(s) for s in ("RV", "RX", "S8")}
    assert changed["RV"] != base["RV"]  # the runner reads it
    assert (changed["RX"], changed["S8"]) == (base["RX"], base["S8"])  # the export and `decide` do not
