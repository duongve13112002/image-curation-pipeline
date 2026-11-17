"""Child process of the ledger test: opens its own Storage over the shared data root and tries to admit N calls.

Usage: ledger_child.py <project root> <attempts> <budget>. Prints the number of admissions it won on the last line; it stops only at a spent budget."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from curation.storage import Storage, StorageSettings
from curation.vlm import BudgetExhausted, LedgerError
from curation.vlm.ledger import CallLedger, StorageLedgerStore
from curation.vlm.settings import BackendSettings


def main() -> None:
    root, attempts, budget = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    values = json.loads((root / "values.json").read_text(encoding="utf-8"))
    store = Storage.open(StorageSettings.from_values(values, resume=True), root, f"child-{id(values)}")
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
        admission_max_tries=3,  # a real pause between tries (the child sleeps for real), short for the test
        admission_pause_s=0.01,
        admission_block_calls=1,
        thinking_off_wire=None,
        structured_max_tokens=1,
        sampling_fields=(),
        accepted_image_formats=("jpeg", "png"),
        capability_probe=False,
        logprobs="supported",
        budget=budget,
        budget_sentinel=None,
    )
    ledger = CallLedger(StorageLedgerStore(store), "vlm-budget")
    wins = 0
    try:
        for i in range(attempts):
            try:
                ledger.admit(backend, f"c{i}", "request")
                wins += 1
            except BudgetExhausted:  # the budget is spent (settled, see `CallLedger._admit`)
                break
            except LedgerError:  # lost to contention with room left: ask again, the next request may win
                continue
    finally:
        store.close()
    print(wins)


if __name__ == "__main__":
    main()
