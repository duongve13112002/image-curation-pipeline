"""The durable answer store of S7 (stage `vlm_answers`): every final answer of the backend, written as soon as its wave
returns and keyed by exactly what the request asks.

Why it exists. A paid answer must never be lost or bought twice: the ledger has no refunds and no idempotency by request id,
so an answer that reached the process but not the disk is a lost call. The `vlm_calls` table is a *view* of this store: the
raw answer (the letter probabilities or the verbal confidences, the status, the scoring mode, the request hash) is stored,
and the calibration and the keyword limit are applied when a row is built, so a refit, a new `p_min`, another chunk size or
a new S6 attempt rebuilds the view without a call.

The key (`ask_key`) holds the prompt text, the image identity (`content_id`) and its preparation (`vlm.image_max_side`,
`vlm.image_resample`, the original as source, decision 89), and the role and backend identity (model id and revision,
dialect, `extra_body`, thinking-off wire, `capability_probe`, `logprobs` support, `structured_max_tokens`, mode, sampling,
`max_tokens`, logprobs, reasoning, output).
It does not hold endpoints, concurrency, timeouts, retries or the budget (how fast or how much, never what an answer
means) or anything that only interprets an answer.

Layout. One shard per wave of requests (`shard_id_for("vlm_answers", n)`, n counting up from 0), one Parquet file, one
writer per shard (decision 92; the stage is the single owner of the numbering on a data root, and a collision can only
replace one wave, it never changes an earlier one). Only final outcomes are stored: an answer, a refusal, a schema or
letter failure, a deterministic rejection, a malformed answer, an undecodable image. A retryable outcome (contention, a
spent budget, an unavailable backend, a stop) has no answer and is asked again on a resume."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .stage_tables import F, S

STAGE = "vlm_answers"  # protocol-bound: stage name
ANSWERS_FILE = "answers.parquet"
LAYOUT = (
    "vlm_answers.v3"  # protocol-bound: bump when a column or the key's meaning changes; enters the shard hash
)

ANSWER_SCHEMA = pa.schema(
    [
        pa.field("ask_key", S, nullable=False),
        pa.field("status", S, nullable=False),  # the client's status, or `failed`
        pa.field("reason", S),  # for `failed`: the fixed reason code
        # for a final provider rejection: the provider's own error text, scrubbed of the key and cut to
        # `ERROR_TEXT_CHARS` (it may echo request text; never a key or a header); null otherwise
        pa.field("reason_detail", S),
        pa.field("provider", S),
        pa.field("model_id", S),
        pa.field("scoring_mode", S),
        pa.field(
            "p_a", F
        ),  # first-token: the normalised probability; structured answer: the verbal confidence
        pa.field("p_b", F),
        pa.field("p_c", F),
        pa.field("p_d", F),
        pa.field("incomplete_letters", pa.list_(S), nullable=False),
        pa.field("warnings", pa.list_(S), nullable=False),  # the client's warnings of this request
        pa.field("request_hash", S),
        pa.field("latency_ms", F),
        pa.field("attempts_sent", pa.int32(), nullable=False),
        # the provider's documented usage counts of the final attempt (N127, N128, N185), verbatim; null when the
        # provider sent none, or for an outcome with no response (a rejection, an undecodable image). Whether the
        # output count already holds the thinking tokens depends on the provider (see `TokenUsage`).
        pa.field("usage_input_tokens", pa.int64()),
        pa.field("usage_output_tokens", pa.int64()),
        pa.field("usage_thinking_tokens", pa.int64()),
    ]
)


@dataclass(frozen=True, slots=True)
class Answer:
    ask_key: str
    status: str
    attempts_sent: int
    reason: str | None = None
    reason_detail: str | None = None
    provider: str | None = None
    model_id: str | None = None
    scoring_mode: str | None = None
    p_a: float | None = None
    p_b: float | None = None
    p_c: float | None = None
    p_d: float | None = None
    incomplete_letters: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    request_hash: str | None = None
    latency_ms: float | None = None
    usage_input_tokens: int | None = None
    usage_output_tokens: int | None = None
    usage_thinking_tokens: int | None = None


def answers_table(answers: Sequence[Answer]) -> pa.Table:
    cols: dict[str, list[Any]] = {f.name: [] for f in ANSWER_SCHEMA}
    for a in answers:
        for name in cols:
            value = getattr(a, name)
            cols[name].append(list(value) if isinstance(value, tuple) else value)
    return pa.table({f.name: pa.array(cols[f.name], f.type) for f in ANSWER_SCHEMA}, schema=ANSWER_SCHEMA)


def answer_of(record: dict[str, Any]) -> Answer:
    values = {f.name: record[f.name] for f in ANSWER_SCHEMA}
    values["incomplete_letters"] = tuple(values["incomplete_letters"])
    values["warnings"] = tuple(values["warnings"])
    return Answer(**values)


def _shard(n: int) -> str:
    return shard_id_for(STAGE, str(n))


@dataclass(slots=True)
class AnswerStore:
    """Read once, then appended wave by wave by the one writer of the stage."""

    store: Storage
    answers: dict[str, Answer] = field(default_factory=dict)
    next_shard: int = 0
    loaded: bool = False

    def load(self) -> None:
        if self.loaded:
            return
        states: list[ShardState] = []
        while (state := self.store.read_state(STAGE, _shard(len(states)))) is not None:
            states.append(state)
        self.next_shard = len(states)

        def read(state: Any) -> list[dict[str, Any]]:
            key = next(f.key for f in state.files if f.key.rpartition("/")[2] == ANSWERS_FILE)
            rows: list[dict[str, Any]] = self.store.read_table(state, key).to_pylist()
            return rows

        for state, rows in zip(states, self.store.map_reads(read, states), strict=True):
            if state.stage_hash != LAYOUT:
                continue  # written by another layout: never read as this one (the numbering still moves past it)
            for record in rows:
                answer = answer_of(record)
                self.answers.setdefault(answer.ask_key, answer)
        self.loaded = True

    def get(self, ask_key: str) -> Answer | None:
        return self.answers.get(ask_key)

    def put(self, wave: Sequence[Answer]) -> None:
        """Commit one wave as one shard (state file last). A key already stored keeps its first answer."""
        fresh = [a for a in wave if a.ask_key not in self.answers]
        if not fresh:
            return
        from curation.router.inputs import digest_parts

        digest = digest_parts(LAYOUT, *(a.ask_key for a in fresh))
        with self.store.shard_writer(STAGE, _shard(self.next_shard), LAYOUT, digest) as writer:
            writer.write_parquet(ANSWERS_FILE, answers_table(fresh))
        self.next_shard += 1
        for a in fresh:
            self.answers[a.ask_key] = a
