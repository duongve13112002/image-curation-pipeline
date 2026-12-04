"""User-path receipts (T-025 fix round 1 F1, decision 398): the provenance record of every verdict row that arrived through the
user folder `review/<run id>/<review.user_path.folder>/`.

`agent_reviews` and `audit_reviews` keep a `source` column, but rows stored before T-USERSRC took `source: user` from the
file's contents in an agent's path, and the import preserves stored rows. A receipt is written only by the user-folder branch
of `import_verdicts`, so a stored user row is user-path evidence exactly when it equals its receipt on every column. Separate
table: `agent_reviews`, its digest and S8 are unchanged.

Table `user_path_receipts` (stage of the same name, shard `all`): the `REVIEWS_SCHEMA` columns of the imported row, plus
`review_kind` (`review` for `agent_reviews`, `audit` for `audit_reviews`) and `file` (the user-folder key it came from).
Accumulated per (`review_kind`, `stored_key`) with the same merge rule as the tables they vouch for."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

from curation.decision.inputs import ALL, digest_parts
from curation.decision.verdicts import REVIEWS_SCHEMA, merged, parse_time, stored_key
from curation.storage import Storage, shard_id_for

STAGE = "user_path_receipts"  # protocol-bound: stage name in storage keys
FILE = "user_path_receipts.parquet"  # protocol-bound
REVIEW, AUDIT = "review", "audit"  # protocol-bound: `review_kind`
KINDS = (REVIEW, AUDIT)
SCHEMA = pa.schema(
    [
        *REVIEWS_SCHEMA,
        pa.field("review_kind", pa.string(), nullable=False),
        pa.field("file", pa.string(), nullable=False),
    ]
)
SHARD = shard_id_for(STAGE, ALL)


def read_receipts(store: Storage) -> list[dict[str, Any]]:
    """Every receipt (empty before the first user-folder import)."""
    state = store.read_state(STAGE, SHARD)
    if state is None:
        return []
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == FILE)
    rows: list[dict[str, Any]] = store.read_table(state, key).to_pylist()
    return rows


def record_receipts(store: Storage, fresh: Sequence[Mapping[str, Any]], stage_hash: str) -> bool:
    """Merge the fresh user-folder rows (each with `review_kind` and `file`) into the receipts; True when a new state was
    committed. Equal accumulated rows commit nothing (R-031)."""
    if not fresh:
        return False
    existing = read_receipts(store)
    out: list[dict[str, Any]] = []
    for kind in KINDS:
        old = [r for r in existing if r["review_kind"] == kind]
        new = [r for r in fresh if r["review_kind"] == kind]
        out.extend(merged(old, new))
    body = json.dumps(out, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    digest = digest_parts("user_path_receipts.input.v1", hashlib.sha256(body).hexdigest())
    if store.resume_check(STAGE, SHARD, stage_hash, digest).done:
        return False
    with store.shard_writer(STAGE, SHARD, stage_hash, digest) as writer:
        writer.write_parquet(FILE, pa.Table.from_pylist(out, schema=SCHEMA))
    return True


# the columns that bind a verdict: what was judged, by whom, and the batch it answers (`inputs_digest`, R1-2: the same
# answer to another batch is other evidence). Only `stage_hash` is left out: import metadata, which an older import may
# have written differently for the same verdict (a legacy row and its re-submission tie in `merged`, which keeps the
# stored row).
JUDGEMENT = tuple(n for n in REVIEWS_SCHEMA.names if n != "stage_hash")
# optional provenance that `decision/verdicts.py` `_rank` compares as `value or ""`: null and empty are one verdict there,
# so `merged` may keep either spelling; compared the same way here
OPTIONAL = ("agent", "model", "effort", "prompt_id", "reason")


def vouched(row: Mapping[str, Any], receipts: Mapping[tuple[Any, ...], Mapping[str, Any]], kind: str) -> bool:
    """Whether a stored user row equals the receipt of its slot on every judgement column (`reviewed_at` as an instant:
    two spellings of one time tie in `merged`, so the two tables may keep different ones)."""
    cid = row.get("content_id")
    if not isinstance(cid, str) or not cid:
        return False
    receipt = receipts.get((kind, *stored_key(row)))
    if receipt is None or parse_time(receipt["reviewed_at"]) != parse_time(row["reviewed_at"]):
        return False
    for name in JUDGEMENT:
        if name == "reviewed_at":
            continue
        mine, theirs = receipt[name], row[name]
        if name in OPTIONAL:
            mine, theirs = mine or "", theirs or ""
        if mine != theirs:
            return False
    return True


def by_slot(receipts: Sequence[Mapping[str, Any]]) -> dict[tuple[Any, ...], Mapping[str, Any]]:
    return {(r["review_kind"], *stored_key(r)): r for r in receipts}
