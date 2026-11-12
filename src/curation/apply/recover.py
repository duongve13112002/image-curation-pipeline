"""Attempts and crash reconciliation shared by apply and undo (T-013b F2, F7).

Every attempt of an operation gets a random token; the temporary (`.part`) and tomb names it may create carry that
token and are written into an intent segment before the chunk acts. A temporary file is therefore removed only when an
intent of this journal names it (ownership proof); a tomb (a source renamed away just before its verified removal) is
put back at its source path, never deleted. Nothing found by name alone is ever removed."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation import fspath

from . import fsops
from .journal import intent, new_token, record, unfinished, write_segment

_TOKEN = 16  # protocol-bound: hex digits of the token in a file name (64 random bits)


@dataclass(frozen=True, slots=True)
class Attempt:
    token: str
    parts: tuple[Path, ...]  # one temporary name per destination
    tomb: Path | None  # where the source is renamed just before its verified removal

    def temps(self) -> list[Path]:
        return [*self.parts, *([self.tomb] if self.tomb is not None else [])]


def new_attempt(
    op_id: str, destinations: Sequence[Path], source: Path | None, *, removes_source: bool
) -> Attempt:
    token = new_token()[:_TOKEN]
    parts = tuple(d.parent / f".{op_id}.{i}.{token}.part" for i, d in enumerate(destinations))
    tomb = source.parent / f".{op_id}.{token}.tomb" if removes_source and source is not None else None
    return Attempt(token, parts, tomb)


def intent_of(op_id: str, kind: str, source: Path | None, attempt: Attempt) -> dict[str, Any]:
    return intent(op_id, attempt.token, kind, source=source, temps=attempt.temps())


def _root_of(path: Path, roots: Sequence[Path]) -> Path | None:
    return next((r for r in roots if fspath.is_under(path, r)), None)


def clean_parts(attempt: Attempt, roots: Sequence[Path]) -> None:
    """Remove the temporary files of this attempt that exist (each is proven ours by its token)."""
    for part in attempt.parts:
        root = _root_of(part, roots)
        if root is not None and fsops.lexists(part):
            fsops.check_under(part, root)
            fsops.remove(part)


def restore_tomb(tomb: Path, source: Path, roots: Sequence[Path]) -> str | None:
    """Put a leftover tomb back at `source` (no clobber). None when nothing was left or it was put back; otherwise
    why the tomb stays."""
    root = _root_of(tomb, roots)
    if root is None or not fsops.lexists(tomb):
        return None
    fsops.check_under(tomb, root)
    fsops.check_under(source, root)
    if fsops.publish(tomb, source):
        return None
    return f"tomb_kept: {source} exists again, the earlier file is kept as {tomb}"


def reconcile(directory: Path, intents: str, outcomes: str, roots: Sequence[Path]) -> list[dict[str, Any]]:
    """Account for every interrupted attempt of `directory`: remove its temporary files, put its tomb back, and write
    one `failed` outcome per attempt so the intent is closed. An attempt whose clean-up fails stays open. Returns the
    problems (tombs that had to stay, clean-ups that failed)."""
    problems: list[dict[str, Any]] = []
    closing: list[dict[str, Any]] = []
    for it in unfinished(directory, intents, outcomes):
        source = None if it["source"] is None else Path(it["source"])
        detail = "interrupted_attempt_reconciled"
        broken = False
        for temp in (Path(t) for t in it["temps"]):
            try:
                if temp.name.endswith(".part"):
                    root = _root_of(temp, roots)
                    if root is not None and fsops.lexists(temp):
                        fsops.check_under(temp, root)
                        fsops.remove(temp)
                elif source is not None:
                    kept = restore_tomb(temp, source, roots)
                    if kept is not None:
                        detail = kept
                        problems.append({"op_id": it["op_id"], "status": "conflict", "detail": kept})
            except (OSError, fsops.UnsafePath) as exc:
                broken = True
                problems.append(
                    {
                        "op_id": it["op_id"],
                        "status": "failed",
                        "detail": f"reconcile_failed: {type(exc).__name__}: {exc}",
                    }
                )
        if broken:
            continue  # the intent stays open: undo keeps refusing and the next run tries again
        closing.append(
            record(it["op_id"], it["token"], it["kind"], "failed", detail, source=source, destinations=[])
        )
    write_segment(directory / outcomes, closing)
    return problems
