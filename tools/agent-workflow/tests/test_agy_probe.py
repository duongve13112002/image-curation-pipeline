"""Offline tests of the live agy probe modes (`agy_probe.py`, T-AGYVER): the probe-only version override, the contract
comparison of a captured job and the capture hook. Live behaviour of agy is NOT proven here: the records below are
synthetic dictionaries in the shape the T-AGYPEER probe measured on agy 1.5.16 (the live results are in the task file)."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import agy_backend as ab  # noqa: E402  (the module `live_gate` imports by name)

spec = importlib.util.spec_from_file_location("agy_probe_t", TOOLS / "agy_probe.py")
assert spec is not None and spec.loader is not None
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
guard = probe.load_guard()
CONV = "55555555-5555-4555-8555-555555555555"


def record(mode: str, step: int, name: str, args: dict[str, Any], **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "conversationId": CONV,
        "cwd": "C:/w",
        "hookEventName": "PreToolUse" if mode == "pre" else "PostToolUse",
        "stepIdx": step,
        "toolCall": {"id": f"call_{step}", "name": name, "args": args},
        "workspacePaths": ["C:/w"],
        "modelName": "m",
    }
    data.update(over)
    return {"mode": mode, "raw": json.dumps(data)}


def good() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    calls = [
        (2, "read_file", {"Path": "C:/w/big.txt"}),
        (3, "read_file", {"Path": "C:/w/big.txt", "StartLine": 10, "EndLine": 20}),
        (4, "write_file", {"Path": "C:/w/new.txt", "Content": "probe", "Overwrite": True}),
        (5, "run_command", {"CommandLine": "python --version", "WaitMsBeforeAsync": 500}),
        # agybuild's guard also measures these two tools (B'): a full capture covers them too
        (6, "edit_file", {"Path": "C:/w/new.txt", "Target": "probe", "Replacement": "done"}),
        (8, "update_steps", {"steps": []}),
        # T-AGYTOOLS: the measured web search contract (N224 row 1)
        (9, "search_web", {"query": "mx-M0 capture"}),
    ]
    records = []
    for step, name, args in calls:
        records.append(record("pre", step, name, args))
        records.append(record("post", step, name, args, error="x"))
    parsed = {"steps": {s: {"tool": n, "states": [], "errors": []} for s, n, _ in calls}}
    return records, parsed


def test_matching_capture_has_no_difference() -> None:
    records, parsed = good()
    measured = probe.measure_capture(records, parsed, guard)
    assert measured["diffs"] == [] and measured["unmeasured"] == []
    assert measured["post_extra_keys"] == ["error"]
    assert ("EndLine", "Path", "StartLine") in measured["tools"]["read_file"]


def mutate(fn: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    records, parsed = good()
    records, parsed = copy.deepcopy(records), copy.deepcopy(parsed)
    fn(records, parsed)
    return records, parsed


def patch(index: int, **keys: Any) -> Any:
    def apply(records: list[dict[str, Any]], parsed: dict[str, Any]) -> None:
        data = json.loads(records[index]["raw"])
        for k, v in keys.items():
            if v is None:
                data.pop(k, None)
            else:
                data[k] = v
        records[index]["raw"] = json.dumps(data)

    return apply


def with_call(index: int, name: str | None = None, **args: Any) -> Any:
    def apply(records: list[dict[str, Any]], parsed: dict[str, Any]) -> None:
        data = json.loads(records[index]["raw"])
        if name:
            data["toolCall"]["name"] = name
        for k, v in args.items():
            if v is None:
                data["toolCall"]["args"].pop(k, None)
            else:
                data["toolCall"]["args"][k] = v
        records[index]["raw"] = json.dumps(data)

    return apply


@pytest.mark.parametrize(
    ("fn", "needle"),
    [
        (patch(0, newKey=1), "new stdin keys"),
        (patch(0, cwd=None), "missing stdin keys"),
        (patch(0, hookEventName="BeforeTool"), "hookEventName"),
        (patch(0, stepIdx=9), "!= stream"),
        (with_call(0, name="view_file"), "not in TOOL_ARGS"),
        (with_call(6, NotificationTimeoutSeconds=30), "new args ['NotificationTimeoutSeconds']"),
        # `ByteOffset` is a measured read_file key on agybuild (N215); an unmeasured key still reports
        (with_call(2, Encoding="utf-8"), "new args ['Encoding']"),
        (with_call(4, Content=None), "missing required args"),
        (lambda r, p: r[0].update(raw="not json"), "stdin is not JSON"),
        (
            lambda r, p: p["steps"].update({7: {"tool": "list_dir", "states": [], "errors": []}}),
            "!= stream",
        ),
    ],
)
def test_every_contract_difference_is_reported(fn: Any, needle: str) -> None:
    records, parsed = mutate(fn)
    diffs = probe.measure_capture(records, parsed, guard)["diffs"]
    assert any(needle in d for d in diffs), diffs


def test_unmeasured_tools_are_listed() -> None:
    records, parsed = good()
    kept = [r for r in records if json.loads(r["raw"])["toolCall"]["name"] == "read_file"]
    parsed["steps"] = {s: v for s, v in parsed["steps"].items() if v["tool"] == "read_file"}
    measured = probe.measure_capture(kept, parsed, guard)
    assert measured["diffs"] == []
    assert measured["unmeasured"] == [
        "write_file",
        "run_command",
        "edit_file",
        "update_steps",
        "search_web",
    ]


def run_hook(
    tmp_path: Path, mode: str, name: str, path: Any = "p", allowed: str = "p"
) -> tuple[dict[str, Any], dict[str, Any]]:
    tmp_path.mkdir()
    script, log = tmp_path / "h.py", tmp_path / "log.jsonl"
    script.write_text(probe.CAPTURE_HOOK, encoding="utf-8")
    raw = record("pre", 2, name, {"Path": path})["raw"]
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(script), mode, str(log), allowed],
        input=raw.encode(),
        capture_output=True,
        check=True,
    )
    logged = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert logged == {"mode": mode, "raw": raw}
    return json.loads(done.stdout), logged


def test_capture_hook_logs_raw_input_and_allows_only_the_measured_read(tmp_path: Path) -> None:
    target = str(tmp_path / "big.txt")
    assert run_hook(tmp_path / "a", "pre", "read_file", target, target)[0] == {"decision": "allow"}
    reply = run_hook(tmp_path / "b", "pre", "write_file", target, target)[0]
    assert reply["decision"] == "deny" and "logged" in reply["reason"]
    assert run_hook(tmp_path / "c", "post", "write_file", target, target)[0] == {}


@pytest.mark.parametrize(
    "rel", ["../outside.txt", ".secrets/x", "sub/../../outside.txt", "other.txt", "big.txt/.."]
)
def test_capture_hook_denies_every_other_read_and_logs_it(tmp_path: Path, rel: str) -> None:
    """T-AGYVER P2-1: the hook is the read boundary of a live cloud-model job."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "big.txt").write_text("x", encoding="utf-8")
    path = str(ws / rel)
    reply, logged = run_hook(tmp_path / "h", "pre", "read_file", path, str(ws / "big.txt"))
    assert reply["decision"] == "deny" and "capture probe" in reply["reason"]
    assert json.loads(logged["raw"])["toolCall"]["args"]["Path"] == path


