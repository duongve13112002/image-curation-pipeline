"""T-AGYDENY (option C1, decision 590; decision 593): `agy.read_protected_paths` deny rows and the per-turn
workspace ACL grant of agy's terminal-sandbox capability SID.

TEST DOUBLE (labelled): `FakeDacl` stands in for `agy_backend.WinDacl` (the Win32 DACL runner) in the lifecycle
tests. `test_real_dacl_grant_and_restore_on_scratch` is the one real Windows test: it grants and removes a harmless,
unheld capability SID on a scratch folder under the pytest basetemp and proves before == after.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
AW_DIR = HERE.parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ab = _load("t_deny_agy_backend", AW_DIR / "agy_backend.py")
TRACKED = json.loads((AW_DIR / "agy_profiles.json").read_text(encoding="utf-8"))
# test-only: a syntactically valid AppContainer capability SID that no process holds (harmless to grant)
HARMLESS_SID = "S-1-15-3-1024-1-2-3-4-5-6-7-8"
OTHER_SID = "S-1-15-3-1024-11-22-33-44-55-66-77-88"


def profile(tmp_path: Path, **agy: Any) -> Path:
    data = copy.deepcopy(TRACKED)
    protected = agy.get("read_protected_paths")
    if isinstance(protected, list) and "command_read_accepted_paths" not in agy:
        # decision 679: the accepted exceptions must stay inside the protected list the test overrides
        keep = [p for p in data["agy"]["command_read_accepted_paths"] if p["path"] in protected]
        agy = {**agy, "command_read_accepted_paths": keep}
    data["agy"].update(agy)
    path = tmp_path / "agy_profiles.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = (tmp_path / "home").resolve()
    folder.mkdir()
    monkeypatch.setenv(ab.USER_PROFILE_ENV, str(folder))
    return folder


# ---- read_protected_paths -----------------------------------------------------------------------------------


def test_tracked_profile_carries_both_keys(home: Path) -> None:
    cfg = ab.load_agy_config()
    assert "@user_profile/.ssh" in cfg["read_protected_paths"]
    # T-AGYVER6 (measured on agy 1.5.22: a sandboxed command listed `~/.gemini` with no deny row; the other
    # profile folders were refused by their rows): every agent CLI profile folder carries a read deny row
    for name in (".claude", ".codex", ".gemini"):
        assert f"@user_profile/{name}" in cfg["read_protected_paths"]
    assert ab.CAPABILITY_SID.fullmatch(cfg["command_acl_grant"]["capability_sid"])


def test_gemini_file_tool_deny_row_stays_in_every_ruleset_with_the_accepted_exception(
    tmp_path: Path, home: Path
) -> None:
    """Decision 679 accepts a sandboxed command's read of `~/.gemini`; the file-tool deny row stays for every role,
    command roles off here (`test_agy_ver6` checks the command-on ruleset of a command role)."""
    cfg = ab.load_agy_config(profile(tmp_path))
    assert "@user_profile/.gemini" in cfg["command_read_accepted_paths"]
    root = (tmp_path / "root").resolve()
    ws = root / "ws"
    ws.mkdir(parents=True)
    for name, role in cfg["roles"].items():
        worker = {"agy": {"workspace": str(ws), "tools": role["tools"]}}
        deny = ab.session_settings(worker, root, cfg)["permissions"]["deny"]
        assert f"read_file({home / '.gemini'})" in deny, name


def test_override_renders_rows_for_sessions_and_probes(tmp_path: Path, home: Path) -> None:
    cfg = ab.load_agy_config(
        profile(
            tmp_path, read_protected_paths=["@user_profile/vault/keys", "@user_profile/.gemini"]
        )
    )
    root = (tmp_path / "root").resolve()
    ws = root / "ws"
    ws.mkdir(parents=True)
    rows = ab.read_deny_rows(root, ws, cfg)  # the one source `agy_probe` uses too
    assert f"read_file({home / 'vault' / 'keys'})" in rows
    assert not any(".ssh" in r for r in rows)  # the override replaced the tracked list
    review = cfg["roles"]["agy-review"]["tools"]
    deny = ab.session_settings({"agy": {"workspace": str(ws), "tools": review}}, root, cfg)[
        "permissions"
    ]["deny"]
    assert f"read_file({home / 'vault' / 'keys'})" in deny
    # the smallest legal list (round 5, P3-2): only the mandatory `.gemini` row
    least = ab.load_agy_config(profile(tmp_path, read_protected_paths=["@user_profile/.gemini"]))
    assert [r for r in ab.read_deny_rows(root, ws, least) if str(home) in r] == [
        f"read_file({home / '.gemini'})"
    ]


@pytest.mark.parametrize(
    "value",
    [
        "@user_profile/.ssh",
        ["~/.ssh"],
        ["@user_profile"],
        ["@user_profile/"],
        ["@user_profile/../x"],
        ["@user_profile/a\\b"],
        ["%APPDATA%/x"],
        ["$HOME/.ssh"],
        ["@user_profile/a b"],
        ["C:/Users/x/.ssh"],
        ["/root/.ssh"],
        ["@user_profile/.ssh", "@USER_PROFILE/.ssh"],
        ["@user_profile/.ssh", "@user_profile/.SSH"],
        ["@user_profile/x."],
        [3],
    ],
)
def test_bad_entries_refused(tmp_path: Path, home: Path, value: Any) -> None:
    with pytest.raises(SystemExit, match="read_protected_paths"):
        ab.load_agy_config(profile(tmp_path, read_protected_paths=value))


@pytest.mark.parametrize("raw", [None, "", "relative/home", "missing"])
def test_unresolvable_user_profile_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    if raw is None:
        monkeypatch.delenv(ab.USER_PROFILE_ENV, raising=False)
    else:
        monkeypatch.setenv(ab.USER_PROFILE_ENV, str(tmp_path / raw) if raw == "missing" else raw)
    with pytest.raises(SystemExit, match="user_profile"):
        ab.load_agy_config(profile(tmp_path))
    cfg = {"read_protected_paths": ["@user_profile/.ssh", "@user_profile/.gemini"]}
    with pytest.raises(SystemExit, match="user_profile"):
        ab.read_protected_paths(cfg, tmp_path, tmp_path)


def test_entry_containing_the_workspace_refused(tmp_path: Path, home: Path) -> None:
    ws = home / "proj" / "ws"
    ws.mkdir(parents=True)
    cfg = ab.load_agy_config(
        profile(tmp_path, read_protected_paths=["@user_profile/proj", "@user_profile/.gemini"])
    )
    with pytest.raises(SystemExit, match="contains"):
        ab.read_deny_rows(tmp_path / "root", ws, cfg)
    cfg = ab.load_agy_config(
        profile(
            tmp_path, read_protected_paths=["@user_profile/proj/ws/inner", "@user_profile/.gemini"]
        )
    )
    assert f"read_file({ws / 'inner'})" in ab.read_deny_rows(tmp_path / "root", ws, cfg)


# ---- command_acl_grant config -------------------------------------------------------------------------------


def test_acl_grant_override_and_null(tmp_path: Path, home: Path) -> None:
    cfg = ab.load_agy_config(profile(tmp_path, command_acl_grant={"capability_sid": OTHER_SID}))
    assert cfg["command_acl_grant"] == {"capability_sid": OTHER_SID}
    assert (
        ab.load_agy_config(profile(tmp_path, command_acl_grant=None))["command_acl_grant"] is None
    )


@pytest.mark.parametrize(
    "value",
    [
        {"capability_sid": "S-1-1-0"},
        {"capability_sid": "S-1-5-32-544"},
        {"capability_sid": "S-1-15-3"},
        {"capability_sid": "S-1-15-2-1"},
        {"capability_sid": ""},
        {"capability_sid": 5},
        {"capability_sid": HARMLESS_SID, "extra": 1},
        {},
        [],
        HARMLESS_SID,
    ],
)
def test_acl_grant_refusals(tmp_path: Path, home: Path, value: Any) -> None:
    with pytest.raises(SystemExit, match="command_acl_grant"):
        ab.load_agy_config(profile(tmp_path, command_acl_grant=value))


def test_acl_record_dir_override_and_refusals(tmp_path: Path, home: Path) -> None:
    cfg = ab.load_agy_config(profile(tmp_path, acl_record_dir="state/acl-wal"))
    assert cfg["acl_record_dir"] == "state/acl-wal"
    main = tmp_path / "m"
    assert ab.acl_record_path(main, cfg, main / ".tmp" / "worktrees" / "w") == (
        main / "state" / "acl-wal" / "w.acl.json"
    )
    for bad in ("", "/abs/acl", "../acl", ".tmp/worktrees/x", "a/./b", 7):
        with pytest.raises(SystemExit, match="acl_record_dir"):
            ab.load_agy_config(profile(tmp_path, acl_record_dir=bad))


def test_missing_keys_refused(tmp_path: Path, home: Path) -> None:
    for key in ("read_protected_paths", "command_acl_grant", "acl_record_dir"):
        data = copy.deepcopy(TRACKED)
        del data["agy"][key]
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(SystemExit, match="agy: exactly"):
            ab.load_agy_config(path)


# ---- grant / restore lifecycle ------------------------------------------------------------------------------


class FakeDacl:
    """TEST DOUBLE of `WinDacl`: one folder's DACL as a list of (type, flags, mask, sid) tuples."""

    def __init__(self, aces: list[tuple[str, int, int, str]], fail_grant: bool = False) -> None:
        self.aces = list(aces)
        self.fail_grant = fail_grant
        self.calls: list[str] = []

    def sddl(self, path: str) -> str:
        self.calls.append("sddl")
        return "D:" + "".join(f"({t};{f:#x};{m:#x};;;{s})" for t, f, m, s in self.aces)

    def _ace(self, sid: str) -> tuple[str, int, int, str]:
        return ("A", ab.GRANT_ACE_FLAGS, ab.GRANT_ACCESS_MASK, sid)

    def count(self, path: str, sid: str) -> int:
        return self.aces.count(self._ace(sid))

    def grant(self, path: str, sid: str) -> None:
        self.calls.append("grant")
        self.aces.insert(0, self._ace(sid))
        if self.fail_grant:  # the folder DACL was written, then propagation failed
            raise OSError(5, "SetNamedSecurityInfoW failed (Win32 error 5)")

    def remove(self, path: str, sid: str) -> bool:
        self.calls.append("remove")
        if self._ace(sid) not in self.aces:
            return False
        self.aces.remove(self._ace(sid))
        return True


