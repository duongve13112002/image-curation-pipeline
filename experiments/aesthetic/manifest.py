"""Validate pinned artifact identities without fetching or opening artifacts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Artifact:
    url: str
    revision: str
    filename: str
    size: int
    sha256: str

    def __post_init__(self) -> None:
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("artifact URL must be HTTPS without credentials")
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", self.revision):
            raise ValueError("full immutable revision hash is required")
        if not self.filename or self.filename in {".", ".."} or any(c in self.filename for c in '/\\:*?"<>|'):
            raise ValueError("filename must be a single path component")
        if type(self.size) is not int or self.size <= 0:
            raise ValueError("positive artifact size is required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("lowercase SHA-256 is required")

    def destination(self, root: Path) -> Path:
        root = root.resolve(strict=True)
        target = (root / self.filename).resolve()
        if target.parent != root:
            raise ValueError("artifact destination escapes root")
        return target
