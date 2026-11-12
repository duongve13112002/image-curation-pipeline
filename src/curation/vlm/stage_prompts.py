"""The runtime prompts of S7 (prompts/README.md): `concept_visibility_abcd_v0` and `keyword_visibility_abcd_v0`.

The text is versioned by `prompt_id`: a changed wording is a new id and invalidates calibration (VLM_VERIFIER_RULES 7), so
the stage builds a prompt only for an id it has the exact template of, and refuses any other at load. Concept text
(keywords, description, sibling keywords) is put in verbatim, in whatever language it is written: no translation, no
cleaning, no rule on its content (R-032). The first-token form asks for one letter; the structured form (the fallback of a
backend without token logprobs, and a role whose mode is `structured_answer`) asks for the JSON object of
`contracts/schemas/structured_answer.v0.schema.json`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .errors import VlmConfigError

CONCEPT_PROMPT = "concept_visibility_abcd_v0"  # protocol-bound: prompt ids of prompts/README.md
KEYWORD_PROMPT = "keyword_visibility_abcd_v0"
LETTERS = ("A", "B", "C", "D")  # protocol-bound: the options of the four-option prompts
KEYWORD_JOIN = " | "  # protocol-bound: how the prompt contract joins keywords for display

_OPTIONS = (
    "A) Not present\n"
    "B) Present but too small or unclear for a person to recognize\n"
    "C) Clearly visible but not the main subject\n"
    "D) Clearly visible and the main subject\n"
)
_LETTER_ANSWER = "Answer with one letter."
_JSON_ANSWER = (
    'Answer with a JSON object: {"choice": <one letter>, "confidence": {"A": <number from 0 to 1>, '
    '"B": <number from 0 to 1>, "C": <number from 0 to 1>, "D": <number from 0 to 1>}}.'
)


@dataclass(frozen=True, slots=True)
class ConceptText:
    """The words of one concept, exactly as S3 stored them."""

    keywords: tuple[str, ...]
    description: str | None
    siblings: tuple[str, ...] = ()


def check_prompt_ids(concept_prompt_id: str, keyword_prompt_id: str) -> None:
    """The scorer role must name the concept prompt and the keyword role the keyword prompt; no other id has a template."""
    if concept_prompt_id != CONCEPT_PROMPT:
        raise VlmConfigError(
            f"vlm.roles.scorer.prompt_id: S7 has the template of {CONCEPT_PROMPT!r} only, got {concept_prompt_id!r} "
            "(a new prompt is a new id with its own template and calibration)"
        )
    if keyword_prompt_id != KEYWORD_PROMPT:
        raise VlmConfigError(
            f"vlm.roles.keyword_scorer.prompt_id: S7 has the template of {KEYWORD_PROMPT!r} only, got {keyword_prompt_id!r}"
        )


def _head(text: ConceptText) -> str:
    line = f'Concept: "{KEYWORD_JOIN.join(text.keywords)}".'
    if text.description:
        line += f" {text.description}"
    return line


def concept_prompt(text: ConceptText, *, structured: bool) -> str:
    """`concept_visibility_abcd_v0`: image first (the client puts it), then this text."""
    lines = [_head(text)]
    if text.siblings:
        lines.append(f"Do not confuse with: {KEYWORD_JOIN.join(text.siblings)}.")
    lines.append("Which option best describes this concept in the image?")
    return "\n".join(lines) + "\n" + _OPTIONS + (_JSON_ANSWER if structured else _LETTER_ANSWER)


def keyword_prompt(text: ConceptText, keyword: str, *, structured: bool) -> str:
    """`keyword_visibility_abcd_v0`: one keyword of a multi-keyword concept; the whole concept stays as context."""
    lines = [
        _head(text),
        f'Question about one part of this concept: "{keyword}".',
        f'Which option best describes "{keyword}" in the image?',
    ]
    return "\n".join(lines) + "\n" + _OPTIONS + (_JSON_ANSWER if structured else _LETTER_ANSWER)


def words_of(keywords: Sequence[str], description: str | None) -> ConceptText:
    return ConceptText(tuple(keywords), description)
