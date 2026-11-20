"""The monitoring sample of the occurrences S8 kept in doubt (T-NOREVIEW, decision 291; R-001, R-031, R-034).

With `decision.uncertain_action: keep_flagged` an occurrence still in doubt is kept with the `uncertain` flag and a
`review_queue` row of status `flagged`; it is never sent to review as a whole. `review-export` draws from those rows at
most `review.monitor_sample_max` items per run, so the judges watch the quality of what was kept:

- **deterministic, fixed by the data (decision 394):** an item's key is SHA-256 of the profile's
  `review.monitor_sample_seed` and the item (occurrence and content id); no random state and no run id, so the same pool
  and seed give the same sample under every run id and a rerun never draws a fresh one (the export also does not send an
  item that already has a verdict, so it never asks again about it);
- **stratified:** an item belongs to one stratum per reason code it carries and to `queue:<queue_reason>`; the strata
  take turns in sorted order (`choose(covered)` can serve uncovered strata first; the export does not use it), each
  taking its smallest-key item not yet chosen, so every stratum is seen as soon as the cap allows;
- **bounded and resumable:** the export puts the items already sent as monitoring items in the run's batches back as
  candidates, chooses with the whole cap and sends only the chosen ones not yet sent, so an export resumed after a
  partial write chooses the same sample as one uninterrupted export, never sends more than the cap in total and, once
  it is reached, nothing new;
- **streaming:** each stratum keeps only its `budget` smallest keys (an item past them can never be chosen: a stratum
  skips only items that are already chosen, which count against the same budget), so memory is bounded by the budget
  times the strata, never the pool.

The judge is not told that an item is a monitoring item (the batch row carries `monitor_sample`, the prompt does not);
it may still infer it from the queue reason or reason codes the prompt shows (review F4, backlog).
The quality summary counts the effective verdicts of the sent monitoring items by stratum."""

from __future__ import annotations

import bisect
import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import count
from typing import Any

SALT = "review.monitor.v2"  # artifact-bound: bumping it changes every monitoring key (v2: the run id left the key)
QUEUE_STRATUM = "queue:"  # protocol-bound: prefix of the queue-reason strata (reason codes are upper case)
KEEP, REJECT = "keep", "reject"  # protocol-bound: `agent_reviews.verdict`

ItemKey = tuple[str, str, str | None]  # source id, relative path, content id


def item_key(seed: int, item: ItemKey) -> str:
    """The sampling key of one item: a pure function of the seed and the item (NUL-separated, so no path or id can
    collide with another split of the fields). The review run id is not part of it (decision 394)."""
    source, path, content = item
    raw = "\0".join((SALT, str(seed), source, path, content or "")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def strata_of(queue_reason: str, reasons: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({QUEUE_STRATUM + queue_reason, *reasons}))


@dataclass(frozen=True, slots=True)
class Candidate:
    key: str
    item: ItemKey
    strata: tuple[str, ...]
    row: Any = field(default=None, compare=False)  # the `review_queue` row it came from


class SampleBuilder:
    """Collects the pool one candidate at a time and chooses the sample (see the module docstring)."""

    def __init__(self, budget: int | None) -> None:
        if budget is not None and budget < 0:
            raise ValueError(f"budget must be None or >= 0, got {budget}")
        self.budget = budget
        self.pool = 0
        self._lists: dict[str, list[tuple[str, int, Candidate]]] = {}
        self._seq = count()

    def add(self, cand: Candidate) -> None:
        self.pool += 1
        if self.budget == 0:
            return
        for s in cand.strata:
            kept = self._lists.setdefault(s, [])
            if self.budget is not None and len(kept) >= self.budget and cand.key >= kept[-1][0]:
                continue
            bisect.insort(kept, (cand.key, next(self._seq), cand))
            if self.budget is not None and len(kept) > self.budget:
                kept.pop()

    def per_stratum(self) -> dict[str, list[Candidate]]:
        """Every stratum's own kept list (its `budget` smallest keys, smallest first): the per-stratum quota the audit sample
        (T-024) needs, where `choose` caps the TOTAL and lets strata take turns."""
        return {s: [c for _, _, c in kept] for s, kept in sorted(self._lists.items())}

    def choose(self, covered: Iterable[str] = ()) -> list[Candidate]:
        """The sample, sorted by item; `covered` are the strata earlier monitoring items of the run already hold."""
        seen = set(covered)
        order = sorted(s for s in self._lists if s not in seen) + sorted(s for s in self._lists if s in seen)
        picked: dict[ItemKey, Candidate] = {}
        pos = dict.fromkeys(order, 0)
        progress = True
        while progress and (self.budget is None or len(picked) < self.budget):
            progress = False
            for s in order:
                if self.budget is not None and len(picked) >= self.budget:
                    break
                kept, i = self._lists[s], pos[s]
                while i < len(kept) and kept[i][2].item in picked:
                    i += 1
                if i < len(kept):
                    cand = kept[i][2]
                    picked[cand.item] = cand
                    i += 1
                    progress = True
                pos[s] = i
        return sorted(picked.values(), key=lambda c: (c.item[0], c.item[1], c.item[2] or ""))


def choose_sample(
    pool: Iterable[Candidate], *, cap: int | None, sent: int = 0, covered: Iterable[str] = ()
) -> list[Candidate]:
    """At most `cap - sent` candidates of `pool` (all of them when `cap` is None)."""
    builder = SampleBuilder(None if cap is None else max(0, cap - sent))
    for cand in pool:
        builder.add(cand)
    return builder.choose(covered)


def quality_summary(
    items: Sequence[tuple[ItemKey, Sequence[str]]], verdicts: Mapping[ItemKey, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Per stratum of the sent monitoring items: how many were sent, the effective verdicts by kind, and the agreement
    (the share of `keep` among the `keep` and `reject` verdicts: the pipeline kept every one of them; null before any)."""
    out: dict[str, dict[str, Any]] = {}
    for item, strata in items:
        verdict = verdicts.get(item)
        for s in strata:
            row = out.setdefault(s, {"sent": 0, "verdicts": {}, "agreement": None})
            row["sent"] += 1
            if verdict is not None:
                v = str(verdict["verdict"])
                row["verdicts"][v] = row["verdicts"].get(v, 0) + 1
    for row in out.values():
        keep, reject = row["verdicts"].get(KEEP, 0), row["verdicts"].get(REJECT, 0)
        row["agreement"] = None if keep + reject == 0 else keep / (keep + reject)
        row["verdicts"] = dict(sorted(row["verdicts"].items()))
    return dict(sorted(out.items()))


__all__ = ["Candidate", "SampleBuilder", "choose_sample", "item_key", "quality_summary", "strata_of"]
