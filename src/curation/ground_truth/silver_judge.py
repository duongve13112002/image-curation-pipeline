"""The agent judge of the silver disagreements (T-022c, R-034, R-007, decision 177).

`silver_review.export_silver_review` writes `review/<silver_run>/silver-<n>.parquet` (one row per image, the fields on which the
teacher's two answer orders differed) and its numbered contact sheet. This module gives each such sheet to the agent CLIs of
`review.agents.providers` (the T-013c runner: process, ownership, budget, records and recovery are its code, not a copy) and
writes one judgment file per (sheet, judge): `silver-verdicts-<n>-<agent key>.parquet`, one row per (image, field) with the
judge's value, its agent, model, effort, the prompt id and hash and the sheet.

A judge answers with one option of each listed field or `unsure` (`silver_review_answer.v0`). The question never carries the
teacher's two answers, so the judge is not anchored by either. A judge is never the teacher's family: a provider whose agent or
alias is in a row's `exclude_agents` gets no such sheet (R-007).

Several judges are a profile change, not a schema change: every configured provider that may judge a sheet must answer it (a
sheet is complete when all of them have), each in its own file, and `silver_agent_labels.import_silver_judgments` accepts a value
only when every judge named the same one."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.agent_family import barred as family_barred
from curation.review.agent_settings import AgentSettings, ProviderSettings
from curation.review.answer import AnswerError, check_stderr, pick
from curation.review.export import _put_table, numbered, read_parquet, review_prefix
from curation.review.process import EXIT, ChildResult
from curation.review.run import (
    ANSWERED,
    OUTPUT_TRUNCATED,
    ReviewRunError,
    RunReport,
    SheetChanged,
    _Batch,
    _now,
    _Runner,
    load_attempts,
    model_family_barred,
)
from curation.review_paths import DISPATCH_SILVER, SILVER_VERDICT_FILE
from curation.storage import Storage

from .errors import SilverError
from .judgment_seal import binding_of, make_seal, seal_key, sheet_digest
from .silver import family_of
from .silver_prompt import FIELD_SPECS, OPTIONS, SILVER_FIELDS
from .silver_review import SILVER_BATCH_FILE, _put

UNSURE = "unsure"  # protocol-bound: the value of a judge that cannot tell (a judgment, never a label)
AGENT_KEY_CHARS = (
    16  # protocol-bound: hex characters of the agent key in a verdict file name (a name, not a secret)
)
SCHEMA_ID = "silver_review_answer.v0"  # protocol-bound: contracts/schemas
QUESTIONS: dict[str, str] = {name: line for name, _, line in FIELD_SPECS}

_S = pa.string()
JUDGMENT_SCHEMA = pa.schema(
    [
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("field", _S, nullable=False),
        pa.field("value", _S, nullable=False),  # an option of the field or `unsure`
        pa.field(
            "agent", _S, nullable=False
        ),  # the judge, verbatim from `review.agents.providers.<name>.agent`
        pa.field("model", _S, nullable=False),
        pa.field("family", _S, nullable=False),
        pa.field("effort", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),  # SHA-256 of the prompt file
        pa.field("schema_id", _S, nullable=False),
        pa.field("sheet_file", _S, nullable=False),
        pa.field("silver_run_id", _S, nullable=False),
        pa.field("judged_at", _S, nullable=False),
        pa.field("evidence", _S),
    ]
)


def agent_key(agent: str) -> str:
    """The name part of the verdict file of a judge: a hash of its `agent` string, so any agent text is a safe file name."""
    return hashlib.sha256(agent.encode("utf-8")).hexdigest()[:AGENT_KEY_CHARS]


def sheet_identity(rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    identities = {(r.get("sheet_file"), r.get("sheet_sha256")) for r in rows}
    if len(identities) != 1:
        raise SilverError("silver batch must name exactly one sheet and hash")
    key, digest = next(iter(identities))
    if not isinstance(key, str) or not key or not isinstance(digest, str) or not digest:
        raise SilverError("silver batch has no sheet hash: export a new run")
    return key, digest


def questions_of(rows: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
    return [
        [
            r["sheet_index"],
            r["source_id"],
            r["relative_path"],
            [[d["field"], QUESTIONS[d["field"]], list(OPTIONS[d["field"]])] for d in r["disagreements"]],
        ]
        for r in sorted(rows, key=lambda r: r["sheet_index"])
    ]


def judge_identity(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("agent", "model", "family", "effort", "prompt_id")}


def judgment_files(store: Storage, prefix: str) -> dict[int, dict[str, str]]:
    """The judgment files under `prefix`: batch number -> agent key -> storage key."""
    found: dict[int, dict[str, str]] = defaultdict(dict)
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, name = item.key.rpartition("/")
            m = SILVER_VERDICT_FILE.fullmatch(name)
            if m is not None and folder == prefix:
                found[int(m.group(1))][m.group(2)] = item.key
    return dict(found)


def check_fields(table: pa.Table, name: str) -> None:
    """A batch row may list only fields the teacher schema has (and never `concept`, which gold checks): anything else cannot
    be asked or judged, and the run says so instead of guessing."""
    for row in table.to_pylist():
        for d in row["disagreements"]:
            if d["field"] not in SILVER_FIELDS:
                raise ReviewRunError(
                    f"{name}: field {d['field']!r} is not a silver field of the teacher schema"
                )


def judgment_rows(
    answer: Mapping[str, Any],
    batch: pa.Table,
    provider: ProviderSettings,
    *,
    prompt_id: str,
    prompt_hash: str,
    judged_at: datetime,
    family: str,
    binding: str,
) -> list[dict[str, Any]]:
    """The `JUDGMENT_SCHEMA` rows of a schema-valid answer: one per (image, listed field). The answer names numbers and
    fields; the image comes from the batch row, the identity columns from the profile and the clock. The answer must cover
    exactly the batch's numbers and, for each, exactly its listed fields, each once, with an option of that field or `unsure`."""
    rows = batch.to_pylist()
    batch_id = str(rows[0]["batch_id"])
    if answer["batch_id"] != batch_id:
        raise AnswerError(
            "answer_mismatch", f"batch_id {answer['batch_id']!r} is not the batch's {batch_id!r}"
        )
    if answer["binding"] != binding:
        raise AnswerError("answer_mismatch", "the answer binding does not match this batch")
    given: dict[int, list[Mapping[str, Any]]] = {}
    for j in answer["judgments"]:
        n = j["sheet_index"]
        if n in given:
            raise AnswerError("answer_mismatch", f"sheet_index {n} is answered twice")
        given[n] = j["answers"]
    numbers = {r["sheet_index"] for r in rows}
    if set(given) != numbers:
        raise AnswerError(
            "answer_mismatch",
            "the answer must cover exactly the batch's numbers "
            f"(missing {sorted(numbers - set(given))[:8]}, not in the batch {sorted(set(given) - numbers)[:8]})",
        )
    stamp = judged_at.isoformat()
    out: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["sheet_index"]):
        n = row["sheet_index"]
        listed = sorted(d["field"] for d in row["disagreements"])
        answers: dict[str, Mapping[str, Any]] = {}
        for a in given[n]:
            if a["field"] in answers:
                raise AnswerError(
                    "answer_mismatch", f"sheet_index {n}: field {a['field']!r} is answered twice"
                )
            answers[a["field"]] = a
        if sorted(answers) != listed:
            raise AnswerError(
                "answer_mismatch",
                f"sheet_index {n}: the fields answered {sorted(answers)} are not the listed {listed}",
            )
        for name in listed:
            value = answers[name]["value"]
            if value != UNSURE and value not in OPTIONS[name]:
                raise AnswerError("answer_mismatch", f"sheet_index {n}: {value!r} is not an option of {name}")
            out.append(
                {
                    "batch_id": batch_id,
                    "sheet_index": n,
                    "source_id": row["source_id"],
                    "relative_path": row["relative_path"],
                    "split": row["split"],
                    "field": name,
                    "value": value,
                    "agent": provider.agent,
                    "model": provider.model,
                    "family": family,
                    "effort": provider.effort,
                    "prompt_id": prompt_id,
                    "prompt_hash": prompt_hash,
                    "schema_id": SCHEMA_ID,
                    "sheet_file": row["sheet_file"],
                    "silver_run_id": row["silver_run_id"],
                    "judged_at": stamp,
                    "evidence": answers[name].get("evidence"),
                }
            )
    return out


