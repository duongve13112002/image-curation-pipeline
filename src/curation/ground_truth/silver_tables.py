"""Tables of the silver-label step (G step 3, contracts/README.md "Ground truth"). Every one is Parquet.

- `teacher_answers`: one row per (image, answer order): the raw outcome of one request, kept so the labels, the gold check
  and the review export can be recomputed without a call;
- `silver_labels`: one row per (image, field) whose two answer orders agreed, with the provenance of the label (annotator,
  model identity, prompt id and hash, schema, request hashes). Written only for a teacher that passed its gold check;
- `silver_review_items`: one row per (image, field) whose two answers differed (never a label, R-007);
- `teacher_gold_check`: the one-row verdict of the gold check with the profile keys that bounded each part.
"""

from __future__ import annotations

import pyarrow as pa

STR_LIST = pa.list_(pa.string())
_S = pa.string()

ANSWERS_FILE = "teacher_answers.parquet"  # protocol-bound: file names inside a shard
LABELS_FILE = "silver_labels.parquet"
REVIEW_FILE = "silver_review_items.parquet"
CHECK_FILE = "teacher_gold_check.parquet"
RUN_FILE = "silver_run.json"

TIER_SILVER = "silver"  # protocol-bound: `labels_gt.tier` value of an AI label
ANSWER_OK = "ok"  # protocol-bound: `teacher_answers.status`
ANSWER_INVALID = "invalid"  # the answer did not follow the schema (counted, never repaired)
ANSWER_REFUSED = "refused"  # the provider declined the image
REASON_DISAGREE = "order_disagreement"  # protocol-bound: `silver_review_items.reason`

ANSWERS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keywords", STR_LIST, nullable=False),
        pa.field("order", _S, nullable=False),
        pa.field("status", _S, nullable=False),
        pa.field("answer", _S),  # the answer object as JSON text; null unless the status is ok
        pa.field("request_hash", _S),
    ]
)
LABELS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("field", _S, nullable=False),
        pa.field("value", _S, nullable=False),
        pa.field("tier", _S, nullable=False),
        pa.field("annotator", _S, nullable=False),
        pa.field("backend", _S, nullable=False),
        pa.field("provider", _S, nullable=False),
        pa.field("model_id", _S, nullable=False),
        pa.field("model_revision", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),
        pa.field("schema_id", _S, nullable=False),
        pa.field("scoring_mode", _S, nullable=False),
        pa.field("request_fingerprint", _S, nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("request_hash_forward", _S),
        pa.field("request_hash_reverse", _S),
    ]
)
REVIEW_ITEMS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keywords", STR_LIST, nullable=False),
        pa.field("field", _S, nullable=False),
        pa.field("answer_forward", _S, nullable=False),
        pa.field("answer_reverse", _S, nullable=False),
        pa.field("reason", _S, nullable=False),
        pa.field("annotator", _S, nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
    ]
)
CHECK_SCHEMA = pa.schema(
    [
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("accepted", pa.bool_(), nullable=False),
        pa.field("reason", _S, nullable=False),
        pa.field("annotator", _S, nullable=False),
        pa.field("model_id", _S, nullable=False),
        pa.field("model_revision", _S),
        pa.field("request_fingerprint", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),
        pa.field("images", pa.int64(), nullable=False),
        pa.field("pairs_valid", pa.int64(), nullable=False),
        pa.field("pairs_invalid", pa.int64(), nullable=False),
        pa.field("pairs_refused", pa.int64(), nullable=False),
        pa.field("concept_agreed", pa.int64(), nullable=False),
        pa.field("concept_yes", pa.int64(), nullable=False),
        pa.field("concept_recall", pa.float64()),
        pa.field("concept_recall_lower", pa.float64()),
        pa.field("concept_recall_upper", pa.float64()),
        pa.field("concept_disagree", pa.int64(), nullable=False),
        pa.field("concept_disagree_share", pa.float64()),
        pa.field("recall_target", pa.float64(), nullable=False),
        pa.field("review_budget_fraction", pa.float64(), nullable=False),
        pa.field("min_items_per_class", pa.int64(), nullable=False),
        pa.field("confirm", _S, nullable=False),
        pa.field("interval", _S, nullable=False),
    ]
)
