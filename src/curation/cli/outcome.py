"""What a `curate` run reports: one `Outcome` per stage (or phase), the exit-code rule and the converters from the stages'
own summary objects (duck-typed on their attributes, so this module imports no stage and no model library).

Exit codes (protocol-bound, documented in docs/run-guide.md): 0 every stage done or resumed, 1 refused before any work,
2 bad command line, 3 a stage failed (a later stage that needs it is `skipped`), 4 no failure but a `not_run` is present.
A failure beats a `not_run`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_FAILED, EXIT_NOT_RUN = 0, 1, 2, 3, 4

DONE, RESUMED, NOT_RUN, FAILED, SKIPPED = "done", "resumed", "not_run", "failed", "skipped"  # protocol-bound


@dataclass(frozen=True, slots=True)
class Outcome:
    stage: str
    status: str
    detail: str = ""
    lines: tuple[str, ...] = ()  # sub-results shown under the stage (for example one line per filter)
    sub_not_run: int = (
        0  # `not_run` items inside a stage that itself finished (filters without a fitted threshold)
    )

    def detached(self) -> Outcome:
        """Copy every field on the producing stage thread, including its detail and sub-result lines."""
        return Outcome(
            str.__str__(str(self.stage)),
            str.__str__(str(self.status)),
            str.__str__(str(self.detail)),
            tuple(str.__str__(str(line)) for line in self.lines),
            int(self.sub_not_run),
        )

    def text(self) -> str:
        head = f"{self.stage}: {self.status}" + (f": {self.detail}" if self.detail else "")
        return "\n".join([head, *(f"  {line}" for line in self.lines)])


def exit_code(outcomes: Iterable[Outcome]) -> int:
    items = list(outcomes)
    if any(o.status == FAILED for o in items):
        return EXIT_FAILED
    if any(o.status == NOT_RUN or o.sub_not_run > 0 for o in items):
        return EXIT_NOT_RUN
    return EXIT_OK


def _first_line(exc: BaseException) -> str:
    message = str(exc)
    return f"{type(exc).__name__}: {message.splitlines()[0] if message else ''}".rstrip(": ")


def failed(stage: str, exc: BaseException) -> Outcome:
    """A stage's failure. When the exception carries its pass report (`.report`, attached by the pass's teardown),
    the report's evidence lines go with it: the secondary errors (a failed VRAM check, a teardown step) are shown
    even when another error is the headline."""
    headline = _first_line(exc)
    return Outcome(stage, FAILED, headline, _report_lines(exc, headline))


def interrupted(stage: str, exc: BaseException | None, prefix: str) -> Outcome:
    """A step stopped by Ctrl-C; `exc` is the interrupt when it is known to have stopped this step. The pass report
    it carries gives the evidence lines: a sampler or worker still running, an unverified VRAM return, the error the
    interrupt outranked."""
    headline = f"{prefix}: KeyboardInterrupt"
    lines = _report_lines(exc, headline) if exc is not None else ()
    return Outcome(stage, FAILED, headline, lines)


def _report_lines(exc: BaseException, headline: str) -> tuple[str, ...]:
    """The evidence lines of the pass report an exception carries. A recorded VRAM check failure that neither the
    visible headline nor an evidence line shows gets one line here (G5): an unverified VRAM return is never silent,
    whichever exception became the step's outcome. The comparison is with what is printed (`headline`), never with
    the exception's own text, which an interrupt's fixed headline does not show (R6-8)."""
    report = getattr(exc, "report", None)
    if report is None:
        return ()
    lines = _evidence_lines(report)
    vram = " ".join(str(getattr(report, "vram_error", "") or "").split())
    if vram and vram not in " ".join(" ".join([headline, *lines]).split()):
        lines = (*lines, f"error: VRAM check: {vram}")
    return lines


def _done_or_resumed(total: int, skipped: int) -> str:
    return RESUMED if total > 0 and skipped == total else DONE


# ---- converters: one per stage summary -----------------------------------------------------------------------------
EXAMPLE_PATHS = 3  # protocol-bound: example paths shown per warning line (display only, counts are exact)


def _examples(paths: Iterable[str]) -> str:
    return ", ".join(repr(p) for p in list(paths)[:EXAMPLE_PATHS])


def from_decode(report: Any) -> Outcome:
    total = len(report.shards)
    lines: list[str] = []
    # files below a subfolder of a reference folder (decisions 273, 274) are listed nowhere: say so (R-001)
    examples = getattr(report, "nested_examples", {})
    for sid, n in sorted(getattr(report, "nested_references", {}).items()):
        lines.append(
            f"{sid}: warning: {n} file(s) below a subfolder of a reference folder are not listed and not curated "
            f"(e.g. {_examples(examples.get(sid, ()))}); move them out of the reference folder"
        )
    info_examples = getattr(report, "info_other_examples", {})
    for sid, n in sorted(getattr(report, "info_other", {}).items()):
        lines.append(
            f"{sid}: warning: {n} file(s) in the info tree are neither a concept text file nor directly in a "
            f"reference folder and are ignored (e.g. {_examples(info_examples.get(sid, ()))})"
        )
    for where, note in sorted(getattr(report, "index_problems", {}).items()):
        lines.append(f"{where}: warning: pass index housekeeping failed ({note}); the pass itself finished")
    lines.extend(_timing_lines(report))
    return Outcome(
        "S0/S1 decode",
        _done_or_resumed(total, report.skipped),
        f"{total} shard(s), {report.skipped} already committed",
        tuple(lines),
    )


def from_gpu_pass(report: Any) -> Outcome:
    n_done, n_before = len(report.shards), len(report.already_done)
    if report.failed or report.unfinished:
        shards = sorted([*report.failed, *report.unfinished])
        reasons = "; ".join(f"{k}: {v}" for k, v in sorted(report.failed.items()))
        return Outcome(
            "S2 gpu_pass",
            FAILED,
            f"{len(report.failed)} shard(s) failed, {len(report.unfinished)} not taken ({', '.join(shards)}); {reasons}",
            _evidence_lines(report),
        )
    if report.vram_error:
        return Outcome("S2 gpu_pass", FAILED, f"VRAM check: {report.vram_error}", _evidence_lines(report))
    alive = getattr(report, "sampler_alive_pid", None)  # `run_gpu_pass` raises on it; a report can carry it
    if alive is not None:
        detail = f"lifecycle defect: the GPU utilization sampler (pid {alive}) is still running"
        return Outcome("S2 gpu_pass", FAILED, detail, _evidence_lines(report))
    status = RESUMED if n_done == 0 and n_before > 0 else DONE
    return Outcome(
        "S2 gpu_pass",
        status,
        f"{n_done} shard(s) written, {n_before} already committed",
        _evidence_lines(report),
    )


def from_gpu_pass_error(exc: Exception) -> Outcome:
    """A raised S2 failure: its message, plus the evidence lines of the pass report it carries (`GpuPassError.report`:
    a failed shard, a VRAM check, an error after the sampler started), so a failed `score` keeps them too."""
    report = getattr(exc, "report", None)
    lines = _evidence_lines(report) if report is not None else ()
    return Outcome("S2 gpu_pass", FAILED, _first_line(exc), lines)


def _evidence_lines(report: Any) -> tuple[str, ...]:
    """T-030 evidence of a pass (S2; the shared fields of S3 and S0/S1): the sampler's PID, its Parquet key and note,
    what was left running (sampler, its reader, a worker: lifecycle defects, which fail the pass), the secondary
    errors, and the pass's timing note. Duck-typed: a report without a field shows no line for it."""
    lines: list[str] = []
    pid, key, note = (getattr(report, k, None) for k in ("sampler_pid", "sampler_key", "sampler_note"))
    if pid is not None:
        lines.append(f"GPU utilization sampler pid {pid}: samples in {key or '(not kept)'}")
    if note:
        lines.append(f"warning: GPU utilization sampler: {note}")
    alive = getattr(report, "sampler_alive_pid", None)
    if alive is not None:
        lines.append(f"error: GPU utilization sampler pid {alive} is still running: stop it by that PID")
    if getattr(report, "sampler_reader_alive", False):
        lines.append(
            "error: the reader thread of the GPU utilization sampler is still running (its child exited)"
        )
    if getattr(report, "sampler_pipe_open", False):
        lines.append("error: the pipe of the GPU utilization sampler was not closed (its child exited)")
    for wid, worker_pid in sorted(getattr(report, "workers_alive", {}).items()):
        lines.append(f"error: worker {wid} (pid {worker_pid}) is still running: stop it by that PID")
    lines.extend(_duration_lines(report))
    # what did not become the headline: a VRAM check or teardown step that failed under another error, the pass's
    # own error when an interrupt outranked it
    lines.extend(f"error: {text}" for text in getattr(report, "secondary", ()))
    lines.extend(_timing_lines(report))
    return tuple(lines)


