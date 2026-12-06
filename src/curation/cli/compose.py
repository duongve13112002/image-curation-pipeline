"""Per-mode stage chains of `curate`: build each stage's settings and inputs from the profile and call the stage's own run
function (docs/execution.md#run-modes). Nothing here decides a value: every setting is read by the stage's `from_config`,
a refusal there is a `Refused` (exit 1) before any data is written.

Stage modules are imported inside the functions, never at module level: the decode pool spawns workers that re-import the
launching module, and a model library imported at the top of the entry would be imported in every worker (N125).

`Runners` holds the stage run functions; `default_runners()` is the real set. A test passes labelled doubles.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

from curation import cancel
from curation.teardown import (
    Body,
    attach,
    detached_exit,
    detached_line,
    settle_terminal,
    terminal_candidate,
    terminal_in,
    unrenderable_line,
)

from . import outcome as oc
from . import rows as rows_mod
from .outcome import Outcome

# protocol-bound: each command mode names the `curation.profile.MODES` keys whose sentinels it refuses. `review-import` has no
# profile mode of its own (docs/execution.md lists none); it and `review-export` read the S8 settings too (`DecisionSettings`).
PROFILE_MODES: dict[str, tuple[str, ...]] = {
    "score": ("score",),
    "route": ("route",),
    "decide": ("decide",),
    "review-export": ("review-export", "decide"),
    "review-import": ("decide",),
    # T-REVRUN: the agent runner reads `review.agents.*` (RV) and the S8 settings through `DecisionSettings`
    "review-run": ("review-run", "decide"),
    # T-CTXGEN: writes the stored generated concept texts out (mirror or in place); it reads only the S3 settings, which
    # refuse what they read, so no mode's sentinels are refused (a `score` refusal of an unfitted S5 key would block it)
    "context-export": (),
    # T-023: the concept tree reads the S3 settings, `concepts.tree.*` and its role (`curation.profile.MODES["tree"]`)
    "tree": ("tree",),
}
MODES: tuple[str, ...] = (*PROFILE_MODES, "fit", "timings")  # `timings` runs no stage (T-030 summary)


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
    review_run: Callable[..., Any]  # T-REVRUN: (store, ds, ags, inputs, run_id, *, project_root) -> RunReport
    concept_context: Callable[..., Any]  # T-CTXGEN: (store, settings, ctx, vlm, *, run_id) -> ContextReport
    context_export: Callable[..., Any]  # T-CTXGEN: (store, settings, ctx) -> ExportReport
    # T-AESSCORE B2: (store, config, export settings, committed decision shards, project root) -> StageSummary; the stage of
    # `aesthetic.source: vlm`, run between S8 and S9 only when the profile selects it
    aesthetic_vlm: Callable[..., Any] | None = None
    # T-030 Part 3 (`gpu_pass.schedule.mode: lazy` only; an eager chain never calls them):
    # (store, flags settings, s4 check) -> PhaseResult, the election from the early flags
    election: Callable[..., Any] | None = None
    # (store, gpu settings, wanted contents, *, run_id) -> PassReport, the deferred heads on the representatives
    gpu_pass_late: Callable[..., Any] | None = None
    # (store, flags settings, s4 check) -> PhaseResult, `flags` from the early and the late scores
    lazy_flags: Callable[..., Any] | None = None
    # T-023 `tree` mode: (store, tree inputs, *, run_id) -> TreeReport
    concept_tree: Callable[..., Any] | None = None
    # F-055: concept-tree verdict import (store, tree inputs, src, run_id) -> tree ImportReport
    tree_import: Callable[..., Any] | None = None


def lazy_hooks(store: Any, config: Any) -> Any:
    """The freshness chain of a lazy profile as S6, S7, S8 and the review export read it (`flags/chain.py` `Hooks`);
    None under `gpu_pass.schedule.mode: eager`, whose readers keep their own checks unchanged."""
    from curation.dedup import DedupSettings, current_clusters
    from curation.flags import FlagsSettings
    from curation.flags.chain import Hooks
    from curation.profile.enums import SCHEDULE_LAZY

    flags = FlagsSettings.from_config(config)
    if flags.gpu_pass.schedule_mode != SCHEDULE_LAZY:
        return None
    dedup = DedupSettings.from_config(config)
    return Hooks(store, flags, lambda: current_clusters(store, dedup))


def current_routing(store: Any, router: Any, inputs: Any) -> Callable[[Any], Any]:
    """The one routing binding of a lazy profile, for S7 and for the S8 reader (which S9, the review export and the
    apply check share): wraps a `RoutingReader` so it reads only the index of the routing S6 would compute now from
    `inputs` (the S6 reader, with the election hook) under the `router` settings."""
    from curation.router.run import CurrentRoutingReader

    return lambda reader: CurrentRoutingReader(reader, store, router, inputs)


def run_aesthetic_vlm_stage(store: Any, config: Any, settings: Any, shards: Any, root: Path) -> Any:
    from curation.aesthetic.vlm_stage import run_from_profile

    return run_from_profile(store, config, settings, shards, root)


def run_context_stage(store: Any, settings: Any, ctx: Any, vlm: Any, *, run_id: str) -> Any:
    """`concept_context` with a client owned here: built for the run and closed after any outcome (lifecycle rule)."""
    from curation.concepts.context import run_concept_context
    from curation.vlm import VlmClient

    client = VlmClient(vlm, store)
    try:
        return run_concept_context(store, settings, ctx, vlm, client, run_id=run_id)
    finally:
        client.close()


def run_tree_stage(store: Any, inputs: Any, *, run_id: str) -> Any:
    """`run_concept_tree` with a client owned here: built for the run and closed after any outcome (lifecycle rule)."""
    from curation.concepts.tree import run_concept_tree
    from curation.vlm import VlmClient

    client = VlmClient(inputs.vlm, store)
    try:
        return run_concept_tree(store, inputs, client, run_id=run_id)
    finally:
        client.close()


def default_runners() -> Runners:
    from curation.concepts import run_concepts
    from curation.concepts.context import export_concept_context
    from curation.concepts.tree import import_verdicts as tree_import
    from curation.decision import run_decisions
    from curation.decode import run_decode_pass
    from curation.dedup import run_dedup
    from curation.export import run_export
    from curation.flags import run_lazy_election, run_lazy_flags, run_s5
    from curation.gpu_pass import run_gpu_pass
    from curation.gpu_pass.run import run_late_pass
    from curation.review import export_review, import_verdicts, run_review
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
        review_run=run_review,
        concept_context=run_context_stage,
        context_export=export_concept_context,
        aesthetic_vlm=run_aesthetic_vlm_stage,
        election=run_lazy_election,
        gpu_pass_late=run_late_pass,
        lazy_flags=run_lazy_flags,
        concept_tree=run_tree_stage,
        tree_import=tree_import,
    )


@dataclass(frozen=True)
class Step:
    """One stage of a chain. `needs` names the steps whose success it needs (a `not_run` need does not block: the stage
    reports its own `not_run`)."""

    name: str
    run: Callable[[], list[Outcome]]
    needs: tuple[str, ...] = ()
    stages: tuple[
        str, ...
    ] = ()  # stage names whose committed Parquet rows the summary counts (none: no rows line)
    # S2 only (T-REFINFO): the sources whose reference shards are counted apart from the image shards of the same stage
    reference_sources: tuple[str, ...] | None = None
    # T-GPUSTART fix round 1 (W1): a GPU step's settle bound after a stop, from its own keys (`settle_s`); None: the
    # CPU clock (`runtime.teardown_timeout_s`) bounds the step after a stop
    settle_s: float | None = None
    gpu_reservation_gb: float | None = None
    gpu_budget_gb: float | None = None
    gpu_return_window_s: float | None = None


@dataclass(frozen=True)
class Plan:
    storage: Any  # StorageSettings
    steps: Callable[[Any], list[Step]]  # takes the opened Storage
    parallel: bool  # `runtime.parallel_stages`


AESTHETIC_STEP = "S9 aesthetic_vlm"  # protocol-bound: the step label of the `aesthetic.source: vlm` stage in the run report
CONTEXT_STEP = "S3 concept_context"  # protocol-bound: the step label of the T-CTXGEN stage in the run report
TREE_STEP = "S3 concept_tree"  # protocol-bound: the step label of the `tree` mode (T-023) in the run report
INTERRUPTED = "interrupted"  # protocol-bound: the word of the outcome detail the run guide documents
RUN_KEY = "run"  # protocol-bound: the stage label of an outcome that belongs to the whole run
VLM_STEP = "S7 vlm"  # protocol-bound: the step label of S7 in the run report
# protocol-bound: the steps that own a VLM client and spend paid requests (decisions 466, 471), the members of the
# step-level stop rule of `_stage_result`; the other steps keep the run-level rule (`docs/execution.md`, one recorded state)
VLM_STEPS = frozenset({VLM_STEP, CONTEXT_STEP, TREE_STEP, AESTHETIC_STEP})


def execute(
    steps: Sequence[Step], *, parallel: bool, timings: dict[str, float] | None = None
) -> list[Outcome]:
    """Run the steps and return every outcome in step order (see `run_steps`). A stage's terminal result that is not
    an interrupt (a `SystemExit`) is raised once every stage body has ended."""
    terminals: list[BaseException] = []
    by_name = run_steps(steps, parallel=parallel, timings=timings, terminals=terminals)
    if terminals:
        raise terminals[0]
    return flatten(steps, by_name)


def flatten(steps: Sequence[Step], by_name: dict[str, list[Outcome]]) -> list[Outcome]:
    """Outcomes in step order, then the run-level one (an interrupt that no step carries)."""
    return [o for s in steps for o in by_name[s.name]] + by_name.get(RUN_KEY, [])


def run_steps(
    steps: Sequence[Step],
    *,
    parallel: bool,
    timings: dict[str, float] | None = None,
    terminals: list[BaseException] | None = None,
    bodies: list[Body] | None = None,
    teardown_s: float | None = None,
) -> dict[str, list[Outcome]]:
    """Run the steps in waves: every step whose needs finished runs in the wave, concurrently when `parallel`, else one
    at a time. A step whose need failed or was skipped is `skipped`; an exception of a stage is a `failed` outcome,
    never propagated.

    Every step body runs on its own daemon thread (`_run_wave`); the calling thread only polls the bodies' completion
    records, so this function returns only when every body it started has ended. A stop (a recorded Ctrl-C read at
    the gap between two waves, or a stage that ended with a terminal result) stops the run, never the report: no
    further wave starts, a stage that left through its safe point is `failed: interrupted`, a step not started is
    `skipped: interrupted`, and the result always holds a `failed` outcome so the exit code is non-zero.
    `timings` receives the seconds each step ran in this invocation (`time.monotonic()`); `terminals` the terminal
    results that are not interrupts (the caller raises the first after its own cleanup); `bodies` every started body."""
    by_name: dict[str, list[Outcome]] = {}
    clock = timings if timings is not None else {}
    found = terminals if terminals is not None else []
    started = bodies if bodies is not None else []
    pending = list(steps)
    for step in pending:
        if (step.gpu_reservation_gb is None) != (step.gpu_budget_gb is None):
            raise ValueError(f"{step.name}: GPU reservation and budget must both be provided")
    stopped = False
    while pending and not stopped:
        # skipping a step can block the steps that need it: repeat until nothing new is blocked
        while True:
            blocked = [s for s in pending if any(n in by_name and _bad(by_name[n]) for n in s.needs)]
            if not blocked:
                break
            for s in blocked:
                culprit = next(n for n in s.needs if n in by_name and _bad(by_name[n]))
                by_name[s.name] = [Outcome(s.name, oc.SKIPPED, f"{culprit} did not finish")]
            pending = [s for s in pending if s not in blocked]
        ready = [s for s in pending if all(n in by_name for n in s.needs)]
        if not ready and pending:
            # a need that names no step of the chain: a defect of the plan, reported, not looped on
            for s in pending:
                by_name[s.name] = [
                    Outcome(s.name, oc.FAILED, f"needs {s.needs}, which this chain does not have")
                ]
            break
        groups: list[list[Step]] = []
        for step in ready:
            if not parallel:
                groups.append([step])
                continue
            for group in groups:
                reserved = sum(s.gpu_reservation_gb or 0 for s in group)
                budgets = [s.gpu_budget_gb for s in (*group, step) if s.gpu_budget_gb is not None]
                if not budgets or reserved + (step.gpu_reservation_gb or 0) <= min(budgets):
                    group.append(step)
                    break
            else:
                groups.append([step])
        for group in groups:
            # safe point (the command body's thread): the gap between two waves
            if cancel.requested() or _run_wave(group, by_name, clock, found, started, teardown_s):
                stopped = True
                break
        pending = [s for s in pending if s not in ready]
    if stopped:
        for s in steps:
            if s.name not in by_name:
                by_name[s.name] = [Outcome(s.name, oc.SKIPPED, f"{INTERRUPTED}: the run was stopped")]
        if not any(o.status == oc.FAILED for outs in by_name.values() for o in outs):
            by_name[RUN_KEY] = [
                Outcome(RUN_KEY, oc.FAILED, f"{INTERRUPTED}: Ctrl-C received before the run finished")
            ]
    if terminals is None and found:
        raise found[0]  # no caller collects them: every body has ended, so the terminal result leaves here
    return by_name


@dataclass(frozen=True, slots=True)
class _StageResult:
    outcomes: tuple[Outcome, ...]
    stopped: bool = False
    exit_error: BaseException | None = None


@dataclass(frozen=True, slots=True)
class _ExitEvidence:
    secondary: tuple[str, ...]
    lines: tuple[str, ...]


def _stage_result(
    step: Step, clock: dict[str, float], publish: Callable[[BaseException], None]
) -> _StageResult:
    try:
        outcomes = tuple(_guarded(step, clock, publish))
        if step.name in VLM_STEPS and not any(o.status == oc.FAILED for o in outcomes):
            # The completion cutoff of the step-level stop rule (decision 466): the last read before the body
            # publishes completion (`Body.ended`), after the owned client closed and the timing was recorded. A stop
            # recorded before this read turns any outcome that is not a failure (`done`, `resumed`, the partial
            # `not_run`) into the interruption below; one recorded after it keeps the outcome for the run-level rule.
            cancel.check(f"{step.name} completion")
        return _StageResult(outcomes)
    except KeyboardInterrupt as exc:
        publish(exc)
        return _StageResult((oc.interrupted(step.name, exc, INTERRUPTED),), True)
    except SystemExit as exc:
        publish(exc)
        code, note = detached_exit(exc)
        exit_error = SystemExit(code)
        if note is not None:
            exit_error.add_note(note)
        for line in getattr(exc, "__notes__", ()):
            if type(line) is str:
                exit_error.add_note(line)
        report = getattr(exc, "report", None)
        if report is not None:
            attach(exit_error, report)
        outcome = oc.failed(step.name, exit_error)
        if report is not None:
            attach(
                exit_error,
                _ExitEvidence(tuple(str(s) for s in getattr(report, "secondary", ())), outcome.lines),
            )
        return _StageResult((outcome,), True, exit_error)
    except BaseException as exc:
        publish(exc)
        outcome = oc.failed(step.name, exc)
        return _StageResult((outcome,), True, BaseException(outcome.detail))


def _wave_stage_result(
    step: Step, clock: dict[str, float], publish: Callable[[BaseException], None], owner: Any
) -> _StageResult:
    from curation.gpu_pass.wave_vram import bind

    participant = step.gpu_reservation_gb is not None
    with bind(owner if participant else None):
        try:
            result = _stage_result(step, clock, publish)
        except BaseException as primary:
            if participant:
                try:
                    owner.release()
                except BaseException as secondary:
                    primary.add_note(f"VRAM return check also failed: {detached_line(secondary)}")
            raise
        if participant:
            try:
                owner.release()
            except Exception as exc:  # noqa: BLE001 - the return check is part of this wave
                return _StageResult((*result.outcomes, oc.failed(step.name, exc)), True, result.exit_error)
        return result


def _run_wave(
    group: list[Step],
    by_name: dict[str, list[Outcome]],
    clock: dict[str, float],
    terminals: list[BaseException],
    started: list[Body],
    teardown_s: float | None,
) -> bool:
    """One wave: each step of `group` on its own daemon thread `curate-stage-<step>`, with its completion record
    (`teardown.Body`) created before the first start. The caller's thread only polls the records, so nothing here
    can be interrupted and no join decides anything. True when the run must stop: a stage ended with a terminal
    result (the cooperative `Cancelled` of a safe point, an interrupt it raised itself, a `SystemExit`); the other
    stages of the wave are then asked to stop at their safe points and are waited for all the same."""
    from curation.gpu_pass.wave_vram import WaveVram

    owner = WaveVram(
        sum(s.gpu_reservation_gb is not None for s in group),
        tuple(s.gpu_return_window_s for s in group if s.gpu_return_window_s is not None),
    )
    candidates: dict[str, BaseException] = {}
    stage_times: dict[str, dict[str, float]] = {s.name: {} for s in group}
    terminal_at: float | None = None

    def publish(name: str, winner: BaseException) -> None:
        # the first published candidate of a stage is authoritative (RR3-1): a terminal raised later, by the
        # projection of that stage's outcome, is a failed rendering and never replaces it
        nonlocal terminal_at
        candidate = terminal_candidate(winner)
        if candidate is not None:
            with cancel.publications:
                candidates.setdefault(name, candidate)
                if terminal_at is None:
                    terminal_at = time.monotonic()
                cancel.publications.notify_all()

    records = [
        (
            s,
            Body(
                f"curate-stage-{s.name}",
                partial(_wave_stage_result, s, stage_times[s.name], partial(publish, s.name), owner),
            ),
        )
        for s in group
    ]
    for s, body in records:
        if cancel.active():
            cancel.track_step(s.name, body.ended)
        try:
            body.start_disposable()
            started.append(body)
        except Exception as exc:  # noqa: BLE001  the thread never ran: the step failed, nothing is unsettled
            by_name[s.name] = [oc.failed(s.name, exc)]
            if s.gpu_reservation_gb is not None:
                try:
                    owner.release()
                except Exception as check_exc:  # noqa: BLE001 - retain the return failure too
                    by_name[s.name].append(oc.failed(s.name, check_exc))
    asked = False

    def step_cutoff(step: Step, stop_at: float) -> float | None:
        # W1: a GPU step settles within its own bound from the one anchor (+ one heartbeat for the resolve and the
        # render); any other step keeps stop + the CPU clock
        if step.settle_s is not None:
            windows = [s.gpu_return_window_s for s in group if s.gpu_return_window_s is not None]
            extra = (
                max(windows) - step.gpu_return_window_s
                if windows and step.gpu_return_window_s is not None
                else 0
            )
            return stop_at + step.settle_s + extra + cancel.POLL_S
        return None if teardown_s is None else stop_at + teardown_s

    # One owner wait (`cancel.wait_due`) on the condition that a stop, a terminal publication and a body end all
    # notify: the cutoff is recomputed after every wake, so a stop armed during the wait shortens it (RR2-1). It waits
    # to the latest cutoff of a step still running, so each step is cut only past its own cutoff.
    stop_at: float | None = None
    with cancel.publications:
        while True:
            if not asked and (
                terminal_at is not None
                or any(b.ended.is_set() and (b.error is not None or b.result.stopped) for _, b in records)
            ):
                asked = True
                if cancel.active():
                    # D2-3: the stop belongs to the terminal publication, so `first_stop` is the wave's anchor
                    cancel.request("a stage ended with a terminal result", at=terminal_at)
            if all(b.settled for _, b in records):
                break
            stop_at = cancel.earliest(cancel.first_stop(), terminal_at)
            due = None
            if stop_at is not None:
                cuts = [step_cutoff(s, stop_at) for s, b in records if not b.settled]
                due = None if any(c is None for c in cuts) else max(c for c in cuts if c is not None)
            if not cancel.wait_due(cancel.publications, due, heartbeat=cancel.POLL_S):
                break
    if stop_at is not None and teardown_s is not None and time.monotonic() > stop_at + teardown_s:
        # W13: the wave waited for a bounded GPU settle past stop + C; the facts and the final close observe from here
        cancel.observe()
    unsettled_gpu = [
        s.name for s, body in records if not body.ended.is_set() and s.gpu_reservation_gb is not None
    ]
    cutoff_check: Outcome | None = None
    if (
        unsettled_gpu
        and owner.result is not None
        and owner.result[1]
        and owner.gpu.vram_check.after_must_match_baseline
    ):
        try:
            owner.finish()
            cutoff_check = Outcome(
                RUN_KEY, oc.FAILED, f"VRAM return checked while GPU stages unsettled: {unsettled_gpu}"
            )
        except Exception as exc:  # noqa: BLE001 - preserve cutoff evidence in the run report
            cutoff_check = oc.failed(RUN_KEY, exc)
    stopped = False
    for step, body in records:
        if step.name in by_name:
            continue
        ended = body.ended.is_set()
        if ended:
            clock.update(stage_times[step.name])
        # the exit the stage published is authoritative whatever its projection did (RR2-2, `settle_terminal`)
        candidate = candidates.get(step.name)
        published = candidate if isinstance(candidate, SystemExit) else None
        if not ended:
            settled = settle_terminal(published, None)
            by_name[step.name] = [Outcome(step.name, oc.FAILED, "stage still running at teardown cutoff")]
            stopped = True
        elif body.error is not None:
            settled = settle_terminal(published, None)
            by_name[step.name] = [Outcome(step.name, oc.FAILED, "stage outcome projection failed")]
            stopped = True
        else:
            projected: _StageResult = body.result
            by_name[step.name] = list(projected.outcomes)
            stopped |= projected.stopped
            settled = settle_terminal(published, projected.exit_error)
        if settled is not None:
            terminals.append(settled)
    if cutoff_check is not None:
        by_name.setdefault(RUN_KEY, []).append(cutoff_check)
    return stopped


def _bad(outcomes: list[Outcome]) -> bool:
    return any(o.status in (oc.FAILED, oc.SKIPPED) for o in outcomes)


def _gpu_pass_step(r: Runners, store: Any, gpu: Any, run_id: str, rules: Any) -> list[Outcome]:
    """S2 in `score`. A raised failure that carries its pass report (`GpuPassError.report`) becomes a failed outcome
    with the report's evidence lines (T-030 sampler pid, samples key, notes); `_guarded` would keep only the message.
    A terminal exception is not caught, and an `Exception` that hides one (`terminal_in`) is left to `_guarded`."""
    try:
        report = r.gpu_pass(store, gpu, run_id=run_id, reference_rules=rules)
    except Exception as exc:  # noqa: BLE001 - a stage's failure is an outcome, as in `_guarded`
        if getattr(exc, "report", None) is None or terminal_in(exc) is not None:
            raise  # `_guarded` reports it
        return [oc.from_gpu_pass_error(exc)]
    return [oc.from_gpu_pass(report)]


LATE_STEP = "S2 gpu_pass_late"  # protocol-bound: the step and outcome name of the late pass of a lazy profile
ELECTION_STEP = "S5 election"  # protocol-bound: the lazy step that commits `dedup_rep` before the late pass


def _gpu_pass_late_step(r: Runners, store: Any, gpu: Any, flags: Any, s4: Any, run_id: str) -> list[Outcome]:
    """The late pass of a lazy `score`: the chain is validated through the election first (a stale or missing election
    is a refusal before any model loads), then the deferred heads run on the representatives' contents."""
    from curation.flags.chain import late_wanted

    assert r.gpu_pass_late is not None
    wanted = late_wanted(store, flags, s4)
    try:
        report = r.gpu_pass_late(store, gpu, wanted, run_id=run_id)
    except Exception as exc:  # noqa: BLE001 - a stage's failure is an outcome, as in `_gpu_pass_step`
        if getattr(exc, "report", None) is None or terminal_in(exc) is not None:
            raise
        return [replace(oc.from_gpu_pass_error(exc), stage=LATE_STEP)]
    out = oc.from_gpu_pass(report)
    note = f"{len(wanted)} representative content(s) wanted; {len(report.empty)} shard(s) committed empty, no model"
    return [replace(out, stage=LATE_STEP, lines=(*out.lines, note))]


