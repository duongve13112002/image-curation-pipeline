"""Explicitly budgeted, pinned pilot data transfers; dry-run never opens the network."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from experiments.aesthetic.locking import owned_lock

from .aigc_offline import FilePlan, plan_fetch


class _HttpsRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        if urlsplit(newurl).scheme.lower() != "https":
            raise ValueError("redirect must use HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def resolve_dataset(
    api: Any, repo_id: str, licence: str, files: dict[str, int], *, timeout: float
) -> list[FilePlan]:
    """Resolve a public dataset's current immutable revision and LFS identities without implicit credentials."""
    parts = repo_id.split("/")
    if len(parts) != 2 or any(not part or part in {".", ".."} for part in parts) or not licence or not files:
        raise ValueError("invalid dataset identity or file list")
    info = api.dataset_info(repo_id, files_metadata=True, token=False, timeout=timeout)
    revision = info.sha
    if (
        not isinstance(revision, str)
        or len(revision) != 40
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise ValueError("Hub response lacks immutable revision")
    entries = {entry.rfilename: entry for entry in info.siblings}
    resolved = []
    for path, expected in files.items():
        pure = PurePosixPath(path)
        if pure.is_absolute() or ".." in pure.parts or "\\" in path or path not in entries:
            raise ValueError("invalid or missing dataset file")
        entry = entries[path]
        if type(expected) is not int or expected <= 0 or entry.size != expected:
            raise ValueError(f"dataset file size differs: {path}")
        digest = getattr(entry.lfs, "sha256", None)
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
        ):
            raise ValueError(f"dataset file has no SHA-256 LFS identity: {path}")
        url = f"https://huggingface.co/datasets/{quote(repo_id, safe='/')}/resolve/{revision}/{quote(path, safe='/')}"
        resolved.append(FilePlan(url, revision, licence, pure.name, expected, digest))
    return resolved


