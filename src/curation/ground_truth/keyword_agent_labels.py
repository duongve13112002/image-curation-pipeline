"""Agent keyword-visibility labels (T-022d, decision 182, R-007): the judgments of a keyword run become a label table kept apart
from gold. Gold is unchanged; the router fit joins these labels explicitly (`fit --keyword-labels RUN`) and nowhere else.

Resolution per (image, keyword), from the judgment files of the run: fewer judges than `review.keyword_judge.min_judges` answered
-> excluded `not_judged`; any judge `unsure` -> excluded `unsure`; judges named different values -> excluded `judges_disagree`;
all the same `visible` or `not_visible` -> a label. Every refusal names the file (a judgment is evidence: never repaired).
The committed shard stage `keyword_judge` is idempotent per (run, format, schema, `min_judges`, the digest of the files).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.review.export import numbered, read_parquet, review_prefix
from curation.storage import Storage, shard_id_for

from .build import listed_key, read_rows
from .errors import SameFamilyError, SilverError
from .keyword_judge import (
    JUDGMENT_SCHEMA,
    NOT_VISIBLE,
    SCHEMA_ID,
    UNSURE,
    VALUES,
    VISIBLE,
    agent_key,
    judgment_files,
)
from .keyword_review import KEYWORD_BATCH_FILE
from .silver import _check_run_id, family_of

STAGE = "keyword_judge"  # protocol-bound: the stage name in storage keys and state files
LABELS_FILE = "keyword_agent_labels.parquet"  # protocol-bound: file names inside the shard
EXCLUDED_FILE = "keyword_agent_excluded.parquet"
RUN_FILE = "keyword_agent_run.json"
FORMAT_VERSION = (
    "keyword_agent_labels.v1"  # protocol-bound: a changed layout is a new version and recomputes the shard
)
REASON_UNSURE = "unsure"  # protocol-bound: `keyword_agent_excluded.reason`
REASON_DISAGREE = "judges_disagree"
REASON_NOT_JUDGED = "not_judged"

_S = pa.string()
JUDGE = pa.struct(
    [
        pa.field("agent", _S, nullable=False),
        pa.field("model", _S, nullable=False),
        pa.field("effort", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),
    ]
)
ANSWER = pa.struct([pa.field("agent", _S, nullable=False), pa.field("value", _S, nullable=False)])
KEYWORD_LABELS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keyword_index", pa.int32(), nullable=False),
        pa.field("keyword", _S, nullable=False),
        pa.field("value", _S, nullable=False),  # visible | not_visible
        pa.field("keyword_run_id", _S, nullable=False),
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),
        pa.field("sheet_file", _S, nullable=False),
        pa.field("judges", pa.list_(JUDGE), nullable=False),
        pa.field("schema_id", _S, nullable=False),
    ]
)
KEYWORD_EXCLUDED_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keyword_index", pa.int32(), nullable=False),
        pa.field("keyword", _S, nullable=False),
        pa.field("reason", _S, nullable=False),  # unsure | judges_disagree | not_judged
        pa.field("keyword_run_id", _S, nullable=False),
        pa.field("answers", pa.list_(ANSWER), nullable=False),
    ]
)


@dataclass(slots=True)
class KeywordImportReport:
    run_id: str
    batches: int = 0
    judgment_files: int = 0
    judgments: int = 0
    labels: int = 0
    labels_by_value: dict[str, int] = field(default_factory=dict)
    excluded: dict[str, int] = field(default_factory=dict)  # reason -> keyword questions
    judges: list[str] = field(default_factory=list)
    min_judges: int = 0
    resumed: bool = False


@dataclass(frozen=True)
class KeywordLabels:
    run_id: str
    labels: list[dict[str, Any]]
    excluded: list[dict[str, Any]]
    record: dict[str, Any]


def _digest(*parts: Any) -> str:
    return (
        "sha256:"
        + hashlib.sha256(
            json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()
        ).hexdigest()
    )


def _final_shard(run_id: str) -> str:
    return shard_id_for("final", run_id)


def _table(rows: Sequence[Mapping[str, Any]], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist([dict(r) for r in rows], schema=schema)


def resolve(values: Sequence[str], min_judges: int) -> str | None:
    """Why a keyword gets no label from the values the judges gave it, or None when it gets one: fewer judges than
    `min_judges` -> `not_judged`; any `unsure` -> `unsure`; two different values -> `judges_disagree`."""
    if len(values) < min_judges:
        return REASON_NOT_JUDGED
    if UNSURE in values:
        return REASON_UNSURE
    if len(set(values)) > 1:
        return REASON_DISAGREE
    return None


def _batches(store: Storage, prefix: str) -> tuple[dict[tuple[str, str, int], dict[str, Any]], int]:
    """(expected, batch count): every (source, path, keyword index) the keyword batches ask about, with its batch, sheet, split,
    keyword text and the agents barred from judging it."""
    held = numbered(store, prefix, KEYWORD_BATCH_FILE)
    if not held:
        raise SilverError(f"{prefix}: no keyword batch: export the keyword review first (`keyword-export`)")
    expected: dict[tuple[str, str, int], dict[str, Any]] = {}
    for n, key in sorted(held.items()):
        for row in read_parquet(store, key).to_pylist():
            for k, word in enumerate(row["keywords"]):
                expected[(row["source_id"], row["relative_path"], k)] = {
                    "number": n,
                    "batch_id": row["batch_id"],
                    "sheet_index": row["sheet_index"],
                    "split": row["split"],
                    "sheet_file": row["sheet_file"],
                    "keyword_run_id": row["keyword_run_id"],
                    "keyword": word,
                    "barred": frozenset(row["exclude_agents"]),
                }
    return expected, len(held)


def _check_judgments(
    name: str, n: int, tag: str, table: pa.Table, expected: Mapping[tuple[str, str, int], Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The rows of one judgment file after every check; a refusal names the file."""
    if not table.schema.equals(JUDGMENT_SCHEMA, check_metadata=False):
        raise SilverError(f"{name}: the columns are not the contract's ({', '.join(table.schema.names)})")
    rows: list[dict[str, Any]] = table.to_pylist()
    wanted = {k for k, e in expected.items() if e["number"] == n}
    seen: set[tuple[str, str, int]] = set()
    agents = {r["agent"] for r in rows}
    if len(agents) != 1 or agent_key(next(iter(agents), "")) != tag:
        raise SilverError(f"{name}: the file name does not name the one agent of its rows ({sorted(agents)})")
    for r in rows:
        k = (r["source_id"], r["relative_path"], r["keyword_index"])
        e = expected.get(k)
        if e is None or e["number"] != n:
            raise SilverError(f"{name}: {k} is not an image and keyword of batch {n}")
        if k in seen:
            raise SilverError(f"{name}: {k} is judged twice")
        seen.add(k)
        if (
            r["batch_id"],
            r["sheet_index"],
            r["split"],
            r["sheet_file"],
            r["keyword_run_id"],
            r["keyword"],
        ) != (
            e["batch_id"],
            e["sheet_index"],
            e["split"],
            e["sheet_file"],
            e["keyword_run_id"],
            e["keyword"],
        ):
            raise SilverError(f"{name}: {k} does not carry its batch row's sheet, split, run or keyword text")
        if r["agent"] in e["barred"]:
            raise SilverError(f"{name}: agent {r['agent']!r} is in the exclude_agents of {k} (R-007)")
        if r["schema_id"] != SCHEMA_ID:
            raise SilverError(f"{name}: schema_id {r['schema_id']!r} is not {SCHEMA_ID!r}")
        if r["value"] not in VALUES:
            raise SilverError(f"{name}: {r['value']!r} is not one of {list(VALUES)}")
    if seen != wanted:
        raise SilverError(f"{name}: it does not cover its batch ({len(wanted - seen)} keyword(s) missing)")
    return rows


