"""T-AGYACLFIX: the workspace DACL restore must not leave inherited ACEs the before DACL lacked.

Root cause (measured, docs/note/acl-restore-reinheritance.md): the restore is one code path for every outcome
(`restore_turn_acl`, `recover_turn_acl`; both call `WinDacl.remove`). When the workspace DACL is not auto-inherited
(a folder DACL without the `AI` control flag whose inherited ACEs are stored without the `ID` flag), the removal's
`SetNamedSecurityInfoW` write re-inherits the parent's ACEs into it. `settle_dacl` writes the recorded before DACL
back verbatim when that is the only difference.

TEST DOUBLE (labelled): `LegacyDacl` stands in for `agy_backend.WinDacl`; it re-inherits on `remove` the way the
measurement shows. `test_real_*` are the Windows-only tests on a scratch folder under the pytest basetemp.
"""

from __future__ import annotations

import importlib.util
import os
import sys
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
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


DENY = _load("t_aclfix_deny", HERE / "test_agy_deny.py")
ab = DENY.ab
SID = DENY.HARMLESS_SID
GRANT = f"(A;OICI;0x1301bf;;;{SID})"
TRAVERSE = f"(A;;0x100020;;;{SID})"
# ACEs as the measurement shows them (mxt12): explicit copies without the inherited flag, inherit-only generic ones
EXPLICIT = ["(D;OICI;FA;;;S-1-5-21-1)", TRAVERSE, "(A;;FA;;;BA)", "(A;;FA;;;SY)"]
INHERIT_ONLY = ["(A;OICIIOID;GA;;;BA)", "(A;OICIIOID;GA;;;SY)"]
RE_INHERITED = ["(D;OICIID;FA;;;S-1-5-21-1)", "(A;ID;FA;;;BA)", "(A;ID;FA;;;SY)"]


class LegacyDacl:
    """TEST DOUBLE of `WinDacl`: a folder DACL as SDDL ACE strings. `remove` re-inherits the parent's ACEs when the
    DACL is not auto-inherited (header `D:`), as measured; `reset` writes a DACL back verbatim."""

    def __init__(
        self, aces: list[str], header: str = "D:", fail_reset: bool = False, foreign: str = ""
    ) -> None:
        self.header, self.aces = header, list(aces)
        self.fail_reset, self.foreign = fail_reset, foreign
        self.calls: list[str] = []

    def sddl(self, path: str) -> str:
        self.calls.append("sddl")
        return self.header + "".join(self.aces)

    def count(self, path: str, sid: str) -> int:
        return self.aces.count(GRANT)

    def grant(self, path: str, sid: str) -> None:
        self.calls.append("grant")
        cut = next((i for i, a in enumerate(self.aces) if ab._ace_inherited(a)), len(self.aces))
        self.aces.insert(cut, GRANT)

    def remove(self, path: str, sid: str) -> bool:
        self.calls.append("remove")
        if GRANT not in self.aces:
            return False
        self.aces.remove(GRANT)
        if self.header == "D:":  # not auto-inherited: SetNamedSecurityInfoW re-inherits and sets AI
            explicit = [a for a in self.aces if not ab._ace_inherited(a)]
            inherited = [a for a in self.aces if ab._ace_inherited(a)]
            self.aces = explicit + RE_INHERITED + inherited
            self.header = "D:AI"
        if self.foreign:
            self.aces.insert(0, self.foreign)
        return True

    def reset(self, path: str, sddl: str) -> None:
        self.calls.append("reset")
        if self.fail_reset:
            raise OSError(5, "SetFileSecurityW failed (Win32 error 5)")
        head, sep, rest = sddl.partition("(")
        self.header = head
        self.aces = [("(" + a) for a in (sep + rest).split("(")[1:]] if sep else []


@pytest.fixture
def legacy(monkeypatch: pytest.MonkeyPatch) -> LegacyDacl:
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    return double


# ---- the two restore paths: a normal turn and a crashed/interrupted one --------------------------------------


def test_normal_restore_of_a_legacy_dacl_equals_before(tmp_path: Path, legacy: LegacyDacl) -> None:
    main, ws = DENY.managed(tmp_path)
    before = legacy.sddl("")
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert ab.restore_turn_acl(prepared) == []
    assert legacy.sddl("") == before and "reset" in legacy.calls  # exact, not only equal modulo AI
    assert DENY.record(prepared)["outcome"] == "restored" and DENY.record(prepared)["reset"] is True
    assert not DENY.wal(main, ws).exists()


