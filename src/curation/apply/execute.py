"""Plan, and with `execute=True` perform, the file operations of the current manifests (T-013b).

Dry run (the default) writes only `plan.parquet` and `plan_report.json` into the journal; no input, output or quarantine
file is created, changed or removed. Execute takes the journal lock, reconciles interrupted attempts (`recover`), skips
every operation an outcome segment records as `done`, and runs the rest in chunks of `apply.chunk_ops` on a pool of
`apply.workers` threads (file copying waits on I/O and releases the GIL). Before a chunk acts, its intent segment is
written. Each operation is idempotent and fails closed:

- every path is checked at use (`fsops.check_under`: inside its root, no link or junction below the root);
- the source is hashed first and must match `content_id` (a row without one uses its current bytes as the reference);
- an existing destination with the reference bytes counts as done; any other is a `conflict`, never overwritten;
- copies go to a temporary file of this attempt, are hashed while written, compared and published without clobbering;
- a source is removed (move, quarantine, delete) only after every destination is re-hashed and the source itself,
  renamed to this attempt's tomb, still hashes to the reference (`fsops.remove_verified`); a row without
  `content_id` is never deleted (Q5); a READONLY source is never removed (`source_read_only`);
- a failed clean-up never aborts the chunk: it is named in the outcome's `leftovers`, retried and reported by every
  later run (`recover.sweep`, before any operation).
"""

from __future__ import annotations

import contextlib
import os
from collections import defaultdict
from collections.abc import Generator, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation import cancel
from curation.storage import Storage

from . import fsops
from .currency import CurrentExport, ExportStore, S8Check, check_current
from .drive import STOP_LAYOUT, STOP_REQUESTED, TEARDOWN_CUTOFF, failure_text, run_chunks
from .errors import ApplyRefused
from .journal import (
    INTENT_SCHEMA,
    INTENTS,
    PLAN_FILE,
    SEGMENTS,
    UNDO,
    make_dirs,
    plan_dir,
    plan_hex,
    read_records,
    record,
    write_json,
    write_segment,
)
from .lock import journal_lock
from .plan import Op, Plan, build_plan, sweep_spools
from .recover import Attempt, Leftover, intent_of, new_attempt, reconcile, settle, sweep
from .settings import ApplySettings

REPORT_LAYOUT = "apply_report.v2"  # artifact-bound
STOP_REPORT = "stop_report.json"  # artifact-bound: removed when the plan finishes


@dataclass(slots=True)
class ApplyResult:
    plan: Plan
    executed: bool
    directory: Path
    counts: dict[str, int] = field(default_factory=dict)  # status -> operations (this run and earlier runs)
    problems: list[dict[str, Any]] = field(default_factory=list)  # conflicts and failures of this run
    stopped: bool = False  # a stop request ended the run early; every started chunk is journalled
    failure: str | None = None  # a chunk failure seen together with the stop (also in the stop report)

    def text(self) -> str:
        s = self.plan.summary()
        lines = [
            f"apply plan {self.plan.apply_run_id} ({'executed' if self.executed else 'dry run'})",
            f"  profile purpose: {self.plan.settings.export.purpose or 'unset'}",
            f"  rows per kind: {s['rows_per_kind']}",
            f"  checks: {s['checks']}",
        ]
        if s["folder_replacements"]:
            lines.append(f"  tag folders with replaced characters: {s['folder_replacements']}")
        if self.executed:
            lines.append(f"  operations: {self.counts}")
            for p in self.problems:
                lines.append(f"  {p['status']}: {p.get('relative_path', p['op_id'])}: {p['detail']}")
            if self.failure is not None:
                lines.append(f"  failed chunk: {self.failure}")
            if self.stopped:
                lines.append("  stopped on request: rerun the same command with --execute to finish")
        lines.append(f"  journal: {self.directory}")
        return "\n".join(lines)


