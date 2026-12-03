"""F-011, R-031: healthy writers with separate scratch roots must be admitted."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
from curation.storage import Storage
from curation.storage.authority import CustodyRegistry
from storage_helpers import settings_of, storage_values


def test_live_claim_with_separate_scratch(tmp_path: Path) -> None:
    settings = settings_of(storage_values(tmp_path))
    store = Storage.open(settings, tmp_path, "owner")
    try:
        owner = store.authority
        observer = CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "other-scratch", lease=3600)
        with owner.claim("prepare", "registry/state/S2/shard.json", "a" * 32):
            observer.admit()
    finally:
        store.close()