class _SilverRunner(_Runner):
    """The silver sheets: `silver-<n>.parquet`, answered per judge by `silver-verdicts-<n>-<agent key>.parquet`."""

    dispatch_dir = DISPATCH_SILVER
    batch_file = SILVER_BATCH_FILE

    def __init__(self, *args: Any, families: Mapping[str, str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.families = dict(families)

    def _binding(self, batch: _Batch) -> tuple[str, list[list[Any]]]:
        rows = batch.table.to_pylist()
        sheet, digest = sheet_identity(rows)
        questions = questions_of(rows)
        return binding_of(self.run_id, str(rows[0]["batch_id"]), sheet, digest, questions), questions

    def _sheet_bytes(self, batch: _Batch, sheet_key: str) -> bytes:
        try:
            _, want = sheet_identity(batch.table.to_pylist())
        except SilverError as exc:
            raise SheetChanged(str(exc)) from exc
        data = super()._sheet_bytes(batch, sheet_key)
        if sheet_digest(data) != want:
            raise SheetChanged(f"{sheet_key}: sheet bytes differ from export")
        return data

    def _tag(self, p: ProviderSettings) -> str:
        return agent_key(p.agent)

    def _answered_tags(self) -> dict[int, set[str]]:
        return {n: set(tags) for n, tags in judgment_files(self.store, self.prefix).items()}

    def _seen(self, n: int, table: pa.Table) -> None:
        check_fields(table, f"{self.prefix}/silver-{n}.parquet")

    def _complete(self, n: int) -> bool:
        eligible = self._eligible(n)
        return bool(eligible) and all(self._tag(p) in self.answered_by[n] for p in eligible)

    def _prompt(self, batch: _Batch, sheet: Path) -> str:
        items = [
            {
                "sheet_index": row["sheet_index"],
                "fields": [
                    {
                        "field": d["field"],
                        "question": QUESTIONS[d["field"]],
                        "options": list(OPTIONS[d["field"]]),
                    }
                    for d in row["disagreements"]
                ],
            }
            for row in batch.table.to_pylist()
        ]
        body = {
            "batch_id": str(batch.table["batch_id"][0].as_py()),
            "binding": self._binding(batch)[0],
            "sheet_image": sheet.as_posix(),
            "items": items,
        }
        return (
            self.template.rstrip("\n")
            + "\n\nBatch:\n"
            + json.dumps(body, ensure_ascii=False, indent=1)
            + "\n"
        )

    def _judge(self, p: ProviderSettings, batch: _Batch, result: ChildResult) -> tuple[str, str]:
        if result.outcome != EXIT:
            return result.outcome, "" if result.error is None else result.error
        if result.returncode != 0:
            return "nonzero_exit", f"exit code {result.returncode}"
        if result.stdout_truncated:
            return OUTPUT_TRUNCATED, f"standard output is longer than {self.ags.max_capture_bytes} bytes"
        binding, questions = self._binding(batch)
        try:
            check_stderr(p, result.stderr, result.stderr_truncated)
            answer = pick(result.stdout, p.answer_key, self.validator, p.envelope)
            rows = judgment_rows(
                answer,
                batch.table,
                p,
                prompt_id=self.ags.prompt_id,
                prompt_hash=self.prompt_sha,
                judged_at=self.now(),
                family=family_of(p.model, self.families),
                binding=binding,
            )
        except AnswerError as exc:
            return exc.code, str(exc)[:300]
        key = f"{self.prefix}/silver-verdicts-{batch.number}-{agent_key(p.agent)}.parquet"
        table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
        batch_rows = batch.table.to_pylist()
        sheet_file, sheet_sha256 = sheet_identity(batch_rows)
        _put(
            self.store,
            seal_key(key),
            make_seal(
                run_id=self.run_id,
                batch_id=str(batch_rows[0]["batch_id"]),
                sheet_file=sheet_file,
                sheet_sha256=sheet_sha256,
                questions=questions,
                judge=judge_identity(rows[0]),
                prompt_hash=self.prompt_sha,
                answer=answer,
                rows=table.to_pylist(),
            ),
        )
        _put_table(self.store, key, table)
        return ANSWERED, ""


def run_silver_judge(
    store: Storage,
    ags: AgentSettings,
    run_id: str,
    *,
    project_root: Path,
    families: Mapping[str, str],
    now: Any = None,
    cancel: threading.Event | None = None,
) -> RunReport:
    """Give every silver sheet of the run to each judge that may judge it and has not (T-013c runner). `ags` must be the
    silver settings (`AgentSettings.from_config(config, root, silver=True)`). `cancel` stops every running child."""
    runner = _SilverRunner(
        store, ags, run_id, project_root, now or _now, cancel or threading.Event(), families=families
    )
    runner.resolve_executables()
    runner.load()
    runner.dispatch()
    return runner.finish()


def plan_silver_judge(
    store: Storage, ags: AgentSettings, run_id: str, *, families: Mapping[str, str] | None = None
) -> list[str]:
    """What a run would do now, read only (no executable is resolved, no recorded call is touched): the sheets, the calls each
    provider still has to make, and what its budget allows."""
    prefix = review_prefix(run_id)
    batches = numbered(store, prefix, SILVER_BATCH_FILE)
    answered = {n: set(t) for n, t in judgment_files(store, prefix).items()}
    spent: dict[str, int] = defaultdict(int)
    for a in load_attempts(store, prefix, DISPATCH_SILVER).values():
        assert a.started is not None
        spent[str(a.started["provider"])] += 1
    lines = [f"silver judge plan for run {run_id}: {len(batches)} sheet(s)"]
    todo: dict[str, int] = defaultdict(int)
    for n in sorted(batches):
        table = read_parquet(store, batches[n])
        check_fields(table, batches[n])
        barred = {a for row in table["exclude_agents"].to_pylist() for a in row}
        fields = sum(len(r) for r in table["disagreements"].to_pylist())
        eligible = [
            p
            for p in ags.providers
            if not family_barred(p.barred_names(), barred)
            and (families is None or model_family_barred(p.model, barred, families) is None)
        ]
        need = [p for p in eligible if agent_key(p.agent) not in answered.get(n, set())]
        for p in need:
            todo[p.name] += 1
        lines.append(
            f"  sheet {n}: {table.num_rows} image(s), {fields} field(s); eligible {[p.name for p in eligible]}; "
            f"still to judge {[p.name for p in need]}"
        )
    for p in ags.providers:
        allowed = max(0, p.call_budget - spent[p.name])
        lines.append(
            f"  provider {p.name} (agent {p.agent}, model {p.model}, effort {p.effort}): {todo[p.name]} call(s) needed, "
            f"{spent[p.name]} on record of {p.call_budget} budgeted, would send {min(todo[p.name], allowed)} now"
        )
    return lines


__all__ = [
    "JUDGMENT_SCHEMA",
    "UNSURE",
    "agent_key",
    "judgment_files",
    "judgment_rows",
    "plan_silver_judge",
    "run_silver_judge",
]
