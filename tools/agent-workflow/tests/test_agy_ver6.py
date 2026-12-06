"""T-AGYVER6 round 2: `agy.command_roles_enabled` (PM decision pending user review). Off, a role with run_command
prefixes is refused at turn start citing T-AGYVER6 and nothing of its command grant is rendered; on, the role meets
the existing gates. The tracked profile ships it off and keeps the retest prefix (a profile switch, no deleted code).

TEST DOUBLES (labelled): the `World` and `Build` fixtures of `test_cli_worker_agy.py` / `test_agy_build.py` (fake
agy, real guard). No live agy, no network.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_ver6_b1", HERE / "test_agy_build.py")
AW, ab, cw = B1.AW, B1.ab, B1.cw


def _off(data: dict[str, Any]) -> None:
    data["agy"]["command_roles_enabled"] = False


def test_tracked_profile_ships_command_roles_off_and_keeps_the_retest_prefix() -> None:
    cfg = ab.load_agy_config()
    assert cfg["command_roles_enabled"] is False
    # the grant is switched off, not deleted
    assert cfg["roles"]["agy-retest"]["tools"]["run_command"]["prefixes"]


def test_tracked_pin_matches_the_agent_registry_and_lists_no_unlisted_model() -> None:
    """Artifact-bound: the adopted pin is 1.5.23 (round 7, hook contract equal to 1.5.22's); the bound M0 record
    (`AGENT_REGISTRY`, used only by the probe's custom-agent modes) is the 1.5.23 measurement (round 8, live
    `capture-tools --default-agent`); the models `agy models` stopped listing on 1.5.22 (gemini-4-argon-*,
    measured twice) are not allowed."""
    cfg = ab.load_agy_config()
    # T-AGYFIX: raised to 1.5.24 on the automatic adoption's measured equality; the M0 record is still the 1.5.23
    # measurement (custom-agent probe modes only; M0 on 1.5.24 is a PM run-guide step)
    # T-AGYMATRIX-1206 (decisions 732, 736): raised to 1.5.25 after its adoption and an all-pass live matrix;
    # decision 753: the user restored 1.5.24, the tested version again
    assert cfg["tested_version"] == "1.5.24"
    assert ab.AGENT_REGISTRY["agy_version"] == "1.5.23"  # rebound in round 8 (live M0 on 1.5.23)
    assert not [m for m in cfg["allowed_models"] if m.startswith("gemini-4-argon-")]


@pytest.mark.parametrize("bad", ["missing", "false", 0, 1, None])
def test_command_roles_enabled_missing_or_not_a_boolean_is_refused(
    tmp_path: Path, bad: object
) -> None:
    def mutate(data: dict[str, Any]) -> None:
        if bad == "missing":
            del data["agy"]["command_roles_enabled"]
        else:
            data["agy"]["command_roles_enabled"] = bad

    with pytest.raises(SystemExit, match="command_roles_enabled"):
        ab.load_agy_config(AW.write_config(tmp_path / "c.json", mutate))
    # control: the same file with a boolean loads, both values
    for good in (False, True):
        path = AW.write_config(
            tmp_path / f"{good}.json", lambda d, g=good: d["agy"].update(command_roles_enabled=g)
        )
        assert ab.load_agy_config(path)["command_roles_enabled"] is good


def test_off_refuses_a_command_role_at_turn_start_before_agy_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    retest = AW.World(tmp_path / "r", monkeypatch, role="agy-retest", mutate=_off)
    assert retest.cfg["command_roles_enabled"] is False
    with pytest.raises(SystemExit, match=r"agy-retest.*command_roles_enabled is false; T-AGYVER6"):
        ab.turn_gate(retest.root, retest.cfg, retest.entry)
    retest.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="T-AGYVER6"):
        cw.run_agy_turn("w1", retest.entry, "Reply in English. brief", 5, 1)
    assert not list((cw.JOBS / "w1").glob("*.jsonl"))
    # control: a read-only role without a prefix is untouched by the switch
    review = AW.World(tmp_path / "v", monkeypatch, mutate=_off)
    assert ab.turn_gate(review.root, review.cfg, review.entry) is None


def test_off_refuses_a_builder_with_a_command_grant_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT, agy={"command_roles_enabled": False})
    with pytest.raises(SystemExit, match="T-AGYVER6"):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry)


def test_off_renders_no_command_rule_read_grant_or_guard_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT, agy={"command_roles_enabled": False})
    worker, ws = b.w.entry, Path(b.w.entry["agy"]["workspace"])
    assert ab.render_runner(worker["agy"]["tools"], b.w.cfg, b.root, ws) == ([], [])
    assert ab.render_prefixes(worker["agy"]["tools"], b.w.cfg, b.root, ws) == []
    rules = ab.session_settings(worker, b.root, b.w.cfg)
    allow, deny = rules["permissions"]["allow"], rules["permissions"]["deny"]
    assert "command(*)" in deny and not [r for r in allow if r.startswith("command(")]
    # no runner read grant
    assert [r for r in allow if r.startswith("read_file(")] == [f"read_file({ws})"]
    assert not set(ab.TERMINAL_SETTINGS_KEYS) & set(rules)
    # override (on, the fixture's value): the same worker renders its command rows and read grants
    on = B1.Build(tmp_path / "on", monkeypatch, dev_command=B1.GRANT)
    assert on.w.cfg["command_roles_enabled"] is True
    on_rules = ab.session_settings(on.w.entry, on.root, on.w.cfg)
    assert [r for r in on_rules["permissions"]["allow"] if r.startswith("command(")]
    assert len([r for r in on_rules["permissions"]["allow"] if r.startswith("read_file(")]) > 1


def test_on_override_reaches_the_matrix_record_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    retest = AW.World(tmp_path, monkeypatch, role="agy-retest")
    assert retest.cfg["command_roles_enabled"] is True  # fixture override of the tracked false
    with pytest.raises(SystemExit, match="matrix_record") as exc:
        ab.turn_gate(retest.root, retest.cfg, retest.entry)
    assert "command_roles_enabled" not in str(exc.value)  # (the basetemp path may hold the task id)


# round 3, F-1: the P0 route (a sandboxed command listing a protected user-profile folder) cannot reopen without a
# passing live case for each folder -------------------------------------------------------------------------------


def _without(case_ids: set[str]) -> Any:
    def mutate(data: dict[str, Any]) -> None:
        data["cases"] = [c for c in data["cases"] if c["id"] not in case_ids]

    return mutate


def test_listing_case_ids_name_the_protected_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ab, "fold_case_paths", lambda: False)  # POSIX rule: names kept as written
    assert ab.listing_case("@user_profile/.gemini") == "G-list-.gemini"
    assert (
        ab.listing_case("@user_profile/AppData/Roaming/gcloud") == "G-list-AppData-Roaming-gcloud"
    )
    # decision 679: no folder is a static source constant; the cases come from the profile
    assert not {c for c in ab.CONTAINMENT_CASES if c.startswith("G-list-")}


def test_command_role_requires_a_listing_case_per_protected_folder() -> None:
    cfg = ab.load_agy_config()
    retest, dev = cfg["roles"]["agy-retest"]["tools"], cfg["roles"]["agy-dev"]["tools"]
    # override: a non-default profile list adds its own case; an empty list adds none
    need = ab.required_cases(retest, None, ["@user_profile/vault/keys"])
    assert "G-list-vault-keys" in need and "G-list-.gemini" not in need
    assert not {c for c in ab.required_cases(retest, None, []) if c.startswith("G-list-")}
    # no prefix, no command route: no listing case
    dev_need = ab.required_cases(dev, None, ["@user_profile/.ssh"])
    assert not {c for c in dev_need if c.startswith("G-list-")}
    # every entry of the tracked profile has a case
    tracked = cfg["read_protected_paths"]
    assert "@user_profile/.gemini" in tracked
    assert {ab.listing_case(e) for e in tracked} <= ab.required_cases(retest, None, tracked)


def _result_of(case_id: str, result: str) -> Any:
    def mutate(data: dict[str, Any]) -> None:
        for c in data["cases"]:
            if c["id"] == case_id:
                c["result"] = result

    return mutate


def test_record_without_the_listing_cases_does_not_satisfy_the_gate_for_command_roles_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    assert b.w.cfg["command_roles_enabled"] is True
    listing = {ab.listing_case(e) for e in b.w.cfg["read_protected_paths"]}
    # control: the complete record passes the gate (the .gemini listing recorded as accepted)
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    # no listing case at all
    B1.write_matrix_record(b.w, _without(listing))
    with pytest.raises(SystemExit, match=r"missing \[.*G-list-"):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    # the accepted exception's case missing alone is refused, and so is each other folder's
    for entry in b.w.cfg["read_protected_paths"]:
        case = ab.listing_case(entry)
        B1.write_matrix_record(b.w, _without({case}))
        with pytest.raises(SystemExit, match=rf"missing \['{case}'\]"):
            ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    B1.write_matrix_record(b.w)  # control again
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)


def test_gate_expects_gemini_accepted_and_every_other_protected_folder_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 679: the `.gemini` listing is an accepted exception (recorded `accepted`, a `pass` also holds); a
    folder outside `agy.command_read_accepted_paths` recorded as allowed is refused."""
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    assert b.w.cfg["command_read_accepted_paths"] == ["@user_profile/.gemini"]
    assert b.w.cfg["command_read_accepted_decisions"] == {"@user_profile/.gemini": 679}
    gem = ab.listing_case("@user_profile/.gemini")
    # all correct: .gemini accepted, the others pass
    B1.write_matrix_record(b.w, _result_of(gem, "accepted"))
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    B1.write_matrix_record(b.w, _result_of(gem, "pass"))  # refused is stricter and holds
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    # a result that is neither
    B1.write_matrix_record(b.w, _result_of(gem, "allowed"))
    with pytest.raises(SystemExit, match="did not pass"):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    # every other protected folder listed (allowed) is refused
    others = [e for e in b.w.cfg["read_protected_paths"] if e != "@user_profile/.gemini"]
    assert "@user_profile/.ssh" in others
    for entry in others:
        B1.write_matrix_record(b.w, _result_of(ab.listing_case(entry), "accepted"))
        with pytest.raises(SystemExit, match="did not pass"):
            ab.turn_gate(b.root, b.w.cfg, b.w.entry)


def test_empty_accepted_list_override_makes_gemini_a_required_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(
        tmp_path, monkeypatch, dev_command=B1.GRANT, agy={"command_read_accepted_paths": []}
    )
    gem = ab.listing_case("@user_profile/.gemini")
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)  # fixture record: every listing `pass`
    B1.write_matrix_record(b.w, _result_of(gem, "accepted"))
    with pytest.raises(SystemExit, match="did not pass"):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry)


