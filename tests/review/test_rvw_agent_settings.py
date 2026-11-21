"""`AgentSettings` (`review.agents.*`, T-013c): every key is taken from the profile (override test) and refused with its dotted
key when missing, mistyped, out of range or a sentinel (refusal test)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from s8_helpers import set_in, values

from curation.decision import DecisionConfigError
from curation.profile.sentinels import Sentinel
from curation.review import AgentSettings

PROVIDER: dict[str, Any] = {
    "agent": "agent-a",
    "annotator_aliases": ["alias-a"],
    "command": ["tool", "--model", "{model}", "--effort", "{effort}", "--in", "{sheet}"],
    "stdin": "prompt",
    "answer_key": "result",
    "envelope": None,
    "stderr_fail_text": None,
    "model": "m-a",
    "effort": "high",
    "timeout_s": 90,
    "concurrency": 3,
    "call_budget": 7,
    "retries": 2,
}


def block() -> dict[str, Any]:
    return {
        "prompt_id": "review_batch_v0",
        "work_dir": "scratch/jobs",
        "max_capture_bytes": 4096,
        "kill_wait_s": 3.5,
        "providers": {"a": copy.deepcopy(PROVIDER), "b": {**copy.deepcopy(PROVIDER), "agent": "agent-b"}},
    }


def vals(**changes: Any) -> dict[str, Any]:
    v = set_in(values(), "review.agents", block())
    for path, value in changes.items():
        v = set_in(v, "review.agents." + path.replace("__", "."), value)
    return v


def load(root: Path, **changes: Any) -> AgentSettings:
    return AgentSettings.from_values(vals(**changes), root)


def test_every_value_is_read_from_the_profile(root: Path) -> None:
    s = load(root)
    assert (s.prompt_id, s.max_capture_bytes, s.kill_wait_s, s.verdict_schema) == (
        "review_batch_v0",
        4096,
        3.5,
        "agent_review.v0",
    )
    assert s.work_dir == (root / "scratch" / "jobs").resolve()
    assert [p.name for p in s.providers] == ["a", "b"]  # profile order
    a = s.provider("a")
    assert (a.agent, a.annotator_aliases, a.stdin, a.answer_key) == (
        "agent-a",
        ("alias-a",),
        "prompt",
        "result",
    )
    assert (a.model, a.effort, a.timeout_s, a.concurrency, a.call_budget, a.retries) == (
        "m-a",
        "high",
        90.0,
        3,
        7,
        2,
    )
    assert a.command == tuple(PROVIDER["command"]) and a.barred_names() == {"agent-a", "alias-a"}


@pytest.mark.parametrize(
    ("path", "value", "check"),
    [
        ("prompt_id", "other_prompt", lambda s: s.prompt_id == "other_prompt"),
        ("work_dir", "elsewhere", lambda s: s.work_dir.name == "elsewhere"),
        ("max_capture_bytes", 17, lambda s: s.max_capture_bytes == 17),
        ("kill_wait_s", 0.25, lambda s: s.kill_wait_s == 0.25),
        ("providers.a.agent", "renamed", lambda s: s.provider("a").agent == "renamed"),
        ("providers.a.annotator_aliases", [], lambda s: s.provider("a").annotator_aliases == ()),
        ("providers.a.command", ["x", "{prompt}"], lambda s: s.provider("a").command == ("x", "{prompt}")),
        ("providers.a.answer_key", None, lambda s: s.provider("a").answer_key is None),
        ("providers.a.model", "m2", lambda s: s.provider("a").model == "m2"),
        ("providers.a.timeout_s", 12.5, lambda s: s.provider("a").timeout_s == 12.5),
        ("providers.a.concurrency", 1, lambda s: s.provider("a").concurrency == 1),
        ("providers.a.call_budget", 0, lambda s: s.provider("a").call_budget == 0),
        ("providers.a.retries", 0, lambda s: s.provider("a").retries == 0),
        ("providers.a.effort", None, lambda s: s.provider("a").effort is None),
    ],
)
def test_a_non_default_value_is_taken(root: Path, path: str, value: Any, check: Any) -> None:
    changes = {path.replace(".", "__"): value}
    if path == "providers.a.effort":  # `{effort}` needs an effort: drop it from the command too
        changes["providers__a__command"] = ["tool", "{sheet}"]
    if path == "providers.a.command":
        changes["providers__a__stdin"] = "none"
    assert check(load(root, **changes))


def test_the_stdin_mode_is_taken(root: Path) -> None:
    s = load(root, providers__a__stdin="none", providers__a__command=["tool", "{prompt_file}"])
    assert s.provider("a").stdin == "none"


@pytest.mark.parametrize(
    ("path", "value", "needle"),
    [
        ("prompt_id", "", "prompt_id"),
        ("prompt_id", "../x", "prompt_id"),
        ("prompt_id", 4, "prompt_id"),
        ("work_dir", "", "work_dir"),
        ("work_dir", "../outside", "outside the project root"),
        ("max_capture_bytes", 0, "max_capture_bytes"),
        ("max_capture_bytes", True, "max_capture_bytes"),
        ("kill_wait_s", 0, "kill_wait_s"),
        ("kill_wait_s", -1, "kill_wait_s"),
        ("kill_wait_s", "soon", "kill_wait_s"),
        ("kill_wait_s", float("inf"), "kill_wait_s"),
        ("providers", {}, "at least one provider"),
        ("providers", [], "providers"),
        ("providers.a.agent", "", "providers.a.agent"),
        ("providers.a.agent", "agent-b", "also the agent of"),
        ("providers.a.agent", " Agent-B ", "also the agent of"),  # one family after `family_key` (T-P3BATCH9)
        ("providers.a.annotator_aliases", "alias", "annotator_aliases"),
        ("providers.a.annotator_aliases", [""], "annotator_aliases"),
        ("providers.a.command", [], "providers.a.command"),
        ("providers.a.command", ["tool", ""], "providers.a.command"),
        ("providers.a.command", ["tool", "{nonsense}", "{prompt_file}"], "unknown placeholder {nonsense}"),
        ("providers.a.stdin", "pipe", "providers.a.stdin"),
        ("providers.a.model", "", "providers.a.model"),
        ("providers.a.timeout_s", 0, "providers.a.timeout_s"),
        ("providers.a.timeout_s", -5, "providers.a.timeout_s"),
        ("providers.a.concurrency", 0, "providers.a.concurrency"),
        ("providers.a.concurrency", 1.5, "providers.a.concurrency"),
        ("providers.a.call_budget", -1, "providers.a.call_budget"),
        ("providers.a.call_budget", "many", "providers.a.call_budget"),
        ("providers.a.retries", -1, "providers.a.retries"),
        ("providers.a.effort", 3, "providers.a.effort"),
    ],
)
def test_a_bad_value_is_refused_naming_the_key(root: Path, path: str, value: Any, needle: str) -> None:
    with pytest.raises(DecisionConfigError, match=needle):
        load(root, **{path.replace(".", "__"): value})


@pytest.mark.parametrize(
    "path",
    [
        "prompt_id",
        "work_dir",
        "max_capture_bytes",
        "kill_wait_s",
        "providers",
        *(f"providers.a.{k}" for k in PROVIDER),
    ],
)
def test_a_missing_value_is_refused_naming_the_key(root: Path, path: str) -> None:
    v = vals()
    node = v["review"]["agents"]
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    del node[leaf]
    with pytest.raises(DecisionConfigError, match=path.rpartition(".")[2]):
        AgentSettings.from_values(v, root)


def test_a_missing_agents_block_is_refused(root: Path) -> None:
    v = values()
    with pytest.raises(DecisionConfigError, match="review.agents"):
        AgentSettings.from_values(v, root)


@pytest.mark.parametrize(
    "key", ["call_budget", "timeout_s", "concurrency", "retries", "model", "answer_key", "effort"]
)
def test_a_sentinel_is_refused_with_its_name(root: Path, key: str) -> None:
    with pytest.raises(DecisionConfigError, match="providers.a." + key):
        load(root, **{f"providers__a__{key}": Sentinel("design_required")})


def test_effort_placeholder_needs_an_effort_and_the_prompt_must_arrive(root: Path) -> None:
    with pytest.raises(DecisionConfigError, match=r"\{effort\} but .*effort is null"):
        load(root, providers__a__effort=None)
    with pytest.raises(DecisionConfigError, match="never reaches"):
        load(root, providers__a__stdin="none", providers__a__command=["tool", "{sheet}"])
    with pytest.raises(DecisionConfigError, match="given twice"):
        load(root, providers__a__stdin="prompt", providers__a__command=["tool", "{prompt}"])


def test_a_link_cannot_lead_the_work_directory_out_of_the_project(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "jobs-link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this platform or account cannot create symbolic links")
    with pytest.raises(DecisionConfigError, match="outside the project root"):
        load(root, work_dir="jobs-link/inner")


def test_the_config_hash_follows_every_value_that_decides_a_call(root: Path) -> None:
    base = load(root).config_hash
    assert load(root).config_hash == base  # pure
    for changes in (
        {"providers__a__timeout_s": 91},
        {"providers__a__command": ["tool", "{prompt_file}", "--other"], "providers__a__stdin": "none"},
        {"prompt_id": "other"},
        {"providers__b__call_budget": 8},
        {"providers__a__envelope": ENVELOPE},
    ):
        assert load(root, **changes).config_hash != base, changes


# ---- T-REVRUN: `envelope` (override and refusal tests) ----------------------------------------------------------------------
ENVELOPE = {
    "status_key": "status",
    "ok_values": ["SUCCESS"],
    "denied_key": "denied_actions",
    "denied_absent": "ignore",
}


def test_an_envelope_is_taken_from_the_profile(root: Path) -> None:
    e = load(root, providers__a__envelope=ENVELOPE).provider("a").envelope
    assert e is not None and (e.status_key, e.ok_values, e.denied_key, e.denied_absent) == (
        "status",
        ("SUCCESS",),
        "denied_actions",
        "ignore",
    )
    other = {"status_key": "state", "ok_values": ["OK", "DONE"], "denied_key": None, "denied_absent": None}
    e = load(root, providers__a__envelope=other).provider("a").envelope
    assert e is not None and (e.status_key, e.ok_values, e.denied_key, e.denied_absent) == (
        "state",
        ("OK", "DONE"),
        None,
        None,
    )
    assert load(root).provider("a").envelope is None and load(root).provider("b").envelope is None


@pytest.mark.parametrize(
    ("value", "needle"),
    [
        ("SUCCESS", "envelope must be null or a mapping"),
        ({**ENVELOPE, "status_key": ""}, "envelope.status_key"),
        ({**ENVELOPE, "status_key": 3}, "envelope.status_key"),
        ({**ENVELOPE, "ok_values": []}, "ok_values must be a non-empty list"),
        ({**ENVELOPE, "ok_values": [""]}, "ok_values must be a non-empty list"),
        ({**ENVELOPE, "ok_values": "SUCCESS"}, "ok_values must be a non-empty list"),
        ({**ENVELOPE, "denied_key": ""}, "envelope.denied_key"),
        ({**ENVELOPE, "denied_key": "status"}, "must be different keys"),
        ({**ENVELOPE, "status_key": "result"}, "must be different keys"),  # the answer key of the provider
        ({**ENVELOPE, "extra": 1}, "unknown key 'extra'"),
        ({"status_key": "status", "denied_key": None}, "ok_values"),
        (Sentinel("design_required"), "envelope"),
        # T-P3B: the meaning of a missing denied key is an explicit choice that exists exactly when there is a key
        ({k: v for k, v in ENVELOPE.items() if k != "denied_absent"}, "denied_absent is missing"),
        ({**ENVELOPE, "denied_absent": None}, "denied_absent must be one of ignore, fail"),
        ({**ENVELOPE, "denied_absent": "maybe"}, "denied_absent must be one of ignore, fail"),
        ({**ENVELOPE, "denied_key": None}, "denied_absent must be null while"),
    ],
)
def test_a_bad_envelope_is_refused_naming_the_key(root: Path, value: Any, needle: str) -> None:
    with pytest.raises(DecisionConfigError, match=needle):
        load(root, providers__a__envelope=value)


def test_denied_absent_fail_is_taken_from_the_profile(root: Path) -> None:
    e = load(root, providers__a__envelope={**ENVELOPE, "denied_absent": "fail"}).provider("a").envelope
    assert e is not None and e.denied_absent == "fail"


# ---- T-P3B: `stderr_fail_text` (override and refusal tests) -------------------------------------------------------------------
def test_stderr_fail_text_is_taken_from_the_profile_and_changes_the_hash(root: Path) -> None:
    base = load(root)
    assert base.provider("a").stderr_fail_text is None
    changed = load(root, providers__a__stderr_fail_text="partial output")
    assert changed.provider("a").stderr_fail_text == "partial output"
    assert changed.config_hash != base.config_hash
    assert load(root, providers__a__envelope=ENVELOPE).config_hash != base.config_hash
    assert (
        load(root, providers__a__envelope={**ENVELOPE, "denied_absent": "fail"}).config_hash
        != load(root, providers__a__envelope=ENVELOPE).config_hash
    )


@pytest.mark.parametrize("value", ["", "  ", 3, ["x"], Sentinel("design_required")])
def test_a_bad_stderr_fail_text_is_refused_naming_the_key(root: Path, value: Any) -> None:
    with pytest.raises(DecisionConfigError, match="providers.a.stderr_fail_text"):
        load(root, providers__a__stderr_fail_text=value)


def test_a_missing_stderr_fail_text_is_refused(root: Path) -> None:
    entry = {k: v for k, v in PROVIDER.items() if k != "stderr_fail_text"}
    with pytest.raises(DecisionConfigError, match="providers.a.stderr_fail_text is missing"):
        load(root, providers__a=entry)


def test_an_envelope_needs_an_answer_key_to_wrap(root: Path) -> None:
    with pytest.raises(DecisionConfigError, match="answer_key is null"):
        load(root, providers__a__envelope=ENVELOPE, providers__a__answer_key=None)
