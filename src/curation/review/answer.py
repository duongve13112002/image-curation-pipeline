"""The answer of an agent CLI to one review batch (T-013c, R-034): find the JSON object in what the CLI wrote, validate it
against `agent_review.v0` and against the batch, and turn it into the `verdicts-<n>.parquet` rows `import_verdicts` reads.

Structure only decides here (R-030: no keyword lists or per-language rules): an answer is a JSON object that the schema
accepts, whatever words the CLI printed around it. A CLI that refuses, rambles or answers in another shape gives an answer
that fails a structural check and is a failed attempt; it never becomes a verdict. Every rule `import_verdicts` applies to a
verdict file (tags are keywords of the run, an excluded agent, one row per occurrence...) is applied by the same code
(`import_._rows_of`) before the file is written, so a bad answer is retried and never blocks the import of the others."""

from __future__ import annotations

import io
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from jsonschema import Draft202012Validator

from curation.decision.errors import DecisionInputError
from curation.decision.tags import TagBook
from curation.decision.verdicts import AGENT, JUDGE_SCHEMA

from .agent_settings import ProviderSettings
from .import_ import _rows_of

MAX_CANDIDATES = 64  # protocol-bound: the `{` positions tried when a CLI prints text around its JSON object


class AnswerError(Exception):
    """The answer cannot be used. `code` is a short stable label for the attempt record; the message names the cause."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _objects(text: str) -> list[Any]:
    """JSON objects in `text`: the whole text when it is one, else the object that starts at each `{` (the first
    `MAX_CANDIDATES`), in order. A hostile nesting (RecursionError) is skipped like any other damaged candidate."""
    found: list[Any] = []
    try:
        whole = json.loads(text)
    except (ValueError, RecursionError):
        whole = None
    if isinstance(whole, dict):
        return [whole]
    decoder = json.JSONDecoder()
    start = text.find("{")
    tried = 0
    while start != -1 and tried < MAX_CANDIDATES:
        tried += 1
        try:
            obj, _ = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            start = text.find("{", start + 1)
            continue
        if isinstance(obj, dict):
            found.append(obj)
        start = text.find("{", start + 1)
    return found


def candidates(stdout: bytes, answer_key: str | None) -> list[Any]:
    """The JSON objects that may be the answer. With `answer_key` the output is an envelope (an object whose key holds the
    answer, as text or as an object); without it the output itself is the answer."""
    try:
        text = stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AnswerError("not_text", f"the output is not UTF-8 text ({exc})") from exc
    outer = _objects(text)
    if answer_key is None:
        return outer
    out: list[Any] = []
    for envelope in outer:
        if answer_key not in envelope:
            continue
        inner = envelope[answer_key]
        if isinstance(inner, dict):
            out.append(inner)
        elif isinstance(inner, str):
            out.extend(_objects(inner))
    return out


def pick(stdout: bytes, answer_key: str | None, validator: Draft202012Validator) -> dict[str, Any]:
    """The first candidate the schema accepts; with none, an `AnswerError` that names the nearest failure."""
    found = candidates(stdout, answer_key)
    if not found:
        where = "the output" if answer_key is None else f"the {answer_key!r} of the output"
        raise AnswerError("no_json", f"no JSON object in {where}")
    first_error = ""
    for obj in found:
        errors = sorted(validator.iter_errors(obj), key=lambda e: list(e.absolute_path))
        if not errors:
            return obj  # type: ignore[no-any-return]
        if not first_error:
            e = errors[0]
            first_error = f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
    raise AnswerError("schema_invalid", f"the answer does not match the schema ({first_error[:300]})")


def judge_rows(
    answer: Mapping[str, Any],
    batch: pa.Table,
    provider: ProviderSettings,
    *,
    prompt_id: str,
    reviewed_at: datetime,
) -> list[dict[str, Any]]:
    """The `JUDGE_SCHEMA` rows of a schema-valid answer: one per sheet number of the batch, in sheet order. The agent
    names numbers; the occurrence comes from the batch row, and the identity columns from the profile and the clock."""
    numbers = batch["sheet_index"].to_pylist()
    if answer["batch_id"] not in set(batch["batch_id"].to_pylist()):
        raise AnswerError(
            "answer_mismatch",
            f"batch_id {answer['batch_id']!r} is not the batch's {batch['batch_id'][0].as_py()!r}",
        )
    given: dict[int, Mapping[str, Any]] = {}
    for v in answer["verdicts"]:
        n = v["sheet_index"]
        if n in given:
            raise AnswerError("answer_mismatch", f"sheet_index {n} is answered twice")
        given[n] = v
    missing = sorted(set(numbers) - set(given))
    extra = sorted(set(given) - set(numbers))
    if missing or extra:
        raise AnswerError(
            "answer_mismatch",
            f"the answer must cover exactly the batch's numbers (missing {missing[:8]}, not in the batch {extra[:8]})",
        )
    stamp = reviewed_at.isoformat()
    occurrences = {n: o for n, o in zip(numbers, batch["occurrence_id"].to_pylist(), strict=True)}
    batch_id = str(batch["batch_id"][0].as_py())
    rows = []
    for n in sorted(numbers):
        v = given[n]
        rows.append(
            {
                "occurrence_id": occurrences[n],
                "batch_id": batch_id,
                "verdict": v["verdict"],
                "tags": list(v["tags"]),
                "source": AGENT,
                "agent": provider.agent,
                "model": provider.model,
                "effort": provider.effort,
                "prompt_id": prompt_id,
                "reason": v.get("reason"),
                "reviewed_at": stamp,
            }
        )
    return rows


def checked_table(
    rows: Sequence[dict[str, Any]], batch: pa.Table, *, name: str, book: TagBook, run_id: str
) -> pa.Table:
    """The `verdicts-<n>.parquet` table for these rows, after the import's own checks passed on a serialised copy (so a table
    this returns is one `import_verdicts` accepts). A refusal of those checks is an attempt failure, not a crash."""
    table = pa.Table.from_pylist(list(rows), schema=JUDGE_SCHEMA)
    buf = io.BytesIO()
    pq.write_table(table, buf)
    try:
        _rows_of(buf.getvalue(), batch, name, book, run_id)
    except DecisionInputError as exc:
        raise AnswerError("import_refused", str(exc)[:300]) from exc
    return table


def validator_for(schema: Mapping[str, Any]) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)