AGY_TRAVERSE = ("A", 0x0, 0x100020, HARMLESS_SID)  # agy's own (S,X) ACE of the same SID


def managed(tmp_path: Path) -> tuple[Path, Path]:
    """A PM-managed linked worktree layout (`managed_worktree`): `<main>/.tmp/worktrees/w` and its gitdir pair."""
    main = (tmp_path / "main").resolve()
    gitdir = main / ".git" / "worktrees" / "w"
    gitdir.mkdir(parents=True)
    ws = main / ".tmp" / "worktrees" / "w"
    ws.mkdir(parents=True)
    (ws / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    (gitdir / "gitdir").write_text(str(ws / ".git"), encoding="utf-8")
    return main, ws


def turn(tmp_path: Path, ws: Path, prefixes: list[str] | None = None) -> dict[str, Any]:
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    return {
        "policy": {
            "tools": {"run_command": {"prefixes": ["cmd"] if prefixes is None else prefixes}}
        },
        "state": state,
        "folders": {str(ws): ab._identity(ws)},
    }


def worker(ws: Path) -> dict[str, Any]:
    return {"agy": {"workspace": str(ws)}}


CFG = {
    "command_acl_grant": {"capability_sid": HARMLESS_SID},
    "protected_names": [".secrets"],
    "acl_record_dir": ".tmp/pm-state/agy-acl",
}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeDacl:
    double = FakeDacl(
        [("D", 0x3, 0x1F01FF, "S-1-5-21-1"), AGY_TRAVERSE, ("A", 0x13, 0x1301BF, "S-1-5-11")]
    )
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    return double


def record(prepared: dict[str, Any]) -> dict[str, Any]:
    return json.loads((prepared["state"] / ab.ACL_RECORD).read_text(encoding="utf-8"))


def test_grant_then_restore_keeps_the_sids_own_ace(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    before = list(fake.aces)
    assert ab.grant_turn_acl(prepared, worker(ws), main, CFG) is None
    assert fake.count(str(ws), HARMLESS_SID) == 1 and record(prepared)["outcome"] == "granted"
    assert ab.restore_turn_acl(prepared) == []
    assert fake.aces == before and AGY_TRAVERSE in fake.aces
    assert record(prepared)["outcome"] == "restored" and "acl" not in prepared
    assert ab.restore_turn_acl(prepared) == []  # a second cleanup is a no-op


def test_partial_grant_is_still_restored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    double = FakeDacl([AGY_TRAVERSE], fail_grant=True)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    with pytest.raises(OSError):
        ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    assert ab.restore_turn_acl(prepared) == [] and double.aces == [AGY_TRAVERSE]


def test_changed_acl_fails_loudly(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    fake.aces.append(("A", 0x0, 0x1, "S-1-5-21-9"))  # another writer during the turn
    problems = ab.restore_turn_acl(prepared)
    assert any("differs" in p for p in problems) and record(prepared)["outcome"] == "differs"
    assert fake.count(str(ws), HARMLESS_SID) == 0  # the grant itself is still gone


def test_missing_grant_at_the_end_is_a_problem(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    fake.aces.remove(("A", ab.GRANT_ACE_FLAGS, ab.GRANT_ACCESS_MASK, HARMLESS_SID))
    assert any("not found" in p for p in ab.restore_turn_acl(prepared))


def wal(main: Path, ws: Path) -> Path:
    return ab.acl_record_path(main, CFG, ws)


def test_equal_ace_without_our_record_refuses_the_turn(tmp_path: Path, fake: FakeDacl) -> None:
    """Review 1 P2: an ACE equal to the grant with no host record is never accepted silently."""
    fake.aces.append(("A", ab.GRANT_ACE_FLAGS, ab.GRANT_ACCESS_MASK, HARMLESS_SID))
    before = list(fake.aces)
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    with pytest.raises(SystemExit, match="without a host record"):
        ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    assert fake.aces == before and "grant" not in fake.calls and "acl" not in prepared


def test_record_is_written_ahead_of_the_grant_and_removed_after(
    tmp_path: Path, fake: FakeDacl, monkeypatch: pytest.MonkeyPatch
) -> None:
    main, ws = managed(tmp_path)
    seen: list[bool] = []
    real = fake.grant
    monkeypatch.setattr(
        fake, "grant", lambda p, s: (seen.append(wal(main, ws).is_file()), real(p, s))
    )
    prepared = turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    data = json.loads(wal(main, ws).read_text(encoding="utf-8"))
    assert (
        seen == [True]
        and data["sid"] == HARMLESS_SID
        and data["before"] == record(prepared)["before"]
    )
    assert data["ace"] == {"type": 0, "flags": ab.GRANT_ACE_FLAGS, "mask": ab.GRANT_ACCESS_MASK}
    assert ab.restore_turn_acl(prepared) == [] and not wal(main, ws).exists()


def test_a_crashed_turn_is_recovered_by_the_next_turn(tmp_path: Path, fake: FakeDacl) -> None:
    """Review 1 P2: grant, no restore (host killed), then the next turn removes the leftover first."""
    main, ws = managed(tmp_path)
    before = list(fake.aces)
    ab.grant_turn_acl(turn(tmp_path, ws), worker(ws), main, CFG)  # never restored
    assert fake.count(str(ws), HARMLESS_SID) == 1 and wal(main, ws).is_file()
    (tmp_path / "t2").mkdir()
    second = turn(tmp_path / "t2", ws)
    ab.grant_turn_acl(second, worker(ws), main, CFG)
    assert fake.count(str(ws), HARMLESS_SID) == 1  # the leftover went, one fresh grant
    assert ab.restore_turn_acl(second) == [] and fake.aces == before and not wal(main, ws).exists()


def test_recovery_refuses_when_the_dacl_differs_from_the_record(
    tmp_path: Path, fake: FakeDacl
) -> None:
    main, ws = managed(tmp_path)
    ab.grant_turn_acl(turn(tmp_path, ws), worker(ws), main, CFG)  # never restored
    fake.aces.append(("A", 0x0, 0x1, "S-1-5-21-9"))  # a foreign change since
    with pytest.raises(SystemExit, match="differs from the recorded"):
        ab.recover_turn_acl(main, CFG, ws)
    assert wal(main, ws).is_file()  # kept for the PM
    assert ab.recover_turn_acl(main, CFG, main / ".tmp" / "worktrees" / "none") is None


def test_pm_recovery_of_a_deleted_worktree_drops_the_record(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    ab.grant_turn_acl(turn(tmp_path, ws), worker(ws), main, CFG)
    path = wal(main, ws)
    for p in sorted(ws.rglob("*"), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    ws.rmdir()
    note = ab.recover_turn_acl(main, CFG, ws)
    assert note is not None and "no longer exists" in note and not path.exists()


def test_restore_never_raises_and_always_pops(tmp_path: Path, fake: FakeDacl) -> None:
    """Review 1 P3: any exception of the DACL runner becomes a problem; the entry is popped."""
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, worker(ws), main, CFG)

    def boom(*_: Any) -> bool:
        raise RuntimeError("runner broke")

    fake.remove = boom  # type: ignore[method-assign]
    problems = ab.restore_turn_acl(prepared)
    assert any("runner broke" in p for p in problems) and "acl" not in prepared
    assert wal(main, ws).is_file()  # the next turn or the PM recovers


def test_replaced_workspace_is_never_touched(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    prepared["acl"]["identity"] = [0, 0]  # stands for a renamed and substituted workspace
    problems = ab.restore_turn_acl(prepared)
    assert any("grant left" in p for p in problems) and "remove" not in fake.calls


@pytest.mark.parametrize("case", ["disabled", "no_prefix"])
def test_no_grant_without_profile_and_command(tmp_path: Path, fake: FakeDacl, case: str) -> None:
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws, [] if case == "no_prefix" else None)
    cfg = {**CFG, "command_acl_grant": None} if case == "disabled" else CFG
    assert ab.grant_turn_acl(prepared, worker(ws), main, cfg) is None
    assert "acl" not in prepared and fake.calls == []


def test_refusals_change_nothing(tmp_path: Path, fake: FakeDacl) -> None:
    main, ws = managed(tmp_path)
    with pytest.raises(SystemExit, match="direct child"):
        ab.grant_turn_acl(turn(tmp_path, main), worker(main), main, CFG)
    loose = tmp_path / "loose"
    loose.mkdir()
    with pytest.raises(SystemExit, match="direct child"):
        ab.grant_turn_acl(turn(tmp_path, loose), worker(loose), main, CFG)
    fake_wt = main / ".tmp" / "worktrees" / "plain"  # a direct child but no linked worktree
    fake_wt.mkdir()
    with pytest.raises(SystemExit, match="managed worktree .git file"):
        ab.grant_turn_acl(turn(tmp_path, fake_wt), worker(fake_wt), main, CFG)
    stale = turn(tmp_path, ws)
    stale["folders"][str(ws)] = (0, 0)
    with pytest.raises(SystemExit, match="changed since"):
        ab.grant_turn_acl(stale, worker(ws), main, CFG)
    assert fake.calls == []


def test_non_windows_is_a_noop_that_says_so(
    tmp_path: Path, fake: FakeDacl, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ab, "windows_host", lambda: False)
    main, ws = managed(tmp_path)
    prepared = turn(tmp_path, ws)
    note = ab.grant_turn_acl(prepared, worker(ws), main, CFG)
    assert note is not None and "Windows only" in note
    assert record(prepared)["outcome"] == "not_applicable" and fake.calls == []
    assert ab.restore_turn_acl(prepared) == []


def test_finish_turn_restores_first_even_on_its_early_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        ab, "restore_turn_acl", lambda p: seen.append("restore") or ["acl sentinel"]
    )
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    prepared = {
        "hooks_path": tmp_path / "h.json",
        "folders": {str(tmp_path): (0, 0)},
        "policy_file": policy,
    }
    problems = ab.finish_turn(prepared)
    assert seen == ["restore"] and problems[0] == "acl sentinel"


def test_cli_worker_grants_inside_the_cleanup_try() -> None:
    """Source check: the grant sits after the launch `try:` and before `launch_turn`, whose `finally` runs
    `finish_turn` (the restore)."""
    text = (AW_DIR / "cli_worker.py").read_text(encoding="utf-8")
    body = text[text.index("def _agy_turn(") :]
    body = body[: body.index("\ndef ")]
    grant = body.index("backend.grant_turn_acl(prepared, worker, ROOT, cfg)")
    opened = body.rindex("    try:\n", 0, grant)
    assert body.index("rc = launch_turn(") > grant
    # review 1 P3: after the slot wait (up to 30 minutes), right before the command is built
    assert (
        body.index("slot = take_command_slot(") < grant < body.index("cmd = backend.build_command(")
    )
    assert body.index("holder.start()") < grant
    assert body.index("finally:", grant) < body.index("cleanup = backend.finish_turn(prepared)")
    assert "holder: CommandSlotHolder | None = None" in body[:opened]


@pytest.mark.parametrize("fail", [False, True])
def test_a_command_turn_grants_and_restores_on_every_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    """Integration through `cli_worker._agy_turn` (fake agy, real guard; FakeDacl double): the grant is in place
    while agy runs and gone after the drain, also when the launch raises."""
    b1 = _load("t_deny_build", HERE / "test_agy_build.py")
    cw, b_ab = b1.cw, b1.ab
    double = FakeDacl([AGY_TRAVERSE])
    monkeypatch.setattr(b_ab, "dacl_api", lambda: double)
    monkeypatch.setattr(b_ab, "windows_host", lambda: True)
    grant = {"command_acl_grant": {"capability_sid": HARMLESS_SID}}
    b = b1.Build(
        tmp_path, monkeypatch, agy=grant, dev_command=b1.GRANT
    )  # with the `.secrets` canary
    seen: list[int] = []
    real = cw.launch_turn

    def spy(*a: Any, **k: Any) -> int:
        seen.append(double.count("", HARMLESS_SID))
        if fail:
            raise KeyboardInterrupt
        return int(real(*a, **k))

    monkeypatch.setattr(cw, "launch_turn", spy)
    if fail:
        with pytest.raises(KeyboardInterrupt):
            b.turn()
    else:
        assert b.turn() == 0, b.problems()
    assert seen == [1] and double.aces == [AGY_TRAVERSE]
    assert double.calls.count("grant") == 1 and double.calls.count("remove") == 1


# ---- real Windows DACL (scratch folder only) ----------------------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL calls (the step is a no-op elsewhere)")
@pytest.mark.parametrize("crash", [False, True])
def test_real_dacl_grant_and_restore_on_scratch(tmp_path: Path, crash: bool) -> None:
    """Real Win32 DACL on an owned scratch worktree layout; `crash`: the first turn's host dies after the grant
    (no restore) and the next turn recovers to the recorded before DACL, then grants and restores again."""
    main, folder = managed(tmp_path)
    (folder / "sub").mkdir()
    # agy's own traverse ACE of the SID, as measured on agy workspaces: it must survive the restore
    done = subprocess.run(
        ["icacls", str(folder), "/grant", f"*{HARMLESS_SID}:(S,X)"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout + done.stderr
    api = ab.WinDacl()
    before, child_before = api.sddl(str(folder)), api.sddl(str(folder / "sub"))
    prepared = turn(tmp_path, folder)
    ab.grant_turn_acl(prepared, worker(folder), main, CFG)
    shown = subprocess.run(["icacls", str(folder)], capture_output=True, text=True).stdout
    assert f"{HARMLESS_SID}:(OI)(CI)(M)" in shown and f"{HARMLESS_SID}:(S,X)" in shown
    assert api.sddl(str(folder / "sub")) != child_before  # inherited by the children while granted
    if crash:
        (tmp_path / "t2").mkdir()
        prepared = turn(tmp_path / "t2", folder)  # the first `prepared` dies with its host
        ab.grant_turn_acl(prepared, worker(folder), main, CFG)
        assert api.count(str(folder), HARMLESS_SID) == 1
        assert json.loads(wal(main, folder).read_text(encoding="utf-8"))["before"] == before
    assert ab.restore_turn_acl(prepared) == []
    assert api.sddl(str(folder)) == before and api.sddl(str(folder / "sub")) == child_before
    assert f"{HARMLESS_SID})" in before and api.count(str(folder), HARMLESS_SID) == 0
    assert record(prepared)["outcome"] == "restored" and not wal(main, folder).exists()


# ---- review 2: one validator for every DACL path; `acl-recover` through cli_worker.main() ------------------

AWM = _load("t_deny_aw", HERE / "test_cli_worker_agy.py")
CW, SAB = AWM.cw, AWM.ab  # the backend module cli_worker itself loads
GRANT_ACE = ("A", ab.GRANT_ACE_FLAGS, ab.GRANT_ACCESS_MASK, HARMLESS_SID)


def leftover(main: Path, ws: Path, double: FakeDacl, **over: Any) -> Path:
    """A write-ahead record as `grant_turn_acl` writes it, the grant still in place (host killed)."""
    path = SAB.acl_record_path(main, CFG, ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "workspace": str(ws),
        "identity": list(SAB._identity(ws) or ()),
        "sid": HARMLESS_SID,
        "ace": dict(SAB.ACE_FORM),
        "before": double.sddl(str(ws)),
        "record": str(path),
        **over,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    double.aces.append(GRANT_ACE)
    return path


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    double = FakeDacl([AGY_TRAVERSE])
    monkeypatch.setattr(SAB, "dacl_api", lambda: double)
    monkeypatch.setattr(SAB, "windows_host", lambda: True)
    main, ws = managed(tmp_path)
    monkeypatch.setattr(CW, "ROOT", main)

    def run(target: Path) -> int:
        monkeypatch.setattr(
            "sys.argv", ["cli_worker.py", "acl-recover", "--workspace", str(target)]
        )
        return int(CW.main())

    run.double, run.main, run.ws = double, main, ws  # type: ignore[attr-defined]
    return run


def test_acl_recover_cli_removes_a_leftover_grant(
    cli: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    path = leftover(cli.main, cli.ws, cli.double)
    assert cli(cli.ws) == 0 and "leftover grant removed" in capsys.readouterr().out
    assert cli.double.aces == [AGY_TRAVERSE] and not path.exists()
    assert cli(cli.ws) == 0 and "nothing to recover" in capsys.readouterr().out


@pytest.mark.parametrize(
    "over, match",
    [
        ({"workspace": "D:/elsewhere/w"}, "names"),
        ({"sid": "S-1-1-0"}, "non-capability SID"),
        ({"sid": "S-1-5-32-544"}, "non-capability SID"),
        ({"identity": "x"}, "malformed"),
        ({"identity": [1, "2"]}, "malformed"),
        ({"ace": {"type": 0, "flags": 3, "mask": 1}}, "malformed"),
        ({"before": 5}, "malformed"),
        ({"extra": 1}, "malformed"),
        ({"identity": [0, 0]}, "replaced"),
    ],
)
def test_acl_recover_cli_refuses_a_bad_record(cli: Any, over: dict[str, Any], match: str) -> None:
    path = leftover(cli.main, cli.ws, cli.double, **over)
    with pytest.raises(SystemExit, match=match):
        cli(cli.ws)
    assert "remove" not in cli.double.calls and path.exists()  # no DACL call, record kept


def test_acl_recover_cli_refuses_links_scope_and_hosts(
    cli: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = leftover(cli.main, cli.ws, cli.double)
    link = cli.ws.parent / "linked"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(cli.ws), str(link))
    else:
        link.symlink_to(cli.ws, target_is_directory=True)
    linked_record = SAB.acl_record_path(cli.main, CFG, link)
    linked_record.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(SystemExit, match="linked path"):
        cli(link)  # never followed to the real worktree
    with pytest.raises(SystemExit, match="direct child"):
        cli(cli.main)  # the main checkout
    with pytest.raises(SystemExit, match="direct child"):
        cli(tmp_path / "loose")
    hard = tmp_path / "hard.json"
    os.link(path, hard)
    with pytest.raises(SystemExit, match="plain single-link"):
        cli(cli.ws)
    hard.unlink()
    monkeypatch.setattr(SAB, "windows_host", lambda: False)
    with pytest.raises(SystemExit, match="Windows only"):
        cli(cli.ws)
    assert "remove" not in cli.double.calls and path.exists()
    os.rmdir(link) if os.name == "nt" else link.unlink()  # the link only, never its target


def test_a_disabled_grant_still_recovers_a_leftover(tmp_path: Path, fake: FakeDacl) -> None:
    """Review 2 P3: `command_acl_grant` switched to null (or a role without commands) after a crash."""
    main, ws = managed(tmp_path)
    before = list(fake.aces)
    ab.grant_turn_acl(turn(tmp_path, ws), worker(ws), main, CFG)  # never restored
    (tmp_path / "t2").mkdir()
    ab.grant_turn_acl(
        turn(tmp_path / "t2", ws, []), worker(ws), main, {**CFG, "command_acl_grant": None}
    )
    assert fake.aces == before and not wal(main, ws).exists()


def test_preflight_refuses_a_workspace_holding_the_acl_record_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["acl_record_dir"] = "acl-wal"

    w = AWM.World(tmp_path, monkeypatch, mutate=mutate, ws_parts=("acl-wal",))
    with pytest.raises(SystemExit, match="PM-owned path"):
        SAB.preflight(w.entry, w.root, tmp_path / "job")


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL calls (the step is a no-op elsewhere)")
def test_real_acl_recover_cli_after_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real Win32 DACL: a grant is left (host killed), `cli_worker acl-recover` restores the recorded before DACL."""
    main, ws = managed(tmp_path)
    monkeypatch.setattr(CW, "ROOT", main)
    api = SAB.WinDacl()
    before = api.sddl(str(ws))
    SAB.grant_turn_acl(turn(tmp_path, ws), worker(ws), main, CFG)  # never restored
    assert api.count(str(ws), HARMLESS_SID) == 1
    monkeypatch.setattr("sys.argv", ["cli_worker.py", "acl-recover", "--workspace", str(ws)])
    assert CW.main() == 0
    assert (
        SAB.dacl_equal(before, api.sddl(str(ws)))
        and not SAB.acl_record_path(main, CFG, ws).exists()
    )
    assert "(A;OICI;0x1301bf;;;" not in api.sddl(str(ws))


def test_dacl_equal_ignores_only_the_auto_inherited_flag() -> None:
    aces = "(A;OICIID;FA;;;SY)(A;;0x100020;;;S-1-15-3-1)"
    assert ab.dacl_equal("D:" + aces, "D:AI" + aces) and ab.dacl_equal("D:PAI" + aces, "D:P" + aces)
    assert not ab.dacl_equal("D:" + aces, "D:P" + aces)  # protection is compared
    assert not ab.dacl_equal("D:AI" + aces, "D:AI" + aces + "(A;OICI;0x1301bf;;;S-1-15-3-1)")
    assert not ab.dacl_equal("D:AI" + aces, "D:AI" + aces[::-1])
