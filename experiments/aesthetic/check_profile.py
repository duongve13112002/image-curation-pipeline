"""Validate and compare the experiment profile against an approved digest."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .profile import load_profile


def check_profile(profile_path: Path, project_root: Path, expected_sha256: str) -> str:
    """Return the digest only if the contained profile validates and stays unchanged."""
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("expected SHA-256 must be 64 lowercase hexadecimal characters")
    root = project_root.resolve(strict=True)
    path = (root / profile_path).resolve(strict=True)
    if not path.is_relative_to(root) or ".secrets" in path.relative_to(root).parts or not path.is_file():
        raise ValueError("profile must be a regular project file outside secret storage")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    load_profile(path, root)
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    if before != after or before != expected_sha256:
        raise ValueError("profile SHA-256 does not match the approved digest")
    return before