def _duration_lines(report: Any) -> list[str]:
    """T-GPUSTART section 5: the one `worker lifecycle durations (s)` line of a pass (S2, and each S3 execution),
    every sample in seconds, keys sorted. Evidence only, never a decision input; no samples, no line."""
    durations = getattr(report, "durations", {})
    if not durations:
        return []
    samples = "; ".join(f"{k} " + " ".join(f"{s:.3f}" for s in v) for k, v in sorted(durations.items()))
    return [f"worker lifecycle durations (s): {samples}"]


def _timing_lines(report: Any) -> list[str]:
    """T-030: why a pass's end-of-pass timing file was not written (its shards stay committed; `timings` lists them
    as missing). Evidence only."""
    note = getattr(report, "timing_note", "")
    return [f"warning: {note}; the shards are committed"] if note else []


def _reference_lines(sid: str, section: dict[str, Any]) -> list[str]:
    """The reference section of a source's S3 run report (`Discovery.reference_report`) as user-visible lines: how many
    concepts have references and how many are used, and the files that cannot be used, never dropped silently."""
    items = section.get("references", [])
    if not items:
        return []
    usable = sum(int(i["n_images"]) for i in items)
    used = sum(int(i["n_used"]) for i in items)
    out = [f"{sid}: reference images: {len(items)} concept(s), {used} used of {usable} usable"]
    unusable = [u for i in items for u in i["unusable"]]
    if unusable:
        by_status: dict[str, int] = {}
        for u in unusable:
            by_status[u["status"]] = by_status.get(u["status"], 0) + 1
        kinds = ", ".join(f"{k} {v}" for k, v in sorted(by_status.items()))
        out.append(
            f"{sid}: warning: {len(unusable)} reference file(s) cannot be used ({kinds}), "
            f"e.g. {_examples(u['path'] for u in unusable)}"
        )
    return out


