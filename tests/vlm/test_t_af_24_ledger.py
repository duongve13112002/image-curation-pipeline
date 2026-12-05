"""Dense shared ledger slots: labelled in-memory store and the production local backend."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_vlm_ledger import backend_of

from curation.vlm.errors import BudgetExhausted, LedgerError
from curation.vlm.ledger import CallLedger, StorageLedgerStore
from storage_helpers import storage_values


class SlotStore:
    """Test double mirroring StorageBackend.create_if_absent and Storage.stat existence semantics."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.visited = 0
        self.probes = 0

    def require_atomic_commit(self) -> None:
        pass

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key in self.objects:
            return False
        self.objects[key] = data
        return True

    def exists(self, key: str) -> bool:
        self.probes += 1
        return key in self.objects

    def read(self, key: str) -> bytes | None:
        return self.objects.get(key)

    def write_new(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def list_keys(self, prefix: str) -> Iterator[str]:
        for key in sorted(self.objects):
            if key.startswith(prefix + "/"):
                self.visited += 1
                yield key

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


def test_dense_reservations_do_not_relist_history() -> None:
    store = SlotStore()
    backend: Any = SimpleNamespace(provider="p", model_id="m", name="b", budget=100, admission_max_tries=4)
    ledger = CallLedger(store, "ledger")
    for i in range(10):
        ledger.reserve(backend, str(i), "score", 1)
    assert ledger.count(backend) == 10
    assert store.visited <= 30
    assert store.probes <= 120


@given(
    budget=st.integers(min_value=1, max_value=20),
    blocks=st.lists(
        st.tuples(st.integers(min_value=1, max_value=10), st.integers(min_value=0, max_value=10)),
        max_size=20,
    ),
)
def test_dense_serial_reservations_match_a_budget_model(budget: int, blocks: list[tuple[int, int]]) -> None:
    store = SlotStore()
    backend: Any = SimpleNamespace(provider="p", model_id="m", name="b", budget=budget, admission_max_tries=4)
    ledger = CallLedger(store, "ledger")
    spent = 0
    for request, requested_used in blocks:
        if spent == budget:
            with pytest.raises(BudgetExhausted):
                ledger.reserve(backend, "block", "score", request)
            continue
        expected_weight = min(request, budget - spent)
        admission = ledger.reserve(backend, "block", "score", request)
        assert admission.weight == expected_weight
        used = min(requested_used, expected_weight)
        ledger.refund(backend, admission, used, "release")
        spent += used
        assert ledger.count(backend) == spent


def test_published_slot_survives_writer_death(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 3)
    ledger = CallLedger(store, "ledger")
    first = ledger.admit(backend, "before-crash", "score")
    # The caller dies immediately after the atomic publication and before it sends anything.
    resumed = CallLedger(store, "ledger")
    assert resumed.admit(backend, "after-crash", "score").count == 2
    assert resumed.count(backend) == 2
    assert first.key.endswith("/admissions/0")


def test_dense_refund_is_idempotent_and_restores_only_unused_units(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 5)
    ledger = CallLedger(store, "ledger")
    admission = ledger.reserve(backend, "first", "score", 5)
    ledger.refund(backend, admission, 3, "done")
    ledger.refund(backend, admission, 3, "again")
    assert ledger.count(backend) == 3
    assert ledger.reserve(backend, "second", "score", 4).weight == 2
    with pytest.raises(BudgetExhausted):
        ledger.admit(backend, "overflow", "score")


def test_failed_refund_publication_never_undercounts(root: Path) -> None:
    class FailRefundStore(SlotStore):
        def create_if_absent(self, key: str, data: bytes) -> bool:
            if "/refunds/" in key:
                raise OSError("injected failure after refund claim")
            return super().create_if_absent(key, data)

    store = FailRefundStore()
    backend = backend_of(root, 4)
    ledger = CallLedger(store, "ledger")
    block = ledger.reserve(backend, "block", "score", 4)
    ledger.refund(backend, block, 1, "release")
    ledger.refund(backend, block, 1, "repeat")
    assert ledger.count(backend) == 4
    with pytest.raises(BudgetExhausted):
        ledger.admit(backend, "overflow", "score")


def test_legacy_records_are_carried_into_dense_slots(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 3)
    ledger = CallLedger(store, "ledger")
    store.write_new(f"{ledger.calls_prefix(backend)}/{'a' * 32}", b"{}")
    assert ledger.admit(backend, "next", "score").count == 2
    assert ledger.count(backend) == 2
    # the carried legacy base (fix round 1)
    assert any(key.endswith("/admissions/0") for key in store.objects)


def test_dense_and_legacy_serial_counts_match(root: Path) -> None:
    backend = backend_of(root, 12)
    dense_store, legacy_store = SlotStore(), SlotStore()
    dense, legacy = CallLedger(dense_store, "ledger"), CallLedger(legacy_store, "ledger")
    legacy_store.write_new(f"{legacy.calls_prefix(backend)}/{'a' * 32}", b"{}")
    dense.admit(backend, "seed", "score")
    assert dense.count(backend) == legacy.count(backend) == 1
    for units, used in ((4, 2), (3, 3), (8, 5)):
        new_block = dense.reserve(backend, "block", "score", units)
        old_block = legacy.reserve(backend, "block", "score", units)
        assert new_block.weight == old_block.weight
        dense.refund(backend, new_block, used, "release")
        legacy.refund(backend, old_block, used, "release")
        assert dense.count(backend) == legacy.count(backend)


def test_count_observes_refunds_before_admissions(root: Path) -> None:
    class InterleavedStore(SlotStore):
        hook: Any = None

        def exists(self, key: str) -> bool:
            result = super().exists(key)
            if key.endswith("/refunds/0") and self.hook is not None:
                hook, self.hook = self.hook, None
                hook()
            return result

    store = InterleavedStore()
    backend = backend_of(root, 5)
    ledger = CallLedger(store, "ledger")
    ledger.admit(backend, "seed", "score")

    def reserve_and_refund() -> None:
        block = ledger.reserve(backend, "block", "score", 2)
        ledger.refund(backend, block, 0, "release")

    store.hook = reserve_and_refund
    assert ledger.count(backend) == 3  # misses the refund, but includes its admission
    assert ledger.count(backend) == 1


def test_legacy_only_adapter_cannot_bypass_a_dense_budget(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 1)
    ledger = CallLedger(store, "ledger")
    ledger.admit(backend, "first", "score")

    class LegacyAdapter:
        require_atomic_commit = store.require_atomic_commit
        read = store.read
        write_new = store.write_new
        list_keys = store.list_keys
        delete = store.delete

    old_adapter = CallLedger(LegacyAdapter(), "ledger")
    with pytest.raises(LedgerError, match="needs atomic creation"):
        old_adapter.admit(backend, "overflow", "score")
    assert ledger.count(backend) == 1


def test_unknown_dense_format_refuses_admission(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 2)
    ledger = CallLedger(store, "ledger")
    ledger.admit(backend, "first", "score")
    marker = next(key for key in store.objects if key.endswith("/format"))
    store.objects[marker] = b"unknown"
    with pytest.raises(LedgerError, match="unknown format marker"):
        ledger.admit(backend, "second", "score")


def test_invalid_refund_total_is_refused(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 2)
    ledger = CallLedger(store, "ledger")
    first = ledger.admit(backend, "first", "score")
    ledger.refund(backend, first, 0, "release")
    refund_key = next(key for key in store.objects if key.endswith("/refunds/0"))
    store.objects[refund_key] = b'{"total": 999}'
    with pytest.raises(LedgerError, match="refunds exceed"):
        ledger.count(backend)
    with pytest.raises(LedgerError, match="refunds exceed"):
        ledger.admit(backend, "second", "score")


def test_real_local_dense_ledger_counts(root: Path, posix_store: Any) -> None:
    backend = backend_of(root, 3)
    ledger = CallLedger(StorageLedgerStore(posix_store), "t-af-24-budget")
    assert [ledger.admit(backend, str(i), "score").count for i in range(3)] == [1, 2, 3]
    assert ledger.count(backend) == 3
    with pytest.raises(BudgetExhausted):
        ledger.admit(backend, "overflow", "score")


def test_killed_local_writer_leaves_dense_slot_counted(root: Path, posix_store: Any) -> None:
    (root / "values.json").write_text(json.dumps(storage_values(root, backend="posix")), encoding="utf-8")
    tests = Path(__file__).parent.parent
    env = {
        **os.environ,
        "PYTHONPATH": str(tests.parent / "src") + os.pathsep + str(tests / "storage"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "T_AF24_CRASH_AFTER_ADMISSION": "1",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-X",
            "faulthandler",
            "-B",
            str(Path(__file__).with_name("ledger_child.py")),
            str(root),
            "1",
            "3",
        ],
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 17, result.stderr.decode(errors="replace")
    backend = backend_of(root, 3, model_id="shared-model")
    ledger = CallLedger(StorageLedgerStore(posix_store), "vlm-budget")
    assert ledger.count(backend) == 1
    assert ledger.admit(backend, "resumed", "score").count == 2
