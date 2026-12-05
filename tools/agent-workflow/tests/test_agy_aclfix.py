"""T-AGYACLFIX: the workspace DACL restore must not leave inherited ACEs the before DACL lacked.

Root cause (measured, docs/note/N222-win32-dacl-reinheritance-on-restore.md): the restore is one code path for every outcome
(`restore_turn_acl`, `recover_turn_acl`; both call `WinDacl.remove`). When the workspace DACL is not auto-inherited
(a folder DACL without the `AI` control flag whose inherited ACEs are stored without the `ID` flag), the removal's
`SetNamedSecurityInfoW` write re-inherits the parent's ACEs into it. `settle_dacl` writes the recorded before DACL
back verbatim when that is the only difference.

TEST DOUBLE (labelled): `LegacyDacl` stands in for `agy_backend.WinDacl`; it re-inherits on `remove` the way the
measurement shows. `test_real_*` are the Windows-only tests on a scratch folder under the pytest basetemp.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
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
# T-AGYACLFIX2 (changed): the double's re-inherited ACEs are allows only. The new exact rule refuses an inherited deny the
# folder holds now and `before` lacks (the old double added `(D;OICIID;FA;;;S-1-5-21-1)` here and reset it away)
RE_INHERITED = ["(A;ID;FA;;;BA)", "(A;ID;FA;;;SY)"]
PARENT_DENY = (
    "(D;OICIID;FA;;;S-1-5-21-1)"  # the inherited twin of EXPLICIT[0] `(D;OICI;FA;;;S-1-5-21-1)`
)
FOREIGN_DENY = "(D;OICIID;FA;;;S-1-5-21-7)"  # an inherited deny with no explicit twin in EXPLICIT


class LegacyDacl:
    """TEST DOUBLE of `WinDacl`: a folder DACL as SDDL ACE strings. `remove` re-inherits the parent's ACEs when the
    DACL is not auto-inherited (header `D:`), as measured; `reset` writes a DACL back verbatim."""

    def __init__(
        self,
        aces: list[str],
        header: str = "D:",
        fail_reset: bool = False,
        foreign: str = "",
        on_remove: Callable[[], None] | None = None,
        re_inherited: list[str] | None = None,
    ) -> None:
        self.re_inherited = RE_INHERITED if re_inherited is None else list(re_inherited)
        self.header, self.aces = header, list(aces)
        self.fail_reset, self.foreign, self.on_remove = fail_reset, foreign, on_remove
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
            self.aces = explicit + self.re_inherited + inherited
            self.header = "D:AI"
        if self.foreign:
            self.aces.insert(0, self.foreign)
        if self.on_remove is not None:
            self.on_remove()  # a race between the removal and the reset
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
            False,
        ),  # T-AGYACLFIX2 (was True): inherited ACEs of `before` in another order are a reorder
        # round 2: an inherited deny with an explicit twin is dropped (the T12 shape); without a twin it is refused
        ("D:AI" + "".join(EXPLICIT + [PARENT_DENY] + RE_INHERITED + INHERIT_ONLY), True),
        ("D:AI" + "".join(EXPLICIT + RE_INHERITED + INHERIT_ONLY + [FOREIGN_DENY]), False),
        ("D:AI" + "".join(EXPLICIT + [FOREIGN_DENY] + RE_INHERITED + INHERIT_ONLY), False),
        # twins that differ in trustee, rights, type or inheritance flags are no twin
        ("D:AI" + "".join(EXPLICIT + ["(D;OICIID;FA;;;S-1-5-21-2)"] + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT + ["(D;OICIID;0x1;;;S-1-5-21-1)"] + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT + ["(D;CIID;FA;;;S-1-5-21-1)"] + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT + ["(OD;OICIID;FA;;;S-1-5-21-1)"] + INHERIT_ONLY), False),
        # the twin must be explicit and kept, and must come first
        ("D:AI" + "".join([PARENT_DENY] + EXPLICIT + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT[1:] + [PARENT_DENY] + INHERIT_ONLY), False),
        (BEFORE, True),
        (
            "D:AI" + "".join(EXPLICIT + ["(A;;0x1;;;S-1-5-21-9)"] + INHERIT_ONLY),
            False,
        ),  # explicit added
        ("D:AI" + "".join(EXPLICIT[:-1] + INHERIT_ONLY), False),  # explicit removed
        ("D:AI" + "".join(EXPLICIT[::-1] + INHERIT_ONLY), False),  # explicit order changed
        # T-AGYACLFIX2 (was True): `before` holds an inherited allow `after` lacks; writing it back would grant it
        ("D:AI" + "".join(EXPLICIT + INHERIT_ONLY[:1]), False),
        ("D:PAI" + "".join(EXPLICIT + RE_INHERITED + INHERIT_ONLY), False),  # protection differs
        ("D:AI" + "".join(EXPLICIT + ["(A;ID;FA;;;S-1-5-21-9)"] + INHERIT_ONLY), True),
        ("D:AI" + "".join(EXPLICIT + ["(A;OICI;FA;;;S-1-5-21-9)"] + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT + ["(XA;ID;FA;;;WD;(@User.a==1))"] + INHERIT_ONLY), False),
        ("D:AI" + "".join(EXPLICIT + ["(AU;ID;FA;;;WD)"] + INHERIT_ONLY), False),  # not an allow
    ],
)
def test_reset_exact_rule(after: str, expected: bool) -> None:
    assert ab.reset_is_exact(BEFORE, after) is expected


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        # review P3-1: the inherited allow moved ahead of the explicit deny (Everyone would get full control)
        (
            "D:(A;OICIID;FA;;;WD)(D;;FA;;;WD)(A;OICI;FA;;;SY)",
            "D:AI(D;;FA;;;WD)(A;OICI;FA;;;SY)(A;OICIID;FA;;;WD)",
            False,
        ),
        # the same for an inherited deny and allow swapped
        ("D:(D;ID;FA;;;WD)(A;ID;FA;;;WD)", "D:AI(A;ID;FA;;;WD)(D;ID;FA;;;WD)", False),
        # review P3-2: `before` omits an inherited deny the folder holds now
        ("D:(A;;FA;;;BA)", "D:AI(A;;FA;;;BA)(D;OICIID;FA;;;WD)", False),
        ("D:(A;;FA;;;BA)", "D:AI(D;ID;FA;;;WD)(A;;FA;;;BA)", False),
        ("D:(A;;FA;;;BA)(A;ID;FA;;;SY)", "D:AI(A;ID;FA;;;AU)(A;;FA;;;BA)(A;ID;FA;;;SY)", True),
        ("D:(A;ID;FA;;;SY)(A;ID;FA;;;SY)", "D:AI(A;ID;FA;;;SY)", False),  # before has one more copy
        ("D:(A;ID;FA;;;SY)", "D:AI(A;ID;FA;;;SY)(A;ID;FA;;;SY)", True),
        # round 2: an inherited deny with an explicit twin is dropped only when the twin comes first
        ("D:(D;;FA;;;WD)", "D:AI(D;;FA;;;WD)(D;ID;FA;;;WD)", True),
        ("D:(A;;FA;;;BA)(D;;FA;;;WD)", "D:AI(A;;FA;;;BA)(D;ID;FA;;;WD)(D;;FA;;;WD)", False),
        (
            "D:(D;ID;FA;;;WD)",
            "D:AI(D;ID;FA;;;WD)(D;ID;FA;;;WD)",
            False,
        ),  # the twin must be explicit
        ("D:(D;;FA;;;WD)", "D:AI(D;;FA;;;WD)(D;ID;0x1;;;WD)", False),  # another mask
        ("D:(D;;FA;;;WD)", "D:AI(D;;FA;;;WD)(D;ID;FA;;;AU)", False),  # another trustee
        (
            "D:(A;;FA;;;WD)",
            "D:AI(A;;FA;;;WD)(D;ID;FA;;;WD)",
            False,
        ),  # an allow is no twin of a deny
        ("D:", "D:AI(A;ID;FA;;;SY)", True),
        ("D:", "D:AI", True),
    ],
)
def test_reset_exact_review_cases(before: str, after: str, expected: bool) -> None:
    assert ab.reset_is_exact(before, after) is expected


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
def test_reset_exact_property_explicit(
    explicit: list[str], inherited: list[str], other: list[str], extra_explicit: str
) -> None:
    """Adding inherited allows after the explicit ACEs is accepted; adding one explicit ACE never is."""
    before = "D:" + "".join(explicit + inherited)
    assert ab.reset_is_exact(before, "D:AI" + "".join(explicit + inherited + other))
    assert not ab.reset_is_exact(before, "D:AI" + "".join(explicit + [extra_explicit] + inherited))


# ---- T-AGYACLFIX2: the reset never grants access the folder lacks ----------------------------------------------

EVERYONE = "(A;OICIID;FA;;;WD)"  # inherited-flagged allow ACE a forged record adds to `before`


def test_restore_refuses_a_before_dacl_with_an_extra_inherited_allow(
    tmp_path: Path, legacy: LegacyDacl
) -> None:
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    prepared["acl"]["before"] += EVERYONE
    problems = ab.restore_turn_acl(prepared)
    assert any("differs" in p and "(A;OICIID;FA;;;WD)" in p for p in problems)
    assert "reset" not in legacy.calls and EVERYONE not in legacy.sddl("")
    assert DENY.wal(main, ws).exists() and DENY.record(prepared)["outcome"] == "differs"


def test_recovery_refuses_a_forged_record_that_would_give_everyone_full_control(
    tmp_path: Path, legacy: LegacyDacl
) -> None:
    """The review's reproduction: a record whose `before` is the current DACL plus `(A;OICIID;FA;;;WD)`."""
    main, ws = DENY.managed(tmp_path)
    ab.grant_turn_acl(DENY.turn(tmp_path, ws), DENY.worker(ws), main, DENY.CFG)
    wal = DENY.wal(main, ws)
    record = json.loads(wal.read_text(encoding="utf-8"))
    record["before"] += EVERYONE
    wal.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(SystemExit, match="differs from the recorded before DACL") as exc:
        ab.recover_turn_acl(main, DENY.CFG, ws, legacy)
    assert EVERYONE in str(exc.value) and wal.exists()  # both SDDLs reported, record kept
    assert "reset" not in legacy.calls and EVERYONE not in legacy.sddl("")