def from_concepts(report: Any) -> Outcome:
    if not report.sources:
        return Outcome("S3 concepts", DONE, "no folder-mode source: S3 has nothing to do")
    ran = {sid: list(r.ran) for sid, r in report.sources.items()}
    status = DONE if any(ran.values()) else RESUMED
    detail = "; ".join(
        f"{sid}: ran {', '.join(r.ran) or 'nothing'}, committed before {', '.join(r.done_before) or 'nothing'}"
        for sid, r in sorted(report.sources.items())
    )
    lines: list[str] = []
    for sid, r in sorted(report.sources.items()):
        sources = getattr(r, "keyword_sources", None) or {}
        if (
            sources
        ):  # where each concept's keywords came from: a silent fallback would show here (R-011, R-013)
            lines.append(f"{sid}: keywords from " + ", ".join(f"{k} {v}" for k, v in sorted(sources.items())))
        lines.extend(f"{sid}: {n}" for n in getattr(r, "notes", ()))
        lines.extend(_reference_lines(sid, getattr(r, "references", None) or {}))
    for execution in getattr(report, "executions", ()):
        lines.extend(_duration_lines(execution))
        lines.extend(_timing_lines(execution))
    return Outcome("S3 concepts", status, detail, tuple(lines))


def from_probe(report: Any) -> Outcome:
    """T-032: the probe stage (`curation.probe.run.ProbeReport`): per source the concepts, plan and blocks written or
    resumed, then the pool's devices and timing lines."""
    from curation.probe.tables import STEP

    if not report.sources:
        return Outcome(STEP, DONE, "no folder-mode source: the probe has nothing to do")
    ran = any(c.get("plan_written") or c.get("blocks_queued") for c in report.sources.values())
    detail = "; ".join(
        f"{sid}: {c.get('concepts', 0)} concept(s), plan {'written' if c.get('plan_written') else 'resumed'}, "
        f"{c.get('blocks_queued', 0)} block(s) run, {c.get('blocks_resumed', 0)} resumed"
        for sid, c in sorted(report.sources.items())
    )
    lines: list[str] = []
    for execution in getattr(report, "executions", ()):
        lines.extend(_timing_lines(execution))
    return Outcome(STEP, DONE if ran else RESUMED, detail, tuple(lines))