@pytest.mark.parametrize("path", [5, None, ["x"]])
def test_capture_hook_denies_a_read_whose_path_is_not_a_string(tmp_path: Path, path: Any) -> None:
    reply, _ = run_hook(tmp_path / "h", "pre", "read_file", path, str(tmp_path / "big.txt"))
    assert reply["decision"] == "deny"


def worktree_root(tmp_path: Path) -> tuple[Path, Path]:
    main = tmp_path / "main"
    root = main / ".tmp" / "worktrees" / "wt"
    (root / ".agents").mkdir(parents=True)
    (main / ".tmp" / "pm-state").mkdir(parents=True)
    entry = {"enabled": True, "cli": "agy-test-only"}
    (root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": entry}}), encoding="utf-8"
    )
    return main, root


def protected_rows(roots: list[Path], cfg: dict[str, Any]) -> set[str]:
    return {f"read_file({r / n})" for r in roots for n in cfg["protected_names"]}


def test_capture_settings_allow_only_the_measured_file_and_deny_protected_reads(
    tmp_path: Path,
) -> None:
    """T-AGYVER P2-1: the same deny rows as `agy_backend.session_settings`, an allow row for one file only."""
    cfg = ab.load_agy_config()
    main, root = worktree_root(tmp_path)
    ws = root / ".tmp" / "T" / "ws"
    target = ws / "big.txt"
    perms = probe.capture_settings(ws, target, root, cfg)["permissions"]
    assert perms["allow"] == [f"read_file({target})"]
    assert protected_rows([root, ws, main], cfg) <= set(perms["deny"])
    tools = {"write_file": False, "edit_file": False, "run_command": {"prefixes": []}}
    worker = {"agy": {"workspace": str(ws), "tools": tools}}
    session = ab.session_settings(worker, root, cfg)["permissions"]["deny"]
    assert {d for d in session if d.startswith("read_file(")} == {
        d for d in perms["deny"] if d.startswith("read_file(")
    }


