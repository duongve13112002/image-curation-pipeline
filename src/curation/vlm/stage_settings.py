"""Validated settings of the S7 adjudication stage. The client settings (`VlmSettings`) already refuse a role or backend
that holds a sentinel; this adds the values only the stage reads. S7 runs in the `route` mode, which needs fitted values, so
a `fit_from_*` sentinel is refused here too (R-004), and so is a backend whose call budget is still a sentinel (the stage
never sends a request it cannot count, decision 88)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import VlmConfigError
from .settings import VlmSettings, _bool, _choice, _fraction, _get, _int, _text
from .stage_prompts import check_prompt_ids

SCORER, KEYWORD_SCORER = (
    "scorer",
    "keyword_scorer",
)  # protocol-bound: the two roles of the stage (profile role names)
PER_KEYWORD_CALLS, SUBSET_CALL = (
    "per_keyword_calls",
    "subset_call",
)  # protocol-bound: `vlm.keyword_verification.form`


@dataclass(frozen=True, slots=True)
class SourceRoot:
    id: str
    root: str
    mode: str


@dataclass(frozen=True, slots=True)
class StageSettings:
    vlm: VlmSettings
    chunk_requests: int
    calibration_artifact: str
    max_calls_per_cluster: int
    keyword_form: str
    keyword_p_min: float
    keyword_auto_accept: (
        bool  # router.keyword_auto_accept: false queues every keyword, true only those not present by score
    )
    sources: tuple[SourceRoot, ...]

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
        return cls(
            vlm=vlm,
            chunk_requests=_int(config, "vlm.stage.chunk_requests", 1),
            calibration_artifact=_plain_name(config, "vlm.stage.calibration_artifact"),
            max_calls_per_cluster=_int(config, "vlm.max_calls_per_cluster", 1),
            keyword_form=form,
            keyword_p_min=_fraction(config, "vlm.keyword_verification.p_min"),
            keyword_auto_accept=_bool(config, "router.keyword_auto_accept"),
            sources=_sources(config),
        )

    def root_of(self, source_id: str) -> str:
        for s in self.sources:
            if s.id == source_id:
                return s.root
        raise VlmConfigError(f"source {source_id!r} is not in input.sources")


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
