"""Validated settings of the apply script (docs/execution.md, "Apply script"). Every value comes from the profile: the
`apply` block, `export.untagged_folder` and the export block (its S9 stage hash), the input sources and their concept
file names, and `runtime.retry_limit`. A missing, mistyped, unknown or sentinel value is refused with its dotted key
(AGENTS.md section 5); the profile loader already validated types and containment, this class re-checks what the apply
script relies on and adds the cross checks (roots never nested, a replacement that keeps names safe)."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation import fspath
from curation.export import ExportSettings
from curation.export.errors import ExportConfigError
from curation.profile import paths as P
from curation.profile.sentinels import Sentinel

from .errors import ApplyConfigError, ApplyRefused
from .naming import is_safe_replacement, safe_name

MODES = ("copy", "move")  # protocol-bound: the two documented operations on kept rows
REMOVE_MODES = ("quarantine", "delete")  # protocol-bound: decision 67
# protocol-bound: Arrow batch sizes are signed 64-bit (`Table.to_batches`, `ParquetFile.iter_batches` raise
# OverflowError above this, pyarrow 26.0.1), and `apply.chunk_ops` is the planner's and executor's batch size
MAX_CHUNK_OPS = 2**63 - 1
_KEYS = frozenset(
    {
        "mode",
        "output_root",
        "remove_mode",
        "quarantine_root",
        "workers",
        "journal",
        "unsafe_char_replacement",
        "chunk_ops",
        "teardown_timeout_s",
        "spool_unlink_timeout_s",
    }
)


@dataclass(frozen=True, slots=True)
class SourceRoot:
    id: str
    root: Path  # resolved (links included)
    mode: str  # `folder` or `free_style`
    concept_names: frozenset[str]  # file names (folder mode) that are concept files and are never touched
    concept_paths: frozenset[str]  # relative paths of an explicit concept CSV


@dataclass(frozen=True, slots=True)
class ApplySettings:
    mode: str
    output_root: Path
    remove_mode: str
    quarantine_root: Path
    workers: int  # resolved: `auto` is the detected CPU count
    journal: Path
    replacement: str
    chunk_ops: int
    teardown_timeout_s: float  # after a stop, running chunks get this long before the process ends (drive.py)
    spool_unlink_timeout_s: float
    untagged_folder: str
    retry_limit: int
    sources: tuple[SourceRoot, ...]
    export: ExportSettings

    def source(self, source_id: str) -> SourceRoot:
        for s in self.sources:
            if s.id == source_id:
                return s
        raise ApplyRefused(f"source {source_id!r} of the manifest is not in input.sources of the profile")

    def plan_key(self) -> dict[str, Any]:
        """The values that decide the file operations (in the plan id; workers and chunking are not)."""
        return {
            "mode": self.mode,
            "remove_mode": self.remove_mode,
            "output_root": str(self.output_root),
            "quarantine_root": str(self.quarantine_root),
            "replacement": self.replacement,
            "untagged_folder": self.untagged_folder,
            "sources": {s.id: str(s.root) for s in self.sources},
        }

    def check_roots(self) -> None:
        """Output, quarantine and journal roots are pairwise disjoint and disjoint from every input root, compared
        after resolving links now (a link created after loading is seen here)."""
        named = [
            ("apply.output_root", self.output_root),
            ("apply.quarantine_root", self.quarantine_root),
            ("apply.journal", self.journal),
        ]
        resolved = [(k, fspath.resolve(p)) for k, p in named]
        for i, (ka, a) in enumerate(resolved):
            for kb, b in resolved[i + 1 :]:
                if fspath.is_nested(a, b):
                    raise ApplyRefused(f"{ka} ({a}) and {kb} ({b}) overlap; give each its own directory")
            for s in self.sources:
                root = fspath.resolve(s.root)
                if fspath.is_nested(a, root):
                    raise ApplyRefused(
                        f"{ka} ({a}) overlaps the read-only input root of source {s.id!r} ({root}); "
                        "inputs are never written except by the documented move and quarantine"
                    )

    @classmethod
    def from_values(
        cls, values: Mapping[str, Any], *, project_root: Path, export_settings: ExportSettings | None = None
    ) -> ApplySettings:
        block = _block(values, "apply")
        unknown = sorted(str(k) for k in block if k not in _KEYS)
        if unknown:
            raise ApplyConfigError(f"apply has unknown keys: {', '.join(unknown)}")
        mode = _choice(block, "mode", MODES)
        remove_mode = _choice(block, "remove_mode", REMOVE_MODES)
        workers_raw = _get(block, "apply", "workers")
        if workers_raw == "auto":
            workers = os.cpu_count() or 1
        elif _is_int(workers_raw) and workers_raw >= 1:
            workers = int(workers_raw)
        else:
            raise ApplyConfigError(f"apply.workers must be 'auto' or an integer >= 1, got {workers_raw!r}")
        chunk = _get(block, "apply", "chunk_ops")
        if not _is_int(chunk) or not 1 <= chunk <= MAX_CHUNK_OPS:
            raise ApplyConfigError(
                f"apply.chunk_ops must be an integer from 1 to {MAX_CHUNK_OPS} (an Arrow batch size), got {chunk!r}"
            )
        budget = _get(block, "apply", "teardown_timeout_s")
        if not _is_number(budget) or not 0 < budget < math.inf:
            raise ApplyConfigError(
                f"apply.teardown_timeout_s must be a finite number of seconds > 0, got {budget!r}"
            )
        spool_budget = _get(block, "apply", "spool_unlink_timeout_s")
        if not _is_number(spool_budget) or not 0 < spool_budget < math.inf:
            raise ApplyConfigError(
                f"apply.spool_unlink_timeout_s must be a finite number of seconds > 0, got {spool_budget!r}"
            )
        replacement = _get(block, "apply", "unsafe_char_replacement")
        if not isinstance(replacement, str) or not is_safe_replacement(replacement):
            raise ApplyConfigError(
                f'apply.unsafe_char_replacement must be a non-empty text without <>:"/\\|?* or control '
                f"characters and must not end with a dot or space, got {replacement!r}"
            )
        try:
            # `from_config` passes the settings it built from the profile: with the aesthetic column on they need the
            # active S2 vector values or the VLM role identity, which the raw values do not hold
            export = export_settings if export_settings is not None else ExportSettings.from_values(values)
        except ExportConfigError as exc:
            raise ApplyConfigError(str(exc)) from exc
        untagged = export.untagged_folder
        mapped = safe_name(untagged, replacement)
        if mapped.problem is not None or mapped.replaced:
            raise ApplyConfigError(
                f"export.untagged_folder {untagged!r} is not a safe folder name on every supported file system "
                '(no <>:"/\\|?* or control characters, no trailing dot or space, no device name such as CON)'
            )
        runtime = _block(values, "runtime")
        retry = _get(runtime, "runtime", "retry_limit")
        if not _is_int(retry) or retry < 0:
            raise ApplyConfigError(f"runtime.retry_limit must be an integer >= 0, got {retry!r}")
        settings = cls(
            mode=mode,
            output_root=_path(block, "output_root", project_root),
            remove_mode=remove_mode,
            quarantine_root=_path(block, "quarantine_root", project_root),
            workers=workers,
            journal=_path(block, "journal", project_root),
            replacement=replacement,
            chunk_ops=int(chunk),
            teardown_timeout_s=float(budget),
            spool_unlink_timeout_s=float(spool_budget),
            untagged_folder=untagged,
            retry_limit=int(retry),
            sources=_sources(values, project_root),
            export=export,
        )
        try:
            settings.check_roots()
        except ApplyRefused as exc:
            raise ApplyConfigError(str(exc)) from exc
        return settings

    @classmethod
    def from_config(cls, config: Any, *, project_root: Path) -> ApplySettings:
        from curation.profile import thaw

        try:
            export = ExportSettings.from_config(config, project_root)
        except ExportConfigError as exc:
            raise ApplyConfigError(str(exc)) from exc
        return cls.from_values(thaw(config.values), project_root=project_root, export_settings=export)


def _sources(values: Mapping[str, Any], project_root: Path) -> tuple[SourceRoot, ...]:
    inp = _block(values, "input")
    raw = _get(inp, "input", "sources")
    if not isinstance(raw, Sequence) or isinstance(raw, str) or not raw:
        raise ApplyConfigError("input.sources must be a non-empty list")
    fm = _block(inp, "input.folder_mode", key="folder_mode")
    ctf = _block(fm, "input.folder_mode.concept_text_file", key="concept_text_file")
    names: set[str] = set()
    if _get(ctf, "input.folder_mode.concept_text_file", "enabled") is True:
        listed = _get(ctf, "input.folder_mode.concept_text_file", "names")
        if not isinstance(listed, Sequence) or isinstance(listed, str):
            raise ApplyConfigError("input.folder_mode.concept_text_file.names must be a list")
        names.update(str(n) for n in listed)
    csv = _block(fm, "input.folder_mode.concept_csv", key="concept_csv")
    auto_name = str(_get(csv, "input.folder_mode.concept_csv", "auto_name"))
    out: list[SourceRoot] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        where = f"input.sources[{i}]"
        if not isinstance(item, Mapping):
            raise ApplyConfigError(f"{where} must be a mapping")
        sid = _get(item, where, "id")
        if not isinstance(sid, str) or sid in seen:
            raise ApplyConfigError(f"{where}.id must be a unique text, got {sid!r}")
        seen.add(sid)
        root_text = _get(item, where, "root")
        if not isinstance(root_text, str) or P.uri_parts(root_text) is not None:
            raise ApplyConfigError(
                f"{where}.root {root_text!r}: the apply script acts on local files only; an object-store root is "
                "not supported"
            )
        mode = _get(item, where, "mode")
        if mode not in ("folder", "free_style"):
            raise ApplyConfigError(f"{where}.mode must be folder or free_style, got {mode!r}")
        csv_paths: set[str] = set()
        csv_names: set[str] = set()
        if mode == "folder":
            concept_csv = item.get("concept_csv")
            if concept_csv == "auto":
                csv_names.add(auto_name)
            elif isinstance(concept_csv, str):
                csv_paths.add(concept_csv)
        out.append(
            SourceRoot(
                id=sid,
                root=P.resolve_location(project_root, root_text),
                mode=str(mode),
                concept_names=frozenset(names | csv_names) if mode == "folder" else frozenset(),
                concept_paths=frozenset(csv_paths),
            )
        )
    return tuple(out)


def _block(values: Mapping[str, Any], where: str, *, key: str | None = None) -> Mapping[str, Any]:
    name = key or where
    if name not in values:
        raise ApplyConfigError(f"{where} is missing")
    block = values[name]
    if not isinstance(block, Mapping):
        raise ApplyConfigError(f"{where} must be a mapping")
    return block


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise ApplyConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise ApplyConfigError(
            f"{where}.{key} holds the sentinel {value.name!r}; the apply script needs a real value"
        )
    if value is None:
        raise ApplyConfigError(f"{where}.{key} must not be null")
    return value


def _choice(block: Mapping[str, Any], key: str, allowed: Sequence[str]) -> str:
    value = _get(block, "apply", key)
    if value not in allowed:
        raise ApplyConfigError(f"apply.{key} must be one of {', '.join(allowed)}, got {value!r}")
    return str(value)


def _path(block: Mapping[str, Any], key: str, project_root: Path) -> Path:
    text = _get(block, "apply", key)
    if not isinstance(text, str) or not text.strip():
        raise ApplyConfigError(f"apply.{key} must be a non-empty path, got {text!r}")
    problem = P.check_data_path(project_root, text)
    if problem is not None:
        raise ApplyConfigError(f"apply.{key}: {problem}")
    return P.resolve_location(project_root, text)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
