"""T-AF-24 fix round 1 (AF24-C1, C2, C3): mixed-version fencing, one-time migration and refunds that never lose units.

A pre-dense client counts only the legacy prefix with `count_names` (HEAD source, checked by a scratch probe against
the real HEAD module); these tests use that same counting rule as the old client's view of the ledger.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from test_t_af_24_ledger import SlotStore
from test_vlm_ledger import backend_of

from curation.vlm.errors import BudgetExhausted
from curation.vlm.ledger import CallLedger, StorageLedgerStore, count_names
from storage_helpers import storage_values


def _old_client_count(store: Any, ledger: CallLedger, backend: Any) -> int:
    """What a pre-dense (HEAD) client counts: the weighted legacy names under the calls prefix."""
    return count_names(key.rsplit("/", 1)[-1] for key in store.list_keys(ledger.calls_prefix(backend)))


def test_a_pre_dense_client_sees_the_budget_spent_after_dense_selection(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 1)
    ledger = CallLedger(store, "ledger")
    ledger.admit(backend, "new-client", "score")
    # old bytes: 0 (the old client admits a second call at budget 1); now the fence counts as spent
    assert backend.budget is not None and _old_client_count(store, ledger, backend) > backend.budget


def test_legacy_history_is_listed_once_and_carried_into_dense_slots(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 200)
    ledger = CallLedger(store, "ledger")
    prefix = ledger.calls_prefix(backend)
    for i in range(127):
        store.write_new(f"{prefix}/{i:032x}", b"{}")
    store.write_new(f"{prefix}/{'e' * 32}-3", b"{}")  # a block of 3 with 1 refunded: 2 units
    store.write_new(f"{prefix}/{'e' * 32}-3-r1", b"{}")
    assert ledger.admit(backend, "first", "score").count == 127 + 2 + 1
    first = store.visited
    assert first <= 128 + 2  # one listing of the history (plus the fence)
    ledger.admit(backend, "second", "score")
    ledger.admit(backend, "third", "score")
    assert store.visited == first  # old bytes: about n keys per admission (393 for 3 admissions over 128)
    assert ledger.count(backend) == 132
    assert CallLedger(store, "ledger").reserve(backend, "rest", "score", 100).weight == 200 - 132


def test_a_legacy_admission_before_the_fence_is_carried(root: Path) -> None:
    store = SlotStore()
    backend = backend_of(root, 1)
    ledger = CallLedger(store, "ledger")
    store.write_new(f"{ledger.calls_prefix(backend)}/{'a' * 32}", b"{}")  # an old client admitted first
    with pytest.raises(BudgetExhausted):
        ledger.admit(backend, "new-client", "score")


class _RefundBarrier(SlotStore):
    """Both refunds read the same free refund slot before either publishes (a lockstep collision)."""

    def __init__(self) -> None:
        super().__init__()
        self.lock = threading.Lock()
        self.gate = threading.Barrier(2, timeout=30)

    def create_if_absent(self, key: str, data: bytes) -> bool:
        if key.endswith("/refunds/0"):
            self.gate.wait()  # both refunds read slot 0 free and try it together; one loses
        with self.lock:
            return super().create_if_absent(key, data)


def test_two_refunds_that_collide_on_one_slot_both_land(root: Path) -> None:
    import dataclasses

    store = _RefundBarrier()
    backend = dataclasses.replace(backend_of(root, 4), admission_max_tries=1)
    one, two = CallLedger(store, "ledger"), CallLedger(store, "ledger")
    blocks = [one.reserve(backend, "a", "score", 2), two.reserve(backend, "b", "score", 2)]
    threads = [
        threading.Thread(target=led.refund, args=(backend, block, 1, "end"))
        for led, block in zip((one, two), blocks, strict=True)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert one.count(backend) == 2  # old bytes: 3 (the losing refund gave up after one try)
    assert one.reserve(backend, "rest", "score", 2).weight == 2


def test_refunds_from_separate_processes_all_land(root: Path, posix_store: Any) -> None:
    children = 4
    (root / "values.json").write_text(json.dumps(storage_values(root, backend="posix")), encoding="utf-8")
    tests = Path(__file__).parent.parent
    go = root / "refund-go"
    env = {
        **os.environ,
        "PYTHONPATH": str(tests.parent / "src") + os.pathsep + str(tests / "storage"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "T_AF24_REFUND_GO": str(go),
    }
    child = str(Path(__file__).with_name("ledger_child.py"))
    procs = [
        subprocess.Popen(
            [sys.executable, "-X", "faulthandler", "-B", child, str(root), "1", str(2 * children)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for _ in range(children)
    ]
    try:
        deadline = time.monotonic() + 120
        while len(list(root.glob("refund-go.*.ready"))) < children and time.monotonic() < deadline:
            time.sleep(0.01)
        go.write_text("go", encoding="utf-8")
        outputs = [p.communicate(timeout=120) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=30)
    assert all(p.returncode == 0 for p in procs), [err.decode(errors="replace")[-400:] for _, err in outputs]
    assert [out.decode().split()[-1] for out, _ in outputs] == ["2"] * children
    backend = backend_of(root, 2 * children, model_id="shared-model")
    assert CallLedger(StorageLedgerStore(posix_store), "vlm-budget").count(backend) == children
