"""The free S7 pre-count (T-KWHOLD, decision 563): how many requests a run of this profile would send, with no network
call, no key file and no ledger write: `python -m curation.vlm.precount --profile P --project-root R`.

It builds the queue exactly as `run_adjudication` does (the same routing reader, `build_queue` with the calibration probes
and `vlm.stage.request_kinds`), keys every request as S7 keys it (`ask_key_of`), and subtracts the questions the answer
store already holds (S7 never asks those again). `would_send` counts distinct questions: a retry can add attempts, so the
ledger may move by more (`vlm.backends.<n>.retries` bounds it); a question asked by two chunks is sent once.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .stage import StageInputs, ask_key_of, build_queue
from .stage_answers import AnswerStore
from .stage_settings import StageSettings


def count_requests(store: Any, settings: StageSettings, inputs: StageInputs) -> dict[str, Any]:
    """Pure reading: queue size by kind, distinct questions, already answered, and the questions a run would send."""
    tables, routing_digest = inputs.routing()
    queue = build_queue(
        settings, tables, lambda source, ordinal: len(inputs.concept(source, ordinal).text.keywords)
    )
    keys = {
        i.call_id: ask_key_of(settings, i, inputs.concept(i.concept_source_id, i.concept_ordinal))
        for i in queue
    }
    answers = AnswerStore(store)
    answers.load()
    questions = set(keys.values())
    stored = {k for k in questions if answers.get(k) is not None}
    pending = questions - stored
    send = Counter(kind for key, kind in {(keys[i.call_id], i.kind) for i in queue} if key in pending)
    retries = {name: backend.retries_max for name, backend in settings.vlm.backends.items()}
    # The budget is the hard upper bound including transient retries, field rejection retries and probe fallback.
    # retries.max alone cannot bound all those sends (client._execute and client._probe).
    budgets = [backend.budget for backend in settings.vlm.backends.values()]
    if any(budget is None for budget in budgets):
        raise ValueError("precount requires configured backend call budgets")
    attempt_bound = sum(int(budget) for budget in budgets if budget is not None) if pending else 0
    return {
        "queue_requests": len(queue),
        "queue_by_kind": dict(sorted(Counter(i.kind for i in queue).items())),
        "distinct_questions": len(questions),
        "already_answered": len(stored),
        "would_send": len(pending),
        "would_send_by_kind": dict(sorted(send.items())),
        "max_attempts_upper_bound": attempt_bound,
        "retries_max_by_backend": dict(sorted(retries.items())),
        "request_kinds": list(settings.request_kinds),
        "routing_digest": routing_digest,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="curation.vlm.precount", description=__doc__.split("\n\n")[0])
    ap.add_argument("--profile", type=Path, required=True)
    ap.add_argument("--project-root", type=Path, required=True)
    args = ap.parse_args(argv)
    from curation.cli.compose import _rep_stage_hash, s7_inputs_of
    from curation.concepts import ConceptsSettings
    from curation.fspath import resolve
    from curation.profile.load import load_profile
    from curation.router import RouterSettings
    from curation.storage import Storage, StorageSettings

    root = resolve(args.project_root)
    config = load_profile(args.profile, project_root=root, mode="route")
    router, stage = RouterSettings.from_config(config), StageSettings.from_config(config, root)
    concepts = ConceptsSettings.from_config(config)
    store = Storage.open_read_only(StorageSettings.from_config(config), root)
    try:
        _, inputs = s7_inputs_of(store, config, router, stage, concepts, _rep_stage_hash(config))
        report = count_requests(store, stage, inputs)
    finally:
        store.close()
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