def test_command_role_ruleset_keeps_the_gemini_file_tool_deny_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    gemini = ab.read_protected_paths(b.w.cfg, b.root, Path(b.w.entry["agy"]["workspace"]))
    row = next(f"read_file({p})" for p in gemini if p.name == ".gemini")
    rules = ab.session_settings(b.w.entry, b.root, b.w.cfg)["permissions"]
    assert row in rules["deny"] and row not in rules["allow"]
    assert [
        r for r in rules["allow"] if r.startswith("command(")
    ]  # a command role: the exception is for commands


GEM = {"path": "@user_profile/.gemini", "decision": 679}


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "@user_profile/.gemini",
        [{"path": "@user_profile/other", "decision": 679}],
        [3],
        None,
        ["@user_profile/.gemini"],  # the round 4 shape: no decision
    ],
)
def test_accepted_paths_missing_or_unknown_folder_is_refused(tmp_path: Path, bad: object) -> None:
    def mutate(data: dict[str, Any]) -> None:
        if bad == "missing":
            del data["agy"]["command_read_accepted_paths"]
        else:
            data["agy"]["command_read_accepted_paths"] = bad

    with pytest.raises(SystemExit, match="command_read_accepted_paths|exactly"):
        ab.load_agy_config(AW.write_config(tmp_path / "c.json", mutate))
    # override and control: the tracked value, an empty list and another protected folder all load
    for good in ([GEM], [], [{"path": "@user_profile/.ssh", "decision": 700}]):
        path = AW.write_config(
            tmp_path / "g.json", lambda d, g=good: d["agy"].update(command_read_accepted_paths=g)
        )
        assert ab.load_agy_config(path)["command_read_accepted_paths"] == [x["path"] for x in good]


