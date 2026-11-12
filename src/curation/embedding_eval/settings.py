"""Validated settings of the A4 bake-off (`embedding.bakeoff.*`, `ground_truth.intervals.*`). Every value is a profile
value; a missing, mistyped or out-of-range one is refused with its dotted key (AGENTS.md section 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.enums import CONCEPT_QUERY_KINDS

from .retrieval import POOLINGS
from .stats import INTERVAL_METHODS

LEVELS = ("keyword", "concept")  # protocol-bound: the two retrieval levels the bake-off measures
SIBLINGS = ("count", "exclude")  # protocol-bound (T-020b): whether an image's other gold keywords compete
SCOPES = ("pooled", "unpinned")  # protocol-bound (T-020b): which scored units the verdict uses


class BakeoffConfigError(ValueError):
    """A profile value the bake-off cannot use; the message starts with the dotted key."""


@dataclass(frozen=True, slots=True)
class QueryForm:
    kinds: tuple[str, ...]
    pooling: str

    def label(self) -> str:
        return f"{'+'.join(self.kinds)}/{self.pooling}"


@dataclass(frozen=True, slots=True)
class BakeoffSettings:
    scenario: str  # the scenario kind of labels_gt that is scored
    primary_level: str
    primary_k: int
    siblings: str  # count: the pre-registered keyword metric; exclude: the image's other gold keywords do not compete
    # pooled: every scored unit decides; unpinned: only units of folders absent from the pin file
    verdict_on: str
    pinned: str | None  # ground_truth.split.pinned: the pin file whose folders are the earlier run's
    top_ks: tuple[int, ...]
    forms: tuple[QueryForm, ...]
    resamples: int
    seed: int
    interval_method: str
    confidence: float

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> BakeoffSettings:
        embedding = _block(values, "embedding")
        bake = _block(embedding, "embedding.bakeoff")
        scenario = _get(bake, "embedding.bakeoff", "scenario")
        if not isinstance(scenario, str) or not scenario:
            raise BakeoffConfigError("embedding.bakeoff.scenario must be a scenario kind name")
        primary = _block(bake, "embedding.bakeoff.primary")
        level = _get(primary, "embedding.bakeoff.primary", "level")
        if level not in LEVELS:
            raise BakeoffConfigError(
                f"embedding.bakeoff.primary.level must be one of {list(LEVELS)}, got {level!r}"
            )
        k = _int(primary, "embedding.bakeoff.primary", "k", 1)
        siblings = _get(primary, "embedding.bakeoff.primary", "siblings")
        if siblings not in SIBLINGS:
            raise BakeoffConfigError(
                f"embedding.bakeoff.primary.siblings must be one of {list(SIBLINGS)}, got {siblings!r}"
            )
        if siblings == "exclude" and level != "keyword":
            raise BakeoffConfigError(
                f"embedding.bakeoff.primary.siblings: exclude applies to the keyword level only, level is {level!r}"
            )
        scope = _get(bake, "embedding.bakeoff", "verdict_on")
        if scope not in SCOPES:
            raise BakeoffConfigError(
                f"embedding.bakeoff.verdict_on must be one of {list(SCOPES)}, got {scope!r}"
            )
        ks = _get(bake, "embedding.bakeoff", "top_ks")
        if (
            not isinstance(ks, list | tuple)
            or not ks
            or len(set(ks)) != len(ks)
            or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in ks)
        ):
            raise BakeoffConfigError(
                "embedding.bakeoff.top_ks must be a non-empty list of distinct integers >= 1"
            )
        if k not in ks:
            raise BakeoffConfigError(f"embedding.bakeoff.primary.k ({k}) must be one of top_ks {list(ks)}")
        forms_raw = _get(bake, "embedding.bakeoff", "query_forms")
        if not isinstance(forms_raw, list | tuple) or not forms_raw:
            raise BakeoffConfigError("embedding.bakeoff.query_forms must be a non-empty list")
        forms: list[QueryForm] = []
        for n, item in enumerate(forms_raw):
            where = f"embedding.bakeoff.query_forms[{n}]"
            if not isinstance(item, Mapping):
                raise BakeoffConfigError(f"{where} must be a mapping")
            kinds = _get(item, where, "kinds")
            if (
                not isinstance(kinds, list | tuple)
                or not kinds
                or len(set(kinds)) != len(kinds)
                or any(x not in CONCEPT_QUERY_KINDS for x in kinds)
            ):
                raise BakeoffConfigError(
                    f"{where}.kinds must be a non-empty list of distinct values of {list(CONCEPT_QUERY_KINDS)}"
                )
            pooling = _get(item, where, "pooling")
            if pooling not in POOLINGS:
                raise BakeoffConfigError(f"{where}.pooling must be one of {list(POOLINGS)}, got {pooling!r}")
            forms.append(QueryForm(tuple(kinds), pooling))
        if len({(f.kinds, f.pooling) for f in forms}) != len(forms):
            raise BakeoffConfigError("embedding.bakeoff.query_forms lists a form twice")
        boot = _block(bake, "embedding.bakeoff.bootstrap")
        gt = _block(values, "ground_truth")
        split = _block(gt, "ground_truth.split")
        if "pinned" not in split:
            raise BakeoffConfigError("ground_truth.split.pinned is missing")
        pinned = split["pinned"]
        if pinned is not None and (not isinstance(pinned, str) or not pinned):
            raise BakeoffConfigError(f"ground_truth.split.pinned must be null or a path, got {pinned!r}")
        if scope == "unpinned" and pinned is None:
            raise BakeoffConfigError(
                "embedding.bakeoff.verdict_on: unpinned needs ground_truth.split.pinned (the earlier run's folders)"
            )
        intervals = _block(gt, "ground_truth.intervals")
        method = _get(intervals, "ground_truth.intervals", "method")
        if method not in INTERVAL_METHODS:
            raise BakeoffConfigError(
                f"ground_truth.intervals.method must be one of {list(INTERVAL_METHODS)}, got {method!r}"
            )
        confidence = _get(intervals, "ground_truth.intervals", "confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, int | float) or not 0 < confidence < 1:
            raise BakeoffConfigError(
                f"ground_truth.intervals.confidence must be in (0, 1), got {confidence!r}"
            )
        return cls(
            scenario=scenario,
            primary_level=level,
            primary_k=k,
            siblings=siblings,
            verdict_on=scope,
            pinned=pinned,
            top_ks=tuple(ks),
            forms=tuple(forms),
            resamples=_int(boot, "embedding.bakeoff.bootstrap", "resamples", 1),
            seed=_int(boot, "embedding.bakeoff.bootstrap", "seed", 0),
            interval_method=method,
            confidence=float(confidence),
        )

    @classmethod
    def from_config(cls, config: Any) -> BakeoffSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))


def _block(values: Mapping[str, Any], where: str) -> Mapping[str, Any]:
    key = where.rpartition(".")[2]
    node = values.get(key)
    if not isinstance(node, Mapping):
        raise BakeoffConfigError(f"{where} must be a mapping")
    return node


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise BakeoffConfigError(f"{where}.{key} is missing")
    value = block[key]
    if value is None:
        raise BakeoffConfigError(f"{where}.{key} must not be null")
    return value


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise BakeoffConfigError(f"{where}.{key} must be an integer >= {low}, got {value!r}")
    return value
