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
  `content_id` is never deleted (Q5).
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation.storage import Storage

from . import fsops
from .currency import ExportStore, S8Check, check_current
from .errors import ApplyRefused
from .journal import (
    INTENT_SCHEMA,
    INTENTS,
    PLAN_FILE,
    SEGMENTS,
    make_dirs,
    plan_dir,
    read_records,
    record,
    write_json,
    write_segment,
    write_table,
)
from .lock import journal_lock
from .plan import Op, Plan, build_plan
from .recover import Attempt, clean_parts, intent_of, new_attempt, reconcile, restore_tomb
from .settings import ApplySettings

REPORT_LAYOUT = "apply_report.v2"  # artifact-bound


@dataclass(slots=True)
class ApplyResult:
    plan: Plan
    executed: bool
    directory: Path
    counts: dict[str, int] = field(default_factory=dict)  # status -> operations (this run and earlier runs)
    problems: list[dict[str, Any]] = field(default_factory=list)  # conflicts and failures of this run

    def text(self) -> str:
        s = self.plan.summary()
        lines = [
            f"apply plan {self.plan.apply_run_id} ({'executed' if self.executed else 'dry run'})",
            f"  rows per kind: {s['rows_per_kind']}",
            f"  checks: {s['checks']}",
        ]
        if s["folder_replacements"]:
            lines.append(f"  tag folders with replaced characters: {s['folder_replacements']}")
        if self.executed:
            lines.append(f"  operations: {self.counts}")
            for p in self.problems:
                lines.append(f"  {p['status']}: {p.get('relative_path', p['op_id'])}: {p['detail']}")
        lines.append(f"  journal: {self.directory}")
        return "\n".join(lines)


class _Outcome(Exception):
    """A per-operation result other than done (conflict or failed)."""

    def __init__(self, status: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _conflict(detail: str) -> _Outcome:
    return _Outcome("conflict", detail)


def _holds(path: Path, sha: str) -> bool:
    """`path` is a regular file (not a link) whose bytes hash to `sha`."""
    return not fsops.is_link(path) and fsops.is_regular(path) and fsops.hash_file(path)[0] == sha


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
        ref, size = fsops.hash_file(src)
        if op.content_id is not None and ref != op.content_id:
            raise _conflict("source_changed")
        donor = src
    else:
        # resume after the source was moved: the missing destinations are copied from a verified one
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
        if not fsops.remove_verified(src, attempt.tomb, ref):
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
        return None, None, "source_absent"
    if not fsops.is_regular(op.source):
        raise _conflict("source_is_not_a_file")
    sha, size = fsops.hash_file(op.source)
    if sha != op.content_id or not fsops.remove_verified(op.source, attempt.tomb, op.content_id):
        raise _conflict("source_changed")
    return sha, size, "deleted"


def _do_op(op: Op, attempt: Attempt, settings: ApplySettings) -> dict[str, Any]:
    """One operation with at most `runtime.retry_limit` retries of an operating-system error. Between tries and at the
    end, only this attempt's own temporary files are removed and a tomb is put back."""

    def rec(status: str, detail: str, sha: str | None = None, size: int | None = None) -> dict[str, Any]:
        return record(
            op.op_id,
            attempt.token,
            op.kind,
            status,
            detail,
            source=op.source,
            destinations=op.destinations,
            sha256=sha,
            size=size,
        )

    roots = _roots(settings)
    last = ""
    try:
        for _ in range(settings.retry_limit + 1):
            try:
                if op.kind == "delete":
                    sha, size, detail = _delete(op, settings, attempt)
                else:
                    root = settings.quarantine_root if op.kind == "quarantine" else settings.output_root
                    sha, size, detail = _place(
                        op, settings, attempt, dest_root=root, remove_source=op.kind != "copy"
                    )
                return rec("done", detail, sha, size)
            except _Outcome as out:
                return rec(out.status, out.detail)
            except fsops.UnsafePath as exc:
                return rec("conflict", f"unsafe_path: {exc}")
            except OSError as exc:
                last = f"{type(exc).__name__}: {exc}"
                clean_parts(attempt, roots)
        return rec("failed", last)
    finally:
        clean_parts(attempt, roots)
        if attempt.tomb is not None and op.source is not None:
            restore_tomb(attempt.tomb, op.source, roots)  # a tomb that stays is in the intent journal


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
    for sid in current.manifests:
        root = settings.source(sid).root
        if not fsops.lexists(root) or not root.is_dir():
            raise ApplyRefused(f"the input root of source {sid!r} ({root}) is not a directory")
    plan = build_plan(settings, current)
    directory = plan_dir(settings.journal, plan.plan_id)
    result = ApplyResult(plan=plan, executed=execute, directory=directory)
    with journal_lock(settings.journal):
        make_dirs(settings.journal, directory)
        write_table(directory / PLAN_FILE, plan.table())
        write_json(
            directory / "plan_report.json", {"layout": REPORT_LAYOUT, "dry_run": True, **plan.summary()}
        )
        if not execute:
            return result
        make_dirs(settings.journal, directory / INTENTS, directory / SEGMENTS)
        result.problems.extend(reconcile(directory, INTENTS, SEGMENTS, _roots(settings)))
        done = {r["op_id"] for r in read_records(directory / SEGMENTS) if r["status"] == "done"}
        pending = [op for op in plan.ops if op.kind != "skip" and op.op_id not in done]
        chunks = [pending[i : i + settings.chunk_ops] for i in range(0, len(pending), settings.chunk_ops)]
        records: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="apply") as pool:
            for chunk_records in pool.map(lambda c: _run_chunk(c, settings, directory), chunks):
                records.extend(chunk_records)
        by_id = {op.op_id: op for op in plan.ops}
        counts = {"done_earlier": len(done & set(by_id)), "done": 0, "conflict": 0, "failed": 0}
        for r in records:
            counts[r["status"]] += 1
            if r["status"] != "done":
                result.problems.append(
                    {
                        "op_id": r["op_id"],
                        "relative_path": by_id[r["op_id"]].relative_path,
                        "source_id": by_id[r["op_id"]].source_id,
                        "status": r["status"],
                        "detail": r["detail"],
                    }
                )
        result.counts = counts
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