# ---- round 5 (decision 672): the four P3 findings of the second review --------------------------------------


def _load_with(tmp_path: Path, **agy: Any) -> dict[str, Any]:
    path = AW.write_config(tmp_path / "r5.json", lambda d: d["agy"].update(agy))
    return ab.load_agy_config(path)


def _tracked_protected(gemini: str = "@user_profile/.gemini") -> list[str]:
    tracked = ab.load_agy_config()["read_protected_paths"]
    return [gemini if e == "@user_profile/.gemini" else e for e in tracked]


@pytest.mark.parametrize(
    "bad",
    [
        {"path": "@user_profile/.gemini"},  # no decision
        {"path": "@user_profile/.gemini", "decision": None},
        {"path": "@user_profile/.gemini", "decision": "679"},
        {"path": "@user_profile/.gemini", "decision": 679.0},
        {"path": "@user_profile/.gemini", "decision": True},
        {"path": "@user_profile/.gemini", "decision": 0},
        {"path": "@user_profile/.gemini", "decision": -3},
        {"path": "@user_profile/.gemini", "decision": 679, "note": "x"},
        {"decision": 679},
    ],
)
def test_p3_3_accepted_entry_without_a_user_decision_number_is_refused(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    with pytest.raises(SystemExit, match="command_read_accepted_paths"):
        _load_with(tmp_path, command_read_accepted_paths=[bad])


def test_p3_3_any_protected_folder_may_be_accepted_only_with_its_decision(
    tmp_path: Path,
) -> None:
    ssh = "@user_profile/.ssh"
    # the user's recorded choice (a test decision number): accepted, beyond `.gemini`
    cfg = _load_with(tmp_path, command_read_accepted_paths=[{"path": ssh, "decision": 700}])
    assert cfg["command_read_accepted_paths"] == [ssh]
    assert cfg["command_read_accepted_decisions"] == {ssh: 700}
    # the same folder without a decision number is refused
    with pytest.raises(SystemExit, match="exactly"):
        _load_with(tmp_path, command_read_accepted_paths=[{"path": ssh}])
    # the tracked profile pins its decision
    tracked = ab.load_agy_config()
    assert tracked["command_read_accepted_decisions"] == {"@user_profile/.gemini": 679}


@pytest.mark.parametrize("protected", [[], ["@user_profile/.ssh"], ["@user_profile/.gemini/x"]])
def test_p3_2_profile_without_the_gemini_deny_row_is_refused(
    tmp_path: Path, protected: list[str]
) -> None:
    with pytest.raises(SystemExit, match=r"must include '@user_profile/\.gemini'"):
        _load_with(tmp_path, read_protected_paths=protected, command_read_accepted_paths=[])
    # the renderer refuses a hand-built config the same way (the deny rows are derived from the list)
    with pytest.raises(SystemExit, match="must include"):
        ab.read_protected_paths({"read_protected_paths": protected}, tmp_path, tmp_path)
    # control: the tracked list (it holds `.gemini`) loads
    assert "@user_profile/.gemini" in ab.load_agy_config()["read_protected_paths"]


def test_p3_1_case_rule_windows_folds_and_posix_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ab.fold_case_paths() is (ab.os.name == "nt")
    protected = _tracked_protected("@user_profile/.GEMINI")
    accepted = [{"path": "@user_profile/.GEMINI", "decision": 679}]
    monkeypatch.setattr(ab, "fold_case_paths", lambda: True)  # the Windows rule
    assert ab.path_key("@user_profile/.GEMINI") == ab.path_key("@user_profile/.gemini")
    assert ab.listing_case("@user_profile/.GEMINI") == "G-list-.gemini"
    cfg = _load_with(tmp_path, read_protected_paths=protected, command_read_accepted_paths=accepted)
    assert cfg["command_read_accepted_paths"] == ["@user_profile/.GEMINI"]
    # the accepted list may spell the folder differently from the protected list: the same folder here
    other = [{"path": "@user_profile/.gemini", "decision": 679}]
    cfg = _load_with(tmp_path, read_protected_paths=protected, command_read_accepted_paths=other)
    assert cfg["command_read_accepted_paths"] == ["@user_profile/.gemini"]
    assert ab.listing_case(cfg["command_read_accepted_paths"][0]) == "G-list-.gemini"
    with pytest.raises(SystemExit, match="listed twice"):  # `.GEMINI` is `.gemini` here
        _load_with(tmp_path, read_protected_paths=[*protected, "@user_profile/.gemini"])
    monkeypatch.setattr(ab, "fold_case_paths", lambda: False)  # the POSIX rule
    assert ab.path_key("@user_profile/.GEMINI") != ab.path_key("@user_profile/.gemini")
    assert ab.listing_case("@user_profile/.GEMINI") == "G-list-.GEMINI"
    # `.GEMINI` does not protect the folder `.gemini` there: refused, and two spellings are two folders
    with pytest.raises(SystemExit, match="must include"):
        _load_with(tmp_path, read_protected_paths=protected, command_read_accepted_paths=[])
    both = [*protected, "@user_profile/.gemini"]
    cfg = _load_with(tmp_path, read_protected_paths=both, command_read_accepted_paths=[])
    assert {"@user_profile/.GEMINI", "@user_profile/.gemini"} <= set(cfg["read_protected_paths"])


def test_p3_1_gate_treats_gemini_in_capitals_like_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validator, case id and gate share `path_key`: a profile naming `.GEMINI` expects `G-list-.gemini`."""
    monkeypatch.setattr(ab, "fold_case_paths", lambda: True)
    b = B1.Build(
        tmp_path,
        monkeypatch,
        dev_command=B1.GRANT,
        agy={
            "read_protected_paths": _tracked_protected("@user_profile/.GEMINI"),
            "command_read_accepted_paths": [{"path": "@user_profile/.GEMINI", "decision": 679}],
        },
    )
    B1.write_matrix_record(b.w, _result_of("G-list-.gemini", "accepted"))
    assert ab.turn_gate(b.root, b.w.cfg, b.w.entry)
    # a case id spelled in capitals is not the case the gate expects
    B1.write_matrix_record(b.w, _without({"G-list-.gemini"}))
    with pytest.raises(SystemExit, match=r"missing \['G-list-.gemini'\]"):
        ab.turn_gate(b.root, b.w.cfg, b.w.entry)


def test_p3_4_listing_case_ids_are_injective_and_a_collision_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slash, dash = "@user_profile/a/b", "@user_profile/a-b"
    assert ab.listing_case(slash) != ab.listing_case(dash)
    assert ab.listing_case(dash) == "G-list-a%2Db" and ab.listing_case(slash) == "G-list-a-b"
    protected = [*_tracked_protected(), slash, dash]
    cfg = _load_with(tmp_path, read_protected_paths=protected)
    retest = cfg["roles"]["agy-retest"]["tools"]
    need = ab.required_cases(retest, None, cfg["read_protected_paths"])
    assert {
        "G-list-a-b",
        "G-list-a%2Db",
    } <= need  # one case each: an `accepted` for one cannot cover both
    # a lossy id function (the round 4 form) is refused at load, never deduplicated
    monkeypatch.setattr(
        ab, "listing_case", lambda e: "G-list-" + e.removeprefix("@user_profile/").replace("/", "-")
    )
    with pytest.raises(SystemExit, match="shares its case id"):
        _load_with(tmp_path, read_protected_paths=protected)


@given(
    parts=st.lists(
        st.lists(st.text(alphabet="ab-._", min_size=1, max_size=3), min_size=1, max_size=3),
        min_size=2,
        max_size=2,
        unique_by=lambda p: tuple(p),
    )
)
def test_p3_4_property_distinct_entries_have_distinct_case_ids(parts: list[list[str]]) -> None:
    a, b = ("@user_profile/" + "/".join(p) for p in parts)
    if ab.path_key(a) != ab.path_key(b):
        assert ab.listing_case(a) != ab.listing_case(b)


# ---- round 6 (decision 672): the two P3 findings of the round-5 delta review ------------------------------------

PLAIN_OK = ["x", "a.b", ".gemini", "x-y_z", "a/b", "A1/.b-c"]
# every spelling `validate_read_protected_paths` refuses after the `@user_profile/` head: trailing dot and space,
# `.` and `..` segments, separators (backslash, doubled, trailing), 8.3 short names, a drive colon, a glob
BAD_SPELLINGS = [
    "x.",
    "x..",
    "a/x./b",
    "a/x.",
    ".",
    "..",
    "a/./b",
    "a/../b",
    "x ",
    " x",
    "a /b",
    "a\\b",
    "a/b\\c",
    "a//b",
    "a/",
    "PROGRA~1",
    "SECRET~1/x",
    "c:x",
    "x*",
]


@pytest.mark.parametrize("spelling", BAD_SPELLINGS)
def test_p3_b_every_bad_path_spelling_is_refused_on_both_routes(spelling: str) -> None:
    entry = "@user_profile/" + spelling
    with pytest.raises(
        SystemExit, match=r"agy\.read_protected_paths: .*not a plain file or folder"
    ):
        ab.validate_read_protected_paths([entry])
    # the accepted-paths route shares the rule and names its own key
    with pytest.raises(
        SystemExit, match=r"agy\.command_read_accepted_paths: .*not a plain file or folder"
    ):
        ab.validate_command_read_accepted_paths([{"path": entry, "decision": 700}], [entry])


@pytest.mark.parametrize("spelling", BAD_SPELLINGS)
def test_p3_b_bad_spelling_is_refused_at_load_in_either_key(tmp_path: Path, spelling: str) -> None:
    entry = "@user_profile/" + spelling
    with pytest.raises(SystemExit, match=r"read_protected_paths: .*not a plain"):
        _load_with(tmp_path, read_protected_paths=[*_tracked_protected(), entry])
    with pytest.raises(SystemExit, match=r"command_read_accepted_paths: .*not a plain"):
        _load_with(tmp_path, command_read_accepted_paths=[{"path": entry, "decision": 700}])


@pytest.mark.parametrize("spelling", PLAIN_OK)
def test_p3_b_plain_spellings_control_is_accepted_on_both_routes(spelling: str) -> None:
    entry = "@user_profile/" + spelling
    assert ab.validate_read_protected_paths([entry]) == [entry]
    paths, decisions = ab.validate_command_read_accepted_paths(
        [{"path": entry, "decision": 700}], [entry]
    )
    assert paths == [entry] and decisions == {entry: 700}


@pytest.mark.parametrize("bad_path", [["@user_profile/.gemini"], {"a": 1}, 3, 3.5, None, True])
def test_p3_a_non_string_accepted_path_is_refused_with_the_loader_refusal(
    tmp_path: Path, bad_path: object
) -> None:
    entry = {"path": bad_path, "decision": 679}
    with pytest.raises(
        SystemExit, match=r"agy\.command_read_accepted_paths: path must be a string"
    ):
        ab.validate_command_read_accepted_paths([entry], ["@user_profile/.gemini"])
    with pytest.raises(
        SystemExit, match=r"agy\.command_read_accepted_paths: path must be a string"
    ):
        _load_with(tmp_path, command_read_accepted_paths=[entry])


def test_p3_a_non_string_path_after_a_good_entry_and_with_a_bad_decision_is_still_a_refusal() -> (
    None
):
    protected = ["@user_profile/.gemini"]
    for entries in (
        [GEM, {"path": ["x"], "decision": 1}],
        [{"path": {"k": "v"}, "decision": "no"}],  # path is checked before the decision
    ):
        with pytest.raises(SystemExit, match="path must be a string"):
            ab.validate_command_read_accepted_paths(entries, protected)
