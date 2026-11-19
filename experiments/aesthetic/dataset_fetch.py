"""Budgeted, resumable dataset fetch and confined ZIP extraction."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import threading
import zipfile
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.request import Request

from .fetch import fetch
from .locking import owned_lock
from .manifest import Artifact


def fetch_datasets(
    project_root: Path,
    entries: Sequence[Mapping[str, Any]],
    settings: Mapping[str, Any],
    ledger: Path,
    *,
    opener: Callable[[Request, float], Any],
) -> list[Path]:
    """Reserve the most bytes each transfer can receive, including retries, before sending."""
    root = project_root.resolve(strict=True)
    datasets = (root / "data" / "datasets").resolve(strict=True)
    if not datasets.is_relative_to(root) or not ledger.resolve().is_relative_to(datasets):
        raise ValueError("dataset ledger must be under data/datasets")
    budget, extract_limit = settings["budget_bytes"], settings["extract_budget_bytes"]
    if (
        type(budget) is not int
        or not 0 < budget <= 20_000_000_000
        or type(extract_limit) is not int
        or extract_limit <= 0
    ):
        raise ValueError("invalid dataset or extraction budget")
    if ledger.is_symlink() or ledger.parent.is_symlink() or not ledger.parent.is_dir():
        raise ValueError("invalid ledger path")
    lock_path = ledger.with_name(ledger.name + ".lock")
    with owned_lock(lock_path):
        state = json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else {"reserved_bytes": 0}
        if (
            set(state) != {"reserved_bytes"}
            or type(state["reserved_bytes"]) is not int
            or not 0 <= state["reserved_bytes"] <= budget
        ):
            raise ValueError("invalid cumulative dataset ledger")
        mutex = threading.Lock()

        def reserve(amount: int) -> None:
            with mutex:
                total = state["reserved_bytes"] + amount
                if total > budget:
                    raise ValueError("cumulative dataset download budget exceeded")
                tmp = ledger.with_name(ledger.name + ".new")
                if tmp.is_symlink():
                    raise ValueError("ledger temporary path is a link")
                tmp.unlink(missing_ok=True)  # only a dead owner leaves one; the run lock is ours
                with tmp.open("x", encoding="utf-8") as stream:
                    json.dump({"reserved_bytes": total}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, ledger)
                state["reserved_bytes"] = total

        def one(entry: Mapping[str, Any]) -> Path:
            if entry["category"] != "dataset":
                raise ValueError("only dataset artifacts are allowed")
            target = Path(entry["path"])
            if (
                not target.is_absolute()
                or not target.resolve().is_relative_to(datasets)
                or target.parent.is_symlink()
            ):
                raise ValueError("dataset target escapes data/datasets")
            artifact = Artifact(
                entry["url"], entry["revision"], entry["filename"], entry["size"], entry["sha256"]
            )
            if target.name != artifact.filename or not target.parent.is_dir():
                raise ValueError("dataset target and existing directory are required")
            output = target.with_suffix("")
            marker = output / ".aesthetic-artifact.json"
            # A non-ZIP artifact (a label file) stays as one verified file; only a .zip is extracted.
            plain = target.suffix.lower() != ".zip"
            if output.is_symlink():
                raise ValueError("extraction destination is a link")
            if output.exists() and not plain:
                if marker.is_symlink() or not marker.is_file():
                    raise ValueError("existing extraction has no completion marker")
                done = json.loads(marker.read_text(encoding="utf-8"))
                if done != {"size": artifact.size, "sha256": artifact.sha256, "revision": artifact.revision}:
                    raise ValueError("existing extraction identity mismatch")
                if target.is_symlink():
                    raise ValueError("archive target is a link")
                if target.exists():
                    digest = hashlib.sha256()
                    with target.open("rb") as stream:
                        for block in iter(lambda: stream.read(settings["chunk_bytes"]), b""):
                            digest.update(block)
                    if target.stat().st_size != artifact.size or digest.hexdigest() != artifact.sha256:
                        raise ValueError("existing archive size or SHA-256 mismatch")
                    target.unlink()
                return output
            if target.is_symlink():
                raise ValueError("archive target is a link")
            if target.exists():
                digest = hashlib.sha256()
                with target.open("rb") as stream:
                    for block in iter(lambda: stream.read(settings["chunk_bytes"]), b""):
                        digest.update(block)
                if target.stat().st_size != artifact.size or digest.hexdigest() != artifact.sha256:
                    raise ValueError("existing archive size or SHA-256 mismatch")
                archive = target
            else:
                for attempt in range(settings["retries"] + 1):
                    part = target.with_name(target.name + ".part")
                    offset = part.stat().st_size if part.exists() and not part.is_symlink() else 0
                    reserve(max(artifact.size - offset, 0))
                    try:
                        archive = fetch(
                            artifact,
                            target.parent,
                            timeout=settings["timeout_seconds"],
                            chunk_bytes=settings["chunk_bytes"],
                            opener=opener,
                        )
                        break
                    except OSError:
                        if attempt == settings["retries"]:
                            raise
                else:
                    raise RuntimeError("fetch retry loop exhausted")
            if plain:
                return archive
            _extract_zip(
                archive,
                output,
                extract_limit,
                {"size": artifact.size, "sha256": artifact.sha256, "revision": artifact.revision},
            )
            archive.unlink()
            return output

        with ThreadPoolExecutor(max_workers=settings["workers"]) as pool:
            return list(pool.map(one, entries))


def _extract_zip(archive: Path, destination: Path, limit: int, identity: Mapping[str, Any]) -> None:
    staging = destination.with_name(destination.name + ".extracting")
    staging.mkdir()
    try:
        with zipfile.ZipFile(archive) as source:
            seen: set[PurePosixPath] = set()
            total = 0
            for info in source.infolist():
                name = PurePosixPath(info.filename)
                mode = info.external_attr >> 16
                if (
                    name.is_absolute()
                    or not name.parts
                    or any(part in {".", ".."} or ":" in part or "\\" in part for part in name.parts)
                    or stat.S_ISLNK(mode)
                    or name in seen
                    or name == PurePosixPath(".aesthetic-artifact.json")
                ):
                    raise ValueError("unsafe or duplicate archive entry")
                seen.add(name)
                total += info.file_size
                if total > limit:
                    raise ValueError("archive extraction budget exceeded")
                path = staging.joinpath(*name.parts)
                if info.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(info) as src, path.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
        with (staging / ".aesthetic-artifact.json").open("x", encoding="utf-8") as marker:
            json.dump(identity, marker)
        os.replace(staging, destination)
    except BaseException:
        shutil.rmtree(staging)
        raise
