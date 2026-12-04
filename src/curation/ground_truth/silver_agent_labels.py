"""Agent labels of the silver disagreements (T-022c, R-007, decision 177): the judgments of the agent CLIs
(`silver_judge`) turned into a table of their own, never mixed into the teacher's `silver_labels`.

`import_silver_judgments` reads every `silver-<n>.parquet` batch and every `silver-verdicts-<n>-<agent key>.parquet` of the
silver run, refuses a judgment that does not match its batch (other columns, an image or field the batch does not hold, a value
that is no option of the field, an agent named in the row's `exclude_agents`, a file that does not cover its batch), and
resolves every disagreeing (image, field):

- every judge named the same option: an agent label (`silver_agent_labels`), with each judge's agent, model, effort, prompt id
  and hash, the sheet and the field;
- a judge said `unsure`: excluded, reason `unsure`; two judges named different options: excluded, reason `judges_disagree`;
- no judgment yet (the sheet was not judged, or was not exported): excluded, reason `not_judged`.

An excluded field is counted and never a label. A second judge adds a row to the `judges` list of a label and can turn a label
into an exclusion; the schema does not change. The result is one committed shard (`silver_judge` stage, one per silver run);
the soft fits join it only when asked (`fit --silver-agent-labels`, `soft_inputs.join_soft_data`)."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.agent_family import barred as family_barred
from curation.review.export import numbered, read_parquet, review_prefix
from curation.review.run import model_family_barred
from curation.storage import Storage, shard_id_for
from curation.storage.errors import ObjectNotFound

from .build import listed_key, read_rows
from .errors import SameFamilyError, SilverError
from .judgment_seal import binding_of, check_seal, seal_key, sheet_digest
from .silver import _check_run_id, family_of, recorded_family
from .silver_judge import (
    JUDGMENT_SCHEMA,
    SCHEMA_ID,
    UNSURE,
    agent_key,
    judge_identity,
    judgment_files,
    questions_of,
    sheet_identity,
)
from .silver_prompt import OPTIONS
from .silver_review import SILVER_BATCH_FILE

STAGE = "silver_judge"  # protocol-bound: the stage name in storage keys and state files
AGENT_LABELS_FILE = "silver_agent_labels.parquet"  # protocol-bound: file names inside the shard
AGENT_EXCLUDED_FILE = "silver_agent_excluded.parquet"
AGENT_RUN_FILE = "silver_agent_run.json"
FORMAT_VERSION = (
    "silver_agent_labels.v2"  # protocol-bound: a changed layout is a new version and recomputes the shard
)
REASON_UNSURE = "unsure"  # protocol-bound: `silver_agent_excluded.reason`
REASON_DISAGREE = "judges_disagree"
REASON_NOT_JUDGED = "not_judged"

_S = pa.string()
JUDGE = pa.struct(
    [
        pa.field("agent", _S, nullable=False),
        pa.field("model", _S, nullable=False),
        pa.field("family", _S, nullable=False),
        pa.field("effort", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),
    ]
)
ANSWER = pa.struct([pa.field("agent", _S, nullable=False), pa.field("value", _S, nullable=False)])
AGENT_LABELS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("field", _S, nullable=False),
        pa.field("value", _S, nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),
        pa.field("sheet_file", _S, nullable=False),
        pa.field("judges", pa.list_(JUDGE), nullable=False),
        pa.field("schema_id", _S, nullable=False),
    ]
)
AGENT_EXCLUDED_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("field", _S, nullable=False),
        pa.field("reason", _S, nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("answers", pa.list_(ANSWER), nullable=False),
    ]
)


@dataclass(slots=True)
class AgentImportReport:
    run_id: str
    batches: int = 0
    judgment_files: int = 0
    judgments: int = 0
    labels: int = 0
    excluded: dict[str, int] = field(default_factory=dict)  # reason -> fields
    judges: list[str] = field(default_factory=list)
    not_exported: int = 0  # review items of the silver run that no batch holds (counted as not_judged)
    resumed: bool = False


@dataclass(frozen=True)
class AgentLabels:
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


def _batches(
    store: Storage, prefix: str
) -> tuple[dict[tuple[str, str, str], dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    """(expected, batch count): every (source, path, field) the silver batches ask about, with its batch, sheet, split and the
    agents barred from judging it."""
    held = numbered(store, prefix, SILVER_BATCH_FILE)
    if not held:
        raise SilverError(f"{prefix}: no silver batch: export the silver review first (the silver step)")
    expected: dict[tuple[str, str, str], dict[str, Any]] = {}
    batches: dict[int, list[dict[str, Any]]] = {}
    for n, key in sorted(held.items()):
        batches[n] = read_parquet(store, key).to_pylist()
        sheet, want = sheet_identity(batches[n])
        try:
            actual = sheet_digest(store.backend.read(sheet))
        except ObjectNotFound as exc:
            raise SilverError(f"{key}: missing sheet {sheet}") from exc
        if actual != want:
            raise SilverError(f"{key}: sheet bytes differ from export")
        for row in batches[n]:
            for d in row["disagreements"]:
                expected[(row["source_id"], row["relative_path"], d["field"])] = {
                    "number": n,
                    "batch_id": row["batch_id"],
                    "sheet_index": row["sheet_index"],
                    "split": row["split"],
                    "sheet_file": row["sheet_file"],
                    "silver_run_id": row["silver_run_id"],
                    "barred": frozenset(row["exclude_agents"]),
                    "forward": d["answer_forward"],
                    "reverse": d["answer_reverse"],
                }
    return expected, batches


def _check_judgments(
    name: str,
    n: int,
    tag: str,
    table: pa.Table,
    expected: Mapping[tuple[str, str, str], Mapping[str, Any]],
    families: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The rows of one judgment file after every check; a refusal names the file (a judgment is evidence: never repaired)."""
    if not table.schema.equals(JUDGMENT_SCHEMA, check_metadata=False):
        raise SilverError(f"{name}: the columns are not the contract's ({', '.join(table.schema.names)})")
    rows: list[dict[str, Any]] = table.to_pylist()
    wanted = {k for k, e in expected.items() if e["number"] == n}
    seen: set[tuple[str, str, str]] = set()
    agents = {r["agent"] for r in rows}
    if len(agents) != 1 or agent_key(next(iter(agents), "")) != tag:
        raise SilverError(f"{name}: the file name does not name the one agent of its rows ({sorted(agents)})")
    for r in rows:
        k = (r["source_id"], r["relative_path"], r["field"])
        e = expected.get(k)
        if e is None or e["number"] != n:
            raise SilverError(f"{name}: {k} is not an image and field of batch {n}")
        if k in seen:
            raise SilverError(f"{name}: {k} is judged twice")
        seen.add(k)
        if (r["batch_id"], r["sheet_index"], r["split"], r["sheet_file"], r["silver_run_id"]) != (
            e["batch_id"],
            e["sheet_index"],
            e["split"],
            e["sheet_file"],
            e["silver_run_id"],
        ):
            raise SilverError(f"{name}: {k} does not carry its batch row's sheet, split or run")
        if family_barred([r["agent"]], e["barred"]):
            raise SilverError(f"{name}: agent {r['agent']!r} is in the exclude_agents of {k} (R-007)")
        if families is not None:
            barred_family = model_family_barred(r["model"], e["barred"], families)
            if barred_family is not None:
                raise SilverError(
                    f"{name}: judge family {barred_family!r} (model {r['model']!r}) is in the exclude_agents of {k} (R-007)"
                )
        if r["schema_id"] != SCHEMA_ID:
            raise SilverError(f"{name}: schema_id {r['schema_id']!r} is not {SCHEMA_ID!r}")
        if r["value"] != UNSURE and r["value"] not in OPTIONS.get(r["field"], ()):
            raise SilverError(f"{name}: {r['value']!r} is not an option of {r['field']}")
    if seen != wanted:
        raise SilverError(f"{name}: it does not cover its batch ({len(wanted - seen)} field(s) missing)")
    return rows


