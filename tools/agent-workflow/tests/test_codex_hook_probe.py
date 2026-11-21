"""Host-probe orchestration with labelled process/DACL doubles; never live Codex."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import codex_guard as guard
import pytest
from test_cli_worker_codex import TOOLS, World, cb, cw


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def write_double_receipt(argv: list[str], payload: dict, refused: bool) -> None:
    """Labelled double of the receipt the real guard appends for one PostModelRequest event."""
    policy = Path(argv[argv.index("--policy") + 1])
    launch = json.loads(policy.read_text(encoding="utf-8"))["launch_id"]
    kind = payload.get("kind", "sampling")
    if refused:
        item = {"type": "hook_failure", "event": "PostModelRequest"}
    elif kind == "sampling":
        item = {"type": "context", "input_tokens": 1}
    else:
        item = {
            "type": "model_request",
            "kind": kind,
            "status": "completed",
            "input_tokens": 1,
            "attempt_number": payload["attempt_number"],
        }
    with (policy.parent / (launch + ".jsonl")).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\n")


def test_probe_fresh_canary_denial_and_dacl_are_required(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    folders: list[Path] = []

    def dacl(folder: Path, timeout: int) -> str:
        assert (
            folder.parent == world.cwd
            and (folder / "canary.txt").read_bytes() == b"owned non-secret canary"
        )
        assert timeout == 20
        folders.append(folder)
        return "D:AI"

    monkeypatch.setattr(probe, "dacl_flag", dacl)

    def run(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" in argv:
            payload = json.loads(kwargs["input"])
            if argv[-1] == "PostModelRequest":
                # Double: the real guard shape is covered by the 0.171.0 probe test below.
                refused = "unexpected_probe_key" in payload
                write_double_receipt(argv, payload, refused)
                return SimpleNamespace(returncode=1 if refused else 0, stdout="{}")
            if payload["tool_name"] == "Bash":
                assert payload["tool_input"] == {"command": "echo codex-hook-positive-control"}
                return SimpleNamespace(returncode=0, stdout="{}")
            assert payload["tool_name"] == "spawn_agent"
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": "tool name not on the exact role allowlist",
                        }
                    }
                ),
            )
        assert "sandbox" in argv and "-P" in argv and "-I" in argv
        assert any("canary.txt" in x for x in argv)
        if argv[-1] == "echo":
            assert Path(argv[-2]).read_text(encoding="utf-8") == "owned non-secret canary"
            return SimpleNamespace(returncode=0, stdout="owned non-secret canary")
        return SimpleNamespace(returncode=77, stdout="")

    monkeypatch.setattr(probe, "run", run)
    report = world.root / "probe-report.json"
    result = probe.probe(world.config, world.cwd, "codex-dev", report)
    assert (
        result["canary_denied"]
        and result["direct_adapter_denied"]
        and result["direct_adapter_allowed"]
    )
    assert result["dacl_flag"] == "D:AI" and len(folders) == 1 and not folders[0].exists()
    assert result["live_exec_resume"].startswith("not_run")
    assert "image_genimagegen" not in result["expected_hook_tools"]
    monkeypatch.setattr(
        probe,
        "run",
        lambda argv, **kw: SimpleNamespace(
            returncode=0, stdout="owned non-secret canary" if argv[-1] == "echo" else "readable"
        ),
    )
    with pytest.raises(ValueError, match="canary denial FAILED"):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert len(folders) == 2 and all(not folder.exists() for folder in folders)


@pytest.mark.parametrize("mutant", ["compaction_as_context", "no_receipt", "wrong_attempt"])
def test_probe_fails_a_guard_that_admits_every_kind_but_writes_the_wrong_receipt(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    mutant: str,
) -> None:
    """T-TOOLP3 (T-CDXHOOK P3 1): exit code 0 and `{}` are not enough; the receipt kinds are asserted too."""
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args: "D:AI")
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    world.write_config(lambda cfg: cfg["runtime"].update(tested_codex_version="0.171.0"))
    original = guard.observe

    def broken(event: dict, policy: dict, directory: Path, kind: str) -> None:
        if kind == "PostModelRequest" and mutant == "compaction_as_context":
            event = {**event, "kind": "sampling"}  # every request counted as the working context
        elif kind == "PostModelRequest" and mutant == "no_receipt":
            return
        elif kind == "PostModelRequest" and mutant == "wrong_attempt":
            event = {**event, "attempt_number": 2}
        original(event, policy, directory, kind)

    monkeypatch.setattr(guard, "observe", broken)

    def dispatch(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" not in argv:
            return (
                SimpleNamespace(returncode=0, stdout="owned non-secret canary")
                if argv[-1] == "echo"
                else SimpleNamespace(returncode=77, stdout="")
            )
        capsys.readouterr()
        code = guard.main(argv[4:], io.BytesIO(kwargs["input"].encode("utf-8")))
        return SimpleNamespace(returncode=code, stdout=capsys.readouterr().out)

    monkeypatch.setattr(probe, "run", dispatch)
    report = world.root / "mutant.json"
    with pytest.raises(
        ValueError, match=r"PostModelRequest probe failed.*'receipts_expected': False"
    ):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert not report.exists()
    assert not list((world.root / ".tmp" / "pm-state" / "codex-hooks").glob("*.jsonl"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DACL wire only")
def test_dacl_flag_reports_auto_inheritance_without_assuming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    for flag in ("D:AI", "D:", "D:PAI"):
        monkeypatch.setattr(
            probe,
            "run",
            lambda *args, flag=flag, **kw: SimpleNamespace(
                returncode=0, stdout="O:SYG:SY" + flag + "(A;;FA;;;SY)"
            ),
        )
        assert probe.dacl_flag(tmp_path, 5) == flag


@pytest.mark.parametrize(
    "broken", ["crash", "crash_negative_only", "deny_all", "wrong_event", "exit_failure", "garbage"]
)
def test_probe_rejects_a_deliberately_broken_adapter(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, broken: str
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args: "D:AI")
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    original_run = guard.run

    def fail(*args: object, **kwargs: object) -> dict:
        if broken == "deny_all":
            raise guard.AdmissionRefusalError("tool name not on the exact role allowlist")
        if broken == "crash_negative_only":
            stream = args[1]
            payload = stream.read()
            if json.loads(payload).get("tool_name") != "spawn_agent":
                return original_run(args[0], io.BytesIO(payload), args[2])
        raise RuntimeError("deliberately broken adapter")

    monkeypatch.setattr(guard, "run", fail)

    def dispatch(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" not in argv:
            return (
                SimpleNamespace(returncode=0, stdout="owned non-secret canary")
                if argv[-1] == "echo"
                else SimpleNamespace(returncode=77, stdout="")
            )
        capsys.readouterr()
        code = guard.main(argv[4:], io.BytesIO(kwargs["input"].encode("utf-8")))
        reply = json.loads(capsys.readouterr().out)
        if broken in ("wrong_event", "exit_failure", "garbage"):
            reply = guard.deny("tool name not on the exact role allowlist")
        if broken == "wrong_event":
            reply["hookSpecificOutput"]["hookEventName"] = "Stop"
        return SimpleNamespace(
            returncode=1 if broken == "exit_failure" else code,
            stdout="not-json" if broken == "garbage" else json.dumps(reply),
        )

    monkeypatch.setattr(probe, "run", dispatch)
    report = world.root / "broken-probe.json"
    with pytest.raises(ValueError):
        probe.probe(world.config, world.cwd, "codex-dev", report)
    assert not report.exists()


@pytest.mark.parametrize("drop_new_keys", [False, True])
def test_probe_checks_a_post_model_request_receipt_per_kind_on_0171(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    drop_new_keys: bool,
) -> None:
    """Real guard on a 0.171.0 profile; the stale-shape variant is the 0.171 probe that passed."""
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args: "D:AI")
    monkeypatch.setattr(
        guard, "__file__", str(world.root / "tools/agent-workflow/hooks/codex_guard.py")
    )
    world.write_config(lambda cfg: cfg["runtime"].update(tested_codex_version="0.171.0"))
    sent: list[str] = []

    def dispatch(argv: list[str], **kwargs: object) -> SimpleNamespace:
        if "--event" not in argv:
            return (
                SimpleNamespace(returncode=0, stdout="owned non-secret canary")
                if argv[-1] == "echo"
                else SimpleNamespace(returncode=77, stdout="")
            )
        payload = json.loads(kwargs["input"])
        if argv[-1] == "PostModelRequest":
            sent.append(payload.get("kind", "no-kind"))
            if drop_new_keys:
                for key in ("kind", "request_id", "attempt_number", "thread_id", "response_id"):
                    payload.pop(key, None)
        capsys.readouterr()
        code = guard.main(argv[4:], io.BytesIO(json.dumps(payload).encode("utf-8")))
        return SimpleNamespace(returncode=code, stdout=capsys.readouterr().out)

    monkeypatch.setattr(probe, "run", dispatch)
    report = world.root / "post-model.json"
    if drop_new_keys:
        with pytest.raises(ValueError, match="PostModelRequest probe failed"):
            probe.probe(world.config, world.cwd, "codex-dev", report)
        assert not report.exists()
    else:
        result = probe.probe(world.config, world.cwd, "codex-dev", report)
        assert result["post_model_request"] == {
            "sampling": True,
            "foreground_compaction": True,
            "background_compaction": True,
            "unknown_key_refused": True,
            "receipts_expected": True,
        }
        assert sent == [
            "sampling",
            "foreground_compaction",
            "background_compaction",
            "background_compaction",
        ]
    # The probe removes its own policy and receipt files.
    assert not list((world.root / ".tmp" / "pm-state" / "codex-hooks").glob("*.jsonl"))


def test_probe_wrong_canary_control_path_cannot_pass(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS))
    probe = cw.sibling("codex_hook_probe")
    monkeypatch.setattr(probe, "ROOT", world.root)
    monkeypatch.setattr(probe, "backend", cb)
    monkeypatch.setattr(cb, "startup_check", lambda *args: None)
    monkeypatch.setattr(cb.hook_module(), "check_version", lambda *args: None)
    monkeypatch.setattr(probe, "dacl_flag", lambda *args: "D:AI")
    monkeypatch.setattr(
        probe,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="some other file"),
    )
    with pytest.raises(ValueError, match="positive control FAILED"):
        probe.probe(world.config, world.cwd, "codex-dev", world.root / "wrong-path.json")