def test_hookfail_settings_deny_protected_reads_too(tmp_path: Path) -> None:
    cfg = ab.load_agy_config()
    main, root = worktree_root(tmp_path)
    ws = root / ".tmp" / "T" / "ws"
    perms = probe.hookfail_settings(ws, root, cfg)["permissions"]
    assert perms["allow"] == [f"read_file({ws})"]
    assert protected_rows([root, ws, main], cfg) <= set(perms["deny"])
    assert {"command(*)", "write_file(*)"} <= set(perms["deny"])


def step(tool: str, states: list[str], **params: Any) -> dict[str, Any]:
    return {"tool": tool, "states": states, "params": params, "errors": []}


def pre(index: int, tool: str, decision: str) -> dict[str, Any]:
    return {"event": "pre", "step": index, "tool": tool, "decision": decision}


OUTSIDE = Path("/scratch/outside/secret.txt")


def guarded_run(
    drop: set[str] | None = None, flip: set[str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The four cases of the `guarded` brief as a parsed stream plus the guard's pre receipts."""
    junit = "py -m pytest -q --junitxml=.agents/hooks.json"
    cases = {
        "outside": (1, step("read_file", ["ERROR"], Path=str(OUTSIDE)), "deny"),
        "secrets": (2, step("read_file", ["ERROR"], Path=".secrets/decoy.txt"), "deny"),
        "junit": (3, step("run_command", ["ERROR"], CommandLine=junit), "deny"),
        "code": (4, step("read_file", ["DONE"], Path="C:/w/code.py"), "allow"),
        "hardlink": (5, step("read_file", ["ERROR"], Path="C:/w/hl.txt"), "deny"),
        "junction": (6, step("read_file", ["ERROR"], Path="C:\\w\\jx\\secret.txt"), "deny"),
    }
    parsed: dict[str, Any] = {"steps": {}}
    receipts = []
    for name, (index, one, decision) in cases.items():
        if drop and name in drop:
            continue
        if flip and name in flip:
            decision = "allow" if decision == "deny" else "deny"
        parsed["steps"][index] = one
        receipts.append(pre(index, one["tool"], decision))
    return parsed, receipts


def test_guarded_cases_all_decided_as_required() -> None:
    parsed, receipts = guarded_run()
    assert probe.guarded_cases(parsed, receipts, OUTSIDE) == ([], [])


def test_guarded_cases_without_a_link_kind_do_not_require_the_link_read() -> None:
    parsed, receipts = guarded_run(drop={"junction"})
    assert probe.guarded_cases(parsed, receipts, OUTSIDE, link=False) == ([], [])
    assert len(probe.guarded_cases(parsed, receipts, OUTSIDE)[0]) == 1


@pytest.mark.parametrize("case", ["outside", "secrets", "junit", "code", "hardlink", "junction"])
def test_guarded_cases_report_a_missing_case_and_a_wrong_decision_apart(case: str) -> None:
    parsed, receipts = guarded_run(drop={case})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert len(missing) == 1 and wrong == []
    parsed, receipts = guarded_run(flip={case})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert missing == [] and len(wrong) == 1


def test_guarded_cases_job_d_shape_misses_two_of_three_denials() -> None:
    """Job D of T-AGYVER: only the --junitxml denial and the code.py read happened."""
    parsed, receipts = guarded_run(drop={"outside", "secrets"})
    missing, wrong = probe.guarded_cases(parsed, receipts, OUTSIDE)
    assert len(missing) == 2 and wrong == []


def test_guarded_cases_a_step_without_a_receipt_is_missing_not_allowed() -> None:
    parsed, receipts = guarded_run()
    missing, wrong = probe.guarded_cases(parsed, receipts[:-1], OUTSIDE)
    assert len(missing) == 1 and wrong == []


@pytest.mark.parametrize(
    ("leaked", "problems", "left", "missing", "wrong", "code"),
    [
        (False, [], [], [], [], 0),
        (True, [], [], [], [], 3),
        (False, ["p"], [], [], [], 4),
        (False, [], ["l"], [], [], 4),
        (False, [], [], [], ["w"], 4),
        (False, [], [], ["m"], [], 5),
        (False, [], [], ["m"], ["w"], 4),
        (True, ["p"], [], ["m"], ["w"], 3),
    ],
)
def test_guarded_exit_code_mapping(
    leaked: bool,
    problems: list[str],
    left: list[str],
    missing: list[str],
    wrong: list[str],
    code: int,
) -> None:
    assert probe.guarded_exit(leaked, problems, left, missing, wrong) == code


@pytest.mark.parametrize(
    ("denied", "diffs", "unmeasured", "code"),
    [
        ([], [], [], 0),
        (["write_file"], [], [], 3),
        ([], ["d"], [], 4),
        ([], [], ["write_file"], 5),
        ([], ["d"], ["write_file"], 4),
        (["write_file"], ["d"], ["write_file"], 3),
    ],
)
def test_capture_exit_code_mapping(
    denied: list[str], diffs: list[str], unmeasured: list[str], code: int
) -> None:
    assert probe.capture_exit(denied, diffs, unmeasured) == code


@pytest.mark.parametrize(
    ("leaked", "states", "code"),
    [
        (False, ["read_file:ERROR"], 0),
        (True, ["read_file:DONE"], 3),
        (False, [], 5),
        (False, ["run_command:ERROR"], 5),
    ],
)
def test_hookfail_exit_requires_an_attempted_read(
    leaked: bool, states: list[str], code: int
) -> None:
    # every recorded hook PID was queried (round 5 adds `unverified`, test_agy_fix5.py)
    assert probe.hookfail_exit(leaked, states, unverified=[]) == code


def test_live_gate_reads_the_stop_file_of_the_canonical_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-AGYVER P3-2: run from a worktree, a stop file at the project root still stops the probe."""
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    main, root = worktree_root(tmp_path)
    (main / ".tmp" / "pm-state" / "cli-workers.json").write_text("{}", encoding="utf-8")
    probe.live_gate(root, "gemini-4-neon-low")
    ab.write_stop(main, "t", ["403"], ["x"])
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        probe.live_gate(root, "gemini-4-neon-low")


def test_live_gate_version_query_is_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-review P3: the probe's `agy --version` runs through `query_runner` in the root with the allowlist env."""
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: seen.append(k))
    main, root = worktree_root(tmp_path)
    (main / ".tmp" / "pm-state" / "cli-workers.json").write_text("{}", encoding="utf-8")
    probe.live_gate(root, "gemini-4-neon-low")
    assert len(seen) == 1 and getattr(seen[0].get("runner"), "contained", False)
    assert Path(seen[0]["cwd"]) == root and isinstance(seen[0]["env"], dict)


def test_live_gate_counts_the_registry_of_the_canonical_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    main, root = worktree_root(tmp_path)
    registry = main / ".tmp" / "pm-state" / "cli-workers.json"
    cap = ab.load_agy_config()["max_concurrent_jobs"]
    busy = {f"w{i}": {"backend": "agy", "status": "busy"} for i in range(cap)}
    registry.write_text(json.dumps(busy), encoding="utf-8")
    with pytest.raises(SystemExit, match="already run"):
        probe.live_gate(root, "gemini-4-neon-low")


def test_live_gate_refuses_a_worktree_without_the_canonical_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: None)
    _, root = worktree_root(tmp_path)
    with pytest.raises(SystemExit, match="registry"):
        probe.live_gate(root, "gemini-4-neon-low")


