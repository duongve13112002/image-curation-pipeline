"""The apply plan (T-013b): every file operation, decided from the current manifests and the profile before anything is
touched, and identical on Linux and Windows for the same inputs.

- A kept row goes to `<output_root>/<tag folder>/<file name>` for each tag, or to `<output_root>/<untagged_folder>/`
  when it has none (decision 66). Tag folder names are the tags made safe (`naming.safe_name`); every replacement is
  reported; two tags that map to one folder name (casefold), or a tag folder equal to the untagged folder, refuse the
  plan (never merged).
- Two kept files that land on one name in one folder (casefold) all get the suffix `~<8 hex of sha256(source id NUL
  relative path)>` before the extension (Q2); the suffix depends on the row only, so a resumed plan is the same plan.
- A removed row goes to `<quarantine_root>/<apply_run_id>/<source_id>/<relative_path>` (two such paths that differ only
  in case, possible on a case-sensitive input, get the same row suffix on the file name), or is deleted when
  `apply.remove_mode` is `delete` and the row has a `content_id` (a row without one is quarantined: Q5, R-001).
- A row naming a configured concept file, or with a relative path that is not a plain relative path, is skipped and
  reported; it is never touched.
"""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.profile.config import canonical_bytes

from .currency import CurrentExport
from .errors import ApplyRefused
from .naming import collision_key, safe_name, too_long, with_suffix
from .settings import ApplySettings

# artifact-bound: bumped when the layout of the plan, the journal or the destination rule changes (in the plan id)
CODE_VERSION = "apply.v4"  # v4: portable quarantine names
KINDS = ("copy", "move", "quarantine", "delete", "skip")  # protocol-bound: the operations of one row
_SUFFIX_HEX = 8  # protocol-bound: Q2, the collision suffix length

