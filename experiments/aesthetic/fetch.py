"""Resume one pinned artifact and publish only after size and SHA-256 verification."""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .manifest import Artifact


def open_http(request: Request, timeout: float) -> Any:
    return urlopen(request, timeout=timeout)  # noqa: S310 - HTTPS is validated in Artifact


def fetch(
    artifact: Artifact,
    root: Path,
    *,
    timeout: float,
    chunk_bytes: int,
    opener: Callable[[Request, float], Any],
) -> Path:
    """Resume after interruption; require exact Content-Range and verify all bytes."""
    if not math.isfinite(timeout) or timeout <= 0 or type(chunk_bytes) is not int or chunk_bytes <= 0:
        raise ValueError("positive finite timeout and chunk size required")
    target = artifact.destination(root)
    part = root.resolve(strict=True) / (artifact.filename + ".part")
    if target.exists() or target.is_symlink():
        raise FileExistsError("destination already exists")
    if part.is_symlink():
        raise ValueError("partial artifact is a symlink")
    offset = part.stat().st_size if part.exists() else 0
    if offset > artifact.size:
        raise ValueError("partial artifact exceeds expected size")
    if offset < artifact.size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        request = Request(artifact.url, headers=headers)
        with opener(request, timeout) as response:
            if offset:
                expected_range = f"bytes {offset}-{artifact.size - 1}/{artifact.size}"
                if response.status != 206 or response.headers.get("Content-Range") != expected_range:
                    raise ValueError("server did not confirm the requested range")
            elif response.status != 200:
                raise ValueError("server did not return a complete artifact")
            with part.open("ab" if part.exists() else "xb") as output:
                while offset < artifact.size:
                    data = response.read(min(chunk_bytes, artifact.size - offset))
                    if not data:
                        break
                    offset += len(data)
                    if offset > artifact.size:
                        raise ValueError("download exceeds expected size")
                    output.write(data)
    digest = hashlib.sha256()
    with part.open("rb") as source:
        while block := source.read(chunk_bytes):
            digest.update(block)
    if part.stat().st_size != artifact.size or digest.hexdigest() != artifact.sha256:
        raise ValueError("artifact size or SHA-256 mismatch")
    os.replace(part, target)
    return target
