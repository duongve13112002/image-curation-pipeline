"""Bounded spool cleanup; sharing errors below are labelled test doubles."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, cast

import pytest
from apply_helpers import apply_settings, apply_values

from curation.apply.errors import ApplyConfigError
from curation.apply.plan import _unlink_spool, sweep_spools
from curation.apply.settings import ApplySettings


def _sharing_error(code: int = 32) -> PermissionError:
    error = PermissionError("labelled sharing-error double")
    cast(Any, error).winerror = code
    return error


def test_transient_sharing_violation_sweeps_spool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spool = tmp_path / ".plan-spool-one.parquet"
    spool.touch()
    unlink = os.unlink
    calls = 0

    def transient(path: Any) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise _sharing_error()
        unlink(path)

    monkeypatch.setattr(os, "unlink", transient)
    assert sweep_spools(tmp_path, 1.0) == 1
    assert calls == 3 and not spool.exists()


def test_sharing_violation_expires_with_path_and_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spool = tmp_path / ".plan-spool-held.parquet"
    monkeypatch.setattr(os, "unlink", lambda _: (_ for _ in ()).throw(_sharing_error()))
    started = time.monotonic()
    with pytest.raises(PermissionError) as caught:
        _unlink_spool(spool, 0.1)
    assert 0.1 <= time.monotonic() - started < 2
    assert str(spool) == caught.value.filename and "0.1" in str(caught.value)
    assert str(caught.value).count(repr(caught.value.filename)) == 1


def test_other_permission_error_is_immediate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def fail(path: Any) -> None:
        calls.append(path)
        raise _sharing_error(5)

    monkeypatch.setattr(os, "unlink", fail)
    with pytest.raises(PermissionError):
        _unlink_spool(tmp_path / "spool", 1)
    assert len(calls) == 1


def test_spool_budget_override(root: Path) -> None:
    assert apply_settings(root, **{"apply.spool_unlink_timeout_s": 2.5}).spool_unlink_timeout_s == 2.5


@pytest.mark.parametrize("bad", [None, 0, -1, True, "1", float("inf"), float("nan")])
def test_bad_spool_budget_is_refused(root: Path, bad: Any) -> None:
    values = apply_values(root)
    if bad is None:
        del values["apply"]["spool_unlink_timeout_s"]
    else:
        values["apply"]["spool_unlink_timeout_s"] = bad
    with pytest.raises(ApplyConfigError, match="apply.spool_unlink_timeout_s"):
        ApplySettings.from_values(values, project_root=root)