def _swap_identity(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    real = ab._identity
    state = {"swapped": False}
    monkeypatch.setattr(ab, "_identity", lambda p: (0, 0) if state["swapped"] else real(p))
    return lambda: state.update(swapped=True)


def test_restore_rechecks_the_identity_before_the_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    swap = _swap_identity(monkeypatch)
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY, on_remove=swap)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    problems = ab.restore_turn_acl(prepared)
    assert any("not restored" in p and "replaced" in p for p in problems)
    assert "reset" not in double.calls and DENY.wal(main, ws).exists()
    assert DENY.record(prepared)["outcome"] == "error"


def test_recovery_rechecks_the_identity_before_the_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    swap = _swap_identity(monkeypatch)
    double = LegacyDacl(EXPLICIT + INHERIT_ONLY)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    ab.grant_turn_acl(DENY.turn(tmp_path, ws), DENY.worker(ws), main, DENY.CFG)
    double.on_remove = swap
    with pytest.raises(SystemExit, match="replaced"):
        ab.recover_turn_acl(main, DENY.CFG, ws, double)
    assert "reset" not in double.calls and DENY.wal(main, ws).exists()


_DOM = "S-1-5-21-3688838450-3707993571-3219203929"
_CAP = "S-1-15-3-1024-132000074-4282653157-1538399343-3756252210-1772340707-3911835171-3004464742-3244162316"
# the archived T-AGYMATRIX turn 12 pair, copied verbatim from `mxt12.acl.20261129-inherited-dup.json` (`before`) and
# `mxt12.after.sddl.txt` (without its `O:`/`G:` prefix, which `WinDacl.sddl` never returns)
T12_BEFORE = (
    f"D:(D;OICI;FA;;;{_DOM}-1006)(A;;0x100020;;;{_CAP})(A;;FA;;;BA)(A;;FA;;;SY)(A;;0x1301bf;;;AU)"
    "(A;;0x1200a9;;;BU)(A;OICIIOID;GA;;;BA)(A;OICIIOID;GA;;;SY)(A;OICIIOID;SDGXGWGR;;;AU)(A;OICIIOID;GXGR;;;BU)"
)
T12_AFTER = (
    f"D:AI(D;OICI;FA;;;{_DOM}-1006)(A;;0x1301bf;;;AU)(A;;FA;;;SY)(A;;FA;;;BA)(A;;0x1200a9;;;BU)"
    f"(A;;0x100020;;;{_CAP})(D;OICIID;FA;;;{_DOM}-1006)(A;ID;FA;;;BA)(A;OICIIOID;GA;;;BA)(A;ID;FA;;;SY)"
    "(A;OICIIOID;GA;;;SY)(A;ID;0x1301bf;;;AU)(A;OICIIOID;SDGXGWGR;;;AU)(A;ID;0x1200a9;;;BU)(A;OICIIOID;GXGR;;;BU)"
)