class _Outcome(Exception):
    """A per-operation result other than done (conflict or failed)."""

    def __init__(self, status: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _conflict(detail: str) -> _Outcome:
    return _Outcome("conflict", detail)


_holds = fsops.holds


def _roots(settings: ApplySettings) -> list[Path]:
    return [settings.output_root, settings.quarantine_root, *(s.root for s in settings.sources)]


def _place(
    op: Op, settings: ApplySettings, attempt: Attempt, *, dest_root: Path, remove_source: bool
) -> tuple[str, int, str]:
    """Copy (and for move and quarantine, then remove) the source of `op` into every destination."""
    assert op.source is not None
    src = op.source
    fsops.check_under(src, settings.source(op.source_id).root)
    for dst in op.destinations:
        fsops.check_under(dst, dest_root)
    present = fsops.lexists(src)
    notes: list[str] = []
    if present:
        if not fsops.is_regular(src):
            raise _conflict("source_is_not_a_file")
        if remove_source and fsops.is_read_only(src):
            # PM decision pending user review (round 2): a READONLY input is never removed; nothing is copied either
            raise _conflict("source_read_only")
        ref, size = fsops.hash_file(src)
        if op.content_id is not None and ref != op.content_id:
            raise _conflict("source_changed")
        donor = src
    else:
        if attempt.tomb is not None and fsops.lexists(attempt.tomb):
            # S2: the source is this attempt's own tomb, not a source an earlier attempt removed
            raise _Outcome("failed", f"source_held_in_tomb: {attempt.tomb}")
        # resume after an earlier, finished attempt removed the source: missing destinations come from a verified one
        found = None
        for d in op.destinations:
            if fsops.lexists(d) and not fsops.is_link(d) and fsops.is_regular(d):
                sha, n = fsops.hash_file(d)
                if op.content_id is None or sha == op.content_id:
                    found = (d, sha, n)
                    break
        if found is None:
            raise _Outcome("failed", "source_missing")
        donor, ref, size = found
        if op.content_id is None:
            notes.append("unverified")
    for i, dst in enumerate(op.destinations):
        fsops.ensure_dir(dst.parent, dest_root)
        if fsops.lexists(dst):
            if not _holds(dst, ref):
                raise _conflict(f"destination_differs: {dst}")
            notes.append("existing_identical")
            continue
        if present and remove_source and len(op.destinations) == 1:
            linked = fsops.hard_link(src, dst)
            if linked == "linked":
                notes.append("linked")  # the same file as the hashed source; verified again before removal
                continue
            if linked == "exists":
                if not _holds(dst, ref):
                    raise _conflict(f"destination_differs: {dst}")
                continue
        part = attempt.parts[i]
        got, n = fsops.copy_to_part(donor, part)
        if got != ref or fsops.size_of(part) != n:
            fsops.remove(part)
            raise _conflict("source_changed")
        if not fsops.publish(part, dst):
            fsops.remove(part)
            if not _holds(dst, ref):
                raise _conflict(f"destination_differs: {dst}")
        elif fsops.size_of(dst) != n:
            raise _Outcome("failed", f"size_after_publish_differs: {dst}")
        notes.append("copied")
    if remove_source and present:
        for dst in op.destinations:  # every copy is re-verified right before the only original goes
            fsops.check_under(dst, dest_root)
            if not _holds(dst, ref):
                raise _Outcome("failed", f"destination_changed_before_source_removal: {dst}")
        assert attempt.tomb is not None
        fsops.check_under(src, settings.source(op.source_id).root)
        if not fsops.remove_verified(src, attempt.tomb, ref, attempt.capture):
            raise _conflict("source_changed")
        notes.append("source_removed")
    if op.content_id is None and "unverified" not in notes:
        notes.append("unverified")
    return ref, size, ",".join(dict.fromkeys(notes))


def _delete(op: Op, settings: ApplySettings, attempt: Attempt) -> tuple[str | None, int | None, str]:
    if op.content_id is None:  # never reached through the plan (Q5); a guard if the plan were bypassed
        raise _conflict("no_content_id_never_deleted")
    assert op.source is not None and attempt.tomb is not None
    fsops.check_under(op.source, settings.source(op.source_id).root)
    if not fsops.lexists(op.source):
        if fsops.lexists(attempt.tomb):  # S2 class: the source is this attempt's own tomb, not gone
            raise _Outcome("failed", f"source_held_in_tomb: {attempt.tomb}")
        return None, None, "source_absent"
    if not fsops.is_regular(op.source):
        raise _conflict("source_is_not_a_file")
    if fsops.is_read_only(op.source):
        raise _conflict("source_read_only")
    sha, size = fsops.hash_file(op.source)
    if sha != op.content_id or not fsops.remove_verified(
        op.source, attempt.tomb, op.content_id, attempt.capture
    ):
        raise _conflict("source_changed")
    return sha, size, "deleted"


def _attempt_once(
    op: Op, attempt: Attempt, settings: ApplySettings
) -> tuple[str, str, str | None, int | None]:
    """(status, detail, sha256, size) of one try; an operating-system error propagates to the retry loop."""
    try:
        if op.kind == "delete":
            sha, size, detail = _delete(op, settings, attempt)
        else:
            root = settings.quarantine_root if op.kind == "quarantine" else settings.output_root
            sha, size, detail = _place(op, settings, attempt, dest_root=root, remove_source=op.kind != "copy")
        return "done", detail, sha, size
    except _Outcome as out:
        return out.status, out.detail, None, None
    except fsops.UnsafePath as exc:
        return "conflict", f"unsafe_path: {exc}", None, None


def _do_op(op: Op, attempt: Attempt, settings: ApplySettings) -> dict[str, Any]:
    """One operation with at most `runtime.retry_limit` retries of an operating-system error. Never raises: every
    try ends with `settle` (this attempt's temporary files removed, its tomb put back), a retry starts only when
    nothing of the try stays (S2: the source is back where it was), and whatever cannot be cleaned is named in the
    outcome's `leftovers` (S1) for every later run to retry and report."""
    roots = _roots(settings)
    outcome: tuple[str, str, str | None, int | None] | None = None
    left: list[Leftover] = []
    for _ in range(settings.retry_limit + 1):
        try:
            outcome = _attempt_once(op, attempt, settings)
        except OSError as exc:
            outcome = ("failed", f"{type(exc).__name__}: {exc}", None, None)
            left = settle(attempt, op.source, roots)
            if left:
                break  # never retry over this try's own leftovers
            continue
        except (
            Exception
        ) as exc:  # fail closed: an unexpected error still yields an outcome for this operation
            outcome = ("failed", f"unexpected {type(exc).__name__}: {exc}", None, None)
        break
    assert outcome is not None
    left = left or settle(attempt, op.source, roots)
    status, detail, sha, size = outcome
    if left:
        if status == "done" and any(x.is_tomb for x in left):
            status = (
                "failed"  # cannot happen through `_place` (the tomb is gone once done); fail closed anyway
            )
        detail = "; ".join([detail, *(x.detail for x in left)])
    return record(
        op.op_id,
        attempt.token,
        op.kind,
        status,
        detail,
        source=op.source,
        destinations=op.destinations,
        sha256=sha if status == "done" else None,
        size=size if status == "done" else None,
        leftovers=[x.path for x in left],
    )


def _run_chunk(ops: Sequence[Op], settings: ApplySettings, directory: Path) -> list[dict[str, Any]]:
    attempts = [
        new_attempt(
            op.op_id, op.destinations, op.source, removes_source=op.kind in ("move", "quarantine", "delete")
        )
        for op in ops
    ]
    write_segment(
        directory / INTENTS,
        [intent_of(op.op_id, op.kind, op.source, a) for op, a in zip(ops, attempts, strict=True)],
        INTENT_SCHEMA,
    )
    out = [_do_op(op, a, settings) for op, a in zip(ops, attempts, strict=True)]
    write_segment(directory / SEGMENTS, out)
    return out


def run_apply(
    store: ExportStore,
    settings: ApplySettings,
    *,
    execute: bool = False,
    source_ids: Sequence[str] | None = None,
    manifest_bytes: bytes | None = None,
    s8: S8Check | None = None,
) -> ApplyResult:
    """Check the manifests (a to d), plan, write the plan and its report; with `execute`, perform the plan. `store` is a
    `Storage` (needed for check d) or the command's read-only view."""
    if s8 is not None and not isinstance(store, Storage):
        raise ApplyRefused("check (d) needs the storage layer (`Storage`), not a read-only view")
    settings.check_roots()
    current = check_current(store, settings, source_ids=source_ids, manifest_bytes=manifest_bytes, s8=s8)
    if execute and settings.export.purpose == "smoke":
        raise ApplyRefused(
            "cannot run apply with --execute on a smoke-purpose manifest "
            "(profile purpose is 'smoke'; dev-machine smoke runs are never applied for real; "
            "plan and dry run still work)"
        )
    for sid in current.manifests:
        root = settings.source(sid).root
        if not fsops.lexists(root) or not root.is_dir():
            raise ApplyRefused(f"the input root of source {sid!r} ({root}) is not a directory")
    return _run_plan(current, settings, execute)


def _pending_chunks(
    plan: Plan, settings: ApplySettings, done: set[str], earlier: set[str]
) -> Generator[list[Op], None, None]:
    """The operations still to do, in plan order and in chunks of exactly `apply.chunk_ops` (the last may be
    shorter), streamed from the plan file; `earlier` collects the plan's op ids that an earlier run finished."""
    chunk: list[Op] = []
    # closing: a consumer that stops early (a chunk raised) closes the plan file reader at once, not at collection
    with contextlib.closing(plan.batches(settings.chunk_ops)) as batches:
        for ops in batches:
            for op in ops:
                cancel.check("apply chunks")  # many done or skipped rows cannot delay a stop (R1-2)
                if op.op_id in done:
                    earlier.add(op.op_id)
                elif op.kind != "skip":
                    chunk.append(op)
                    if len(chunk) == settings.chunk_ops:
                        yield chunk
                        chunk = []
    if chunk:
        yield chunk


@contextlib.contextmanager
def _planned(settings: ApplySettings, current: CurrentExport) -> Iterator[Plan]:
    """Plan under the journal lock (AF24-C5): the lock admits one planner, so every spool found now was left by a
    killed one and is swept first; this plan's spool is removed on every exit unless it became the plan file."""
    sweep_spools(settings.journal, settings.spool_unlink_timeout_s)
    plan = build_plan(settings, current)
    try:
        yield plan
    finally:
        plan.discard()


def _stop_report(
    directory: Path,
    name: str,
    reason: str,
    counts: dict[str, int],
    found: Sequence[tuple[int, list[dict[str, Any]]]],
    unsettled: int,
    settings: ApplySettings,
    failure: str | None,
) -> None:
    """What a stopped run leaves beside its journal: the reason, the operations journalled so far (`done_earlier`
    counts only the chunks read before the stop), the chunks still running at the cutoff (the next run reconciles
    those that published an intent), the problems of the settled chunks and a chunk failure seen with the stop."""
    write_json(
        directory / name,
        {
            "layout": STOP_LAYOUT,
            "reason": reason,
            "teardown_timeout_s": settings.teardown_timeout_s,
            "operations": dict(counts),
            "unsettled_chunks": unsettled,
            "problems": [p for _, mine in sorted(found, key=lambda item: item[0]) for p in mine],
            "failure": failure,
            "resume": "rerun the same command with --execute",
        },
    )


def _run_plan(current: CurrentExport, settings: ApplySettings, execute: bool) -> ApplyResult:
    with journal_lock(settings.journal), _planned(settings, current) as plan:
        directory = plan_dir(settings.journal, plan.plan_id)
        result = ApplyResult(plan=plan, executed=execute, directory=directory)
        if execute:
            for previous in settings.journal.iterdir():
                try:
                    plan_hex(previous.name)
                except ApplyRefused:
                    continue
                if previous == directory:
                    continue
                try:
                    fsops.check_under(previous, settings.journal)
                    if not previous.is_dir():
                        raise ApplyRefused(f"journal entry is not a directory: {previous}")
                    for subdir in (INTENTS, SEGMENTS, UNDO, f"{UNDO}/{INTENTS}", f"{UNDO}/{SEGMENTS}"):
                        fsops.check_under(previous / subdir, settings.journal)
                    problems = reconcile(previous, INTENTS, SEGMENTS, _roots(settings))
                    problems += reconcile(
                        previous, f"{UNDO}/{INTENTS}", f"{UNDO}/{SEGMENTS}", _roots(settings)
                    )
                    problems += sweep(previous, SEGMENTS, _roots(settings))
                    problems += sweep(previous, f"{UNDO}/{SEGMENTS}", _roots(settings))
                    if problems:
                        raise ApplyRefused(f"earlier journal {previous} has unresolved recovery: {problems}")
                except (OSError, fsops.UnsafePath) as exc:
                    raise ApplyRefused(f"cannot recover earlier journal {previous}: {exc}") from exc
        cancel.check("apply plan")  # a stop during planning publishes no plan (R1-4)
        make_dirs(settings.journal, directory)
        plan.publish(directory / PLAN_FILE)
        write_json(
            directory / "plan_report.json", {"layout": REPORT_LAYOUT, "dry_run": True, **plan.summary()}
        )
        if not execute:
            cancel.check("apply plan")  # a dry run never returns an ordinary result after a stop
            return result
        make_dirs(settings.journal, directory / INTENTS, directory / SEGMENTS)
        result.problems.extend(reconcile(directory, INTENTS, SEGMENTS, _roots(settings)))
        # before any operation: retry recorded leftovers, so a kept tomb goes back once its path is free (and an
        # operation that reruns finds its source where it was); what stays is reported on every run
        result.problems.extend(sweep(directory, SEGMENTS, _roots(settings)))
        result.problems.extend(sweep(directory, f"{UNDO}/{SEGMENTS}", _roots(settings)))
        done = {r["op_id"] for r in read_records(directory / SEGMENTS) if r["status"] == "done"}
        earlier: set[str] = set()
        counts = {"done_earlier": 0, "done": 0, "conflict": 0, "failed": 0}
        found: list[tuple[int, list[dict[str, Any]]]] = []  # (chunk number, its problems)

        def collect(index: int, chunk_records: list[dict[str, Any]]) -> None:
            mine = []
            for r in chunk_records:
                counts[r["status"]] += 1
                if r["status"] != "done" or r["leftovers"]:
                    mine.append(
                        {
                            "op_id": r["op_id"],
                            "status": r["status"],
                            "detail": r["detail"],
                            "paths": r["leftovers"],
                        }
                    )
            found.append((index, mine))

        def cutoff(unsettled: list[int], failure: BaseException | None) -> None:
            counts["done_earlier"] = len(earlier)
            _stop_report(
                directory,
                STOP_REPORT,
                TEARDOWN_CUTOFF,
                dict(counts),
                list(found),
                len(unsettled),
                settings,
                failure_text(failure),
            )

        # At most `apply.workers` chunks are in flight, so only that many chunks of operations are in memory
        # (PF-009); the chunks stream from the plan file and problems are reported in plan order. A stop ends
        # submission; the running chunks get `apply.teardown_timeout_s` (drive.py).
        with contextlib.closing(_pending_chunks(plan, settings, done, earlier)) as pending:
            drained = run_chunks(
                "apply",
                pending,
                lambda chunk: _run_chunk(chunk, settings, directory),
                collect,
                workers=settings.workers,
                teardown_s=settings.teardown_timeout_s,
                on_cutoff=cutoff,
            )
        result.stopped, result.failure = drained.stopped, failure_text(drained.failure)
        counts["done_earlier"] = len(earlier)
        for _, mine in sorted(found, key=lambda item: item[0]):
            result.problems.extend(mine)
        wanted: dict[str, list[dict[str, Any]]] = defaultdict(list)  # reconcile and sweep problems too
        for p in result.problems:
            wanted[p["op_id"]].append(p)
        if wanted:
            for ops in plan.batches(settings.chunk_ops):
                for op in ops:
                    for p in wanted.get(op.op_id, ()):
                        p.setdefault("relative_path", op.relative_path)
                        p.setdefault("source_id", op.source_id)
        result.counts = counts
        if result.stopped:
            _stop_report(directory, STOP_REPORT, STOP_REQUESTED, counts, found, 0, settings, result.failure)
            return result
        with contextlib.suppress(FileNotFoundError):
            os.remove(fsops.native(directory / STOP_REPORT))  # an earlier stop of this plan is now finished
        write_json(
            directory / "execute_report.json",
            {
                "layout": REPORT_LAYOUT,
                "dry_run": False,
                **plan.summary(),
                "operations": counts,
                "problems": result.problems,
            },
        )
    return result
