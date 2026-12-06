"""Helpers of the apply-script tests (T-013b). TEST-ONLY values and doubles:

- `World` runs the real S8 (`run_decisions`) and S9 (`run_export`) on a real posix `Storage` over the labelled
  `MemInputs` double of tests/decision, with its content ids replaced by the sha256 of tiny synthetic files written
  under `<root>/in/<source>/`, so the apply script reads a genuine published manifest and genuine files.
- `apply_values` is a profile fragment with every key `ApplySettings` reads; none is a recommendation.
"""

from __future__ import annotations

import copy
import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
from s8_helpers import MemInputs, file_row, settings, world
from s9_helpers import export_block

from curation.apply import ApplySettings, S8Check
from curation.decision import DecisionSettings, ShardData, run_decisions
from curation.export import ExportSettings, run_export
from curation.export.adopted import StageStates
from curation.storage import Storage
from stage_helpers import open_store

# test-only file bytes per world content id; c1 is shared by cats/1 and its exact duplicate cats/3
BYTES: dict[str, bytes] = {
    "c1": b"cat one bytes",
    "c2": b"cat two bytes",
    "c3": b"dog one bytes",
    "c4": b"dog two bytes",
    "c5": b"dog three bytes",
    "c6": b"free one bytes",
    "c7": b"free two bytes",
}
NOTES = b"plain text, not an image"
REFERENCE_FOLDER = {"enabled": True, "name": "reference", "max_images": None, "order": "natural"}
INFO = b"Cat|Feline\nA small cat.\n"  # the folder's concept text file (never in a real manifest)
PATHS: dict[tuple[str, str], str | None] = {
    ("a", "cats/1.jpg"): "c1",
    ("a", "cats/2.jpg"): "c2",
    ("a", "cats/3.jpg"): "c1",
    ("a", "dogs/1.jpg"): "c3",
    ("a", "dogs/2.jpg"): "c4",
    ("a", "notes.txt"): None,
    ("a", "dogs/3.jpg"): "c5",
    ("a", "cats/info.txt"): None,
    ("f", "free/1.jpg"): "c6",
    ("f", "free/2.jpg"): "c7",
}


def cid(key: str) -> str:
    return "sha256:" + hashlib.sha256(BYTES[key]).hexdigest()


def _remap(value: Any, table: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return table.get(value, value)
    if isinstance(value, list):
        return [_remap(v, table) for v in value]
    if isinstance(value, tuple):
        return tuple(_remap(v, table) for v in value)
    if isinstance(value, dict):
        return {_remap(k, table): _remap(v, table) for k, v in value.items()}
    return value


def real_world() -> MemInputs:
    """The S8 test world with real content ids and one extra row naming the folder's concept file (as a
    pre-T-013 or hand-edited manifest might; the apply script must still never touch it)."""
    w = world()
    w.data["s1"].files.append(file_row("a", "cats/info.txt", None, status="non_image"))
    table = {k: cid(k) for k in BYTES}
    for name, data in w.data.items():
        w.data[name] = ShardData(_remap(data.files, table), _remap(data.features, table))
    w.cluster_rows = _remap(w.cluster_rows, table)
    w.flag_rows = _remap(w.flag_rows, table)
    w.vlm = [dict(r, warnings=[]) for r in _remap(w.vlm, table)]  # the warnings column of the real table
    w.routing_tables = [
        pa.Table.from_pylist(_remap(t.to_pylist(), table), schema=t.schema) for t in w.routing_tables
    ]
    return w


def file_bytes(source: str, path: str) -> bytes:
    if path == "notes.txt":
        return NOTES
    if path == "cats/info.txt":
        return INFO
    key = PATHS[(source, path)]
    assert key is not None
    return BYTES[key]


def write_inputs(root: Path) -> None:
    for (source, path), _ in PATHS.items():
        target = root / "in" / source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(file_bytes(source, path))


def apply_values(root: Path, **changes: Any) -> dict[str, Any]:
    """Every key `ApplySettings` reads, with dotted `changes` (`apply.mode="move"`)."""
    values: dict[str, Any] = {
        "purpose": "production",
        "apply": {
            "mode": "copy",
            "output_root": str(root / "out"),
            "remove_mode": "quarantine",
            "quarantine_root": str(root / "quar"),
            "workers": 2,
            "journal": str(root / "journal"),
            "unsafe_char_replacement": "_",
            "chunk_ops": 3,
            "teardown_timeout_s": 30,
            "spool_unlink_timeout_s": 10,
        },
        "export": export_block(),
        "input": {
            "sources": [
                {
                    "id": "a",
                    "root": str(root / "in" / "a"),
                    "mode": "folder",
                    "concept_csv": "auto",
                    "info_root": None,
                },
                {
                    "id": "f",
                    "root": str(root / "in" / "f"),
                    "mode": "free_style",
                    "concept_csv": None,
                    "info_root": None,
                },
            ],
            "folder_mode": {
                "concept_text_file": {"enabled": True, "names": ["info.txt"], "encoding": "utf-8"},
                "reference_folder": REFERENCE_FOLDER,
                "concept_csv": {"auto_name": "mapping.csv"},
            },
        },
        "runtime": {"retry_limit": 1},
    }
    for dotted, value in changes.items():
        cur = values
        *head, last = dotted.split(".")
        for part in head:
            cur = cur[part]
        cur[last] = value
    return values


def apply_settings(root: Path, **changes: Any) -> ApplySettings:
    return ApplySettings.from_values(apply_values(root, **changes), project_root=root)


@dataclass
class World:
    root: Path
    store: Storage
    s8: DecisionSettings
    inputs: MemInputs
    adopted: Mapping[str, StageStates] | None = None

    def s8_check(self, adopted: Mapping[str, StageStates] | None = None) -> S8Check:
        return S8Check(self.s8, self.inputs, adopted if adopted is not None else self.adopted)


def make_world(
    root: Path,
    *,
    export: dict[str, Any] | None = None,
    s8: DecisionSettings | None = None,
    export_settings: ExportSettings | None = None,
    purpose: str = "production",
) -> World:
    """Write the synthetic input tree, run S8 and S9 on it, return the open store. `s8` and `export_settings` (the
    settings a profile yields, T-E2EAPPLY) replace the helper values, so a command that builds them from the profile
    sees decisions committed under the same stage hash."""
    write_inputs(root)
    store, w = open_store(root), real_world()
    s8 = s8 or settings()
    assert run_decisions(store, s8, w, run_id="r1").status == "done"
    summary = run_export(
        store,
        export_settings
        or ExportSettings.from_values(
            {"purpose": purpose, "export": export or export_block()},
            config_hash=s8.config_hash,
        ),
        s8,
        w,
        run_id="r1",
    )
    assert summary.status == "done", summary.text()
    return World(root, store, s8, w)


def snapshot(*bases: Path) -> dict[str, bytes]:
    """Every file under `bases` (relative to the first common parent), with its bytes."""
    out: dict[str, bytes] = {}
    for base in bases:
        if base.exists():
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    out[str(p)] = p.read_bytes()
    return out


def deep_copy(values: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(values)


def dir_link(link: Path, target: Path) -> None:
    """A directory symlink, or on Windows without the privilege a junction (which needs none)."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