def test_the_archived_t12_pair_is_refused_only_for_its_explicit_reorder() -> None:
    """Verdict on the archived pair: it does NOT reset, because `after` lists the six explicit ACEs in another order than
    `before` (N222 claim 9: no writer used here reorders them). Its five extra ACEs are four inherited allows and one
    inherited deny with an explicit twin, so with `before`'s explicit order they reset."""
    assert not ab.reset_is_exact(T12_BEFORE, T12_AFTER)
    aces_b = ab._sddl_aces(T12_BEFORE)[1]
    aces_a = ab._sddl_aces(T12_AFTER)[1]
    explicit_b = [a for a in aces_b if not ab._ace_inherited(a)]
    explicit_a = [a for a in aces_a if not ab._ace_inherited(a)]
    assert explicit_a != explicit_b and sorted(explicit_a) == sorted(
        explicit_b
    )  # the same set, another order
    inherited_a = [a for a in aces_a if ab._ace_inherited(a)]
    assert len(inherited_a) - len([a for a in aces_b if ab._ace_inherited(a)]) == 5
    assert ab.reset_is_exact(
        T12_BEFORE, "D:AI" + "".join(f"({a})" for a in explicit_b + inherited_a)
    )
    # without the explicit twin of the inherited deny the same shape is refused
    no_twin = [a for a in explicit_b if not a.startswith("D;OICI;")] + inherited_a
    before_no_twin = T12_BEFORE.replace(f"(D;OICI;FA;;;{_DOM}-1006)", "")
    assert not ab.reset_is_exact(before_no_twin, "D:AI" + "".join(f"({a})" for a in no_twin))


