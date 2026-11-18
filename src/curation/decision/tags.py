"""Tag text of the run (contracts/README.md `Tags`): a tag is one keyword, verbatim. Keywords equal after the configured
Unicode normalisation and case folding are one tag; the text written is the most frequent spelling among the concept
files of the run, ties broken by the first in sorted order. The book also knows which concepts have VLM-written keyword
text (`keywords_source: generated`, T-CTXGEN), so S8 can mark the tags only such concepts gave. Pure: no I/O."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence

from curation.ground_truth.keywords import Compare

from .errors import DecisionInputError

Concept = tuple[str, int]  # (source_id, concept_ordinal)


def _commonest(spellings: Counter[str]) -> str:
    return min(spellings, key=lambda w: (-spellings[w], w))


class TagBook:
    """The keywords of every concept of the run and the canonical spelling of each folded keyword."""

    def __init__(
        self,
        keywords: Mapping[Concept, Sequence[str]],
        compare: Compare,
        generated: Iterable[Concept] = (),
    ) -> None:
        self._compare = compare
        self._keywords: dict[Concept, tuple[str, ...]] = {c: tuple(k) for c, k in keywords.items()}
        # concepts whose keyword text the VLM wrote (decision 326); naming a concept the run does not have is refused
        self._generated = frozenset(generated)
        unknown = sorted(self._generated - self._keywords.keys())
        if unknown:
            raise DecisionInputError(f"generated concepts {unknown} are not concepts of the run")
        counts: dict[str, Counter[str]] = defaultdict(Counter)
        for words in self._keywords.values():
            for word in words:
                counts[compare.fold(word)][word] += 1
        # most frequent spelling; a tie goes to the first in sorted (code point) order
        self._spelling: dict[str, str] = {folded: _commonest(c) for folded, c in counts.items()}
        # folded keywords some non-generated concept holds (decision 330 Q3: such a keyword is never generated)
        self._real: frozenset[str] = frozenset(
            compare.fold(w) for c, words in self._keywords.items() if c not in self._generated for w in words
        )

    def has(self, concept: Concept) -> bool:
        return concept in self._keywords

    def is_generated(self, concept: Concept) -> bool:
        return concept in self._generated

    def only_generated(self, folded: str) -> bool:
        """True when the run has this folded keyword and every concept holding it is generated (decision 330 Q3)."""
        return folded in self._spelling and folded not in self._real

    def n_keywords(self, concept: Concept) -> int:
        return len(self._keywords[concept])

    def spelling(self, text: str) -> str | None:
        """The canonical tag text of a keyword given in any spelling of the run, or None when the run has no such keyword."""
        return self._spelling.get(self._compare.fold(text))

    def tags_of(self, concept: Concept, indices: Iterable[int] | None = None) -> list[str]:
        """The canonical tags of a concept's keywords (all, or the given indices), in keyword order, distinct."""
        words = self._keywords[concept]
        chosen = range(len(words)) if indices is None else sorted(set(indices))
        out: list[str] = []
        for i in chosen:
            out.append(self._spelling[self._compare.fold(words[i])])
        return list(dict.fromkeys(out))

    def run_keywords(self) -> frozenset[str]:
        """The canonical tag texts of the whole run (what a `keep` verdict may choose from)."""
        return frozenset(self._spelling.values())

    def fold(self, text: str) -> str:
        return self._compare.fold(text)

    def distinct(self, tags: Iterable[str]) -> list[str]:
        """`tags` without repeats of one folded keyword, first spelling kept, order kept."""
        seen: set[str] = set()
        out: list[str] = []
        for tag in tags:
            key = self._compare.fold(tag)
            if key not in seen:
                seen.add(key)
                out.append(tag)
        return out
