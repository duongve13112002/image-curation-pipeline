"""The scoring mode(s) a role's answers will carry, decided before any answer exists (T-VLMKINDS fix round 2, F4).

One pure function (`vlm/answer_modes.py`) serves the client's initial plan and the S7 start check, so a first-token role on a
backend with `logprobs: unsupported` (always answered in `structured_answer`) starts on a file that holds only that mode, with
no change of the role's mode and so no change of any ask_key. Loopback TEST DOUBLE backend and the identity calibration
double of `s7s_helpers`."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import (
    OK,
    S7Inputs,
    calls,
    s7s_bind,
    s7s_calibration_doc,
    s7s_write_calibration,
    settings_for,
    uncertain,
)

from curation.storage import Storage
from curation.vlm.answer_modes import expected_answer_modes
from curation.vlm.settings import LOGPROBS_SUPPORT, MODES
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_calibration import CalibrationError
from doubles import STRUCTURED_OK, Double, Reply, openai_reply

FIRST, STRUCT, GEN = "score_first_token", "structured_answer", "generate"
UNSUPPORTED = {"vlm.backends.main.logprobs": "unsupported"}
SUPPORTED = {"vlm.backends.main.logprobs": "supported"}
PROBE = {"vlm.backends.main.logprobs": "probe", "vlm.backends.main.capability_probe": True}

# ---- the pure rule ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role_mode", "adapter_logprobs", "backend", "expected"),
    [
        (FIRST, True, "supported", (FIRST,)),
        (FIRST, True, "unsupported", (STRUCT,)),
        (FIRST, True, "probe", (FIRST, STRUCT)),  # the first request finds out; either entry will be needed
        (FIRST, False, "supported", (STRUCT,)),  # an API without token logprobs (anthropic) decides alone
        (FIRST, False, "unsupported", (STRUCT,)),
        (FIRST, False, "probe", (STRUCT,)),
        (STRUCT, True, "supported", (STRUCT,)),
        (STRUCT, True, "unsupported", (STRUCT,)),
        (STRUCT, True, "probe", (STRUCT,)),
        (GEN, True, "supported", (GEN,)),
        (GEN, False, "unsupported", (GEN,)),
        (GEN, True, "probe", (GEN,)),
    ],
)
def test_expected_answer_modes_table(
    role_mode: str, adapter_logprobs: bool, backend: str, expected: tuple[str, ...]
) -> None:
    assert expected_answer_modes(role_mode, adapter_logprobs, backend) == expected


def test_an_unknown_backend_logprobs_value_is_refused() -> None:
    with pytest.raises(ValueError, match="not one of"):
        expected_answer_modes(FIRST, True, "maybe")


@given(st.sampled_from(MODES), st.booleans(), st.sampled_from(LOGPROBS_SUPPORT))
def test_expected_answer_modes_property(role_mode: str, adapter_logprobs: bool, backend: str) -> None:
    modes = expected_answer_modes(role_mode, adapter_logprobs, backend)
    assert modes and len(set(modes)) == len(modes)
    assert set(modes) <= {role_mode, STRUCT}  # never a mode the role cannot be answered in
    if role_mode != FIRST:
        assert modes == (role_mode,)  # only a first-token role can fall back
    if role_mode == FIRST and (not adapter_logprobs or backend == "unsupported"):
        assert modes == (STRUCT,)  # statically known: one mode, no call spent to find out


# ---- the S7 start check follows it (the reviewer's probe, made a test) ---------------------------------------------------


def _file(store: Storage, s: Any, *modes: str) -> Any:
    """Write the double for `modes` and return `s` bound to its digest (T-VLMCAL: the profile names the file's digest)."""
    doc = s7s_calibration_doc(s, modes=modes)
    s7s_write_calibration(store, doc)
    return s7s_bind(s, doc)


def test_unsupported_a_file_with_only_the_structured_mode_starts_and_maps_every_row(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(
        lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK))
    )  # a model that returns no logprobs
    s = settings_for(root, posix_store, d, calibrate=False, over=UNSUPPORTED)
    s = _file(posix_store, s, STRUCT)
    run_adjudication(posix_store, s, S7Inputs(uncertain(2)))
    rows = calls(posix_store)
    assert rows and d.count > 0
    assert {r["scoring_mode"] for r in rows} == {STRUCT}
    assert all(r["p_present"] is not None for r in rows)  # mapped by the structured entry


