"""Validated settings of stage S8 (docs/stages/S8-policy.md). Values come from the profile; missing, mistyped and
out-of-range values are refused with their dotted key (AGENTS.md section 5). Fitted VLM cut points come from `fit` and
their sentinels are refused (R-004). The router absent probability cut may remain `fit_from_gt`; it supplies no absent
signal until fitted. Nothing here imports torch."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.ground_truth.keywords import Compare
from curation.probe.errors import ProbeConfigError
from curation.probe.settings import DecisionProbe
from curation.profile.enums import DOUBT_KINDS, REJECT_MIN_JUDGES_FLOOR, UNCERTAIN_ACTIONS
from curation.profile.sentinels import Sentinel
from curation.profile.waits import local_interval
from curation.source_mode import effective_mode, folder_of

from .errors import DecisionConfigError

# protocol-bound: S8 stage hash; v9 = decision 397 (user-only reject reason); v10 = T-KWFIX, the own and candidate present
# cuts count a value one rounding error below the cut at the cut (`cuts.at_or_above`)
POLICY_SALT = b"decisions.policy.v12"
# protocol-bound: S8 stage hash of a probe-on profile; v1 = a stored review verdict wins over every probe use (T-032 step 7)
PROBE_POLICY_SALT = b"decisions.probe.v1"

FOLDER, FREE_STYLE = "folder", "free_style"  # protocol-bound: `input.sources[].mode`
NORMALIZATIONS = ("NFC", "NFD", "NFKC", "NFKD")  # protocol-bound: `unicodedata.normalize` forms


@dataclass(frozen=True, slots=True)
class SourceMode:
    id: str
    mode: str


@dataclass(frozen=True, slots=True)
class DecisionSettings:
    vlm_present_p_min: float  # the OWN kind's cuts (own requests have their own calibration, T-VLMKINDS)
    vlm_absent_p_max: float
    # the CANDIDATE kind's cuts, on the candidate map's scale. None: still `fit_from_gt`, so no candidate answer is `present`
    # (or `absent`) and every asked candidate stays `UNCERTAIN`, which goes to review (R-001)
    vlm_candidate_present_p_min: float | None
    vlm_candidate_absent_p_max: float | None
    router_absent_p_max: float | None  # None means no fitted router signal for an own-concept rejection
    # router.candidate_strong_p_min (T-CANDKEYS, decision 242). None: unfitted, so no candidate has S6 score evidence for a
    # retag and every candidate that would need it goes to review
    candidate_strong_p_min: float | None
    keyword_auto_accept: (
        bool  # router.keyword_auto_accept: false = a keyword is kept on a calibrated VLM yes only
    )
    review_budget_fraction: float
    # decision.uncertain_action (T-NOREVIEW, decision 291): doubt kind -> `review` or `keep_flagged`, every kind listed
    uncertain_action: Mapping[str, str]
    # decision.reject_min_judges (decision 375): independent judges that must reject before a review reject removes an image
    reject_min_judges: int
    # decision.user_reject_final (decision 387, R-007): the user's own review `reject` removes the image alone
    user_reject_final: bool
    workers: int
    timeout_s: float
    teardown_timeout_s: float
    max_tags: int | None
    add_parent_tag: bool
    compare: Compare
    sources: tuple[SourceMode, ...]
    signal_weights: Mapping[str, int]  # flag -> signals S5 required to agree (decision 214); see `Policy`
    max_calls_per_cluster: int  # of the S7 queue S8 rebuilds, to tell "not asked" from "unadjudicated"
    scorer_prompt_id: str
    keyword_prompt_id: str
    chunk_set: str | None  # vlm.stage.chunk_set: the S7 chunk set S8 reads (None: the unnamed `vlm/N` layout)
    verdict_schema: str
    config_hash: str  # of the whole profile (written to every decision)
    stage_hash: str  # S8 result inputs and policy version
    cluster_index_max_bytes: int
    # T-032 (decision 461): `decision.probe` (uses B and C); None while `concepts.probe.enabled` is false or every cut
    # holds its sentinel. Fitted cuts enter `stage_hash_input("S8")` through their read rule, with the probe salt
    probe: DecisionProbe | None = None

    @classmethod
    def from_values(
        cls, values: Mapping[str, Any], *, config_hash: str, stage_input: bytes
    ) -> DecisionSettings:
        decision = _block(values, "decision")
        present = _fraction(decision, "decision", "vlm_present_p_min")
        absent = _fraction(decision, "decision", "vlm_absent_p_max")
        if not absent < present:
            raise DecisionConfigError(
                f"decision.vlm_absent_p_max ({absent}) must be below decision.vlm_present_p_min ({present}): "
                "the VLM bands must not overlap"
            )
        cand_present = _fraction_or_unfitted(decision, "vlm_candidate_present_p_min")
        cand_absent = _fraction_or_unfitted(decision, "vlm_candidate_absent_p_max")
        if cand_present is not None and cand_absent is not None and not cand_absent < cand_present:
            raise DecisionConfigError(
                f"decision.vlm_candidate_absent_p_max ({cand_absent}) must be below decision.vlm_candidate_present_p_min "
                f"({cand_present}): the candidate bands must not overlap"
            )
        run = _block(decision, "decision.run", name="run")
        runtime = _block(values, "runtime")
        router = _block(values, "router")
        raw_router_absent = router.get("absent_p_max")
        router_absent = (
            None
            if isinstance(raw_router_absent, Sentinel) and raw_router_absent.name == "fit_from_gt"
            else _fraction(router, "router", "absent_p_max")
        )
        raw_strong = router.get("candidate_strong_p_min")
        candidate_strong = (
            None
            if isinstance(raw_strong, Sentinel) and raw_strong.name == "fit_from_gt"
            else _fraction(router, "router", "candidate_strong_p_min")
        )
        keyword_auto_accept = _get(router, "router", "keyword_auto_accept")
        if not isinstance(keyword_auto_accept, bool):
            raise DecisionConfigError(
                f"router.keyword_auto_accept must be true or false, got {keyword_auto_accept!r}"
            )
        concepts = _block(values, "concepts")
        max_tags = concepts.get("max_tags", _MISSING)
        if max_tags is _MISSING:
            raise DecisionConfigError("concepts.max_tags is missing")
        if max_tags is not None and (not _is_int(max_tags) or max_tags < 1):
            raise DecisionConfigError(f"concepts.max_tags must be null or an integer >= 1, got {max_tags!r}")
        parent = _get(concepts, "concepts", "add_parent_tag")
        if not isinstance(parent, bool):
            raise DecisionConfigError(f"concepts.add_parent_tag must be true or false, got {parent!r}")
        vlm = _block(values, "vlm")
        roles = _block(vlm, "vlm.roles", name="roles")
        # the salt names the policy version: v2 = a lone `reject` signal goes to review (decision 214); v3 = a keyword
        # is kept on a VLM yes unless `router.keyword_auto_accept`, and a retag needs strong evidence (T-KWLEAK); v4 = the
        # evidence is a score at `router.candidate_strong_p_min` (its own cut, decision 242), and while that cut is unfitted
        # a candidate that needs it goes to review (T-CANDKEYS). A rule change in code leaves the profile keys alone, so
        # only a new salt makes a resumed run recompute the cached decisions.
        # v5 = the candidate kind has its own VLM cuts (T-VLMKINDS); v6 = doubt may be kept with the `uncertain` flag
        # (`decision.uncertain_action`, T-NOREVIEW) and a verdict also resolves such an occurrence; v7 = a file directly
        # in a folder-mode root is decided as free-style (decision 307, T-ROOTFREE); v8 = the `generated_tags` column
        # (T-CTXGEN), so a shard committed without it is recomputed instead of failing at S9. T-R001 (decision 375) keeps
        # v8: its rule rides on the new required key `decision.reject_min_judges`, which the read rule puts in
        # `stage_hash_input("S8")`, so the hash moves once, with that key, and a profile that sets it differently moves it again.
        # Decision 387 (T-UREJECT) keeps v8 the same way: the new required key `decision.user_reject_final` is read by S8, so
        # the hash moves with it, and a profile without the key is refused; no cached decision can be reused across the rule
        try:
            probe = DecisionProbe.from_values(values)
        except ProbeConfigError as exc:
            raise DecisionConfigError(str(exc)) from None
        if probe is not None and not probe.any_fitted:
            # every B and C cut holds its sentinel: S8 decides exactly as with the probe off (RV2-2)
            probe = None
        # T-032 step 7: with a use on, a judged item gets the probe-off decision (`decide_reviewed`), a code rule the
        # keys do not show, so the probe salt joins the hash only then; an off or inert probe keeps the hash bytes of
        # `e1300ca5` (its keys leave the S8 view through `profile.config.hashed_values`)
        salt = POLICY_SALT if probe is None else POLICY_SALT + b"\0" + PROBE_POLICY_SALT
        if values.get("purpose") == "production":
            # Production decisions must not reuse smoke or development shards.
            salt += b"\0production-profile"
        stage_hash = "sha256:" + hashlib.sha256(salt + b"\0" + stage_input).hexdigest()
        return cls(
            probe=probe,
            vlm_present_p_min=present,
            vlm_absent_p_max=absent,
            vlm_candidate_present_p_min=cand_present,
            vlm_candidate_absent_p_max=cand_absent,
            router_absent_p_max=router_absent,
            candidate_strong_p_min=candidate_strong,
            keyword_auto_accept=keyword_auto_accept,
            review_budget_fraction=_fraction(decision, "decision", "review_budget_fraction"),
            uncertain_action=_uncertain_action(decision),
            reject_min_judges=_int(decision, "decision", "reject_min_judges", REJECT_MIN_JUDGES_FLOOR),
            user_reject_final=_bool(decision, "decision", "user_reject_final"),
            workers=_int(run, "decision.run", "workers", 1),
            timeout_s=local_interval(
                _get(run, "decision.run", "timeout_s"), "decision.run.timeout_s", DecisionConfigError
            ),
            teardown_timeout_s=local_interval(
                _get(runtime, "runtime", "teardown_timeout_s"),
                "runtime.teardown_timeout_s",
                DecisionConfigError,
            ),
            cluster_index_max_bytes=_int(run, "decision.run", "cluster_index_max_bytes", 1),
            max_tags=None if max_tags is None else int(max_tags),
            add_parent_tag=parent,
            compare=_compare(values),
            sources=_sources(values),
            signal_weights=_signal_weights(values),
            max_calls_per_cluster=_int(vlm, "vlm", "max_calls_per_cluster", 0),
            scorer_prompt_id=_prompt(roles, "scorer"),
            keyword_prompt_id=_prompt(roles, "keyword_scorer"),
            chunk_set=_chunk_set(_block(vlm, "vlm.stage", name="stage")),
            verdict_schema=_text(_block(values, "review"), "review", "verdict_schema"),
            config_hash=config_hash,
            stage_hash=stage_hash,
        )

    @classmethod
    def from_config(cls, config: Any) -> DecisionSettings:
        from curation.profile import thaw

        return cls.from_values(
            thaw(config.values), config_hash=config.config_hash(), stage_input=config.stage_hash_input("S8")
        )

    def source_mode(self, source_id: str) -> str:
        for s in self.sources:
            if s.id == source_id:
                return s.mode
        raise DecisionConfigError(f"source {source_id!r} is not in input.sources")

    def occurrence_mode(self, source_id: str, relative_path: str) -> str:
        """The mode that decides one occurrence: a file directly in a folder-mode root is free-style (decision 307)."""
        return effective_mode(self.source_mode(source_id), folder_of(relative_path))


_MISSING = object()


def _compare(values: Mapping[str, Any]) -> Compare:
    fm = _block(_block(values, "input"), "input.folder_mode", name="folder_mode")
    block = _block(fm, "input.folder_mode.keyword_compare", name="keyword_compare")
    norm = _get(block, "input.folder_mode.keyword_compare", "unicode_normalization")
    if norm not in NORMALIZATIONS:
        raise DecisionConfigError(
            f"input.folder_mode.keyword_compare.unicode_normalization must be one of {', '.join(NORMALIZATIONS)}, got {norm!r}"
        )
    fold = _get(block, "input.folder_mode.keyword_compare", "case_fold")
    if not isinstance(fold, bool):
        raise DecisionConfigError(
            f"input.folder_mode.keyword_compare.case_fold must be true or false, got {fold!r}"
        )
    return Compare(normalization=norm, case_fold=fold)


def _signal_weights(values: Mapping[str, Any]) -> dict[str, int]:
    """How many signals a lone `reject` flag stands for. S5 writes `nsfw_explicit` with action `reject` only when both
    NSFW models agreed (`filters.nsfw.reject_requires_two_models`, else one model suffices), and `blur` only when every
    listed signal (`filters.blur.signals`) agreed; the other flags rest on one signal."""
    filters = _block(values, "filters")
    nsfw = _block(filters, "filters.nsfw", name="nsfw")
    both = _get(nsfw, "filters.nsfw", "reject_requires_two_models")
    if not isinstance(both, bool):
        raise DecisionConfigError(
            f"filters.nsfw.reject_requires_two_models must be true or false, got {both!r}"
        )
    blur = _block(filters, "filters.blur", name="blur")
    listed = _get(blur, "filters.blur", "signals")
    if (
        not isinstance(listed, list | tuple)
        or not listed
        or any(not isinstance(s, str) or not s.strip() for s in listed)
        or len(set(listed)) != len(listed)
    ):
        raise DecisionConfigError(
            f"filters.blur.signals must be a non-empty list of distinct names, got {listed!r}"
        )
    return {"nsfw_explicit": 2 if both else 1, "blur": len(listed)}


def _uncertain_action(decision: Mapping[str, Any]) -> dict[str, str]:
    """`decision.uncertain_action`: every doubt kind of `DOUBT_KINDS` named once, each `review` or `keep_flagged`; a
    missing or unknown kind is refused (no kind falls back to a default)."""
    where = "decision.uncertain_action"
    block = _block(decision, where, name="uncertain_action")
    unknown = sorted(set(block) - set(DOUBT_KINDS))
    if unknown:
        raise DecisionConfigError(
            f"{where} names unknown doubt kinds {unknown}; the kinds are {', '.join(DOUBT_KINDS)}"
        )
    out: dict[str, str] = {}
    for kind in DOUBT_KINDS:
        value = _get(block, where, kind)
        if value not in UNCERTAIN_ACTIONS:
            raise DecisionConfigError(
                f"{where}.{kind} must be one of {', '.join(UNCERTAIN_ACTIONS)}, got {value!r}"
            )
        out[kind] = str(value)
    return out


def _prompt(roles: Mapping[str, Any], name: str) -> str:
    role = _block(roles, f"vlm.roles.{name}", name=name)
    return _text(role, f"vlm.roles.{name}", "prompt_id")


def _sources(values: Mapping[str, Any]) -> tuple[SourceMode, ...]:
    raw = _get(_block(values, "input"), "input", "sources")
    if not isinstance(raw, list | tuple) or not raw:
        raise DecisionConfigError("input.sources must be a non-empty list")
    out: list[SourceMode] = []
    for i, item in enumerate(raw):
        where = f"input.sources[{i}]"
        if not isinstance(item, Mapping):
            raise DecisionConfigError(f"{where} must be a mapping")
        mode = _text(item, where, "mode")
        if mode not in (FOLDER, FREE_STYLE):
            raise DecisionConfigError(f"{where}.mode must be {FOLDER} or {FREE_STYLE}, got {mode!r}")
        out.append(SourceMode(_text(item, where, "id"), mode))
    if len({s.id for s in out}) != len(out):
        raise DecisionConfigError("input.sources ids must be unique")
    return tuple(out)


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise DecisionConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise DecisionConfigError(
            f"{where}.{key} still holds the sentinel {value.name!r}; S8 needs the fitted value (R-004), run the fit mode"
        )
    if value is None:
        raise DecisionConfigError(f"{where}.{key} must not be null")
    return value


def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    key = name or where
    if key not in values:
        raise DecisionConfigError(f"{where} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise DecisionConfigError(f"{where} must be a mapping")
    return block


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int(block: Mapping[str, Any], where: str, key: str, low: int) -> int:
    value = _get(block, where, key)
    if not _is_int(value) or value < low:
        raise DecisionConfigError(f"{where}.{key} must be an integer >= {low}, got {value!r}")
    return int(value)


def _bool(block: Mapping[str, Any], where: str, key: str) -> bool:
    value = _get(block, where, key)
    if not isinstance(value, bool):
        raise DecisionConfigError(f"{where}.{key} must be true or false, got {value!r}")
    return value


def _fraction(block: Mapping[str, Any], where: str, key: str) -> float:
    value = _get(block, where, key)
    ok = (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and 0.0 <= value <= 1.0
    )
    if not ok:
        raise DecisionConfigError(f"{where}.{key} must be a number in [0, 1], got {value!r}")
    return float(value)


def _fraction_or_unfitted(decision: Mapping[str, Any], key: str) -> float | None:
    """A cut that may still hold the `fit_from_gt` sentinel (None: S8 then sends the answers it would read to review)."""
    raw = decision.get(key)
    if isinstance(raw, Sentinel) and raw.name == "fit_from_gt":
        return None
    return _fraction(decision, "decision", key)


# the validators are shared with the review hand-off settings, so both refuse with the same wording
block_at, value_at, int_at, fraction_at, is_int = _block, _get, _int, _fraction, _is_int


def _text(block: Mapping[str, Any], where: str, key: str) -> str:
    value = _get(block, where, key)
    if not isinstance(value, str) or not value.strip():
        raise DecisionConfigError(f"{where}.{key} must be a non-empty text, got {value!r}")
    return value


text_at = _text


def _chunk_set(stage: Mapping[str, Any]) -> str | None:
    """`vlm.stage.chunk_set`, the key S7 writes its chunks under: required (a missing key is refused), null or a name."""
    from curation.vlm.chunk_sets import chunk_set_problem

    if "chunk_set" not in stage:
        raise DecisionConfigError("vlm.stage.chunk_set is missing")
    value = stage["chunk_set"]  # null is a value here (the unnamed layout), so the shared `_get` is not used
    problem = chunk_set_problem(value)
    if problem is not None:
        raise DecisionConfigError(f"vlm.stage.chunk_set: {problem}")
    return None if value is None else str(value)