def import_silver_judgments(
    store: Storage, run_id: str, review_items: Sequence[Mapping[str, Any]], families: Mapping[str, str]
) -> AgentImportReport:
    """Read the judgments of a silver run and commit the agent-label shard (module docstring). `review_items` are the run's
    `silver_review_items` (what the teacher's orders disagreed on); a batch that does not match them is refused. Idempotent: the
    same files commit nothing new (R-031)."""
    _check_run_id(run_id)
    prefix = review_prefix(run_id)
    expected, batches = _batches(store, prefix)
    items = {(r["source_id"], r["relative_path"], r["field"]): r for r in review_items}
    for k, e in expected.items():
        item = items.get(k)
        if item is None or (item["answer_forward"], item["answer_reverse"]) != (e["forward"], e["reverse"]):
            raise SilverError(f"{prefix}: batch row {k} is not a disagreement of silver run {run_id!r}")
    report = AgentImportReport(run_id, batches=len(batches), not_exported=len(set(items) - set(expected)))
    held = numbered(store, prefix, SILVER_BATCH_FILE)
    files = judgment_files(store, prefix)
    judgments: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    file_digests: list[tuple[str, str]] = []
    for n in sorted(files):
        if n not in held:
            raise SilverError(f"{prefix}: judgments of batch {n}, which does not exist")
        for tag, key in sorted(files[n].items()):
            raw = store.backend.read(key)
            rows = _check_judgments(key, n, tag, pq.read_table(pa.BufferReader(raw)), expected, families)
            for row in rows:
                if not row["family"] or row["family"] != family_of(row["model"], families):
                    raise SilverError(f"{key}: judge family differs from profile")
                if (
                    judge_identity(row) != judge_identity(rows[0])
                    or row["prompt_hash"] != rows[0]["prompt_hash"]
                ):
                    raise SilverError(f"{key}: inconsistent judge identity or prompt")
            try:
                raw_seal = store.backend.read(seal_key(key))
            except ObjectNotFound:
                raw_seal = None
            batch_rows = batches[n]
            sheet, digest = sheet_identity(batch_rows)
            answer = check_seal(
                key,
                raw_seal,
                run_id=run_id,
                batch_id=str(batch_rows[0]["batch_id"]),
                sheet_file=sheet,
                sheet_sha256=digest,
                questions=questions_of(batch_rows),
                judge=judge_identity(rows[0]),
                prompt_hash=rows[0]["prompt_hash"],
                rows=rows,
            )
            try:
                given = {
                    (j["sheet_index"], a["field"]): a["value"]
                    for j in answer["judgments"]
                    for a in j["answers"]
                }
                if answer["binding"] != binding_of(
                    run_id, str(batch_rows[0]["batch_id"]), sheet, digest, questions_of(batch_rows)
                ):
                    raise ValueError("binding differs")
                if any(given.get((r["sheet_index"], r["field"])) != r["value"] for r in rows):
                    raise ValueError("answer differs")
            except (KeyError, TypeError, ValueError) as exc:
                raise SilverError(f"{key}: sealed answer does not match judgments") from exc
            for r in rows:
                judgments[(r["source_id"], r["relative_path"], r["field"])].append(r)
            file_digests.append((key, hashlib.sha256(raw).hexdigest()))
            if raw_seal is not None:
                file_digests.append((seal_key(key), hashlib.sha256(raw_seal).hexdigest()))
            report.judgment_files += 1
            report.judgments += len(rows)
    labels: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    judges: dict[str, dict[str, Any]] = {}
    for k in sorted(expected):
        e, js = expected[k], sorted(judgments.get(k, []), key=lambda r: r["agent"])
        base = {
            "source_id": k[0],
            "relative_path": k[1],
            "split": e["split"],
            "field": k[2],
            "silver_run_id": run_id,
        }
        values = {j["value"] for j in js}
        reason: str | None = (
            REASON_NOT_JUDGED
            if not js
            else REASON_UNSURE
            if UNSURE in values
            else REASON_DISAGREE
            if len(values) > 1
            else None
        )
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
        who = [
            {key: j[key] for key in ("agent", "model", "family", "effort", "prompt_id", "prompt_hash")}
            for j in js
        ]
        for w in who:
            judges[w["agent"]] = w
        labels.append(
            {
                **base,
                "value": next(iter(values)),
                "batch_id": e["batch_id"],
                "sheet_index": e["sheet_index"],
                "sheet_file": e["sheet_file"],
                "judges": who,
                "schema_id": SCHEMA_ID,
            }
        )
    for k in sorted(set(items) - set(expected)):  # a disagreement that no batch holds: counted, never a label
        excluded.append(
            {
                "source_id": k[0],
                "relative_path": k[1],
                "split": items[k]["split"],
                "field": k[2],
                "reason": REASON_NOT_JUDGED,
                "silver_run_id": run_id,
                "answers": [],
            }
        )
        report.excluded[REASON_NOT_JUDGED] = report.excluded.get(REASON_NOT_JUDGED, 0) + 1
    report.labels = len(labels)
    report.judges = sorted(judges)
    stage_hash = _digest(FORMAT_VERSION, SCHEMA_ID, sorted(families.items()))
    input_digest = _digest(
        file_digests,
        sorted(str(k) for k in expected),
        sorted(str(k) for k in items),
        sorted(sheet_identity(v) for v in batches.values()),
    )
    shard = _final_shard(run_id)
    verdict = store.resume_check(STAGE, shard, stage_hash, input_digest)
    if verdict.done and verdict.state is not None:
        report.resumed = True
        return report
    record = {
        "run_id": run_id,
        "schema_id": SCHEMA_ID,
        "judges": [judges[a] for a in sorted(judges)],
        "judgment_files": report.judgment_files,
        "judgments": report.judgments,
        "labels": len(labels),
        "excluded": dict(sorted(report.excluded.items())),
        "not_exported": report.not_exported,
        "input_digest": input_digest,
    }
    with store.shard_writer(STAGE, shard, stage_hash, input_digest) as writer:
        writer.write_parquet(AGENT_LABELS_FILE, _table(labels, AGENT_LABELS_SCHEMA))
        writer.write_parquet(AGENT_EXCLUDED_FILE, _table(excluded, AGENT_EXCLUDED_SCHEMA))
        writer.write_bytes(
            AGENT_RUN_FILE, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8")
        )
    return report


