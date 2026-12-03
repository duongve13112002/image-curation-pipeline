"""Keyword and concept-text parsing with the S3 loading rules (decisions 79, 81, 83, 84).

Line 1 of a concept text file holds one or more keywords split on the configured separator; pieces are trimmed,
an empty piece is dropped and a piece equal to an earlier one after the configured normalisation and case folding
is dropped (the first keeps its verbatim text). Accents still distinguish: folding never removes them.
This module owns the builder's copy of those rules; no keyword list or per-language rule exists here (S36).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any, cast

from .errors import GroundTruthConfigError

BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"  # protocol-bound: the byte-order mark as decoded text
LF, CR = "\n", "\r"


@dataclass(frozen=True)
class Compare:
    """`input.folder_mode.keyword_compare`: how keyword texts are made comparable."""

    normalization: str
    case_fold: bool

    def fold(self, text: str) -> str:
        form = cast(Any, self.normalization)  # validated as one of NFC, NFD, NFKC, NFKD by the settings
        out = unicodedata.normalize(form, text)
        if self.case_fold:
            out = unicodedata.normalize(form, out.casefold())
        return out


@dataclass(frozen=True)
class KeywordParse:
    keywords: tuple[str, ...]
    problems: tuple[str, ...]


def split_keywords(line: str, separator: str, compare: Compare) -> KeywordParse:
    """Keywords of one line, verbatim after trimming; `problems` names what was dropped."""
    if not separator:
        raise GroundTruthConfigError("input.folder_mode.keyword_separator must not be empty")
    seen: set[str] = set()
    keywords: list[str] = []
    problems: list[str] = []
    for piece in line.split(separator):
        text = piece.strip()
        if not text:
            problems.append("empty_piece")
            continue
        key = compare.fold(text)
        if key in seen:
            problems.append(f"duplicate_piece:{text}")
            continue
        seen.add(key)
        keywords.append(text)
    return KeywordParse(tuple(keywords), tuple(problems))


def folder_keywords(name: str, format_name: str, separator: str, compare: Compare) -> tuple[str, ...]:
    """Apply the selected folder-name fallback without modifying text-file or CSV inputs."""
    return folder_keyword_parse(name, format_name, separator, compare).keywords


def folder_keyword_parse(name: str, format_name: str, separator: str, compare: Compare) -> KeywordParse:
    """Preserve the original leaf when normalization would remove all keywords."""
    if format_name == "verbatim":
        return KeywordParse((name,), ())
    formatted = " ".join(part for part in name.replace("_", " ").split(" ") if part)
    parsed = split_keywords(formatted, separator, compare)
    if not parsed.keywords:
        return KeywordParse((name,), ("folder_name:empty_formatted_fallback",))
    return KeywordParse(parsed.keywords, ())


@dataclass(frozen=True)
class ConceptText:
    """A decoded concept text file: line 1 (without its line ending) and the description (the rest)."""

    first_line: str
    description: str
    rest: str  # everything after line 1's line feed, verbatim (used when a file is rewritten)
    has_bom: bool
    eol: str  # the line ending of line 1: CR LF, LF, or empty when the file is one line


def read_concept_text(raw: bytes, encoding: str) -> ConceptText:
    """Decode a concept file (a leading byte-order mark is tolerated) and split off line 1."""
    text = raw.decode(encoding)
    has_bom = text.startswith(BOM)
    if has_bom:
        text = text[1:]
    head, sep, rest = text.partition(LF)
    eol = (CR if head.endswith(CR) else "") + sep
    return ConceptText(head.rstrip(CR), rest.strip(), rest, has_bom, eol)


def render_concept_text(first_line: str, source: ConceptText, encoding: str) -> bytes:
    """A concept file with a new line 1 and the source's line ending and description unchanged."""
    body = first_line + source.eol + source.rest
    return ((BOM if source.has_bom else "") + body).encode(encoding)
