"""Attempts, clean-up and crash reconciliation shared by apply and undo (T-013b F2, F7; round 2 S1).

Every attempt of an operation gets a random token; the temporary (`.part`) and tomb names it may create carry that
token and are written into an intent segment before the chunk acts. A temporary file is therefore removed only when an
intent or outcome of this journal names it (ownership proof); a tomb (a source renamed away just before its verified
removal) is put back at its source path, never deleted. Nothing found by name alone is ever removed.

Nothing here raises: a clean-up that fails (a READONLY or locked file, an unsafe path) becomes a `Leftover`. The caller
records the leftovers in the operation's outcome (`leftovers`), and every later run retries them (`sweep`) and reports
what still stays, with its path, so a tomb of the user's file is never left hidden and unreported."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation import fspath

from . import fsops
from .journal import intent, new_token, read_records, record, unfinished, write_segment

_TOKEN = 32  # safety-bound: 128 random bits for attempt-owned names
PART_SUFFIX = ".part"  # protocol-bound: temporary copy names
TOMB_SUFFIX = ".tomb"  # protocol-bound: a source renamed away just before its verified removal
CAPTURE_SUFFIX = ".capture"  # protocol-bound: private directory for an interrupted source capture


@dataclass(frozen=True, slots=True)
class Attempt:
    token: str
    parts: tuple[Path, ...]  # one temporary name per destination
    tomb: Path | None  # where the source is renamed just before its verified removal
    capture: Path | None  # private entry, journalled before the attempt acts

    def temps(self) -> list[Path]:
        return [
            *self.parts,
            *([self.capture] if self.capture is not None else []),
            *([self.tomb] if self.tomb is not None else []),
        ]


@dataclass(frozen=True, slots=True)
class Leftover:
    path: Path
    detail: str  # `part_kept: ...` or `tomb_kept: ...`, naming the path

    @property
    def is_tomb(self) -> bool:
        return self.detail.startswith(("tomb_kept:", "capture_kept:"))


def new_attempt(
    op_id: str, destinations: Sequence[Path], source: Path | None, *, removes_source: bool
) -> Attempt:
    token = new_token()[:_TOKEN]
    parts = tuple(d.parent / f".{op_id}.{i}.{token}{PART_SUFFIX}" for i, d in enumerate(destinations))
    tomb = source.parent / f".{op_id}.{token}{TOMB_SUFFIX}" if removes_source and source is not None else None
    capture = (
        source.parent / f".{op_id}.{token}{CAPTURE_SUFFIX}" / "entry"
        if tomb is not None and source is not None
        else None
    )
    return Attempt(token, parts, tomb, capture)


def intent_of(op_id: str, kind: str, source: Path | None, attempt: Attempt) -> dict[str, Any]:
    return intent(op_id, attempt.token, kind, source=source, temps=attempt.temps())


def _root_of(path: Path, roots: Sequence[Path]) -> Path | None:
    return next((r for r in roots if fspath.is_under(path, r)), None)


def remove_part(part: Path, roots: Sequence[Path]) -> Leftover | None:
    """Remove one temporary file of ours if it exists; never raises."""
    try:
        if not fsops.lexists(part):
            return None
        root = _root_of(part, roots)
        if root is None:
            return Leftover(part, f"part_kept: {part} is under no configured root")
        fsops.check_under(part, root)
        fsops.remove(part)
        return None
    except (OSError, fsops.UnsafePath) as exc:
        return Leftover(part, f"part_kept: {part}: {type(exc).__name__}: {exc}")


def restore_tomb(tomb: Path, source: Path, roots: Sequence[Path]) -> Leftover | None:
    """Put a tomb back at `source` without clobbering; never raises. None when nothing was left or it was put back."""
    try:
        if not fsops.lexists(tomb):
            return None
        root = _root_of(tomb, roots)
        if root is None:
            return Leftover(
                tomb, f"tomb_kept: {tomb} is under no configured root; its file belongs at {source}"
            )
        fsops.check_under(tomb, root)
        fsops.check_under(source, root)
        if fsops.same_file(tomb, source):
            fsops.remove(tomb)
            return None
        if fsops.publish(tomb, source):
            return None
        return Leftover(tomb, f"tomb_kept: {source} exists again; the earlier file is kept as {tomb}")
    except (OSError, fsops.UnsafePath) as exc:
        return Leftover(
            tomb, f"tomb_kept: {tomb} could not be put back at {source}: {type(exc).__name__}: {exc}"
        )


def restore_capture(capture: Path, source: Path, roots: Sequence[Path]) -> Leftover | None:
    """Restore an interrupted private capture, preserving it if the source name is occupied."""
    try:
        root = _root_of(capture, roots)
        if root is None:
            return Leftover(capture, f"capture_kept: {capture} is under no configured root")
        fsops.check_under(capture, root)
        fsops.check_under(source, root)
        if fsops.lexists(capture):
            if fsops.same_file(capture, source):
                fsops.remove(capture)
            elif not fsops.publish(capture, source):
                return Leftover(capture, f"capture_kept: {source} is occupied; file kept as {capture}")
        if fsops.lexists(capture.parent):
            os.rmdir(fsops.native(capture.parent))
        return None
    except (OSError, fsops.UnsafePath) as exc:
        return Leftover(capture, f"capture_kept: {capture}: {type(exc).__name__}: {exc}")


def settle(attempt: Attempt, source: Path | None, roots: Sequence[Path]) -> list[Leftover]:
    """Remove this attempt's temporary files and put its tomb back; returns what stays. Never raises."""
    out = [left for part in attempt.parts if (left := remove_part(part, roots)) is not None]
    if attempt.capture is not None and source is not None:
        left = restore_capture(attempt.capture, source, roots)
        if left is not None:
            out.append(left)
    if attempt.tomb is not None and source is not None:
        left = restore_tomb(attempt.tomb, source, roots)
        if left is not None:
            out.append(left)
    return out