def test_restore_and_recovery_reset_a_parent_deny_that_has_an_explicit_twin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fresh-folder shape (N222 claim 9): the removal re-inherits the parent's deny next to its explicit copy."""
    double, genuine = _forged_double(monkeypatch, {"re_inherited": RE_INHERITED + [PARENT_DENY]})
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert ab.restore_turn_acl(prepared) == [] and double.sddl("") == genuine
    assert "reset" in double.calls
    double.calls.clear()
    (tmp_path / "t2").mkdir()
    ab.grant_turn_acl(
        DENY.turn(tmp_path / "t2", ws), DENY.worker(ws), main, DENY.CFG
    )  # never restored
    assert ab.recover_turn_acl(main, DENY.CFG, ws, double) is not None
    assert double.sddl("") == genuine and "reset" in double.calls


def test_the_t12_allow_shape_still_resets(tmp_path: Path, legacy: LegacyDacl) -> None:
    """The T12 shape through the restore with the extras that are allows: five extra `ID` ACEs after the removal, none
    of the before DACL's missing (the double's re-inherited ACEs are allows; the deny case is the test above)."""
    main, ws = DENY.managed(tmp_path)
    five = [
        "(A;OICIID;GA;;;BA)",
        "(A;OICIID;GA;;;SY)",
        "(A;OICIID;0x1301bf;;;AU)",
        "(A;ID;FA;;;BA)",
        "(A;ID;FA;;;SY)",
    ]
    legacy.aces += (
        five  # the before DACL itself holds inherited ACEs; the removal adds RE_INHERITED on top
    )
    before = legacy.sddl("")
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert ab.restore_turn_acl(prepared) == [] and legacy.sddl("") == before
    assert "reset" in legacy.calls


@pytest.mark.parametrize(
    ("before_extra", "after_extra", "accepted"),
    [
        ([EVERYONE], [], False),  # an inherited allow only in before
        (["(OA;ID;FA;;;WD)"], [], False),  # object allow
        (["(garbage)"], [], False),  # unparsable
        (
            ["(D;ID;FA;;;WD)"],
            [],
            False,
        ),  # a deny only in before is no longer "added back": it is not in after
        ([], ["(D;ID;FA;;;WD)"], False),  # a deny only in after would be dropped
        ([EVERYONE], [EVERYONE], True),  # equal
        ([], [EVERYONE, "(A;ID;FA;;;AU)"], True),  # only inherited allows dropped
    ],
)
def test_reset_exact_extras(
    before_extra: list[str], after_extra: list[str], accepted: bool
) -> None:
    before = "D:" + "".join(EXPLICIT + INHERIT_ONLY + before_extra)
    after = "D:AI" + "".join(EXPLICIT + INHERIT_ONLY + after_extra)
    assert ab.reset_is_exact(before, after) is accepted


