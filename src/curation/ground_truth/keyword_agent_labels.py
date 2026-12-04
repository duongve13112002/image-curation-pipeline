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
from collections.abc import Collection, Mapping, Sequence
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
from .judgment_seal import check_seal, seal_key, sheet_digest
from .keyword_judge import (
    JUDGMENT_SCHEMA,
    NOT_VISIBLE,
    SCHEMA_ID,
    UNSURE,
    VALUES,
    VISIBLE,
    agent_key,
    judge_identity,
    judgment_files,
    questions_of,
)
from .keyword_review import KEYWORD_BATCH_FILE, sheet_identity
from .silver import _check_run_id, family_of, recorded_family

STAGE = "keyword_judge"  # protocol-bound: the stage name in storage keys and state files
LABELS_FILE = "keyword_agent_labels.parquet"  # protocol-bound: file names inside the shard
EXCLUDED_FILE = "keyword_agent_excluded.parquet"
RUN_FILE = "keyword_agent_run.json"
FORMAT_VERSION = "keyword_agent_labels.v3"  # artifact-bound: excluded rows now retain provenance
REASON_UNSURE = "unsure"  # protocol-bound: `keyword_agent_excluded.reason`
REASON_DISAGREE = "judges_disagree"
REASON_NOT_JUDGED = "not_judged"

