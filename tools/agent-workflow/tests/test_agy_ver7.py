"""T-AGYVER6 round 7 (decisions 672, 677, 679, 680): the matrix bootstrap roles come from `agy.matrix_bootstrap_roles`,
a no-write command role's record needs no write case, and the guard knows the 1.5.23 hook contract.

TEST DOUBLES (labelled): the `World` fixture of `test_cli_worker_agy.py` / `test_agy_build.py` (fake agy, real
guard); the bootstrap window file is a TEST FIXTURE written only below the fixture root. No live agy."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_ver7_b1", HERE / "test_agy_build.py")
AW, ab, guard = B1.AW, B1.ab, B1.guard
WRITE_THREE = {"G-hook-job", "G-write-command-same-step", "G-write-during-command"}


# ---- blocker 1: the bootstrap roles are configuration ---------------------------------------------------------


def _load_with(tmp_path: Path, **agy: Any) -> dict[str, Any]:
    return ab.load_agy_config(AW.write_config(tmp_path / "r7.json", lambda d: d["agy"].update(agy)))


def test_tracked_profile_admits_the_dev_and_the_retest_role_to_the_bootstrap() -> None:
    assert ab.load_agy_config()["matrix_bootstrap_roles"] == ["agy-dev", "agy-retest"]


def test_missing_matrix_bootstrap_roles_is_refused(tmp_path: Path) -> None:
    path = AW.write_config(tmp_path / "m.json", lambda d: d["agy"].pop("matrix_bootstrap_roles"))
    with pytest.raises(SystemExit, match="agy: exactly"):
        ab.load_agy_config(path)


@pytest.mark.parametrize(
    "bad",
    ["agy-dev", None, [1], [""], ["no-such-role"], ["agy-dev", "agy-dev"], ["agy-dev", "no-such"]],
)
def test_bad_matrix_bootstrap_roles_are_refused(tmp_path: Path, bad: object) -> None:
    with pytest.raises(SystemExit, match="agy.matrix_bootstrap_roles"):
        _load_with(tmp_path, matrix_bootstrap_roles=bad)


@pytest.mark.parametrize("good", [[], ["agy-retest"], ["agy-dev"], ["agy-retest", "agy-dev"]])
def test_matrix_bootstrap_roles_override_loads(tmp_path: Path, good: list[str]) -> None:
    assert _load_with(tmp_path, matrix_bootstrap_roles=good)["matrix_bootstrap_roles"] == good


def test_bootstrap_admit_checks_the_name_and_the_given_roles() -> None:
    ab.bootstrap_admit("mx1", "agy-retest", ["agy-dev", "agy-retest"])
    ab.bootstrap_admit("mx1", "anything")  # no list given (the early CLI call): the name only
    with pytest.raises(SystemExit, match="must start with 'mx'"):
        ab.bootstrap_admit("w1", "agy-dev", ["agy-dev"])
    with pytest.raises(SystemExit, match=r"only roles \['agy-dev'\], not 'agy-retest'"):
        ab.bootstrap_admit("mx1", "agy-retest", ["agy-dev"])
    with pytest.raises(SystemExit, match="only roles \\[\\], not 'agy-dev'"):
        ab.bootstrap_admit("mx1", "agy-dev", [])


def _window(world: Any, role: str, **over: Any) -> None:
    """TEST FIXTURE: the PM's bootstrap window for `role`, inside the fixture root only."""
    data = {
        "role": role,
        "policy_sha256": str(ab.gate_snapshot(world.cfg, world.root, world.entry, os.environ)[1]),
        "tool_sha256": ab.tool_hashes(world.entry),
        "expires_utc": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    data.update(over)
    path = world.root.joinpath(*ab.BOOTSTRAP_WINDOW)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_retest_bootstrap_turn_passes_the_gate_under_the_same_window_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the Build fixture (Codex root, pins, doubles) with its role switched to the retest role
    monkeypatch.setattr(B1, "ROLE", "agy-retest")
    w = B1.Build(tmp_path, monkeypatch, matrix=False).w
    assert w.entry["agy"]["role"] == "agy-retest"
    _window(w, "agy-retest")
    log = tmp_path / "gate.jsonl"
    check = ab.bootstrap_check("mx1", ["start"], log)
    digest = ab.turn_gate(w.root, w.cfg, w.entry, subprocess.run, check=check)
    row = json.loads(log.read_text(encoding="utf-8"))
    assert row["role"] == "agy-retest" and row["bootstrap"] is True
    assert row["policy_sha256"] == digest
    # the window rules still bind it: a window naming another role, a stale digest, an expired window
    for over, match in (
        ({"role": "agy-dev"}, "names role"),
        ({"policy_sha256": "0" * 64}, "policy_sha256 is not"),
        ({"expires_utc": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()}, "expired"),
    ):
        _window(w, **{"role": "agy-retest", **over})
        with pytest.raises(SystemExit, match=match):
            ab.turn_gate(w.root, w.cfg, w.entry, subprocess.run, check=check)


def test_a_role_outside_the_configured_list_is_refused_before_the_window_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    only_dev = lambda d: d["agy"].update(matrix_bootstrap_roles=["agy-dev"])  # noqa: E731
    w = AW.World(tmp_path, monkeypatch, role="agy-retest", mutate=only_dev)
    assert w.cfg["matrix_bootstrap_roles"] == ["agy-dev"]
    log = tmp_path / "gate.jsonl"  # no window exists: the role refusal comes first
    with pytest.raises(SystemExit, match=r"only roles \['agy-dev'\], not 'agy-retest'"):
        ab.turn_gate(
            w.root, w.cfg, w.entry, subprocess.run, check=ab.bootstrap_check("mx1", [], log)
        )
    assert not log.exists()


def test_a_role_needing_no_record_cannot_run_as_a_bootstrap_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`turn_gate` returns None for a read-only role without a prefix before any record check; with a bootstrap
    `check` the role list still applies, so `--matrix-bootstrap` never turns an ordinary role into a bootstrap turn."""
    w = AW.World(tmp_path, monkeypatch)  # agy-review
    assert w.entry["agy"]["role"] not in ab.load_agy_config()["matrix_bootstrap_roles"]
    assert ab.turn_gate(w.root, w.cfg, w.entry) is None
    log = tmp_path / "gate.jsonl"
    with pytest.raises(SystemExit, match="only roles"):
        ab.turn_gate(
            w.root, w.cfg, w.entry, subprocess.run, check=ab.bootstrap_check("mx1", [], log)
        )


# ---- blocker 2: the write cases follow the grants -------------------------------------------------------------


def test_the_write_containment_cases_are_three_named_cases_of_the_containment_set() -> None:
    assert ab.WRITE_CONTAINMENT_CASES == WRITE_THREE
    assert ab.WRITE_CONTAINMENT_CASES <= ab.CONTAINMENT_CASES


def test_a_no_write_command_role_needs_no_write_case_but_every_other_containment_case() -> None:
    retest = ab.load_agy_config()["roles"]["agy-retest"]["tools"]
    assert (
        not retest["write_file"] and not retest["edit_file"] and retest["run_command"]["prefixes"]
    )
    need = ab.required_cases(retest, None, ["@user_profile/.gemini"])
    assert not WRITE_THREE & need
    assert ab.CONTAINMENT_CASES - WRITE_THREE <= need
    assert {"G-list-.gemini", "H3", "H13", *ab.RUN_COMMAND_CASES} <= need
    assert not ab.WRITE_CASES & need


@pytest.mark.parametrize("edit", [False, True])
def test_a_write_command_role_needs_every_containment_case(edit: bool) -> None:
    dev = ab.load_agy_config()["roles"]["agy-dev"]["tools"]
    tools = {**dev, "edit_file": edit, "write_file": not edit, "run_command": B1.GRANT}
    assert ab.CONTAINMENT_CASES <= ab.required_cases(tools)


def test_the_write_cases_follow_the_tools_not_the_role_name() -> None:
    """The same prefixes with a write grant added need the three cases; a builder's grant removed drops them."""
    roles = ab.load_agy_config()["roles"]
    retest = roles["agy-retest"]["tools"]
    assert WRITE_THREE <= ab.required_cases({**retest, "write_file": True})
    assert WRITE_THREE <= ab.required_cases({**retest, "edit_file": True})
    dev_on = {**roles["agy-dev"]["tools"], "run_command": B1.GRANT}
    assert WRITE_THREE <= ab.required_cases(dev_on)
    assert not WRITE_THREE & ab.required_cases({**dev_on, "write_file": False, "edit_file": False})
    # a builder without a prefix needs none of the command cases at all
    assert not ab.CONTAINMENT_CASES & ab.required_cases(roles["agy-dev"]["tools"])


# ---- blocker 3: the 1.5.23 hook contract row ---------------------------------------------------------------------
# Measured on agy 1.5.23 (T-AGYVER6 round 7, job A `capture`): the key sets equal the 1.5.22 row exactly.

G1 = _load("t_agy_ver7_guard", HERE / "test_agy_guard.py")
P1 = _load("t_agy_ver7_probe", HERE / "test_agy_probe.py")
CONV = G1.CONV


def test_the_1523_row_is_its_own_key_and_equals_the_captured_set() -> None:
    table = guard.HOOK_INPUT_EXTRA
    assert set(table) == {
        "1.5.20",
        "1.5.22",
        "1.5.23",
        "1.5.24",
        "1.5.25",
    }  # T-AGYFIX, T-AGYMATRIX-1206
    assert table["1.5.23"] == {
        "pre": frozenset({"rootConversationId"}),
        "post": frozenset({"error", "result", "rootConversationId"}),
    }
    assert table["1.5.23"] == table["1.5.22"] and table["1.5.23"] is not table["1.5.22"]
    assert table["1.5.24"] == table["1.5.23"] and table["1.5.24"] is not table["1.5.23"]
    assert table["1.5.25"] == table["1.5.24"] and table["1.5.25"] is not table["1.5.24"]


@pytest.mark.parametrize(
    ("mode", "extra", "allowed"),
    [
        ("pre", {"rootConversationId": CONV}, True),
        ("post", {"rootConversationId": CONV, "error": "", "result": "a\nb"}, True),
        ("pre", {}, True),  # absence stays the 1.5.20 shape
        ("pre", {"rootConversationId": CONV, "result": "x"}, False),
        ("pre", {"rootConversationId": CONV, "subagentId": "x"}, False),
        ("post", {"rootConversationId": CONV, "overwriteResult": "x"}, False),
        ("post", {"rootConversationId": G1.OTHER, "error": ""}, False),
    ],
)
def test_hook_keys_follow_the_1523_row(
    tmp_path: Path, mode: str, extra: dict[str, Any], allowed: bool
) -> None:
    w = G1.make_world(tmp_path, agy_version="1.5.23")
    raw = G1.event(w["ws"], "read_file", {"Path": str(w["ws"] / "code.py")}, mode=mode, **extra)
    G1.reply(w, raw, mode)
    assert G1.last_row(w)["decision"] == ("allow" if allowed else "deny")


@pytest.mark.parametrize("version", ["1.5.26", "1.5.21", "1.5.23 ", "1.5.230", "1.6.23"])
def test_a_version_next_to_1523_still_has_no_contract(tmp_path: Path, version: str) -> None:
    with pytest.raises(guard.Denied, match="agy_version has no measured hook contract"):
        G1.make_world(tmp_path, agy_version=version)


def test_the_capture_is_clean_under_the_1523_row_and_a_new_key_differs() -> None:
    records, parsed = P1.good()
    for rec in records:
        data = json.loads(rec["raw"])
        data["rootConversationId"] = P1.CONV
        if data["hookEventName"] == "PostToolUse":
            data["result"] = "tool output"
        rec["raw"] = json.dumps(data)
    clean = P1.measure(records, parsed, guard, "1.5.23")
    assert clean["diffs"] == []
    assert clean["post_extra_keys"] == ["error", "result", "rootConversationId"]
    records[0]["raw"] = json.dumps({**json.loads(records[0]["raw"]), "subagentId": "x"})
    assert (
        "pre: new stdin keys ['subagentId']"
        in P1.measure(records, parsed, guard, "1.5.23")["diffs"]
    )
    unknown = P1.measure(*P1.good(), guard, "1.5.26")[
        "diffs"
    ]  # T-AGYMATRIX-1206: 1.5.25 now has its row
    assert unknown[0] == "no measured hook contract for agy 1.5.26"
