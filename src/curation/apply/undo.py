"""Undo the quarantine of one apply plan from its journal (T-013b, decision 67).

Every `quarantine` operation a whole segment records as `done` is moved back to its original path: no clobber (an
existing original with the journalled bytes counts as restored and the quarantined copy is left in place; other bytes
are a `conflict`), the restored bytes are compared with the journalled sha256, and the quarantined file is removed
only after that. Dry run by default; execute takes the journal lock and records its own segments under `undo/`, so an
interrupted undo resumes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation import fspath

from . import fsops
from .errors import ApplyRefused
from .journal import SEGMENTS, UNDO, plan_dir, read_plan, read_records, record, write_json, write_segment
from .lock import journal_lock
from .settings import ApplySettings

UNDO_LAYOUT = "apply_undo_report.v1"  # artifact-bound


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
            lines += [f"  {p['status']}: {p['relative_path']}: {p['detail']}" for p in self.problems]
        else:
            lines.append("  dry run: nothing moved")
        return "\n".join(lines)


def _restores(settings: ApplySettings, directory: Path) -> list[Restore]:
    plan = {r["op_id"]: r for r in read_plan(directory).to_pylist()}
    out: dict[str, Restore] = {}
    for rec in read_records(directory / SEGMENTS):
        if rec["kind"] != "quarantine" or rec["status"] != "done" or rec["op_id"] not in plan:
            continue
        row = plan[rec["op_id"]]
        original, quarantined = Path(row["source"]), Path(row["destinations"][0])
        root = settings.source(row["source_id"]).root
        if not fspath.is_under(original, root) or not fspath.is_under(quarantined, settings.quarantine_root):
            raise ApplyRefused(
                f"the journal of {directory.name} names paths outside the current input root or quarantine root "
                f"({original}, {quarantined}); undo with the profile the apply ran with"
            )
        out[rec["op_id"]] = Restore(
            rec["op_id"], row["source_id"], row["relative_path"], original, quarantined, str(rec["sha256"])
        )
    return list(out.values())


def _restore(r: Restore, settings: ApplySettings) -> dict[str, Any]:
    def rec(status: str, detail: str, sha: str | None = None, size: int | None = None) -> dict[str, Any]:
        return record(
            r.op_id,
            "restore",
            status,
            detail,
            source=r.quarantined,
            destinations=[r.original],
            sha256=sha,
            size=size,
        )

    last = ""
    for _ in range(settings.retry_limit + 1):
        try:
            if fsops.lexists(r.original):
                if fsops.is_link(r.original) or not fsops.is_regular(r.original):
                    return rec("conflict", "original_path_is_not_a_file")
                sha, size = fsops.hash_file(r.original)
                if sha != r.sha256:
                    return rec("conflict", "original_path_holds_other_bytes")
                return rec("done", "already_present", sha, size)
            if not fsops.lexists(r.quarantined):
                return rec("failed", "quarantined_file_missing")
            if fsops.is_link(r.quarantined) or not fsops.is_regular(r.quarantined):
                return rec("conflict", "quarantined_path_is_not_a_file")
            fsops.ensure_dir(r.original.parent, settings.source(r.source_id).root)
            linked = fsops.hard_link(r.quarantined, r.original)
            if linked == "linked":
                sha, size = fsops.hash_file(r.original)
                if sha != r.sha256:
                    fsops.remove(r.original)
                    return rec("conflict", "quarantined_file_changed")
            elif linked == "exists":
                continue  # appeared meanwhile: the next attempt compares it
            else:
                part = r.original.parent / f".{r.op_id}.undo.part"
                fsops.remove_if_exists(part)
                sha, size = fsops.copy_to_part(r.quarantined, part)
                if sha != r.sha256:
                    fsops.remove(part)
                    return rec("conflict", "quarantined_file_changed")
                if not fsops.publish(part, r.original):
                    fsops.remove(part)
                    continue
            fsops.remove(r.quarantined)
            return rec("done", "restored", sha, size)
        except OSError as exc:
            last = f"{type(exc).__name__}: {exc}"
    return rec("failed", last or "original_path_appeared_during_restore")


def run_undo(settings: ApplySettings, plan_id: str, *, execute: bool = False) -> UndoResult:
    """Restore the quarantined files of `plan_id` (the plan id or its hex part, as printed by the apply)."""
    directory = plan_dir(settings.journal, plan_id)
    if not fsops.lexists(directory):
        raise ApplyRefused(f"no apply journal for plan {plan_id!r} under {settings.journal}")
    with journal_lock(settings.journal):
        restores = _restores(settings, directory)
        result = UndoResult(restores=restores, executed=execute, directory=directory)
        if not execute:
            return result
        undo_dir = directory / UNDO
        done = {r["op_id"] for r in read_records(undo_dir) if r["status"] == "done"}
        pending = [r for r in restores if r.op_id not in done]
        chunks = [pending[i : i + settings.chunk_ops] for i in range(0, len(pending), settings.chunk_ops)]

        def run(chunk: list[Restore]) -> list[dict[str, Any]]:
            out = [_restore(r, settings) for r in chunk]
            write_segment(undo_dir, out)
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
