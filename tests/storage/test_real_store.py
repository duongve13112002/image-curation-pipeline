"""Real-store check of the storage layer: NOT part of the default suite (state `not_run` until the user runs it).

It talks to whatever store the named profile selects (a real S3-compatible service, or a posix folder such as an
NFS or PVC mount) and uses only keys under its own random stage name, which it deletes at the end. No test double
is involved. Run it as documented in docs/storage-backends.md (section "Running against a real store").
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

from curation.profile import load_profile
from curation.storage import Storage, StorageSettings, shard_id_for

PROFILE = os.environ.get("CURATION_REAL_STORE_PROFILE")
pytestmark = pytest.mark.skipif(
    not PROFILE,
    reason="not_run: set CURATION_REAL_STORE_PROFILE to a ready profile file to check a real store",
)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_commit_resume_two_writers_verify_and_sweep_on_the_configured_store() -> None:
    assert PROFILE is not None
    config = load_profile(PROFILE, project_root=PROJECT_ROOT)
    settings = StorageSettings.from_config(config)
    run_id = f"realcheck-{uuid.uuid4().hex[:12]}"
    stage = f"realcheck{uuid.uuid4().hex[:8]}"
    shard = shard_id_for("real", run_id)
    store = Storage.open(settings, PROJECT_ROOT, run_id)
    try:
        payload_a, payload_b = os.urandom(300_000), os.urandom(300_000)
        with store.shard_writer(stage, shard, "h", "d") as first:
            first.write_bytes("a.bin", payload_a)
        assert store.resume_check(stage, shard, "h", "d").done
        assert store.verify_shard(first.result).ok

        with store.shard_writer(stage, shard, "h", "d") as second:  # a second writer of the same shard
            second.write_bytes("a.bin", payload_b)
        winner = store.read_state(stage, shard)
        assert winner is not None and winner.attempt_id == second.attempt_id
        assert store.read_listed(winner, winner.files[0].key) == payload_b
        report = store.sweep_orphans(stage, shard)  # real clock: the first attempt is young, so it is kept
        assert not any(second.attempt_id in key for key in report.deleted)  # the named attempt never goes
        assert store.verify_shard(winner).ok
    finally:
        for prefix in ("shards", "registry/state"):
            for page in store.backend.list_pages(prefix):
                for info in page.items:
                    if stage in info.key or shard in info.key:
                        store.backend.delete(info.key)
        store.close(run_id)
        store.backend.delete(f"registry/storage/{run_id}/{store.process_id}.json")
