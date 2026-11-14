"""The integrity seal of an agent judgment file (T-022d review round 1; shared by the keyword and the silver judges).

A judgment parquet is evidence, so the judge writes a sidecar `<judgment file>.seal.json` BEFORE the parquet (the parquet's
existence is what marks a sheet answered). The sidecar keeps the raw answer the agent gave and one hash over: the run, the
batch, the sheet file and the hash of its bytes, the questions the sheet asked (a digest of what each numbered item asked about), the judge's identity, the
prompt hash, the raw answer and the rows written from it. The import recomputes every part from the current batch files and
refuses a judgment file that is missing its seal, whose rows were edited after the call, or that answers another run, sheet or
question list. A seal holds no secret: it makes an accidental, stale or hand-made edit visible; it cannot stop someone who rewrites
the answer, the rows and the hash together (that needs a key, and no key is stored in the repository).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from .errors import SilverError

SEAL_FORMAT = "judgment_seal.v1"  # protocol-bound: a changed layout is a new format and old files are refused
SEAL_SUFFIX = ".seal.json"  # protocol-bound: the sidecar name


def digest(obj: Any) -> str:
    """`sha256:` + the hash of the canonical JSON of `obj` (sorted keys, no spaces, text kept as written)."""
    body = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def sheet_digest(data: bytes) -> str:
    """`sha256:` + the hash of a contact sheet's bytes, recorded at export (review round 2: the sheet is evidence by its content,
    not by the key it is stored under)."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def binding_of(run_id: str, batch_id: str, sheet_file: str, sheet_sha256: str, questions: Any) -> str:
    """The short token the prompt gives the agent and the answer must echo (16 hex characters): it names this run, batch, sheet
    (key and bytes) and question list, so an answer produced for another one does not pass."""
    return digest([run_id, batch_id, sheet_file, sheet_sha256, questions]).removeprefix("sha256:")[:16]


def seal_key(judgment_key: str) -> str:
    return judgment_key.removesuffix(".parquet") + SEAL_SUFFIX


def make_seal(
    *,
    run_id: str,
    batch_id: str,
    sheet_file: str,
    sheet_sha256: str,
    questions: Any,
    judge: Mapping[str, Any],
    prompt_hash: str,
    answer: Any,
    rows: Sequence[Mapping[str, Any]],
) -> bytes:
    body = {
        "format": SEAL_FORMAT,
        "run_id": run_id,
        "batch_id": batch_id,
        "sheet_file": sheet_file,
        "sheet_sha256": sheet_sha256,
        "questions_digest": digest(questions),
        "binding": binding_of(run_id, batch_id, sheet_file, sheet_sha256, questions),
        "judge": dict(judge),
        "prompt_hash": prompt_hash,
        "answer": answer,
        "answer_digest": digest(answer),
        "rows_digest": digest([dict(r) for r in rows]),
    }
    return json.dumps({**body, "seal": digest(body)}, sort_keys=True, ensure_ascii=False).encode("utf-8")


def check_seal(
    name: str,
    raw: bytes | None,
    *,
    run_id: str,
    batch_id: str,
    sheet_file: str,
    sheet_sha256: str,
    questions: Any,
    judge: Mapping[str, Any],
    prompt_hash: str,
    rows: Sequence[Mapping[str, Any]],
) -> Any:
    """The raw answer of a sealed judgment file, after every check; a refusal names the file (evidence is never repaired)."""
    if raw is None:
        raise SilverError(
            f"{name}: no seal file beside the judgments: they were not written by the judge (refused)"
        )
    try:
        seal = json.loads(raw)
    except ValueError as exc:
        raise SilverError(f"{name}: the seal file is not JSON ({exc})") from exc
    if not isinstance(seal, dict) or seal.get("format") != SEAL_FORMAT:
        raise SilverError(f"{name}: the seal file is not {SEAL_FORMAT!r}")
    body = {k: v for k, v in seal.items() if k != "seal"}
    if seal.get("seal") != digest(body):
        raise SilverError(f"{name}: the seal does not match its content: the seal file was edited")
    expected = {
        "run_id": run_id,
        "batch_id": batch_id,
        "sheet_file": sheet_file,
        "sheet_sha256": sheet_sha256,
        "questions_digest": digest(questions),
        "binding": binding_of(run_id, batch_id, sheet_file, sheet_sha256, questions),
        "judge": dict(judge),
        "prompt_hash": prompt_hash,
    }
    for key, want in expected.items():
        if body.get(key) != want:
            raise SilverError(
                f"{name}: the seal's {key} is not the batch's or the judgments' (another run, sheet, question list or judge)"
            )
    if body.get("answer_digest") != digest(body.get("answer")):
        raise SilverError(f"{name}: the stored answer does not match its hash")
    if body.get("rows_digest") != digest([dict(r) for r in rows]):
        raise SilverError(
            f"{name}: the judgment rows differ from what the judge wrote: they were edited after the call"
        )
    return body["answer"]
