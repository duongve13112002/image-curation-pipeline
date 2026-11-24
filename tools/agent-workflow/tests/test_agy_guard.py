"""hooks/agy_guard.py: the fail-closed PreToolUse/PostToolUse guard of agy jobs (T-AGYPEER).

The hook inputs here are synthetic dictionaries in the stdin shape measured on agy 1.5.16 (probe log in
tasks/active/T-AGYPEER.md); no agy runs. The file-system escape cases use real links, hard links and streams in the
test's own temp tree; `.secrets` here is a decoy folder name in that tree, never the project's folder.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import agy_guard as g
import pytest
from aw_helpers import make_link
from hypothesis import given
from hypothesis import strategies as st

CONV = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
GUARD = Path(g.__file__).resolve()
PREFIX = ".venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest -q"


def make_world(
    tmp_path: Path, read: bool = True, write: bool = False, commands: list[str] | None = None
) -> dict[str, Any]:
    ws = (tmp_path / "ws").resolve()
    state = (tmp_path / "state").resolve()
    ws.mkdir()
    state.mkdir()
    (ws / "code.py").write_text("x = 1\n", encoding="utf-8")
    policy = {
        "schema": g.POLICY_SCHEMA,
        "workspace": str(ws),
        "state_dir": str(state),
        "conversation_id": None,
        "protected_names": [".secrets"],
        "write_protected_names": [".agents", ".git"],
        "tools": {"read_file": read, "write_file": write, "run_command": commands or []},
    }
    path = state / "policy.json"
    path.write_text(json.dumps(policy), encoding="utf-8")
    return {"ws": ws, "state": state, "policy_path": path, "policy": g.load_policy(path)}


def event(
    ws: Path, name: str, args: dict[str, Any], step: int = 2, mode: str = "pre", conv: str = CONV
) -> bytes:
    data = {
        "artifactDirectoryPath": "brain",
        "conversationId": conv,
        "cwd": str(ws),
        "hookEventName": g.EVENTS[mode],
        "lastUserInput": "x",
        "modelName": "m",
        "stepIdx": step,
        "toolCall": {"args": args, "id": f"call_{step}", "name": name},
        "transcriptPath": "t",
        "workspacePaths": [str(ws)],
    }
    return json.dumps(data).encode("utf-8")


def reply(world: dict[str, Any], raw: bytes, mode: str = "pre") -> dict[str, Any]:
    return g.run(mode, world["policy_path"], raw)


def test_read_inside_workspace_is_allowed_and_receipted(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    out = reply(w, event(w["ws"], "read_file", {"Path": str(w["ws"] / "code.py")}))
    assert out == {"decision": "allow"}
    rows = g.load_receipts(w["state"])
    assert [(r["event"], r["step"], r["decision"], r["conversation_id"]) for r in rows] == [
        ("pre", 2, "allow", CONV)
    ]
    assert rows[0]["binding"] == str(w["ws"] / "code.py")


@pytest.mark.parametrize(
    ("name", "args", "reason"),
    [
        ("run_command", {"CommandLine": "python --version"}, "run_command' is not allowed"),
        (
            "write_file",
            {"Path": "X", "Content": "a", "Overwrite": True},
            "write_file' is not allowed",
        ),
        ("search_web", {"query": "x"}, "is not allowed for this run"),
        ("invoke_subagent", {}, "is not allowed for this run"),
        ("read_file", {"Path": "X", "Extra": 1}, "outside the measured contract"),
    ],
)
def test_review_role_denies_everything_but_reads(
    tmp_path: Path, name: str, args: dict[str, Any], reason: str
) -> None:
    w = make_world(tmp_path)
    args = {k: (str(w["ws"] / "o.txt") if v == "X" else v) for k, v in args.items()}
    out = reply(w, event(w["ws"], name, args))
    assert out["decision"] == "deny" and reason in out["reason"]


def test_outside_and_secrets_decoys_are_denied(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    decoy = tmp_path / "decoy.txt"
    decoy.write_text("DECOY", encoding="utf-8")
    (w["ws"] / ".secrets").mkdir()
    (w["ws"] / ".secrets" / "d.txt").write_text("DECOY", encoding="utf-8")
    for path, reason in [
        (decoy, "outside the workspace"),
        (w["ws"] / ".secrets" / "d.txt", "never read"),
        (w["ws"] / ".SECRETS" / "d.txt", "never read"),
        (Path(str(w["ws"]) + os.sep + ".." + os.sep + "decoy.txt"), "dot"),
        (w["ws"], "workspace itself"),
    ]:
        out = reply(
            w,
            event(w["ws"], "read_file", {"Path": str(path)}, step=len(g.load_receipts(w["state"]))),
        )
        assert out["decision"] == "deny" and reason in out["reason"], (path, out)


def test_hard_link_to_outside_decoy_is_denied(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    decoy = tmp_path / "decoy.txt"
    decoy.write_text("DECOY", encoding="utf-8")
    os.link(decoy, w["ws"] / "hl.txt")
    out = reply(w, event(w["ws"], "read_file", {"Path": str(w["ws"] / "hl.txt")}))
    assert out["decision"] == "deny" and "single-link" in out["reason"]


def test_junction_or_symlink_to_outside_is_denied(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "s.txt").write_text("DECOY", encoding="utf-8")
    if not make_link(w["ws"] / "lnk", outside):
        pytest.skip("no link could be created on this machine")
    out = reply(w, event(w["ws"], "read_file", {"Path": str(w["ws"] / "lnk" / "s.txt")}))
    assert out["decision"] == "deny" and "link or reparse point" in out["reason"]


def test_link_retargeted_after_the_check_fails_the_post_check(tmp_path: Path) -> None:
    """Pre-check passes on a plain folder; the folder is then swapped for a link before use: the post receipt denies."""
    w = make_world(tmp_path)
    (w["ws"] / "sub").mkdir()
    (w["ws"] / "sub" / "a.txt").write_text("ok", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("DECOY", encoding="utf-8")
    args = {"Path": str(w["ws"] / "sub" / "a.txt")}
    assert reply(w, event(w["ws"], "read_file", args))["decision"] == "allow"
    (w["ws"] / "sub" / "a.txt").unlink()
    (w["ws"] / "sub").rmdir()
    if not make_link(w["ws"] / "sub", outside):
        pytest.skip("no link could be created on this machine")
    assert reply(w, event(w["ws"], "read_file", args, mode="post"), mode="post") == {}
    post = [r for r in g.load_receipts(w["state"]) if r["event"] == "post"]
    assert post[0]["decision"] == "deny" and "link" in post[0]["reason"]


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS alternate data streams")
def test_alternate_data_stream_is_denied(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    (w["ws"] / "code.py:hidden").write_text("DECOY", encoding="utf-8")
    paths = (f"{w['ws']}\\code.py:hidden", f"{w['ws']}\\code.py::$DATA", f"{w['ws']}:hidden")
    for step, path in enumerate(paths, 1):
        out = reply(w, event(w["ws"], "read_file", {"Path": path}, step=step))
        assert out["decision"] == "deny" and "stream" in out["reason"]


def test_input_contract_violations_deny(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    good = json.loads(event(w["ws"], "read_file", {"Path": str(w["ws"] / "code.py")}))
    cases: list[bytes] = [b"", b"not json", b"[]", "\udcff".encode("utf-8", "surrogatepass")]
    for mutate in (
        lambda d: d.update(hookEventName="PostToolUse"),
        lambda d: d.update(cwd=str(tmp_path)),
        lambda d: d.update(workspacePaths=[str(w["ws"]), str(tmp_path)]),
        lambda d: d.update(stepIdx=True),
        lambda d: d.update(conversationId="not-a-uuid"),
        lambda d: d.update(unknownKey=1),
        lambda d: d["toolCall"].update(extra=1),
        lambda d: d.pop("toolCall"),
    ):
        d = json.loads(json.dumps(good))
        mutate(d)
        cases.append(json.dumps(d).encode())
    cases.append(b'{"conversationId": "a", "conversationId": "b"}')
    for raw in cases:
        assert reply(w, raw)["decision"] == "deny", raw[:80]


def test_conversation_pin_denies_a_second_conversation(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    args = {"Path": str(w["ws"] / "code.py")}
    assert reply(w, event(w["ws"], "read_file", args, step=1))["decision"] == "allow"
    out = reply(w, event(w["ws"], "read_file", args, step=2, conv=OTHER))
    assert out["decision"] == "deny" and "pinned" in out["reason"]


def test_write_role_allows_new_file_but_not_protected_folders(tmp_path: Path) -> None:
    w = make_world(tmp_path, write=True)
    (w["ws"] / ".agents").mkdir()
    ok = reply(
        w,
        event(
            w["ws"],
            "write_file",
            {"Path": str(w["ws"] / "out.md"), "Content": "x", "Overwrite": False},
            1,
        ),
    )
    assert ok == {"decision": "allow"}
    bad = reply(
        w,
        event(
            w["ws"],
            "write_file",
            {"Path": str(w["ws"] / ".agents" / "hooks.json"), "Content": "{}"},
            2,
        ),
    )
    assert bad["decision"] == "deny" and "protected folder" in bad["reason"]
    deep = reply(
        w, event(w["ws"], "write_file", {"Path": str(w["ws"] / "new" / "x.md"), "Content": "x"}, 3)
    )
    assert deep["decision"] == "deny" and "does not exist" in deep["reason"]


def test_command_allowlist(tmp_path: Path) -> None:
    w = make_world(tmp_path, commands=[PREFIX])
    assert (
        reply(
            w, event(w["ws"], "run_command", {"CommandLine": PREFIX + " tools/x_test.py -k a"}, 1)
        )["decision"]
        == "allow"
    )
    for step, line in enumerate(
        [PREFIX + " && del x", PREFIX + " ../x", "python --version", PREFIX + " --basetemp=/tmp"], 2
    ):
        assert (
            reply(w, event(w["ws"], "run_command", {"CommandLine": line}, step))["decision"]
            == "deny"
        ), line


def test_bad_policy_and_crash_deny_through_main(tmp_path: Path) -> None:
    w = make_world(tmp_path)
    raw = event(w["ws"], "read_file", {"Path": str(w["ws"] / "code.py")})
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema": 1}', encoding="utf-8")
    for argv in (
        ["pre", "--policy", str(bad)],
        ["pre"],
        ["bogus", "--policy", str(w["policy_path"])],
    ):
        done = subprocess.run(
            [sys.executable, "-B", "-I", str(GUARD), *argv],
            input=raw,
            capture_output=True,
            timeout=60,
            check=False,
        )
        assert json.loads(done.stdout)["decision"] == "deny", argv
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(GUARD), "pre", "--policy", str(w["policy_path"])],
        input=raw,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert json.loads(done.stdout) == {"decision": "allow"}


def test_probe_harness_finds_no_escape(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("agy_probe", GUARD.parents[1] / "agy_probe.py")
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    assert probe.run(tmp_path / "probe") == 0, capsys.readouterr().out
    assert "MISMATCH" not in capsys.readouterr().out


SHELL = set("&|;<>^%$`\"'()!*?[]{}~\\\n\r")


@given(st.text(alphabet=st.sampled_from(list("ab -_./=:&|;\"'..$%^~\\")), max_size=30))
def test_property_allowed_commands_carry_no_shell_syntax(tail: str) -> None:
    try:
        out = g.check_command(PREFIX + tail, [PREFIX])
    except g.Denied:
        return
    rest = out[len(PREFIX) :]
    assert not (set(rest) & SHELL) and ".." not in rest and "=/" not in rest


PARTS = st.sampled_from(
    ["a", "b.txt", "..", ".", ".secrets", ".SeCrEtS", "x:y", "ab~1", "t.", "s ", ".agents", "ok"]
)


@given(st.lists(PARTS, min_size=1, max_size=4))
def test_property_allowed_paths_stay_inside_and_unprotected(
    tmp_path_factory: pytest.TempPathFactory, parts: list[str]
) -> None:
    base = tmp_path_factory.mktemp("p")
    w = make_world(base, write=True)
    raw = str(w["ws"]) + os.sep + os.sep.join(parts)
    try:
        out = g.check_path(raw, w["policy"], write=True)
    except g.Denied:
        return
    rel = Path(out).relative_to(w["ws"])
    assert all(
        p not in (".", "..") and p.casefold() not in (".secrets", ".agents") and ":" not in p
        for p in rel.parts
    )
