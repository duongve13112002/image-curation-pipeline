"""Validated settings of the S7 adjudication stage. The client settings (`VlmSettings`) already refuse a role or backend
that holds a sentinel; this adds the values only the stage reads. S7 runs in the `route` mode, which needs fitted values, so
a `fit_from_*` sentinel is refused here too (R-004), and so is a backend whose call budget is still a sentinel (the stage
never sends a request it cannot count, decision 88)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.enums import FIT_FROM_GT
from curation.profile.sentinels import Sentinel

from .chunk_sets import chunk_set_problem
from .errors import VlmConfigError
from .settings import VlmSettings, _bool, _choice, _fraction, _get, _int, _text
from .stage_calibration import (
    CALIBRATION_USES,
    DIGEST_PATTERN,
    USE_COLLECT,
    VLM_DIGEST_KEY,
    VLM_USE_KEY,
    VlmBinding,
)
from .stage_prompts import check_prompt_ids
from .stage_tables import KIND_CANDIDATE, KIND_KEYWORD, KIND_OWN

SCORER, KEYWORD_SCORER = (
    "scorer",
    "keyword_scorer",
)  # protocol-bound: the two roles of the stage (profile role names)
PER_KEYWORD_CALLS, SUBSET_CALL = (
    "per_keyword_calls",
    "subset_call",
)  # protocol-bound: `vlm.keyword_verification.form`
REQUEST_KINDS = (KIND_OWN, KIND_CANDIDATE, KIND_KEYWORD)  # protocol-bound: `vlm_calls.request_kind`
ROLE_OF_KIND = {
    KIND_OWN: SCORER,
    KIND_CANDIDATE: SCORER,
    KIND_KEYWORD: KEYWORD_SCORER,
}  # protocol-bound: the role (so the prompt) each request kind uses (`build_queue`)
TOP_CANDIDATE, SEEDED_CONCEPT = (
    "top_candidate",
    "seeded_concept",
)  # protocol-bound: `vlm.stage.calibration_probes.other_keyword_source`
OTHER_KEYWORD_SOURCES = (TOP_CANDIDATE, SEEDED_CONCEPT)


@dataclass(frozen=True, slots=True)
class CalibrationProbes:
    """Extra keyword requests of a calibration collection (decision 260; T-VLMKINDS). Both fractions 0 is the production
    setting: the queue is then exactly the routed one."""

    seed: int
    other_keyword_fraction: (
        float  # share of clusters asked about a keyword of ANOTHER concept (a construction negative)
    )
    own_keyword_fraction: (
        float  # share of clusters asked about a keyword of their OWN concept (a gold-present positive)
    )
    other_keyword_source: (
        str  # how the other concept is chosen: `top_candidate` (S6's ranking) or `seeded_concept`
    )

    @property
    def enabled(self) -> bool:
        return self.other_keyword_fraction > 0 or self.own_keyword_fraction > 0


@dataclass(frozen=True, slots=True)
class SourceRoot:
    id: str
    root: str
    mode: str


# protocol-bound: the profile keys of the request stream knobs; every VLM request stream (S7, the aesthetic stage) reads
# them from here, so a rename is made in one place
PREFETCH_REQUESTS_KEY = "vlm.stage.prefetch_requests"
COMMIT_ANSWERS_KEY = "vlm.stage.commit_answers"


@dataclass(frozen=True, slots=True)
class StageSettings:
    vlm: VlmSettings
    chunk_requests: int
    chunk_set: str | None  # T-VLMFITID: None = the `vlm/N` layout, a name = `vlm/<name>/N` (`chunk_sets.py`)
    prefetch_requests: int  # T-RESOPT-VLM: requests read and buffered ahead of those in flight
    commit_answers: int  # T-RESOPT-VLM: final answers per answer shard
    calibration_artifact: str
    binding: VlmBinding  # T-VLMCAL: `vlm.stage.calibration_use` and `vlm.stage.calibration_sha256`
    max_calls_per_cluster: int
    keyword_form: str
    keyword_p_min: float
    keyword_auto_accept: (
        bool  # router.keyword_auto_accept: false queues every keyword, true only those not present by score
    )
    sources: tuple[SourceRoot, ...]
    calibration_kinds: Mapping[str, str]  # request kind -> the calibration group (the key's `request_kind`)
    probes: CalibrationProbes
    request_kinds: tuple[
        str, ...
    ]  # T-KWHOLD: the kinds this run sends (`REQUEST_KINDS` order); all three in production

    @property
    def kinds_filtered(self) -> bool:
        return set(self.request_kinds) != set(REQUEST_KINDS)

    def group_of(self, kind: str) -> str:
        """The calibration group of a request kind (two kinds with one group share one map on purpose)."""
        return self.calibration_kinds[kind]

    @classmethod
    def from_config(cls, config: Any, project_root: Any) -> StageSettings:
        vlm = VlmSettings.from_config(config, project_root, (SCORER, KEYWORD_SCORER))
        for backend in vlm.backends.values():
            if backend.budget is None:
                raise VlmConfigError(
                    f"vlm.budget_calls.{backend.name}: holds the sentinel {backend.budget_sentinel!r}; S7 needs "
                    "the call budget before it sends anything (decision 88)"
                )
        check_prompt_ids(vlm.roles[SCORER].prompt_id, vlm.roles[KEYWORD_SCORER].prompt_id)
        form = _choice(config, "vlm.keyword_verification.form", (PER_KEYWORD_CALLS, SUBSET_CALL))
        if form == SUBSET_CALL:
            raise VlmConfigError(
                "vlm.keyword_verification.form: subset_call has no prompt or schema contract yet (experiment A16 "
                "decides it); only per_keyword_calls is implemented"
            )
        binding = vlm_binding_of(config)
        return cls(
            request_kinds=request_kinds_of(config, binding.use),
            vlm=vlm,
            chunk_requests=_int(config, "vlm.stage.chunk_requests", 1),
            chunk_set=chunk_set_of(config),
            prefetch_requests=_int(config, PREFETCH_REQUESTS_KEY, 1),
            commit_answers=_int(config, COMMIT_ANSWERS_KEY, 1),
            calibration_artifact=_plain_name(config, "vlm.stage.calibration_artifact"),
            binding=binding,
            max_calls_per_cluster=_int(config, "vlm.max_calls_per_cluster", 1),
            keyword_form=form,
            keyword_p_min=_fraction(config, "vlm.keyword_verification.p_min"),
            keyword_auto_accept=_bool(config, "router.keyword_auto_accept"),
            sources=_sources(config),
            calibration_kinds=calibration_kinds_of(config),
            probes=CalibrationProbes(
                seed=_int(config, "vlm.stage.calibration_probes.seed", 0),
                other_keyword_fraction=_fraction(
                    config, "vlm.stage.calibration_probes.other_keyword_fraction"
                ),
                own_keyword_fraction=_fraction(config, "vlm.stage.calibration_probes.own_keyword_fraction"),
                other_keyword_source=_choice(
                    config, "vlm.stage.calibration_probes.other_keyword_source", OTHER_KEYWORD_SOURCES
                ),
            ),
        )

    def root_of(self, source_id: str) -> str:
        for s in self.sources:
            if s.id == source_id:
                return s.root
        raise VlmConfigError(f"source {source_id!r} is not in input.sources")


def vlm_binding_of(config: Any) -> VlmBinding:
    """`vlm.stage.calibration_use` (required enum) and `vlm.stage.calibration_sha256` (a `sha256:` digest, or the
    `fit_from_gt` sentinel, which only `collect` accepts: a consuming run needs the digest the fit adopted, T-VLMCAL F2)."""
    use = _choice(config, VLM_USE_KEY, CALIBRATION_USES)
    try:
        raw = config.get(VLM_DIGEST_KEY)
    except KeyError as exc:
        raise VlmConfigError(f"{VLM_DIGEST_KEY}: missing from the profile ({exc})") from None
    if isinstance(raw, Sentinel):
        if use != USE_COLLECT or raw.name != FIT_FROM_GT:
            raise VlmConfigError(
                f"{VLM_DIGEST_KEY}: holds the sentinel {raw.name!r} under {VLM_USE_KEY} {use!r}; only "
                f"{USE_COLLECT!r} runs before the fit, whose overlay sets the digest with the file name"
            )
        return VlmBinding(use, None)
    if not isinstance(raw, str) or re.fullmatch(DIGEST_PATTERN, raw) is None:
        raise VlmConfigError(f"{VLM_DIGEST_KEY}: expected `sha256:` and 64 lowercase hex digits, got {raw!r}")
    return VlmBinding(use, raw)


def request_kinds_of(config: Any, use: str) -> tuple[str, ...]:
    """`vlm.stage.request_kinds` (T-KWHOLD, decision 563): a non-empty list of distinct request kinds, returned in
    `REQUEST_KINDS` order. A subset is a collection-only setting: S8 rebuilds the full routed queue, so an adjudicating run
    that left a kind out would leave S8 without its answers (refused)."""
    raw = _get(config, "vlm.stage.request_kinds")
    if not isinstance(raw, list | tuple) or not raw:
        raise VlmConfigError(
            f"vlm.stage.request_kinds: expected a non-empty list of {list(REQUEST_KINDS)}, got {raw!r}"
        )
    bad = [k for k in raw if k not in REQUEST_KINDS]
    if bad or len(set(raw)) != len(raw):
        raise VlmConfigError(
            f"vlm.stage.request_kinds: each of {list(REQUEST_KINDS)} at most once, got {list(raw)!r}"
        )
    if set(raw) != set(REQUEST_KINDS) and use != USE_COLLECT:
        raise VlmConfigError(
            f"vlm.stage.request_kinds: the subset {list(raw)!r} is accepted only under {VLM_USE_KEY} {USE_COLLECT!r} "
            f"(got {use!r}); a deciding run asks every kind"
        )
    return tuple(k for k in REQUEST_KINDS if k in raw)


def chunk_set_of(config: Any) -> str | None:
    """`vlm.stage.chunk_set`: null (the unnamed `vlm/N` layout) or a shard-id-safe name. The key itself is required: a
    profile without it is refused, never read as null."""
    value = _get(config, "vlm.stage.chunk_set")
    problem = chunk_set_problem(value)
    if problem is not None:
        raise VlmConfigError(f"vlm.stage.chunk_set: {problem}")
    return None if value is None else str(value)


def calibration_kinds_of(config: Any) -> dict[str, str]:
    """`vlm.stage.calibration_kinds`: request kind -> calibration group. Every kind needs a group (a missing or empty one is
    refused, never defaulted); one group name for several kinds pools them on purpose."""
    return {kind: _text(config, f"vlm.stage.calibration_kinds.{kind}") for kind in REQUEST_KINDS}


def _sources(config: Any) -> tuple[SourceRoot, ...]:
    raw = _get(config, "input.sources")
    if not isinstance(raw, list | tuple) or not raw:
        raise VlmConfigError("input.sources: expected a non-empty list")
    out: list[SourceRoot] = []
    for i, item in enumerate(raw):
        where = f"input.sources[{i}]"
        if not isinstance(item, Mapping):
            raise VlmConfigError(f"{where}: expected a mapping")
        for key in ("id", "root", "mode"):
            if not isinstance(item.get(key), str) or not item.get(key):
                raise VlmConfigError(f"{where}.{key}: expected a non-empty text, got {item.get(key)!r}")
        out.append(SourceRoot(item["id"], item["root"], item["mode"]))
    return tuple(out)


def _plain_name(config: Any, path: str) -> str:
    """A plain file name directly under the data root (the profile validates the same shape; repeated for a caller that
    builds the values directly)."""
    value: str = _text(config, path)
    if "/" in value or "\\" in value or value in (".", ".."):
        raise VlmConfigError(
            f"{path}: expected a plain file name directly under the data root, got {value!r}"
        )
    return value