def fetch_files(
    project_root: Path,
    destination: str,
    files: Sequence[FilePlan],
    budget_bytes: int,
    *,
    timeout: float,
    chunk_bytes: int,
    dry_run: bool,
    opener: Callable[..., Any] | None = None,
) -> None:
    """Print the whole transfer plan before a bounded transfer, then publish verified records."""
    if type(budget_bytes) is not int or budget_bytes <= 0:
        raise ValueError("budget must be a positive integer")
    if any(type(item.size) is not int or item.size <= 0 for item in files):
        raise ValueError("file sizes must be positive integers")
    total = plan_fetch(files, max(budget_bytes, sum(item.size for item in files)))
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("timeout must be finite and positive")
    if type(chunk_bytes) is not int or chunk_bytes <= 0 or type(dry_run) is not bool:
        raise ValueError("invalid chunk_bytes or dry_run")
    root = project_root.resolve(strict=True)
    datasets = (root / "data" / "datasets").resolve(strict=True)
    source = Path(destination)
    target = (root / source).resolve(strict=not dry_run)
    if source.is_absolute() or not datasets.is_relative_to(root) or not target.is_relative_to(datasets):
        raise ValueError("destination must be within project data/datasets")
    if (
        (target.exists() and not target.is_dir())
        or (not dry_run and not target.is_dir())
        or not target.is_relative_to(root)
    ):
        raise ValueError("destination directory is invalid")
    reserved = {
        "provenance.json",
        "provenance.json.part",
        "transfer-ledger.json",
        "transfer-ledger.json.part",
        "transfer.lock",
    }
    names = {item.filename for item in files}
    if any(item.filename in reserved or item.filename + ".part" in names for item in files):
        raise ValueError("filename reserved for provenance")
    for item in files:
        print(f"{item.url} -> {item.filename}: {item.size} bytes ({item.size / 1_000_000_000:.9f} GB)")
    print(f"planned total: {total} bytes ({total / 1_000_000_000:.9f} GB), budget: {budget_bytes} bytes")
    if total > budget_bytes:
        raise ValueError("download budget exceeded")
    if dry_run:
        return
    provenance = target / "provenance.json"
    ledger = target / "transfer-ledger.json"
    with owned_lock(target / "transfer.lock"):
        if ledger.is_symlink() or provenance.is_symlink():
            raise ValueError("ledger or provenance is a link")
        if ledger.exists():
            state = json.loads(ledger.read_text(encoding="utf-8"))
            if set(state) != {"reserved_bytes", "budget_bytes"} or type(state["reserved_bytes"]) is not int:
                raise ValueError("invalid transfer ledger")
            if type(state["budget_bytes"]) is not int or state["budget_bytes"] != budget_bytes:
                raise ValueError("transfer ledger budget mismatch")
        else:
            if any(
                (target / item.filename).exists() or (target / (item.filename + ".part")).exists()
                for item in files
            ):
                raise ValueError("existing transfer without a ledger")
            state = {"reserved_bytes": 0, "budget_bytes": budget_bytes}
            _save_json(ledger, state)
        if not 0 <= state["reserved_bytes"] <= budget_bytes:
            raise ValueError("cumulative download budget exceeded")
        records = json.loads(provenance.read_text(encoding="utf-8")) if provenance.exists() else []
        if not isinstance(records, list):
            raise ValueError("invalid provenance")
        for item in files:
            output = target / item.filename
            part = target / (item.filename + ".part")
            if output.is_symlink() or part.is_symlink():
                raise ValueError("file path is a link")
            record = asdict(item)
            existing = [r for r in records if r.get("filename") == item.filename]
            if existing and existing != [record]:
                raise ValueError("provenance mismatch")
            if output.exists():
                if output.stat().st_size != item.size or _digest(output) != item.sha256:
                    raise ValueError("existing file differs from plan")
            else:
                offset = part.stat().st_size if part.exists() else 0
                if offset > item.size:
                    raise ValueError("partial file exceeds planned size")
                if offset < item.size:
                    request = Request(item.url, headers={"Range": f"bytes={offset}-"} if offset else {})
                    open_url = opener if opener is not None else build_opener(_HttpsRedirectHandler()).open
                    with open_url(request, timeout=timeout) as response:
                        if offset:
                            expected = f"bytes {offset}-{item.size - 1}/{item.size}"
                            if response.status != 206 or response.headers.get("Content-Range") != expected:
                                raise ValueError("server did not confirm the requested range")
                        elif response.status != 200:
                            raise ValueError("server did not return an entire file")
                        with part.open("ab" if offset else "xb") as stream:
                            while offset < item.size:
                                amount = min(chunk_bytes, item.size - offset)
                                if state["reserved_bytes"] + amount > budget_bytes:
                                    raise ValueError("cumulative download budget exceeded")
                                state["reserved_bytes"] += amount
                                _save_json(ledger, state)
                                block = response.read(amount)
                                if not block or len(block) > amount:
                                    raise ValueError("transfer size mismatch")
                                stream.write(block)
                                offset += len(block)
                if part.stat().st_size != item.size or _digest(part) != item.sha256:
                    raise ValueError("transfer SHA-256 or size mismatch")
                os.replace(part, output)
            if not existing:
                records.append(record)
                _save_json(provenance, records)


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _save_json(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + ".part")
    if temporary.is_symlink():
        raise ValueError("temporary record is a link")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if "datasets" in plan:
        sizes = [size for dataset in plan["datasets"] for size in dataset["files"].values()]
        if not sizes or any(type(size) is not int or size <= 0 for size in sizes):
            raise ValueError("dataset sizes must be positive integers")
        total = sum(sizes)
        for dataset in plan["datasets"]:
            for name, size in dataset["files"].items():
                print(f"{dataset['repo_id']}/{name}: {size} bytes ({size / 1_000_000_000:.9f} GB)")
        print(
            f"planned total: {total} bytes ({total / 1_000_000_000:.9f} GB), budget: {plan['budget_bytes']} bytes"
        )
        if type(plan["budget_bytes"]) is not int or not 0 < total <= plan["budget_bytes"]:
            raise ValueError("download budget exceeded")
        if not args.execute:
            return
        root = args.project_root.resolve(strict=True)
        datasets = (root / "data" / "datasets").resolve(strict=True)
        requested = Path(plan["destination"])
        target = (root / requested).resolve()
        if (
            requested.is_absolute()
            or not datasets.is_relative_to(root)
            or not target.is_relative_to(datasets)
        ):
            raise ValueError("destination must be within project data/datasets")
        cache = (root / ".cache" / "t021p" / "huggingface").resolve()
        if not cache.is_relative_to(root):
            raise ValueError("Hub cache must be within project root")
        target.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(cache)
        os.environ["HF_HUB_CACHE"] = str(cache / "hub")
        os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        from huggingface_hub import HfApi

        api = HfApi(token=False)
        files = [
            file
            for dataset in plan["datasets"]
            for file in resolve_dataset(
                api, dataset["repo_id"], dataset["licence"], dataset["files"], timeout=plan["timeout_seconds"]
            )
        ]
    else:
        files = [FilePlan(**item) for item in plan["files"]]
    fetch_files(
        args.project_root,
        plan["destination"],
        files,
        plan["budget_bytes"],
        timeout=plan["timeout_seconds"],
        chunk_bytes=plan["chunk_bytes"],
        dry_run=not args.execute,
    )


if __name__ == "__main__":
    main()