# T-AGYACLFIX2 fix round 1: forged or unlucky `before` forms the earlier rules accepted (red before the fix), each
# against the restore (in-memory before) and the recovery (before read from the record file)
_FORGED = {
    # review P3-1: an inherited allow listed ahead of the explicit deny
    "reorder-allow-before-explicit": ({}, "D:(A;ID;FA;;;BA)" + "".join(EXPLICIT + INHERIT_ONLY)),
    # review P3-1: an inherited deny and allow swapped
    "swapped-inherited-deny-and-allow": (
        {"re_inherited": ["(A;ID;FA;;;WD)", "(D;ID;FA;;;WD)"]},
        "D:" + "".join(EXPLICIT + ["(D;ID;FA;;;WD)", "(A;ID;FA;;;WD)"] + INHERIT_ONLY),
    ),
    # review P3-2: `before` omits an inherited deny the folder holds now
    "dropped-inherited-deny": (
        {"aces": EXPLICIT + INHERIT_ONLY + ["(D;ID;FA;;;WD)"]},
        "D:" + "".join(EXPLICIT + INHERIT_ONLY),
    ),
    # the parent gains a deny with no explicit twin during the turn: the genuine before lacks it, the reset would drop it
    "parent-deny-gained": ({"re_inherited": RE_INHERITED + [FOREIGN_DENY]}, None),
}


def _forged_double(monkeypatch: pytest.MonkeyPatch, spec: dict[str, Any]) -> tuple[LegacyDacl, str]:
    """(the double, the genuine before DACL)."""
    kwargs = dict(spec)
    double = LegacyDacl(kwargs.pop("aces", EXPLICIT + INHERIT_ONLY), **kwargs)
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    return double, double.sddl("")


@pytest.mark.parametrize("name", list(_FORGED))
def test_restore_refuses_a_reset_that_would_reorder_or_drop_an_ace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    spec, forged = _FORGED[name]
    double, genuine = _forged_double(monkeypatch, spec)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    prepared["acl"]["before"] = forged or genuine
    problems = ab.restore_turn_acl(prepared)
    assert any("differs" in p for p in problems) and "reset" not in double.calls
    assert DENY.wal(main, ws).exists() and DENY.record(prepared)["outcome"] == "differs"


@pytest.mark.parametrize("name", list(_FORGED))
def test_recovery_refuses_a_reset_that_would_reorder_or_drop_an_ace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    spec, forged = _FORGED[name]
    double, _ = _forged_double(monkeypatch, spec)
    main, ws = DENY.managed(tmp_path)
    ab.grant_turn_acl(DENY.turn(tmp_path, ws), DENY.worker(ws), main, DENY.CFG)
    wal = DENY.wal(main, ws)
    if forged:
        record = json.loads(wal.read_text(encoding="utf-8"))
        record["before"] = forged
        wal.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(SystemExit, match="differs from the recorded before DACL") as exc:
        ab.recover_turn_acl(main, DENY.CFG, ws, double)
    assert "before D:" in str(exc.value) and "after D:" in str(exc.value)  # both SDDLs reported
    assert wal.exists() and "reset" not in double.calls


class _Rec:
    """TEST DOUBLE: `sddl` returns a fixed post-removal DACL; `reset` records what was written."""

    def __init__(self, after: str) -> None:
        self.current, self.written = after, ""

    def sddl(self, path: str) -> str:
        return self.current

    def reset(self, path: str, sddl: str) -> None:
        self.written = self.current = sddl


def _parts(ace: str) -> tuple[str, set[str], list[str]]:
    kind, flags, *rest = ace.strip("()").split(";")
    return kind, {flags[i : i + 2] for i in range(0, len(flags), 2)}, rest


