"""The teacher prompt `teacher_label_v0` (G step 3, prompts/README.md) and the answer fields of `teacher_label.v0`.

One request asks for the whole answer object of `contracts/schemas/teacher_label.v0.schema.json` for one image and the
keywords of its own gold folder. Position bias is checked by asking twice: the options of every field are listed in the
schema's order (`forward`) and in the opposite order (`reverse`); a field whose two answers are equal is accepted, a field
whose answers differ goes to agent review (docs/stages/G-ground-truth.md step 3).

The text is versioned by `prompt_id`: a changed wording is a new id and invalidates every silver label made with the old
one (VLM_VERIFIER_RULES 7). Keywords are put in verbatim, in whatever language they are written (R-032); the option words
are the schema's, which a test compares with the schema file so the two cannot drift."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

TEACHER_PROMPT = "teacher_label_v0"  # protocol-bound: the prompt id of prompts/README.md
SCHEMA_ID = "teacher_label.v0"  # protocol-bound: contracts/schemas
KEYWORD_JOIN = " | "  # protocol-bound: how the prompt contract joins keywords for display (as S7)
ORDER_FORWARD = "forward"  # protocol-bound: the two answer orders
ORDER_REVERSE = "reverse"
ORDERS = (ORDER_FORWARD, ORDER_REVERSE)

CONCEPT = "concept"  # the one field gold can check; every other field is silver
# protocol-bound: (field, options in the schema's order, one line the model reads). A boolean field is asked and stored
# as the words true and false.
FIELD_SPECS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        CONCEPT,
        ("yes", "small", "no", "unsure"),
        "is the concept visible to a person looking at the image (yes: clearly visible; small: present but too small "
        "or unclear to recognise; no: not present; unsure: you cannot tell)",
    ),
    (
        "watermark",
        ("none", "slight", "medium", "obvious"),
        "a watermark, logo stamp or credit text laid over the picture (slight: small or faint; obvious: large or strong)",
    ),
    ("text_heavy", ("true", "false"), "text covers a large part of the image"),
    (
        "nsfw_level",
        ("neutral", "low", "medium", "high"),
        "how sexual or explicit the image is (neutral: not at all; high: explicit)",
    ),
    ("blur", ("none", "mild", "severe"), "loss of sharpness of the whole picture"),
    (
        "compression",
        ("none", "mild", "severe"),
        "visible compression damage such as blocks, banding or ringing",
    ),
    (
        "image_type",
        ("photo", "illustration", "render", "screenshot", "collage", "logo", "document", "other"),
        "what kind of picture this is",
    ),
)
FIELDS = tuple(name for name, _, _ in FIELD_SPECS)
SILVER_FIELDS = tuple(name for name in FIELDS if name != CONCEPT)
OPTIONS: dict[str, tuple[str, ...]] = {name: options for name, options, _ in FIELD_SPECS}

_INTRO = "Look at the image and answer with one JSON object."
_OUTRO = (
    "Give each field above exactly one of its options (the words true and false for a yes-or-no field). Add "
    '"evidence": one short sentence naming what you saw. Answer with the JSON object only.'
)


def ordered(options: Sequence[str], order: str) -> tuple[str, ...]:
    """The options as the prompt lists them: the schema's order, or the opposite one."""
    if order == ORDER_FORWARD:
        return tuple(options)
    if order == ORDER_REVERSE:
        return tuple(reversed(options))
    raise ValueError(f"unknown answer order {order!r}; expected one of {list(ORDERS)}")


def render_prompt(keywords: Sequence[str], order: str) -> str:
    """The prompt text of one image: the concept (its folder's keywords, verbatim) then every field with its options."""
    if not keywords:
        raise ValueError("a teacher prompt needs the keywords of the concept")
    lines = [_INTRO, f'Concept: "{KEYWORD_JOIN.join(keywords)}".', ""]
    for name, options, line in FIELD_SPECS:
        lines.append(f"- {name}: {line}. Options: {KEYWORD_JOIN.join(ordered(options, order))}")
    lines += ["", _OUTRO]
    return "\n".join(lines)


def prompt_hash() -> str:
    """SHA-256 of the template of both orders (a placeholder in place of the keywords) and the schema id: what a silver
    label records so a changed wording cannot pass for the old one."""
    body = json.dumps(
        {
            "prompt_id": TEACHER_PROMPT,
            "schema_id": SCHEMA_ID,
            ORDER_FORWARD: render_prompt(("{concept}",), ORDER_FORWARD),
            ORDER_REVERSE: render_prompt(("{concept}",), ORDER_REVERSE),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def answer_values(parsed: object) -> dict[str, str] | None:
    """The field values of a parsed answer as words (a boolean as true or false), or None when it is not an object with
    every field set to one of its options. The client validated the schema already; this is the second check a double
    or a lenient backend never skips."""
    if not isinstance(parsed, dict):
        return None
    out: dict[str, str] = {}
    for name, options, _ in FIELD_SPECS:
        value = parsed.get(name)
        word = ("true" if value else "false") if isinstance(value, bool) else value
        if not isinstance(word, str) or word not in options:
            return None
        out[name] = word
    return out
