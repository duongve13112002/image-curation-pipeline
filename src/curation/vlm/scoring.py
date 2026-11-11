"""Reading an answer: letter probabilities from first-token logprobs, and the schema-validated structured answer.

No word list and no per-language rule: a token counts as an answer letter when, stripped of whitespace, it equals
one of the letters the caller passed (structure, not meaning). Nothing is guessed: a letter that was not returned is
bounded by the smallest returned logprob, never given a value (contracts/vlm-request.md rule 4)."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TypeGuard

from jsonschema import Draft202012Validator

from .errors import VlmConfigError
from .secret import ERROR_TEXT_CHARS
from .types import FirstTokenScore, StructuredAnswer

LOGPROB_EPSILON = 1e-6  # protocol-bound: float rounding of a server may put log(1.0) a hair above 0
_SCHEMA_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SCHEMA_DIR = ("contracts", "schemas")  # artifact-bound: contracts/README.md, "Schemas are files"
REASON_CHARS = ERROR_TEXT_CHARS  # one diagnostic limit for every piece of provider text


class SchemaInvalid(ValueError):
    """The text is not JSON, or it does not satisfy the schema; the message is a short reason."""


def valid_logprob(value: Any) -> TypeGuard[float]:
    """A finite-or-minus-infinite number not above 0 (within rounding). A JSON integer may be larger than any float:
    `math.isnan` and `float()` raise `OverflowError` on it, which is not a valid logprob (P2-2 class sweep)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        number = float(value)
    except OverflowError:
        return False
    return not math.isnan(number) and number <= LOGPROB_EPSILON


def valid_number(value: Any) -> bool:
    """A real JSON number that fits a float (an integer beyond it, a boolean or NaN are not)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return not math.isnan(float(value))
    except OverflowError:
        return False


def letter_of(token: str, letters: Sequence[str]) -> str | None:
    stripped = token.strip()
    return stripped if stripped in letters else None


def score_letters(
    first_token: str, entries: Sequence[tuple[str, float]], letters: Sequence[str]
) -> FirstTokenScore | None:
    """The score of one first token; None when no answer letter is among the returned tokens (the caller records
    `non_letter_first_token`). `entries` are (token, logprob) pairs, the sampled token included; a token that
    appears twice counts once. Every logprob must satisfy `valid_logprob` (the parsers check this)."""
    if not letters:
        raise ValueError("answer letters are needed to read a first-token score")
    seen: set[str] = set()
    unique: list[tuple[str, float]] = []
    for token, logprob in entries:
        if token not in seen:
            seen.add(token)
            unique.append((token, min(logprob, 0.0)))
    mass = dict.fromkeys(letters, 0.0)
    present: set[str] = set()
    outside = 0.0
    for token, logprob in unique:
        prob = math.exp(logprob)
        letter = letter_of(token, letters)
        if letter is None:
            outside += prob
        else:
            mass[letter] += prob
            present.add(letter)
    if not present:
        return None
    missing = tuple(letter for letter in letters if letter not in present)
    total = sum(mass.values())
    p = None if missing or total <= 0 else {letter: mass[letter] / total for letter in letters}
    smallest = min(logprob for _, logprob in unique)
    return FirstTokenScore(
        first_token=first_token,
        mass={letter: mass[letter] for letter in letters if letter in present},
        p=p,
        incomplete_letters=missing,
        missing_upper_bound=math.exp(smallest) if missing else None,
        outside_mass=outside,
        top_logprobs=tuple(unique),
    )


# ---- structured answer -------------------------------------------------------------------------------------------


def load_schema(project_root: Path, schema_id: str, *, profile_path: str) -> tuple[dict[str, Any], str]:
    """The JSON Schema file `contracts/schemas/<schema_id>.schema.json` and its sha256 (stored with every call)."""
    if not _SCHEMA_ID.fullmatch(schema_id):
        raise VlmConfigError(f"{profile_path}: {schema_id!r} is not a plain schema id")
    path = Path(project_root).joinpath(*SCHEMA_DIR, f"{schema_id}.schema.json")
    try:
        raw = path.read_bytes()
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
    except (OSError, ValueError) as exc:
        raise VlmConfigError(
            f"{profile_path}: schema file {path.name!r} is missing or not a valid schema ({type(exc).__name__})"
        ) from None
    except Exception as exc:  # jsonschema.SchemaError
        raise VlmConfigError(
            f"{profile_path}: schema file {path.name!r} is not a valid draft 2020-12 schema ({type(exc).__name__})"
        ) from None
    if not isinstance(schema, dict):
        raise VlmConfigError(f"{profile_path}: schema file {path.name!r} is not an object")
    return schema, hashlib.sha256(raw).hexdigest()


def _no_constants(name: str) -> Any:
    raise ValueError(f"the JSON constant {name} is not allowed")


def parse_json(text: str) -> Any:
    try:
        return json.loads(text, parse_constant=_no_constants)
    except (ValueError, RecursionError) as exc:  # a model answer nested deeper than the parser allows
        raise SchemaInvalid(f"not JSON ({type(exc).__name__})") from None


def validate_against(document: Any, schema: Mapping[str, Any]) -> None:
    try:
        first = next(iter(Draft202012Validator(dict(schema)).iter_errors(document)), None)
    except RecursionError:
        raise SchemaInvalid("the document is nested too deeply to validate") from None
    if first is not None:
        raise SchemaInvalid(first.message[:REASON_CHARS])


def structured_answer(text: str, schema: Mapping[str, Any], letters: Sequence[str]) -> StructuredAnswer:
    """Parse and validate the fallback answer. Invalid output raises `SchemaInvalid`; it is never repaired."""
    doc = parse_json(text)
    validate_against(doc, schema)
    if not isinstance(doc, dict):
        raise SchemaInvalid("the answer is not an object")
    choice, confidence = doc.get("choice"), doc.get("confidence")
    if not isinstance(choice, str) or not isinstance(confidence, dict):
        raise SchemaInvalid("the answer has no `choice` and `confidence`")
    if letters and (choice not in letters or not set(confidence) <= set(letters)):
        raise SchemaInvalid("the answer names an option that the prompt does not offer")
    values: dict[str, float] = {}
    for key, value in confidence.items():
        if not valid_number(value):
            raise SchemaInvalid("a confidence is not a number")
        values[key] = float(value)
    return StructuredAnswer(choice=choice, verbal_confidence=values)