def _classify(path: Path, op_id: str, token: str) -> str | None:
    """Match only names generated for the journalled attempt, never a user directory suffix."""
    prefix = f".{op_id}."
    if path.name == "entry" and path.parent.name == f"{prefix}{token}{CAPTURE_SUFFIX}":
        return "capture"
    if path.name == f"{prefix}{token}{TOMB_SUFFIX}":
        return "tomb"
    suffix = f".{token}{PART_SUFFIX}"
    if path.name.startswith(prefix) and path.name.endswith(suffix):
        index = path.name[len(prefix) : -len(suffix)]
        if index.isascii() and index.isdecimal() and (index == "0" or not index.startswith("0")):
            return "part"
    return None


def _settle_names(
    temps: Iterable[str], source: Path | None, roots: Sequence[Path], op_id: str, token: str
) -> list[Leftover]:
    out: list[Leftover] = []
    for temp in (Path(t) for t in temps):
        kind = _classify(temp, op_id, token)
        if kind == "part":
            left = remove_part(temp, roots)
        elif kind == "capture":
            left = (
                restore_capture(temp, source, roots)
                if source is not None
                else Leftover(temp, f"capture_kept: {temp} has no source")
            )
        elif kind == "tomb":
            left = (
                restore_tomb(temp, source, roots)
                if source is not None
                else Leftover(temp, f"tomb_kept: {temp} has no recorded source path")
            )
        else:
            left = Leftover(temp, f"part_kept: {temp} is not a temporary or tomb name of this script")
        if left is not None:
            out.append(left)
    return out


def problem(op_id: str, left: Leftover) -> dict[str, Any]:
    return {
        "op_id": op_id,
        "status": "conflict" if left.is_tomb else "failed",
        "detail": left.detail,
        "path": str(left.path),
    }


def reconcile(directory: Path, intents: str, outcomes: str, roots: Sequence[Path]) -> list[dict[str, Any]]:
    """Close every interrupted attempt of `directory`: remove its temporary files, put its tomb back, and write one
    `failed` outcome per attempt listing what stays (`leftovers`, retried by `sweep` on every later run). Returns the
    problems."""
    problems: list[dict[str, Any]] = []
    closing: list[dict[str, Any]] = []
    for it in unfinished(directory, intents, outcomes):
        source = None if it["source"] is None else Path(it["source"])
        left = _settle_names(it["temps"], source, roots, it["op_id"], it["token"])
        problems.extend(problem(it["op_id"], x) for x in left)
        detail = "; ".join(x.detail for x in left) or "interrupted_attempt_reconciled"
        closing.append(
            record(
                it["op_id"],
                it["token"],
                it["kind"],
                "failed",
                detail,
                source=source,
                destinations=[],
                leftovers=[x.path for x in left],
            )
        )
    write_segment(directory / outcomes, closing)
    return problems


def sweep(directory: Path, outcomes: str, roots: Sequence[Path]) -> list[dict[str, Any]]:
    """Retry every leftover an outcome of `directory` records: remove temporary files, put tombs back (once the source
    path is free). Returns one problem per leftover that still stays, so a kept tomb is reported on every run."""
    problems: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rec in read_records(directory / outcomes):
        names = [p for p in rec.get("leftovers") or [] if p not in seen]
        seen.update(names)
        source = None if rec["source"] is None else Path(rec["source"])
        problems.extend(
            problem(rec["op_id"], x) for x in _settle_names(names, source, roots, rec["op_id"], rec["token"])
        )
    return problems