PLAN_SCHEMA = pa.schema(
    [
        pa.field("op_id", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("destinations", pa.list_(pa.string()), nullable=False),
        pa.field("tags", pa.list_(pa.string()), nullable=False),
        pa.field("content_id", pa.string()),
        pa.field("note", pa.string(), nullable=False),
    ]
)


@dataclass(frozen=True, slots=True)
class Op:
    op_id: str
    source_id: str
    relative_path: str
    kind: str
    source: Path | None
    destinations: tuple[Path, ...]
    tags: tuple[str, ...]
    content_id: str | None
    note: str = ""


@dataclass(slots=True)
class Plan:
    plan_id: str
    apply_run_id: str
    ops: list[Op]
    folder_replacements: dict[str, str]  # tag -> folder name, only where a character was replaced
    file_name_replacements: int
    suffixed: int
    current: CurrentExport
    settings: ApplySettings
    notes: dict[str, int] = field(default_factory=dict)

    def table(self) -> pa.Table:
        return pa.Table.from_pylist(
            [
                {
                    "op_id": o.op_id,
                    "source_id": o.source_id,
                    "relative_path": o.relative_path,
                    "kind": o.kind,
                    "source": None if o.source is None else str(o.source),
                    "destinations": [str(d) for d in o.destinations],
                    "tags": list(o.tags),
                    "content_id": o.content_id,
                    "note": o.note,
                }
                for o in self.ops
            ],
            schema=PLAN_SCHEMA,
        )

    def summary(self) -> dict[str, Any]:
        kinds = {k: 0 for k in KINDS}
        folders: dict[str, int] = defaultdict(int)
        unverified = 0
        for o in self.ops:
            kinds[o.kind] += 1
            if o.kind in ("copy", "move"):
                for d in o.destinations:
                    folders[d.parent.name] += 1
            if o.kind != "skip" and o.content_id is None:
                unverified += 1
        return {
            "plan_id": self.plan_id,
            "apply_run_id": self.apply_run_id,
            "mode": self.settings.mode,
            "remove_mode": self.settings.remove_mode,
            "output_root": str(self.settings.output_root),
            "quarantine_root": str(self.settings.quarantine_root),
            "latest_run_id": self.current.latest.get("run_id"),
            "latest_attempt_id": self.current.latest.get("attempt_id"),
            "sources": list(self.current.manifests),
            "manifest_sha256": dict(self.current.manifest_sha256),
            "checks": dict(self.current.checks),
            "manifest_config_hashes": dict(self.current.config_hashes),
            "manifest_run_ids": dict(self.current.run_ids),
            "rows_per_kind": kinds,
            "files_per_folder": dict(sorted(folders.items())),
            "folder_replacements": dict(sorted(self.folder_replacements.items())),
            "file_name_replacements": self.file_name_replacements,
            "collision_suffixed_destinations": self.suffixed,
            "rows_per_note": dict(sorted(self.notes.items())),
            "unverified_rows": unverified,  # no content_id: size verification only (Q5)
        }


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def _segments(relative_path: str) -> list[str] | None:
    """The components of a manifest relative path, or None when it is not a plain relative path."""
    if not relative_path or relative_path.startswith("/"):
        return None
    parts = relative_path.split("/")
    for p in parts:
        if p in ("", ".", ".."):
            return None
        if os.name == "nt" and ("\\" in p or ":" in p):
            return None  # one name on POSIX, a separator or a drive on Windows
    return parts


def _folder_names(settings: ApplySettings, current: CurrentExport) -> tuple[dict[str, str], dict[str, str]]:
    tags: list[str] = []
    for table in current.manifests.values():
        for remove, row_tags in zip(table["remove"].to_pylist(), table["tags"].to_pylist(), strict=True):
            if not remove:
                tags.extend(row_tags)
    folder: dict[str, str] = {}
    problems: list[str] = []
    for tag in dict.fromkeys(tags):
        mapped = safe_name(tag, settings.replacement)
        if mapped.problem is not None:
            problems.append(f"tag {tag!r}: {mapped.problem}")
        folder[tag] = mapped.name
    if problems:
        raise ApplyRefused("no safe folder name for: " + "; ".join(problems))
    by_key: dict[str, list[str]] = defaultdict(list)
    for tag, name in folder.items():
        by_key[collision_key(name)].append(tag)
    clashes = [tags_ for tags_ in by_key.values() if len(tags_) > 1]
    if clashes:
        raise ApplyRefused(
            "tags that map to one folder name (case-insensitive) are refused, never merged: "
            + "; ".join(" and ".join(repr(t) for t in c) for c in clashes)
        )
    untagged = collision_key(settings.untagged_folder)
    if untagged in by_key:
        raise ApplyRefused(
            f"tag {by_key[untagged][0]!r} maps to the untagged folder {settings.untagged_folder!r}; rename one"
        )
    replaced = {t: n for t, n in folder.items() if n != t}
    return folder, replaced


def build_plan(settings: ApplySettings, current: CurrentExport) -> Plan:
    folder, replaced = _folder_names(settings, current)
    plan_id = (
        "sha256:"
        + hashlib.sha256(
            canonical_bytes(
                {
                    "code": CODE_VERSION,
                    "attempt_id": current.latest.get("attempt_id"),
                    "manifests": current.manifest_sha256,
                    "settings": settings.plan_key(),
                }
            )
        ).hexdigest()
    )
    apply_run_id = "apply-" + plan_id[len("sha256:") :][:16]
    notes: dict[str, int] = defaultdict(int)
    # a destination is (root, components below it); ops are filled after the collision pass, which compares the
    # casefolded components so a case-insensitive disk never merges two files (quarantine paths included: two
    # relative paths that differ only in case exist on a case-sensitive input)
    rows: list[dict[str, Any]] = []
    entries: dict[tuple[str, tuple[str, ...]], list[tuple[int, int]]] = defaultdict(list)
    renamed = 0
    for sid, table in current.manifests.items():
        src_cfg = settings.source(sid)
        cols = (table[c].to_pylist() for c in ("relative_path", "remove", "tags", "content_id"))
        for rel, remove, tags, content in zip(*cols, strict=True):
            op_id = _digest(sid, rel)[:24]
            row: dict[str, Any] = {
                "op_id": op_id,
                "sid": sid,
                "rel": rel,
                "tags": tuple(tags),
                "content": content,
                "note": "",
                "source": None,
                "kind": "skip",
                "dests": [],
            }
            rows.append(row)
            parts = _segments(rel)
            if parts is None:
                row["note"] = "bad_relative_path"
                continue
            if parts[-1] in src_cfg.concept_names or rel in src_cfg.concept_paths:
                row["note"] = "concept_file"
                continue
            row["source"] = src_cfg.root.joinpath(*parts)
            if remove:
                if settings.remove_mode == "delete" and content is not None:
                    row["kind"] = "delete"
                else:
                    row["kind"] = "quarantine"
                    if settings.remove_mode == "delete":
                        row["note"] = "unverified_quarantined_not_deleted"
                    mapped = [safe_name(p, settings.replacement) for p in (sid, *parts)]
                    if any(p.problem is not None for p in mapped):
                        row["kind"], row["note"] = "skip", "quarantine_name_unsafe"
                        continue
                    renamed += sum(p.replaced for p in mapped)
                    row["dests"] = [(settings.quarantine_root, [apply_run_id, *(p.name for p in mapped)])]
            else:
                fname = safe_name(parts[-1], settings.replacement)
                if fname.problem is not None:
                    row["note"] = "file_name_unsafe"
                    continue
                renamed += int(fname.replaced)
                row["kind"] = settings.mode
                names = [folder[t] for t in tags] or [settings.untagged_folder]
                row["dests"] = [(settings.output_root, [f, fname.name]) for f in names]
            for j, (base, comps) in enumerate(row["dests"]):
                key = (str(base), tuple(collision_key(c) for c in comps))
                entries[key].append((len(rows) - 1, j))
    suffixed = 0
    for members in entries.values():
        if len({i for i, _ in members}) < 2:
            continue
        for i, j in members:
            row = rows[i]
            if row["kind"] == "skip":
                continue  # skipped through another of its destinations
            comps = row["dests"][j][1]
            new = with_suffix(comps[-1], _digest(row["sid"], row["rel"])[:_SUFFIX_HEX])
            if too_long(new):
                row["kind"], row["note"], row["dests"] = "skip", "file_name_too_long_after_suffix", []
                continue
            comps[-1] = new
            suffixed += 1
    seen: dict[tuple[str, ...], str] = {}
    ops: list[Op] = []
    for row in rows:
        dests: list[Path] = []
        for base, comps in row["dests"]:
            path = base.joinpath(*comps)
            where = tuple(collision_key(p) for p in path.parts)
            if where in seen and seen[where] != row["op_id"]:
                raise ApplyRefused(
                    f"two rows still share the destination {path} after the collision suffix "
                    f"({seen[where]} and {row['op_id']}); rename one of the source files"
                )
            seen[where] = row["op_id"]
            dests.append(path)
        if row["note"]:
            notes[row["note"]] += 1
        ops.append(
            Op(
                op_id=row["op_id"],
                source_id=row["sid"],
                relative_path=row["rel"],
                kind=row["kind"],
                source=row["source"],
                destinations=tuple(dests),
                tags=row["tags"],
                content_id=row["content"],
                note=row["note"],
            )
        )
    return Plan(
        plan_id=plan_id,
        apply_run_id=apply_run_id,
        ops=ops,
        folder_replacements=replaced,
        file_name_replacements=renamed,
        suffixed=suffixed,
        current=current,
        settings=settings,
        notes=dict(notes),
    )