def import_keyword_judgments(store: Storage, run_id: str, min_judges: int) -> KeywordImportReport:
    """Read the judgments of a keyword run and commit the agent-label shard (module docstring). Idempotent: the same files and
    the same `min_judges` commit nothing new (R-031)."""
    _check_run_id(run_id)
    if isinstance(min_judges, bool) or not isinstance(min_judges, int) or min_judges < 1:
        raise SilverError(f"review.keyword_judge.min_judges must be an integer >= 1, got {min_judges!r}")
    prefix = review_prefix(run_id)
    expected, batch_count = _batches(store, prefix)
    report = KeywordImportReport(run_id, batches=batch_count, min_judges=min_judges)
    held = numbered(store, prefix, KEYWORD_BATCH_FILE)
    files = judgment_files(store, prefix)
    judgments: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    file_digests: list[tuple[str, str]] = []
    for n in sorted(files):
        if n not in held:
            raise SilverError(f"{prefix}: judgments of batch {n}, which does not exist")
        for tag, key in sorted(files[n].items()):
            raw = store.backend.read(key)
            rows = _check_judgments(key, n, tag, pq.read_table(pa.BufferReader(raw)), expected)
            for r in rows:
                judgments[(r["source_id"], r["relative_path"], r["keyword_index"])].append(r)
            file_digests.append((key, hashlib.sha256(raw).hexdigest()))
            report.judgment_files += 1
            report.judgments += len(rows)
    labels: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    judges: dict[str, dict[str, Any]] = {}
    for k in sorted(expected):
        e, js = expected[k], sorted(judgments.get(k, []), key=lambda r: r["agent"])
        values = {j["value"] for j in js}
        reason = resolve([j["value"] for j in js], min_judges)
        base = {
            "source_id": k[0],
            "relative_path": k[1],
            "split": e["split"],
            "keyword_index": k[2],
            "keyword": e["keyword"],
            "keyword_run_id": run_id,
        }
        if reason is not None:
            excluded.append(
                {
                    **base,
                    "reason": reason,
                    "answers": [{"agent": j["agent"], "value": j["value"]} for j in js],
                }
            )
            report.excluded[reason] = report.excluded.get(reason, 0) + 1
            continue
        who = [{key: j[key] for key in ("agent", "model", "effort", "prompt_id", "prompt_hash")} for j in js]
        for w in who:
            judges[w["agent"]] = w
        value = next(iter(values))
        labels.append(
            {
                **base,
                "value": value,
                "batch_id": e["batch_id"],
                "sheet_index": e["sheet_index"],
                "sheet_file": e["sheet_file"],
                "judges": who,
                "schema_id": SCHEMA_ID,
            }
        )
        report.labels_by_value[value] = report.labels_by_value.get(value, 0) + 1
    report.labels = len(labels)
    report.judges = sorted(judges)
    stage_hash = _digest(FORMAT_VERSION, SCHEMA_ID, min_judges)
    input_digest = _digest(file_digests, sorted(str(k) for k in expected))
    shard = _final_shard(run_id)
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        report.resumed = True
        return report
    record = {
        "run_id": run_id,
        "schema_id": SCHEMA_ID,
        "min_judges": min_judges,
        "judges": [judges[a] for a in sorted(judges)],
        "judgment_files": report.judgment_files,
        "judgments": report.judgments,
        "labels": len(labels),
        "labels_by_value": dict(sorted(report.labels_by_value.items())),
        "excluded": dict(sorted(report.excluded.items())),
        "input_digest": input_digest,
    }
    with store.shard_writer(STAGE, shard, stage_hash, input_digest) as writer:
        writer.write_parquet(LABELS_FILE, _table(labels, KEYWORD_LABELS_SCHEMA))
        writer.write_parquet(EXCLUDED_FILE, _table(excluded, KEYWORD_EXCLUDED_SCHEMA))
        writer.write_bytes(RUN_FILE, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return report


def read_keyword_labels(store: Storage, run_id: str) -> KeywordLabels:
    """The committed agent labels of a keyword run. A run whose judgments were never imported is refused, never read as empty."""
    _check_run_id(run_id)
    state = store.read_state(STAGE, _final_shard(run_id))
    if state is None:
        raise SilverError(
            f"keyword run {run_id!r} has no imported judgments: run `python -m curation.ground_truth keyword-import`"
        )
    record = json.loads(store.read_listed(state, listed_key(state, RUN_FILE)))
    return KeywordLabels(
        run_id,
        read_rows(store, state, LABELS_FILE),
        read_rows(store, state, EXCLUDED_FILE),
        record,
    )


def keyword_for_scorer(
    labels: KeywordLabels, scorer_model_ids: Sequence[str], families: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The agent labels a scorer may be measured on. Refuses, never filters, when a judge is of the scorer's own family (R-007)."""
    scorers = {family_of(m, families) for m in scorer_model_ids}
    clash = sorted(
        {
            f"{j['model']} (family {family_of(j['model'], families)})"
            for r in labels.labels
            for j in r["judges"]
            if family_of(j["model"], families) in scorers
        }
    )
    if clash:
        raise SameFamilyError(
            f"the keyword judges {clash} are of the family of the scorer the fit measures on their labels (R-007); "
            "use a judge of another family, or fit without `--keyword-labels`"
        )
    return labels.labels


__all__ = [
    "KEYWORD_EXCLUDED_SCHEMA",
    "KEYWORD_LABELS_SCHEMA",
    "NOT_VISIBLE",
    "REASON_DISAGREE",
    "REASON_NOT_JUDGED",
    "REASON_UNSURE",
    "VISIBLE",
    "KeywordImportReport",
    "KeywordLabels",
    "import_keyword_judgments",
    "keyword_for_scorer",
    "read_keyword_labels",
    "resolve",
]
