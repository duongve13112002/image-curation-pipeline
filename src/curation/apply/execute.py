"""Plan, and with `execute=True` perform, the file operations of the current manifests (T-013b).

Dry run (the default) writes only `plan.parquet` and `plan_report.json` into the journal; no input, output or quarantine
file is created, changed or removed. Execute takes the journal lock, skips every operation a whole segment records as
`done`, and runs the rest in chunks of `apply.chunk_ops` on a pool of `apply.workers` threads (file copying waits on
I/O and releases the GIL). Each operation is idempotent:

- an existing destination with the expected bytes counts as done; any other existing destination is a `conflict`,
  reported and left alone (never overwritten);
- copies go to a `.part` file in the destination directory, are hashed while written and compared with the row's
  `content_id` (a mismatch is `source_changed`), then published with a no-clobber link or rename (`fsops.publish`);
- a source is removed (move, quarantine) only after every destination of its row is verified, and a delete only after
  the source's bytes match `content_id`; a row without `content_id` is never deleted (Q5).
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation import fspath
from curation.storage import Storage

from . import fsops
from .currency import S8Check, check_current
from .errors import ApplyRefused
from .journal import (
    PLAN_FILE,
    SEGMENTS,
    plan_dir,
    read_records,
    record,
    write_json,
    write_segment,
    write_table,
)
from .lock import journal_lock
from .plan import Op, Plan, build_plan
from .settings import ApplySettings

REPORT_LAYOUT = "apply_report.v1"  # artifact-bound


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
                lines.append(f"  {p['status']}: {p['relative_path']}: {p['detail']}")
        lines.append(f"  journal: {self.directory}")
        return "\n".join(lines)


class _Outcome(Exception):
    """A per-operation result other than done (conflict or failed)."""

    def __init__(self, status: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _conflict(detail: str) -> _Outcome:
    return _Outcome("conflict", detail)


def _matches(path: Path, expect: str | None, reference: Path | None) -> tuple[bool, str | None, int | None]:
    """Does the existing file `path` hold the expected bytes? Compared with `expect` (a content id) or, without one,
    with the bytes of `reference`; without either it is accepted unverified (a row without content id whose source
    the apply already moved)."""
    if fsops.is_link(path) or not fsops.is_regular(path):
        return False, None, None
    sha, size = fsops.hash_file(path)
    if expect is not None:
        return sha == expect, sha, size
    if reference is not None and fsops.lexists(reference):
        return fsops.hash_file(reference)[0] == sha, sha, size
    return True, sha, size


def _check_source(op: Op, root: Path) -> bool:
    """True when the source exists; refuses a link, a non-file or a path that resolves outside its root."""
    assert op.source is not None
    if not fsops.lexists(op.source):
        return False
    if fsops.is_link(op.source) or not fsops.is_regular(op.source):
        raise _conflict("source_is_link_or_not_a_file")
    if not fspath.is_under(fspath.resolve(op.source), fspath.resolve(root)):
        raise _conflict("source_outside_input_root")
    return True


def _place(op: Op, settings: ApplySettings, *, dest_root: Path, remove_source: bool) -> tuple[str, int, str]:
    """Copy (and for move and quarantine, then remove) the source of `op` into every destination."""
    assert op.source is not None
    src = op.source
    present = _check_source(op, settings.source(op.source_id).root)
    expect = op.content_id
    sha: str | None = None
    size: int | None = None
    notes: list[str] = []
    before = fsops.size_of(src) if present else None
    donor = src
    if not present:
        # resume after the source was moved: copy the missing destinations from a verified one
        for d in op.destinations:
            if fsops.lexists(d):
                ok, got, n = _matches(d, expect, None)
                if ok:
                    donor, sha, size = d, got, n
                    break
        else:
            raise _Outcome("failed", "source_missing")
    for i, dst in enumerate(op.destinations):
        fsops.ensure_dir(dst.parent, dest_root)
        part = dst.parent / f".{op.op_id}.{i}.part"
        fsops.remove_if_exists(part)  # our own name: a killed earlier attempt of this very operation
        if fsops.lexists(dst):
            ok, got, n = _matches(dst, expect or sha, src if present else None)
            if not ok:
                raise _conflict(f"destination_differs: {dst}")
            sha, size = sha or got, size if size is not None else n
            notes.append("existing_identical")
            continue
        if present and remove_source and len(op.destinations) == 1:
            linked = fsops.hard_link(src, dst)
            if linked == "linked":
                got, n = fsops.hash_file(dst)
                if expect is not None and got != expect:
                    fsops.remove(dst)  # our own link to the changed source; the source stays
                    raise _conflict("source_changed")
                sha, size = got, n
                notes.append("linked")
                continue
            if linked == "exists":
                ok, got, n = _matches(dst, expect, src)
                if not ok:
                    raise _conflict(f"destination_differs: {dst}")
                sha, size = got, n
                continue
        got, n = fsops.copy_to_part(donor, part)
        want = expect or sha
        if want is not None and got != want:
            fsops.remove(part)
            raise _conflict("source_changed")
        if expect is None and before is not None and n != before:
            fsops.remove(part)
            raise _conflict("source_changed: size differs")
        if fsops.size_of(part) != n:
            fsops.remove(part)
            raise _Outcome("failed", "size_after_copy_differs")
        if not fsops.publish(part, dst):
            fsops.remove(part)
            ok, _, _ = _matches(dst, got, None)
            if not ok:
                raise _conflict(f"destination_differs: {dst}")
        if fsops.size_of(dst) != n:
            raise _Outcome("failed", f"size_after_publish_differs: {dst}")
        sha, size = got, n
        notes.append("copied")
    assert sha is not None and size is not None
    if remove_source and present:
        if fsops.size_of(src) != before:
            raise _conflict("source_changed_during_move")
        fsops.remove(src)
        notes.append("source_removed")
    if expect is None:
        notes.append("unverified")
    return sha, size, ",".join(dict.fromkeys(notes))


def _delete(op: Op, settings: ApplySettings) -> tuple[str | None, int | None, str]:
    if op.content_id is None:  # never reached through the plan (Q5); a guard if the plan were bypassed
        raise _conflict("no_content_id_never_deleted")
    if not _check_source(op, settings.source(op.source_id).root):
        return None, None, "source_absent"
    sha, size = fsops.hash_file(op.source)  # type: ignore[arg-type]
    if sha != op.content_id:
        raise _conflict("source_changed")
    fsops.remove(op.source)  # type: ignore[arg-type]
    return sha, size, "deleted"


def _do_op(op: Op, settings: ApplySettings) -> dict[str, Any]:
    """One operation with at most `runtime.retry_limit` retries of an operating-system error."""
    last = ""
    for _ in range(settings.retry_limit + 1):
        try:
            if op.kind == "delete":
                sha, size, detail = _delete(op, settings)
            else:
                root = settings.quarantine_root if op.kind == "quarantine" else settings.output_root
                sha, size, detail = _place(op, settings, dest_root=root, remove_source=op.kind != "copy")
            return record(
                op.op_id,
                op.kind,
                "done",
                detail,
                source=op.source,
                destinations=op.destinations,
                sha256=sha,
                size=size,
            )
        except _Outcome as out:
            return record(
                op.op_id, op.kind, out.status, out.detail, source=op.source, destinations=op.destinations
            )
        except OSError as exc:
            last = f"{type(exc).__name__}: {exc}"
    return record(op.op_id, op.kind, "failed", last, source=op.source, destinations=op.destinations)


def _run_chunk(ops: Sequence[Op], settings: ApplySettings, segments: Path) -> list[dict[str, Any]]:
    out = [_do_op(op, settings) for op in ops]
    write_segment(segments, out)
    return out


def run_apply(
    store: Storage,
    settings: ApplySettings,
    *,
    execute: bool = False,
    source_ids: Sequence[str] | None = None,
    manifest_bytes: bytes | None = None,
    s8: S8Check | None = None,
) -> ApplyResult:
    """Check the manifests (a to d), plan, write the plan and its report; with `execute`, perform the plan."""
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
        write_table(directory / PLAN_FILE, plan.table())
        write_json(
            directory / "plan_report.json", {"layout": REPORT_LAYOUT, "dry_run": True, **plan.summary()}
        )
        if not execute:
            return result
        segments = directory / SEGMENTS
        done = {r["op_id"] for r in read_records(segments) if r["status"] == "done"}
        pending = [op for op in plan.ops if op.kind != "skip" and op.op_id not in done]
        chunks = [pending[i : i + settings.chunk_ops] for i in range(0, len(pending), settings.chunk_ops)]
        records: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="apply") as pool:
            for chunk_records in pool.map(lambda c: _run_chunk(c, settings, segments), chunks):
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
