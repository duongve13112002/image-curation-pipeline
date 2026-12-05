"""T-WINERR5: the fencing-epoch floor reads custody records only, never a retired or temporary name.

`retire_record` renames a released claim to `<id>.<hex>.tmp` and then disposes of it; on Windows the name stays
listed, delete-pending, while any other handle (a sibling reader, an antivirus scan) is open, and opening it fails
with ERROR_ACCESS_DENIED for as long as that handle lives, beyond any retry budget (CI run 47485195357)."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from curation.storage import Storage
from curation.storage.authority import DIRECTORY, REVOKED
from storage_helpers import settings_of, storage_values


def test_floor_ignores_a_name_that_is_not_a_custody_record(tmp_path: Path) -> None:
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "issuer")
    try:
        owner = store.authority
        root = Path(store.backend.root)  # type: ignore[attr-defined]
        with owner.claim("prepare", "scores/a", "attempt"):
            live = owner._floor()
            assert live >= 1  # the held claim itself counts
            stray = replace(owner._new_claim("prepare", "scores/a", "attempt", 0.0), epoch=live + 99)
            stray_name = f"{'a' * 32}.{'b' * 32}.tmp"  # a retired or unpublished name
            (root / DIRECTORY / stray_name).write_bytes(stray.encode())
            assert owner._floor() == live
            revoked = root / REVOKED
            revoked.mkdir(parents=True, exist_ok=True)
            (revoked / stray_name).write_bytes(f"{live + 999}\n".encode())  # create_exclusive's temporary
            assert owner._floor() == live
            (revoked / ("c" * 32)).write_bytes(f"{live + 50}\n".encode())  # a revocation marker counts
            assert owner._floor() == live + 50
    finally:
        store.close()


@pytest.mark.skipif(sys.platform != "win32", reason="delete-pending names exist on Windows only")
def test_claim_admits_while_a_retired_record_is_delete_pending(tmp_path: Path) -> None:
    import _winapi

    winapi = cast(Any, _winapi)
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "issuer")
    held = None
    try:
        owner = store.authority
        folder = Path(store.backend.root) / DIRECTORY  # type: ignore[attr-defined]
        with owner.claim("prepare", "scores/a", "attempt"):
            (key,) = owner.held
            # another reader's handle (read sharing all, as a snapshot reader or a scanner opens it)
            path = os.fspath(folder / key.rsplit("/", 1)[-1])
            held = winapi.CreateFile(path, winapi.GENERIC_READ, 7, 0, winapi.OPEN_EXISTING, 0, 0)
        # the release retired the record: its name moved to `<id>.<hex>.tmp` and is delete-pending behind `held`
        assert [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]
        with owner.claim("prepare", "scores/b", "attempt"):
            pass
    finally:
        if held is not None:
            winapi.CloseHandle(held)
        store.close()
    assert not [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]
