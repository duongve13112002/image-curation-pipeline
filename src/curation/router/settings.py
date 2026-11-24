"""Validated S6 profile settings. Unfitted cuts are permitted only under decision 223; other sentinels are refused."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from curation.probe.errors import ProbeConfigError
from curation.probe.settings import DecisionProbe, RouterProbe
from curation.profile.model import ROUTER_FEATURES
from curation.profile.sentinels import Sentinel

from .errors import RouterConfigError

# protocol-bound: the evidence features a calibrator may use (contracts/schemas/router_calibrator.v0.schema.json); one
# list with the profile's enum
FEATURES = ROUTER_FEATURES
# protocol-bound (T-REFINFO B5): the reference features of S3 `reference_scores`. Decision 292 (T-REFFALLBACK): only the
# reference head (`router.reference.features`) uses them, and it scores only pairs whose concept has references; a z
# that is still null there (no scale) takes that head's fitted fill
REFERENCE_FEATURES = ("ref_centroid_z", "ref_max_z", "ref_topm_z")
# protocol-bound: S3 gives a keyword only its score, z and rank (contracts/README.md `keyword_scores`), so the keyword
# head can use these and no other feature
KEYWORD_FEATURES = ("rank_fraction", "z", "is_own")
# protocol-bound: the model families the artifact format can carry
KINDS = ("logistic", "gbm")
FOLDER, FREE_STYLE = "folder", "free_style"  # protocol-bound: `input.sources[].mode`


@dataclass(frozen=True, slots=True)
class SourceMode:
    id: str
    mode: str


@dataclass(frozen=True, slots=True)
class ReferenceSettings:
    """`router.reference` (T-REFFALLBACK, decision 292): the head and cuts of the pairs whose concept has references.
    A cut is None only while unfitted under decision 223 (as the cuts of `RouterSettings`)."""

    features: tuple[str, ...]
    artifact: str
    present_p_min: float | None
    absent_p_max: float | None
    absent_proto_cos_max: float | None
    candidate_p_min: float


@dataclass(frozen=True, slots=True)
class RouterSettings:
    kind: str
    features: tuple[str, ...]
    keyword_features: tuple[str, ...]
    artifact: str
    present_auto_accept: bool
    keyword_auto_accept: bool
    present_p_min: float | None
    absent_p_max: float | None
    absent_proto_cos_max: float | None
    candidate_p_min: float
    # None: an unfitted cut while `keyword_auto_accept` is false (no keyword is kept by score)
    keyword_present_p_min: float | None
    precision_target: float
    top_k: int
    sources: tuple[SourceMode, ...]
    workers: int
    # router.candidates.reference_ann (T-REFINFO B5): the concepts S3 found by reference ANN join the candidates
    reference_ann: bool
    # router.reference (T-REFFALLBACK, decision 292); None: references off, every pair takes the head and cuts above
    reference: ReferenceSettings | None = None
    # T-032 (decision 461): `router.probe` with the stage settings; None while `concepts.probe.enabled` is false
    probe: RouterProbe | None = None
    # T-032: a probe cut (use A here, B or C in S8) is fitted, so the probe calibrator file must exist
    probe_calibrator_required: bool = False

    @property
    def reads_references(self) -> bool:
        """True when S6 reads S3 `reference_scores`: the reference branch is on (`reference_ann` needs it)."""
        return self.reference is not None

    def branch(self, has_references: bool) -> RouterSettings:
        """The settings whose cuts apply to a pair: the reference cuts when its concept has references and the branch
        is on, else these (the no-reference branch, unchanged)."""
        ref = self.reference
        if not has_references or ref is None:
            return self
        return replace(
            self,
            present_p_min=ref.present_p_min,
            absent_p_max=ref.absent_p_max,
            absent_proto_cos_max=ref.absent_proto_cos_max,
            candidate_p_min=ref.candidate_p_min,
        )

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> RouterSettings:
        router = _block(values, "router")
        cal = _block(router, "router.calibrator", name="calibrator")
        kind = _text(cal, "router.calibrator", "kind")
        if kind not in KINDS:
            raise RouterConfigError(
                f"router.calibrator.kind must be one of {', '.join(KINDS)}, got {kind!r} "
                "(the fitted artifact format carries these model families only)"
            )
        features = _names(cal, "router.calibrator", "features", FEATURES)
        check_calibrator_features(features, RouterConfigError)
        keyword_features = _names(cal, "router.calibrator", "keyword_features", KEYWORD_FEATURES)
        candidates = _block(router, "router.candidates", name="candidates")
        reference_ann = _get(candidates, "router.candidates", "reference_ann")
        if not isinstance(reference_ann, bool):
            raise RouterConfigError(
                f"router.candidates.reference_ann must be a boolean, got {reference_ann!r}"
            )
        present_auto_accept = _get(router, "router", "present_auto_accept")
        if not isinstance(present_auto_accept, bool):
            raise RouterConfigError("router.present_auto_accept must be a boolean")
        reference: ReferenceSettings | None = None
        if "reference" in router:
            rb = _block(router, "router.reference", name="reference")
            ref_features = _names(rb, "router.reference", "features", FEATURES)
            check_reference_head_features(ref_features, RouterConfigError)
            ref_present, ref_absent, ref_proto = _cuts(rb, "router.reference", present_auto_accept)
            reference = ReferenceSettings(
                features=ref_features,
                artifact=_filename(rb, "router.reference", "artifact"),
                present_p_min=ref_present,
                absent_p_max=ref_absent,
                absent_proto_cos_max=ref_proto,
                candidate_p_min=_fraction(rb, "router.reference", "candidate_p_min"),
            )
            if reference.artifact == _filename(cal, "router.calibrator", "artifact"):
                raise RouterConfigError(
                    "router.reference.artifact must differ from router.calibrator.artifact: the two branches have "
                    "their own files (decision 292)"
                )
        elif reference_ann:
            raise RouterConfigError(REFERENCE_ANN_NEEDS_BLOCK)
        keyword_auto_accept = _get(router, "router", "keyword_auto_accept")
        if not isinstance(keyword_auto_accept, bool):
            raise RouterConfigError("router.keyword_auto_accept must be a boolean")
        if keyword_auto_accept and not present_auto_accept:
            # D3 (T-KWLEAK): keeping a keyword by score while the composite is verified is the asymmetry that kept
            # a multi-keyword image on weaker evidence than a single-concept one (R-001, decision 210)
            raise RouterConfigError(
                "router.keyword_auto_accept is true while router.present_auto_accept is false: "
                "a keyword must not be kept by score alone when the present head is verified (decision 210)"
            )
        present, absent, proto = _cuts(router, "router", present_auto_accept)
        # T-REFITFIX (decision 223 analogue): the keyword cut drives no decision while `keyword_auto_accept` is false (S7 asks
        # every keyword), so it may stay a `fit_from_gt` sentinel then; with auto-accept on it is a real cut and a sentinel
        # (or any non-number) is refused by `_fraction`
        raw_keyword = router.get("keyword_present_p_min")
        keyword_cut = (
            None
            if not keyword_auto_accept
            and isinstance(raw_keyword, Sentinel)
            and raw_keyword.name == "fit_from_gt"
            else _fraction(router, "router", "keyword_present_p_min")
        )
        sources = _sources(values)
        runtime = _block(values, "runtime")
        workers_raw = _get(runtime, "runtime", "cpu_workers")
        if workers_raw == "auto":
            workers = os.cpu_count() or 1
        elif _is_int(workers_raw) and workers_raw >= 1:
            workers = int(workers_raw)
        else:
            raise RouterConfigError(
                f"runtime.cpu_workers must be 'auto' or an integer >= 1, got {workers_raw!r}"
            )
        concepts = _block(values, "concepts")
        try:
            probe = RouterProbe.from_values(values)
            decision_probe = DecisionProbe.from_values(values)
        except ProbeConfigError as exc:
            raise RouterConfigError(str(exc)) from None
        decision_cuts = (
            ()
            if decision_probe is None
            else (*decision_probe.doubt_p_max.view().values(), *decision_probe.confirm_p_min.view().values())
        )
        probe_required = probe is not None and (probe.any_fitted or any(v is not None for v in decision_cuts))
        return cls(
            kind=kind,
            features=features,
            keyword_features=keyword_features,
            artifact=_filename(cal, "router.calibrator", "artifact"),
            present_auto_accept=present_auto_accept,
            keyword_auto_accept=keyword_auto_accept,
            present_p_min=present,
            absent_p_max=absent,
            absent_proto_cos_max=proto,
            candidate_p_min=_fraction(router, "router", "candidate_p_min"),
            keyword_present_p_min=keyword_cut,
            precision_target=_fraction(router, "router", "precision_target", open_low=True),
            top_k=_int(concepts, "concepts", "top_k", 1),
            sources=sources,
            workers=workers,
            reference_ann=reference_ann,
            reference=reference,
            probe=probe,
            probe_calibrator_required=probe_required,
        )

    @classmethod
    def from_config(cls, config: Any) -> RouterSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def source_mode(self, source_id: str) -> str:
        for s in self.sources:
            if s.id == source_id:
                return s.mode
        raise RouterConfigError(f"source {source_id!r} is not in input.sources")

    @property
    def mid(self) -> float | None:
        """The middle of the two edges of the cheap decision: the most uncertain probability (priority = closeness)."""
        if self.absent_p_max is None or self.present_p_min is None:
            return None
        return (self.absent_p_max + self.present_p_min) / 2


REFERENCE_ANN_NEEDS_BLOCK = (
    "router.candidates.reference_ann is true without router.reference: the concepts the reference ANN finds have "
    "references, so the reference branch must score them (decision 292)"
)


def check_calibrator_features(features: tuple[str, ...], error: Callable[[str], Exception]) -> None:
    """Refuse a reference feature in `router.calibrator.features` (S6 and the fit share it): the no-reference head
    stays the head of a run without references (decision 292)."""
    used = [n for n in features if n in REFERENCE_FEATURES]
    if used:
        raise error(
            f"router.calibrator.features holds {used}: reference features belong to router.reference.features, the head "
            "of the pairs whose concept has references; the no-reference head keeps the features of a run without "
            "references (decision 292)"
        )


def check_reference_head_features(features: tuple[str, ...], error: Callable[[str], Exception]) -> None:
    """Refuse a `router.reference.features` list without a reference feature: it would be a second no-reference head."""
    if not any(n in REFERENCE_FEATURES for n in features):
        raise error(
            f"router.reference.features must hold at least one of {', '.join(REFERENCE_FEATURES)}, got "
            f"{list(features)!r} (decision 292)"
        )


def _cuts(
    block: Mapping[str, Any], where: str, present_auto_accept: bool
) -> tuple[float | None, float | None, float | None]:
    """`present_p_min`, `absent_p_max`, `absent_proto_cos_max` of `router` or `router.reference`; decision 223: while
    `present_auto_accept` is false and `present_p_min` is unfitted, the three may stay `fit_from_gt` (None)."""
    raw_present = block.get("present_p_min")
    unfitted = (
        not present_auto_accept and isinstance(raw_present, Sentinel) and raw_present.name == "fit_from_gt"
    )
    present = None if unfitted else _fraction(block, where, "present_p_min")
    raw_absent = block.get("absent_p_max")
    absent = (
        None
        if unfitted and isinstance(raw_absent, Sentinel) and raw_absent.name == "fit_from_gt"
        else _fraction(block, where, "absent_p_max")
    )
    raw_proto = block.get("absent_proto_cos_max")
    proto = (
        None
        if unfitted and isinstance(raw_proto, Sentinel) and raw_proto.name == "fit_from_gt"
        else _number(block, where, "absent_proto_cos_max", -1.0, 1.0)
    )
    if absent is not None and present is not None and not absent < present:
        raise RouterConfigError(
            f"{where}.absent_p_max ({absent}) must be below {where}.present_p_min ({present}): the bands must not overlap"
        )
    return present, absent, proto


def _sources(values: Mapping[str, Any]) -> tuple[SourceMode, ...]:
    block = _block(values, "input")
    raw = _get(block, "input", "sources")
    if not isinstance(raw, list | tuple) or not raw:
        raise RouterConfigError("input.sources must be a non-empty list")
    out: list[SourceMode] = []
    for i, item in enumerate(raw):
        where = f"input.sources[{i}]"
        if not isinstance(item, Mapping):
            raise RouterConfigError(f"{where} must be a mapping")
        sid = _text(item, where, "id")
        mode = _text(item, where, "mode")
        if mode not in (FOLDER, FREE_STYLE):
            raise RouterConfigError(f"{where}.mode must be {FOLDER} or {FREE_STYLE}, got {mode!r}")
        out.append(SourceMode(sid, mode))
    if len({s.id for s in out}) != len(out):
        raise RouterConfigError("input.sources ids must be unique")
    return tuple(out)


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise RouterConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise RouterConfigError(
            f"{where}.{key} still holds the sentinel {value.name!r}; S6 needs the fitted value (R-004), run the fit mode"
        )
    if value is None:
        raise RouterConfigError(f"{where}.{key} must not be null")
    return value


def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    key = name or where
    if key not in values:
        raise RouterConfigError(f"{where} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise RouterConfigError(f"{where} must be a mapping")
    return block


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and abs(value) != float("inf")
    )


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if not _is_int(value) or value < low:
        raise RouterConfigError(f"{where}.{key} must be an integer >= {low}, got {value!r}")
    return int(value)


def _number(block: Mapping[str, Any], where: str, key: str, low: float, high: float) -> float:
    value = _get(block, where, key)
    if not _is_number(value) or not low <= value <= high:
        raise RouterConfigError(f"{where}.{key} must be a number in [{low}, {high}], got {value!r}")
    return float(value)


def _fraction(block: Mapping[str, Any], where: str, key: str, *, open_low: bool = False) -> float:
    value = _number(block, where, key, 0.0, 1.0)
    if open_low and value <= 0.0:
        raise RouterConfigError(f"{where}.{key} must be in (0, 1], got {value!r}")
    return value


def _text(block: Mapping[str, Any], where: str, key: str) -> str:
    value = _get(block, where, key)
    if not isinstance(value, str) or not value.strip():
        raise RouterConfigError(f"{where}.{key} must be a non-empty text, got {value!r}")
    return value


def _filename(block: Mapping[str, Any], where: str, key: str) -> str:
    value = _text(block, where, key)
    if "/" in value or "\\" in value or value in (".", ".."):
        raise RouterConfigError(
            f"{where}.{key} must be a plain file name directly under the data root, got {value!r}"
        )
    return value


def _names(block: Mapping[str, Any], where: str, key: str, allowed: tuple[str, ...]) -> tuple[str, ...]:
    value = _get(block, where, key)
    if not isinstance(value, list | tuple) or not value:
        raise RouterConfigError(f"{where}.{key} must be a non-empty list")
    names = tuple(value)
    bad = [n for n in names if n not in allowed]
    if bad or len(set(names)) != len(names):
        raise RouterConfigError(
            f"{where}.{key} must hold distinct names of {', '.join(allowed)}, got {list(names)!r}"
        )
    return names