def _removable(ace: str, kept_before_it: list[str]) -> bool:
    """Judged independently of the code under test: an inherited allow, or an inherited deny with an explicit twin
    (same type, rights, objects, trustee, flags apart from `ID`) among the kept ACEs before it."""
    kind, flags, rest = _parts(ace)
    if "ID" not in flags:
        return False
    if kind in ("A", "OA", "XA"):
        return True
    return kind in ("D", "OD") and any(
        (k, f, r) == (kind, flags - {"ID"}, rest)
        for k, f, r in (_parts(a) for a in kept_before_it)
        if "ID" not in f
    )


def _is_ordered_subsequence_lacking_only_removable(before: list[str], after: list[str]) -> bool:
    """Brute force over every position set of `after` that could be dropped (at most 2**7 subsets)."""
    for mask in range(1 << len(after)):
        kept_at = [i for i in range(len(after)) if not mask >> i & 1]
        if [after[i] for i in kept_at] != before:
            continue
        if all(
            _removable(after[i], [after[j] for j in kept_at if j < i])
            for i in range(len(after))
            if mask >> i & 1
        ):
            return True
    return False


_pool = st.sampled_from(
    EXPLICIT
    + INHERIT_ONLY
    + RE_INHERITED
    + [
        EVERYONE,
        "(D;ID;FA;;;WD)",
        "(D;;FA;;;WD)",  # the explicit twin of the line above
        PARENT_DENY,  # the inherited twin of EXPLICIT[0]
        "(OA;ID;FA;;;AU)",
        "(A;ID;0x1;;;S-1-5-21-9)",
        "(A;;0x1;;;S-1-5-21-9)",
    ]
)


@given(
    before=st.lists(_pool, max_size=7),
    after=st.lists(_pool, max_size=7),
    protected=st.booleans(),
)
def test_every_accepted_reset_is_an_ordered_subsequence_lacking_only_inherited_allows(
    before: list[str], after: list[str], protected: bool
) -> None:
    """Property (both directions): `settle_dacl` writes `before` exactly when it equals `after` minus inherited allow
    ACEs in the same order (`before == after` needs no write), and then writes `before` itself, unchanged.
    T-AGYACLFIX3 (oracle changed): "the same order" is `before`'s canonical order (explicit ACEs, then inherited ones),
    and a `before` that is not already canonical must hold no allow ahead of a deny."""
    sddl_before = ("D:P" if protected else "D:") + "".join(before)
    sddl_after = ("D:PAI" if protected else "D:AI") + "".join(after)
    api = _Rec(sddl_after)
    result, reset = ab.settle_dacl(api, str(HERE), sddl_before, ab._identity(HERE))
    canonical = [a for a in before if "ID" not in _parts(a)[1]] + [
        a for a in before if "ID" in _parts(a)[1]
    ]
    kinds = [_parts(a)[0] for a in before]
    allow_then_deny = any(
        k in ("D", "OD") and any(j in ("A", "OA", "XA") for j in kinds[:i])
        for i, k in enumerate(kinds)
    )
    expected = (
        before != after
        and (canonical == before or not allow_then_deny)
        and _is_ordered_subsequence_lacking_only_removable(canonical, after)
    )
    assert reset is expected
    if reset:
        assert api.written == sddl_before
    else:
        assert result == sddl_after and api.written == ""


# ---- real Win32 (Windows only; a scratch folder under the pytest basetemp) -------------------------------------

# `AU` (Authenticated Users, Modify) keeps the scratch folder usable by the test's own user, as on the measured one
LEGACY_BEFORE = (
    f"D:(D;OICI;FA;;;S-1-5-21-1)(A;;0x100020;;;{SID})(A;;FA;;;BA)(A;;FA;;;SY)(A;OICI;0x1301bf;;;AU)"
)
# another explicit order. T-AGYACLFIX2: no inherit-only `ID` ACEs here: the scratch parent does not produce them, so
# the OS write drops them as stale and the reset would have to add an allow ACE back, which it now refuses
LEGACY_INTERLEAVED = (
    f"D:(D;OICI;FA;;;S-1-5-21-1)(A;;FA;;;BA)(A;;FA;;;SY)(A;OICI;0x1301bf;;;AU)(A;;0x100020;;;{SID})"
)
# T-ACLFLAKE: a trustee no parent can produce. `BA` was runner-dependent: under Python 3.11.9 (mkdir ignores mode
# 0o700) the scratch parent inherits the drive-root default `(A;OICIIO;GA;;;BA)`, so that ACE was real, not stale
STALE_SID = "S-1-5-21-1-2-3-9"
STALE_INHERIT_ONLY = f"(A;OICIIOID;GA;;;{STALE_SID})"
# the Windows default drive-root DACL (protected here so the scratch folder under it sees only these ACEs)
DRIVE_ROOT_DEFAULT = (
    "D:P(A;OICIIO;GA;;;CO)(A;OICIIO;GA;;;SY)(A;;FA;;;SY)(A;OICIIO;GA;;;BA)(A;;FA;;;BA)"
    "(A;OICI;0x1200a9;;;BU)(A;CIIO;DCLC;;;AU)(A;;0x1301bf;;;AU)(A;OICIIO;SDGXGWGR;;;AU)"
)