def test_recovery_of_a_legacy_dacl_equals_before(tmp_path: Path, legacy: LegacyDacl) -> None:
    """The interrupted-turn path: the host died after the grant; the next turn (or `acl-recover`) removes it."""
    main, ws = DENY.managed(tmp_path)
    before = legacy.sddl("")
    ab.grant_turn_acl(DENY.turn(tmp_path, ws), DENY.worker(ws), main, DENY.CFG)  # never restored
    assert legacy.count("", SID) == 1
    msg = ab.recover_turn_acl(main, DENY.CFG, ws, legacy)
    assert msg is not None and "recovered" in msg
    assert legacy.sddl("") == before and not DENY.wal(main, ws).exists()


def test_an_auto_inherited_dacl_is_not_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    double = LegacyDacl(EXPLICIT + RE_INHERITED + INHERIT_ONLY, header="D:AI")
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert ab.restore_turn_acl(prepared) == [] and "reset" not in double.calls
    assert DENY.record(prepared)["reset"] is False


def test_a_foreign_change_with_reinheritance_still_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-inherited ACEs are undone, a real foreign ACE is not: the turn fails and keeps its record."""
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY, foreign="(A;;0x1;;;S-1-5-21-9)")
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    problems = ab.restore_turn_acl(prepared)
    assert any("differs" in p and "S-1-5-21-9" in p for p in problems)
    assert "reset" not in double.calls and DENY.wal(main, ws).exists()
    assert DENY.record(prepared)["outcome"] == "differs"


def test_a_failed_reset_is_a_problem_and_keeps_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY, fail_reset=True)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    problems = ab.restore_turn_acl(prepared)
    assert any("not restored: OSError" in p for p in problems) and DENY.wal(main, ws).exists()
    assert DENY.record(prepared)["outcome"] == "error"


def test_recovery_refuses_a_real_difference_and_keeps_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    ab.grant_turn_acl(DENY.turn(tmp_path, ws), DENY.worker(ws), main, DENY.CFG)
    double.aces.insert(0, "(A;;0x1;;;S-1-5-21-9)")  # a foreign writer after the crash
    with pytest.raises(SystemExit, match="differs from the recorded before DACL"):
        ab.recover_turn_acl(main, DENY.CFG, ws, double)
    assert DENY.wal(main, ws).exists() and "reset" not in double.calls


# ---- reinherited_only: the decision rule -------------------------------------------------------------------

BEFORE = "D:" + "".join(EXPLICIT + INHERIT_ONLY)


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        ("D:AI" + "".join(EXPLICIT + RE_INHERITED + INHERIT_ONLY), True),  # the measured case
        (
            "D:AI" + "".join(EXPLICIT + INHERIT_ONLY[::-1] + RE_INHERITED),
            True,
        ),  # inherited ACEs move
        (BEFORE, True),
        (
            "D:AI" + "".join(EXPLICIT + ["(A;;0x1;;;S-1-5-21-9)"] + INHERIT_ONLY),
            False,
        ),  # explicit added
        ("D:AI" + "".join(EXPLICIT[:-1] + INHERIT_ONLY), False),  # explicit removed
        ("D:AI" + "".join(EXPLICIT[::-1] + INHERIT_ONLY), False),  # explicit order changed
        ("D:AI" + "".join(EXPLICIT + INHERIT_ONLY[:1]), True),  # a stale inherited ACE dropped
        ("D:PAI" + "".join(EXPLICIT + RE_INHERITED + INHERIT_ONLY), False),  # protection differs
        ("D:AI" + "".join(EXPLICIT + ["(A;ID;FA;;;S-1-5-21-9)"] + INHERIT_ONLY), True),
        ("D:AI" + "".join(EXPLICIT + ["(A;OICI;FA;;;S-1-5-21-9)"] + INHERIT_ONLY), False),
    ],
)
def test_reinherited_only_rule(after: str, expected: bool) -> None:
    assert ab.reinherited_only(BEFORE, after) is expected


def test_the_inherited_flag_is_read_from_the_flags_field_only() -> None:
    assert ab._ace_inherited("(A;OICIID;FA;;;BA)") and ab._ace_inherited("(A;ID;FA;;;BA)")
    assert not ab._ace_inherited("(A;OICI;FA;;;S-1-5-21-1)")  # `ID` text elsewhere is not the flag
    assert not ab._ace_inherited("(A;;FA;;;ID)") and not ab._ace_inherited("garbage")


_explicit = st.sampled_from(EXPLICIT + ["(A;;0x1;;;S-1-5-21-9)", "(D;CI;FA;;;WD)"])
_inherited = st.sampled_from(RE_INHERITED + INHERIT_ONLY + ["(A;ID;0x1301bf;;;AU)"])


@given(
    explicit=st.lists(_explicit, max_size=5),
    inherited=st.lists(_inherited, max_size=5),
    other=st.lists(_inherited, max_size=5),
    extra_explicit=_explicit,
)
def test_reinherited_only_property(
    explicit: list[str], inherited: list[str], other: list[str], extra_explicit: str
) -> None:
    """Any other set of inherited ACEs is accepted; adding one explicit ACE never is."""
    before = "D:" + "".join(explicit + inherited)
    assert ab.reinherited_only(before, "D:AI" + "".join(explicit + other))
    assert not ab.reinherited_only(
        before, "D:AI" + "".join(explicit + [extra_explicit] + inherited)
    )


# ---- real Win32 (Windows only; a scratch folder under the pytest basetemp) -------------------------------------

# `AU` (Authenticated Users, Modify) keeps the scratch folder usable by the test's own user, as on the measured one
LEGACY_BEFORE = (
    f"D:(D;OICI;FA;;;S-1-5-21-1)(A;;0x100020;;;{SID})(A;;FA;;;BA)(A;;FA;;;SY)(A;OICI;0x1301bf;;;AU)"
    "(A;OICIIOID;GA;;;BA)(A;OICIIOID;GA;;;SY)"
)
# interleaved: the measured fresh-folder form, inherit-only ACEs between explicit ones
LEGACY_INTERLEAVED = (
    "D:(D;OICI;FA;;;S-1-5-21-1)(A;;FA;;;BA)(A;OICIIOID;GA;;;BA)(A;;FA;;;SY)(A;OICIIOID;GA;;;SY)"
    f"(A;OICI;0x1301bf;;;AU)(A;;0x100020;;;{SID})"
)


def _parent_inherits(api: Any, ws: Path) -> bool:
    """The scratch folder's parent holds an inheritable ACE (else nothing is re-inherited and the test is void)."""
    head, sep, rest = api.sddl(str(ws.parent)).partition("(")
    return any(
        {a.split(";")[1][i : i + 2] for i in range(0, len(a.split(";")[1]), 2)} & {"OI", "CI"}
        for a in rest.split("(")
        if sep and a.count(";") >= 5
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL calls (the step is a no-op elsewhere)")
@pytest.mark.parametrize("form", [LEGACY_BEFORE, LEGACY_INTERLEAVED])
@pytest.mark.parametrize("crash", [False, True])
def test_real_legacy_dacl_restore_is_exact_on_scratch(
    tmp_path: Path, form: str, crash: bool
) -> None:
    """The measured defect on a real folder: a DACL without `AI` whose effective ACEs carry no `ID` flag. Grant and
    restore (a normal turn, or the first turn crashing and the next recovering) end at the same SDDL, not only
    equal modulo `AI`."""
    main, ws = DENY.managed(tmp_path)
    (ws / "sub").mkdir()
    api = ab.WinDacl()
    if not _parent_inherits(api, ws):
        pytest.skip("the scratch parent holds no inheritable ACE; nothing is re-inherited")
    api.reset(str(ws), form)
    before = api.sddl(str(ws))
    assert before == form  # the raw write kept the form (no `AI`)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert api.count(str(ws), SID) == 1
    if crash:
        (tmp_path / "t2").mkdir()
        prepared = DENY.turn(tmp_path / "t2", ws)  # the first `prepared` dies with its host
        ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)  # recovers the leftover first
        assert api.count(str(ws), SID) == 1
    assert ab.restore_turn_acl(prepared) == []
    assert api.sddl(str(ws)) == before and api.count(str(ws), SID) == 0
    assert DENY.record(prepared)["reset"] is True and not DENY.wal(main, ws).exists()
    assert ab.dacl_equal(before, api.sddl(str(ws)))


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL calls (the step is a no-op elsewhere)")
def test_real_reset_writes_the_sddl_verbatim_and_touches_no_child(tmp_path: Path) -> None:
    # `tmp_path` itself is a protected DACL (Python's mkdir mode 0o700); un-protecting a folder rewrites its
    # children (measured), which the restore never does (it keeps the protection flag), so start from an
    # unprotected folder
    folder = tmp_path / "f"
    folder.mkdir()
    api = ab.WinDacl()
    api.reset(str(folder), LEGACY_INTERLEAVED)
    (folder / "sub").mkdir()
    child = api.sddl(str(folder / "sub"))
    api.reset(str(folder), LEGACY_BEFORE)
    assert api.sddl(str(folder)) == LEGACY_BEFORE and api.sddl(str(folder / "sub")) == child
    with pytest.raises(OSError, match="ConvertStringSecurityDescriptorToSecurityDescriptorW"):
        api.reset(str(folder), "not an sddl")
    assert api.sddl(str(folder)) == LEGACY_BEFORE
