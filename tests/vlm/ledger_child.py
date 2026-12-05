"""Child process of the ledger test: opens its own Storage over the shared data root and tries to admit N calls.

Usage: ledger_child.py <project root> <attempts> <budget> [<block_calls>]. With <block_calls> the attempts draw from a
`Lease` (blocks of that many units, unused units refunded at the end), else each one is a plain `admit`. Prints the number of admissions it won on the last line; it stops only at a spent budget."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from curation.storage import Storage, StorageSettings
from curation.vlm import BudgetExhausted, LedgerError
from curation.vlm.ledger import CallLedger, Lease, StorageLedgerStore
from curation.vlm.settings import BackendSettings


def main() -> None:
    root, attempts, budget = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    block = int(sys.argv[4]) if len(sys.argv) > 4 else None
    values = json.loads((root / "values.json").read_text(encoding="utf-8"))
    store = Storage.open(
        StorageSettings.from_values(values, teardown_timeout_s=5, resume=True), root, f"child-{id(values)}"
    )
    backend = BackendSettings(
        name="main",
        provider="openai_compatible",
        base_urls=(),
        dialect="llama_server",
        api_key_file=None,
        model_id="shared-model",
        model_revision="r",
        extra_headers={},
        extra_body={},
        max_concurrency=1,
        timeout_s=1.0,
        retries_max=0,
        backoff_s=0.0,
        retry_429_without_retry_after=True,
        max_retry_after_s=30.0,
        jitter=0.0,
        backoff_shape="linear",
        # More tries than racing children (up to 4 in these tests): with 3, the unluckiest child of a 4-way
        # race could lose every try although room remained (T-AF-24 delta review 2); the pause is real but short.
        admission_max_tries=8,
        admission_pause_s=0.01,
        admission_block_calls=block or 1,
        thinking_off_wire=None,
        structured_max_tokens=1,
        sampling_fields=(),
        accepted_image_formats=("jpeg", "png"),
        capability_probe=False,
        logprobs="supported",
        budget=budget,
        budget_sentinel=None,
        max_request_image_bytes=1_000_000,
    )
    ledger = CallLedger(StorageLedgerStore(store), "vlm-budget")
    go = os.environ.get("T_AF24_REFUND_GO")
    if go:  # refund race (T-AF-24 fix round 1): reserve 2, signal ready, refund 1 when every child is ready
        admission = ledger.reserve(backend, "refund-race", "request", 2)
        Path(f"{go}.{os.getpid()}.ready").write_text("1", encoding="utf-8")
        deadline = time.monotonic() + 60
        while not Path(go).exists() and time.monotonic() < deadline:
            time.sleep(0.002)
        ledger.refund(backend, admission, 1, "end")
        store.close()
        print(admission.weight)
        return
    lease = None if block is None else Lease(ledger, backend)
    wins = 0
    try:
        for i in range(attempts):
            try:
                if lease is None:
                    ledger.admit(backend, f"c{i}", "request")
                else:
                    lease.draw(f"c{i}", "request")
                wins += 1
                if os.environ.get("T_AF24_CRASH_AFTER_ADMISSION") == "1":
                    os._exit(17)
            except BudgetExhausted:  # the budget is spent (settled, see `CallLedger._admit`)
                break
            except LedgerError:  # lost to contention with room left: ask again, the next request may win
                continue
    finally:
        if lease is not None:
            lease.release("end")
        store.close()
    print(wins)


if __name__ == "__main__":
    main()
