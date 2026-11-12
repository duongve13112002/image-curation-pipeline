"""Per-mode stage chains of `curate`: build each stage's settings and inputs from the profile and call the stage's own run
function (docs/execution.md#run-modes). Nothing here decides a value: every setting is read by the stage's `from_config`,
a refusal there is a `Refused` (exit 1) before any data is written.

Stage modules are imported inside the functions, never at module level: the decode pool spawns workers that re-import the
launching module, and a model library imported at the top of the entry would be imported in every worker (N125).

`Runners` holds the stage run functions; `default_runners()` is the real set. A test passes labelled doubles.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import outcome as oc
from .outcome import Outcome

# protocol-bound: each command mode names the `curation.profile.MODES` keys whose sentinels it refuses. `review-import` has no
# profile mode of its own (docs/execution.md lists none); it and `review-export` read the S8 settings too (`DecisionSettings`).
PROFILE_MODES: dict[str, tuple[str, ...]] = {
    "score": ("score",),
    "route": ("route",),
    "decide": ("decide",),
    "review-export": ("review-export", "decide"),
    "review-import": ("decide",),
}
MODES: tuple[str, ...] = (*PROFILE_MODES, "fit")


class Refused(Exception):
    """The profile or a stage's settings are refused; nothing was written."""


@dataclass(frozen=True)
class Runners:
    decode: Callable[..., Any]
    gpu_pass: Callable[..., Any]
    concepts: Callable[..., Any]
    dedup: Callable[..., Any]
    flags: Callable[..., Any]
    router: Callable[..., Any]
    adjudication: Callable[..., Any]
    decisions: Callable[..., Any]
    export: Callable[..., Any]
    review_export: Callable[..., Any]
    review_import: Callable[..., Any]


def default_runners() -> Runners:
    from curation.concepts import run_concepts
    from curation.decision import run_decisions
    from curation.decode import run_decode_pass
    from curation.dedup import run_dedup
    from curation.export import run_export
    from curation.flags import run_s5
    from curation.gpu_pass import run_gpu_pass
    from curation.review import export_review, import_verdicts
    from curation.router import run_router
    from curation.vlm.stage import run_adjudication

    return Runners(
        decode=run_decode_pass,
        gpu_pass=run_gpu_pass,
        concepts=run_concepts,
        dedup=run_dedup,
        flags=run_s5,
        router=run_router,
        adjudication=run_adjudication,
        decisions=run_decisions,
        export=run_export,
        review_export=export_review,
        review_import=import_verdicts,
    )


@dataclass(frozen=True)
class Step:
    """One stage of a chain. `needs` names the steps whose success it needs (a `not_run` need does not block: the stage
    reports its own `not_run`)."""

    name: str
    run: Callable[[], list[Outcome]]
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    storage: Any  # StorageSettings
    steps: Callable[[Any], list[Step]]  # takes the opened Storage
    parallel: bool  # `runtime.parallel_stages`


def execute(steps: Sequence[Step], *, parallel: bool) -> list[Outcome]:
    """Run the steps in waves: every step whose needs finished runs in the wave, concurrently when `parallel`. A step whose
    need failed or was skipped is `skipped`; an exception of a stage is a `failed` outcome, never propagated."""
    by_name: dict[str, list[Outcome]] = {}
    pending = list(steps)
    while pending:
        while True:  # skipping a step can block the steps that need it: repeat until nothing new is blocked
            blocked = [s for s in pending if any(n in by_name and _bad(by_name[n]) for n in s.needs)]
            if not blocked:
                break
            for s in blocked:
                culprit = next(n for n in s.needs if n in by_name and _bad(by_name[n]))
                by_name[s.name] = [Outcome(s.name, oc.SKIPPED, f"{culprit} did not finish")]
            pending = [s for s in pending if s not in blocked]
        ready = [s for s in pending if all(n in by_name for n in s.needs)]
        if (
            not ready and pending
        ):  # a need that names no step of the chain: a defect of the plan, reported, not looped on
            for s in pending:
                by_name[s.name] = [
                    Outcome(s.name, oc.FAILED, f"needs {s.needs}, which this chain does not have")
                ]
            break
        if parallel and len(ready) > 1:
            with ThreadPoolExecutor(max_workers=len(ready), thread_name_prefix="curate-stage") as pool:
                for s, outs in zip(ready, pool.map(_guarded, ready), strict=True):
                    by_name[s.name] = outs
        else:
            for s in ready:
                by_name[s.name] = _guarded(s)
        pending = [s for s in pending if s not in ready]
    return [o for s in steps for o in by_name[s.name]]


def _bad(outcomes: list[Outcome]) -> bool:
    return any(o.status in (oc.FAILED, oc.SKIPPED) for o in outcomes)


def _guarded(step: Step) -> list[Outcome]:
    try:
        return step.run()
    except Exception as exc:  # noqa: BLE001  a stage's failure is an outcome; the rest of the chain decides what to skip
        return [oc.failed(step.name, exc)]


# ---- the chains -------------------------------------------------------------------------------------------------------
def build(mode: str, config: Any, root: Path, run_id: str, r: Runners) -> Plan:
    """Settings of every stage of `mode`, or `Refused`. No data is read or written here."""
    try:
        from curation.storage import StorageSettings

        storage = StorageSettings.from_config(config)
        parallel = bool(config.values["runtime"]["parallel_stages"])
        return Plan(storage, _CHAINS[mode](config, root, run_id, r), parallel)
    except Refused:
        raise
    except Exception as exc:  # noqa: BLE001  settings parsing: every refusal names its key in the message
        raise Refused(f"{type(exc).__name__}: {exc}") from exc


