"""The prompt `concept_relation_v0` (prompts/README.md): two concepts of an image dataset, one answer.

The concept text is the folder's keywords and description verbatim, in any language; the instruction text is English
(AGENTS.md section 1). The template holds no word list and no per-language rule: the model judges the meaning. The
definitions are listed only for the relations the profile allows (`concepts.tree.relations`), in the profile's order."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from .relations import CHILD, PARENT, RELATED, SAME, SIBLING, UNRELATED
from .settings import PROMPT_ID

KEYWORD_DISPLAY_JOIN = (
    " | "  # protocol-bound: how the prompt contract shows several keywords (prompts/README.md)
)

INTRO = (
    "Two concepts of an image dataset are described below. Each concept is a folder of images, named by its "
    "keywords and, sometimes, a description. The text may be in any language; judge the meaning."
)
DEFINITIONS: dict[str, str] = {
    SAME: "A and B name the same thing (synonyms, translations or spellings of one concept).",
    PARENT: "A is the broader concept: every B is also an A.",
    CHILD: "A is the narrower concept: every A is also a B.",
    SIBLING: "A and B are different kinds of one broader concept.",
    RELATED: "A and B often appear together or are linked, but neither is a kind of the other.",
    UNRELATED: "None of the others applies.",
}
QUESTION = "What is the relation of concept A to concept B? Choose exactly one label:"
ANSWER = 'Answer with a JSON object of the form {"relation": "<label>"} and nothing else.'


def concept_line(name: str, keywords: Sequence[str], description: str | None) -> str:
    line = f'Concept {name}: "{KEYWORD_DISPLAY_JOIN.join(keywords)}".'
    return f"{line} {description}" if description else line


def build_prompt(
    a_keywords: Sequence[str],
    a_description: str | None,
    b_keywords: Sequence[str],
    b_description: str | None,
    relations: Sequence[str],
) -> str:
    """The text of one request. Concatenation, not `str.format`: concept text may hold braces."""
    lines = [
        INTRO,
        concept_line("A", a_keywords, a_description),
        concept_line("B", b_keywords, b_description),
        QUESTION,
        *(f"{r}: {DEFINITIONS[r]}" for r in relations),
        ANSWER,
    ]
    return "\n".join(lines)


def template_sha256(relations: Sequence[str]) -> str:
    """Identity of the instruction text for one allowed set (a stage hash input): every fixed sentence and the shape
    of a concept line (shown through two sample lines), so a changed sentence changes the hash."""
    h = hashlib.sha256()
    parts = (
        PROMPT_ID,
        INTRO,
        QUESTION,
        ANSWER,
        concept_line("A", ("k1", "k2"), "d"),
        concept_line("B", ("k1",), None),
        *(f"{r}:{DEFINITIONS[r]}" for r in relations),
    )
    for part in parts:
        raw = part.encode("utf-8")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return h.hexdigest()