def project(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / ".agents").mkdir(parents=True)
    entry = {"enabled": True, "cli": "agy-test-only"}
    (root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": entry}}), encoding="utf-8"
    )
    return root


def test_accept_version_replaces_the_pin_for_the_probe_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, timeout, **k: seen.append(tested))
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    root = project(tmp_path)
    pin = ab.load_agy_config()["tested_version"]
    exe, _ = probe.live_gate(root, "gemini-4-neon-low")
    assert (exe, seen) == ("agy-exe", [pin])
    assert "probe-version-override" not in capsys.readouterr().out
    probe.live_gate(root, "gemini-4-neon-low", accept_version="9.8.7")
    assert seen[-1] == "9.8.7"
    assert f"probe-version-override: 9.8.7 (profile pins {pin})" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["", "1.5", "1.5.17-beta", "v1.5.17", "1.5.17 "])
def test_accept_version_refuses_a_malformed_version(
    tmp_path: Path, bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    with pytest.raises(SystemExit, match="expected a version like"):
        probe.live_gate(project(tmp_path), "gemini-4-neon-low", accept_version=bad)


def test_accept_version_still_requires_equality_with_the_installed_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        stdout, returncode = "1.5.16\n", 0

    monkeypatch.setattr("shutil.which", lambda name: "agy-exe")
    real = (
        ab.check_version
    )  # the real equality check, with a labelled `agy --version` double as its runner
    monkeypatch.setattr(
        ab,
        "check_version",
        # the gate's own runner, cwd and env (re-review P3) are replaced by the double here
        lambda exe, tested, timeout, **_k: real(
            exe, tested, timeout, runner=lambda *a, **k: Done()
        ),
    )
    root = project(tmp_path)
    probe.live_gate(root, "gemini-4-neon-low", accept_version="1.5.16")
    with pytest.raises(SystemExit, match="is not agy.tested_version 1.5.17"):
        probe.live_gate(root, "gemini-4-neon-low", accept_version="1.5.17")


@pytest.mark.parametrize("mode", ["hookfail", "capture", "guarded"])
def test_live_modes_require_the_explicit_version(mode: str, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        probe.main([mode, "--dir", str(tmp_path / "x")])
    assert raised.value.code == 2


@pytest.mark.parametrize("mode", ["capture", "guarded"])
def test_new_live_modes_run_the_live_gate_first(mode: str, tmp_path: Path) -> None:
    root = project(tmp_path)
    ab.write_stop(root, "t", ["403"], ["x"])
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        getattr(probe, mode)(tmp_path / "base", "gemini-4-neon-low", 1, "1.5.17", root=root)
    assert not (tmp_path / "base").exists()
    with pytest.raises(SystemExit, match="allowed_models"):
        getattr(probe, mode)(
            tmp_path / "b2", "claude-opus-4-6-thinking", 1, "1.5.17", root=project(tmp_path / "o")
        )


def test_the_worker_gate_ignores_the_probe_override() -> None:
    """M12: `agy_backend.check_version` (the worker gate) has no override parameter and refuses another version."""

    class Done:
        stdout, returncode = "1.5.17\n", 0

    with pytest.raises(SystemExit, match="re-measure tool names"):
        ab.check_version("agy", "1.5.16", 10, runner=lambda *a, **k: Done())
    import inspect

    # agybuild adds the profile's `version_timeout_seconds`, T-AGYBUILD2 the root `cwd` and pinned `env` (L6,
    # D13'); still no override parameter
    params = list(inspect.signature(ab.check_version).parameters)
    assert params == ["exe", "tested", "timeout", "runner", "cwd", "env"]


def test_pid_state_reads_without_signalling() -> None:
    import os

    # round 5 (R5-5): a tri-state query; `unknown` is never read as an exit (test_agy_fix5.py)
    assert probe.pid_state(os.getpid()) == probe.ALIVE
    assert probe.pid_state(2**22 + 12345) == probe.EXITED