def read_agent_labels(store: Storage, run_id: str) -> AgentLabels:
    """The committed agent labels of a silver run. A run whose judgments were never imported is refused, never read as empty."""
    _check_run_id(run_id)
    state = store.read_state(STAGE, _final_shard(run_id))
    if state is None:
        raise SilverError(
            f"silver run {run_id!r} has no imported agent judgments: run `python -m curation.ground_truth silver-import`"
        )
    record = json.loads(store.read_listed(state, listed_key(state, AGENT_RUN_FILE)))
    return AgentLabels(
        run_id,
        read_rows(store, state, AGENT_LABELS_FILE),
        read_rows(store, state, AGENT_EXCLUDED_FILE),
        record,
    )


def agent_for_scorer(
    agent: AgentLabels, scorer_model_ids: Sequence[str], families: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The agent labels a scorer may be measured on. Refuses, never filters, when a judge is of the scorer's own family (R-007).
    The family of every judge and scorer is recomputed from its model id through the profile's map (an id with no entry is its
    own family, warned once: decision 235); a stored family that is neither that nor the model id itself is refused naming both."""
    scorers = {family_of(m, families) for m in scorer_model_ids}
    judges = [j for r in agent.labels for j in r["judges"]]
    recomputed = {
        id(j): recorded_family(
            j.get("family"), j["model"], families, f"silver agent labels of run {agent.run_id!r}"
        )
        for j in judges
    }
    clash = sorted(
        {f"{j['model']} (family {recomputed[id(j)]})" for j in judges if recomputed[id(j)] in scorers}
    )
    if clash:
        raise SameFamilyError(
            f"the agent judges {clash} are of the family of a scorer the fit measures on their labels (R-007); "
            "use a judge of another family, or fit without `--silver-agent-labels`"
        )
    return agent.labels