def _guarded(step: Step, clock: dict[str, float], publish: Callable[[BaseException], None]) -> list[Outcome]:
    """A stage's failure is an outcome. Only `Exception` is caught; an `Exception` that hides a terminal exception
    on its `__context__` or `__cause__` chain is routed as that terminal one, with the step's report and the hiding
    error as a note (H4): the run stops instead of going on. A terminal exception passes to the body's record.
    The step-level stop rule of the VLM steps is decided by the caller, `_stage_result`, after this returned."""
    started = time.monotonic()
    try:
        return [Outcome.detached(value) for value in step.run()]
    except Exception as exc:  # noqa: BLE001  a stage's failure is an outcome; the rest of the chain decides what to skip
        hidden = terminal_in(exc)
        if hidden is None:
            try:
                return [oc.failed(step.name, exc)]
            except BaseException as failed:  # noqa: BLE001 - its formatter failed: still ordinary, never terminal
                # RR4-4: the line is built from this one caught failure; the formatter is never called again
                return [Outcome(step.name, oc.FAILED, unrenderable_line(exc, failed))]
        publish(hidden)
        # projection after publication (RR3-1): whatever the received objects raise here is detached evidence
        try:
            report = getattr(exc, "report", None)
            if getattr(hidden, "report", None) is None and report is not None:
                attach(hidden, report)
            note = f"hidden by: {detached_line(exc)}"
        except BaseException:  # noqa: BLE001 - a failed projection never replaces the published terminal
            note = "hidden by: unrenderable diagnostic"
        try:
            BaseException.add_note(hidden, note)
        except BaseException:  # noqa: BLE001, S110 - the terminal still leaves without its note
            pass
        raise hidden from None
    finally:
        clock[step.name] = time.monotonic() - started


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


