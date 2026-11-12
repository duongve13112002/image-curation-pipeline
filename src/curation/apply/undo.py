"""Undo the quarantine of one apply plan from its journal (T-013b, decision 67).

Refused while the apply has an interrupted attempt (an intent without an outcome): its effects are not accounted for,
so `run --execute` must first finish or reconcile them (F2). Every `quarantine` operation an outcome segment records
as `done` is moved back to its original path: both endpoints are checked at use (inside their roots, no link or
junction below the root, F3); no clobber (an existing original with the journalled bytes counts as restored and the
quarantined copy is left in place; other bytes are a `conflict`); the restored bytes are compared with the journalled
sha256; the quarantined file is removed only through `fsops.remove_verified`. Dry run by default (reads only, no
lock); execute takes the journal lock and records intents and outcomes under `undo/`, so an interrupted undo resumes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import fsops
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
from .recover import Attempt, clean_parts, intent_of, new_attempt, reconcile, restore_tomb
from .settings import ApplySettings

UNDO_LAYOUT = "apply_undo_report.v2"  # artifact-bound
_UNDO_INTENTS = f"{UNDO}/{INTENTS}"
_UNDO_SEGMENTS = f"{UNDO}/{SEGMENTS}"


@dataclass(frozen=True, slots=True)
class Restore:
    op_id: str
    source_id: str
    relative_path: str
    original: Path
    quarantined: Path
    sha256: str


@dataclass(slots=True)
class UndoResult:
    restores: list[Restore]
    executed: bool
    directory: Path
    counts: dict[str, int] = field(default_factory=dict)
    problems: list[dict[str, Any]] = field(default_factory=list)

    def text(self) -> str:
        lines = [f"undo of {self.directory.name}: {len(self.restores)} quarantined file(s)"]
        if self.executed:
            lines.append(f"  operations: {self.counts}")
            lines += [
                f"  {p['status']}: {p.get('relative_path', p.get('op_id'))}: {p['detail']}"
                for p in self.problems
            ]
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
        )
    return list(out.values())


def _restore(r: Restore, attempt: Attempt, settings: ApplySettings) -> dict[str, Any]:
    def rec(status: str, detail: str, sha: str | None = None, size: int | None = None) -> dict[str, Any]:
        return record(
            r.op_id,
            attempt.token,
            "restore",
            status,
            detail,
            source=r.quarantined,
            destinations=[r.original],
            sha256=sha,
            size=size,
        )

    src_root = settings.source(r.source_id).root
    roots = [settings.quarantine_root, src_root]
    last = ""
    try:
        for _ in range(settings.retry_limit + 1):
            try:
                fsops.check_under(r.original, src_root)
                fsops.check_under(r.quarantined, settings.quarantine_root)
                if fsops.lexists(r.original):
                    if not fsops.is_regular(r.original):
                        return rec("conflict", "original_path_is_not_a_file")
                    sha, size = fsops.hash_file(r.original)
                    if sha != r.sha256:
                        return rec("conflict", "original_path_holds_other_bytes")
                    return rec("done", "already_present", sha, size)
                if not fsops.lexists(r.quarantined):
                    return rec("failed", "quarantined_file_missing")
                if not fsops.is_regular(r.quarantined):
                    return rec("conflict", "quarantined_path_is_not_a_file")
                sha, size = fsops.hash_file(r.quarantined)
                if sha != r.sha256:
                    return rec("conflict", "quarantined_file_changed")
                fsops.ensure_dir(r.original.parent, src_root)
                linked = fsops.hard_link(r.quarantined, r.original)
                if linked == "exists":
                    continue  # appeared meanwhile: the next try compares it
                if linked != "linked":
                    part = attempt.parts[0]
                    got, _ = fsops.copy_to_part(r.quarantined, part)
                    if got != r.sha256:
                        fsops.remove(part)
                        return rec("conflict", "quarantined_file_changed")
                    if not fsops.publish(part, r.original):
                        fsops.remove(part)
                        continue
                assert attempt.tomb is not None
                if not fsops.remove_verified(r.quarantined, attempt.tomb, r.sha256):
                    return rec("done", "restored,quarantined_copy_changed_and_kept", sha, size)
                return rec("done", "restored", sha, size)
            except fsops.UnsafePath as exc:
                return rec("conflict", f"unsafe_path: {exc}")
            except OSError as exc:
                last = f"{type(exc).__name__}: {exc}"
                clean_parts(attempt, roots)
        return rec("failed", last or "original_path_appeared_during_restore")
    finally:
        clean_parts(attempt, roots)
        if attempt.tomb is not None:
            restore_tomb(attempt.tomb, r.quarantined, roots)


def run_undo(settings: ApplySettings, plan_id: str, *, execute: bool = False) -> UndoResult:
    """Restore the quarantined files of `plan_id` (`sha256:<64 hex>` or the 64 hex digits, as `run` prints it)."""
    directory = _directory(settings, plan_id)
    if not execute:
        return UndoResult(restores=_restores(settings, directory), executed=False, directory=directory)
    roots = [settings.quarantine_root, *(s.root for s in settings.sources)]
    with journal_lock(settings.journal):
        restores = _restores(settings, directory)
        result = UndoResult(restores=restores, executed=True, directory=directory)
        make_dirs(settings.journal, directory / UNDO, directory / _UNDO_INTENTS, directory / _UNDO_SEGMENTS)
        result.problems.extend(reconcile(directory, _UNDO_INTENTS, _UNDO_SEGMENTS, roots))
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

        records: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="undo") as pool:
            for got in pool.map(run, chunks):
                records.extend(got)
        by_id = {r.op_id: r for r in restores}
        counts = {"done_earlier": len(done & set(by_id)), "done": 0, "conflict": 0, "failed": 0}
        for rec in records:
            counts[rec["status"]] += 1
            if rec["status"] != "done":
                result.problems.append(
                    {
                        "relative_path": by_id[rec["op_id"]].relative_path,
                        "status": rec["status"],
                        "detail": rec["detail"],
                    }
                )
        result.counts = counts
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