_S = pa.string()
JUDGE = pa.struct(
    [
        pa.field("agent", _S, nullable=False),
        pa.field("model", _S, nullable=False),
        pa.field(
            "family", _S, nullable=False
        ),  # the profile's family of the model (decision 184, 190): selectable at fit time
        pa.field("effort", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),
        pa.field(
            "value", _S, nullable=False
        ),  # what this judge said (equal to the label's value: judges agreed)
    ]
)
ANSWER = JUDGE
KEYWORD_LABELS_SCHEMA = pa.schema(
    [
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field(
            "content_id", _S, nullable=False
        ),  # of the judged image: the fit join refuses a label whose S0 content differs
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
        pa.field("content_id", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keyword_index", pa.int32(), nullable=False),
        pa.field("keyword", _S, nullable=False),
        pa.field("reason", _S, nullable=False),  # unsure | judges_disagree | not_judged
        pa.field("keyword_run_id", _S, nullable=False),
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),
        pa.field("sheet_file", _S, nullable=False),
        pa.field("schema_id", _S, nullable=False),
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


def family_values(judgments: Sequence[Mapping[str, Any]]) -> list[str]:
    """One value per judge FAMILY (decision 184: judges of one family are one judge). A family whose judges contradict one
    another contributes every value it gave, so the keyword is excluded as `judges_disagree`, never labelled."""
    by_family: dict[str, set[str]] = defaultdict(set)
    for j in judgments:
        by_family[j["family"]].add(j["value"])
    return [v for family in sorted(by_family) for v in sorted(by_family[family])]


def resolve(values: Sequence[str], min_judges: int) -> str | None:
    """Why a keyword gets no label from the values the judges gave it (one per family, `family_values`), or None when it gets
    one: fewer judges than `min_judges` -> `not_judged`; any `unsure` -> `unsure`; two different values -> `judges_disagree`."""
    if len(values) < min_judges:
        return REASON_NOT_JUDGED
    if UNSURE in values:
        return REASON_UNSURE
    if len(set(values)) > 1:
        return REASON_DISAGREE
    return None


def _batches(
    store: Storage, prefix: str
) -> tuple[dict[tuple[str, str, int], dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    """(expected, batch rows by number): every (source, path, keyword index) the keyword batches ask about, with its batch, sheet,
    split, content id, keyword text and the agents barred from judging it; and each batch's rows (the questions a sheet asked)."""
    held = numbered(store, prefix, KEYWORD_BATCH_FILE)
    if not held:
        raise SilverError(f"{prefix}: no keyword batch: export the keyword review first (`keyword-export`)")
    expected: dict[tuple[str, str, int], dict[str, Any]] = {}
    batch_rows: dict[int, list[dict[str, Any]]] = {}
    for n, key in sorted(held.items()):
        batch_rows[n] = read_parquet(store, key).to_pylist()
        sheet_file, want = sheet_identity(batch_rows[n])
        try:
            current = sheet_digest(store.backend.read(sheet_file))
        except ObjectNotFound as exc:
            raise SilverError(f"{key}: its sheet {sheet_file} is missing") from exc
        if current != want:
            raise SilverError(
                f"{key}: its sheet {sheet_file} is not the one exported (hash {current} but the batch recorded {want}): "
                "the evidence the judges saw was replaced"
            )
        for row in batch_rows[n]:
            for k, word in enumerate(row["keywords"]):
                expected[(row["source_id"], row["relative_path"], k)] = {
                    "number": n,
                    "batch_id": row["batch_id"],
                    "sheet_index": row["sheet_index"],
                    "split": row["split"],
                    "sheet_file": row["sheet_file"],
                    "keyword_run_id": row["keyword_run_id"],
                    "content_id": row["content_id"],
                    "keyword": word,
                    "barred": frozenset(row["exclude_agents"]),
                }
    return expected, batch_rows


def _check_judgments(
    name: str,
    n: int,
    tag: str,
    table: pa.Table,
    expected: Mapping[tuple[str, str, int], Mapping[str, Any]],
    families: Mapping[str, str],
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
            r["content_id"],
        ) != (
            e["batch_id"],
            e["sheet_index"],
            e["split"],
            e["sheet_file"],
            e["keyword_run_id"],
            e["keyword"],
            e["content_id"],
        ):
            raise SilverError(
                f"{name}: {k} does not carry its batch row's sheet, split, run, keyword text or image content"
            )
        if r["family"] != family_of(r["model"], families):
            raise SilverError(
                f"{name}: {k} names family {r['family']!r} for model {r['model']!r}, but the profile's is "
                f"{family_of(r['model'], families)!r} (ground_truth.silver.families)"
            )
        if family_barred([r["agent"]], e["barred"]):
            raise SilverError(f"{name}: agent {r['agent']!r} is in the exclude_agents of {k} (R-007)")
        barred_family = model_family_barred(r["model"], e["barred"], families)
        if barred_family is not None:
            raise SilverError(
                f"{name}: judge family {barred_family!r} (model {r['model']!r}) is in the exclude_agents of {k} (R-007)"
            )
        if r["schema_id"] != SCHEMA_ID:
            raise SilverError(f"{name}: schema_id {r['schema_id']!r} is not {SCHEMA_ID!r}")
        if r["value"] not in VALUES:
            raise SilverError(f"{name}: {r['value']!r} is not one of {list(VALUES)}")
    if seen != wanted:
        raise SilverError(f"{name}: it does not cover its batch ({len(wanted - seen)} keyword(s) missing)")
    return rows


def _check_sealed(
    key: str,
    n: int,
    rows: list[dict[str, Any]],
    batch_rows: Sequence[Mapping[str, Any]],
    run_id: str,
    raw_seal: bytes | None,
) -> None:
    """The seal of one judgment file (`judgment_seal`): the answer the judge stored must be the one the rows came from."""
    first = batch_rows[0]
    sheet_file, sheet_sha256 = sheet_identity(batch_rows)
    answer = check_seal(
        key,
        raw_seal,
        run_id=run_id,
        batch_id=str(first["batch_id"]),
        sheet_file=sheet_file,
        sheet_sha256=sheet_sha256,
        questions=questions_of(batch_rows),
        judge=judge_identity(rows[0]),
        prompt_hash=rows[0]["prompt_hash"],
        rows=rows,
    )
    given = {
        (j["sheet_index"], a["keyword_index"]): a["value"] for j in answer["judgments"] for a in j["answers"]
    }
    for r in rows:
        if given.get((r["sheet_index"], r["keyword_index"])) != r["value"]:
            raise SilverError(
                f"{key}: a judgment differs from the answer the judge stored for it (batch {n})"
            )


def import_keyword_judgments(
    store: Storage, run_id: str, min_judges: int, families: Mapping[str, str]
) -> KeywordImportReport:
    """Read the judgments of a keyword run and commit the agent-label shard (module docstring). `families` is
    `ground_truth.silver.families` (`keyword_judge.keyword_families`): the family recorded in every judgment must be the
    profile's, and a keyword needs `min_judges` judges of different families. Idempotent: the same files, `min_judges` and
    families commit nothing new (R-031)."""
    _check_run_id(run_id)
    if isinstance(min_judges, bool) or not isinstance(min_judges, int) or min_judges < 1:
        raise SilverError(f"review.keyword_judge.min_judges must be an integer >= 1, got {min_judges!r}")
    prefix = review_prefix(run_id)
    expected, batch_rows = _batches(store, prefix)
    report = KeywordImportReport(run_id, batches=len(batch_rows), min_judges=min_judges)
    files = judgment_files(store, prefix)
    judgments: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    file_digests: list[tuple[str, str]] = []
    for n in sorted(files):
        if n not in batch_rows:
            raise SilverError(f"{prefix}: judgments of batch {n}, which does not exist")
        for tag, key in sorted(files[n].items()):
            raw = store.backend.read(key)
            rows = _check_judgments(key, n, tag, pq.read_table(pa.BufferReader(raw)), expected, families)
            try:
                raw_seal: bytes | None = store.backend.read(seal_key(key))
            except ObjectNotFound:
                raw_seal = None
            _check_sealed(key, n, rows, batch_rows[n], run_id, raw_seal)
            for r in rows:
                judgments[(r["source_id"], r["relative_path"], r["keyword_index"])].append(r)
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
        values = {j["value"] for j in js}
        reason = resolve(family_values(js), min_judges)
        base = {
            "source_id": k[0],
            "relative_path": k[1],
            "content_id": e["content_id"],
            "split": e["split"],
            "keyword_index": k[2],
            "keyword": e["keyword"],
            "keyword_run_id": run_id,
            "batch_id": e["batch_id"],
            "sheet_index": e["sheet_index"],
            "sheet_file": e["sheet_file"],
            "schema_id": SCHEMA_ID,
        }
        if reason is not None:
            excluded.append(
                {
                    **base,
                    "reason": reason,
                    "answers": [
                        {
                            key: j[key]
                            for key in (
                                "agent",
                                "model",
                                "family",
                                "effort",
                                "prompt_id",
                                "prompt_hash",
                                "value",
                            )
                        }
                        for j in js
                    ],
                }
            )
            report.excluded[reason] = report.excluded.get(reason, 0) + 1
            continue
        who = [
            {
                key: j[key]
                for key in ("agent", "model", "family", "effort", "prompt_id", "prompt_hash", "value")
            }
            for j in js
        ]
        for w in who:
            judges[w["agent"]] = {key: v for key, v in w.items() if key != "value"}
        value = next(iter(values))
        labels.append(
            {
                **base,
                "value": value,
                "judges": who,
            }
        )
        report.labels_by_value[value] = report.labels_by_value.get(value, 0) + 1
    report.labels = len(labels)
    report.judges = sorted(judges)
    stage_hash = _digest(FORMAT_VERSION, SCHEMA_ID, min_judges, sorted(families.items()))
    sheets = sorted(sheet_identity(rows) for rows in batch_rows.values())
    input_digest = _digest(file_digests, sorted(str(k) for k in expected), sheets)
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
    """The agent labels a scorer may be measured on. Refuses, never filters, when a judge is of the scorer's own family (R-007).
    The family of every judge and of every scorer is recomputed from its model id through the profile's map at comparison time
    (an id with no entry is its own family and is warned about once, decision 235); the stored family is never what is compared:
    one that is neither the recomputed family nor the model id itself (what a judge with no entry stored) is a provenance
    conflict and is refused naming both (`recorded_family`), so labels written under an empty map stay usable."""
    scorers = {family_of(m, families) for m in scorer_model_ids}
    judges = [j for r in labels.labels for j in r["judges"]]
    recomputed = {id(j): _judge_family(j, families, labels.run_id) for j in judges}
    clash = sorted(
        {f"{j['model']} (family {recomputed[id(j)]})" for j in judges if recomputed[id(j)] in scorers}
    )
    if clash:
        raise SameFamilyError(
            f"the keyword judges {clash} are of the family of the scorer the fit measures on their labels (R-007); "
            "use a judge of another family, or fit without `--keyword-labels`"
        )
    return labels.labels


def _judge_family(judge: Mapping[str, Any], families: Mapping[str, str], run_id: str) -> str:
    return recorded_family(
        judge.get("family"), judge["model"], families, f"the keyword labels of run {run_id!r}"
    )


def keyword_labels_for_scorer(
    labels: KeywordLabels, scorer_model_id: str, families: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The label rows a scorer may be measured on when judges of its own family took part: only the judges of OTHER families
    count (decision 190: the Claude-family verifier uses gold and Codex-judged labels, never labels a Claude model judged).
    Families are recomputed from the model ids through the profile's map, a stored family that conflicts is refused (as
    `keyword_for_scorer`), and an id with no entry is its own family (warned once). Refuses when no label is left."""
    scorer = family_of(scorer_model_id, families)
    seen = {_judge_family(j, families, labels.run_id) for r in labels.labels for j in r["judges"]}
    seen |= {_judge_family(a, families, labels.run_id) for r in labels.excluded for a in r["answers"]}
    rows = keyword_labels_of_families(labels, seen - {scorer}, families)
    if not rows:
        raise SameFamilyError(
            f"no keyword label of run {labels.run_id!r} is left once the judges of the scorer's family {scorer!r} are "
            "removed (R-007): judge with another family, or fit without `--keyword-labels`"
        )
    return rows


def keyword_labels_of_families(
    labels: KeywordLabels, families: Collection[str], model_families: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The label rows the judges of `families` alone would give (decision 190: a verifier of one family is measured only on the
    labels of another, so the selection is by the judge's family, never by a model name). `model_families` is
    `ground_truth.silver.families`: the family of every judge is recomputed from its model id and a stored family that differs
    is refused (see `keyword_for_scorer`). A keyword counts when the run's minimum number of selected families answered, they did not
    contradict one another and none said `unsure`, whatever the other families said: the stored per-judge values make the
    re-resolution possible. Rows carry only the judges of the selected families."""
    wanted = set(families)
    minimum = labels.record.get("min_judges")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise SilverError(f"keyword run {labels.run_id!r} has no valid recorded min_judges")
    out: list[dict[str, Any]] = []
    for r in labels.labels:
        mine = [j for j in r["judges"] if _judge_family(j, model_families, labels.run_id) in wanted]
        if len({_judge_family(j, model_families, labels.run_id) for j in mine}) >= minimum:
            out.append({**r, "judges": mine})
    for r in labels.excluded:
        mine = [a for a in r["answers"] if _judge_family(a, model_families, labels.run_id) in wanted]
        values = [a["value"] for a in mine]
        count = len({_judge_family(a, model_families, labels.run_id) for a in mine})
        if count >= minimum and resolve(values, minimum) is None:
            required = ("batch_id", "sheet_index", "sheet_file", "schema_id")
            judge_fields = ("prompt_id", "prompt_hash")
            if any(r.get(key) is None for key in required) or any(
                a.get(key) is None for a in mine for key in judge_fields
            ):
                raise SilverError(
                    f"keyword run {labels.run_id!r} lacks excluded-row provenance; reimport judgments"
                )
            base = {k: v for k, v in r.items() if k not in ("reason", "answers")}
            out.append({**base, "value": values[0], "judges": mine})
    return out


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
    "family_values",
    "import_keyword_judgments",
    "keyword_for_scorer",
    "keyword_labels_for_scorer",
    "keyword_labels_of_families",
    "read_keyword_labels",
    "resolve",
]
