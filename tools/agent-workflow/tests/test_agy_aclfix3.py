"""T-AGYACLFIX3: the first turn on a fresh `git worktree add` folder failed "workspace ACL differs after the turn".

Root cause (source and the measured pair below): the fresh folder's DACL lists explicit and inherited ACEs
interleaved; the grant removal's `SetNamedSecurityInfoW` write re-inherits and the OS lists the explicit ACEs first,
then the inherited ones. `reset_is_exact` matched `before` in its own order, so the third ACE refused the reset. It now
matches `before`'s canonical order, and then requires a deny-first `before` (no allow can win over a deny).

TEST DOUBLES (labelled): `LegacyDacl` and `_Rec` of `test_agy_aclfix.py`. The property test models Windows access
checks on the six-field ACE strings only (no generic-right mapping, no object ACEs, no conditions).
"""

from __future__ import annotations

import importlib.util
import itertools
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, note
from hypothesis import strategies as st

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


BASE = _load("t_aclfix3_base", HERE / "test_agy_aclfix.py")
ab, DENY = BASE.ab, BASE.DENY

U = "S-1-5-21-1-1006"  # sanitized stand-in for the measured user SID
# the measured pair (worker t023fix1, worktree `.tmp/worktrees/t023fix`, 29/11), SID sanitized, otherwise verbatim
MEASURED_BEFORE = (
    f"D:(D;OICI;FA;;;{U})(A;;FA;;;BA)(A;OICIIOID;GA;;;BA)(A;;FA;;;SY)(A;OICIIOID;GA;;;SY)(A;;0x1301bf;;;AU)"
    "(A;OICIIOID;SDGXGWGR;;;AU)(A;;0x1200a9;;;BU)(A;OICIIOID;GXGR;;;BU)"
)
MEASURED_AFTER = (
    f"D:AI(D;OICI;FA;;;{U})(A;;FA;;;BA)(A;;FA;;;SY)(A;;0x1301bf;;;AU)(A;;0x1200a9;;;BU)(D;OICIID;FA;;;{U})"
    "(A;ID;FA;;;BA)(A;OICIIOID;GA;;;BA)(A;ID;FA;;;SY)(A;OICIIOID;GA;;;SY)(A;ID;0x1301bf;;;AU)"
    "(A;OICIIOID;SDGXGWGR;;;AU)(A;ID;0x1200a9;;;BU)(A;OICIIOID;GXGR;;;BU)"
)


def test_the_measured_pair_is_reset_and_ends_equal() -> None:
    assert not ab.dacl_equal(MEASURED_BEFORE, MEASURED_AFTER)
    assert ab.reset_is_exact(MEASURED_BEFORE, MEASURED_AFTER)
    api = BASE._Rec(MEASURED_AFTER)
    result, reset = ab.settle_dacl(api, str(HERE), MEASURED_BEFORE, ab._identity(HERE))
    assert reset and api.written == MEASURED_BEFORE and result == MEASURED_BEFORE
    assert ab.dacl_equal(MEASURED_BEFORE, result)


