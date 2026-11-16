"""The user verdicts as the fits read them (T-LABELFIX, decisions 270-272 and 277, R-007; table and import:
`ground_truth/user_verdicts.py`).

Precedence of a label: user verdict, then gold, then construction (and, for the rows that use them, agent labels); a silver or
agent label never replaces a user verdict. `UserVerdicts` holds the table; `for_scenario` binds it to the contents and the
concepts of one scenario, and `ScenarioVerdicts.lookup(content, keywords)` answers a pair builder (`pairs.py`) with a `Hit` or
`None`. A verdict of origin `named_concept` (decision 277) is used only when exactly one concept of the scenario has the
named text (keyword list equal after the profile's normalisation); otherwise it is left out and counted with its reason.
The fit never changes a verdict it does not use: every verdict is reported as used or unused with the reason.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import (
    ORIGIN_NAMED,
    PRESENT,
    UNSURE,
    fold_key,
)

LABEL_SOURCE = (
    "user_verdict"  # protocol-bound: `PairRow.label_source` and the VLM population of an overridden row
)
PRIOR_GOLD, PRIOR_CONSTRUCTION, PRIOR_WRONG_FOLDER, PRIOR_UNKNOWN = (
    "gold_present",
    "construction",
    "own_wrong_folder",
    "unknown_or_partial",
)  # protocol-bound: what the label was before the verdict (count names)
REASON_NO_CONTENT = "content_not_in_these_scenarios"  # protocol-bound: why a verdict was not used
REASON_NOT_INHERITED = "content_changed_copy_not_inherited"
REASON_NOT_BUILT = "pair_not_built"
REASON_UNMATCHED = "named_concept_unmatched"
REASON_AMBIGUOUS = "named_concept_ambiguous"
REASON_NO_TEXT = (
    "asked_text_matches_no_concept_or_keyword"  # the scenario has no concept or keyword with this text
)


@dataclass(frozen=True)
class Hit:
    value: bool | None  # True present, False absent, None unsure (leaves the row out)
    origin: str
    row: int  # index into the verdict table


class UserVerdicts:
    def __init__(self, name: str, rows: Sequence[Mapping[str, Any]], digest: str, compare: Compare) -> None:
        self.name = name
        self.rows = list(rows)
        self.digest = digest
        self.compare = compare
        self._index = {
            (r["content_id"], fold_key(r["keywords"], compare)): i for i, r in enumerate(self.rows)
        }

    def for_scenario(
        self,
        scenario_id: str,
        concepts: Iterable[Sequence[str]],
        contents: Collection[str],
        gold_copies: Mapping[str, Collection[str]],
    ) -> ScenarioVerdicts:
        """`concepts`: the keyword lists of the scenario's S3 concepts; `contents`: its labelled decoded contents;
        `gold_copies`: gold source path -> every decoded content the scenario holds of it (copies included)."""
        concept_lists = [list(words) for words in concepts]
        counts = Counter(fold_key(words, self.compare) for words in concept_lists)
        # every text a pair of this scenario can ask: a concept's keyword set (concept rows) or one keyword (keyword rows)
        askable = set(counts) | {fold_key([w], self.compare) for words in concept_lists for w in words}
        blocked: dict[int, str] = {}
        for i, r in enumerate(self.rows):
            if r["content_id"] not in contents:
                continue
            key = fold_key(r["keywords"], self.compare)
            if r["origin"] == ORIGIN_NAMED:
                n = counts[key]
                if n != 1:
                    blocked[i] = REASON_UNMATCHED if n == 0 else REASON_AMBIGUOUS
            elif key not in askable:
                blocked[i] = REASON_NO_TEXT
        return ScenarioVerdicts(self, scenario_id, frozenset(contents), blocked, gold_copies)

    def report(self, scoped: Sequence[ScenarioVerdicts]) -> dict[str, Any]:
        """What the evidence says about the table: its identity, the rows used and each unused row with its reason."""
        used = set().union(*(s.used for s in scoped)) if scoped else set()
        unused: list[dict[str, Any]] = []
        for i, r in enumerate(self.rows):
            if i in used:
                continue
            reasons = {s.blocked[i] for s in scoped if i in s.blocked}
            if r["content_id"] not in set().union(*(s.contents for s in scoped)):
                moved = any(
                    r["content_id"] not in s.contents and s.gold_copies.get(r["gold_source_relative_path"])
                    for s in scoped
                )
                reason = REASON_NOT_INHERITED if moved else REASON_NO_CONTENT
            elif reasons - {REASON_NO_TEXT}:
                reason = sorted(reasons - {REASON_NO_TEXT})[0]
            elif reasons and all(i in s.blocked for s in scoped if r["content_id"] in s.contents):
                reason = REASON_NO_TEXT  # no scenario holding the image has the text; otherwise its pair was not built
            else:
                reason = REASON_NOT_BUILT
            unused.append(
                {
                    "source_row": r["source_row"],
                    "origin": r["origin"],
                    "keywords": list(r["keywords"]),
                    "verdict": r["verdict"],
                    "reason": reason,
                }
            )
        over_gold: list[dict[str, Any]] = []
        for s in scoped:
            over_gold += [
                o for o in s.over_gold if o not in over_gold
            ]  # the router and VLM builders both note a row
        return {
            "file": self.name,
            "digest": self.digest,
            "rows": len(self.rows),
            "by_verdict": {
                v: sum(1 for r in self.rows if r["verdict"] == v)
                for v in sorted({r["verdict"] for r in self.rows})
            },
            "used": len(used),
            "unused": unused,
            "over_gold": over_gold,
            "scenarios": [s.scenario_id for s in scoped],
        }


@dataclass
class ScenarioVerdicts:
    parent: UserVerdicts
    scenario_id: str
    contents: frozenset[str]
    blocked: dict[int, str]
    gold_copies: Mapping[str, Collection[str]]
    used: set[int] = field(default_factory=set)
    over_gold: list[dict[str, Any]] = field(default_factory=list)

    def lookup(self, content: str, keywords: Sequence[str]) -> Hit | None:
        """The verdict for this image and asked text, or None. `unsure` gives a `Hit` whose value is None (the caller leaves the
        row out and counts it). A named-concept verdict the scenario cannot match to exactly one concept is not offered."""
        i = self.parent._index.get((content, fold_key(keywords, self.parent.compare)))
        if i is None or i in self.blocked:
            return None
        self.used.add(i)
        r = self.parent.rows[i]
        value = None if r["verdict"] == UNSURE else r["verdict"] == PRESENT
        return Hit(value, r["origin"], i)

    def note(
        self, counts: Counter[str], hit: Hit, label: bool, prior: str, content: str, keywords: Sequence[str]
    ) -> bool:
        """Count one verdict by what it would replace; True when the caller applies it. A named concept that gold already
        has adds nothing (counted `named_concept_already_gold`; False: the row stays gold's). A verdict that contradicts
        gold is applied and also listed."""
        name = "present" if label else "absent"
        if hit.origin == ORIGIN_NAMED:
            if label and prior == PRIOR_GOLD:
                counts["named_concept_already_gold"] += 1
                return False
            counts[f"named_concept_{name}_over_{prior}"] += 1
        else:
            counts[f"user_verdict_{name}_over_{prior}"] += 1
        if prior == PRIOR_GOLD and not label:
            counts["user_verdict_over_gold"] += 1
            self.over_gold.append(
                {"scenario": self.scenario_id, "content_id": content, "keywords": list(keywords)}
            )
        return True


def gold_copies(
    labels: Iterable[Mapping[str, Any]], files_by_occ: Mapping[tuple[str, str], Mapping[str, Any]]
) -> dict[str, set[str]]:
    """Gold source path -> the decoded contents of every row of the scenario that comes from it (any label certainty): the
    copies whose pixels differ from the judged image, which a verdict never reaches."""
    out: dict[str, set[str]] = {}
    for row in labels:
        occ = row["occurrence_id"]
        f = files_by_occ.get((occ["source_id"], occ["relative_path"]))
        if f is not None and f.get("content_id") is not None:
            out.setdefault(str(row["source_occurrence_id"]["relative_path"]), set()).add(str(f["content_id"]))
    return out
