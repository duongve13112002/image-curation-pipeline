"""The answer of an agent CLI to one review batch (T-013c, R-034): find the JSON object in what the CLI wrote, validate it
against `agent_review.v0` and against the batch, and turn it into the `verdicts-<n>.parquet` rows `import_verdicts` reads.

Structure only decides here (R-030: no keyword lists or per-language rules): an answer is exactly ONE complete JSON object
(no key named twice) that the schema accepts, with prose around it that holds no JSON structure at all. A CLI that refuses, rambles, answers
twice, stops half-way or answers in another shape gives an answer that fails a structural check and is a failed attempt; it
never becomes a verdict, and nothing is salvaged from a broken or ambiguous output (R-001). Every rule `import_verdicts` applies to a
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

from .agent_settings import Envelope, ProviderSettings
from .import_ import _rows_of


class AnswerError(Exception):
    """The answer cannot be used. `code` is a short stable label for the attempt record; the message names the cause."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _DuplicateKey(ValueError):
    """A JSON object names one key twice: which value is meant cannot be known (`json.loads` would keep the last)."""


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _DuplicateKey(key)
        out[key] = value
    return out


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")  # NaN and the infinities are not JSON numbers


STRUCTURE = "{}[]"  # protocol-bound: the JSON structural characters prose around an answer may not hold
_DECODER = json.JSONDecoder(object_pairs_hook=_no_duplicates, parse_constant=_refuse_constant)


def one_object(text: str, where: str) -> dict[str, Any]:
    """The single JSON object `text` holds, or an `AnswerError`. A JSON decoder reads the text from its first structural
    character (`{` or `[`): that must open an object, and the decoder must find it complete (a truncated answer is
    `malformed_json`, a key named twice `duplicate_key`). Whatever stands around the object is prose, and prose may hold no
    structural character at all (`{ } [ ]`): a second or unfinished object, a stray closer, an array wrapper or a bracketed
    aside leave it undecidable which text is the answer, so it is `ambiguous_answer`, never salvaged (R-001: in doubt the items
    stay in review, a retry costs one call)."""
    openers = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not openers:
        raise AnswerError("no_json", f"no JSON object in {where}")
    first = min(openers)
    if text[first] == "[":
        raise AnswerError("ambiguous_answer", f"{where} opens a JSON array or a bracket before any object")
    try:
        obj, end = _DECODER.raw_decode(text, first)
    except _DuplicateKey as exc:
        raise AnswerError("duplicate_key", f"{where}: the key {exc.args[0]!r} is given twice") from exc
    except json.JSONDecodeError as exc:
        raise AnswerError("malformed_json", f"{where}: the JSON object is not complete ({exc.msg})") from exc
    except (ValueError, RecursionError) as exc:
        raise AnswerError("malformed_json", f"{where}: the JSON object cannot be read ({exc})") from exc
    if any(ch in STRUCTURE for ch in text[:first]) or any(ch in STRUCTURE for ch in text[end:]):
        raise AnswerError(
            "ambiguous_answer", f"{where} holds more than one JSON object or an unfinished structure"
        )
    return obj  # type: ignore[no-any-return]  # the decode started at `{`, so a complete decode is an object


def check_envelope(outer: Mapping[str, Any], envelope: Envelope) -> None:
    """The CLI's own verdict on its run, read before its answer: the status key must be present and one of `ok_values`, the
    denied key (when configured) must hold nothing. A missing status fails (fail closed); a missing denied key is the
    provider's choice (`denied_absent`, T-P3B): `ignore` reads it as "no refusal listed" (how `tools/agent-workflow/gemini-review.ps1`
    reads agy's `denied_actions`), `fail` fails the attempt. A CLI whose tool call was
    refused may still write an answer it guessed, so a failed check is a failed attempt, never a verdict (R-001)."""
    if envelope.status_key not in outer:
        raise AnswerError("envelope_status", f"the envelope has no {envelope.status_key!r} key")
    status = outer[envelope.status_key]
    if not isinstance(status, str) or status not in envelope.ok_values:
        raise AnswerError(
            "envelope_status",
            f"the envelope {envelope.status_key!r} is {str(status)[:60]!r}, not one of {list(envelope.ok_values)}",
        )
    if envelope.denied_key is None:
        return
    if envelope.denied_key not in outer and envelope.denied_absent == "fail":
        raise AnswerError("envelope_denied", f"the envelope has no {envelope.denied_key!r} key")
    denied = outer.get(envelope.denied_key)
    if denied is None or (isinstance(denied, str | list | dict) and not denied):
        return
    raise AnswerError(
        "envelope_denied", f"the envelope {envelope.denied_key!r} is not empty: {str(denied)[:120]}"
    )


def check_stderr(provider: ProviderSettings, stderr: bytes, truncated: bool) -> None:
    """T-P3B: a CLI that reports a partial or refused run on stderr (agy: `tools/agent-workflow/gemini-review.ps1` fails
    such a reply) may still write an answer on stdout; when the provider names that text (`stderr_fail_text`, never fixed in
    source) its presence fails the attempt. Standard error kept only up to the capture bound: a miss in a cut stream proves
    nothing, so it fails closed (`stderr_unchecked`). Null checks nothing."""
    needle = provider.stderr_fail_text
    if needle is None:
        return
    if needle.casefold() in stderr.decode("utf-8", errors="replace").casefold():
        raise AnswerError("stderr_reported", f"standard error holds the text {needle!r}")
    if truncated:
        raise AnswerError(
            "stderr_unchecked",
            f"standard error is longer than the capture bound, so {needle!r} cannot be ruled out",
        )


def extract(stdout: bytes, answer_key: str | None, envelope: Envelope | None) -> dict[str, Any]:
    """The one JSON object that is the answer. With `answer_key` the output is an envelope (an object whose key holds the
    answer, as an object or as text around one; `envelope` says what the rest of it must report first); without it the
    output itself is the answer."""
    try:
        text = stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AnswerError("not_text", f"the output is not UTF-8 text ({exc})") from exc
    outer = one_object(text, "the output")
    if answer_key is None:
        return outer
    if envelope is not None:
        check_envelope(outer, envelope)
    if answer_key not in outer:
        raise AnswerError("no_json", f"the output has no {answer_key!r} key")
    inner = outer[answer_key]
    if isinstance(inner, dict):
        return inner
    if isinstance(inner, str):
        return one_object(inner, f"the {answer_key!r} of the output")
    raise AnswerError("no_json", f"the {answer_key!r} of the output is neither an object nor text")


def pick(
    stdout: bytes, answer_key: str | None, validator: Draft202012Validator, envelope: Envelope | None
) -> dict[str, Any]:
    """The answer, when the envelope reports success and the answer is exactly one complete object that the schema accepts;
    else an `AnswerError`. Every agent-CLI consumer (review runner, silver, keyword and concept judges) reads through this."""
    answer = extract(stdout, answer_key, envelope)
    errors = sorted(validator.iter_errors(answer), key=lambda e: list(e.absolute_path))
    if errors:
        e = errors[0]
        detail = f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"[:300]
        raise AnswerError("schema_invalid", f"the answer does not match the schema ({detail})")
    return answer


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