class NotStarted(Refused):
    """A stop was recorded before any stage started; nothing was opened."""


def run_mode(mode: str, config: Any, root: Path, run_id: str, r: Runners) -> list[Outcome]:
    """Open the store, run the chain, add the facts, close the store. It runs on the command body's thread, which
    receives no asynchronous exception (`curation.cancel`): the one `store.close` runs after every started stage
    body has ended, on every path. A stage's terminal result that is not an interrupt is raised after the close."""
    from curation.storage import Storage, StorageError

    plan = build(mode, config, root, run_id, r)
    if cancel.requested():  # safe point: after startup, before anything is opened
        raise NotStarted(f"{INTERRUPTED} before any stage started; nothing was opened")
    cancel.set_phase(cancel.OPENING)
    try:
        store = Storage.open(plan.storage, root, run_id)
    except (StorageError, OSError) as exc:
        raise Refused(f"storage: {type(exc).__name__}: {exc}") from exc
    close_error: BaseException | None = None
    terminals: list[BaseException] = []
    bodies: list[Body] = []
    try:
        try:

            def with_lease(stage: Step) -> list[Outcome]:
                with store.lease():
                    return stage.run()

            steps = [replace(s, run=partial(with_lease, s)) for s in plan.steps(store)]
        except Exception as exc:  # noqa: BLE001  building inputs reads nothing; a failure here is a refusal
            raise Refused(f"{type(exc).__name__}: {exc}") from exc
        timings: dict[str, float] = {}
        cancel.set_phase(cancel.STAGES)
        by_name = run_steps(
            steps,
            parallel=plan.parallel,
            timings=timings,
            terminals=terminals,
            bodies=bodies,
            teardown_s=plan.storage.teardown_timeout_s,
        )
        cancel.set_phase(cancel.FACTS)
        if all(body.settled for body in bodies):
            by_name = _with_facts(store, steps, by_name, timings)
        outcomes = flatten(steps, by_name)
    finally:
        # Each unfinished stage owns a lease. The store's private closer retains the backend.
        cancel.set_phase(cancel.CLOSING)
        try:
            store.close(run_id)
        # reported below; it must not hide the outcomes of the run. The cooperative `Cancelled` of a close cut by the
        # stop (a `KeyboardInterrupt`, T-GPUSTART t07) is an interruption of the close, never a command error; a
        # genuine interrupt still leaves
        except (Exception, cancel.Cancelled) as exc:  # noqa: BLE001
            close_error = exc
    if isinstance(close_error, cancel.Cancelled):
        outcomes.append(oc.interrupted("storage close", close_error, INTERRUPTED))
    elif close_error is not None:
        outcomes.append(oc.failed("storage close", close_error))
    if terminals:
        raise terminals[0]
    return outcomes