def from_phases(prefix: str, summary: Any) -> list[Outcome]:
    """S4 and S5 summaries: one outcome per phase; `not_run` carries the phase's reason, filters that could not run count too."""
    out: list[Outcome] = []
    for p in summary.phases:
        out.append(
            Outcome(
                f"{prefix} {p.name}",
                p.status,
                p.detail,
                lines=tuple(getattr(p, "lines", ())),
                sub_not_run=int(p.counts.get("not_run", 0)) if p.status != NOT_RUN else 0,
            )
        )
    return out


def from_router(summary: Any) -> Outcome:
    n = len(summary.shards)
    skipped = sum(1 for s in summary.shards if s.status == RESUMED)
    bands = ", ".join(f"{k} {v}" for k, v in sorted(summary.band_counts().items()))
    lines = tuple(f"warning: {w}" for w in summary.warnings)
    return Outcome(
        "S6 router", _done_or_resumed(n, skipped), f"{n} shard(s), bands: {bands or 'none'}", lines
    )


def role_backend_lines(summary: Any) -> tuple[str, ...]:
    """Decision 327: one line per role naming the backend it used, marked when it was the `vlm.backends.main` default."""
    from curation.vlm.settings import VlmSettings  # local: this module imports no pipeline package at load

    return tuple(VlmSettings.role_backend_line(r) for r in getattr(summary, "role_backends", ()))


def from_context(report: Any) -> Outcome:
    """T-CTXGEN `concept_context`: `not_run` when a budget or backend stop left folders unasked (S3 then refuses
    with the pending count), `resumed` when every block was committed before, else `done`. The lines carry the
    decision 327 backend of every role and one line per generated folder."""
    stage = "S3 concept_context"
    lines = tuple(report.lines())
    if report.stopped:
        why = "; ".join(f"{r.source_id}: {r.stopped}" for r in report.sources.values() if r.stopped)
        return Outcome(
            stage, NOT_RUN, f"stopped ({why}); rerun after raising the budget or fixing the backend", lines
        )
    ran = sum(r.blocks_ran for r in report.sources.values())
    generated = sum(r.n_generated for r in report.sources.values())
    failed_n = sum(r.n_failed for r in report.sources.values())
    detail = f"{generated} generated, {failed_n} failed (folder name used)"
    return Outcome(stage, DONE if ran else RESUMED, detail, lines)


