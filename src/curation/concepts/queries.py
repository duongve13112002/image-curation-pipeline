"""The texts S3 encodes: per concept the queries of `embedding.concept_queries`, and the distinct keyword texts (shared by
every folder that holds them, so a keyword is encoded and measured once). The format comes from `concepts.query_text`;
nothing here knows a word of any language (R-032): a text is the configured join of verbatim keywords and description."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from .discover import Concept
from .settings import QueryText

KIND_KEYWORD = "keyword"  # protocol-bound: the `kind` of a keyword's own text (the concept kinds are CONCEPT_QUERY_KINDS)


@dataclass(frozen=True, slots=True)
class QueryRow:
    concept_ordinal: int | None  # None for a keyword text
    kind: str
    text: str
    text_hash: str


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def query_text(concept: Concept, kind: str, fmt: QueryText) -> str:
    """`name`: the keywords joined. `name_and_description`: the name, the join and the description; a concept without a
    description has the name alone (the same text, so a mean over both kinds is unchanged)."""
    name = fmt.keyword_join.join(concept.keywords)
    out = name
    if kind == "name_and_description" and concept.description:
        out = f"{name}{fmt.description_join}{concept.description}"
    return out.lower() if fmt.lowercase else out


def keyword_text(keyword: str, fmt: QueryText) -> str:
    return keyword.lower() if fmt.lowercase else keyword


def build_queries(concepts: Sequence[Concept], kinds: Sequence[str], fmt: QueryText) -> list[QueryRow]:
    """Concept queries in (concept, kind) order, then the distinct keyword texts in first-seen order."""
    rows: list[QueryRow] = []
    for ordinal, c in enumerate(concepts):
        for kind in kinds:
            text = query_text(c, kind, fmt)
            rows.append(QueryRow(ordinal, kind, text, text_hash(text)))
    seen: set[str] = set()
    for c in concepts:
        for k in c.keywords:
            text = keyword_text(k, fmt)
            h = text_hash(text)
            if h not in seen:
                seen.add(h)
                rows.append(QueryRow(None, KIND_KEYWORD, text, h))
    return rows


def concept_text_hashes(rows: Sequence[QueryRow], n_concepts: int) -> list[str]:
    """One hash per concept over its query texts: a changed keyword or description changes it (the `concepts`
    column `text_hash`)."""
    hashes = [hashlib.sha256() for _ in range(n_concepts)]
    for r in rows:
        if r.concept_ordinal is not None:
            hashes[r.concept_ordinal].update(
                r.kind.encode("ascii") + b"\0" + r.text_hash.encode("ascii") + b"\0"
            )
    return [h.hexdigest() for h in hashes]
