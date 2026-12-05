"""Undo the quarantine of one apply plan from its journal (T-013b, decision 67).

Refused while the apply has an interrupted attempt (an intent without an outcome): its effects are not accounted for,
so `run --execute` must first finish or reconcile them (F2). Every `quarantine` operation an outcome segment records
as `done` is moved back to its original path: both endpoints are checked at use (inside their roots, no link or
junction below the root, F3); no clobber (an existing original with the journalled bytes counts as restored and the
quarantined copy is left in place; other bytes are a `conflict`); after placing the file, the restored endpoint must be
inside its root, be the very file placed (same file id as the quarantined file or the published temporary) and hold
the journalled size and sha256 before the quarantined copy is removed, and only through `fsops.remove_verified` (F9);
otherwise the quarantined copy stays and the restore is a `conflict`. A READONLY quarantined file is restored and kept. Dry run by default (reads only, no lock); execute takes the journal lock and records intents and outcomes
under `undo/`, so an interrupted undo resumes; failed clean-ups are `leftovers`, retried and reported by every run."""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation import cancel

from . import fsops
from .drive import STOP_LAYOUT, STOP_REQUESTED, TEARDOWN_CUTOFF, failure_text, run_chunks
from .errors import ApplyRefused
from .journal import (
    INTENT_SCHEMA,
    INTENTS,
    SEGMENTS,
    UNDO,
    make_dirs,
    plan_dir,
    read_plan,
    read_records,
    record,
    unfinished,
    write_json,
    write_segment,
)
from .lock import journal_lock
from .recover import Attempt, Leftover, intent_of, new_attempt, reconcile, settle, sweep
from .settings import ApplySettings

UNDO_LAYOUT = "apply_undo_report.v2"  # artifact-bound
_UNDO_INTENTS = f"{UNDO}/{INTENTS}"
_UNDO_SEGMENTS = f"{UNDO}/{SEGMENTS}"
UNDO_STOP_REPORT = "undo_stop_report.json"  # artifact-bound: removed when the undo finishes


@dataclass(frozen=True, slots=True)
class Restore:
    op_id: str
    source_id: str
    relative_path: str
    original: Path
    quarantined: Path
    sha256: str
    size: int | None  # journalled size of the quarantined bytes


@dataclass(slots=True)
class UndoResult:
    restores: list[Restore]
    executed: bool
    directory: Path
    counts: dict[str, int] = field(default_factory=dict)
    problems: list[dict[str, Any]] = field(default_factory=list)
    stopped: bool = False  # a stop request ended the undo early; every started chunk is journalled
    failure: str | None = None  # a chunk failure seen together with the stop (also in the stop report)

    def text(self) -> str:
        lines = [f"undo of {self.directory.name}: {len(self.restores)} quarantined file(s)"]
        if self.executed:
            lines.append(f"  operations: {self.counts}")
            lines += [
                f"  {p['status']}: {p.get('relative_path', p.get('op_id'))}: {p['detail']}"
                for p in self.problems
            ]
            if self.failure is not None:
                lines.append(f"  failed chunk: {self.failure}")
            if self.stopped:
                lines.append("  stopped on request: rerun the same undo with --execute to finish")
        else:
            lines.append("  dry run: nothing moved")
        return "\n".join(lines)


def _directory(settings: ApplySettings, plan_id: str) -> Path:
    directory = plan_dir(settings.journal, plan_id)  # refuses anything but a plan id (F8)
    try:
        fsops.check_under(directory, settings.journal)
    except fsops.UnsafePath as exc:
        raise ApplyRefused(f"the journal directory of plan {plan_id!r} is not safe: {exc}") from exc
    if not fsops.lexists(directory) or not directory.is_dir():
        raise ApplyRefused(f"no apply journal for plan {plan_id!r} under {settings.journal}")
    return directory


def _restores(settings: ApplySettings, directory: Path) -> list[Restore]:
    open_ = unfinished(directory, INTENTS, SEGMENTS)
    if open_:
        raise ApplyRefused(
            f"the apply of plan {directory.name} was interrupted ({len(open_)} attempt(s) without an outcome); run "
            "`run --execute` with the same profile first, so every effect is reconciled and journalled, then undo"
        )
    plan = {r["op_id"]: r for r in read_plan(directory).to_pylist()}
    out: dict[str, Restore] = {}
    for rec in read_records(directory / SEGMENTS):
        cancel.check("apply undo")  # listing the restores stops at its next record (R1-4)
        if rec["kind"] != "quarantine" or rec["status"] != "done" or rec["op_id"] not in plan:
            continue
        row = plan[rec["op_id"]]
        out[rec["op_id"]] = Restore(
            rec["op_id"],
            row["source_id"],
            row["relative_path"],
            Path(row["source"]),
            Path(row["destinations"][0]),
            str(rec["sha256"]),
            rec["size"],
        )
    return list(out.values())