def _tree_source_line(r: Any) -> str:
    if r.skipped:
        return f"{r.source_id}: {r.n_concepts} concept(s), skipped ({r.skipped})"
    kinds: dict[str, int] = {}
    for c in r.contradictions:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
    found = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"
    line = (
        f"{r.source_id}: {r.n_concepts} concept(s), {r.n_pairs} pair(s) ({r.engine or 'no'} search), "
        f"{r.n_blocks} block(s): {r.blocks_done_before} committed before, {r.blocks_ran} ran, "
        f"{r.blocks_reasked} re-asked ({r.n_reasked} pair(s)); {r.n_labelled} labelled, {r.n_unlabelled} unlabelled; "
        f"{r.calls_sent} request(s) sent (the probe included); contradictions: {found}; "
        f"{len(r.review_batches)} review batch(es) written"
    )
    return line + (f"; stopped: {r.stopped}" if r.stopped else "")


def from_tree(report: Any) -> Outcome:
    """T-023 `tree` mode: `not_run` when a budget, quota, key or backend stop left a block uncommitted (the rerun
    asks it again), `resumed` when every block was committed before and nothing was re-asked, else `done`. The lines
    carry the decision 327 backend of every role, one line per source, its notes and the client's warnings."""
    stage = "S3 concept_tree"
    sources = list(report.sources.values())
    lines = list(role_backend_lines(report))
    for r in sources:
        lines.append(_tree_source_line(r))
        lines += [f"{r.source_id}: note: {n}" for n in r.notes]
        lines += [f"{r.source_id}: warning: {w}" for w in r.client_warnings]
    if report.stopped:
        why = "; ".join(f"{r.source_id}: {r.stopped}" for r in sources if r.stopped)
        return Outcome(
            stage,
            NOT_RUN,
            f"stopped ({why}); rerun after raising the budget or fixing the backend",
            tuple(lines),
        )
    # work of this invocation: a pair shard or a block committed, or a review batch written
    wrote = any(
        not r.pairs_done_before or r.blocks_ran or r.blocks_reasked or r.review_batches for r in sources
    )
    detail = f"{len(sources)} source(s), {sum(r.calls_sent for r in sources)} request(s) sent"
    return Outcome(stage, DONE if wrote else RESUMED, detail, tuple(lines))


def from_context_export(report: Any) -> Outcome:
    """T-CTXGEN export or in-place write: a refused target (a link or junction on the path, or no hard links) counts as
    a `not_run` item; a target that already has a concept text file is skipped and listed (never overwritten)."""
    lines = [f"skipped (a concept text file exists): {w}" for w in report.skipped]
    lines += [
        f"superseded (a text file or mapping-CSV row gives this concept now; not written): {w}"
        for w in getattr(report, "superseded", ())
    ]
    lines += [
        f"removed (a superseded mirror file of an earlier export): {w}"
        for w in getattr(report, "removed", ())
    ]
    reasons = getattr(report, "reasons", {})
    lines += [f"refused ({reasons.get(w, 'a link or junction on the path')}): {w}" for w in report.refused]
    detail = (
        f"{report.output}: {len(report.written)} written, {len(report.unchanged)} unchanged, "
        f"{len(report.skipped)} skipped, {len(report.refused)} refused"
    )
    status = DONE if report.written else RESUMED
    return Outcome("concept_context export", status, detail, tuple(lines), sub_not_run=len(report.refused))


def from_adjudication(summary: Any) -> Outcome:
    unreadable = (
        f"; {summary.n_unreadable} original(s) unreadable (retryable; check input.sources: "
        f"{', '.join(summary.unreadable_sources)})"
        if summary.n_unreadable
        else ""
    )
    rejected = (
        f"; {summary.n_rejected} request(s) rejected by the provider (the error text is in vlm_calls.reason_detail)"
        if summary.n_rejected
        else ""
    )
    if summary.stopped is not None or summary.chunks_not_run:
        return Outcome(
            "S7 vlm",
            NOT_RUN,
            f"stopped: {summary.stopped}; {summary.chunks_not_run} chunk(s) not run, {summary.n_sent} request(s) sent"
            + unreadable
            + rejected,
            role_backend_lines(summary),
        )
    if summary.n_unreadable:  # finished, but rows remain that a resume must ask: never reported as done
        return Outcome(
            "S7 vlm",
            NOT_RUN,
            f"{summary.n_queued} queued, {summary.n_sent} request(s) sent" + unreadable + rejected,
            role_backend_lines(summary)
            + tuple(f"warning: {k} x{v}" for k, v in sorted(summary.warnings.items())),
        )
    resumed = sum(1 for c in summary.chunks if c.status == RESUMED)
    return Outcome(
        "S7 vlm",
        _done_or_resumed(len(summary.chunks), resumed),
        f"{summary.n_queued} queued, {summary.n_sent} request(s) sent" + rejected,
        role_backend_lines(summary)
        + tuple(f"warning: {k} x{v}" for k, v in sorted(summary.warnings.items())),
    )