def run_mode(mode: str, config: Any, root: Path, run_id: str, r: Runners) -> list[Outcome]:
    from curation.storage import Storage, StorageError

    plan = build(mode, config, root, run_id, r)
    try:
        store = Storage.open(plan.storage, root, run_id)
    except (StorageError, OSError) as exc:
        raise Refused(f"storage: {type(exc).__name__}: {exc}") from exc
    close_error: Exception | None = None
    try:
        try:
            steps = plan.steps(store)
        except Exception as exc:  # noqa: BLE001  building inputs reads nothing; a failure here is a refusal
            raise Refused(f"{type(exc).__name__}: {exc}") from exc
        outcomes = execute(steps, parallel=plan.parallel)
    finally:
        try:
            store.close(run_id)
        except Exception as exc:  # noqa: BLE001  reported below; it must not hide the outcomes of the run
            close_error = exc
    if close_error is not None:
        outcomes.append(oc.failed("storage close", close_error))
    return outcomes


def _score(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.concepts import ConceptsSettings
    from curation.decode import DecodeSettings
    from curation.dedup import DedupSettings
    from curation.flags import FlagsSettings
    from curation.gpu_pass import GpuPassSettings

    decode, gpu = DecodeSettings.from_config(config), GpuPassSettings.from_config(config)
    concepts, dedup = ConceptsSettings.from_config(config), DedupSettings.from_config(config)
    flags = FlagsSettings.from_config(config)

    def steps(store: Any) -> list[Step]:
        return [
            Step("S0/S1 decode", lambda: [oc.from_decode(r.decode(store, decode))]),
            Step(
                "S2 gpu_pass",
                lambda: [oc.from_gpu_pass(r.gpu_pass(store, gpu, run_id=run_id))],
                ("S0/S1 decode",),
            ),
            # S3 and S4 read only S2 outputs and write different stages: they run together when the profile allows it
            Step(
                "S3 concepts",
                lambda: [oc.from_concepts(r.concepts(store, concepts, run_id=run_id))],
                ("S2 gpu_pass",),
            ),
            Step("S4 dedup", lambda: oc.from_phases("S4", r.dedup(store, dedup)), ("S2 gpu_pass",)),
            Step("S5 flags", lambda: oc.from_phases("S5", r.flags(store, flags)), ("S4 dedup",)),
        ]

    return steps


def _route(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.concepts import ConceptsSettings
    from curation.router import RouterSettings, StorageInputs, read_routing
    from curation.vlm.stage import StorageStageInputs
    from curation.vlm.stage_settings import StageSettings

    router, stage = RouterSettings.from_config(config), StageSettings.from_config(config, root)
    concepts = ConceptsSettings.from_config(config)

    def steps(store: Any) -> list[Step]:
        inputs = StorageInputs(store, concepts)  # `relations` stays None: the concept tree has no mode yet
        s7_inputs = StorageStageInputs(store, stage, lambda: read_routing(store), inputs.concepts)
        return [
            Step("S6 router", lambda: [oc.from_router(r.router(store, router, inputs))]),
            Step(
                "S7 vlm",
                lambda: [oc.from_adjudication(r.adjudication(store, stage, s7_inputs))],
                ("S6 router",),
            ),
        ]

    return steps


def _decision_parts(config: Any) -> tuple[Any, Any]:
    from curation.concepts import ConceptsSettings
    from curation.decision import DecisionSettings

    return DecisionSettings.from_config(config), ConceptsSettings.from_config(config)


def _decide(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.export import ExportSettings

    ds, concepts = _decision_parts(config)
    export = ExportSettings.from_config(config)

    def steps(store: Any) -> list[Step]:
        from curation.decision import StorageDecisionInputs

        inputs = StorageDecisionInputs(store, [s.id for s in ds.sources], concepts)
        return [
            Step("S8 decisions", lambda: [oc.from_decisions(r.decisions(store, ds, inputs, run_id=run_id))]),
            Step(
                "S9 export",
                lambda: [oc.from_export(r.export(store, export, ds, inputs, run_id=run_id))],
                ("S8 decisions",),
            ),
        ]

    return steps


def _review(which: str) -> Callable[[Any, Path, str, Runners], Callable[[Any], list[Step]]]:
    def chain(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
        from curation.review import ReviewSettings

        ds, concepts = _decision_parts(config)
        rs = ReviewSettings.from_config(config)

        def steps(store: Any) -> list[Step]:
            from curation.decision import DecisionNotRun, StorageDecisionInputs

            inputs = StorageDecisionInputs(store, [s.id for s in ds.sources], concepts)

            def run() -> list[Outcome]:
                try:
                    if which == "review-export":
                        return [oc.from_review_export(r.review_export(store, ds, rs, inputs, run_id))]
                    return [oc.from_review_import(r.review_import(store, ds, rs, inputs, run_id))]
                except (
                    DecisionNotRun
                ) as exc:  # the stage's own "run `decide` first": a `not_run`, not a failure
                    return [Outcome(which, oc.NOT_RUN, str(exc))]

            return [Step(which, run)]

        return steps

    return chain


_CHAINS: dict[str, Callable[[Any, Path, str, Runners], Callable[[Any], list[Step]]]] = {
    "score": _score,
    "route": _route,
    "decide": _decide,
    "review-export": _review("review-export"),
    "review-import": _review("review-import"),
}