def _with_facts(
    store: Any, steps: Sequence[Step], by_name: dict[str, list[Outcome]], timings: dict[str, float]
) -> dict[str, list[Outcome]]:
    """Add one line to the first outcome of every step that ran: the rows its stages have committed (read from the Parquet
    footers) and the seconds this invocation spent in the step. The seconds are a measurement of this invocation (a resumed
    stage shows only its check), not a stage duration and not a benchmark."""
    out = dict(by_name)
    for s in steps:
        outs = out.get(s.name)
        if not outs or s.name not in timings:
            continue  # a step that never started has neither
        parts = []
        if s.stages:
            parts.append(rows_mod.describe(store, s.stages, s.reference_sources))
        parts.append(f"elapsed this invocation {timings[s.name]:.1f} s")
        scope = f"({s.name}, all phases) " if len(outs) > 1 else ""
        out[s.name] = [replace(outs[0], lines=(*outs[0].lines, scope + "; ".join(parts))), *outs[1:]]
    return out


def _score(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.concepts import ConceptsSettings
    from curation.decode import DecodeSettings
    from curation.dedup import DedupSettings
    from curation.dedup.vram import _exit_s as s4_exit_s
    from curation.flags import FlagsSettings
    from curation.gpu_pass import GpuPassSettings
    from curation.profile.enums import SCHEDULE_LAZY

    decode, gpu = DecodeSettings.from_config(config), GpuPassSettings.from_config(config)
    concepts, dedup = ConceptsSettings.from_config(config), DedupSettings.from_config(config)
    flags = FlagsSettings.from_config(config)
    from curation.probe import ProbeSettings

    probe = ProbeSettings.from_config(config)  # T-032: refused here, before any data is written, when invalid
    # T-030 Part 3: the schedule is the profile's value, never inferred from the data
    lazy = gpu.schedule_mode == SCHEDULE_LAZY
    # T-GPUSTART fix round 1 (W1): each GPU step's settle bound after a stop, from the formula its stage settles by
    s2_settle, s3_settle, s4_settle = _gpu_settles(gpu, concepts, dedup)
    # T-CTXGEN: the `concept_context` step runs only when enabled; its client settings are built here, so a bad role or
    # backend is refused before any data is written
    ctx = concepts.create_context
    ctx_vlm: Any = None
    if ctx is not None and ctx.enabled:
        from curation.concepts.context import ROLE
        from curation.vlm.client import check_requests
        from curation.vlm.settings import VlmSettings

        ctx_vlm = VlmSettings.from_config(config, root, (ROLE,))
        # the client's own pure checks (decision 466, as in `_tree`): a refused wire setting exits 1 before
        # `Storage.open`; the key file, the ledger and the transport stay with the step's client
        check_requests(ctx_vlm)

    def steps(store: Any) -> list[Step]:
        from curation.concepts import tables as ct
        from curation.concepts.context import STAGE_CONTEXT
        from curation.decode.shard import STAGE as DECODE
        from curation.dedup import current_clusters
        from curation.dedup import tables as dt
        from curation.flags import tables as ft
        from curation.gpu_pass.plan import STAGE as GPU_PASS

        context: list[Step] = []
        s3_needs: tuple[str, ...] = ("S2 gpu_pass",)
        if ctx_vlm is not None:
            # it reads the decode index and the S2 reference shards (discovery refuses a source whose S2 is not
            # current); S3 reads its texts, so S3 waits for it (S3 itself refuses while a target is still pending,
            # never falling back to the folder name)
            context = [
                Step(
                    CONTEXT_STEP,
                    lambda: [
                        oc.from_context(r.concept_context(store, concepts, ctx, ctx_vlm, run_id=run_id))
                    ],
                    ("S2 gpu_pass",),
                    (STAGE_CONTEXT,),
                )
            ]
            s3_needs = ("S2 gpu_pass", CONTEXT_STEP)

        def s4() -> Any:
            return current_clusters(store, dedup)

        # T-032 (decision 461): the per-folder probe reads the S3 concepts and the S4 clusters, so it runs after both
        probe_steps: list[Step] = []
        if probe.enabled:
            from curation.probe.run import run_probe
            from curation.probe.tables import STAGE_BLOCK, STAGE_PLAN, STEP

            probe_steps = [
                Step(
                    STEP,
                    lambda: [oc.from_probe(run_probe(store, concepts, probe, dedup, run_id=run_id))],
                    ("S3 concepts", "S4 dedup"),
                    (STAGE_PLAN, STAGE_BLOCK),
                )
            ]

        s5: list[Step] = [
            Step(
                "S5 flags",
                lambda: oc.from_phases("S5", r.flags(store, flags, s4=s4)),
                ("S4 dedup",),
                (ft.FLAGS_STAGE, ft.REP_STAGE),
            )
        ]
        if lazy:
            # T-030 Part 3: the election from the early flags, the late pass on its representatives, then `flags`.
            # The late pass waits for S3 as well: both hold a GPU
            from curation.flags import S5Summary
            from curation.gpu_pass.plan import LATE_STAGE

            assert r.election is not None and r.lazy_flags is not None
            election, lazy_flags = r.election, r.lazy_flags

            s5 = [
                Step(
                    ELECTION_STEP,
                    lambda: oc.from_phases("S5", S5Summary([election(store, flags, s4)])),
                    ("S4 dedup",),
                    (ft.REP_STAGE,),
                ),
                Step(
                    LATE_STEP,
                    lambda: _gpu_pass_late_step(r, store, gpu, flags, s4, run_id),
                    (ELECTION_STEP, "S3 concepts"),
                    (LATE_STAGE,),
                    settle_s=s2_settle,
                ),
                Step(
                    "S5 flags",
                    lambda: oc.from_phases("S5", S5Summary([lazy_flags(store, flags, s4)])),
                    (LATE_STEP,),
                    (ft.FLAGS_STAGE,),
                ),
            ]
        return [
            Step("S0/S1 decode", lambda: [oc.from_decode(r.decode(store, decode))], stages=(DECODE,)),
            Step(
                "S2 gpu_pass",
                lambda: _gpu_pass_step(r, store, gpu, run_id, concepts.rules),
                ("S0/S1 decode",),
                (GPU_PASS,),
                reference_sources=gpu.source_ids,
                settle_s=s2_settle,
            ),
            *context,  # after S2 in the report, as it runs
            # S3 and S4 read only S2 outputs and write different stages: they run together when the profile allows it
            Step(
                "S3 concepts",
                lambda: [oc.from_concepts(r.concepts(store, concepts, run_id=run_id))],
                s3_needs,
                (
                    ct.STAGE_TEXT,
                    ct.STAGE_CONCEPTS,
                    ct.STAGE_STATS,
                    ct.STAGE_SCORES,
                    ct.STAGE_HEALTH,
                    ct.STAGE_REFERENCES,
                    ct.STAGE_REF_STATS,
                    ct.STAGE_REF_SCORES,
                ),
                settle_s=s3_settle,
                gpu_reservation_gb=concepts.text.vram_gb if concepts.run.compute == "gpu" else None,
                gpu_budget_gb=gpu.vram_budget_gb if concepts.run.compute == "gpu" else None,
                gpu_return_window_s=concepts.run.bounds(concepts.gpu.teardown_timeout_s).exit_s
                if concepts.run.compute == "gpu"
                else None,
            ),
            Step(
                "S4 dedup",
                lambda: oc.from_phases("S4", r.dedup(store, dedup)),
                ("S2 gpu_pass",),
                (dt.CENTER_STAGE, dt.PAIRS_STAGE, dt.RECALL_STAGE, dt.CLUSTERS_STAGE),
                settle_s=s4_settle,
                gpu_reservation_gb=dedup.vram_reservation_gb if dedup.compute == "gpu" else None,
                gpu_budget_gb=gpu.vram_budget_gb if dedup.compute == "gpu" else None,
                gpu_return_window_s=(
                    s4_exit_s(dedup.gpu_pass)
                    if dedup.compute == "gpu"
                    and dedup.gpu_pass.vram_check.before
                    and dedup.gpu_pass.vram_check.after_must_match_baseline
                    else None
                ),
            ),
            *s5,
            *probe_steps,
        ]

    return steps


def s2_settle(gpu: Any) -> float:
    """The S2 settle bound after a stop, shared by `curate` and the aigc pilot (T-SAMPLERFIX review P2): the worker
    bounds (3C + 2E + Q) plus E for the utilization sampler's own exit when profiling is on."""
    sampler = gpu.worker_bounds.exit_s if gpu.profiling_sample_s is not None else 0.0
    return float(gpu.worker_bounds.settle_after_stop(gpu.vram_check.query_timeout_s) + sampler)


def _gpu_settles(gpu: Any, concepts: Any, dedup: Any) -> tuple[float, float, float]:
    """The settle bounds of S2, S3 and S4 after a stop (T-GPUSTART fix round 1 / T-SAMPLERFIX): S2 and S3 from
    their worker bounds (`WorkerBounds.settle_after_stop`, 3C + 2E + Q, plus E for sampler stop when profiling),
    S4 from its VRAM guard (`dedup.vram.settle_after_stop`)."""
    from curation.dedup.vram import settle_after_stop as s4_settle

    s3_gpu = concepts.gpu
    s3 = concepts.run.bounds(s3_gpu.teardown_timeout_s)  # refuses an unmeasured worker key at build (R2-5)
    return (
        s2_settle(gpu),
        s3.settle_after_stop(s3_gpu.vram_check.query_timeout_s),
        s4_settle(dedup),
    )


def _route(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.concepts import ConceptsSettings
    from curation.router import RouterSettings
    from curation.vlm.client import check_requests
    from curation.vlm.stage_settings import StageSettings

    router, stage = RouterSettings.from_config(config), StageSettings.from_config(config, root)
    # the S7 client's own pure checks (decision 466, as in `_tree`): a refused wire setting exits 1 before
    # `Storage.open`; the key files, the ledger and the transport stay with the client S7 builds at run time
    check_requests(stage.vlm)
    concepts = ConceptsSettings.from_config(config)
    # the hash S5 commits the representative table under for this profile: S6 refuses a table written for other sources
    rep_stage_hash = _rep_stage_hash(config)

    def steps(store: Any) -> list[Step]:
        inputs, s7_inputs = s7_inputs_of(store, config, router, stage, concepts, rep_stage_hash)
        from curation.router.tables import STAGE as ROUTER
        from curation.vlm.stage_answers import STAGE as VLM_ANSWERS
        from curation.vlm.stage_tables import STAGE as VLM_CALLS

        return [
            Step("S6 router", lambda: [oc.from_router(r.router(store, router, inputs))], stages=(ROUTER,)),
            Step(
                VLM_STEP,
                lambda: [oc.from_adjudication(r.adjudication(store, stage, s7_inputs))],
                ("S6 router",),
                (VLM_CALLS, VLM_ANSWERS),
            ),
        ]

    return steps


def s7_inputs_of(
    store: Any, config: Any, router: Any, stage: Any, concepts: Any, rep_stage_hash: str
) -> tuple[Any, Any]:
    """(S6 inputs, S7 inputs) of the `route` mode; also the free S7 pre-count's reader (T-KWHOLD), so both read the
    routing exactly as a run would."""
    from curation.router import RoutingReader, StorageInputs
    from curation.router.run import probe_identity
    from curation.vlm.stage import StorageStageInputs

    # `relations` stays None: S6 does not read the concept tree yet (the `tree` mode writes it, T-023)
    # F-062: both lazy and eager check S5 freshness before reading `dedup_rep` (eager `rep_hash` covers only
    # `representative_order` and `source_modes`, not `filters.*`, S4, or S2); S7 reads current routing under lazy.
    hooks = lazy_hooks(store, config)
    election: Callable[[], Any]
    if hooks is not None:
        election = hooks.election
    else:
        from curation.dedup import DedupSettings, current_clusters
        from curation.flags import FlagsSettings
        from curation.flags.run import eager_s5_current

        flags_settings = FlagsSettings.from_config(config)
        dedup_settings = DedupSettings.from_config(config)

        def election() -> Any:
            return eager_s5_current(
                store, flags_settings, s4=lambda: current_clusters(store, dedup_settings)
            )[1]

    inputs = StorageInputs(store, concepts, rep_stage_hash, election=election)
    attach_probe(store, config, concepts, inputs)
    # S7 reads the router index through one reader: it refuses an index built for other sources and pins the attempt
    # T-032: and one made with other probe settings or another calibrator file than the profile's, on-to-off included
    reader: Any = RoutingReader(store, concepts.gpu.source_ids, probe_identity(router))
    if hooks is not None:
        reader = current_routing(store, router, inputs)(reader)
    return inputs, StorageStageInputs(store, stage, reader, inputs.concepts)


def attach_probe(store: Any, config: Any, concepts: Any, inputs: Any) -> None:
    """T-032: give the S6 inputs the probe scores while `concepts.probe.enabled` (S6 refuses an enabled probe without
    them); with the probe off nothing is attached and S6 routes exactly as before."""
    from curation.probe import ProbeSettings

    probe = ProbeSettings.from_config(config)
    if not probe.enabled:
        return
    from curation.dedup import DedupSettings
    from curation.probe.reader import ProbeScores

    inputs.probe = ProbeScores(store, concepts, probe, DedupSettings.from_config(config))


def _decision_parts(config: Any) -> tuple[Any, Any]:
    from curation.concepts import ConceptsSettings
    from curation.decision import DecisionSettings

    return DecisionSettings.from_config(config), ConceptsSettings.from_config(config)


def _rep_stage_hash(config: Any) -> str:
    """The hash S5 commits the representative table under for this profile: S8 refuses a table written for other sources."""
    from curation.flags import FlagsSettings, rep_hash

    return rep_hash(FlagsSettings.from_config(config))


def _read_tree_verdicts(store: Any, tree_inputs: Any, src: Any) -> tuple[Any | None, Any]:
    """Read and validate committed concept-tree verdicts once so S8 merges and hashes one captured state."""
    from curation.concepts.inputs import read_listed_table
    from curation.concepts.tree.plan import verdicts_shard_id, verdicts_stage_hash
    from curation.concepts.tree.relations import FILE_VERDICTS, STAGE_VERDICTS, VERDICTS_SCHEMA

    state = store.read_state(STAGE_VERDICTS, verdicts_shard_id(src.source_id))
    if state is None:
        return None, VERDICTS_SCHEMA.empty_table()
    table = read_listed_table(store, state, FILE_VERDICTS)
    if state.stage_hash != verdicts_stage_hash(tree_inputs):
        return None, VERDICTS_SCHEMA.empty_table()
    table = table.cast(VERDICTS_SCHEMA)
    if any(d != src.digest for d in set(table["inputs_digest"].to_pylist())):
        return None, VERDICTS_SCHEMA.empty_table()
    if table.num_rows == 0:
        return None, table
    return state, table


def _tree_relations(store: Any, config: Any, concepts: Any) -> Callable[[str], Any] | None:
    """Provide the committed concept tree relations to S8 (`StorageDecisionInputs.relations`), or None when no
    folder-mode source has a committed concept-tree pairs shard (decision 136: unconstrained with `RELATIONS_ABSENT`)."""
    if not concepts.sources:
        return None
    from curation.concepts.errors import ConceptsConfigError, ConceptsError, ConceptsStale
    from curation.concepts.tree import TreeInputs, TreeSettings, merge_decisions, open_tree, read_relations
    from curation.concepts.tree.plan import pairs_shard_id
    from curation.concepts.tree.relations import STAGE_PAIRS
    from curation.decision import DecisionInputError, DecisionNotRun, SourceRelations
    from curation.decision.inputs import digest_parts
    from curation.vlm.errors import VlmConfigError
    from curation.vlm.settings import VlmSettings

    if not any(store.read_state(STAGE_PAIRS, pairs_shard_id(s.id)) is not None for s in concepts.sources):
        return None
    try:
        tree = TreeSettings.from_config(config)
        tree_inputs = TreeInputs.build(
            concepts, tree, VlmSettings.from_config(config, store.project_root, (tree.role,))
        )
    except (ConceptsConfigError, VlmConfigError) as exc:
        raise DecisionInputError(f"S3 concept tree settings cannot be built: {exc}") from exc

    def source_relations(source_id: str) -> SourceRelations:
        try:
            chain = open_tree(store, tree_inputs, source_id)
        except (ConceptsStale, ConceptsError) as exc:
            raise DecisionNotRun(f"S3 concept tree is not current for source {source_id!r}: {exc}") from exc
        v_state, verdicts = _read_tree_verdicts(store, tree_inputs, chain.src)
        decisions = merge_decisions(read_relations(store, chain), [verdicts])
        digest = digest_parts(
            "tree.relations.v1",
            chain.src.digest,
            chain.pairs.attempt_id,
            *(b.attempt_id for b in chain.blocks),
            "no verdicts" if v_state is None else v_state.attempt_id,
        )
        return SourceRelations(decisions=decisions, n_concepts=chain.src.n_concepts, digest=digest)

    return source_relations


def decision_inputs(
    store: Any, config: Any, ds: Any, concepts: Any, rep_stage_hash: str | None = None
) -> Any:
    """The S8 reader of this profile over `store`: the one composition `decide`, the review chains and the apply command's
    check (d) share, so the three cannot hash different inputs (T-E2EAPPLY). `decide` and the review chains compute
    `rep_stage_hash` once at composition time and pass it, so an S5 key refusal surfaces before the store is opened; a
    caller that passes none (the apply command) gets it computed here."""
    from curation.decision import DecisionInputError, StorageDecisionInputs
    from curation.router.run import probe_identity_of
    from curation.vlm.errors import VlmConfigError
    from curation.vlm.stage import expected_stage_hash
    from curation.vlm.stage_calibration import USE_COLLECT, VLM_USE_KEY
    from curation.vlm.stage_settings import StageSettings, vlm_binding_of

    try:
        binding = vlm_binding_of(config)
    except VlmConfigError as exc:
        raise DecisionInputError(str(exc)) from exc
    if binding.use == USE_COLLECT:
        # T-VLMCAL (decision 513): a collection profile's S7 rows carry no probability; decisions never stand on them
        raise DecisionInputError(
            f"{VLM_USE_KEY} is {USE_COLLECT!r}: decisions read only an adjudicating profile (the fit overlay sets the "
            "fitted file, its digest and 'adjudicate'); read-only replays of the collection profile run in `fit`"
        )
    hooks = lazy_hooks(store, config)
    eager = None
    if hooks is None:
        from curation.dedup import DedupSettings, current_clusters
        from curation.flags import FlagsSettings
        from curation.flags.run import eager_s5_current

        flags_settings = FlagsSettings.from_config(config)
        dedup_settings = DedupSettings.from_config(config)

        def eager() -> Any:
            return eager_s5_current(store, flags_settings, s4=lambda: current_clusters(store, dedup_settings))

    rep = _rep_stage_hash(config) if rep_stage_hash is None else rep_stage_hash
    routing = None
    if hooks is not None:
        # lazy: S8 reads the routing through the same current-routing reader as S7, over the S6 inputs of this profile;
        # only this check needs the full router settings (eager reads none of them, RR1-4)
        from curation.router import RouterSettings, StorageInputs

        s6_inputs = StorageInputs(store, concepts, rep, election=hooks.election)
        attach_probe(store, config, concepts, s6_inputs)
        routing = current_routing(store, RouterSettings.from_config(config), s6_inputs)
    return StorageDecisionInputs(
        store,
        [s.id for s in ds.sources],
        concepts,
        relations=_tree_relations(store, config, concepts),
        chunk_set=ds.chunk_set,
        rep_stage_hash=rep,
        lazy=None if hooks is None else hooks.decided,
        eager=eager,
        check_routing=True,
        routing=routing,
        # T-032: eager too, the index must record the profile's probe settings and current calibrator file, on-to-off
        # included; from the probe-specific settings only (RR1-3, RR1-4)
        routing_probe=probe_identity_of(config),
        vlm_binding=binding,
        # fix round 1 (F1/G1): every committed S7 chunk is checked against the stage hash this profile's S7 settings give
        # (the project root is the store's; the settings' root enters no hash)
        vlm_stage_hash=lambda: expected_stage_hash(StageSettings.from_config(config, store.project_root)),
    )


def adopted_states(store: Any, config: Any, concepts: Any) -> Any:
    """T-ADOPTSTALE: the states of the stages the profile lists in `runtime.adopt_stale_config`, as S9 binds them into its
    input digest; None when it lists none (the digest is then the one of a run without the key)."""
    if not concepts.adopt_stale_config:
        return None
    from curation.decode import DecodeSettings
    from curation.export.adopted import collect

    return collect(store, concepts.adopt_stale_config, DecodeSettings.from_config(config), concepts)


def decision_parts(config: Any) -> tuple[Any, Any]:
    """`(DecisionSettings, ConceptsSettings)` of the profile; a refusal is the settings' own error."""
    return _decision_parts(config)


def _decide(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    from curation.export import ExportSettings

    ds, concepts = _decision_parts(config)
    export = ExportSettings.from_config(config, root)
    rep_stage_hash = _rep_stage_hash(config)  # composition time: a refusal precedes `Storage.open`
    if export.aesthetic is not None and export.aesthetic.vlm is not None:
        from curation.aesthetic.vlm_stage import client_settings

        # the aesthetic client's pure checks (decision 471, as in `_route`): a refused wire setting or a budget
        # sentinel exits 1 before `Storage.open`; the key file, the ledger and the transport stay with the stage's client
        client_settings(config, export, root)

    def steps(store: Any) -> list[Step]:
        from curation.decision.tables import STAGE as DECISIONS

        inputs = decision_inputs(store, config, ds, concepts, rep_stage_hash)

        def export_step() -> list[Any]:
            extra: dict[str, Any] = {}
            adopted = adopted_states(
                store, config, concepts
            )  # the report says which stages kept stale shards
            if adopted is not None:
                extra["adopted"] = adopted
            return [oc.from_export(r.export(store, export, ds, inputs, run_id=run_id, **extra))]

        def aesthetic_step() -> list[Any]:
            """The VLM answers of the `aesthetic_score` column (decision 379): paid, resumable, budgeted; S9 only reads them."""
            from curation.decision.errors import DecisionNotRun
            from curation.decision.run import committed_shards

            if r.aesthetic_vlm is None:
                raise Refused("aesthetic.source 'vlm' needs the aesthetic_vlm runner")
            try:
                shards = committed_shards(store, ds, inputs)
            except DecisionNotRun as exc:
                return [oc.Outcome(AESTHETIC_STEP, oc.NOT_RUN, str(exc))]
            summary = r.aesthetic_vlm(store, config, export, shards, root)
            status = oc.DONE if summary.done else oc.NOT_RUN
            return [oc.Outcome(AESTHETIC_STEP, status, "", summary.lines())]

        chain = [
            Step(
                "S8 decisions",
                lambda: [oc.from_decisions(r.decisions(store, ds, inputs, run_id=run_id))],
                stages=(DECISIONS,),
            )
        ]
        needs = ("S8 decisions",)
        if export.aesthetic is not None and export.aesthetic.vlm is not None:
            chain.append(Step(AESTHETIC_STEP, aesthetic_step, needs))
            needs = (AESTHETIC_STEP,)
        chain.append(Step("S9 export", export_step, needs))
        return chain

    return steps


def _parquet_rows(store: Any, keys: Sequence[str], *, fallback: int) -> int:
    import pyarrow as pa
    import pyarrow.parquet as pq

    if keys and all(store.stat(k) is not None for k in keys):
        return sum(int(pq.read_metadata(pa.BufferReader(store.backend.read(k))).num_rows) for k in keys)
    return fallback


def _import_tree_verdicts(
    store: Any,
    config: Any,
    root: Path,
    concepts: Any,
    run_id: str,
    tree_import: Callable[..., Any] | None,
) -> list[tuple[str, Any]]:
    """Import concept-tree verdict files for folder-mode sources that hold pending verdict files or stored verdicts."""
    if not concepts.sources:
        return []
    from curation.concepts.tree import TreeInputs, TreeSettings, locate
    from curation.concepts.tree import import_verdicts as default_tree_import
    from curation.concepts.tree.plan import verdicts_shard_id
    from curation.concepts.tree.relations import STAGE_VERDICTS
    from curation.concepts.tree.review import review_prefix
    from curation.review_paths import VERDICT_FILE
    from curation.vlm.settings import VlmSettings

    needed: list[Any] = []
    for source in concepts.sources:
        prefix = review_prefix(run_id, source.id)
        has_files = any(
            folder == prefix and VERDICT_FILE.fullmatch(name) is not None
            for page in store.list_pages(prefix)
            for item in page.items
            for folder, _, name in (item.key.rpartition("/"),)
        )
        has_state = store.read_state(STAGE_VERDICTS, verdicts_shard_id(source.id)) is not None
        if has_files or has_state:
            needed.append(source)
    if not needed:
        return []
    tree = TreeSettings.from_config(config)
    tree_inputs = TreeInputs.build(concepts, tree, VlmSettings.from_config(config, root, (tree.role,)))
    importer = default_tree_import if tree_import is None else tree_import
    out: list[tuple[str, Any]] = []
    for source in needed:
        src = locate(store, tree_inputs, source)
        out.append((source.id, importer(store, tree_inputs, src, run_id)))
    return out


def _merge_tree_imports(store: Any, report: Any, tree_reports: list[tuple[str, Any]]) -> Any:
    from curation.review import ImportReport

    files = list(report.files)
    notes = list(report.notes)
    committed = bool(report.committed)
    n_new = int(report.n_new)
    n_unsure = int(report.n_unsure)
    n_rows = int(report.n_rows)
    for sid, tr in tree_reports:
        committed = committed or bool(tr.committed)
        files.extend(tr.files)
        n_new += int(tr.n_new)
        n_unsure += int(tr.n_unsure)
        n_rows += _parquet_rows(store, tr.files, fallback=int(tr.n_new))
        notes.append(
            f"concept-tree ({sid}): {len(tr.files)} verdict file(s), {tr.n_new} new or changed, "
            f"{tr.n_unsure} unsure"
        )
        notes.extend(tr.notes)
    return ImportReport(
        committed=committed,
        files=files,
        n_rows=n_rows,
        n_new=n_new,
        n_unsure=n_unsure,
        notes=notes,
        audit_files=list(report.audit_files),
        audit_rows=int(report.audit_rows),
        audit_new=int(report.audit_new),
        audit_committed=bool(report.audit_committed),
    )


def _review(which: str) -> Callable[[Any, Path, str, Runners], Callable[[Any], list[Step]]]:
    def chain(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
        from curation.review import ReviewSettings

        ds, concepts = _decision_parts(config)
        rs = ReviewSettings.from_config(config)
        rep_stage_hash = _rep_stage_hash(config)  # composition time: a refusal precedes `Storage.open`
        extra: dict[str, Any] = {}
        if which == "review-export" and rs.audit_enabled:
            # T-024: the audit sample is of what the manifest removes, so it reads the S9 `export.remove.*` rules
            from curation.export import ExportSettings

            # the vlm aesthetic source needs the project root
            extra["export"] = ExportSettings.from_config(config, root)

        def steps(store: Any) -> list[Step]:
            from curation.decision import DecisionNotRun

            inputs = decision_inputs(store, config, ds, concepts, rep_stage_hash)

            def run() -> list[Outcome]:
                try:
                    if which == "review-export":
                        return [
                            oc.from_review_export(r.review_export(store, ds, rs, inputs, run_id, **extra))
                        ]
                    report = r.review_import(store, ds, rs, inputs, run_id)
                    tree_reports = _import_tree_verdicts(store, config, root, concepts, run_id, r.tree_import)
                    if tree_reports:
                        report = _merge_tree_imports(store, report, tree_reports)
                    return [oc.from_review_import(report)]
                except (
                    DecisionNotRun
                ) as exc:  # the stage's own "run `decide` first": a `not_run`, not a failure
                    return [Outcome(which, oc.NOT_RUN, str(exc))]

            return [Step(which, run)]

        return steps

    return chain


def _review_run(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    """T-REVRUN: the agent CLI runner over the exported batches (`review.agents.*`); every setting is read at composition
    time, so a refusal precedes `Storage.open`. A missing executable or a damaged record is the stage's own `failed`."""
    from curation.review.agent_settings import AgentSettings

    ds, concepts = _decision_parts(config)
    ags = AgentSettings.from_config(config, root)
    rep_stage_hash = _rep_stage_hash(config)

    def steps(store: Any) -> list[Step]:
        from curation.decision import DecisionNotRun

        inputs = decision_inputs(store, config, ds, concepts, rep_stage_hash)

        def run() -> list[Outcome]:
            try:
                return [oc.from_review_run(r.review_run(store, ds, ags, inputs, run_id, project_root=root))]
            except DecisionNotRun as exc:
                return [Outcome("review-run", oc.NOT_RUN, str(exc))]

        return [Step("review-run", run)]

    return steps


def _context_export(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    """T-CTXGEN: one step writing the stored `ok` texts out per `create_context.output`; refused while disabled."""
    from curation.concepts import ConceptsSettings

    concepts = ConceptsSettings.from_config(config)
    ctx = concepts.create_context
    if ctx is None or not ctx.enabled:
        raise Refused(
            "input.folder_mode.create_context.enabled is false: there is no generated concept text to export"
        )

    def steps(store: Any) -> list[Step]:
        return [
            Step(
                "concept_context export",
                lambda: [oc.from_context_export(r.context_export(store, concepts, ctx))],
            )
        ]

    return steps


def _tree(config: Any, root: Path, run_id: str, r: Runners) -> Callable[[Any], list[Step]]:
    """T-023: one step, the S3 concept tree of every folder-mode source over a finished `score` run. Every setting (S3,
    `concepts.tree.*`, the tree's role, its backend, the role checks of `TreeInputs.build` and the client's request
    checks) is read here, so a refusal precedes `Storage.open`; S3 not current for a source is the stage's own `failed`, as in `route`."""
    from curation.concepts import ConceptsSettings
    from curation.concepts.tree import TreeInputs, TreeSettings
    from curation.vlm.client import check_requests
    from curation.vlm.settings import VlmSettings

    if r.concept_tree is None:
        raise Refused("the stage runners have no concept tree runner")
    run_tree = r.concept_tree
    tree = TreeSettings.from_config(config)
    inputs = TreeInputs.build(
        ConceptsSettings.from_config(config), tree, VlmSettings.from_config(config, root, (tree.role,))
    )
    # the client's own pure checks (adapter, schema, the exact dry build of the request), so a refused wire setting
    # exits 1 here, before `Storage.open`; the key file, the ledger and the transport stay with the run's client
    check_requests(inputs.vlm)

    def steps(store: Any) -> list[Step]:
        from curation.concepts.tree.relations import STAGE_PAIRS, STAGE_RELATIONS

        return [
            Step(
                TREE_STEP,
                lambda: [oc.from_tree(run_tree(store, inputs, run_id=run_id))],
                stages=(STAGE_PAIRS, STAGE_RELATIONS),
            )
        ]

    return steps


_CHAINS: dict[str, Callable[[Any, Path, str, Runners], Callable[[Any], list[Step]]]] = {
    "score": _score,
    "route": _route,
    "decide": _decide,
    "review-export": _review("review-export"),
    "review-import": _review("review-import"),
    "review-run": _review_run,
    "context-export": _context_export,
    "tree": _tree,
}