def from_decisions(summary: Any) -> Outcome:
    if summary.status == NOT_RUN:
        return Outcome("S8 decisions", NOT_RUN, summary.detail)
    resumed = sum(1 for s in summary.shards if s.status == RESUMED)
    lines = tuple(f"{k}: {v}" for k, v in sorted(summary.counts.items()))
    return Outcome(
        "S8 decisions",
        _done_or_resumed(len(summary.shards), resumed),
        f"{len(summary.shards)} shard(s), {resumed} already committed",
        lines,
    )


def from_export(summary: Any) -> Outcome:
    if summary.status == NOT_RUN:
        return Outcome("S9 export", NOT_RUN, summary.detail)
    run = summary.latest["run_id"] if summary.latest else "?"
    status = RESUMED if summary.status == RESUMED else DONE
    return Outcome("S9 export", status, f"{summary.status}, manifest of run {run}")


def from_review_export(report: Any) -> Outcome:
    status = DONE if report.written else RESUMED
    audit = ""
    if report.audit_pool:  # T-024: removed occurrences seen; the audit sample is part of the items sent
        audit = (
            f", audit: {report.audit_items} item(s) of {report.audit_pool} removed in "
            f"{len(report.audit_strata)} reason(s), {report.audit_sent_before} sent before"
        )
    return Outcome(
        "review-export",
        status,
        f"{len(report.written)} batch file(s) written, {report.items} item(s) sent, "
        f"{report.skipped_in_batch} already in a batch, {report.skipped_unresolved} unresolved{audit}",
        tuple(f"warning: {w}" for w in report.warnings),
    )


def from_review_run(report: Any) -> Outcome:
    """T-REVRUN: a batch the runner could not get an answer for is `failed` (every eligible provider tried and failed) or
    `not_run` (no eligible provider, budget spent, cancelled); a failure beats a `not_run`, as in `exit_code`."""
    lines = [f"calls {name}: {n}" for name, n in sorted(report.calls.items())]
    lines += [f"skipped provider (call_budget 0): {name}" for name in report.skipped_providers]
    lines += [f"batch {n} failed: {code}" for n, code in sorted(report.failed.items())]
    lines += [f"not_run {why}: batches {sorted(ns)}" for why, ns in sorted(report.not_run.items())]
    lines += [f"recovered: {note}" for note in report.recovered]
    lines += [f"warning: {w}" for w in report.warnings]
    counts = (
        f"{len(report.answered)} batch(es) answered, {len(report.already_answered)} already answered, "
        f"{len(report.failed)} failed, {sum(len(ns) for ns in report.not_run.values())} not run"
    )
    if report.failed:
        status = FAILED
    elif report.not_run:
        status = NOT_RUN
    else:
        status = DONE if report.answered else RESUMED
    return Outcome("review-run", status, counts, tuple(lines))


def from_review_import(report: Any) -> Outcome:
    status = DONE if report.committed else RESUMED
    return Outcome(
        "review-import",
        status,
        f"{len(report.files)} verdict file(s), {report.n_rows} row(s), {report.n_new} new or changed, "
        f"{report.n_unsure} unsure"
        + (
            f", audit (measurement only): {len(report.audit_files)} file(s), {report.audit_rows} row(s)"
            if report.audit_files
            else ""
        ),
        tuple(report.notes),
    )