def _parent_inherits(api: Any, ws: Path) -> bool:
    """The scratch folder's parent holds an inheritable ACE (else nothing is re-inherited and the test is void)."""
    head, sep, rest = api.sddl(str(ws.parent)).partition("(")
    return any(
        {a.split(";")[1][i : i + 2] for i in range(0, len(a.split(";")[1]), 2)} & {"OI", "CI"}
        for a in rest.split("(")
        if sep and a.count(";") >= 5
    )


def _with_parent_aces(api: Any, folder: Path, base: str) -> str:
    """`base` (explicit ACEs, no `AI`) plus the inherited ACEs the OS computes from the parent for this folder, as in
    the measured T1-T11 worktrees (their `ID` ACEs are ones the parent really produces; a writer-made `ID` ACE the
    parent does not produce is dropped as stale, which the guard refuses to add back)."""
    # a scratch folder made by Python's mkdir is protected (no inheritance): enable it to read what the parent yields
    subprocess.run(["icacls", str(folder), "/inheritance:e"], check=True, capture_output=True)
    _, aces = ab._sddl_aces(api.sddl(str(folder)))
    ids = [f"({a})" for a in aces if ab._ace_inherited(a)]
    if len(ids) < 2:
        pytest.skip("the scratch parent yields fewer than two inherited ACEs for the folder")
    return base + "".join(
        ids[:-1]
    )  # the last one is missing: the restore's write adds it (the measured defect)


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
    form = _with_parent_aces(api, ws, form)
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
    form_a = _with_parent_aces(api, folder, LEGACY_INTERLEAVED)
    form_b = _with_parent_aces(api, folder, LEGACY_BEFORE)
    api.reset(str(folder), form_a)
    (folder / "sub").mkdir()
    child = api.sddl(str(folder / "sub"))
    api.reset(str(folder), form_b)
    assert api.sddl(str(folder)) == form_b and api.sddl(str(folder / "sub")) == child
    with pytest.raises(OSError, match="ConvertStringSecurityDescriptorToSecurityDescriptorW"):
        api.reset(str(folder), "not an sddl")
    assert api.sddl(str(folder)) == form_b


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL calls (the step is a no-op elsewhere)")
@pytest.mark.parametrize("drive_root", [False, True])
def test_real_stale_inherited_allow_is_refused_and_the_record_kept(
    tmp_path: Path, drive_root: bool
) -> None:
    """N222 claim 4 meets the guard: an inherited allow ACE the parent does not produce is dropped by the OS write,
    so writing it back would add an allow ACE the folder lacks. Fail closed with both SDDLs; the record stays.
    `drive_root`: the parent layout of the failing CI job (T-ACLFLAKE), inherit-only generic ACEs of a drive root."""
    api = ab.WinDacl()
    root = tmp_path
    if drive_root:
        root = tmp_path / "r"
        root.mkdir()
        api.reset(str(root), DRIVE_ROOT_DEFAULT)
    main, ws = DENY.managed(root)
    if not _parent_inherits(api, ws):
        pytest.skip("the scratch parent holds no inheritable ACE; nothing is re-inherited")
    # the precondition: the parent does not produce the stale ACE
    assert STALE_SID not in api.sddl(str(ws.parent))
    api.reset(str(ws), _with_parent_aces(api, ws, LEGACY_BEFORE) + STALE_INHERIT_ONLY)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    problems = ab.restore_turn_acl(prepared)
    assert any("differs" in p for p in problems) and DENY.wal(main, ws).exists()
    assert DENY.record(prepared)["reset"] is False and STALE_INHERIT_ONLY not in api.sddl(str(ws))