def test_the_measured_shape_restores_through_the_turn_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The turn-end caller (`restore_turn_acl`) on an interleaved before DACL; the double canonicalises on removal."""
    aces = ["(" + a + ")" for a in ab._sddl_aces(MEASURED_BEFORE)[1]]
    double = BASE.LegacyDacl(aces, re_inherited=[f"(D;OICIID;FA;;;{U})", "(A;ID;FA;;;BA)"])
    monkeypatch.setattr(ab, "dacl_api", lambda: double)
    monkeypatch.setattr(ab, "windows_host", lambda: True)
    main, ws = DENY.managed(tmp_path)
    prepared = DENY.turn(tmp_path, ws)
    ab.grant_turn_acl(prepared, DENY.worker(ws), main, DENY.CFG)
    assert ab.restore_turn_acl(prepared) == []
    assert double.sddl("") == MEASURED_BEFORE and "reset" in double.calls
    assert DENY.record(prepared)["outcome"] == "restored" and not DENY.wal(main, ws).exists()


_aces_a = ["(" + a + ")" for a in ab._sddl_aces(MEASURED_AFTER)[1]]


def _after(aces: list[str]) -> str:
    return "D:AI" + "".join(aces)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # a non-canonical before with an allow ahead of the deny (only the deny-first check refuses it)
        (MEASURED_BEFORE.replace("D:", "D:(A;;FA;;;WD)", 1), _after(["(A;;FA;;;WD)"] + _aces_a)),
        (
            "D:(A;OICIIOID;GA;;;BA)(D;OICI;FA;;;WD)(A;;FA;;;BA)",
            "D:AI(D;OICI;FA;;;WD)(A;;FA;;;BA)(A;OICIIOID;GA;;;BA)",
        ),
        # an after with an extra explicit allow
        (MEASURED_BEFORE, _after(_aces_a[:2] + ["(A;;FA;;;WD)"] + _aces_a[2:])),
        # a dropped deny: the folder lost the explicit deny `before` holds (writing it back adds a deny: refused too)
        (MEASURED_BEFORE, _after(_aces_a[1:])),
        # a deny of after missing from before: no explicit twin
        (MEASURED_BEFORE, _after(_aces_a + ["(D;OICIID;FA;;;WD)"])),
        (MEASURED_BEFORE.replace(f"(D;OICI;FA;;;{U})", ""), MEASURED_AFTER),
        # the explicit ACEs reordered, and an ACE type that is neither allow nor deny in a reordered before
        (MEASURED_BEFORE, _after([_aces_a[0], _aces_a[2], _aces_a[1]] + _aces_a[3:])),
        (
            "D:(AU;SA;FA;;;WD)(A;ID;FA;;;BA)(A;;FA;;;SY)",
            "D:AI(AU;SA;FA;;;WD)(A;;FA;;;SY)(A;ID;FA;;;BA)",
        ),
    ],
)
def test_unsafe_pairs_are_refused_and_fail_loudly(before: str, after: str) -> None:
    assert not ab.reset_is_exact(before, after)
    api = BASE._Rec(after)
    result, reset = ab.settle_dacl(api, str(HERE), before, ab._identity(HERE))
    assert (
        not reset and api.written == "" and result == after
    )  # the caller reports both SDDL strings


# ---- property: an accepted reset never grants a trustee a right `after` lacks ---------------------------------

_TRUSTEES = ("BA", "WD", "AU")
_FLAGS = ("OI", "CI", "IO", "ID")
_BITS = {"FA": 0x1F01FF, "GA": 1 << 28, "GR": 1 << 31, "GX": 1 << 29, "GW": 1 << 30, "SD": 1 << 16}


@st.composite
def _ace(draw: st.DrawFn) -> str:
    kind = draw(st.sampled_from(("A", "D")))
    flags = "".join(f for f in _FLAGS if draw(st.booleans()))
    rights = draw(st.sampled_from(("FA", "GA", "GR", "GXGR", "0x1", "0x1200a9", "0x1301bf")))
    return f"({kind};{flags};{rights};;;{draw(st.sampled_from(_TRUSTEES))})"


def _mask(rights: str) -> int:
    if rights.startswith("0x"):
        return int(rights, 16)
    out = 0
    for i in range(0, len(rights), 2):
        out |= _BITS[rights[i : i + 2]]
    return out


def _granted(aces: list[str], token: frozenset[str], view: str) -> int:
    """Windows access-check order on the object itself (`IO` ACEs skipped) or on a new child (only `OI`/`CI` ACEs):
    the first ACE that decides a bit wins."""
    granted = denied = 0
    for ace in aces:
        kind, flags, rights, _, _, trustee = ace.strip("()").split(";")
        tokens = {flags[i : i + 2] for i in range(0, len(flags), 2)}
        if trustee not in token or (view == "object" and "IO" in tokens):
            continue
        if view == "child" and not tokens & {"OI", "CI"}:
            continue
        if kind == "D":
            denied |= _mask(rights) & ~granted
        else:
            granted |= _mask(rights) & ~denied
    return granted


_TOKENS = [frozenset(c) for n in range(1, 4) for c in itertools.combinations(_TRUSTEES, n)]


@given(after=st.lists(_ace(), max_size=7), data=st.data())
def test_an_accepted_reset_never_grants_a_right_after_lacks(
    after: list[str], data: st.DataObject
) -> None:
    # `before`: a permutation of a sub-multiset of `after` (the accepted shapes) plus a few random ACEs
    kept = [a for a in after if data.draw(st.booleans())]
    before = data.draw(st.permutations(kept)) + data.draw(st.lists(_ace(), max_size=2))
    before = data.draw(st.permutations(before))
    if not ab.reset_is_exact("D:" + "".join(before), "D:AI" + "".join(after)):
        return
    note(f"accepted before={before} after={after}")
    for token in _TOKENS:
        for view in ("object", "child"):
            extra = _granted(before, token, view) & ~_granted(after, token, view)
            assert extra == 0, (token, view, hex(extra))
