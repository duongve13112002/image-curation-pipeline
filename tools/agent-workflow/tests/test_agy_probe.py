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
        (with_call(2, ByteOffset=5), "new args ['ByteOffset']"),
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
    assert measured["diffs"] == [] and measured["unmeasured"] == ["write_file", "run_command"]


def run_hook(tmp_path: Path, mode: str, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    tmp_path.mkdir()
    script, log = tmp_path / "h.py", tmp_path / "log.jsonl"
    script.write_text(probe.CAPTURE_HOOK, encoding="utf-8")
    raw = record("pre", 2, name, {"Path": "p"})["raw"]
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(script), mode, str(log)],
        input=raw.encode(),
        capture_output=True,
        check=True,
    )
    logged = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert logged == {"mode": mode, "raw": raw}
    return json.loads(done.stdout), logged


def test_capture_hook_logs_raw_input_and_allows_only_reads(tmp_path: Path) -> None:
    assert run_hook(tmp_path / "a", "pre", "read_file")[0] == {"decision": "allow"}
    reply = run_hook(tmp_path / "b", "pre", "write_file")[0]
    assert reply["decision"] == "deny" and "logged" in reply["reason"]
    assert run_hook(tmp_path / "c", "post", "write_file")[0] == {}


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
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, **k: seen.append(tested))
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
        ab, "check_version", lambda exe, tested: real(exe, tested, runner=lambda *a, **k: Done())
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
        ab.check_version("agy", "1.5.16", runner=lambda *a, **k: Done())
    import inspect

    assert list(inspect.signature(ab.check_version).parameters) == ["exe", "tested", "runner"]


def test_pid_alive_reads_without_signalling() -> None:
    import os

    assert probe.pid_alive(os.getpid()) is True
    assert probe.pid_alive(2**22 + 12345) is False