def _restore_once(r: Restore, attempt: Attempt, settings: ApplySettings) -> tuple[str, str] | None:
    """One try: (status, detail), or None when the original path appeared meanwhile (the next try compares it)."""
    src_root = settings.source(r.source_id).root
    fsops.check_under(r.original, src_root)
    fsops.check_under(r.quarantined, settings.quarantine_root)
    if fsops.lexists(r.original):
        if fsops.is_link(r.original) or not fsops.is_regular(r.original):
            return "conflict", "original_path_is_not_a_file"
        if not fsops.holds(r.original, r.sha256, r.size):
            return "conflict", "original_path_holds_other_bytes"
        return "done", "already_present,quarantined_copy_kept"
    if not fsops.lexists(r.quarantined):
        return "failed", "quarantined_file_missing"
    if fsops.is_link(r.quarantined) or not fsops.is_regular(r.quarantined):
        return "conflict", "quarantined_path_is_not_a_file"
    if not fsops.holds(r.quarantined, r.sha256, r.size):
        return "conflict", "quarantined_file_changed"
    fsops.ensure_dir(r.original.parent, src_root)
    linked = fsops.hard_link(r.quarantined, r.original)
    if linked == "exists":
        return None
    if linked == "linked":
        identity = r.quarantined  # the restored name must be the quarantined file itself
    else:
        part = attempt.parts[0]
        got, n = fsops.copy_to_part(r.quarantined, part)
        if got != r.sha256 or (r.size is not None and n != r.size):
            return "conflict", "quarantined_file_changed"
        stamp = os.lstat(fsops.native(part))
        if not fsops.publish(part, r.original):
            return None  # the part is removed by `settle`; the next try compares what is there
        identity = None
    # F9: before the quarantined copy goes, the restored endpoint must be inside its root, be the file we placed
    # (same file as the quarantined one, or the published temporary), and hold the journalled size and sha256
    fsops.check_under(r.original, src_root)
    same = (
        fsops.same_file(identity, r.original)
        if identity is not None
        else os.path.samestat(stamp, os.lstat(fsops.native(r.original)))
    )
    if not same or not fsops.holds(r.original, r.sha256, r.size):
        return (
            "conflict",
            f"restored_path_changed: {r.original} is not the restored file; the quarantined copy is kept",
        )
    assert attempt.tomb is not None
    fsops.check_under(r.quarantined, settings.quarantine_root)
    if fsops.is_read_only(r.quarantined):
        return "done", "restored,quarantined_copy_read_only_kept"  # a READONLY file is never removed
    if not fsops.remove_verified(r.quarantined, attempt.tomb, r.sha256, attempt.capture):
        return "done", "restored,quarantined_copy_changed_and_kept"
    return "done", "restored"


def _restore(r: Restore, attempt: Attempt, settings: ApplySettings) -> dict[str, Any]:
    """One restore with at most `runtime.retry_limit` retries; never raises (as `execute._do_op`): every try ends with
    `settle`, a retry starts only when nothing of the try stays, and what cannot be cleaned is in `leftovers`."""
    roots = _roots(settings)
    outcome: tuple[str, str] | None = None
    left: list[Leftover] = []
    for _ in range(settings.retry_limit + 1):
        try:
            outcome = _restore_once(r, attempt, settings)
        except fsops.UnsafePath as exc:
            outcome = ("conflict", f"unsafe_path: {exc}")
        except OSError as exc:
            outcome = ("failed", f"{type(exc).__name__}: {exc}")
            left = settle(attempt, r.quarantined, roots)
            if left:
                break
            continue
        except Exception as exc:  # fail closed: an unexpected error still yields an outcome
            outcome = ("failed", f"unexpected {type(exc).__name__}: {exc}")
        if outcome is not None:
            break
        left = settle(attempt, r.quarantined, roots)
        if left:
            break
    if outcome is None:
        outcome = ("failed", "original_path_appeared_during_restore")
    left = left or settle(attempt, r.quarantined, roots)
    status, detail = outcome
    if left:
        if status == "done" and any(x.is_tomb for x in left):
            status = "failed"
        detail = "; ".join([detail, *(x.detail for x in left)])
    return record(
        r.op_id,
        attempt.token,
        "restore",
        status,
        detail,
        source=r.quarantined,
        destinations=[r.original],
        sha256=r.sha256 if status == "done" else None,
        size=r.size if status == "done" else None,
        leftovers=[x.path for x in left],
    )


def _roots(settings: ApplySettings) -> list[Path]:
    return [settings.output_root, settings.quarantine_root, *(s.root for s in settings.sources)]