def test_unsupported_a_file_with_only_the_configured_mode_is_refused_before_any_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False, over=UNSUPPORTED)
    _file(posix_store, s, FIRST)  # an entry for a mode this backend can never produce
    with pytest.raises(CalibrationError, match="no entry for the 'own' requests"):
        run_adjudication(posix_store, s, S7Inputs(uncertain(2)))
    assert d.count == 0


def test_supported_the_first_token_file_starts_and_the_structured_only_file_is_refused(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False, over=SUPPORTED)
    s = _file(posix_store, s, FIRST)
    run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    assert {r["scoring_mode"] for r in calls(posix_store)} == {FIRST}
    d2 = make_double(OK)
    s2 = settings_for(root, posix_store, d2, calibrate=False, over=SUPPORTED)
    s2 = _file(posix_store, s2, STRUCT)  # `supported` never answers in the structured mode
    with pytest.raises(CalibrationError, match="no entry for the 'own' requests"):
        run_adjudication(posix_store, s2, S7Inputs(uncertain(1, start=5)))
    assert d2.count == 0


@pytest.mark.parametrize("mode", [FIRST, STRUCT])
def test_probe_under_adjudicate_needs_both_modes_to_start(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], mode: str
) -> None:
    # T-VLMCAL F5: a probe backend may answer in either mode, so an adjudicating run needs an exact entry for each (was:
    # either one was enough, and the other mode's answers came back CALIBRATION_MISSING)
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False, over=PROBE)
    one = _file(posix_store, s, mode)
    missing = STRUCT if mode == FIRST else FIRST
    with pytest.raises(CalibrationError, match=f"'{missing}'.*each needs its entry under adjudicate"):
        run_adjudication(posix_store, one, S7Inputs(uncertain(1)))
    assert d.count == 0
    both = _file(posix_store, s, FIRST, STRUCT)
    run_adjudication(posix_store, both, S7Inputs(uncertain(1)))  # no CalibrationError at the start
    assert d.count > 0


def test_probe_a_file_without_either_mode_is_refused_and_names_both(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False, over=PROBE)
    _file(posix_store, s, GEN)  # entries exist, none in a mode this role can be answered in
    with pytest.raises(CalibrationError, match=f"{FIRST}, {STRUCT}"):
        run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    assert d.count == 0


# ---- the ask_key is not changed by the fix -------------------------------------------------------------------------------

# Pinned from the code at 3eb4f45 (before the fix) by `.tmp/f2/pin.py`: the stored ask_key of the two uncertain clusters.
PINNED_ASK_KEYS = {
    "unsupported": (
        "sha256:23fa9d5be0b0ba13615dc8c0f5fbb6a473d2414f819ae7a332a18ef38709d405",
        "sha256:8b5ee33127830cf6c95a33947014a6c924c47ac1b2bef75395fca3ee2872dbc5",
    ),
    "supported": (
        "sha256:5b6a6d5ac88e8736d675f9ca87e1ab109035bc013d0d0d2843740ffbdc3ccbaf",
        "sha256:933975e2a68ad5f682a1d99611d88addc0cc01c37809d454f3fad4a3f76bd70f",
    ),
}


@pytest.mark.parametrize(("name", "over"), [("unsupported", UNSUPPORTED), ("supported", SUPPORTED)])
def test_the_stored_ask_keys_equal_the_ones_pinned_before_the_fix(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], name: str, over: dict[str, Any]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over=over)  # helper writes both modes
    run_adjudication(posix_store, s, S7Inputs(uncertain(2)))
    keys = sorted(r["ask_key"] for r in calls(posix_store))
    assert tuple(keys) == tuple(sorted(PINNED_ASK_KEYS[name]))
