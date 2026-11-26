"""Arrow schema and row type of the `vlm_calls` table (contracts/README.md). A value unknown for a row is null, never a
placeholder: an unadjudicated request has a `reason` and no probability."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

# protocol-bound: stage name and file names (`registry/state/<stage>/<shard>.json`)
STAGE = "vlm_calls"
CALLS_FILE = "vlm_calls.parquet"

# protocol-bound: `vlm_calls.request_kind`
KIND_OWN, KIND_KEYWORD, KIND_CANDIDATE = "own", "keyword", "candidate"
# protocol-bound: `vlm_calls.status`; the first four are the client's own statuses (types.py)
ST_OK, ST_REFUSED, ST_SCHEMA_INVALID, ST_NON_LETTER = (
    "ok",
    "refused",
    "schema_invalid",
    "non_letter_first_token",
)
ST_UNADJUDICATED, ST_FAILED = "unadjudicated", "failed"

# protocol-bound: `vlm_calls.reason` and stage warning codes of the S7 stage (contracts/README.md, Warnings)
LEDGER_CONTENTION = (
    "LEDGER_CONTENTION"  # the ledger could not admit the request (contention, not a spent budget)
)
BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
PROVIDER_REFUSED = "PROVIDER_REFUSED"
PROVIDER_STOPPED = "PROVIDER_STOPPED"  # a refused key (401, 402, 403): the backend stopped for the run
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"  # retries of a transient failure were spent
REQUEST_REJECTED = "REQUEST_REJECTED"  # a deterministic per-request rejection (400, 404, 413, 422, ...)
IMAGE_READ_FAILED = (
    "IMAGE_READ_FAILED"  # the original could not be read (a storage error): no call was spent, retryable
)
IMAGE_UNDECODABLE = "IMAGE_UNDECODABLE"  # the client could not decode the bytes: final, stored
CAPABILITY_MISMATCH = (
    "CAPABILITY_MISMATCH"  # the backend gave less than the profile needs: fix the profile, retryable
)
CLIENT_CONFIG = "CLIENT_CONFIG"  # a client-side configuration or credential error: fix it, retryable
MALFORMED_RESPONSE = "MALFORMED_RESPONSE"  # a malformed 2xx answer: final, stored
CLIENT_ERROR = "CLIENT_ERROR"  # any other named client error: final, stored
CALIBRATION_MISSING = "CALIBRATION_MISSING"  # no entry for exactly this key in the fitted file
# T-VLMCAL: a `collect` run keeps the raw answer only (no probability)
CALIBRATION_COLLECT = "CALIBRATION_COLLECT"
INCOMPLETE_LETTERS = "INCOMPLETE_LETTERS"
UNEXPECTED_FAILURE = "UNEXPECTED_FAILURE"

S = pa.string()
F = pa.float64()
CALLS_SCHEMA = pa.schema(
    [
        pa.field("call_id", S, nullable=False),
        pa.field("cluster_id", S, nullable=False),
        pa.field("content_id", S, nullable=False),
        pa.field("source_id", S, nullable=False),
        pa.field("relative_path", S, nullable=False),
        pa.field("request_kind", S, nullable=False),
        pa.field("concept_source_id", S, nullable=False),
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("concept_folder", S, nullable=False),
        pa.field("keyword_index", pa.int32()),  # set for a per-keyword request only
        pa.field("priority", F),
        pa.field("prompt_id", S, nullable=False),
        pa.field("provider", S),
        pa.field("model_id", S),
        pa.field("scoring_mode", S),
        pa.field("status", S, nullable=False),
        pa.field("reason", S),  # why there is no calibrated probability (null for `ok`)
        # a final provider rejection (`REQUEST_REJECTED`): the provider's error text, scrubbed and cut; else null
        pa.field("reason_detail", S),
        pa.field("retryable", pa.bool_(), nullable=False),  # a resume asks this request again
        pa.field("attempts_sent", pa.int32(), nullable=False),
        pa.field(
            "p_a", F
        ),  # first-token: the normalised probability; structured answer: the VERBAL confidence
        pa.field("p_b", F),
        pa.field("p_c", F),
        pa.field("p_d", F),
        pa.field("incomplete_letters", pa.list_(S), nullable=False),
        pa.field("raw_p_present", F),  # p_C + p_D of the answer, before calibration
        pa.field(
            "p_present", F
        ),  # calibrated; null when there is no calibration entry for the mode actually used
        pa.field(
            "verified", pa.bool_()
        ),  # per-keyword request only: p_present at or above vlm.keyword_verification.p_min
        pa.field("warnings", pa.list_(S), nullable=False),
        pa.field("request_hash", S),
        pa.field("latency_ms", F),
        # T-VLMKINDS: the answer store's key of this request (`ask_key_of`, the prompt text, the image and the role identity):
        # what "the same question" means across collection runs (the fit's merge). Null only in a row that has no request.
        pa.field("ask_key", S),
        pa.field("stage_hash", S, nullable=False),
    ]
)


@dataclass(slots=True)
class CallRow:
    call_id: str
    cluster_id: str
    content_id: str
    source_id: str
    relative_path: str
    request_kind: str
    concept_source_id: str
    concept_ordinal: int
    concept_folder: str
    keyword_index: int | None
    priority: float | None
    prompt_id: str
    status: str
    retryable: bool
    attempts_sent: int
    provider: str | None = None
    model_id: str | None = None
    scoring_mode: str | None = None
    reason: str | None = None
    reason_detail: str | None = None
    p_a: float | None = None
    p_b: float | None = None
    p_c: float | None = None
    p_d: float | None = None
    incomplete_letters: list[str] = field(default_factory=list)
    raw_p_present: float | None = None
    p_present: float | None = None
    verified: bool | None = None
    warnings: list[str] = field(default_factory=list)
    request_hash: str | None = None
    latency_ms: float | None = None
    ask_key: str | None = None


def calls_table(rows: Sequence[CallRow], stage_hash: str) -> pa.Table:
    cols: dict[str, Any] = {
        f.name: [getattr(r, f.name) for r in rows] for f in CALLS_SCHEMA if f.name != "stage_hash"
    }
    cols["stage_hash"] = [stage_hash] * len(rows)
    return pa.table({f.name: pa.array(cols[f.name], f.type) for f in CALLS_SCHEMA}, schema=CALLS_SCHEMA)


def row_of(record: dict[str, Any]) -> CallRow:
    """A `CallRow` back from a stored record (the carried rows of a resumed shard)."""
    names = {f.name for f in CALLS_SCHEMA} - {"stage_hash"}
    return CallRow(**{k: v for k, v in record.items() if k in names})