def _stop_report(
    directory: Path,
    reason: str,
    finished: list[tuple[int, list[dict[str, Any]]]],
    unsettled: int,
    settings: ApplySettings,
    failure: str | None,
) -> None:
    """The stopped undo's report: restores journalled so far, chunks still running at the cutoff (those with an
    intent are reconciled by the next `undo --execute`) and a chunk failure seen with the stop."""
    records = [rec for _, got in finished for rec in got]
    write_json(
        directory / UNDO_STOP_REPORT,
        {
            "layout": STOP_LAYOUT,
            "reason": reason,
            "teardown_timeout_s": settings.teardown_timeout_s,
            "operations": {s: sum(r["status"] == s for r in records) for s in ("done", "conflict", "failed")},
            "unsettled_chunks": unsettled,
            "failure": failure,
            "resume": "rerun the same undo command with --execute",
        },
    )


def run_undo(settings: ApplySettings, plan_id: str, *, execute: bool = False) -> UndoResult:
    """Restore the quarantined files of `plan_id` (`sha256:<64 hex>` or the 64 hex digits, as `run` prints it)."""
    directory = _directory(settings, plan_id)
    if not execute:
        restores = _restores(settings, directory)
        cancel.check("apply undo")  # a dry run never returns an ordinary result after a stop
        return UndoResult(restores=restores, executed=False, directory=directory)
    roots = _roots(settings)
    with journal_lock(settings.journal):
        restores = _restores(settings, directory)
        result = UndoResult(restores=restores, executed=True, directory=directory)
        make_dirs(settings.journal, directory / UNDO, directory / _UNDO_INTENTS, directory / _UNDO_SEGMENTS)
        result.problems.extend(reconcile(directory, _UNDO_INTENTS, _UNDO_SEGMENTS, roots))
        # leftovers of undo and of the apply itself are retried (a tomb goes back once its path is free) and reported
        result.problems.extend(sweep(directory, _UNDO_SEGMENTS, roots))
        result.problems.extend(sweep(directory, SEGMENTS, roots))
        done = {r["op_id"] for r in read_records(directory / _UNDO_SEGMENTS) if r["status"] == "done"}
        pending = [r for r in restores if r.op_id not in done]
        chunks = [pending[i : i + settings.chunk_ops] for i in range(0, len(pending), settings.chunk_ops)]

        def run(chunk: list[Restore]) -> list[dict[str, Any]]:
            attempts = [new_attempt(r.op_id, [r.original], r.quarantined, removes_source=True) for r in chunk]
            write_segment(
                directory / _UNDO_INTENTS,
                [
                    intent_of(r.op_id, "restore", r.quarantined, a)
                    for r, a in zip(chunk, attempts, strict=True)
                ],
                INTENT_SCHEMA,
            )
            out = [_restore(r, a, settings) for r, a in zip(chunk, attempts, strict=True)]
            write_segment(directory / _UNDO_SEGMENTS, out)
            return out

        finished: list[tuple[int, list[dict[str, Any]]]] = []
        by_id = {r.op_id: r for r in restores}

        def collect(index: int, got: list[dict[str, Any]]) -> None:
            finished.append((index, got))

        def cutoff(unsettled: list[int], failure: BaseException | None) -> None:
            _stop_report(
                directory, TEARDOWN_CUTOFF, list(finished), len(unsettled), settings, failure_text(failure)
            )

        drained = run_chunks(
            "undo",
            chunks,
            run,
            collect,
            workers=settings.workers,
            teardown_s=settings.teardown_timeout_s,
            on_cutoff=cutoff,
        )
        result.stopped, result.failure = drained.stopped, failure_text(drained.failure)
        records = [rec for _, got in sorted(finished, key=lambda item: item[0]) for rec in got]
        counts = {"done_earlier": len(done & set(by_id)), "done": 0, "conflict": 0, "failed": 0}
        for rec in records:
            counts[rec["status"]] += 1
            if rec["status"] != "done" or rec["leftovers"]:
                result.problems.append(
                    {
                        "op_id": rec["op_id"],
                        "status": rec["status"],
                        "detail": rec["detail"],
                        "paths": rec["leftovers"],
                    }
                )
        for p in result.problems:
            if p["op_id"] in by_id:
                p.setdefault("relative_path", by_id[p["op_id"]].relative_path)
        result.counts = counts
        if result.stopped:
            _stop_report(directory, STOP_REQUESTED, finished, 0, settings, result.failure)
            return result
        with contextlib.suppress(FileNotFoundError):  # an earlier stop of this undo is now finished
            os.remove(fsops.native(directory / UNDO_STOP_REPORT))
        write_json(
            directory / "undo_report.json",
            {
                "layout": UNDO_LAYOUT,
                "operations": counts,
                "problems": result.problems,
                "restores": len(restores),
            },
        )
    return result
